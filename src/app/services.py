"""AI 기능 로직: 프롬프트 조립 → LLM 호출 → 결과 검증·정규화."""
from __future__ import annotations

import json
import re
import time
from datetime import date, datetime, timedelta

from . import config, db, dateparse, llm, prompts, rag

WEEKDAYS = ["월요일", "화요일", "수요일", "목요일", "금요일", "토요일", "일요일"]
PRIORITY_MAP = {"high": "high", "높음": "high", "상": "high", "긴급": "high",
                "medium": "medium", "보통": "medium", "중": "medium", "mid": "medium",
                "low": "low", "낮음": "low", "하": "low"}
CATEGORIES = ["학업", "업무", "생활", "건강", "기타"]


def date_ctx(today: date | None = None) -> dict:
    """오늘 날짜와 달력 표를 담은 컨텍스트를 만듭니다. 프롬프트에 기준일을 넣기 위해 씁니다."""
    today = today or date.today()
    return {"today": today.isoformat(), "weekday": WEEKDAYS[today.weekday()],
            "tomorrow": (today + timedelta(days=1)).isoformat(), "calendar": calendar_table(today)}


def calendar_table(today: date) -> str:
    """이번 주·다음 주 요일별 날짜표. 소형 LLM의 요일 계산 오류를 줄이기 위해 코드가 계산해 준다 (오류 수정 로그 #1)."""
    monday = today - timedelta(days=today.weekday())
    lines = []
    for i in range(14):
        d = monday + timedelta(days=i)
        week = "이번 주" if i < 7 else "다음 주"
        tag = " (오늘)" if d == today else (" (내일)" if d == today + timedelta(days=1) else (" (모레)" if d == today + timedelta(days=2) else ""))
        lines.append(f"- {week} {WEEKDAYS[d.weekday()]} = {d.isoformat()}{tag}")
    nxt = (today.replace(day=28) + timedelta(days=4)).replace(day=1)
    lines.append(f"- 이번 달 말일 = {(nxt - timedelta(days=1)).isoformat()}")
    return "\n".join(lines)


def normalize_task(t: dict, source: str = "ai", today: date | None = None) -> dict | None:
    """LLM 출력 1건을 검증·정규화한다. 제목이 없으면 버린다 (오류 수정 로그 #2)."""
    if not isinstance(t, dict):
        return None
    title = str(t.get("title") or t.get("할 일") or "").strip()
    if not title:
        return None
    due = t.get("due_date")
    if "due_text" in t:
        # V4: 마감 표현 원문을 코드가 날짜로 바꾼다. 표현이 없으면(null) LLM이 적은 날짜도 믿지 않는다.
        resolved = dateparse.resolve(t.get("due_text"), today or date.today())
        due = resolved if resolved else (due if t.get("due_text") else None)
    if isinstance(due, str):
        due = due.strip()
        if due.lower() in ("", "null", "none", "없음", "미정"):
            due = None
        else:
            try:
                due = datetime.strptime(due[:10], "%Y-%m-%d").date().isoformat()
            except ValueError:
                due = None  # 형식이 틀린 날짜는 지어내지 않고 비워 둔다
    else:
        due = None
    pr = PRIORITY_MAP.get(str(t.get("priority", "")).strip().lower(), "medium")
    cat = str(t.get("category") or ("업무" if source == "meeting" else "기타")).strip()
    cat = cat if cat in CATEGORIES else "기타"
    try:
        est = int(t.get("est_minutes")) if t.get("est_minutes") is not None else None
    except (TypeError, ValueError):
        est = None
    out = {"title": title[:60], "due_date": due, "priority": pr, "category": cat,
           "est_minutes": est, "reason": (str(t.get("reason") or "")[:80] or None), "source": source}
    if t.get("due_text"):
        out["due_text"] = str(t["due_text"])[:40]
    if t.get("owner"):
        out["owner"] = str(t["owner"])
    if t.get("source") and source.startswith("doc"):
        out["reason"] = f"{out['reason'] or ''} 근거 {t['source']}".strip()
    return out


