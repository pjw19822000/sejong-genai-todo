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


def ingest(path: str | Path, display_name: str | None = None) -> dict:
    name = display_name or Path(path).name
    doc_id = hashlib.md5(name.encode()).hexdigest()[:8]
    col = _collection()
    col.delete(where={"doc_id": doc_id})  # 같은 문서 재업로드 시 덮어쓰기
    ids, docs, metas = [], [], []
    for page_no, text in read_document(path):
        for j, ch in enumerate(chunk_text(text)):
            ids.append(f"{doc_id}-p{page_no}-{j}")
            docs.append(ch)
            metas.append({"doc_id": doc_id, "doc_name": name, "page": page_no})
    if not docs:
        raise ValueError("문서에서 텍스트를 추출하지 못했습니다. (스캔 PDF일 수 있음)")
    col.add(ids=ids, documents=docs, metadatas=metas, embeddings=llm.embed(docs))
    return {"doc_id": doc_id, "doc_name": name, "chunks": len(docs)}


def list_docs() -> list[dict]:
    got = _collection().get(include=["metadatas"])
    seen = {}
    for m in got["metadatas"]:
        d = seen.setdefault(m["doc_id"], {"doc_id": m["doc_id"], "doc_name": m["doc_name"], "chunks": 0})
        d["chunks"] += 1
    return list(seen.values())


def delete_doc(doc_id: str):
    _collection().delete(where={"doc_id": doc_id})


def search(query: str, top_k: int = 4, doc_id: str | None = None) -> list[dict]:
    col = _collection()
    if col.count() == 0:
        return []
    kwargs = {"where": {"doc_id": doc_id}} if doc_id else {}
    res = col.query(query_embeddings=llm.embed([query]), n_results=min(top_k, col.count()), **kwargs)
    hits = []
    for doc, meta, dist in zip(res["documents"][0], res["metadatas"][0], res["distances"][0]):
        hits.append({"text": doc, "doc_name": meta["doc_name"], "page": meta["page"],
                     "score": round(1 - dist, 3)})
    return hits


def format_context(hits: list[dict]) -> str:
    return "\n\n".join(f"[{i}] ({h['doc_name']} p.{h['page']})\n{h['text']}" for i, h in enumerate(hits, 1))


def reset():
    """컬렉션 전체 삭제 (실험용)."""
    _collection()
    try:
        _client.delete_collection(COLLECTION)
    except Exception:  # noqa: BLE001
        pass
