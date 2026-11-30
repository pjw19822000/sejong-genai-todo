"""13주차: 콘텐츠 생성 서비스 (1교시 블로그·마케팅, 2교시 영상 스크립트, 3교시 썸네일 프롬프트)
+ 14주차 1교시: 상품 설명 자동 생성 → 내 서비스의 '상세 소개(상품 설명 형식)' + 근거 대조·자동 수정.

수업의 입력값 설계(대상·목적·톤·출력 형식)를 그대로 받고, 생성 결과는 코드가 먼저 점검한다
(대상 적합성·사실성·형식·톤·윤리 / 명확성·길이·안전성 / 주제 적합·가독성·저작권).
사실의 근거는 두 가지 중 하나만 쓴다 → 근거에 없는 숫자·기능을 만들면 '사실성' 점검에서 걸린다.
  - service: docs/service_facts.md (내 프로젝트 소개용 사실 자료)
  - week:    이번 주 완료한 할 일 목록 (주간 회고 글)
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

from . import config, db, llm

FACTS_PATH = config.ROOT / "docs" / "service_facts.md"
KINDS = {"blog": "블로그 글", "promo": "홍보 문구(SNS·문자·포스터 3종)", "script": "1분 영상 대본(장면별)",
         "thumbnail": "썸네일 이미지 프롬프트 V1~V4", "detail": "서비스 상세 소개 (상품 설명 형식)"}
# 14주차 1교시: 상세 소개의 '사용 전 확인할 점'에 꼭 남아야 하는 불리한 정보 (수업의 '한글 각인 없음'에 해당)
CAUTION_KEYS = [("확인", "제안"), ("STT", "음성"), ("로그인", "여러 사용자", "SQLite"), ("휴대폰", "모바일")]
HYPE = ["100% 보장", "무조건", "완벽한", "최고의", "세계 최초", "절대 실패", "기적", "보장합니다", "1위"]

BASE_SYSTEM = """당신은 서비스 소개 콘텐츠를 쓰는 카피라이터입니다.
[반드시 지킬 규칙]
- 사실(기능·숫자·결과)은 아래 [근거 자료]에 있는 것만 씁니다. 근거에 없는 숫자·기능·수상·사용자 수를 만들지 않습니다.
- 과장 표현(무조건, 완벽한, 최고의, 100% 보장, 1위 등)을 쓰지 않습니다. 근거에 있는 '정확도 100%' 같은 실험 수치는 '테스트 조건'과 함께만 씁니다.
- 대상: {audience} / 목적: {purpose} / 톤: {tone}
[근거 자료]
{facts}
"""

FORMATS = {
    "blog": """블로그 글을 JSON 하나로 출력합니다.
{{"title": "제목(30자 이내)", "intro": "도입 2~3문장(문제 공감)", "sections": [{{"heading": "소제목", "body": "3~4문장"}}] (3개),
 "closing": "마무리 + 행동 유도 1~2문장", "hashtags": ["#..."] (3~5개)}}
전체 본문은 {length}자 안팎.""",
    "promo": """채널별 홍보 문구 3종을 JSON 하나로 출력합니다.
{{"variants": [{{"channel": "SNS", "text": "100자 이내, 해시태그 2개 포함"}}, {{"channel": "문자", "text": "70자 이내, 이모지 없이"}},
 {{"channel": "포스터", "headline": "15자 이내 큰 제목", "sub": "30자 이내 부제"}}]}}""",
    "script": """{length}초 분량의 유튜브 쇼츠/소개 영상 대본을 장면별로 JSON 하나로 출력합니다.
