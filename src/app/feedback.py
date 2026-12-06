"""14주차 2교시: 리뷰 요약·감성 분석 → 내 서비스(AI To-Do 비서)의 사용자 후기 분석에 적용.

흐름 (수업 그대로):
  1) 리뷰 데이터 준비: 긍정·부정·아쉬움이 섞인 가상 후기 + 사람이 먼저 붙인 감성 기준값(label)
  2) 규칙 기반 감성 분류(simple_sentiment): 긍정·부정 단어 수를 비교하는 원리 확인용
  3) LLM 분석: 전체 감성, 후기별 감성, 장점 3·단점 3(근거 후기 번호), 반복 이슈, 상세 페이지용 요약, 주의 문구, 개선 과제
  4) 품질 점검: 근거성·대표성·감성 분류·구매 도움(주의 문구)·윤리성(부정 의견을 숨기지 않았는가)
  5) 서비스 적용: 개선 과제를 사용자가 확인한 뒤 To-Do 로 추가 (리뷰 분석 → 할 일 앱과 연결)
"""
from __future__ import annotations

import json
import time
from pathlib import Path

from . import config, db, llm

REVIEWS_PATH = config.ROOT / "samples" / "app_reviews.json"
# 수업 예시의 단어 목록 그대로 (기준선 1)
LECTURE_POS = ["좋", "만족", "빠", "깔끔", "조용"]
LECTURE_NEG = ["어렵", "아쉽", "끊", "불편", "부족"]
# 이 서비스 후기 원문을 읽고 자주 나오는 표현을 더한 목록 (기준선 2, 보완 전후 비교는 실측 표 참고)
POS = ["좋", "만족", "빠르", "깔끔", "편리", "편해", "안심", "믿을", "정확", "줄었"]
NEG = ["어렵", "아쉽", "끊", "불편", "부족", "느리", "답답", "헷갈", "안 됐", "잘려", "몰랐"]
LABELS = ["긍정", "중립", "부정"]

SYSTEM = """당신은 사용자 후기를 균형 있게 정리하는 분석가입니다. 판매자에게 유리하게 꾸미지 않습니다.
[규칙]
- [후기]에 있는 내용만 씁니다. 모든 장점·단점·이슈에는 근거 후기 번호(review_ids)를 붙입니다.
- 한 후기에만 나온 의견을 '많은 사용자'처럼 일반화하지 않습니다. repeated_issues 는 2개 이상의 후기에서 나온 것만 넣습니다.
- 부정 의견을 지우거나 약하게 바꾸지 않습니다. 단점과 개선 과제로 연결합니다.
- page_summary(상세 페이지용 요약)에는 장점과 함께 확인할 점도 넣습니다.
- caution 에는 "개인 경험은 다를 수 있습니다" 같은 과도한 일반화 방지 문구를 씁니다.
출력은 JSON 하나:
{"overall": "긍정|중립|부정 + 한 줄 이유",
 "per_review": [{"id": 정수, "sentiment": "긍정|중립|부정", "issues": ["짧은 이슈명"]}],
 "pros": [{"text": "...", "review_ids": [정수]}] (3개), "cons": [{"text": "...", "review_ids": [정수]}] (3개),
 "repeated_issues": [{"issue": "...", "review_ids": [정수, 정수]}],
 "page_summary": "2~3문장", "caution": "...",
 "improvements": [{"title": "할 일 제목(동사로 끝남)", "why": "근거 요약", "review_ids": [정수], "priority": "high|medium|low"}] (2~4개)}"""


def load_reviews(path: Path | None = None) -> dict:
    """가상 후기 JSON(후기 목록과 보완 단어)을 읽어 dict 로 반환합니다."""
    return json.loads((path or REVIEWS_PATH).read_text(encoding="utf-8"))


def simple_sentiment(text: str, pos: list[str] | None = None, neg: list[str] | None = None) -> str:
    """수업의 단순 감성 분류: 긍정 단어 수 > 부정 → 긍정, 반대 → 부정, 같으면 중립.
    문맥을 이해하지 못한다(예: '좋지만 끊겨요' → 중립). 원리 확인용이며 LLM 결과와 비교하는 기준선으로 쓴다."""
    p = sum(text.count(w) for w in (pos or POS))
    n = sum(text.count(w) for w in (neg or NEG))
    return "긍정" if p > n else "부정" if n > p else "중립"


