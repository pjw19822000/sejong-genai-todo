"""14주차 추가 기능 테스트 (LLM 은 가짜 함수로 대체 → 키·네트워크 없이 실행).

수업에서 강조한 '정상 사례 + 실패 사례' 테스트를 그대로 넣었다:
정상 추천 · 정보 부족(되묻기) · 조건 충돌(추천 없음) · 최신성(데이터 밖 질문) · 근거 없는 문장 수정.
"""
import os
import sys
import tempfile
from datetime import date
from pathlib import Path

os.environ.setdefault("DATA_DIR", tempfile.mkdtemp())
os.environ["APP_API_KEY"] = ""
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from fastapi.testclient import TestClient  # noqa: E402

from app import content, feedback, llm, recommend  # noqa: E402
from app.main import app  # noqa: E402

client = TestClient(app)
TODAY = date(2026, 12, 1)
TODOS = [
    {"id": 1, "title": "통계 과제 제출하기", "due_date": "2026-12-02", "priority": "high", "category": "학업", "est_minutes": 90},
    {"id": 2, "title": "발표 자료 검토하기", "due_date": "2026-12-03", "priority": "medium", "category": "학업", "est_minutes": 40},
    {"id": 3, "title": "팀 회의 준비하기", "due_date": "2026-12-02", "priority": "medium", "category": "학업", "est_minutes": 30},
    {"id": 4, "title": "주간보고 메일 보내기", "due_date": "2026-12-01", "priority": "high", "category": "업무", "est_minutes": 20},
    {"id": 5, "title": "기말 리포트 개요 쓰기", "due_date": "2026-12-10", "priority": "low", "category": "학업", "est_minutes": 50},
]


def _fake(result):
    """추천·분석 테스트용 가짜 LLM 입니다. 실제 API 를 호출하지 않습니다."""
    calls = []

    def f(user, system=None, **kw):
        """이 테스트에서 쓰는 짧은 가짜 LLM 응답 함수입니다."""
        calls.append((user, system))
        return result(user, system) if callable(result) else result, "{}", 0.01
    f.calls = calls
    return f


# ── 3교시: 조건 기반 추천 ──
def test_recommend_normal_case_filters_by_code_first(monkeypatch):
    """추천이 코드 필터를 먼저 적용한 뒤 LLM 에 넘기는지 확인합니다."""
    fake = _fake({"recommendations": [{"id": 2, "title": "발표 자료 검토하기", "reason": "40분으로 60분 안에 끝나고 마감이 12월 3일", "matched": ["시간", "학업"]}],
                  "excluded": [{"id": 3, "title": "팀 회의 준비하기", "reason": "제외어"}],
                  "check_before": ["최신 공지 확인"], "answer_to_question": ""})
    monkeypatch.setattr(llm, "call_llm_json", fake)
    need = {"minutes": 60, "purpose": "학업", "due_within_days": 3, "prefer": [], "exclude": ["회의"], "question": ""}
    r = recommend.recommend(need, TODAY, TODOS)
    assert r["status"] == "ok"
    sent = fake.calls[0][0]
    cand_part = sent.split("[후보]")[1]
    assert "통계 과제" not in cand_part and "주간보고" not in cand_part and "회의" not in cand_part  # 코드가 먼저 거름
    # 거른 할 일은 이름·이유만 따로 알려 준다 (질문이 그 일에 관한 것일 때 설명할 수 있게, 오류 수정 #16)
    assert "[코드가 이미 제외한 할 일]" in sent and "통계 과제 제출하기: 가용 시간 초과" in sent.split("[후보]")[0]
    reasons = {x["id"]: x["reason"] for x in r["excluded"]}
    assert "가용 시간 초과" in reasons[1] and "용도 불일치" in reasons[4] and "필수 조건" in reasons[5]
    checks = {c["check"]: c["ok"] for c in r["checks"]}
    assert all(checks.values()), r["checks"]


