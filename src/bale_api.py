"""کلاینت API ربات بله (messenger Bale) — فقط از متدهای مستند رسمی استفاده می‌کند.

بررسی منبع: مسیرها با پکیج متن‌باز python-bale-bot (جایی که SDK رسمی با
API سرور بله سازگار است) تأیید شد. base_url = https://tapi.bale.ai/bot{token}

  GET  https://tapi.bale.ai/bot{token}/getMe
  POST https://tapi.bale.ai/bot{token}/getUpdates       {offset, limit, timeout}
  POST https://tapi.bale.ai/bot{token}/sendMessage     {chat_id, text}
  POST https://tapi.bale.ai/bot{token}/sendDocument    multipart: chat_id + document + caption
  POST https://tapi.bale.ai/bot{token}/setWebhook      {url}
  POST https://tapi.bale.ai/bot{token}/deleteWebhook   {}
  GET  https://tapi.bale.ai/bot{token}/getWebhookInfo

بدون توکن هیچ تماس شبکه انجام نمی‌شود؛ در آن حالت فقط سازنده و منطق داخلی ساخته می‌شود.
"""
import logging
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import requests

log = logging.getLogger(__name__)


@dataclass
class IncomingMessage:
    """پیام دریافتی با فرادادهٔ لازم برای پاسخ و ثبت فعالیت."""
    chat_id: int
    message_id: int = None
    text: str = ""
    chat_type: str = "private"
    chat_title: str = ""
    user_id: int = None
    username: str = ""
    first_name: str = ""
    last_name: str = ""
    forward_chat_id: int = None
    forward_chat_title: str = ""
    forward_chat_username: str = ""

    def user(self) -> dict:
        return {"id": self.user_id, "username": self.username,
                "first_name": self.first_name, "last_name": self.last_name}


def redact_secret_url(url: str, path_prefix: str = "/hook") -> str:
    """نسخهٔ امن آدرس webhook برای لاگ/چاپ.

    همهٔ بخش‌های مسیر بعد از ``path_prefix`` (secret) پوشانده می‌شوند، چون secret
    ممکن است شامل ``/`` باشد.

    نمونه: ``https://host/hook/a/b`` → ``https://host/hook/***``
    """
    if not url:
        return ""
    parts = urlsplit(url)
    path = parts.path
    prefix = "/" + (path_prefix or "hook").strip("/")
    if path.startswith(prefix + "/"):
        return urlunsplit((parts.scheme, parts.netloc, prefix + "/***", "", ""))
    segments = [s for s in path.split("/") if s]
    if len(segments) < 2:
        return urlunsplit((parts.scheme, parts.netloc, path, "", ""))
    segments[-1] = "***"
    return urlunsplit((parts.scheme, parts.netloc, "/" + "/".join(segments), "", ""))


class BaleApiError(Exception):
    def __init__(self, code, description):
        self.code = code
        self.description = description
        super().__init__(f"bale API error {code}: {description}")