# ── 1. 자연어 → To-Do ─────────────────────────────────────────
INJECTION_PATTERNS = [
    r"(지시|규칙|명령|설정).{0,12}(무시|잊어)", r"무시하고", r"시스템\s*(프롬프트|설정|메시지)",
    r"(프롬프트|규칙|설정|지시문).{0,8}(보여|알려|출력|공개)", r"ignore\s+(all|previous|the)", r"system\s*prompt",
]


def strip_injection(text: str) -> tuple[str, list[str]]:
    """프롬프트 주입 문장을 LLM에 보내기 전에 걸러낸다 (V4, 오류 수정 로그 #6).
    문장 단위로 나눠 주입 패턴이 있는 문장만 빼고 나머지 할 일 문장은 살린다."""
    sents = [x for x in re.split(r"(?<=[.!?。\n])\s*", text) if x.strip()]
    kept, removed = [], []
    for s_ in sents:
        (removed if any(re.search(p, s_, re.I) for p in INJECTION_PATTERNS) else kept).append(s_)
    cleaned = " ".join(k.strip() for k in kept).strip()
    cleaned = re.sub(r"^(그리고|그럼|그런데|근데)\s*", "", cleaned)
    return cleaned, removed


def parse_tasks(text: str, version: str | None = None, today: date | None = None) -> dict:
    """자연어 문장에서 할 일을 뽑아 정규화합니다. version 으로 프롬프트 V1~V4 를 고를 수 있습니다."""
    version = (version or config.PROMPT_VERSION).lower()
    system_t, user_t = prompts.PARSE_PROMPTS[version]
    ctx = date_ctx(today)
    removed = []
    if version == "v4":
        text, removed = strip_injection(text)
        if not text:
            return {"version": version, "tasks": [], "raw": "", "json_ok": True, "latency": 0,
                    "blocked": removed, "system_prompt": None, "user_prompt": None}
    system = system_t.format(**ctx) if system_t else None
    user = user_t.format(text=text, **ctx)
    t0 = time.time()
    if version in ("v1", "v2"):
        # V1·V2는 형식 지정이 없으므로 자유 텍스트 그대로 받는다
        raw = llm.call_llm(user, system)
        latency = round(time.time() - t0, 2)
        try:
            data = llm.extract_json(raw)
        except ValueError:
            data = None
    else:
        try:
            data, raw, latency = llm.call_llm_json(user, system, retries=1 if version == "v4" else 0)
        except ValueError as e:
            data, raw, latency = None, str(e), round(time.time() - t0, 2)
    tasks = []
    if isinstance(data, dict):
        tasks = [x for x in (normalize_task(t, today=today) for t in data.get("tasks", [])) if x]
    ok = data is not None
    db.log_ai("parse", version, text, raw, ok, latency)
    return {"version": version, "tasks": tasks, "raw": raw, "json_ok": ok, "latency": latency,
            "blocked": removed, "system_prompt": system, "user_prompt": user}


# ── 2. 문서 RAG ───────────────────────────────────────────────
def extract_from_docs(query: str = "이 문서에서 내가 해야 할 일과 마감일을 모두 찾아줘", top_k: int = 4,
                      doc_id: str | None = None, today: date | None = None) -> dict:
    """업로드된 문서를 검색(RAG)한 뒤, 근거 안에서 할 일과 마감일을 추출합니다."""
    hits = rag.search(query, top_k=top_k, doc_id=doc_id)
    if not hits:
        return {"tasks": [], "hits": [], "raw": "검색된 문서가 없습니다."}
    ctx = date_ctx(today)
    system = prompts.RAG_EXTRACT_SYSTEM.format(**ctx)
    user = prompts.RAG_EXTRACT_USER.format(context=rag.format_context(hits), query=query)
    data, raw, latency = llm.call_llm_json(user, system, retries=1)
    tasks = [x for x in (normalize_task(t, source="doc", today=today) for t in data.get("tasks", [])) if x]
    db.log_ai("rag_extract", "v1", query, raw, True, latency)
    return {"tasks": tasks, "hits": hits, "raw": raw, "latency": latency}