def test_recommend_missing_info_asks_instead_of_calling_llm(monkeypatch):
    """조건이 부족하면 LLM 을 호출하지 않고 되묻는지 확인합니다."""
    def boom(*a, **k):
        """호출되면 안 되는 가짜 LLM 입니다. 호출되면 테스트가 실패합니다."""
        raise AssertionError("정보가 부족하면 LLM 을 부르면 안 됨")
    monkeypatch.setattr(llm, "call_llm_json", boom)
    r = recommend.recommend({"minutes": None, "purpose": "학업"}, TODAY, TODOS)
    assert r["status"] == "need_more_info" and "시간" in r["question"]
    r = client.post("/api/recommend", json={"minutes": 30}).json()
    assert r["status"] == "need_more_info" and "용도" in r["question"]


def test_recommend_conflict_returns_no_match(monkeypatch):
    """조건이 서로 충돌하면 억지 추천 없이 해당 없음으로 답하는지 확인합니다."""
    monkeypatch.setattr(llm, "call_llm_json", lambda *a, **k: (_ for _ in ()).throw(AssertionError("호출 금지")))
    r = recommend.recommend({"minutes": 10, "purpose": "학업", "exclude": []}, TODAY, TODOS)
    assert r["status"] == "no_match" and r["recommendations"] == [] and len(r["excluded"]) == 5


def test_recommend_checks_catch_bad_answers(monkeypatch):
    # 후보에 없는 id 추천 · 데이터에 없는 숫자 · 데이터 밖 질문에 단정 → 점검에서 걸려야 함
    """추천 결과 점검이 근거 없는 답변을 실패로 표시하는지 확인합니다."""
    fake = _fake({"recommendations": [{"id": 1, "title": "통계 과제", "reason": "30분이면 무조건 끝납니다", "matched": []}],
                  "excluded": [], "check_before": [], "answer_to_question": "네, 연장되었습니다"})
    monkeypatch.setattr(llm, "call_llm_json", fake)
    need = {"minutes": 60, "purpose": "학업", "question": "과제 마감 연장됐어?"}
    r = recommend.recommend(need, TODAY, TODOS)
    bad = {c["check"] for c in r["checks"] if c["ok"] is False}
    assert {"조건 적합성", "최신성", "공정성·과장 방지", "비교 가능성 (모든 후보에 추천/제외 이유)"} <= bad


# ── 2교시: 후기 분석 ──
def test_simple_sentiment_rule_and_limits():
    """규칙 기반 감성 분류와 점수 범위가 기대한 대로인지 확인합니다."""
    assert feedback.simple_sentiment("가볍고 조용해서 좋아요") == "긍정"
    assert feedback.simple_sentiment("연결이 자주 끊겨서 불편함") == "부정"
    # 수업에서 말한 한계: 섞인 문장은 중립, 돌려 말한 부정은 못 잡음
    assert feedback.simple_sentiment("좋지만 연결이 자주 끊겨요") == "중립"
    assert feedback.simple_sentiment("나쁘진 않은데 다시 사지는 않을 것 같아요") == "중립"


