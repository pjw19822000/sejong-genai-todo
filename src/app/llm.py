"""LLM 호출 모듈.

- LLM_PROVIDER=anthropic : Anthropic 공식 SDK로 Claude 호출 (이번 포트폴리오 실험 환경)
- LLM_PROVIDER=openai    : 수업(1·9·10주차)과 같은 OpenAI Python SDK. LLM_BASE_URL만 바꾸면 로컬 Ollama도 가능
임베딩·STT는 OpenAI 호환 API를 사용한다.
"""
from __future__ import annotations

import json
import re
import time

from openai import OpenAI

from . import config

_client: OpenAI | None = None
_embed_client: OpenAI | None = None
_anthropic = None


def get_client() -> OpenAI:
    """OpenAI 호환 LLM 클라이언트를 만듭니다. LLM_BASE_URL 이 있으면 그 주소(로컬 Ollama 등)를 씁니다."""
    global _client
    if _client is None:
        _client = OpenAI(api_key=config.OPENAI_API_KEY or "missing", base_url=config.LLM_BASE_URL)
    return _client


def get_embed_client() -> OpenAI:
    """임베딩 전용 OpenAI 호환 클라이언트를 만듭니다. Claude 는 임베딩 API 가 없어 EMBED_BASE_URL 을 따로 씁니다."""
    global _embed_client
    if _embed_client is None:
        _embed_client = OpenAI(api_key=config.EMBED_API_KEY or "missing", base_url=config.EMBED_BASE_URL)
    return _embed_client


def get_anthropic():
    """Anthropic 공식 SDK 클라이언트를 만듭니다 (LLM_PROVIDER=anthropic 일 때)."""
    global _anthropic
    if _anthropic is None:
        import anthropic
        _anthropic = anthropic.Anthropic(api_key=config.ANTHROPIC_API_KEY or None)
    return _anthropic


def call_llm(user_prompt: str, system_prompt: str | None = None, *, temperature: float = 0.2,
             json_mode: bool = False, model: str | None = None) -> str:
    """system / user 역할을 나눠 호출한다 (2주차 시스템 프롬프트)."""
    if config.LLM_PROVIDER == "anthropic":
        kwargs = {"system": system_prompt} if system_prompt else {}
        resp = get_anthropic().messages.create(
            model=model or config.LLM_MODEL, max_tokens=8000,  # 사고(thinking) 토큰까지 포함되므로 넉넉히 (오류 수정 로그 #8). temperature 인자는 최신 SDK에서 제거됨
            messages=[{"role": "user", "content": user_prompt}], **kwargs)
        return "".join(b.text for b in resp.content if getattr(b, "type", "") == "text")
    messages = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})
    messages.append({"role": "user", "content": user_prompt})
    kwargs = {}
    if json_mode:
        kwargs["response_format"] = {"type": "json_object"}
    resp = get_client().chat.completions.create(
        model=model or config.LLM_MODEL,
        messages=messages,
        temperature=temperature,
        **kwargs,
    )
    return resp.choices[0].message.content or ""


def extract_json(text: str):
    """LLM 출력에서 JSON 부분만 꺼낸다. ```json 코드블록이나 앞뒤 설명문이 섞여도 처리."""
    if text is None:
        raise ValueError("빈 응답")
    m = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if m:
        text = m.group(1)
    text = text.strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    # 가장 바깥 { ... } 또는 [ ... ] 구간 시도
    for open_c, close_c in (("{", "}"), ("[", "]")):
        s, e = text.find(open_c), text.rfind(close_c)
        if s != -1 and e > s:
            try:
                return json.loads(text[s:e + 1])
            except json.JSONDecodeError:
                continue
    raise ValueError("JSON 파싱 실패")


def call_llm_json(user_prompt: str, system_prompt: str | None = None, *, retries: int = 1,
                  json_mode: bool = True):
    """JSON 응답을 받고, 파싱에 실패하면 오류 내용을 알려 주고 한 번 더 요청한다 (오류 수정 로그 #3)."""
    last_err = None
    prompt = user_prompt
    for attempt in range(retries + 1):
        t0 = time.time()
        raw = call_llm(prompt, system_prompt, json_mode=json_mode)
        try:
            return extract_json(raw), raw, round(time.time() - t0, 2)
        except ValueError as e:
            last_err = e
            prompt = user_prompt + "\n\n[주의] 직전 응답이 올바른 JSON이 아니었습니다. 설명 없이 JSON 객체 하나만 출력하세요."
    raise ValueError(f"LLM JSON 응답 파싱 실패: {last_err}")


def embed(texts: list[str]) -> list[list[float]]:
    """임베딩 생성 (3주차)."""
    resp = get_embed_client().embeddings.create(model=config.EMBED_MODEL, input=texts)
    return [d.embedding for d in resp.data]


def transcribe(file_path: str) -> str:
    """음성 → 텍스트 (9주차 STT). OpenAI 키가 있어야 동작한다."""
    with open(file_path, "rb") as f:
        result = get_client().audio.transcriptions.create(model=config.STT_MODEL, file=f, language="ko")
    return result.text
