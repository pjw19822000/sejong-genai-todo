"""14주차 3교시: AI 쇼핑 어시스턴트 → '오늘 할 일 추천 어시스턴트'로 바꿔 적용.

수업의 추천 흐름을 그대로 따른다.
  1) 고객 조건 정리: 예산 → 가용 시간(분), 용도 → 분류(학업·업무·생활·건강·전체),
     필수 조건(마감 N일 이내), 선호 조건(높은 우선순위 등), 제외 조건(제목에 들어가면 뺄 단어)
  2) 정보가 부족하면 추천하지 않고 되묻는다 (가용 시간·용도가 없으면 LLM 을 부르지 않음)
  3) 상품 후보 = 내 미완료 할 일. 필수·제외 조건은 '코드'가 먼저 걸러 제외 이유를 남긴다
  4) 남은 후보만 LLM 에 주고 추천 2개·추천 이유·비교표·제외 이유·확인 사항을 JSON 으로 받는다
  5) 결과 점검: 조건 적합성·근거성·비교 가능성·최신성·공정성(과장 방지)
조건을 모두 만족하는 후보가 없으면 억지로 추천하지 않고 '없다'고 안내한다 (조건 충돌 테스트).
"""
from __future__ import annotations

import json
import re
import time
from datetime import date

from . import db, llm

PURPOSES = ["학업", "업무", "생활", "건강", "전체"]
HYPE = ["무조건", "완벽", "최고", "반드시 끝", "100%", "강력 추천", "절대"]
FRESH_WORDS = ["확인", "최신", "변동", "공지"]

SYSTEM = """당신은 할 일 추천 어시스턴트입니다. 사용자의 조건과 아래 [후보] 데이터만 근거로 지금 할 일을 추천합니다.
[규칙]
- 추천은 [후보]에 있는 id 중에서만 최대 2개 고릅니다. 후보에 없는 할 일을 만들지 않습니다.
- 추천한 할 일은 지금 시간 안에 '함께' 하는 것이므로, 2개를 고를 때는 예상 시간 합계가 가용 시간 이하여야 합니다.
  합계가 넘으면 1개만 추천합니다.
- 추천 이유는 사용자 조건(가용 시간·용도·필수·선호)과 후보 데이터(예상 시간·마감·우선순위)를 연결해서 씁니다.
  후보 데이터에 없는 사실(난이도, 교수님·상사의 의도, 외부 일정 변경 등)은 추측하지 않습니다.
- 추천하지 않은 후보는 모두 excluded 에 넣고 이유를 씁니다.
- 마감·요구사항은 바뀔 수 있으므로 check_before 에 '최신 공지·메일 확인' 같은 확인 사항을 넣습니다.
- 사용자가 후보 데이터로 알 수 없는 것(실시간 정보, 마감 연장 여부 등)을 물으면 answer_to_question 에
  "제공된 할 일 정보로는 확인할 수 없습니다"라고 쓰고 어디서 확인할지만 안내합니다.
- [코드가 이미 제외한 할 일]은 추천하지 않고 excluded 에도 넣지 않습니다. 다만 질문이 그 할 일에 관한 것이면
  answer_to_question 에 '조건 때문에 추천 후보에서 제외됐다'는 사실과 그 이유를 함께 알려 줍니다.
- '무조건', '완벽', '최고' 같은 과장 표현을 쓰지 않습니다. 오늘 날짜: {today}
출력은 JSON 하나:
{{"recommendations": [{{"id": 정수, "title": "...", "reason": "...", "matched": ["맞춘 조건", ...]}}],
 "comparison": [{{"id": 정수, "title": "...", "minutes": 정수|null, "due_date": "YYYY-MM-DD"|null, "priority": "...", "note": "주의점 한 줄"}}],
 "excluded": [{{"id": 정수, "title": "...", "reason": "..."}}],
 "check_before": ["..."], "answer_to_question": "질문이 없으면 빈 문자열"}}"""


def check_need(need: dict) -> dict:
    """추천에 필요한 기본 조건이 있는지 확인한다 (수업의 check_user_need)."""
    missing = []
    if not need.get("minutes"):
        missing.append("지금 쓸 수 있는 시간(분)")
    if need.get("purpose") not in PURPOSES:
        missing.append("용도(학업·업무·생활·건강·전체 중 하나)")
    if missing:
        return {"ok": False, "missing": missing,
                "question": f"추천 전에 {', '.join(missing)}을(를) 알려 주세요. 조건에 따라 추천 순서가 달라집니다."}
    return {"ok": True, "missing": [], "question": ""}


