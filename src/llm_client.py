"""کلاینت OpenAI-Compatible برای تحلیل قرآنی با DeepSeek روی NVIDIA NIM.

نکته‌های طراحی:
- فقط با کتابخانهٔ `requests` (موجود در requirements.txt) کار می‌کند؛ وابستگی جدید ندارد.
- پیش‌فرض روی NVIDIA NIM (`https://integrate.api.nvidia.com/v1`) تنظیم شده است،
  اما با تغییر `LLM_API_BASE` و `LLM_MODEL` با هر سرویس OpenAI-Compatible کار می‌کند.
- کلید API هرگز در لاگ یا متن خطا چاپ نمی‌شود.
"""
import logging
import re

import requests

log = logging.getLogger(__name__)

DEFAULT_NIM_BASE_URL = "https://integrate.api.nvidia.com/v1"
DEFAULT_NIM_MODEL = "deepseek-ai/deepseek-v4.1-flash"
DEFAULT_TIMEOUT = 120
DEFAULT_MAX_TOKENS = 4096
DEFAULT_MAX_INPUT_CHARS = 180_000

SYSTEM_PROMPT = (
    "تو یک پژوهشگر دقیق قرآن کریم و زبان‌شناس عربی هستی. "
    "فقط بر پایهٔ متن گزارش قرآنی پیوست پاسخ بده، آیات را بدون تغییر نقل کن، "
    "به «سوره:آیه» ارجاع بده و تحلیل خود را به فارسی روان و ساختاریافته بنویس."
)

_THINK_BLOCK_RE = re.compile(r"<think>.*?</think>\s*", re.DOTALL)


class LLMError(Exception):
    """خطای ساختاریافته در ارتباط با سرویس مدل زبانی (بدون افشای کلید)."""

    def __init__(self, code: str, message: str):
        self.code = code
        self.message = message
        super().__init__(message)


def strip_think_tags(text: str) -> str:
    """حذف بلوک‌های استدلال داخلی `<think>...</think>` در مدل‌های استدلالی."""
    if not text:
        return ""
    cleaned = _THINK_BLOCK_RE.sub("", text)
    return cleaned.strip()


def split_message(text: str, limit: int = 3900) -> list[str]:
    """تقسیم پیام طولانی به تکه‌های سازگار با سقف ۴۰۹۶ کاراکتر پیام‌رسان بله."""
    text = (text or "").strip()
    if not text:
        return []
    if len(text) <= limit:
        return [text]

    chunks = []
    remaining = text
    while len(remaining) > limit:
        window = remaining[:limit]
        cut = window.rfind("\n\n")
        if cut < limit // 3:
            cut = window.rfind("\n")
        if cut < limit // 3:
            cut = window.rfind(" ")
        if cut <= 0:
            cut = limit
        chunk = remaining[:cut].strip()
        if chunk:
            chunks.append(chunk)
        remaining = remaining[cut:].lstrip()
    if remaining:
        chunks.append(remaining)
    return chunks


