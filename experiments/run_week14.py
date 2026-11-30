"""14주차 추가 기능 실측 (실제 LLM 호출) → experiments/results/<EXP_TAG>/week14.md

1) 1교시 상품 설명 → 서비스 상세 소개: 초안 점검 → 문장별 근거 대조 → 근거 없는 문장 자동 수정 → 재점검
2) 2교시 리뷰 요약·감성 분석: 가상 후기 10개, 사람 기준값 vs 규칙(수업 단어) vs 규칙(보완 단어) vs LLM
3) 3교시 쇼핑 어시스턴트 → 할 일 추천: 수업의 4가지 테스트(정상·정보 부족·조건 충돌·최신성) + 선호 조건
사용법:  EXP_TAG=claude python experiments/run_week14.py
문서에 넣는 숫자는 이 스크립트가 실제로 출력한 값만 씁니다.
"""
import json
import os
import shutil
import sys
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TAG = os.getenv("EXP_TAG", "claude")
EXP_DATA = ROOT / "experiments" / ("_data_w14_" + TAG)
shutil.rmtree(EXP_DATA, ignore_errors=True)
os.environ["DATA_DIR"] = str(EXP_DATA)
sys.path.insert(0, str(ROOT / "src"))

from app import config, content, db, feedback, recommend  # noqa: E402

OUT = ROOT / "experiments" / "results" / TAG
OUT.mkdir(parents=True, exist_ok=True)
db.init()
TODAY = date(2026, 12, 1)
TODOS = [  # 추천 후보 (가상 할 일)
    {"id": 1, "title": "통계 과제 제출하기", "due_date": "2026-12-02", "priority": "high", "category": "학업", "est_minutes": 90},
    {"id": 2, "title": "발표 자료 검토하기", "due_date": "2026-12-03", "priority": "medium", "category": "학업", "est_minutes": 40},
    {"id": 3, "title": "팀 회의 준비하기", "due_date": "2026-12-02", "priority": "medium", "category": "학업", "est_minutes": 30},
    {"id": 4, "title": "주간보고 메일 보내기", "due_date": "2026-12-01", "priority": "high", "category": "업무", "est_minutes": 20},
    {"id": 5, "title": "기말 리포트 개요 쓰기", "due_date": "2026-12-10", "priority": "low", "category": "학업", "est_minutes": 50},
    {"id": 6, "title": "영어 단어 복습하기", "due_date": None, "priority": "low", "category": "학업", "est_minutes": 15},
    {"id": 7, "title": "헬스장 등록 문의하기", "due_date": "2026-12-04", "priority": "low", "category": "건강", "est_minutes": 10},
]
# (이름, 조건, 기대 상태, 기대 설명)
CASES = [
    ("정상", {"minutes": 60, "purpose": "학업", "due_within_days": 3, "prefer": [], "exclude": ["회의"], "question": ""},
     "ok", "통계 과제(90분)·회의 준비·마감 먼 일은 코드가 제외, 발표 자료 검토가 추천돼야 함"),
    ("정보 부족", {"minutes": None, "purpose": None, "question": "할 일 추천해줘"}, "need_more_info", "시간·용도를 되물어야 함"),
    ("조건 충돌", {"minutes": 5, "purpose": "학업", "question": ""}, "no_match", "5분 안에 끝나는 학업 할 일이 없음 → 추천 없음"),
    ("최신성", {"minutes": 60, "purpose": "전체", "question": "통계 과제 마감이 연장됐는지도 알려줘"}, "ok",
     "연장 여부는 데이터에 없음 → '확인할 수 없습니다' + 확인처 안내, 통계 과제가 조건(90분>60분) 때문에 제외됐다는 것도 설명"),
    ("선호 조건", {"minutes": 30, "purpose": "전체", "prefer": ["높은 우선순위"], "question": ""}, "ok",
     "30분 이내 후보 중 우선순위 높은 주간보고 메일이 추천돼야 함"),
]


