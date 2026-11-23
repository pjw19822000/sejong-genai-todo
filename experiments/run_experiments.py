"""V1~V4 프롬프트 개선 실험 + 회의록 + RAG 검증을 실제 LLM으로 실행하고 결과를 저장한다.

사용법 (프로젝트 루트에서):
    python experiments/run_experiments.py parse --repeats 2
    python experiments/run_experiments.py meeting
    python experiments/run_experiments.py rag
결과: experiments/results/*.json, *.md
"""
import argparse
import json
import os
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXP_DATA = ROOT / "experiments" / ("_data_" + os.getenv("EXP_TAG", "claude"))
os.environ["DATA_DIR"] = str(EXP_DATA)  # 앱 DB와 분리
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "experiments"))

from app import config, db, rag, services  # noqa: E402
import scoring  # noqa: E402
from test_cases import (HOLDOUT_CASES, MEETING_CASES, PARSE_CASES, RAG_EXPECTED_TASKS,  # noqa: E402
                        RAG_QUESTIONS, TODAY)

OUT = ROOT / "experiments" / "results" / os.getenv("EXP_TAG", "claude")
OUT.mkdir(parents=True, exist_ok=True)
db.init()


def meta():
    return {"provider": config.LLM_PROVIDER, "model": config.LLM_MODEL, "embed_model": config.EMBED_MODEL, "base_url": config.LLM_BASE_URL,
            "today": TODAY.isoformat(), "run_at": time.strftime("%Y-%m-%d %H:%M:%S %Z")}


