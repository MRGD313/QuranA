"""تنظیمات پروژه QuranA (قرآنا) — ربات واژه‌های هم‌ریشه قرآن کریم."""
import os
from pathlib import Path

APP_NAME = "QuranA"
APP_NAME_FA = "قرآنا"
APP_VERSION = "0.4.1"

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
RAW_DIR = DATA_DIR / "raw"
DB_PATH = DATA_DIR / "quran.db"
REPORTS_DIR = DATA_DIR / "reports"

BALE_API_BASE = "https://tapi.bale.ai/bot"
BALE_API_FILE_BASE = "https://tapi.bale.ai/file/bot"

BALE_TOKEN = os.environ.get("BALE_TOKEN", "").strip()

# ---------- استقرار با webhook (اختیاری؛ اجرای محلی با polling به آن نیاز ندارد) ----------
WEBHOOK_SECRET = os.environ.get("WEBHOOK_SECRET", "").strip()
WEBHOOK_PATH_PREFIX = "/hook"
PUBLIC_BASE_URL = (
    os.environ.get("PUBLIC_BASE_URL")
    or os.environ.get("RENDER_EXTERNAL_URL")
    or ""
).strip().rstrip("/")


def _int_env(name, default):
    try:
        return int(os.environ.get(name, "") or default)
    except (TypeError, ValueError):
        return default


PORT = _int_env("PORT", 8080)

# ---------- بخش‌بندی گزارش برای چت‌بات‌ها ----------
# برخی چت‌بات‌ها (مثلاً DeepSeek) فایل بزرگ را کامل نمی‌خوانند. گزارش‌های
# بزرگ‌تر از این سقف به چند فایل «بخش k از n» تقسیم می‌شوند. مقدار پیش‌فرض
# با توجه به سقف خواندن فایل در اپ DeepSeek انتخاب شده است.
REPORT_PART_MAX_CHARS = max(5000, _int_env("REPORT_PART_MAX_CHARS", 36000))

# ---------- تحلیل هوشمند با DeepSeek روی NVIDIA NIM (اختیاری) ----------
# کلید فقط از محیط/.env خوانده می‌شود؛ اگر خالی باشد، ربات بدون تحلیل خودکار کار می‌کند.
LLM_API_KEY = (
    os.environ.get("NVIDIA_API_KEY")
    or os.environ.get("LLM_API_KEY")
    or ""
).strip()
LLM_API_BASE = (
    os.environ.get("LLM_API_BASE")
    or "https://integrate.api.nvidia.com/v1"
).strip().rstrip("/")
LLM_MODEL = (
    os.environ.get("LLM_MODEL")
    or "deepseek-ai/deepseek-v4.1-flash"
).strip()
LLM_TIMEOUT = _int_env("LLM_TIMEOUT", 120)
LLM_MAX_TOKENS = _int_env("LLM_MAX_TOKENS", 4096)
LLM_MAX_INPUT_CHARS = _int_env("LLM_MAX_INPUT_CHARS", 180000)

# ---------- لاگ فعالیت در کانال بله (اختیاری؛ پیش‌فرض خاموش) ----------
# ACTIVITY_LOG_CHAT_ID: شناسهٔ عددی کانال (مثل -100...) یا @username عمومی.
# ACTIVITY_LOG_IDENTIFIERS: none | hash | full
#   hash (پیش‌فرض): شناسهٔ کاربر هش می‌شود؛ یوزرنیم/نام ثبت نمی‌شود.
#   full: یوزرنیم و شناسهٔ کاربر هم ثبت می‌شود؛ فقط برای کانال خصوصی و با
#         اطلاع کاربران استفاده کنید.
ACTIVITY_LOG_CHAT_ID = (os.environ.get("ACTIVITY_LOG_CHAT_ID") or "").strip()
ACTIVITY_LOG_IDENTIFIERS = (
    os.environ.get("ACTIVITY_LOG_IDENTIFIERS") or "hash"
).strip().lower()
ACTIVITY_LOG_HASH_SALT = (os.environ.get("ACTIVITY_LOG_HASH_SALT") or "").strip()

POLL_TIMEOUT = 30
REPORT_DIR_MAX_AGE_DAYS = 7

QURAN_TEXT_SOURCE = "Tanzil Quran Text (Uthmani, version 1.1) — tanzil.net"
MORPHOLOGY_SOURCE = "Quranic Arabic Corpus (morphology, version 0.4) — corpus.quran.com"
