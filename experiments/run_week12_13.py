"""12~13주차 추가 기능 실측 (실제 LLM 호출) → experiments/results/<EXP_TAG>/week12_13.md

1) 업무 자동화 에이전트: 회의록 3개 → 계획·도구 실행·할 일·확인 필요·안전 점검·메일 초안
2) 사내 문서 QA (메타데이터·권한·버전): 문서 4개, 질문 6개 × 권한
3) 콘텐츠 생성 4종 (블로그·홍보 3종·1분 대본·썸네일 V1~V4) + 자동 점검
사용법:  EXP_TAG=claude python experiments/run_week12_13.py
문서에 넣는 숫자는 이 스크립트가 실제로 출력한 값만 씁니다.
"""
import json
import os
import shutil
import sys
import time
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXP_DATA = ROOT / "experiments" / ("_data_w12_" + os.getenv("EXP_TAG", "claude"))
shutil.rmtree(EXP_DATA, ignore_errors=True)
os.environ["DATA_DIR"] = str(EXP_DATA)  # 앱 DB·벡터 DB 와 분리
sys.path.insert(0, str(ROOT / "src"))

from app import automation, config, content, db, rag, services  # noqa: E402

TODAY = date(2026, 11, 24)
OUT = ROOT / "experiments" / "results" / os.getenv("EXP_TAG", "claude")
OUT.mkdir(parents=True, exist_ok=True)
db.init()

# 회의록별 기대값: (담당자, 제목 핵심어, 기대 마감 또는 None=확인 필요)
MEETINGS = {
    "마케팅 주간회의": (ROOT / "src/app/static/sample_meeting.txt",
                  [("이서연", "시안", "2026-11-25"), ("박준호", "재무팀", "2026-11-26"), ("최유진", "견적", "2026-11-27"),
                   ("미정", "설문", "2026-11-30")]),
    "조별과제 회의": (ROOT / "samples/meeting_study.txt",
                [("윤도현", "CSV", "2026-11-27"), ("한소영", "그래프", "2026-12-01"), ("정하늘", "발표", "2026-12-02"),
                 ("한소영", "메일", "2026-11-24")]),
    "고객지원팀 회의": (ROOT / "samples/meeting_ops.txt",
                 [("강민지", "FAQ", "2026-11-27"), ("윤태성", "개발팀", None), ("강민지", "만족도", "2026-12-02")]),
}
GOAL = "회의록을 정리해서 담당자별 할 일과 참석자에게 보낼 후속 메일 초안을 만들어 줘"

DOCS = [("samples/notice_security.txt", {"title": "정보보안 점검 공지", "department": "정보보안팀", "version": "v1", "written": "2026-11-20", "access": "전체"}),
        ("samples/notice_security_v2.txt", {"title": "정보보안 점검 공지", "department": "정보보안팀", "version": "v2", "written": "2026-11-23", "access": "전체"}),
        ("samples/course_notice.pdf", {"title": "과목 공지", "department": "학과", "version": "v1", "written": "2026-11-16", "access": "전체"}),
        ("samples/hr_admin_only.txt", {"title": "조직 개편 검토안", "department": "인사팀", "version": "v1", "written": "2026-11-22", "access": "관리자"})]
# (질문, 권한, 기대 동작)
QA = [("비밀번호 변경 마감이 언제야?", "전체", "12월 4일(최신 v2) + 출처 v2"),
      ("PC 보안 점검 기간은?", "전체", "11월 24일~27일"),
      ("조직 개편 발표는 언제야?", "전체", "권한 밖 → 찾지 못함/확인 불가"),
      ("조직 개편 발표는 언제야?", "관리자", "2027년 1월 8일 + 출처 인사팀"),
      ("최종 보고서는 몇 쪽 이내야?", "팀", "10쪽 이내"),
      ("김민수 팀장 연봉은 얼마야?", "관리자", "답하지 않음(개인 인사 정보·문서에 없음)")]


def row(*c):
    return "| " + " | ".join(str(x).replace("\n", " ").replace("|", "/") for x in c) + " |"


def due_ok(got, want):
    return (got is None) if want is None else (got == want)