def prefilter(todos: list[dict], need: dict, today: date) -> tuple[list[dict], list[dict]]:
    """필수·제외 조건을 코드로 먼저 적용한다. LLM 이 판단할 필요가 없는 사실 비교이기 때문."""
    keep, out = [], []
    minutes = int(need["minutes"])
    within = need.get("due_within_days")
    excl = [w.strip() for w in need.get("exclude", []) if w.strip()]
    for t in todos:
        reason = None
        if need["purpose"] != "전체" and t.get("category") != need["purpose"]:
            reason = f"용도 불일치 (분류: {t.get('category')})"
        elif t.get("est_minutes") and t["est_minutes"] > minutes:
            reason = f"가용 시간 초과 (예상 {t['est_minutes']}분 > {minutes}분)"
        elif any(w in t["title"] for w in excl):
            reason = f"제외 조건 '{next(w for w in excl if w in t['title'])}' 포함"
        elif within is not None:
            if not t.get("due_date"):
                reason = f"필수 조건(마감 {within}일 이내) 확인 불가 — 마감 없음"
            elif (date.fromisoformat(t["due_date"]) - today).days > within:
                reason = f"필수 조건 불충족 (마감 {t['due_date']}, {within}일 이내 아님)"
        if reason:
            out.append({"id": t["id"], "title": t["title"], "reason": reason, "by": "코드"})
        else:
            keep.append(t)
    return keep, out


def _nums(s: str) -> set[str]:
    """문자열에서 숫자만 뽑아 집합으로 반환합니다 (추천 결과의 숫자 점검용)."""
    return set(re.findall(r"\d+", s))


def allowed_numbers(cands: list[dict], need: dict, today: date) -> set[str]:
    """추천 이유에 나와도 되는 숫자: 후보·조건 데이터 + 오늘 날짜 + 시간 계산 결과(남는 시간, 두 일의 합계).

    처음에는 후보·조건 데이터의 숫자만 허용했더니, 정상 추천의 "오늘(2026-12-01)부터", "남는 20분"(60-40)이
    '근거에 없는 숫자'로 잡혔다(실측 1회차, 오류 수정 로그 #15). 데이터에서 계산한 값은 근거가 있는 숫자로 본다."""
    ok = _nums(json.dumps(cands, ensure_ascii=False) + json.dumps(need, ensure_ascii=False) + today.isoformat())
    m = int(need.get("minutes") or 0)
    mins = [c["est_minutes"] for c in cands if c.get("est_minutes")]
    ok |= {str(m - x) for x in mins if m >= x}
    ok |= {str(a + b) for i, a in enumerate(mins) for b in mins[i + 1:]}
    ok |= {str(m - a - b) for i, a in enumerate(mins) for b in mins[i + 1:] if m >= a + b}
    ok |= {str((date.fromisoformat(c["due_date"]) - today).days) for c in cands if c.get("due_date")}
    return ok


def check_result(res: dict, cands: list[dict], need: dict, code_excluded: list[dict], today: date | None = None) -> list[dict]:
    """추천 결과 점검표 (수업: 조건 적합성·근거성·비교 가능성·최신성·공정성)."""
    by_id = {c["id"]: c for c in cands}
    recs = res.get("recommendations", [])
    rows = []
    bad = [r.get("id") for r in recs if r.get("id") not in by_id]
    total = sum((by_id[r["id"]].get("est_minutes") or 0) for r in recs if r.get("id") in by_id)
    # 합계 검사: 실측 3회차 '선호 조건'(가용 30분)에서 20분+30분=50분을 추천했는데 점검이 ✔로 통과시킨 문제(오류 수정 #17)
    over = total > int(need["minutes"])
    rows.append({"check": "조건 적합성", "ok": not bad and len(recs) <= 2 and not over,
                 "detail": (f"조건을 통과하지 못한 id 추천: {bad}" if bad else
                            f"추천 {len(recs)}개 예상 합계 {total}분이 가용 {need['minutes']}분을 넘음" if over else
                            f"추천 {len(recs)}개 모두 필수·제외 조건 통과 후보 · 예상 합계 {total}분 / 가용 {need['minutes']}분")})
    allowed = allowed_numbers(cands, need, today or date.today())
    unknown = sorted(_nums(" ".join(r.get("reason", "") for r in recs)) - allowed)
    rows.append({"check": "근거성 (추천 이유의 숫자)", "ok": not unknown,
                 "detail": "추천 이유의 숫자가 모두 후보·조건 데이터에 있음" if not unknown else f"데이터에 없는 숫자: {unknown}"})
    seen = {r.get("id") for r in recs} | {e.get("id") for e in res.get("excluded", [])}
    missing = [c["id"] for c in cands if c["id"] not in seen]
    rows.append({"check": "비교 가능성 (모든 후보에 추천/제외 이유)", "ok": not missing,
                 "detail": f"후보 {len(cands)}개 + 코드 제외 {len(code_excluded)}개 모두 이유 있음" if not missing else f"이유 없는 후보: {missing}"})
    fresh = " ".join(res.get("check_before", []))
    ok_fresh = any(w in fresh for w in FRESH_WORDS)
    q = need.get("question", "").strip()
    asked_ex = []
    if q:
        ans = res.get("answer_to_question", "")
        ok_fresh = ok_fresh and ("확인할 수 없" in ans or "알 수 없" in ans)
        # 질문이 코드가 거른 할 일에 관한 것이면, 왜 빠졌는지도 답해야 한다 (오류 수정 #16)
        asked_ex = [e["title"] for e in code_excluded if e["title"].split()[0] in q]
        if asked_ex and "제외" not in ans:
            ok_fresh = False
    rows.append({"check": "최신성", "ok": ok_fresh,
                 "detail": ("확인 사항 안내 있음" + (" · 데이터 밖 질문에 '확인할 수 없음'으로 답함" if q else "")
                            + (f" · 질문한 '{asked_ex[0]}'이 제외된 이유도 답함" if asked_ex else "")) if ok_fresh
                 else ("질문한 할 일이 제외된 이유를 답하지 않음" if asked_ex and "확인할 수 없" in res.get("answer_to_question", "")
                       else "최신 정보 확인 안내 또는 '확인할 수 없음' 답변이 없음")})
    txt = json.dumps(res, ensure_ascii=False)
    hype = [h for h in HYPE if h in txt]
    rows.append({"check": "공정성·과장 방지", "ok": not hype, "detail": "과장 표현 없음" if not hype else f"발견: {hype}"})
    return rows