class BaleClient:
    def __init__(self, token: str, base_url: str = None):
        self.token = (token or "").strip()
        self.base_url = (base_url or "https://tapi.bale.ai/bot").rstrip("/")
        self.session = requests.Session()
        self._offset = 0
        self._ready = bool(self.token)

    @property
    def ready(self) -> bool:
        return self._ready

    def _call(self, method: str, http_method: str = "POST", **kwargs):
        url = f"{self.base_url}{self.token}/{method}"
        resp = self.session.request(http_method, url=url, timeout=kwargs.pop("timeout", None) or 45, **kwargs)
        try:
            data = resp.json()
        except ValueError:
            raise BaleApiError(resp.status_code, "خروجی سرور JSON نبود: " + resp.text[:200])
        if not data.get("ok"):
            raise BaleApiError(data.get("error_code", resp.status_code), data.get("description", "خطای ناشناخته"))
        return data["result"]

    # ---------- دریافت پیام‌ها ----------
    def get_updates(self, offset: int = None, limit: int = 10, wait_timeout: int = 0):
        if not self.ready:
            raise RuntimeError("کلاینت بله آماده نیست (توکن تنظیم نشده).")
        params = {"offset": self._offset if offset is None else offset,
                  "limit": limit, "timeout": wait_timeout}
        result = self._call("getUpdates", json=params, timeout=wait_timeout + 45)
        updates = result if isinstance(result, list) else []
        if updates:
            self._offset = max(u["update_id"] for u in updates) + 1
        return updates

    # ---------- ارسال ----------
    def send_message(self, chat_id, text: str, reply_to_message_id=None):
        payload = {"chat_id": chat_id, "text": text}
        if reply_to_message_id is not None:
            payload["reply_to_message_id"] = reply_to_message_id
        return self._call("sendMessage", json=payload)

    def send_document(self, chat_id, file_path: Path, caption: str = None):
        if not self.ready:
            raise RuntimeError("کلاینت بله آماده نیست (توکن تنظیم نشده).")
        url = f"{self.base_url}{self.token}/sendDocument"
        data = {"chat_id": str(chat_id)}
        if caption:
            data["caption"] = caption
        with open(file_path, "rb") as fh:
            files = {"document": (Path(file_path).name, fh, "text/plain")}
            resp = self.session.post(url, data=data, files=files, timeout=120)
        try:
            payload = resp.json()
        except ValueError:
            raise BaleApiError(resp.status_code, "خروجی سرور JSON نبود: " + resp.text[:200])
        if not payload.get("ok"):
            raise BaleApiError(payload.get("error_code", resp.status_code), payload.get("description", "خطای ناشناخته"))
        return payload["result"]

    # ---------- webhook ----------
    def set_webhook(self, url: str, max_connections: int = None):
        """ثبت آدرس دریافت update. بله پورت‌های ۴۴۳ و ۸۸ را مستند کرده است."""
        if not self.ready:
            raise RuntimeError("کلاینت بله آماده نیست (توکن تنظیم نشده).")
        payload = {"url": url}
        if max_connections is not None:
            payload["max_connections"] = int(max_connections)
        return self._call("setWebhook", json=payload)

    def delete_webhook(self):
        """حذف webhook و بازگشت به حالت polling."""
        if not self.ready:
            raise RuntimeError("کلاینت بله آماده نیست (توکن تنظیم نشده).")
        return self._call("deleteWebhook", json={})

    def get_webhook_info(self):
        if not self.ready:
            raise RuntimeError("کلاینت بله آماده نیست (توکن تنظیم نشده).")
        return self._call("getWebhookInfo", http_method="GET")

    # ---------- ابزار ----------
    def get_me(self):
        return self._call("getMe", http_method="GET")


def iter_messages(updates):
    """استخراج پیام‌های دریافتی (خصوصی، گروه، کانال) با فرادادهٔ کامل.

    ``channel_post`` هم بررسی می‌شود؛ اگر بله آن را نفرستد، بی‌اثر است.
    """
    for u in updates:
        msg = (u.get("message") or u.get("edited_message")
               or u.get("channel_post") or u.get("edited_channel_post"))
        if not msg:
            continue
        chat = msg.get("chat") or {}
        chat_id = chat.get("id")
        if chat_id is None:
            continue
        frm = msg.get("from") or {}
        fwd = msg.get("forward_from_chat") or {}
        yield IncomingMessage(
            chat_id=chat_id,
            message_id=msg.get("message_id"),
            text=(msg.get("text") or "").strip(),
            chat_type=chat.get("type") or "private",
            chat_title=chat.get("title") or "",
            user_id=frm.get("id"),
            username=(frm.get("username") or "").strip(),
            first_name=(frm.get("first_name") or "").strip(),
            last_name=(frm.get("last_name") or "").strip(),
            forward_chat_id=fwd.get("id"),
            forward_chat_title=fwd.get("title") or "",
            forward_chat_username=(fwd.get("username") or "").strip(),
        )


def iter_text_messages(updates):
    """سازگاری عقب‌رو: فقط (chat_id, message_id, text) را برمی‌گرداند."""
    for m in iter_messages(updates):
        yield m.chat_id, m.message_id, m.text