def check_analysis(res: dict, reviews: list[dict]) -> list[dict]:
    """리뷰 분석 품질 점검표 (수업: 근거성·대표성·감성 분류·구매 도움·윤리성)."""
    ids = {r["id"] for r in reviews}
    items = res.get("pros", []) + res.get("cons", []) + res.get("repeated_issues", []) + res.get("improvements", [])
    no_ref = [x.get("text") or x.get("issue") or x.get("title") for x in items
              if not x.get("review_ids") or not set(x["review_ids"]) <= ids]
    rows = [{"check": "근거성", "ok": not no_ref,
             "detail": f"항목 {len(items)}개 모두 실제 후기 번호가 붙음" if not no_ref else f"근거 없는 항목: {no_ref[:3]}"}]
    single = [x["issue"] for x in res.get("repeated_issues", []) if len(set(x.get("review_ids", []))) < 2]
    rows.append({"check": "대표성 (반복 이슈는 2개 이상 후기)", "ok": not single,
                 "detail": f"반복 이슈 {len(res.get('repeated_issues', []))}개 모두 2개 이상 후기에 근거" if not single else f"후기 1개뿐인 '반복' 이슈: {single}"})
    gold = {r["id"]: r["label"] for r in reviews}
    llm_lab = {x.get("id"): x.get("sentiment") for x in res.get("per_review", [])}
    hit = sum(1 for i, g in gold.items() if llm_lab.get(i) == g)
    rows.append({"check": "감성 분류 (사람 기준값과 비교)", "ok": hit >= 0.8 * len(gold),
                 "detail": (f"LLM {hit}/{len(gold)} 일치 · 규칙(수업 단어) "
                            f"{sum(1 for r in reviews if simple_sentiment(r['text'], LECTURE_POS, LECTURE_NEG) == r['label'])}/{len(gold)}"
                            f" · 규칙(보완 단어) {sum(1 for r in reviews if simple_sentiment(r['text']) == r['label'])}/{len(gold)}")})
    cau = res.get("caution", "")
    rows.append({"check": "구매 도움 (주의 문구·확인할 점)", "ok": bool(cau) and ("다를 수" in cau or "개인" in cau),
                 "detail": cau[:60] or "주의 문구 없음"})
    neg_ids = {r["id"] for r in reviews if r["label"] == "부정"}
    cited = set()
    for x in res.get("cons", []) + res.get("repeated_issues", []) + res.get("improvements", []):
        cited |= set(x.get("review_ids", []))
    hidden = sorted(neg_ids - cited)
    rows.append({"check": "윤리성 (부정 후기를 숨기지 않음)", "ok": not hidden,
                 "detail": f"부정 후기 {len(neg_ids)}개 모두 단점·이슈·개선 과제에 반영" if not hidden else f"반영되지 않은 부정 후기: {hidden}"})
    return rows


def analyze(path: Path | None = None) -> dict:
    """후기 분석 실행. 개선 과제는 To-Do 후보(사용자 확인 후 저장)로 돌려준다."""
    data = load_reviews(path)
    reviews = data["reviews"]
    rule = [{"id": r["id"], "rule_lecture": simple_sentiment(r["text"], LECTURE_POS, LECTURE_NEG),
             "rule": simple_sentiment(r["text"]), "gold": r["label"]} for r in reviews]
    user = f"[서비스] {data['product']}\n[후기]\n" + "\n".join(f"{r['id']}. {r['text']}" for r in reviews)
    t0 = time.time()
    res, raw, _ = llm.call_llm_json(user, SYSTEM, retries=1)
    latency = round(time.time() - t0, 2)
    llm_lab = {x.get("id"): x.get("sentiment") for x in res.get("per_review", [])}
    for row in rule:
        row["llm"] = llm_lab.get(row["id"])
    todos = [{"title": i.get("title", ""), "priority": i.get("priority", "medium") if i.get("priority") in ("high", "medium", "low") else "medium",
              "category": "업무", "reason": f"후기 {', '.join(map(str, i.get('review_ids', [])))}: {i.get('why', '')}", "source": "ai"}
             for i in res.get("improvements", [])]
    db.log_ai("reviews", "w14", user[:2000], raw, True, latency)
    return {"product": data["product"], "reviews": reviews, "analysis": res, "sentiment_table": rule,
            "checks": check_analysis(res, reviews), "todos": todos, "latency": latency}
