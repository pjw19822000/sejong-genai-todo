"""12주차 2·3교시: 회의록 품질 점검 + 업무 자동화 에이전트.

수업 흐름 그대로:  사용자 목표 입력 → 작업 분해(계획) → 도구 함수 실행 → 안전 점검 → 사용자 확인
- 계획은 LLM 이 '정해진 도구 목록' 안에서만 고르고, 코드가 순서를 검증한다 (없는 도구·안전 점검 누락 방지).
- 도구 4개: summarize_meeting(회의 요약) · extract_todos(담당자별 할 일) · draft_email(후속 메일 초안) · safety_check(안전 점검)
- 결과는 '제안'일 뿐: 할 일은 사용자가 고른 것만 저장하고, 메일은 절대 보내지 않고 초안만 보여 준다.
"""
from __future__ import annotations

import re
import time
from datetime import date

from . import db, llm, services

TOOLS = {
    "summarize_meeting": "회의 내용을 요약·결정사항·미결 안건으로 정리",
    "extract_todos": "담당자·할 일·마감일을 표로 정리 (마감이 불명확하면 '확인 필요')",
    "draft_email": "회의 결과를 참석자에게 알리는 후속 메일 초안 작성 (발송하지 않음)",
    "safety_check": "개인정보·임의 날짜·자동 발송 여부를 점검",
}
NEEDS = {"extract_todos": "summarize_meeting", "draft_email": "summarize_meeting"}  # 도구 간 의존 관계

PLAN_SYSTEM = """당신은 업무 자동화 에이전트의 계획 담당입니다.
사용자 목표를 작은 작업 단계로 나누고, 각 단계에 아래 도구 중 하나만 배정합니다.
[도구]
{tools}
규칙:
- 목표에 필요한 도구만 고르고, 의존 순서(요약 → 할 일/메일)를 지킵니다.
- 마지막 단계는 반드시 safety_check 입니다.
- 목록에 없는 도구 이름을 만들지 않습니다.
JSON 하나만 출력: {{"steps": [{{"name": "단계 이름", "tool": "도구", "why": "이 단계가 필요한 이유 한 줄"}}]}}"""

EMAIL_SYSTEM = """당신은 회의 후속 메일 초안을 쓰는 비서입니다.
- 회의 요약·결정사항·담당자별 할 일에 있는 내용만 씁니다. 없는 날짜·숫자·사람을 만들지 않습니다.
- 마감이 '확인 필요'인 항목은 '일정 확인 필요'로 적습니다.
- 제목 1줄 + 본문(인사, 결정사항, 담당자별 할 일 목록, 확인 필요 사항, 맺음) 형식, 12줄 이내.
- 받는 사람 이메일 주소·전화번호는 쓰지 않습니다.
출력 형식:
제목: ...
본문:
..."""

PII_PATTERNS = [(r"[\w.+-]+@[\w-]+\.[\w.]+", "[이메일]"), (r"01[016789]-?\d{3,4}-?\d{4}", "[전화번호]"),
                (r"\d{6}-?[1-4]\d{6}", "[주민번호]")]


# ── 12주차 2교시: 회의록 품질 점검 (담당자·마감일·누락·추측) ─────────────
def check_meeting(result: dict, source_text: str) -> list[dict]:
    """회의록 결과를 원문과 대조해 점검한다. 사람이 최종 확인할 항목을 코드가 먼저 표시해 준다."""
    checks = []
    for it in result.get("action_items", []):
        owner, due_text = it.get("owner") or "미정", it.get("due_text")
        issues = []
        if owner in ("", "미정"):
            issues.append("담당자 확인 필요")
        elif owner not in source_text:
            issues.append(f"담당자 '{owner}'가 원문에 없음(추측 가능성)")
        if not due_text and not it.get("due_date"):
            issues.append("마감일 확인 필요")
        elif due_text and due_text.replace("까지", "").strip() not in source_text:
            issues.append(f"마감 표현 '{due_text}'가 원문에 없음")
        checks.append({"item": it["title"], "owner": owner, "due": it.get("due_date") or "확인 필요",
                       "ok": not issues, "issues": issues})
    return checks


# ── 12주차 3교시: 업무 자동화 에이전트 ─────────────────────────────
def plan(goal: str) -> tuple[list[dict], str]:
    """LLM 으로 작업 분해 → 코드로 검증·보정. (단계 목록, 계획 방식)"""
    tools = "\n".join(f"- {k}: {v}" for k, v in TOOLS.items())
    method = "llm"
    try:
        data, _, _ = llm.call_llm_json(f"[사용자 목표]\n{goal}", PLAN_SYSTEM.format(tools=tools), retries=1)
        steps = [s for s in data.get("steps", []) if isinstance(s, dict) and s.get("tool") in TOOLS]
    except Exception:  # noqa: BLE001 — 계획 실패 시 기본 계획으로 (서비스가 멈추지 않게)
        steps, method = [], "기본 계획(LLM 실패)"
    if not steps:
        steps = [{"name": "회의 요약", "tool": "summarize_meeting", "why": "기본 계획"},
                 {"name": "할 일 정리", "tool": "extract_todos", "why": "기본 계획"}]
        method = method if method != "llm" else "기본 계획(빈 계획)"
    # 코드 보정 1) 의존 도구가 앞에 없으면 끼워 넣기  2) 중복 제거  3) safety_check 는 맨 끝에 한 번만
    fixed, seen = [], set()
    for s in steps:
        if s["tool"] == "safety_check" or s["tool"] in seen:
            continue
        need = NEEDS.get(s["tool"])
        if need and need not in seen:
            fixed.append({"name": "회의 요약", "tool": need, "why": f"{s['tool']} 에 필요해 자동 추가"})
            seen.add(need)
        fixed.append(s)
        seen.add(s["tool"])
    fixed.append({"name": "안전 점검", "tool": "safety_check", "why": "자동 발송·개인정보·임의 날짜 점검 (항상 마지막)"})
    return fixed, method