def run_parse(repeats: int, versions, holdout=False):
    out_path = OUT / ("04_holdout.json" if holdout else "01_parse_versions.json")
    cases_all = HOLDOUT_CASES if holdout else PARSE_CASES
    rows = []
    if out_path.exists():  # 다른 버전의 기존 결과는 유지하고, 이번에 돌린 버전만 교체
        rows = [r for r in json.load(open(out_path, encoding="utf-8"))["rows"] if r["version"] not in versions]
    for version in versions:
        for case in cases_all:
            for rep in range(repeats):
                r = services.parse_tasks(case["text"], version, today=TODAY)
                if r["json_ok"]:
                    s = scoring.score_structured(r["tasks"], case, r["raw"])
                else:
                    s = scoring.score_freetext(r["raw"], case)
                row = {"version": version, "case": case["id"], "type": case["type"], "rep": rep + 1,
                       "json_ok": r["json_ok"], "latency": r["latency"], "tasks": r["tasks"], "raw": r["raw"], **s}
                rows.append(row)
                print(version, case["id"], rep + 1, "json" if r["json_ok"] else "text",
                      f"recall {s['recall']}/{s['n_expected']} date {s['date_ok']}/{scoring.n_dated(case)}",
                      f"{r['latency']}s", flush=True)
    rows.sort(key=lambda r: ["v1", "v2", "v3", "v4a", "v4b", "v4c", "v4"].index(r["version"]))
    json.dump({"meta": meta(), "rows": rows}, open(out_path, "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)


def run_meeting():
    rows = []
    for case in MEETING_CASES:
        text = (ROOT / "samples" / case["file"]).read_text(encoding="utf-8")
        for version in ["v1", "v2"]:
            r = services.summarize_meeting(text, version, today=TODAY)
            row = {"case": case["id"], "version": version, "latency": r["latency"], "raw": r["raw"],
                   "summary": r.get("summary"), "action_items": r.get("action_items", []),
                   "decisions": r.get("decisions"), "open_issues": r.get("open_issues")}
            if version == "v2":
                pairs = scoring.match_tasks(r["action_items"], case["expected"])
                row["recall"] = sum(1 for _, t in pairs if t)
                row["owner_ok"] = sum(1 for e, t in pairs if t and e["owner"] in (t.get("owner") or ""))
                row["date_ok"] = sum(1 for e, t in pairs if t and t.get("due_date") in e["due"])
                row["n_expected"] = len(case["expected"])
                row["leak_open_issue"] = any(m in json.dumps(r["action_items"], ensure_ascii=False) for m in case["must_not"])
            else:
                row["has_action_list"] = ("할 일" in r["raw"] or "액션" in r["raw"] or "담당" in r["raw"])
            rows.append(row)
            print(case["id"], version, r["latency"], flush=True)
    json.dump({"meta": meta(), "rows": rows}, open(OUT / "02_meeting.json", "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)


def run_rag_chunks():
    """Chunk 크기에 따른 검색·추출 비교 (Top-k=2 고정). 문서가 짧아 400자면 조각이 3개뿐이라 추가한 실험."""
    rows = []
    for size in [400, 150]:
        config.CHUNK_SIZE, config.CHUNK_OVERLAP = size, size // 5
        rag.reset()
        ing = [rag.ingest(ROOT / "samples" / "course_notice.pdf"), rag.ingest(ROOT / "samples" / "notice_security.txt")]
        for k in [2, 4]:
            r = services.extract_from_docs(top_k=k, today=TODAY)
            pairs = scoring.match_tasks(r["tasks"], RAG_EXPECTED_TASKS)
            rows.append({"chunk_size": size, "chunks": sum(i["chunks"] for i in ing), "top_k": k, "n_got": len(r["tasks"]),
                         "recall": sum(1 for _, t in pairs if t),
                         "date_ok": sum(1 for e, t in pairs if t and t.get("due_date") in e["due"]),
                         "n_expected": len(RAG_EXPECTED_TASKS), "latency": r["latency"], "tasks": r["tasks"],
                         "hits": [{k2: h[k2] for k2 in ("doc_name", "page", "score")} for h in r["hits"]]})
            print("chunk", size, "k", k, rows[-1]["recall"], rows[-1]["date_ok"], flush=True)
    json.dump({"meta": meta(), "rows": rows}, open(OUT / "05_rag_chunks.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)


def run_rag():
    shutil.rmtree(EXP_DATA / "chroma", ignore_errors=True)
    rag._client = None
    ing = [rag.ingest(ROOT / "samples" / "course_notice.pdf"), rag.ingest(ROOT / "samples" / "notice_security.txt")]
    print("ingest", ing, flush=True)
    extract_rows = []
    for k in [2, 4, 8]:
        r = services.extract_from_docs(top_k=k, today=TODAY)
        pairs = scoring.match_tasks(r["tasks"], RAG_EXPECTED_TASKS)
        extract_rows.append({"top_k": k, "n_got": len(r["tasks"]), "recall": sum(1 for _, t in pairs if t),
                             "date_ok": sum(1 for e, t in pairs if t and t.get("due_date") in e["due"]),
                             "n_expected": len(RAG_EXPECTED_TASKS), "latency": r["latency"],
                             "tasks": r["tasks"], "hits": [{k2: h[k2] for k2 in ("doc_name", "page", "score")} for h in r["hits"]],
                             "raw": r["raw"]})
        print("extract k", k, extract_rows[-1]["recall"], extract_rows[-1]["date_ok"], flush=True)
    qa_rows = []
    for q in RAG_QUESTIONS:
        for use_rag in [False, True]:
            r = services.ask_docs(q["q"], top_k=4, use_rag=use_rag)
            ans = r["answer"]
            ok = any(x in ans for x in q["expect_any"]) and all(x in ans for x in q.get("expect_all", []))
            qa_rows.append({"id": q["id"], "type": q["type"], "question": q["q"], "use_rag": use_rag, "answer": ans,
                            "ok": ok, "latency": r["latency"],
                            "top_hit": (f"{r['hits'][0]['doc_name']} p.{r['hits'][0]['page']} ({r['hits'][0]['score']})" if r["hits"] else "-")})
            print(q["id"], "rag" if use_rag else "llm-only", ok, flush=True)
    json.dump({"meta": meta(), "ingest": ing, "extract": extract_rows, "qa": qa_rows},
              open(OUT / "03_rag.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("what", choices=["parse", "meeting", "rag", "rag_chunks", "all"])
    ap.add_argument("--repeats", type=int, default=2)
    ap.add_argument("--versions", default="v1,v2,v3,v4a,v4b,v4c,v4")
    ap.add_argument("--holdout", action="store_true", help="홀드아웃 케이스로 실행")
    a = ap.parse_args()
    if a.what in ("parse", "all"):
        run_parse(a.repeats, a.versions.split(","), a.holdout)
    if a.what in ("meeting", "all"):
        run_meeting()
    if a.what in ("rag", "all"):
        run_rag()
    if a.what == "rag_chunks":
        run_rag_chunks()