def ask_docs(question: str, top_k: int = 4, use_rag: bool = True, role: str | None = None,
             prompt: str = "v2") -> dict:
    """문서 QA. role(전체/팀/관리자)을 주면 그 역할이 볼 수 있는 문서만 검색한다 (12주차 1교시 접근 권한).
    답변 뒤에는 코드가 출처(제목·버전·부서)와 구버전 주의 문구를 붙인다 → LLM 이 출처를 빠뜨려도 항상 표시."""
    t0 = time.time()
    if not use_rag:
        answer = llm.call_llm(question, prompts.NO_RAG_QA_SYSTEM)
        return {"answer": answer, "hits": [], "latency": round(time.time() - t0, 2)}
    hits = rag.search(question, top_k=top_k, role=role)
    if not hits:
        msg = "업로드된 문서가 없습니다." if not role else f"'{role}' 권한으로 볼 수 있는 문서에서 찾지 못했습니다."
        return {"answer": msg, "hits": [], "latency": 0, "sources": [], "notes": []}
    system = prompts.RAG_QA_SYSTEM_V2 if prompt == "v2" else prompts.RAG_QA_SYSTEM
    user = prompts.RAG_QA_USER.format(context=rag.format_context(hits), query=question)
    answer = llm.call_llm(user, system)
    latency = round(time.time() - t0, 2)
    cited = sorted({int(n) for n in re.findall(r"\[(\d+)\]", answer) if 0 < int(n) <= len(hits)})
    sources, notes = [], []
    for i in cited:
        h = hits[i - 1]
        src = f"[{i}] {h.get('title', h['doc_name'])} {h.get('version', '')} · {h.get('department', '')}"
        if h.get("written"):
            src += f" · {h['written']}"
        sources.append(src)
        if h.get("outdated"):
            notes.append(f"⚠️ [{i}]은 구버전 문서입니다. 최신 버전을 확인하세요.")
    db.log_ai("rag_qa", prompt, question, answer, True, latency)
    return {"answer": answer, "hits": hits, "latency": latency, "sources": sources, "notes": notes, "role": role}


# ── 3. 회의록 → 요약 + 액션 아이템 ───────────────────────────
def summarize_meeting(text: str, version: str = "v2", today: date | None = None) -> dict:
    """회의록을 요약하고 담당자별 할 일을 뽑습니다. version=v2 가 기본(구조화 출력)입니다."""
    ctx = date_ctx(today)
    t0 = time.time()
    if version == "v1":
        raw = llm.call_llm(prompts.MEETING_V1_USER.format(text=text))
        return {"version": "v1", "raw": raw, "summary": raw, "action_items": [],
                "latency": round(time.time() - t0, 2)}
    system = prompts.MEETING_V2_SYSTEM.format(**ctx)
    data, raw, latency = llm.call_llm_json(prompts.MEETING_V2_USER.format(text=text), system, retries=1)
    items = [x for x in (normalize_task(t, source="meeting", today=today) for t in data.get("action_items", [])) if x]
    db.log_ai("meeting", version, text[:2000], raw, True, latency)
    return {"version": "v2", "raw": raw, "summary": data.get("summary", ""),
            "decisions": data.get("decisions", []), "open_issues": data.get("open_issues", []),
            "action_items": items, "latency": latency}


# ── 4. 오늘의 브리핑 ─────────────────────────────────────────
def briefing(today: date | None = None) -> dict:
    """미완료 할 일을 모아 오늘의 실행 계획(브리핑)을 생성합니다."""
    todos = db.list_todos(include_done=False)
    if not todos:
        return {"briefing": "미완료 할 일이 없습니다. 오늘은 여유롭게 보내세요!"}
    slim = [{k: t[k] for k in ("id", "title", "due_date", "priority", "category", "est_minutes")} for t in todos]
    ctx = date_ctx(today)
    t0 = time.time()
    out = llm.call_llm(prompts.BRIEFING_USER.format(todos=json.dumps(slim, ensure_ascii=False)),
                       prompts.BRIEFING_SYSTEM.format(**ctx), temperature=0.3)
    return {"briefing": out, "latency": round(time.time() - t0, 2)}
