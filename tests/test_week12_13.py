"""12~13주차 추가 기능 테스트 (LLM·임베딩은 가짜 함수로 대체 → 키·네트워크 없이 실행)."""
import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("DATA_DIR", tempfile.mkdtemp())
os.environ["APP_API_KEY"] = ""
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from fastapi.testclient import TestClient  # noqa: E402

from app import automation, content, llm, rag  # noqa: E402
from app.main import app  # noqa: E402

client = TestClient(app)
MEETING = ("김민수: 이서연 씨가 수요일까지 최종 시안 공유해 주세요.\n"
           "박준호: 목요일까지 재무팀에 문의하겠습니다. 연락은 junho@example.com 으로 주세요.\n"
           "김민수: 설문 문항 초안은 담당을 내일 정합시다.")
FAKE_MEETING = {"summary": "시안·예산 논의", "decisions": ["오픈일 12월 1일"], "open_issues": ["광고 예산"],
                "action_items": [{"owner": "이서연", "title": "최종 시안 공유", "due_text": "수요일까지", "priority": "high"},
                                 {"owner": "박준호", "title": "재무팀 문의", "due_text": "목요일까지", "priority": "medium"},
                                 {"owner": "미정", "title": "설문 문항 초안", "due_text": None, "priority": "medium"},
                                 {"owner": "최유진", "title": "경품 견적", "due_text": "금요일까지", "priority": "low"}]}


def fake_embed(texts):
    """글자 단위 해시로 만든 가짜 임베딩 (같은 단어가 많을수록 가까움)."""
    out = []
    for t in texts:
        v = [0.0] * 64
        for ch in t:
            v[int(hashlib.md5(ch.encode()).hexdigest(), 16) % 64] += 1
        n = sum(x * x for x in v) ** 0.5 or 1
        out.append([x / n for x in v])
    return out


# ── 12주차 1교시: 메타데이터·접근 권한·버전 ──
def test_doc_metadata_access_and_version(monkeypatch, tmp_path):
    """문서 메타데이터(권한·버전)가 저장되고 권한에 따라 검색이 걸러지는지 확인합니다."""
    monkeypatch.setattr(llm, "embed", fake_embed)
    rag.reset()
    for name, ver, acc, body in [("보안v1.txt", "v1", "전체", "보안 점검 마감은 11월 28일입니다."),
                                 ("보안v2.txt", "v2", "전체", "보안 점검 마감은 12월 3일로 변경되었습니다."),
                                 ("인사.txt", "v1", "관리자", "연봉 조정 대상자 명단은 인사팀만 열람합니다.")]:
        p = tmp_path / name
        p.write_text(body, encoding="utf-8")
        rag.ingest(p, name, {"title": "인사 자료" if acc == "관리자" else "보안 점검 공지", "department": "보안팀",
                             "version": ver, "access": acc})
    docs = {d["doc_name"]: d for d in rag.list_docs()}
    assert docs["보안v2.txt"]["latest"] and not docs["보안v1.txt"]["latest"]
    # '전체' 권한으로는 관리자 문서가 검색되지 않음
    assert all(h["access"] == "전체" for h in rag.search("연봉 조정 명단", top_k=5, role="전체"))
    assert any(h["access"] == "관리자" for h in rag.search("연봉 조정 명단", top_k=5, role="관리자"))
    hits = rag.search("보안 점검 마감", top_k=3, role="전체")
    assert any(h["outdated"] for h in hits) and "구버전" in rag.format_context(hits)
    # 답변 뒤 출처·구버전 주의 문구는 코드가 붙인다
    monkeypatch.setattr(llm, "call_llm", lambda *a, **k: "마감은 12월 3일입니다 [1][2]")
    r = client.post("/api/docs/ask", json={"question": "보안 점검 마감", "role": "전체", "top_k": 2}).json()
    assert r["sources"] and any("보안 점검 공지" in s for s in r["sources"])


# ── 12주차 2교시: 회의록 품질 점검 ──
def test_check_meeting_flags_missing_and_invented():
    """회의록 점검이 빠진 담당자·원문에 없는 내용을 표시하는지 확인합니다."""
    res = {"action_items": [{"title": "최종 시안 공유", "owner": "이서연", "due_text": "수요일까지", "due_date": "2026-11-25"},
                            {"title": "설문 문항 초안", "owner": "미정", "due_text": None, "due_date": None},
                            {"title": "경품 견적", "owner": "최유진", "due_text": "금요일까지", "due_date": "2026-11-27"}]}
    c = {x["item"]: x for x in automation.check_meeting(res, MEETING)}
    assert c["최종 시안 공유"]["ok"]
    assert "담당자 확인 필요" in c["설문 문항 초안"]["issues"] and "마감일 확인 필요" in c["설문 문항 초안"]["issues"]
    assert not c["경품 견적"]["ok"]  # 원문에 없는 사람·마감 → 추측 가능성


