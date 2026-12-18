"""ثبت خلاصهٔ فعالیت ربات در یک کانال بله (اختیاری، پیش‌فرض خاموش).

حریم خصوصی
----------
فقط «واژهٔ ارسالی و نتیجهٔ پردازش» ثبت می‌شود، نه تاریخچهٔ گفت‌وگو. حالت
پیش‌فرض ``hash`` است: شناسهٔ کاربر با نمک هش می‌شود و نام/یوزرنیم ثبت نمی‌شود.
برای ثبت یوزرنیم، ``ACTIVITY_LOG_IDENTIFIERS=full`` را فقط روی کانال خصوصی و
با اطلاع کاربران فعال کنید. هرگز توکن یا کلید در متن لاگ نمی‌آید.

ارسال در پس‌زمینه (صف) انجام می‌شود تا خطای کانال یا کندی شبکه، پاسخ ربات را
مختل نکند.
"""
import hashlib
import logging
import queue
import threading
from datetime import datetime, timedelta, timezone

log = logging.getLogger(__name__)

TEHRAN_TZ = timezone(timedelta(hours=3, minutes=30))
MAX_TEXT_CHARS = 500
MAX_QUEUE = 500
MODES = ("none", "hash", "full")

STATUS_LABELS = {
    "": "دریافت شد",
    "start": "شروع (/start)",
    "id": "درخواست شناسه",
    "forward_channel": "پیام فورواردشده از کانال",
    "empty": "پیام خالی",
    "multi_words": "چند واژه (رد شد)",
    "invalid": "نویسهٔ نامعتبر",
    "persian_only": "فقط حروف فارسی (راهنما)",
    "not_found": "واژه یافت نشد",
    "ambiguous": "نیاز به انتخاب ریشه",
    "report": "گزارش ارسال شد",
    "send_error": "خطای ارسال فایل",
    "analyze": "درخواست تحلیل",
    "error": "خطای داخلی",
}


def _clean(text: str) -> str:
    text = " ".join((text or "").split())
    if len(text) > MAX_TEXT_CHARS:
        text = text[:MAX_TEXT_CHARS] + "…"
    return text


class ActivityLogger:
    """قالب‌بندی و ارسال لاگ فعالیت؛ بدون افشای توکن."""

    def __init__(self, client, chat_id, identifiers: str = "full", salt: str = "",
                 background: bool = False):
        self.client = client
        self.chat_id = str(chat_id or "").strip()
        self.identifiers = (identifiers or "full").strip().lower()
        if self.identifiers not in MODES:
            self.identifiers = "full"
        self.salt = salt or ""
        self.last_error = ""
        self.last_ok = False
        self._queue = queue.Queue(maxsize=MAX_QUEUE) if background else None
        self._closed = False
        self._thread = None
        if self.ready and self._queue is not None:
            self._thread = threading.Thread(target=self._worker, daemon=True,
                                            name="activity-log")
            self._thread.start()

    @property
    def ready(self) -> bool:
        return bool(self.chat_id)

    def announce(self, text: str) -> bool:
        """پیام راه‌اندازی/آزمایش کانال را همگام می‌فرستد و نتیجه را برمی‌گرداند."""
        if not self.ready:
            return False
        return self._send(text)

    # ---------- عمومی ----------
    def log(self, **fields):
        """یک رخداد را ثبت می‌کند؛ هرگز استثنا به فراخواننده نمی‌دهد."""
        if not self.ready:
            return
        try:
            text = self.format(**fields)
        except Exception:
            log.warning("قالب‌بندی لاگ فعالیت ناموفق بود")
            return
        if self._queue is not None:
            try:
                self._queue.put_nowait(text)
            except queue.Full:
                log.debug("صف لاگ فعالیت پر است؛ رخداد نادیده گرفته شد")
        else:
            self._send(text)

    def close(self):
        if self._closed:
            return
        self._closed = True
        if self._queue is not None:
            try:
                self._queue.put_nowait(None)
            except queue.Full:
                pass
            if self._thread is not None:
                self._thread.join(timeout=2)

    # ---------- قالب ----------
    def format(self, chat_id, user=None, text: str = "", status: str = "",
               root: str = "", forms: int = 0, ayahs: int = 0, parts: int = 0,
               duration_ms: int = 0, error: str = "", chat_type: str = "private") -> str:
        now = datetime.now(TEHRAN_TZ)
        lines = [
            "QuranA — فعالیت",
            "زمان (تهران): " + now.strftime("%Y-%m-%d %H:%M:%S"),
        ]
        who = self._identify(user, chat_id)
        if who:
            lines.append("کاربر: " + who)
        lines.append(f"گفت‌وگو: {chat_type} {chat_id}")
        lines.append("پیام: «" + _clean(text) + "»")

        result = STATUS_LABELS.get(status, status or "دریافت شد")
        detail = []
        if root:
            detail.append(f"ریشه «{root}»")
        if forms:
            detail.append(f"{forms} واژه")
        if ayahs:
            detail.append(f"{ayahs} آیه")
        if parts:
            detail.append(f"{parts} بخش")
        if detail:
            result += " — " + "، ".join(detail)
        if error:
            result += f" — خطا: {error}"
        lines.append("نتیجه: " + result)
        if duration_ms:
            lines.append(f"مدت: {duration_ms} ms")
        return "\n".join(lines)

    def _identify(self, user, chat_id) -> str:
        if self.identifiers == "none":
            return ""
        user = user or {}
        uid = user.get("id")
        username = (user.get("username") or "").strip().lstrip("@")
        name = " ".join(x for x in (user.get("first_name"), user.get("last_name")) if x).strip()

        if self.identifiers == "full":
            parts = []
            if username:
                parts.append("@" + username)
            if uid is not None:
                parts.append(f"id {uid}")
            if not parts:
                parts.append("ناشناس")
            who = " ".join(parts)
            if name:
                who += " — " + name
            return who

        seed = f"{self.salt}:{uid if uid is not None else chat_id}"
        return "#" + hashlib.sha256(seed.encode("utf-8")).hexdigest()[:8]

    # ---------- ارسال ----------
    def _send(self, text: str) -> bool:
        try:
            self.client.send_message(self.chat_id, text)
        except Exception as exc:
            # فقط نوع/پیام کوتاه خطا؛ متن کامل استثنا ممکن است آدرس حاوی توکن داشته باشد.
            detail = getattr(exc, "description", "") or ""
            self.last_error = (type(exc).__name__ +
                               (": " + str(detail)[:120] if detail else ""))
            self.last_ok = False
            log.warning("ارسال لاگ فعالیت به کانال ناموفق بود: %s", self.last_error)
            return False
        self.last_error = ""
        self.last_ok = True
        return True

    def _worker(self):
        while True:
            text = self._queue.get()
            try:
                if text is None:
                    return
                self._send(text)
            finally:
                self._queue.task_done()
