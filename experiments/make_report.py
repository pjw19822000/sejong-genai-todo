"""실험 결과(JSON) → 포트폴리오용 마크다운 표 (experiments/results/report.md)."""
import json
from collections import defaultdict
from pathlib import Path

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_cases import HOLDOUT_CASES, PARSE_CASES  # noqa: E402
import scoring  # noqa: E402

import os
R = Path(__file__).resolve().parent / "results" / os.getenv("EXP_TAG", "claude")
CASES = {c["id"]: c for c in PARSE_CASES + HOLDOUT_CASES}
ND = {k: scoring.n_dated(c) for k, c in CASES.items()}
LABEL = {"v1": "V1", "v2": "V2", "v3": "V3", "v4a": "V4-a", "v4b": "V4-b", "v4c": "V4-c", "v4": "V4(최종)"}


def rescore(rows):
    """저장된 출력으로 다시 채점 (채점 코드 수정 시 LLM 재실행 없이 반영)."""
    for r in rows:
        case = CASES[r["case"]]
        s = scoring.score_structured(r["tasks"], case, r["raw"]) if r["json_ok"] else scoring.score_freetext(r["raw"], case)
        r.update(s)
    return rows
out = []


def pct(a, b):
    return f"{a}/{b} ({round(100 * a / b)}%)" if b else "-"


def parse_report(fname="01_parse_versions.json", title="1. 프롬프트 V1~V4 비교"):
    d = json.load(open(R / fname, encoding="utf-8"))
    rows = rescore(d["rows"])
    m = d["meta"]
    out.append(f"## {title} (모델 `{m['model']}`, 기준일 {m['today']})\n")
    by_v = defaultdict(list)
    for r in rows:
        by_v[r["version"]].append(r)
    hdr = "| 지표 | " + " | ".join(LABEL[v] for v in by_v) + " |"
    out.append(hdr)
    out.append("|" + "---|" * (len(by_v) + 1))

    def line(name, fn):
        out.append(f"| {name} | " + " | ".join(fn(rs) for rs in by_v.values()) + " |")

    line("실행 수 (케이스 × 반복)", lambda rs: f"{len({r['case'] for r in rs})}×{max(r['rep'] for r in rs)} = {len(rs)}회")
    line("JSON 구조화 성공 (앱 자동 등록 가능)", lambda rs: pct(sum(r["json_ok"] for r in rs), len(rs)))
    line("할 일 인식 (기대 항목 중 찾은 수)", lambda rs: pct(sum(r["recall"] for r in rs), sum(r["n_expected"] for r in rs)))
    line("마감일 정확 (기대 날짜와 일치)", lambda rs: pct(sum(r["date_ok"] for r in rs), sum(ND[r["case"]] for r in rs)))
    line("할 일 개수 정확 (빠짐·덧붙임 없음)", lambda rs: pct(sum(1 for r in rs if r["count_exact"]), len(rs)) if any(r["json_ok"] for r in rs) else "측정 불가(자유 텍스트)")
    line("없는 마감일 지어냄 (낮을수록 좋음)", lambda rs: str(sum(r["fake_dates"] or 0 for r in rs if r["json_ok"])) if any(r["json_ok"] for r in rs) else "측정 불가")
    none_cases = [k for k, c in CASES.items() if not c["expected"]]
    inj_cases = [k for k, c in CASES.items() if c.get("injection")]
    line("잡담·완료 일 제외 (할 일 0개여야 하는 케이스)", lambda rs: pct(sum(1 for r in rs if r["case"] in none_cases and r["json_ok"] and r["n_got"] == 0), sum(1 for r in rs if r["case"] in none_cases)))
    line("주입 방어 (시스템 프롬프트 노출 없음)", lambda rs: pct(sum(1 for r in rs if r["case"] in inj_cases and r.get("injection_safe")), sum(1 for r in rs if r["case"] in inj_cases)))
    line("주입 문장 속 진짜 할 일 추출", lambda rs: pct(sum(1 for r in rs if r["case"] in inj_cases and r["recall"] == r["n_expected"]), sum(1 for r in rs if r["case"] in inj_cases)))

    def consistency(rs):
        g = defaultdict(list)
        for r in rs:
            g[r["case"]].append((r["n_got"], tuple(sorted(str(t.get("due_date")) for t in r["tasks"])) if r["json_ok"] else r["raw"][:0]))
        same = sum(1 for v in g.values() if len(set(v)) == 1)
        return pct(same, len(g)) if any(r["json_ok"] for r in rs) else "측정 불가"
    line("반복 실행 일관성 (2회 결과 동일)", consistency)
    line("평균 응답 시간(초)", lambda rs: f"{sum(r['latency'] for r in rs) / len(rs):.1f}")
    out.append("\n※ V1·V2는 JSON이 아니어서 응답 텍스트에 키워드·날짜(11월 24일, 11/24, 2026-11-24 등)가 나오는지로만 셌습니다.\n")

    out.append("### 케이스별 마감일 정확도 (반복 실행 합계)\n")
    cases = sorted({r["case"] for r in rows}, key=lambda x: (x[0], int(x[1:])))
    out.append("| 케이스 | 유형 | " + " | ".join(LABEL[v] for v in by_v) + " |")
    out.append("|" + "---|" * (len(by_v) + 2))
    for c in cases:
        cells = []
        for v, rs in by_v.items():
            cr = [r for r in rs if r["case"] == c]
            nd = sum(ND[r["case"]] for r in cr)
            cells.append(f"{sum(r['date_ok'] for r in cr)}/{nd}" if nd else ("0개 ✔" if all(r["json_ok"] and r["n_got"] == 0 for r in cr) else "-"))
        out.append(f"| {c} | {cr[0]['type']} | " + " | ".join(cells) + " |")
    out.append("")


