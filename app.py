"""نقطه شروع ربات: polling حلقه getUpdates و پردازش متوالی پیام‌ها."""
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
# سازگاری لاگ فارسی روی ویندوز (پیش‌فرض کنسول cp1252 است)
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

from dotenv import load_dotenv
load_dotenv()

from config import (
    BALE_TOKEN, DB_PATH, APP_NAME, APP_VERSION,
    LLM_API_KEY, LLM_API_BASE, LLM_MODEL, LLM_TIMEOUT,
    LLM_MAX_TOKENS, LLM_MAX_INPUT_CHARS,
    ACTIVITY_LOG_CHAT_ID, ACTIVITY_LOG_IDENTIFIERS, ACTIVITY_LOG_HASH_SALT,
)
from src.activity_log import ActivityLogger
from src.bale_api import BaleClient, iter_messages, redact_secret_url
from src.bot_handler import BotHandler
from src.llm_client import LLMClient
from src.quran_repository import QuranRepository

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
log = logging.getLogger("qurana")


def ensure_polling_mode(client, force=False):
    """بررسی می‌کند polling مجاز است یا webhook جلوی آن را می‌گیرد.

    اگر webhook فعال باشد و force=False، False برمی‌گرداند تا فراخواننده متوقف
    شود. حذف خودکار webhook انجام نمی‌شود، چون ممکن است به سرویس production
    اشاره کند.
    """
    try:
        info = client.get_webhook_info() or {}
    except Exception as exc:
        log.warning("بررسی وضعیت webhook ناموفق بود: %s", exc)
        return True
    url = (info.get("url") or "").strip()
    if not url:
        return True
    if not force:
        log.error("webhook فعال است و به %s اشاره می‌کند؛ polling کار نمی‌کند.",
                  redact_secret_url(url))
        log.error("برای اجرای محلی: python app.py --force   یا   python scripts/set_webhook.py --delete")
        return False
    client.delete_webhook()
    log.info("webhook حذف شد (--force).")
    return True


def main():
    if not BALE_TOKEN:
        print("خطا: توکن ربات تنظیم نشده است. فایل .env را بسازید و BALE_TOKEN را پر کنید.")
        print("مشابه:  Copy-Item .env.example .env   سپس توکن واقعی را داخل .env بگذارید.")
        sys.exit(1)

    log.info("%s v%s — شروع", APP_NAME, APP_VERSION)
    repo = QuranRepository(DB_PATH).connect()
    client = BaleClient(BALE_TOKEN)
    me = client.get_me()
    log.info("ربات بله متصل شد: %s", me)

    if not ensure_polling_mode(client, force="--force" in sys.argv):
        repo.close()
        sys.exit(2)

    llm_client = LLMClient(
        api_key=LLM_API_KEY,
        base_url=LLM_API_BASE,
        model=LLM_MODEL,
        timeout=LLM_TIMEOUT,
        max_tokens=LLM_MAX_TOKENS,
        max_input_chars=LLM_MAX_INPUT_CHARS,
    )
    if llm_client.ready:
        log.info("تحلیل هوشمند فعال است — مدل: %s", llm_client.model)
    else:
        log.info("تحلیل هوشمند غیرفعال است (NVIDIA_API_KEY تنظیم نشده).")

    activity = ActivityLogger(client, ACTIVITY_LOG_CHAT_ID,
                              ACTIVITY_LOG_IDENTIFIERS, ACTIVITY_LOG_HASH_SALT)
    if activity.ready:
        log.info("لاگ فعالیت به کانال فعال است (حالت هویت: %s).",
                 activity.identifiers)
        if not activity.announce(f"QuranA v{APP_VERSION} — لاگ فعالیت فعال شد."):
            log.error("ارسال پیام آزمایشی به کانال لاگ ناموفق بود: %s",
                      activity.last_error)
    else:
        log.warning("لاگ فعالیت تنظیم نشده است (ACTIVITY_LOG_CHAT_ID خالی)؛ "
                    "برای فعال‌سازی شناسهٔ کانال را در متغیرهای محیطی بگذارید.")

    handler = BotHandler(client, repo, llm_client=llm_client, async_llm=False,
                         activity=activity)
    log.info("شروع polling. برای خارج شدن Ctrl+C بزنید.")
    try:
        while True:
            try:
                updates = client.get_updates(wait_timeout=30)
            except Exception as exc:
                log.warning("خطای شبکه/API بله: %s — ۵ ثانیه صبر", exc)
                import time
                time.sleep(5)
                continue
            for message in iter_messages(updates):
                log.info("پیام از chat=%s (%s): %r", message.chat_id,
                         message.chat_type, message.text)
                handler.handle_update(message.chat_id, message.message_id,
                                      message.text, meta=message)
    except KeyboardInterrupt:
        log.info("ربات متوقف شد.")
    finally:
        activity.close()
        repo.close()


if __name__ == "__main__":
    main()