def test_review_analysis_checks_and_todo_candidates(monkeypatch):
    """후기 분석 점검과 개선 할 일 후보가 만들어지는지 확인합니다."""
    data = feedback.load_reviews()
    good = {"overall": "중립", "per_review": [{"id": r["id"], "sentiment": r["label"], "issues": []} for r in data["reviews"]],
            "pros": [{"text": "회의록 정리", "review_ids": [1]}], "cons": [{"text": "응답 속도", "review_ids": [4, 8]},
                                                                      {"text": "음성 변환", "review_ids": [7]}, {"text": "모바일 표", "review_ids": [9]}],
            "repeated_issues": [{"issue": "응답 속도", "review_ids": [4, 8]}], "page_summary": "요약", "caution": "개인 경험은 다를 수 있습니다",
            "improvements": [{"title": "처리 중 진행 표시 넣기", "why": "느림", "review_ids": [4, 8], "priority": "high"}]}
    monkeypatch.setattr(llm, "call_llm_json", _fake(good))
    r = feedback.analyze()
    assert all(c["ok"] for c in r["checks"]), r["checks"]
    assert r["todos"][0]["title"] == "처리 중 진행 표시 넣기" and "후기 4, 8" in r["todos"][0]["reason"]
    # 부정 후기 숨김 + 1개짜리 '반복' 이슈 + 주의 문구 없음 → 걸려야 함
    bad = dict(good, cons=[{"text": "응답 속도", "review_ids": [4]}], repeated_issues=[{"issue": "음성", "review_ids": [7]}],
               improvements=[], caution="")
    monkeypatch.setattr(llm, "call_llm_json", _fake(bad))
    failed = {c["check"] for c in feedback.analyze()["checks"] if c["ok"] is False}
    assert {"대표성 (반복 이슈는 2개 이상 후기)", "구매 도움 (주의 문구·확인할 점)", "윤리성 (부정 후기를 숨기지 않음)"} <= failed


# ── 1교시: 상세 소개 + 근거 대조·자동 수정 ──
def test_detail_grounding_fix_flow(monkeypatch):
    """상세 소개에서 근거 없는 문장을 찾아 고치고 다시 대조하는지 확인합니다."""
    draft = {"one_line": "AI To-Do 비서", "benefits": ["회의록에서 할 일", "생산성이 2배", "근거 번호"], "detail": "...",
             "before_use": ["AI 제안은 확인 후 저장", "STT는 OpenAI 키 필요", "로그인 없음, SQLite 저장", "휴대폰 화면 미최적화"]}
    fixed = dict(draft, benefits=["회의록에서 할 일", "마감일을 실제 날짜로", "근거 번호"])

    def fake(user, system=None, **kw):
        """상세 소개 근거 대조 테스트용 가짜 LLM 입니다."""
        if system and system.startswith("당신은 상세 페이지 문장을"):
            ok = "생산성" not in user
            return {"rows": [{"field": "benefits", "sentence": "생산성이 2배", "grounded": ok, "why": "근거 자료에 없음"}]}, "{}", 0.01
        if system and system.startswith("당신은 상세 페이지 편집자"):
            return fixed, "{}", 0.01
        return draft, "{}", 0.01
    monkeypatch.setattr(llm, "call_llm_json", fake)
    r = content.generate("detail")
    assert r["fixes"][0]["before"] == "생산성이 2배" and r["fixes"][0]["after_check"] == "재대조 통과"
    assert "생산성" not in str(r["data"]["benefits"])
    checks = {c["check"]: c["ok"] for c in r["checks"]}
    assert checks["주의사항 유지 (불리한 정보)"] and checks["형식"] and checks["사실성(숫자)"]
    # 주의사항을 지운 초안은 점검에서 걸린다
    rows = content.check_content("detail", dict(draft, before_use=["확인 후 저장"]), content.load_facts("service"), 600)
    assert {c["check"]: c["ok"] for c in rows}["주의사항 유지 (불리한 정보)"] is False


def test_recommend_number_check_allows_derived_values():
    # 실측 1회차 오탐: 오늘 날짜의 '01', 남는 시간 '20'(60-40) 이 근거 없는 숫자로 잡혔다 → 계산값은 허용
    """추천 합계처럼 코드가 계산한 숫자는 점검에서 허용되는지 확인합니다."""
    cands = [{"id": 2, "title": "발표 자료 검토하기", "due_date": "2026-12-03", "priority": "medium", "category": "학업", "est_minutes": 40}]
    res = {"recommendations": [{"id": 2, "reason": "오늘(2026-12-01)부터 2일 남았고 40분이면 끝나 남는 20분은 정리에 씀"}],
           "excluded": [], "check_before": ["최신 공지 확인"]}
    rows = recommend.check_result(res, cands, {"minutes": 60, "purpose": "학업"}, [], TODAY)
    assert {r["check"]: r["ok"] for r in rows}["근거성 (추천 이유의 숫자)"] is True
    res["recommendations"][0]["reason"] = "35분이면 끝납니다"
    rows = recommend.check_result(res, cands, {"minutes": 60, "purpose": "학업"}, [], TODAY)
    assert {r["check"]: r["ok"] for r in rows}["근거성 (추천 이유의 숫자)"] is False


