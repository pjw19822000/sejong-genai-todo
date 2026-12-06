"""AI To-Do 비서 — FastAPI 백엔드 (10주차 FastAPI 기반 AI API 서버).

실행:  uvicorn app.main:app --app-dir src --reload
"""
from __future__ import annotations

import shutil
import tempfile
from pathlib import Path
from typing import Literal, Optional

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import automation, config, content, db, feedback, llm, rag, recommend, services

app = FastAPI(title="AI To-Do 비서", version="1.0")
STATIC = Path(__file__).parent / "static"
app.mount("/static", StaticFiles(directory=STATIC), name="static")
db.init()

Priority = Literal["high", "medium", "low"]


# ── 인증 (10주차: API Key를 화면에 노출하지 않고 서버에서 검사) ──
def check_key(x_api_key: Optional[str] = Header(default=None)):
    """X-API-Key 헤더를 검사합니다. APP_API_KEY 가 비어 있으면 인증을 생략합니다 (10주차)."""
    if config.APP_API_KEY and x_api_key != config.APP_API_KEY:
        raise HTTPException(status_code=401, detail="API 키가 올바르지 않습니다.")


# ── 요청/응답 모델 (Pydantic) ──
class TodoIn(BaseModel):
    """할 일 신규 등록 요청 본문입니다."""
    title: str = Field(min_length=1, max_length=60)
    due_date: Optional[str] = None
    priority: Priority = "medium"
    category: str = "기타"
    est_minutes: Optional[int] = None
    reason: Optional[str] = None
    source: str = "manual"


class TodoPatch(BaseModel):
    """할 일 부분 수정 요청 본문입니다. 보낸 필드만 갱신합니다."""
    title: Optional[str] = None
    due_date: Optional[str] = None
    priority: Optional[Priority] = None
    category: Optional[str] = None
    done: Optional[bool] = None


class ParseReq(BaseModel):
    """자연어 → 할 일 추출 요청 본문입니다."""
    text: str
    version: Optional[str] = None
    save: bool = False


class MeetingReq(BaseModel):
    """회의록 요약·할 일 추출 요청 본문입니다."""
    text: str
    version: str = "v2"
    save: bool = False


class DocExtractReq(BaseModel):
    """문서에서 할 일을 찾는 요청 본문입니다."""
    query: str = "이 문서에서 내가 해야 할 일과 마감일을 모두 찾아줘"
    top_k: int = 4
    doc_id: Optional[str] = None
    save: bool = False


class AskReq(BaseModel):
    """문서 질의응답 요청 본문입니다. role 은 12주차 권한 필터에 씁니다."""
    question: str
    top_k: int = 4
    use_rag: bool = True
    role: Optional[Literal["전체", "팀", "관리자"]] = None  # 12주차 1교시: 질문하는 사람의 권한


class AgentReq(BaseModel):  # 12주차 3교시: 업무 자동화 에이전트
    """업무 자동화 에이전트(12주차) 실행 요청 본문입니다."""
    goal: str = "회의록을 정리해서 담당자별 할 일과 참석자에게 보낼 후속 메일 초안을 만들어 줘"
    text: str


class ContentReq(BaseModel):  # 13주차: 콘텐츠 생성
    """콘텐츠 생성(13주차) 및 서비스 상세 소개(14주차) 요청 본문입니다."""
    kind: Literal["blog", "promo", "script", "thumbnail", "detail"]
    source: Literal["service", "week"] = "service"
    audience: str = Field(default="일과 학업을 함께 하는 직장인 학생", max_length=60)
    purpose: str = Field(default="서비스 소개와 사용 유도", max_length=60)
    tone: str = Field(default="친근하지만 신뢰감 있게", max_length=40)
    length: int = Field(default=600, ge=30, le=2000)


class RecommendReq(BaseModel):  # 14주차 3교시: 조건 기반 할 일 추천
    """조건 기반 할 일 추천(14주차) 요청 본문입니다."""
    minutes: Optional[int] = Field(default=None, ge=5, le=600)
    purpose: Optional[str] = None
    due_within_days: Optional[int] = Field(default=None, ge=0, le=60)
    prefer: list[str] = []
    exclude: list[str] = []
    question: str = Field(default="", max_length=200)