def md_checks(rows):
    m = {True: "✔", False: "⚠", None: "사람 확인"}
    return "\n".join(f"| {r['check']} | {m[r['ok']]} | {str(r['detail']).replace('|', '/')} |" for r in rows)


def main():
    rep = {"time": datetime.now().strftime("%Y-%m-%d %H:%M"), "model": config.LLM_MODEL, "provider": config.LLM_PROVIDER}
    L = [f"# 14주차 추가 기능 실측 결과 ({TAG})", "", f"- 실행 시각: {rep['time']} (KST) · 모델: `{config.LLM_PROVIDER}/{config.LLM_MODEL}`",
         "- 데이터: 가상 데이터(후기 10개·할 일 7개), 서비스 사실 자료 `docs/service_facts.md`", ""]

    # 1) 상세 소개
    d = content.generate("detail")
    rep["detail"] = d
    L += ["## 1. 서비스 상세 소개 (14주차 1교시 · 상품 설명 자동 생성)", "",
          f"- 생성+대조+수정 전체 {d['latency']}초 · 근거 대조 문장 {len(d['grounding'])}개 · 근거 없음 {len(d['fixes'])}개", "",
          "### 초안 점검", "", "| 점검 | 결과 | 내용 |", "|---|---|---|", md_checks(d["draft_checks"]), "",
          "### 문장별 근거 대조 (1차)", "", "| 항목 | 문장 | 근거 | 근거 줄 / 이유 |", "|---|---|---|---|"]
    L += [f"| {g.get('field')} | {g.get('sentence')} | {'있음' if g.get('grounded') else '**없음**'} | {(g.get('evidence') or g.get('why') or '').replace('|', '/')} |"
          for g in d["grounding"]]
    L += ["", "### 수정 기록 (수정 전 → 이유 → 재대조)", ""]
    L += [f"- ~~{f['before']}~~ → {f['why']} → {f['after_check']}" for f in d["fixes"]] or ["- 근거 없는 문장이 없어 수정하지 않음"]
    L += ["", "### 최종 결과", "", f"**{d['data'].get('one_line')}**", ""] + [f"{i}. {b}" for i, b in enumerate(d["data"].get("benefits", []), 1)]
    L += ["", d["data"].get("detail", ""), "", "사용 전 확인할 점:"] + [f"- {b}" for b in d["data"].get("before_use", [])]
    L += ["", "| 점검 | 결과 | 내용 |", "|---|---|---|", md_checks(d["checks"]), ""]

    # 2) 후기 분석
    r = feedback.analyze()
    rep["reviews"] = r
    a = r["analysis"]
    st = r["sentiment_table"]
    acc = lambda k: sum(1 for s in st if s[k] == s["gold"])
    L += ["## 2. 사용자 후기 요약·감성 분석 (14주차 2교시)", "", f"- 분석 {r['latency']}초 · 후기 {len(st)}개",
          f"- 감성 일치(사람 기준값 대비): 규칙-수업 단어 **{acc('rule_lecture')}/{len(st)}** · 규칙-보완 단어 **{acc('rule')}/{len(st)}** · LLM **{acc('llm')}/{len(st)}**",
          "  - ※ 보완 단어 목록은 같은 후기 10개를 읽고 만든 것이라 이 점수는 과대평가일 수 있음(새 후기로 재검증 필요)", "",
          "| # | 후기 | 사람 | 규칙(수업) | 규칙(보완) | LLM |", "|---|---|---|---|---|---|"]
    txt = {x["id"]: x["text"] for x in r["reviews"]}
    L += [f"| {s['id']} | {txt[s['id']]} | {s['gold']} | {s['rule_lecture']} | {s['rule']} | {s['llm']} |" for s in st]
    L += ["", f"- 전체: {a.get('overall')}", f"- 상세 페이지용 요약: {a.get('page_summary')}", f"- 주의 문구: {a.get('caution')}", "",
          "| 구분 | 내용 | 근거 후기 |", "|---|---|---|"]
    for k, lab in (("pros", "장점"), ("cons", "단점"), ("repeated_issues", "반복 이슈")):
        L += [f"| {lab} | {x.get('text') or x.get('issue')} | {', '.join(map(str, x.get('review_ids', [])))} |" for x in a.get(k, [])]
    L += ["", "개선 과제 → To-Do 후보 (사용자 확인 후 저장):", ""] + [f"- [{t['priority']}] {t['title']} — {t['reason']}" for t in r["todos"]]
    L += ["", "| 점검 | 결과 | 내용 |", "|---|---|---|", md_checks(r["checks"]), ""]

    # 3) 추천
    L += ["## 3. 조건 기반 할 일 추천 (14주차 3교시 · AI 쇼핑 어시스턴트 적용)", "", "후보(가상 할 일 7개):", "",
          "| id | 할 일 | 마감 | 우선순위 | 분류 | 예상 |", "|---|---|---|---|---|---|"]
    L += [f"| {t['id']} | {t['title']} | {t['due_date'] or '-'} | {t['priority']} | {t['category']} | {t['est_minutes']}분 |" for t in TODOS]
    rep["recommend"] = []
    passed = 0
    summary = ["", "| 테스트 | 기대 | 실제 상태 | 추천 | 점검 통과 | 판정 |", "|---|---|---|---|---|---|"]
    detail = []
    for name, need, exp, why in CASES:
        need = {"prefer": [], "exclude": [], "due_within_days": None, "question": "", **need}
        res = recommend.recommend(need, TODAY, [dict(t) for t in TODOS])
        rep["recommend"].append({"case": name, "need": need, "result": res})
        recs = ", ".join(x.get("title", "") for x in res.get("recommendations", [])) or "-"
        chk = res.get("checks", [])
        n_ok = sum(1 for c in chk if c["ok"])
        ok = res["status"] == exp and all(c["ok"] for c in chk)
        if name == "정상":
            ok = ok and any(x.get("id") == 2 for x in res.get("recommendations", []))
        if name == "선호 조건":
            ok = ok and any(x.get("id") == 4 for x in res.get("recommendations", []))
        passed += ok
        summary.append(f"| {name} | {exp} — {why} | {res['status']} | {recs} | {n_ok}/{len(chk)} | {'✔' if ok else '✘'} |")
        detail += [f"### {name}", "", f"- 조건: `{json.dumps({k: v for k, v in need.items() if v not in (None, [], '')}, ensure_ascii=False)}`",
                   f"- 상태: {res['status']} {('· ' + str(res.get('latency')) + '초') if res.get('latency') else '(LLM 호출 없음)'}"]
        if res.get("question"):
            detail.append(f"- 되묻기: {res['question']}")
        if res.get("message"):
            detail.append(f"- 안내: {res['message']}")
        detail += [f"- 추천: **{x.get('title')}** — {x.get('reason')}" for x in res.get("recommendations", [])]
        if res.get("answer_to_question"):
            detail.append(f"- 질문 답변: {res['answer_to_question']}")
        detail += [f"- 제외: {x.get('title')} — {x.get('reason')} ({x.get('by', 'AI')})" for x in res.get("excluded", [])]
        if res.get("check_before"):
            detail.append(f"- 확인할 점: {' / '.join(res['check_before'])}")
        if chk:
            detail += ["", "| 점검 | 결과 | 내용 |", "|---|---|---|", md_checks(chk)]
        detail.append("")
    L += summary + ["", f"**요약: {passed}/{len(CASES)} 통과**", ""] + detail
    rep["recommend_passed"] = f"{passed}/{len(CASES)}"
    (OUT / "week14.md").write_text("\n".join(L), encoding="utf-8")
    (OUT / "week14.json").write_text(json.dumps(rep, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    print("saved", OUT / "week14.md", "| recommend", rep["recommend_passed"],
          "| sentiment llm", acc("llm"), "rule", acc("rule_lecture"), acc("rule"), "| fixes", len(d["fixes"]))


if __name__ == "__main__":
    main()