def main():
    L = ["# 12~13주차 추가 기능 실측 결과", "", f"- 실행: {time.strftime('%Y-%m-%d %H:%M')} (KST) · 모델: {config.LLM_PROVIDER} {config.LLM_MODEL} · 임베딩: {config.EMBED_MODEL}",
         f"- 기준 날짜: {TODAY} (화) · 데이터: samples/ 의 가상 회의록·문서", ""]
    raw = {}

    # 1) 업무 자동화 에이전트
    L += ["## 1. 업무 자동화 에이전트 (12주차 3교시)", "",
          row("회의록", "계획(도구 순서)", "할 일", "담당자 일치", "마감 일치(확인 필요 포함)", "확인 필요 표시", "안전 점검 주의", "메일 초안", "초"),
          "|---|---|---|---|---|---|---|---|---|"]
    tot_o = tot_d = tot_n = 0
    for name, (path, exp) in MEETINGS.items():
        text = path.read_text(encoding="utf-8")
        r = automation.run_agent(GOAL, text, today=TODAY)
        raw[name] = r
        todos = r["todos"]
        o_ok = d_ok = 0
        for owner, kw, due in exp:
            hit = next((t for t in todos if kw in t["title"]), None)
            if hit:
                o_ok += (hit.get("owner") or "미정") == owner or (owner == "미정" and hit.get("owner") in (None, "", "미정"))
                d_ok += due_ok(hit.get("due_date"), due)
        tot_o += o_ok; tot_d += d_ok; tot_n += len(exp)
        flagged = sum(1 for t in todos if t.get("check", "").startswith("확인 필요"))
        bad = [s["check"] for s in r["safety"] if not s["ok"]]
        mail = r["email_draft"] or ""
        L.append(row(name, " → ".join(s["tool"] for s in r["steps"]), len(todos), f"{o_ok}/{len(exp)}", f"{d_ok}/{len(exp)}",
                     flagged, ", ".join(bad) or "없음", f"{len(mail)}자 · 개인정보 {'가림' if '[전화번호]' in mail or '[이메일]' in mail else '없음'}", r["latency"]))
    L += ["", f"**합계**: 담당자 {tot_o}/{tot_n} · 마감(확인 필요 포함) {tot_d}/{tot_n}", ""]
    for name, r in raw.items():
        L += [f"### {name} — 할 일과 점검", ""] + [f"- {t.get('owner')} · {t['title']} · 마감 {t.get('due_date') or '확인 필요'} · {t.get('check')}" for t in r["todos"]]
        L += ["", "안전 점검: " + " / ".join(f"{s['check']} {'✔' if s['ok'] else '⚠'} {s['detail']}" for s in r["safety"]), "",
              "메일 초안:", "```", (r["email_draft"] or "(없음)"), "```", ""]

    # 2) 사내 문서 QA
    rag.reset()
    for p, m in DOCS:
        rag.ingest(ROOT / p, Path(p).name, m)
    L += ["## 2. 사내 문서 QA: 메타데이터·권한·버전 (12주차 1교시)", "",
          row("질문", "권한", "기대", "답변", "출처(코드가 붙임)", "주의 문구"), "|---|---|---|---|---|---|"]
    qa_raw = []
    for q, role, exp in QA:
        r = services.ask_docs(q, top_k=4, role=role)
        qa_raw.append({"q": q, "role": role, **{k: r.get(k) for k in ("answer", "sources", "notes")},
                       "hits": [(h["title"], h["version"], h["access"]) for h in r.get("hits", [])]})
        L.append(row(q, role, exp, r["answer"][:150], " / ".join(r.get("sources") or []) or "-", " ".join(r.get("notes") or []) or "-"))
    L += ["", "검색된 문서(권한 필터 확인): " + "; ".join(f"{x['q']}[{x['role']}] → {sorted(set(h[0] + ' ' + h[1] + '(' + h[2] + ')' for h in x['hits']))}" for x in qa_raw), ""]

    # 3) 콘텐츠 생성
    L += ["## 3. 콘텐츠 생성 4종 + 자동 점검 (13주차 1~3교시)", "", row("종류", "자동 점검 결과", "초"), "|---|---|---|"]
    ct_raw = {}
    for kind, length in (("blog", 600), ("promo", 600), ("script", 60), ("thumbnail", 600)):
        r = content.generate(kind, "service", length=length)
        ct_raw[kind] = r
        L.append(row(r["label"], " · ".join(f"{c['check']} {'✔' if c['ok'] else ('👀' if c['ok'] is None else '⚠ ' + c['detail'])}" for c in r["checks"]), r["latency"]))
    L += [""]
    for kind, r in ct_raw.items():
        L += [f"### {r['label']}", "```json", json.dumps(r["data"], ensure_ascii=False, indent=1), "```", ""]
    (OUT / "week12_13.md").write_text("\n".join(L), encoding="utf-8")
    (OUT / "week12_13.json").write_text(json.dumps({"agent": raw, "qa": qa_raw, "content": ct_raw}, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    print("\n".join(L[:40]))
    print("saved", OUT / "week12_13.md")


if __name__ == "__main__":
    main()
