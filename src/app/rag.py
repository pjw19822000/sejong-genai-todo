"""문서 업로드 → 텍스트 추출 → Chunking → 임베딩 → Chroma 저장 → 검색 (3~6주차)."""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

import chromadb
from pypdf import PdfReader

from . import config, llm

_client = None
COLLECTION = "todo_docs"


def _collection():
    """Chroma 클라이언트와 문서 컬렉션을 한 번만 만들어 재사용합니다."""
    global _client
    if _client is None:
        _client = chromadb.PersistentClient(path=str(config.DATA_DIR / "chroma"))
    return _client.get_or_create_collection(COLLECTION, metadata={"hnsw:space": "cosine"})


def read_document(path: str | Path) -> list[tuple[int, str]]:
    """(페이지 번호, 텍스트) 목록. PDF는 pypdf, 그 외는 텍스트 파일로 읽는다 (5주차)."""
    path = Path(path)
    if path.suffix.lower() == ".pdf":
        reader = PdfReader(str(path))
        pages = []
        for i, page in enumerate(reader.pages, start=1):
            t = page.extract_text() or ""
            if t.strip():
                pages.append((i, t))
        return pages
    return [(1, path.read_text(encoding="utf-8", errors="ignore"))]


def chunk_text(text: str, size: int | None = None, overlap: int | None = None) -> list[str]:
    """문단 단위로 먼저 나누고, size를 넘으면 겹침(overlap)을 두고 자른다."""
    size = size or config.CHUNK_SIZE
    overlap = config.CHUNK_OVERLAP if overlap is None else overlap
    text = re.sub(r"[ \t]+", " ", text)
    paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    chunks, buf = [], ""
    for p in paras:
        if len(buf) + len(p) + 1 <= size:
            buf = f"{buf}\n{p}".strip()
            continue
        if buf:
            chunks.append(buf)
        while len(p) > size:
            chunks.append(p[:size])
            p = p[size - overlap:]
        buf = p
    if buf:
        chunks.append(buf)
    return chunks


# 12주차 1교시: 사내 문서 메타데이터 (제목·부서·버전·작성일·공개 범위)
# 공개 범위는 3단계. 질문하는 사람의 역할보다 높은 문서는 검색 단계에서 아예 빼서 LLM 에 보내지 않는다.
ACCESS_LEVELS = ["전체", "팀", "관리자"]
ROLE_ALLOWED = {"전체": ["전체"], "팀": ["전체", "팀"], "관리자": ACCESS_LEVELS}


def ingest(path: str | Path, display_name: str | None = None, meta: dict | None = None) -> dict:
    """문서를 조각으로 나눠 임베딩 후 저장한다. meta: title, department, version, written, access."""
    name = display_name or Path(path).name
    meta = meta or {}
    doc_id = hashlib.md5(name.encode()).hexdigest()[:8]
    col = _collection()
    col.delete(where={"doc_id": doc_id})  # 같은 문서 재업로드 시 덮어쓰기
    base = {"doc_id": doc_id, "doc_name": name,
            "title": (meta.get("title") or Path(name).stem)[:60],
            "department": (meta.get("department") or "미지정")[:20],
            "version": (meta.get("version") or "v1")[:10],
            "written": (meta.get("written") or "")[:10],
            "access": meta.get("access") if meta.get("access") in ACCESS_LEVELS else "전체"}
    ids, docs, metas = [], [], []
    for page_no, text in read_document(path):
        for j, ch in enumerate(chunk_text(text)):
            ids.append(f"{doc_id}-p{page_no}-{j}")
            docs.append(ch)
            metas.append({**base, "page": page_no})
    if not docs:
        raise ValueError("문서에서 텍스트를 추출하지 못했습니다. (스캔 PDF일 수 있음)")
    col.add(ids=ids, documents=docs, metadatas=metas, embeddings=llm.embed(docs))
    return {**base, "chunks": len(docs)}


