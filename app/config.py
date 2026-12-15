"""Налаштування з .env. Усе, що залежить від середовища, живе тут."""
import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent
PROMPTS_DIR = BASE_DIR / "prompts"
STYLE_DIR = BASE_DIR / "style"
STATIC_DIR = BASE_DIR / "static"
DATA_DIR = Path(os.getenv("DATA_DIR", BASE_DIR.parent / "data")).resolve()

# --- LLM ---
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")
GEN_MODEL = os.getenv("GEN_MODEL", "claude-sonnet-5-5")      # картка фактів і тексти
CHECK_MODEL = os.getenv("CHECK_MODEL", "claude-haiku-5-5")   # перевірка фактів
GEN_EFFORT = os.getenv("GEN_EFFORT", "medium")
CHECK_EFFORT = os.getenv("CHECK_EFFORT", "medium")
MAX_TOKENS = int(os.getenv("MAX_TOKENS", "16000"))           # з запасом на thinking

# Ціни за 1 млн токенів, USD (platform.claude.com/docs/en/about-claude/pricing, грудень 2026).
# Потрібні лише для лічильника вартості в інтерфейсі.
PRICES = {
    "claude-sonnet-5-5": {"in": 2.0, "out": 10.0, "cache_write": 2.5, "cache_read": 0.10},
    "claude-haiku-5-5": {"in": 0.10, "out": 0.50, "cache_write": 0.125, "cache_read": 0.01},
}

# --- Транскрипція ---
WHISPER_MODEL = os.getenv("WHISPER_MODEL", "large-v3")
WHISPER_DEVICE = os.getenv("WHISPER_DEVICE", "cuda")         # cuda | cpu | auto
WHISPER_COMPUTE = os.getenv("WHISPER_COMPUTE", "float16")    # для cpu: int8
WHISPER_LANGUAGE = os.getenv("WHISPER_LANGUAGE", "uk")
WHISPER_PROMPT = os.getenv("WHISPER_PROMPT", "")
# Рушій транскрипції: faster (faster-whisper у Python) або cpp (готовий whisper.cpp, напр. CUDA-збірка під Windows)
WHISPER_BACKEND = os.getenv("WHISPER_BACKEND", "faster").strip().lower()
WHISPER_CPP_BIN = os.getenv("WHISPER_CPP_BIN", "")       # шлях до whisper-cli(.exe)
WHISPER_CPP_MODEL = os.getenv("WHISPER_CPP_MODEL", "")   # шлях до ggml-*.bin             # підказка з власними назвами, необов'язково

# --- Фото ---
PEXELS_API_KEY = os.getenv("PEXELS_API_KEY", "")
PIXABAY_API_KEY = os.getenv("PIXABAY_API_KEY", "")
CONTACT_EMAIL = os.getenv("CONTACT_EMAIL", "")               # для User-Agent запитів до Wikimedia

# --- Доступ ---
APP_USER = os.getenv("APP_USER", "tsn")
APP_PASSWORD = os.getenv("APP_PASSWORD", "")                 # порожньо = без пароля (лише локально)
MAX_UPLOAD_MB = int(os.getenv("MAX_UPLOAD_MB", "2048"))

# Підпис каналу в Telegram додає код, а не модель: посилання не мають залежати від генерації.
TELEGRAM_FOOTER = os.getenv(
    "TELEGRAM_FOOTER",
    "🔗 [Сайт](https://tsn.ua/) | [Facebook](https://www.facebook.com/tsn.ua) | "
    "[YouTube](https://www.youtube.com/tsn) | [TikTok](https://www.tiktok.com/@tsn_ua_official)",
)
TELEGRAM_CAPTION_LIMIT = 1024   # ліміт підпису до фото в Telegram
YOUTUBE_TITLE_LIMIT = 100
YOUTUBE_TAGS_LIMIT = 500

PLATFORMS = ("youtube", "telegram", "facebook")
