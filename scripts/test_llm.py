"""آزمون اتصال به سرویس تحلیل هوشمند (NVIDIA NIM / DeepSeek) با تنظیمات .env.

کاربرد:
    python scripts/test_llm.py
"""
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

from dotenv import load_dotenv
load_dotenv()

from config import (
    LLM_API_KEY, LLM_API_BASE, LLM_MODEL,
    LLM_TIMEOUT, LLM_MAX_TOKENS, LLM_MAX_INPUT_CHARS,
)
from src.llm_client import LLMClient, LLMError


def main() -> int:
    client = LLMClient(
        api_key=LLM_API_KEY,
        base_url=LLM_API_BASE,
        model=LLM_MODEL,
        timeout=LLM_TIMEOUT,
        max_tokens=min(LLM_MAX_TOKENS, 256),
        max_input_chars=LLM_MAX_INPUT_CHARS,
    )
    if not client.ready:
        print("❌ کلید NVIDIA_API_KEY در .env یا متغیرهای محیطی تنظیم نشده است.")
        print("راهنما: از https://build.nvidia.com کلید رایگان بگیرید و در .env قرار دهید.")
        return 1

    print(f"در حال آزمایش اتصال به {client.base_url} با مدل {client.model} ...")
    try:
        reply = client.chat("فقط در یک جملهٔ کوتاه فارسی بگو اتصال برقرار است.")
    except LLMError as exc:
        print(f"❌ خطا ({exc.code}): {exc.message}")
        return 2

    print("✅ اتصال موفق بود. پاسخ مدل:")
    print(reply)
    return 0


if __name__ == "__main__":
    sys.exit(main())