def _version_num(v: str) -> float:
    """'v2', '2.1', 'V3' → 숫자 (비교용). 못 읽으면 0."""
    m = re.search(r"(\d+(?:\.\d+)?)", v or "")
    return float(m.group(1)) if m else 0.0


def list_docs() -> list[dict]:
    """저장된 문서를 doc_id 기준으로 묶어 목록으로 반환합니다."""
    got = _collection().get(include=["metadatas"])
    seen = {}
    for m in got["metadatas"]:
        d = seen.setdefault(m["doc_id"], {"doc_id": m["doc_id"], "doc_name": m["doc_name"], "chunks": 0,
                                          "title": m.get("title", m["doc_name"]), "department": m.get("department", "미지정"),
                                          "version": m.get("version", "v1"), "written": m.get("written", ""),
                                          "access": m.get("access", "전체")})
        d["chunks"] += 1
    docs = list(seen.values())
    # 같은 제목의 문서가 여러 버전이면 가장 높은 버전만 최신으로 표시 (구버전 주의 문구용)
    latest = {}
    for d in docs:
        latest[d["title"]] = max(latest.get(d["title"], 0.0), _version_num(d["version"]))
    for d in docs:
        d["latest"] = _version_num(d["version"]) >= latest[d["title"]]
    return docs


def delete_doc(doc_id: str):
    """지정한 doc_id 의 조각(chunk)을 컬렉션에서 삭제합니다."""
    _collection().delete(where={"doc_id": doc_id})


def search(query: str, top_k: int = 4, doc_id: str | None = None, role: str | None = None) -> list[dict]:
    """질문과 가까운 조각 top_k 개. role 을 주면 그 역할이 볼 수 있는 공개 범위의 문서만 검색한다."""
    col = _collection()
    if col.count() == 0:
        return []
    conds = []
    if doc_id:
        conds.append({"doc_id": doc_id})
    if role and role != "관리자":
        conds.append({"access": {"$in": ROLE_ALLOWED.get(role, ["전체"])}})
    kwargs = {}
    if len(conds) == 1:
        kwargs["where"] = conds[0]
    elif conds:
        kwargs["where"] = {"$and": conds}
    try:
        res = col.query(query_embeddings=llm.embed([query]), n_results=min(top_k, col.count()), **kwargs)
    except Exception:  # noqa: BLE001 — 조건에 맞는 조각이 하나도 없으면 Chroma 가 오류를 낼 수 있다
        return []
    latest_ids = {d["doc_id"] for d in list_docs() if d["latest"]}
    hits = []
    for doc, meta, dist in zip(res["documents"][0], res["metadatas"][0], res["distances"][0]):
        title = meta.get("title", meta["doc_name"])
        hits.append({"text": doc, "doc_name": meta["doc_name"], "page": meta["page"], "score": round(1 - dist, 3),
                     "title": title, "department": meta.get("department", "미지정"),
                     "version": meta.get("version", "v1"), "written": meta.get("written", ""),
                     "access": meta.get("access", "전체"),
                     # 같은 제목에 더 높은 버전이 있으면 구버전 (답변에 주의 문구)
                     "outdated": meta["doc_id"] not in latest_ids})
    return hits


def format_context(hits: list[dict]) -> str:
    """LLM 에 보낼 근거 묶음. 메타데이터(부서·버전·구버전 여부)를 함께 붙여 출처를 밝히게 한다."""
    def head(h):
        """검색 결과 한 건의 출처 한 줄(제목·버전·권한·유사도)을 만듭니다."""
        ver = h.get("version", "")
        old = " · 구버전" if h.get("outdated") else ""
        return f"({h.get('title', h['doc_name'])} {ver}{old} · {h.get('department', '')} · p.{h['page']})"
    return "\n\n".join(f"[{i}] {head(h)}\n{h['text']}" for i, h in enumerate(hits, 1))


def reset():
    """컬렉션 전체 삭제 (실험용)."""
    _collection()
    try:
        _client.delete_collection(COLLECTION)
    except Exception:  # noqa: BLE001
        pass