class LLMClient:
    """کلاینت سبک HTTP برای endpointهای سازگار با OpenAI Chat Completions."""

    def __init__(
        self,
        api_key: str,
        base_url: str = DEFAULT_NIM_BASE_URL,
        model: str = DEFAULT_NIM_MODEL,
        timeout: int = DEFAULT_TIMEOUT,
        max_tokens: int = DEFAULT_MAX_TOKENS,
        max_input_chars: int = DEFAULT_MAX_INPUT_CHARS,
        session: requests.Session = None,
    ):
        self.api_key = (api_key or "").strip()
        self.base_url = (base_url or DEFAULT_NIM_BASE_URL).strip().rstrip("/")
        self.model = (model or DEFAULT_NIM_MODEL).strip()
        self.timeout = max(10, int(timeout or DEFAULT_TIMEOUT))
        self.max_tokens = max(256, int(max_tokens or DEFAULT_MAX_TOKENS))
        self.max_input_chars = max(5000, int(max_input_chars or DEFAULT_MAX_INPUT_CHARS))
        self.session = session or requests.Session()

    @property
    def ready(self) -> bool:
        return bool(self.api_key and self.base_url and self.model)

    @property
    def endpoint(self) -> str:
        if self.base_url.endswith("/chat/completions"):
            return self.base_url
        return f"{self.base_url}/chat/completions"

    def analyze_report(self, prompt: str, report_text: str) -> str:
        """ارسال پرامپت و متن فایل گزارش به DeepSeek و دریافت متن تحلیل فارسی."""
        if not self.ready:
            raise LLMError(
                "not_configured",
                "تحلیل هوشمند فعال نیست (کلید NVIDIA_API_KEY تنظیم نشده است).",
            )

        report_text = (report_text or "").strip()
        if not report_text:
            raise LLMError("empty_report", "متن گزارش برای تحلیل خالی است.")

        if len(report_text) > self.max_input_chars:
            raise LLMError(
                "too_large",
                "حجم گزارش این ریشه برای تحلیل خودکار بیش از سقف مجاز است. "
                "لطفاً فایل متنی و پرامپت ارسال‌شده را به‌صورت دستی در چت‌بات استفاده کنید.",
            )

        user_content = (
            f"{prompt.strip()}\n\n"
            "====================\n"
            "فایل گزارش قرآنی:\n"
            "====================\n"
            f"{report_text}"
        )
        return self.chat(user_content, system_prompt=SYSTEM_PROMPT)

    def chat(self, user_content: str, system_prompt: str = SYSTEM_PROMPT) -> str:
        """ارسال یک درخواست chat/completions و برگرداندن متن پاسخ."""
        if not self.ready:
            raise LLMError(
                "not_configured",
                "تحلیل هوشمند فعال نیست (کلید NVIDIA_API_KEY تنظیم نشده است).",
            )

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Accept": "application/json",
            "Content-Type": "application/json",
        }
        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": user_content})

        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": 0.3,
            "max_tokens": self.max_tokens,
            "stream": False,
        }

        try:
            resp = self.session.post(
                self.endpoint,
                headers=headers,
                json=payload,
                timeout=self.timeout,
            )
        except requests.Timeout:
            raise LLMError(
                "timeout",
                "پاسخ سرویس تحلیل هوشمند بیش از حد طول کشید. لطفاً کمی بعد دوباره تلاش کنید.",
            )
        except requests.RequestException as exc:
            log.warning("خطای شبکه در تماس با LLM: %s", type(exc).__name__)
            raise LLMError(
                "network",
                "برقراری ارتباط با سرویس تحلیل هوشمند (NVIDIA NIM) ناموفق بود.",
            )

        if resp.status_code in (401, 403):
            raise LLMError(
                "auth",
                "کلید API سرویس تحلیل هوشمند نامعتبر یا بدون مجوز است.",
            )
        if resp.status_code == 429:
            raise LLMError(
                "rate_limit",
                "سقف موقت درخواست‌های رایگان NVIDIA NIM پر شده است. لطفاً یک دقیقه دیگر دوباره تلاش کنید.",
            )
        if resp.status_code == 404:
            raise LLMError(
                "model_not_found",
                f"مدل «{self.model}» در سرویس انتخابی یافت نشد. مقدار LLM_MODEL را بررسی کنید.",
            )
        if resp.status_code >= 400:
            detail = _extract_error_detail(resp)
            log.warning("خطای HTTP %s از LLM: %s", resp.status_code, detail)
            raise LLMError(
                f"http_{resp.status_code}",
                f"سرویس تحلیل هوشمند خطای {resp.status_code} برگرداند.",
            )

        try:
            data = resp.json()
        except ValueError:
            raise LLMError("invalid_json", "پاسخ سرویس تحلیل هوشمند معتبر نبود.")

        choices = data.get("choices") or []
        if not choices or not isinstance(choices, list):
            raise LLMError("empty_response", "سرویس تحلیل هوشمند پاسخی برنگرداند.")

        message = choices[0].get("message") or {}
        content = strip_think_tags(message.get("content") or "")
        if not content:
            raise LLMError("empty_response", "متن پاسخ تحلیل هوشمند خالی بود.")
        return content


def _extract_error_detail(resp) -> str:
    try:
        body = resp.json()
        if isinstance(body, dict):
            err = body.get("error") or body.get("detail") or body.get("message")
            if isinstance(err, dict):
                return str(err.get("message") or err)[:200]
            if err:
                return str(err)[:200]
    except ValueError:
        pass
    return (getattr(resp, "text", "") or "")[:200]