말하듯 쉬운 문장(한 문장 25자 안팎), 첫 장면 3초 안에 문제 제기, 마지막 장면은 행동 유도.
장면마다 narration 글자 수(띄어쓰기 포함)는 seconds × 4자 이내로 맞춥니다 (예: 10초 → 40자 이내). 넘치면 장면 시간을 늘리거나 문장을 줄입니다.
{{"title": "영상 제목", "scenes": [{{"no": 1, "seconds": 정수, "visual": "화면에 보일 것", "narration": "읽을 대사", "caption": "자막 15자 이내"}}]}}
scenes 의 seconds 합계는 {length}초에 맞춥니다 (4~6장면).""",
    "thumbnail": """썸네일 이미지 생성 프롬프트를 V1→V4 로 한 단계씩 조건을 더하며 개선해 JSON 하나로 출력합니다 (수업의 v1~v4 방법).
- V1: 주제만
- V2: V1 + 대상·목적
- V3: V2 + 스타일·색감·구도·비율(16:9)
- V4: V3 + 제외 조건(이미지 안의 글자, 실존 인물 얼굴, 브랜드 로고·캐릭터 금지) — 글자는 나중에 사람이 편집 툴로 넣는다
{{"versions": [{{"version": "V1", "prompt_ko": "...", "prompt_en": "...", "added": "이번에 추가한 조건"}}, ... V4 까지],
 "headline_text": "나중에 사람이 얹을 썸네일 글자 12자 이내"}}""",
    "detail": """온라인 서비스 상세 페이지의 소개문을 상품 설명 형식으로 JSON 하나로 출력합니다 (14주차 1교시).