def _require_text(text: str):
    """입력이 비었거나 8,000자를 넘으면 400 오류를 냅니다."""
    if not text or not text.strip():
        raise HTTPException(status_code=400, detail="내용을 입력해 주세요.")
    if len(text) > 8000:
        raise HTTPException(status_code=400, detail="입력은 8,000자 이하로 해 주세요.")


def _llm_guard(fn, *a, **kw):
    """LLM 호출 오류를 사용자 친화적 메시지로 바꾼다 (1주차: 보안·오류 대처)."""
    try:
        return fn(*a, **kw)
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"AI 응답 처리 중 오류가 발생했습니다: {type(e).__name__}")


# ── 기본 ──
@app.get("/")
def index():
    """웹 시연 화면(index.html)을 반환합니다."""
    return FileResponse(STATIC / "index.html")


@app.get("/health")
def health():
    """서버 상태와 사용 중인 모델·프롬프트 버전을 반환합니다."""
    return {"status": "ok", "model": config.LLM_MODEL, "embed_model": config.EMBED_MODEL,
            "prompt_version": config.PROMPT_VERSION}


# ── To-Do CRUD ──
@app.get("/api/todos", dependencies=[Depends(check_key)])
def list_todos(include_done: bool = True):
    """저장된 할 일 목록을 반환합니다."""
    return db.list_todos(include_done)


@app.post("/api/todos", dependencies=[Depends(check_key)])
def create_todo(item: TodoIn):
    """할 일 한 건을 직접 등록합니다."""
    return db.create(item.model_dump())


@app.patch("/api/todos/{todo_id}", dependencies=[Depends(check_key)])
def update_todo(todo_id: int, patch: TodoPatch):
    """할 일 한 건의 일부 필드를 수정합니다. 없으면 404 입니다."""
    if not db.get(todo_id):
        raise HTTPException(404, "할 일을 찾을 수 없습니다.")
    return db.update(todo_id, patch.model_dump())


@app.delete("/api/todos/{todo_id}", dependencies=[Depends(check_key)])
def delete_todo(todo_id: int):
    """할 일 한 건을 삭제합니다. 없으면 404 입니다."""
    if not db.delete(todo_id):
        raise HTTPException(404, "할 일을 찾을 수 없습니다.")
    return {"deleted": todo_id}


def _save(tasks):
    """추출된 할 일 후보를 DB에 저장하고, 저장된 행 목록을 반환합니다."""
    return [db.create(t) for t in tasks]


# ── AI 기능 ──
@app.post("/api/ai/parse", dependencies=[Depends(check_key)])
def ai_parse(req: ParseReq):
    """자연어 문장을 할 일로 바꿉니다. save=True 면 확인된 항목을 저장합니다."""
    _require_text(req.text)
    if req.version and req.version not in ("v1", "v2", "v3", "v4a", "v4b", "v4c", "v4"):
        raise HTTPException(400, "version은 v1, v2, v3, v4a, v4b, v4c, v4 중 하나입니다.")
    result = _llm_guard(services.parse_tasks, req.text, req.version)
    if req.save:
        result["saved"] = _save(result["tasks"])
    return result


@app.post("/api/ai/meeting", dependencies=[Depends(check_key)])
def ai_meeting(req: MeetingReq):
    """회의록을 요약하고 할 일을 뽑습니다. v2 는 원문 대조 점검표를 붙입니다."""
    _require_text(req.text)
    result = _llm_guard(services.summarize_meeting, req.text, req.version)
    if req.version == "v2":  # 12주차 2교시: 담당자·마감일·추측 여부를 원문과 대조한 점검표
        result["checks"] = automation.check_meeting(result, req.text)
    if req.save:
        result["saved"] = _save(result["action_items"])
    return result


@app.post("/api/ai/transcribe", dependencies=[Depends(check_key)])
def ai_transcribe(file: UploadFile = File(...)):
    """회의 음성 파일을 텍스트로 바꿉니다. OpenAI STT 키가 필요합니다."""
    suffix = Path(file.filename or "a.mp3").suffix
    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
        shutil.copyfileobj(file.file, tmp)
    try:
        text = llm.transcribe(tmp.name)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, f"음성 변환 실패({type(e).__name__}). STT는 OpenAI API 키가 있어야 동작합니다.")
    finally:
        Path(tmp.name).unlink(missing_ok=True)
    return {"text": text}