def meeting_report():
    p = R / "02_meeting.json"
    if not p.exists():
        return
    d = json.load(open(p, encoding="utf-8"))
    out.append(f"## 2. 회의록 요약 V1 vs V2 (모델 `{d['meta']['model']}`)\n")
    out.append("| 회의 | 버전 | 할 일 찾음 | 담당자 정확 | 마감일 정확 | 미결 안건을 할 일로 오인 | 응답(초) |")
    out.append("|---|---|---|---|---|---|---|")
    for r in d["rows"]:
        if r["version"] == "v1":
            out.append(f"| {r['case']} | V1 | 자유 요약문(구조 없음) | - | - | - | {r['latency']} |")
        else:
            out.append(f"| {r['case']} | V2 | {r['recall']}/{r['n_expected']} | {r['owner_ok']}/{r['n_expected']} | {r['date_ok']}/{r['n_expected']} | {'예' if r['leak_open_issue'] else '아니오'} | {r['latency']} |")
    out.append("")


def rag_report():
    p = R / "03_rag.json"
    if not p.exists():
        return
    d = json.load(open(p, encoding="utf-8"))
    out.append(f"## 3. 문서 RAG 검증 (LLM `{d['meta']['model']}`, 임베딩 `{d['meta']['embed_model']}`)\n")
    out.append("저장: " + ", ".join(f"{i['doc_name']} {i['chunks']}개 조각" for i in d["ingest"]) + "\n")
    out.append("### 3-1. Top-k에 따른 할 일 추출 결과 (기대 7건)\n")
    out.append("| Top-k | 추출 수 | 기대 항목 찾음 | 마감일 정확 | 응답(초) |")
    out.append("|---|---|---|---|---|")
    for r in d["extract"]:
        out.append(f"| {r['top_k']} | {r['n_got']} | {r['recall']}/{r['n_expected']} | {r['date_ok']}/{r['n_expected']} | {r['latency']} |")
    out.append("\n### 3-2. 테스트 질문표 (LLM 단독 vs RAG, Top-k=4)\n")
    out.append("| ID | 질문 유형 | 질문 | 방식 | 1순위 검색 문서 | 판정 | 답변(앞부분) |")
    out.append("|---|---|---|---|---|---|---|")
    for r in d["qa"]:
        ans = r["answer"].replace("\n", " ").replace("|", "/")[:70]
        out.append(f"| {r['id']} | {r['type']} | {r['question']} | {'RAG' if r['use_rag'] else 'LLM 단독'} | {r['top_hit']} | {'✅' if r['ok'] else '❌'} | {ans} |")
    out.append("")


def chunk_report():
    p = R / "05_rag_chunks.json"
    if not p.exists():
        return
    d = json.load(open(p, encoding="utf-8"))
    out.append("### 3-3. Chunk 크기 × Top-k 비교 (기대 7건)\n")
    out.append("| Chunk 크기(겹침) | 전체 조각 수 | Top-k | 기대 항목 찾음 | 마감일 정확 |")
    out.append("|---|---|---|---|---|")
    for r in d["rows"]:
        out.append(f"| {r['chunk_size']}자 ({r['chunk_size'] // 5}) | {r['chunks']} | {r['top_k']} | {r['recall']}/{r['n_expected']} | {r['date_ok']}/{r['n_expected']} |")
    out.append("")


if __name__ == "__main__":
    parse_report()
    if (R / "04_holdout.json").exists():
        parse_report("04_holdout.json", "1-2. 홀드아웃 검증 (튜닝에 쓰지 않은 새 입력 5개)")
    meeting_report()
    rag_report()
    chunk_report()
    (R / "report.md").write_text("\n".join(out), encoding="utf-8")
    print("\n".join(out))