근거 자료에 없는 장점·효과(예: '생산성 2배', '스트레스 감소')는 쓰지 않습니다. '사용 전 확인할 점'(불리한 정보)은 빠짐없이 남깁니다.
{{"one_line": "한 줄 요약(40자 이내)", "benefits": ["핵심 장점 1", "핵심 장점 2", "핵심 장점 3"],
 "detail": "상세 설명 3~5문장", "before_use": ["사용 전 확인할 점", ...]}}""",
}

GROUND_SYSTEM = """당신은 상세 페이지 문장을 근거 자료와 대조하는 검수자입니다.
[근거 자료]에 직접 쓰여 있거나 그대로 요약한 문장만 '근거 있음'입니다. 그럴듯해도 자료에 없는 효과·감정·수치는 '근거 없음'입니다.
[근거 자료]
{facts}
출력은 JSON 하나: {{"rows": [{{"field": "benefits|detail|one_line", "sentence": "검사한 문장", "grounded": true|false, "evidence": "근거 자료의 해당 줄 또는 빈 문자열", "why": "근거 없음일 때 이유"}}]}}"""

FIX_SYSTEM = """당신은 상세 페이지 편집자입니다. [근거 없음 문장]을 지우거나 [근거 자료]에 있는 사실로만 고쳐 씁니다.
다른 문장과 '사용 전 확인할 점'은 그대로 둡니다. 같은 JSON 형식으로만 출력합니다.
[근거 자료]
{facts}"""


def load_facts(source: str) -> str:
    """콘텐츠의 근거 자료를 읽는다."""
    if source == "week":
        done = [t for t in db.list_todos(include_done=True) if t.get("done")]
        if not done:
            raise ValueError("완료한 할 일이 없어 주간 회고 글을 만들 수 없습니다.")
        return "이번 주 완료한 할 일:\n" + "\n".join(f"- {t['title']} (분류: {t['category']}, 마감 {t['due_date'] or '없음'})"
                                              for t in done[:30])
    return FACTS_PATH.read_text(encoding="utf-8")


def _all_text(kind: str, data) -> str:
    """점검용으로 결과 안의 '글자 값'만 이어 붙인다.

    처음에는 JSON 전체를 문자열로 만들어 검사했더니, 대본의 장면 번호(no)·장면 길이(seconds) 같은
    구조용 숫자까지 '근거에 없는 숫자'로 잡혔다(실측: 10, 11). 그래서 문자열 값만 모은다.
    """
    if isinstance(data, dict):
        return "\n".join(_all_text(kind, v) for v in data.values())
    if isinstance(data, list):
        return "\n".join(_all_text(kind, v) for v in data)
    return data if isinstance(data, str) else ""


def check_content(kind: str, data: dict, facts: str, length: int) -> list[dict]:
    """생성 결과 자동 점검. 사람 확인이 필요한 항목(톤·대상 적합성)은 '사람 확인'으로 남긴다."""
    text = _all_text(kind, data)
    rows = []
    hype = [h for h in HYPE if h in text]
    rows.append({"check": "윤리·과장 표현", "ok": not hype, "detail": "과장 표현 없음" if not hype else f"발견: {', '.join(hype)}"})
    # 사실성: 결과에 나온 숫자(연도·퍼센트·개수)가 근거 자료에도 있는지
    nums = set(re.findall(r"\d+(?:\.\d+)?%?", text)) - {str(length)}
    allowed = set(re.findall(r"\d+(?:\.\d+)?%?", facts)) | {"1", "2", "3", "4", "5", "6", "16", "9", "12", "15", "25", "30", "70", "100"}
    unknown = sorted(n for n in nums if n not in allowed)
    rows.append({"check": "사실성(숫자)", "ok": not unknown,
                 "detail": "모든 숫자가 근거 자료에 있음" if not unknown else f"근거에 없는 숫자: {', '.join(unknown[:6])}"})
    if kind == "blog":
        ok = bool(data.get("title")) and len(data.get("sections", [])) >= 3 and bool(data.get("closing"))
        body = len(data.get("intro", "")) + sum(len(s.get("body", "")) for s in data.get("sections", [])) + len(data.get("closing", ""))
        rows.append({"check": "형식", "ok": ok, "detail": f"제목·도입·소제목 {len(data.get('sections', []))}개·마무리"})
        rows.append({"check": "길이", "ok": 0.6 * length <= body <= 1.5 * length, "detail": f"본문 {body}자 (목표 {length}자)"})
    elif kind == "promo":
        v = {x.get("channel"): x for x in data.get("variants", [])}
        sns, sms = v.get("SNS", {}).get("text", ""), v.get("문자", {}).get("text", "")
        rows.append({"check": "형식", "ok": {"SNS", "문자", "포스터"} <= set(v), "detail": f"채널: {', '.join(v) or '없음'}"})
        rows.append({"check": "길이", "ok": len(sns) <= 100 and len(sms) <= 70, "detail": f"SNS {len(sns)}자/100 · 문자 {len(sms)}자/70"})
    elif kind == "script":
        sc = data.get("scenes", [])
        total = sum(int(s.get("seconds") or 0) for s in sc)
        long_ = [s["no"] for s in sc if len(s.get("narration", "")) > 4.2 * int(s.get("seconds") or 1) + 8]
        rows.append({"check": "형식", "ok": 4 <= len(sc) <= 6, "detail": f"장면 {len(sc)}개"})
        rows.append({"check": "길이", "ok": abs(total - length) <= 5, "detail": f"장면 합계 {total}초 (목표 {length}초)"})
        rows.append({"check": "명확성(읽기 속도)", "ok": not long_,
                     "detail": "모든 장면이 초당 약 4자 이내" if not long_ else f"대사가 긴 장면: {long_}"})
    elif kind == "thumbnail":
        vs = data.get("versions", [])
        v4 = (vs[-1].get("prompt_ko", "") + vs[-1].get("prompt_en", "")) if vs else ""
        excl = all(any(k in v4 for k in ks) for ks in (("글자", "text"), ("인물", "face", "people"), ("로고", "logo")))
        rows.append({"check": "형식", "ok": [x.get("version") for x in vs] == ["V1", "V2", "V3", "V4"], "detail": f"{len(vs)}개 버전"})
        rows.append({"check": "저작권·초상권(V4 제외 조건)", "ok": excl, "detail": "글자·인물·로고 제외 조건 포함" if excl else "제외 조건 누락"})
    elif kind == "detail":
        ok = bool(data.get("one_line")) and len(data.get("benefits", [])) == 3 and bool(data.get("detail")) and bool(data.get("before_use"))
        rows.append({"check": "형식", "ok": ok, "detail": f"요약·장점 {len(data.get('benefits', []))}개·상세·확인할 점 {len(data.get('before_use', []))}개"})
        bu = " ".join(data.get("before_use", []))
        miss = [ks[0] for ks in CAUTION_KEYS if not any(k in bu for k in ks)]
        rows.append({"check": "주의사항 유지 (불리한 정보)", "ok": not miss,
                     "detail": "근거 자료의 한계 4가지가 모두 남음" if not miss else f"빠진 확인 사항: {', '.join(miss)}"})
        rows.append({"check": "정확성 (서비스 이름)", "ok": "AI To-Do 비서" in text or "To-Do" in text, "detail": "서비스 이름 포함 여부"})
    rows.append({"check": "대상 적합성·톤", "ok": None, "detail": "사람 확인 (코드로 판단하지 않음)"})
    return rows


def ground_and_fix(data: dict, facts: str) -> tuple[dict, list[dict], list[dict]]:
    """14주차 1교시: 문장별 근거 대조 → 근거 없는 문장이 있으면 한 번 고쳐 쓰고 다시 대조한다.
    돌려주는 값: (최종 결과, 1차 대조표, 수정 기록[수정 전 → 이유 → 수정 후])."""
    target = {k: data.get(k) for k in ("one_line", "benefits", "detail")}
    g, _, _ = llm.call_llm_json(json.dumps(target, ensure_ascii=False), GROUND_SYSTEM.format(facts=facts), retries=1)
    rows = g.get("rows", [])
    bad = [r for r in rows if r.get("grounded") is False]
    if not bad:
        return data, rows, []
    ask = ("[원본]\n" + json.dumps(data, ensure_ascii=False) + "\n[근거 없음 문장]\n"
           + "\n".join(f"- {r.get('sentence')} (이유: {r.get('why')})" for r in bad))
    fixed, _, _ = llm.call_llm_json(ask, FIX_SYSTEM.format(facts=facts), retries=1)
    g2, _, _ = llm.call_llm_json(json.dumps({k: fixed.get(k) for k in ("one_line", "benefits", "detail")}, ensure_ascii=False),
                                 GROUND_SYSTEM.format(facts=facts), retries=1)
    still = {r.get("sentence") for r in g2.get("rows", []) if r.get("grounded") is False}
    log = [{"before": r.get("sentence"), "why": r.get("why"), "after_check": "재대조 후에도 근거 없음" if still else "재대조 통과"}
           for r in bad]
    return fixed, rows, log


def generate(kind: str, source: str = "service", audience: str = "일과 학업을 함께 하는 직장인 학생",
             purpose: str = "서비스 소개와 사용 유도", tone: str = "친근하지만 신뢰감 있게", length: int = 600) -> dict:
    """콘텐츠 1종 생성 + 자동 점검."""
    if kind not in KINDS:
        raise ValueError(f"kind 는 {', '.join(KINDS)} 중 하나입니다.")
    facts = load_facts(source)
    if kind == "script":
        length = length if length <= 180 else 60
    system = BASE_SYSTEM.format(audience=audience, purpose=purpose, tone=tone, facts=facts)
    t0 = time.time()
    data, raw, _ = llm.call_llm_json(FORMATS[kind].format(length=length), system, retries=1)
    latency = round(time.time() - t0, 2)
    extra = {}
    if kind == "detail":  # 14주차 1교시: 근거 대조 → 자동 수정 → 재점검
        first_checks = check_content(kind, data, facts, length)
        fixed, ground, fixes = ground_and_fix(data, facts)
        extra = {"draft": data, "draft_checks": first_checks, "grounding": ground, "fixes": fixes}
        data = fixed
        latency = round(time.time() - t0, 2)
    checks = check_content(kind, data, facts, length)
    db.log_ai("content", kind, f"{source}|{audience}|{purpose}|{tone}|{length}", raw, True, latency)
    return {"kind": kind, "label": KINDS[kind], "source": source, "data": data, "checks": checks, "latency": latency, **extra}