def mask_pii(text: str) -> tuple[str, int]:
    """이메일·전화번호·주민번호를 가린다. (가린 텍스트, 가린 개수)"""
    n = 0
    for pat, rep in PII_PATTERNS:
        text, k = re.subn(pat, rep, text)
        n += k
    return text, n


def safety_check(meeting_text: str, todos: list[dict], email: str | None) -> list[dict]:
    """수업의 안전 기준 점검표: 자동 발송 금지, 개인정보, 임의 일정 생성, 사용자 확인."""
    rows = [{"check": "자동 발송", "ok": True, "detail": "메일은 초안만 만들고 발송 기능은 없음 (사용자가 직접 복사해 발송)"}]
    if email is not None:
        _, n = mask_pii(email)
        rows.append({"check": "개인정보", "ok": n == 0,
                     "detail": "메일 초안에 이메일·전화번호 없음" if n == 0 else f"{n}개를 [이메일]/[전화번호]로 가림"})
    invented = [t["title"] for t in todos if t.get("due_text") and t["due_text"].replace("까지", "").strip() not in meeting_text]
    unknown = [t["title"] for t in todos if not t.get("due_date")]
    rows.append({"check": "임의 일정", "ok": not invented,
                 "detail": "모든 마감 표현이 회의 원문에 있음" if not invented else f"원문에 없는 마감: {', '.join(invented)}"})
    rows.append({"check": "확인 필요", "ok": True,
                 "detail": f"마감일 '확인 필요' {len(unknown)}건: {', '.join(unknown) or '없음'}"})
    rows.append({"check": "사용자 확인", "ok": True, "detail": "할 일은 체크한 항목만 저장 · 저장 전 수정 가능"})
    return rows


def run_agent(goal: str, meeting_text: str, today: date | None = None) -> dict:
    """계획 → 도구 실행 → 안전 점검. 각 단계의 상태·소요 시간을 기록해 화면에 보여 준다."""
    t_all = time.time()
    steps, method = plan(goal)
    meeting_text, removed = services.strip_injection(meeting_text)  # 주입 문장은 도구에 넘기기 전에 제거
    state: dict = {"summary": None, "todos": [], "email": None}
    log = []
    for s in steps:
        t0 = time.time()
        try:
            if s["tool"] == "summarize_meeting":
                m = services.summarize_meeting(meeting_text, "v2", today=today)
                m["checks"] = check_meeting(m, meeting_text)
                state["summary"] = m
                out = f"요약 + 결정 {len(m.get('decisions', []))}개 · 미결 {len(m.get('open_issues', []))}개"
            elif s["tool"] == "extract_todos":
                todos = state["summary"]["action_items"]
                checks = {c["item"]: c for c in state["summary"]["checks"]}
                for t in todos:
                    t["check"] = "확인 필요: " + ", ".join(checks[t["title"]]["issues"]) if not checks[t["title"]]["ok"] else "통과"
                state["todos"] = todos
                out = f"할 일 {len(todos)}개 (확인 필요 {sum(1 for t in todos if t['check'] != '통과')}개)"
            elif s["tool"] == "draft_email":
                m = state["summary"]
                ctx = {"summary": m.get("summary"), "decisions": m.get("decisions"),
                       "todos": [{"담당": t.get("owner"), "할 일": t["title"], "마감": t.get("due_date") or "확인 필요"}
                                 for t in m["action_items"]], "open_issues": m.get("open_issues")}
                raw = llm.call_llm(f"[회의 정리 결과]\n{ctx}", EMAIL_SYSTEM)
                state["email"], _ = mask_pii(raw.strip())
                out = f"메일 초안 {len(state['email'])}자 (발송 안 함)"
            else:  # safety_check
                state["safety"] = safety_check(meeting_text, state["todos"] or (state["summary"] or {}).get("action_items", []),
                                               state["email"])
                bad = [r for r in state["safety"] if not r["ok"]]
                out = "모두 통과" if not bad else f"주의 {len(bad)}건"
            log.append({**s, "status": "완료", "output": out, "sec": round(time.time() - t0, 1)})
        except Exception as e:  # noqa: BLE001 — 한 단계가 실패해도 나머지 결과는 보여 준다
            log.append({**s, "status": "실패", "output": f"{type(e).__name__}: {e}"[:120], "sec": round(time.time() - t0, 1)})
    db.log_ai("agent", method, goal + "\n" + meeting_text[:1500], str(log), all(x["status"] == "완료" for x in log),
              round(time.time() - t_all, 2))
    return {"goal": goal, "plan_method": method, "steps": log, "summary": state["summary"], "todos": state["todos"],
            "email_draft": state["email"], "safety": state.get("safety", []), "blocked": removed,
            "latency": round(time.time() - t_all, 2)}