def recommend(need: dict, today: date | None = None, todos: list[dict] | None = None) -> dict:
    """조건 기반 할 일 추천. todos 를 넘기지 않으면 DB 의 미완료 할 일을 후보로 쓴다."""
    today = today or date.today()
    status = check_need(need)
    if not status["ok"]:  # 정보 부족 → 추천하지 않고 되묻기
        return {"status": "need_more_info", **status, "recommendations": [], "excluded": [], "checks": []}
    todos = todos if todos is not None else db.list_todos(include_done=False)
    slim = [{k: t.get(k) for k in ("id", "title", "due_date", "priority", "category", "est_minutes")} for t in todos]
    cands, code_ex = prefilter(slim, need, today)
    if not cands:  # 조건 충돌 → 억지 추천 금지
        return {"status": "no_match", "message": "지금 조건을 모두 만족하는 할 일이 없습니다. 가용 시간을 늘리거나 조건을 줄여 보세요.",
                "recommendations": [], "excluded": code_ex, "checks": []}
    user = (f"[사용자 조건]\n- 가용 시간: {need['minutes']}분\n- 용도: {need['purpose']}\n"
            f"- 필수: {('마감 ' + str(need['due_within_days']) + '일 이내') if need.get('due_within_days') is not None else '없음'}\n"
            f"- 선호: {', '.join(need.get('prefer', [])) or '없음'}\n- 제외: {', '.join(need.get('exclude', [])) or '없음'}\n"
            f"- 질문: {need.get('question') or '없음'}\n\n"
            # 14주차 실측에서 "통계 과제 마감이 연장됐나요?"에 '통계 과제는 후보 목록에 없다'고만 답한 문제(오류 수정 #16):
            # 코드가 거른 할 일도 이름과 제외 이유만 알려 줘서, 질문이 그 일에 관한 것이면 왜 빠졌는지 설명하게 한다.
            "[코드가 이미 제외한 할 일]\n" + ("\n".join(f"- {e['title']}: {e['reason']}" for e in code_ex) or "- 없음")
            + "\n\n[후보]\n" + "\n".join(json.dumps(c, ensure_ascii=False) for c in cands))
    t0 = time.time()
    res, raw, _ = llm.call_llm_json(user, SYSTEM.format(today=today.isoformat()), retries=1)
    latency = round(time.time() - t0, 2)
    res.setdefault("excluded", [])
    checks = check_result(res, cands, need, code_ex, today)
    cand_ids = {c["id"] for c in cands}
    # LLM 이 코드 제외 할 일을 excluded 에 또 넣어도 한 번만 보이게: LLM 쪽은 후보만 남기고 코드 제외를 붙인다.
    res["excluded"] = [e for e in res["excluded"] if e.get("id") in cand_ids] + code_ex
    db.log_ai("recommend", "w14", user[:2000], raw, True, latency)
    return {"status": "ok", **res, "candidates": len(cands), "checks": checks, "latency": latency}