# ── 12주차 3교시: 업무 자동화 에이전트 ──
def test_plan_is_repaired_by_code(monkeypatch):
    """LLM 이 없는 도구·순서 오류·안전 점검 누락을 내도 코드가 고친다."""
    bad = {"steps": [{"name": "메일", "tool": "draft_email", "why": ""}, {"name": "발송", "tool": "send_email", "why": ""}]}
    monkeypatch.setattr(llm, "call_llm", lambda *a, **k: json.dumps(bad))
    steps, _ = automation.plan("메일 보내줘")
    tools = [s["tool"] for s in steps]
    assert tools == ["summarize_meeting", "draft_email", "safety_check"]


def test_agent_end_to_end_with_fake_llm(monkeypatch):
    """가짜 LLM 으로 업무 자동화 에이전트 전체 흐름(계획→도구→안전 점검)이 끝나는지 확인합니다."""
    plan = {"steps": [{"name": "요약", "tool": "summarize_meeting", "why": ""}, {"name": "할 일", "tool": "extract_todos", "why": ""},
                      {"name": "메일", "tool": "draft_email", "why": ""}, {"name": "점검", "tool": "safety_check", "why": ""}]}

    def fake(user, system=None, **k):
        """테스트용 가짜 LLM 입니다. 실제 API 를 호출하지 않습니다."""
        if system and "계획 담당" in system:
            return json.dumps(plan)
        if system and "회의록 정리" in system:
            return json.dumps(FAKE_MEETING, ensure_ascii=False)
        return "제목: 회의 후속 안내\n본문:\n문의는 junho@example.com / 010-1234-5678 로 주세요."
    monkeypatch.setattr(llm, "call_llm", fake)
    r = client.post("/api/agent/run", json={"text": MEETING}).json()
    assert [s["status"] for s in r["steps"]] == ["완료"] * 4
    assert "[이메일]" in r["email_draft"] and "[전화번호]" in r["email_draft"]  # 개인정보 가림
    todos = {t["title"]: t for t in r["todos"]}
    assert todos["설문 문항 초안"]["due_date"] is None and todos["설문 문항 초안"]["check"].startswith("확인 필요")
    safety = {x["check"]: x for x in r["safety"]}
    assert not safety["임의 일정"]["ok"]  # '금요일까지'는 회의 원문에 없음 → 주의


# ── 13주차: 콘텐츠 생성 점검 ──
def test_content_checks_catch_hype_and_unknown_numbers():
    """콘텐츠 점검이 과장 표현과 근거 없는 숫자를 잡아내는지 확인합니다."""
    facts = "정확도 100%(테스트 문장 7개), 회의록 2개 8개 일치"
    data = {"title": "무조건 성공하는 To-Do", "intro": "사용자 5000명이 선택!", "sections": [{"heading": "a", "body": "b"}] * 3,
            "closing": "지금 시작", "hashtags": ["#todo"]}
    rows = {r["check"]: r for r in content.check_content("blog", data, facts, 600)}
    assert not rows["윤리·과장 표현"]["ok"] and "5000" in rows["사실성(숫자)"]["detail"]
    sc = {"title": "t", "scenes": [{"no": i, "seconds": 15, "visual": "v", "narration": "짧은 대사", "caption": "c"} for i in range(1, 5)]}
    rows = {r["check"]: r for r in content.check_content("script", sc, facts, 60)}
    assert rows["길이"]["ok"] and rows["형식"]["ok"]
    th = {"versions": [{"version": v, "prompt_ko": "", "prompt_en": "no text, no people, no logo" if v == "V4" else ""}
                       for v in ("V1", "V2", "V3", "V4")]}
    rows = {r["check"]: r for r in content.check_content("thumbnail", th, facts, 600)}
    assert rows["저작권·초상권(V4 제외 조건)"]["ok"]


def test_content_week_without_done_todos_is_400():
    """완료한 할 일이 없는데 주간 콘텐츠를 만들면 오류가 나는지 확인합니다."""
    for t in client.get("/api/todos").json():
        client.delete(f"/api/todos/{t['id']}")
    assert client.post("/api/content", json={"kind": "blog", "source": "week"}).status_code == 400


def test_content_number_check_ignores_structure_fields():
    """구조 필드(쪽수 등)의 숫자는 근거 없는 숫자로 오인하지 않는지 확인합니다."""
    from app.content import check_content
    data = {"title": "소개", "scenes": [{"no": 1, "seconds": 11, "visual": "화면", "narration": "말하듯 적어 보세요", "caption": "자막"},
                                       {"no": 2, "seconds": 10, "visual": "화면", "narration": "지금 써 보세요", "caption": "자막"},
                                       {"no": 3, "seconds": 10, "visual": "화면", "narration": "확인 후 저장", "caption": "자막"},
                                       {"no": 4, "seconds": 29, "visual": "화면", "narration": "끝", "caption": "자막"}]}
    rows = {r["check"]: r for r in check_content("script", data, "근거 자료", 60)}
    assert rows["사실성(숫자)"]["ok"], rows["사실성(숫자)"]
    data["scenes"][0]["narration"] = "사용자 300명이 씁니다"
    rows = {r["check"]: r for r in check_content("script", data, "근거 자료", 60)}
    assert not rows["사실성(숫자)"]["ok"]