def test_recommend_code_excluded_shown_once(monkeypatch):
    """LLM 이 코드가 거른 할 일을 excluded 에 또 넣어도 결과에는 한 번만 (코드 이유로) 보여야 한다."""
    fake = _fake({"recommendations": [{"id": 2, "title": "발표 자료 검토하기", "reason": "40분", "matched": []}],
                  "excluded": [{"id": 1, "title": "통계 과제 제출하기", "reason": "AI 가 쓴 이유"}],
                  "check_before": ["최신 공지 확인"], "answer_to_question": "제공된 할 일 정보로는 확인할 수 없습니다. 통계 과제는 90분이라 제외됐습니다."})
    monkeypatch.setattr(llm, "call_llm_json", fake)
    need = {"minutes": 60, "purpose": "학업", "prefer": [], "exclude": [], "question": "통계 과제 마감 연장됐어?"}
    r = recommend.recommend(need, TODAY, TODOS)
    ex = [e for e in r["excluded"] if e["id"] == 1]
    assert len(ex) == 1 and "가용 시간 초과" in ex[0]["reason"]


def test_freshness_check_requires_reason_for_excluded_item():
    """'통계 과제 연장됐어?'에 '후보에 없다'고만 하면 실패, 제외 이유를 말하면 통과 (오류 수정 #16)."""
    cands = [t for t in TODOS if t["id"] != 1]
    code_ex = [{"id": 1, "title": "통계 과제 제출하기", "reason": "가용 시간 초과 (예상 90분 > 60분)"}]
    need = {"minutes": 60, "purpose": "전체", "question": "통계 과제 마감이 연장됐는지도 알려줘"}
    base = {"recommendations": [], "excluded": [{"id": c["id"], "title": c["title"], "reason": "x"} for c in cands],
            "check_before": ["최신 공지 확인"]}
    bad = {**base, "answer_to_question": "제공된 할 일 정보로는 확인할 수 없습니다. 통계 과제는 후보 목록에 없습니다."}
    good = {**base, "answer_to_question": "제공된 할 일 정보로는 확인할 수 없습니다. 통계 과제는 90분이 걸려 60분 조건 때문에 제외됐습니다."}
    fresh = lambda r: next(c for c in recommend.check_result(r, cands, need, code_ex, TODAY) if c["check"] == "최신성")
    assert not fresh(bad)["ok"] and "제외된 이유" in fresh(bad)["detail"]
    assert fresh(good)["ok"]


def test_fit_check_fails_when_total_minutes_exceed():
    """가용 30분에 20분+30분 두 개를 추천하면 '조건 적합성' 실패 (오류 수정 #17)."""
    cands = [t for t in TODOS if t["id"] in (3, 4)]
    need = {"minutes": 30, "purpose": "전체", "question": ""}
    res = {"recommendations": [{"id": 4, "title": "주간보고 메일 보내기", "reason": "20분"}, {"id": 3, "title": "팀 회의 준비하기", "reason": "30분"}],
           "excluded": [], "check_before": ["최신 공지 확인"]}
    fit = next(c for c in recommend.check_result(res, cands, need, [], TODAY) if c["check"] == "조건 적합성")
    assert not fit["ok"] and "넘음" in fit["detail"]
    res["recommendations"] = res["recommendations"][:1]
    res["excluded"] = [{"id": 3, "title": "팀 회의 준비하기", "reason": "합계 초과"}]
    assert next(c for c in recommend.check_result(res, cands, need, [], TODAY) if c["check"] == "조건 적합성")["ok"]
