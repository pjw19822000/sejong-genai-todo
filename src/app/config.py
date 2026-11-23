"""환경 변수 설정 (1주차: API Key는 코드에 직접 적지 않는다)."""
import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")

# LLM 제공자: anthropic(Claude) | openai(OpenAI 및 Ollama 등 OpenAI 호환)
LLM_PROVIDER = os.getenv("LLM_PROVIDER", "openai").lower()
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
LLM_BASE_URL = os.getenv("LLM_BASE_URL") or None
LLM_MODEL = os.getenv("LLM_MODEL", "gpt-4o-mini")
EMBED_MODEL = os.getenv("EMBED_MODEL", "text-embedding-3-small")
# 임베딩은 OpenAI 호환 API로 따로 설정 가능 (Claude는 임베딩 API가 없어 로컬 bge-m3 등을 사용)
EMBED_BASE_URL = os.getenv("EMBED_BASE_URL") or LLM_BASE_URL
EMBED_API_KEY = os.getenv("EMBED_API_KEY") or OPENAI_API_KEY
STT_MODEL = os.getenv("STT_MODEL", "gpt-4o-mini-transcribe")
APP_API_KEY = os.getenv("APP_API_KEY", "")
PROMPT_VERSION = os.getenv("PROMPT_VERSION", "v4")
CHUNK_SIZE = int(os.getenv("CHUNK_SIZE", "400"))
CHUNK_OVERLAP = int(os.getenv("CHUNK_OVERLAP", "80"))
DATA_DIR = Path(os.getenv("DATA_DIR", str(ROOT / "data")))
if not DATA_DIR.is_absolute():
    DATA_DIR = ROOT / DATA_DIR
DATA_DIR.mkdir(parents=True, exist_ok=True)