@app.get("/api/ai/briefing", dependencies=[Depends(check_key)])
def ai_briefing():
    """미완료 할 일로 오늘의 브리핑을 만듭니다."""
    return _llm_guard(services.briefing)


# ── 문서 RAG ──
@app.post("/api/docs", dependencies=[Depends(check_key)])
def upload_doc(file: UploadFile = File(...), title: str = Form(""), department: str = Form(""),
               version: str = Form("v1"), written: str = Form(""), access: str = Form("전체")):
    """PDF/TXT/MD 문서를 업로드해 분할·임베딩 후 저장합니다. 제목·부서·버전·권한을 함께 받습니다."""
    name = Path(file.filename or "doc.txt").name
    if Path(name).suffix.lower() not in (".pdf", ".txt", ".md"):
        raise HTTPException(400, "PDF, TXT, MD 파일만 올릴 수 있습니다.")
    with tempfile.NamedTemporaryFile(delete=False, suffix=Path(name).suffix) as tmp:
        shutil.copyfileobj(file.file, tmp)
    try:
        meta = {"title": title, "department": department, "version": version, "written": written, "access": access}
        return _llm_guard(rag.ingest, tmp.name, name, meta)
    except ValueError as e:
        raise HTTPException(400, str(e))
    finally:
        Path(tmp.name).unlink(missing_ok=True)


@app.get("/api/docs", dependencies=[Depends(check_key)])
def list_docs():
    """업로드된 문서 목록을 반환합니다."""
    return rag.list_docs()


@app.delete("/api/docs/{doc_id}", dependencies=[Depends(check_key)])
def delete_doc(doc_id: str):
    """지정한 문서를 검색 저장소에서 삭제합니다."""
    rag.delete_doc(doc_id)
    return {"deleted": doc_id}


@app.post("/api/docs/extract", dependencies=[Depends(check_key)])
def docs_extract(req: DocExtractReq):
    """문서 검색 결과에서 할 일과 마감을 추출합니다."""
    result = _llm_guard(services.extract_from_docs, req.query, req.top_k, req.doc_id)
    if req.save:
        result["saved"] = _save(result["tasks"])
    return result


@app.post("/api/docs/ask", dependencies=[Depends(check_key)])
def docs_ask(req: AskReq):
    """문서 근거로만 질문에 답합니다. 근거가 없으면 확인 불가로 안내합니다."""
    _require_text(req.question)
    return _llm_guard(services.ask_docs, req.question, req.top_k, req.use_rag, req.role)


# ── 업무 자동화 에이전트 (12주차 3교시) ──
@app.post("/api/agent/run", dependencies=[Depends(check_key)])
def agent_run(req: AgentReq):
    """목표와 회의록으로 업무 자동화 에이전트를 실행합니다 (발송 없음)."""
    _require_text(req.text)
    _require_text(req.goal)
    return _llm_guard(automation.run_agent, req.goal, req.text)


# ── 콘텐츠 생성 (13주차) ──
@app.post("/api/content", dependencies=[Depends(check_key)])
def content_make(req: ContentReq):
    """블로그·홍보·대본·썸네일·상세 소개 글을 생성하고 코드로 점검합니다."""
    try:
        content.load_facts(req.source)  # 근거 자료가 없으면(완료한 할 일 0개) 400 으로 안내
    except ValueError as e:
        raise HTTPException(400, str(e))
    return _llm_guard(content.generate, req.kind, req.source, req.audience, req.purpose, req.tone, req.length)


# ── 14주차: 사용자 후기 분석(2교시) · 조건 기반 할 일 추천(3교시) ──
@app.post("/api/reviews/analyze", dependencies=[Depends(check_key)])
def reviews_analyze():
    """가상 사용자 후기를 요약·감성 분석하고 개선 할 일 후보를 뽑습니다."""
    return _llm_guard(feedback.analyze)


@app.post("/api/recommend", dependencies=[Depends(check_key)])
def recommend_todos(req: RecommendReq):
    """가용 시간·용도 등 조건으로 할 일을 추천합니다. 조건이 부족하면 되묻습니다."""
    return _llm_guard(recommend.recommend, req.model_dump())
