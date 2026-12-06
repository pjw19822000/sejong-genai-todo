"""LLM 없이도 돌아가는 단위·API 테스트 (LLM 호출은 가짜 함수로 대체)."""
import json
import os
import sys
import tempfile
from datetime import date
from pathlib import Path

os.environ["DATA_DIR"] = tempfile.mkdtemp()
os.environ["APP_API_KEY"] = ""
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from fastapi.testclient import TestClient  # noqa: E402

from app import llm, rag, services  # noqa: E402
from app.main import app  # noqa: E402

client = TestClient(app)


def test_health():
    """서버 건강 확인 API 가 200 과 모델 정보를 돌려주는지 확인합니다."""
    assert client.get("/health").json()["status"] == "ok"


def test_crud_flow():
    """할 일 추가·조회·수정·삭제 흐름이 동작하는지 확인합니다."""
    r = client.post("/api/todos", json={"title": "보고서 쓰기", "due_date": "2026-11-30", "priority": "high"})
    assert r.status_code == 200
    tid = r.json()["id"]
    assert any(t["id"] == tid for t in client.get("/api/todos").json())
    assert client.patch(f"/api/todos/{tid}", json={"done": True}).json()["done"] is True
    assert client.delete(f"/api/todos/{tid}").status_code == 200
    assert client.delete(f"/api/todos/{tid}").status_code == 404


def test_validation_errors():
    """빈 제목 등 잘못된 입력이 오류로 거절되는지 확인합니다."""
    assert client.post("/api/todos", json={"title": ""}).status_code == 422
    assert client.post("/api/todos", json={"title": "x", "priority": "urgent"}).status_code == 422
    assert client.post("/api/ai/parse", json={"text": "   "}).status_code == 400
    assert client.post("/api/ai/parse", json={"text": "a", "version": "v9"}).status_code == 400


def test_extract_json_variants():
    """코드블록·설명문이 섞인 응답에서 JSON 만 뽑는지 확인합니다."""
    assert llm.extract_json('```json\n{"tasks": []}\n```') == {"tasks": []}
    assert llm.extract_json('결과입니다: {"tasks": [1]} 끝') == {"tasks": [1]}


def test_normalize_task():
    """할 일 필드를 정규화하고 잘못된 값을 기본값으로 바꾸는지 확인합니다."""
    t = services.normalize_task({"title": "과제", "due_date": "2026-13-40", "priority": "높음", "category": "공부"})
    assert t["due_date"] is None and t["priority"] == "high" and t["category"] == "기타"
    assert services.normalize_task({"title": ""}) is None
    assert services.normalize_task({"title": "a", "due_date": "null"})["due_date"] is None


def test_calendar_table():
    """기준일 달력 표가 만들어지는지 확인합니다."""
    cal = services.calendar_table(date(2026, 11, 23))
    assert "이번 주 금요일 = 2026-11-27" in cal
    assert "다음 주 화요일 = 2026-12-01" in cal
    assert "이번 달 말일 = 2026-11-30" in cal


def test_chunk_text():
    """문서를 겹침이 있는 조각으로 나누는지 확인합니다."""
    chunks = rag.chunk_text("가" * 1000, size=400, overlap=80)
    assert len(chunks) == 3 and all(len(c) <= 400 for c in chunks)


def test_parse_with_fake_llm(monkeypatch):
    """가짜 LLM 응답으로 자연어 할 일 추출이 끝나는지 확인합니다."""
    fake = {"tasks": [{"title": "통계 과제 제출하기", "due_date": "2026-11-24", "priority": "high",
                       "category": "학업", "est_minutes": 60, "reason": "내일 마감"}]}
    monkeypatch.setattr(llm, "call_llm", lambda *a, **k: json.dumps(fake, ensure_ascii=False))
    r = client.post("/api/ai/parse", json={"text": "내일까지 통계 과제", "save": True}).json()
    assert r["json_ok"] and r["tasks"][0]["due_date"] == "2026-11-24"
    assert r["saved"][0]["source"] == "ai"


def test_json_retry(monkeypatch):
    """잘못된 JSON 이 오면 한 번 더 요청하는지 확인합니다."""
    calls = iter(["이건 JSON이 아님", '{"tasks": []}'])
    monkeypatch.setattr(llm, "call_llm", lambda *a, **k: next(calls))
    data, raw, _ = llm.call_llm_json("x", retries=1)
    assert data == {"tasks": []}


def test_dateparse():
    """한국어 마감 표현이 올바른 날짜로 바뀌는지 확인합니다."""
    from app.dateparse import resolve
    t = date(2026, 11, 23)  # 월요일
    cases = {"내일까지": "2026-11-24", "금요일": "2026-11-27", "다음 주 화요일": "2026-12-01",
             "이번 주 안에": "2026-11-29", "이번 달 말까지": "2026-11-30", "12월 5일까지": "2026-12-05",
             "오늘 자정까지": "2026-11-23", "내일 자정": "2026-11-24", "다다음 주 월요일": "2026-12-07",
             "11월 24일(화) ~ 11월 27일(금)": "2026-11-27", "1월 5일": "2027-01-05"}
    for s, want in cases.items():
        assert resolve(s, t) == want, s
    assert resolve("언젠가", t) is None and resolve("다음 주제 발표", t) is None


def test_due_text_overrides_llm_date():
    """LLM 이 준 날짜보다 원문 마감 표현(due_text)을 코드가 우선하는지 확인합니다."""
    t = services.normalize_task({"title": "회의 자료", "due_text": "금요일", "due_date": "2026-11-25"}, today=date(2026, 11, 23))
    assert t["due_date"] == "2026-11-27"
    t = services.normalize_task({"title": "운동", "due_text": None, "due_date": "2026-11-23"}, today=date(2026, 11, 23))
    assert t["due_date"] is None  # 마감 표현이 없는데 LLM이 지어낸 날짜는 버린다
