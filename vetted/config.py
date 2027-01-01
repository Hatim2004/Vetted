"""All settings, read from .env."""
import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")


def _text(name: str, default: str = "") -> str:
    return (os.getenv(name) or "").strip() or default


def _int(name: str, default: int, low: int, high: int) -> int:
    try:
        value = int(_text(name, str(default)))
    except ValueError:
        value = default
    return max(low, min(high, value))


TELEGRAM_BOT_TOKEN = _text("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID = _text("TELEGRAM_CHAT_ID")

OLLAMA_HOST = _text("OLLAMA_HOST", "http://127.0.0.1:11434").rstrip("/")
OLLAMA_MODEL = _text("OLLAMA_MODEL", "gemma3:4b")
REVIEWER_MODEL = _text("REVIEWER_MODEL", OLLAMA_MODEL)
LLM_TIMEOUT = _int("LLM_TIMEOUT", 300, 10, 1800)

AUDIENCE = _text("AUDIENCE", "an AI engineer who builds with LLMs and AI agents")
DEFAULT_TOPIC = _text("DEFAULT_TOPIC", "AI agents")
NEWS_LANGUAGE = _text("NEWS_LANGUAGE", "en")
NEWS_COUNTRY = _text("NEWS_COUNTRY", "US")
SUMMARY_LANGUAGE = _text("SUMMARY_LANGUAGE", "English")
NEWS_MAX_AGE = _text("NEWS_MAX_AGE", "1d")

STORIES = _int("STORIES", 5, 1, 10)
CANDIDATES = _int("CANDIDATES", 15, 3, 20)
MAX_REWRITES = _int("MAX_REWRITES", 2, 0, 5)
MIN_SCORE = _int("MIN_SCORE", 3, 1, 5)

PORT = _int("PORT", 5050, 1, 65535)
TIMEZONE = _text("TIMEZONE", "Asia/Riyadh")
DB_PATH = Path(_text("DB_PATH", str(ROOT / "vetted.db")))
