"""مدیریت درخواست‌های کاربر ربات: دریافت کلمه، رفع ابهام ریشه، تولید و ارسال فایل.

نکته‌های هم‌زمانی:
  - وضعیت هر chat_id در یک دیکشنری نگه‌داری می‌شود (انتخاب ریشه مبهم).
  - پیام‌ها به‌صورت متوالی پردازش می‌شوند (درخواست هم‌زمان صف می‌شود).
  - پس از پایان هر پردازش، وضعیت پاک می‌شود تا نتیجه دوباره ارسال نشود.
  - نتیجه هر update_id فقط یک‌بار پردازش می‌شود (با offset در BaleClient).
"""
import logging
import threading
import time
from pathlib import Path

from .search_service import search_root
from .report_generator import generate_report_parts, pes_num
from .prompt_builder import build_chat_prompt
from .bale_api import IncomingMessage
from .llm_client import LLMError, split_message
from .text_normalizer import normalize_word, normalize_arabic, valid_word, detect_script
log = logging.getLogger(__name__)

MSG_START = (
    "سلام! من QuranA (قرآنا) هستم.\n"
    "کلمه موردنظرت را بفرست تا واژه‌های هم‌ریشه آن را در قرآن کریم بررسی کنم "
    "و آیات مرتبط را در قالب فایل متنی برایت بفرستم.\n"
    "مثال: علم / كتاب / سجد\n"
    "پس از دریافت گزارش، با دستور /analyze می‌توانی تحلیل هوشمند قرآنی (DeepSeek) را هم دریافت کنی.\n"
    "توجه: اگر ربات چند دقیقه بی‌استفاده مانده باشد، پاسخ اول ممکن است تا حدود "
    "یک دقیقه طول بکشد. پیام شما ذخیره می‌شود و از دست نمی‌رود."
)
MSG_PROCESSING = "در حال بررسی ریشه صرفی و استخراج آیات قرآن هستم. لطفاً کمی صبر کن."
MSG_EMPTY = "پیام شما خالی بود. لطفاً یک واژه ارسال کنید."
MSG_MULTI_WORDS = "لطفاً فقط یک واژه ارسال کنید، نه جمله یا چند کلمه."
MSG_INVALID_CHAR = "ورودی باید فقط حروف عربی/فارسی باشد (بدون اعداد یا حروف لاتین)."
MSG_NOT_FOUND = "این واژه در داده صرفی قرآن یافت نشد. صورت عربی و املای دشوار در آیه‌ها را کنترل کنید."
MSG_PERSIAN_LETTER = "صورت عربی کلمه را ارسال کنید (مثلاً به‌جای «پک وید»، واژه عربی معادل)."
MSG_DATA_MISSING = "پایگاه داده صرفی آماده نیست. لطفاً ابتدا scripts/prepare_data.py را اجرا کنید."
MSG_SEND_FAILED = "ارسال فایل به بله با خطا مواجه شد: {err}"
MSG_PRIVACY = (
    "توجه: برای بهبود سرویس، واژهٔ ارسالی و نتیجهٔ پردازش به‌صورت آماری ثبت می‌شود."
)
MSG_ID = (
    "شناسهٔ این گفت‌وگو: {chat_id}\n"
    "نوع: {chat_type}{extra}"
)
ID_COMMANDS = {"/id", "/chatid", "/آیدی", "/ایدی", "/شناسه"}
MSG_SESSION_EXPIRED = (
    "جلسه انتخاب ریشه منقضی شده است (ربات مدتی بی‌استفاده مانده). "
    "لطفاً واژه را دوباره بفرستید."
)
MSG_ANALYZE_HINT = (
    "برای دریافت تحلیل خودکار این گزارش با DeepSeek (روی NVIDIA NIM)، "
    "دستور /analyze را بفرستید."
)
MSG_ANALYZE_DISABLED = (
    "تحلیل هوشمند در این نسخه فعال نیست (کلید NVIDIA_API_KEY تنظیم نشده است). "
    "می‌توانید فایل گزارش و پرامپت بالا را در چت‌بات دلخواه خود استفاده کنید."
)
MSG_ANALYZE_NO_REPORT = (
    "ابتدا یک واژه بفرستید تا گزارش ریشهٔ آن ساخته شود، سپس دستور /analyze را ارسال کنید."
)
MSG_ANALYZE_BUSY = "تحلیل قبلی شما هنوز در حال انجام است. لطفاً کمی صبر کنید."
MSG_ANALYZE_STARTED = (
    "در حال تحلیل قرآنی ریشهٔ «{root}» با DeepSeek (NVIDIA NIM) هستم... "
    "این کار ممکن است ۲۰ تا ۶۰ ثانیه طول بکشد."
)
MSG_ANALYZE_FAILED = "تحلیل هوشمند ناموفق بود: {err}"

ANALYZE_COMMANDS = {"/analyze", "/تحلیل", "/تحليل"}
LAST_REPORT_LIMIT = 500


def render_hint_message(hints) -> str:
    """پیام کوتاه پیشنهاد ادامهٔ بررسی برای کاربر."""
    lines = ["پیشنهاد ادامهٔ بررسی (فقط بر اساس هم‌نشینی در قرآن):"]
    for i, hint in enumerate(hints, start=1):
        lemma = f" ({hint.lemma})" if hint.lemma else ""
        lines.append(
            f"{pes_num(i)}. «{hint.root}»{lemma} — "
            f"{pes_num(hint.shared_verses)} آیهٔ مشترک — نمونه {hint.example}")
    lines.append("برای بررسی هر کدام، همان واژه را به ربات بفرستید.")
    return "\n".join(lines)


class BotHandler:
    def __init__(self, client, repo, out_dir=None, llm_client=None, async_llm: bool = False,
                 activity=None):
        self.client = client
        self.repo = repo
        self.out_dir = out_dir          # پوشه گزارش‌ها (برای آزمون‌ها متمایز می‌شود)
        self.llm = llm_client
        self.async_llm = bool(async_llm)
        self.activity = activity        # ActivityLogger اختیاری برای کانال لاگ
        self.lock = threading.Lock()
        self._analyze_lock = threading.Lock()
        self._analyzing = set()
        # chat_id -> dict(state='choose-root', options=[...], word=, normalized=)
        self.pending = {}
        # chat_id -> dict(root=, word=, normalized=, prompt=, report_path=)
        self.last_report = {}

    # ---------- پردازش پیام‌ها (متوالی) ----------
    def handle_update(self, chat_id, message_id, text: str, meta=None):
        started = time.perf_counter()
        trace = {}
        try:
            with self.lock:
                try:
                    self._handle(chat_id, message_id, text, meta, trace)
                except Exception as exc:
                    log.exception("خطا در پردازش پیام: %s", exc)
                    trace["status"] = "error"
                    trace["error"] = type(exc).__name__
                    try:
                        self.client.send_message(chat_id, f"خطای داخلی در پردازش: {exc}")
                    except Exception:
                        pass
        finally:
            self._log_activity(chat_id, text, meta, trace, started)

    def _log_activity(self, chat_id, text, meta, trace, started):
        activity = getattr(self, "activity", None)
        if not activity or not getattr(activity, "ready", False):
            return
        # فقط چت خصوصی؛ محتوای گروه‌ها/کانال‌ها بدون اطلاع اعضا ثبت نمی‌شود.
        if meta is not None and getattr(meta, "chat_type", "private") != "private":
            return
        try:
            activity.log(
                chat_id=chat_id,
                user=meta.user() if meta is not None and hasattr(meta, "user") else None,
                text=text or "",
                status=trace.get("status", ""),
                root=trace.get("root", ""),
                forms=trace.get("forms", 0),
                ayahs=trace.get("ayahs", 0),
                parts=trace.get("parts", 0),
                duration_ms=int((time.perf_counter() - started) * 1000),
                error=trace.get("error", ""),
                chat_type=getattr(meta, "chat_type", "private") if meta else "private",
            )
        except Exception:
            log.warning("ثبت فعالیت ناموفق بود")

    def _handle(self, chat_id, message_id, text: str, meta=None, trace=None):
        trace = trace if trace is not None else {}

        # 0) پیام‌های کانال: فقط /id پاسخ می‌گیرد؛ بقیه نادیده گرفته می‌شوند.
        if meta is not None and getattr(meta, "chat_type", "") == "channel":
            if text.strip().lower() in ID_COMMANDS:
                self._send_chat_id(chat_id, meta)
                trace["status"] = "id"
            return

        # 1) /start
        if text.startswith("/start"):
            self.client.send_message(chat_id, MSG_START)
            if getattr(self, "activity", None) and self.activity.ready:
                self.client.send_message(chat_id, MSG_PRIVACY)
            trace["status"] = "start"
            return

        # 1.2) /id — شناسهٔ گفت‌وگو (برای تنظیم کانال لاگ)
        if text.strip().lower() in ID_COMMANDS:
            self._send_chat_id(chat_id, meta)
            trace["status"] = "id"
            return

        # 1.3) پیام فورواردشده از کانال: شناسهٔ کانال را نشان بده
        if meta is not None and getattr(meta, "forward_chat_id", None):
            self._send_forward_info(chat_id, meta)
            trace["status"] = "forward_channel"
            return

        # 1.5) /analyze — تحلیل هوشمند آخرین گزارش با DeepSeek (NVIDIA NIM)
        cmd = text.strip().split()[0].lower() if text.strip() else ""
        if cmd in ANALYZE_COMMANDS:
            self._handle_analyze(chat_id, trace)
            return

        # 2) اگر کاربر در مرحله یش ریشه است
        state = self.pending.get(chat_id)
        if state and state.get("state") == "choose-root" and text.strip().isdigit():
            self._pick_root(chat_id, message_id, text.strip(), trace)
            return

        # واژه ورودی جدید: حالت قبلی (انتخاب ریشه) را پاک می‌کند
        self.pending.pop(chat_id, None)
        if text.strip().isdigit():
            # شماره بدون جلسهٔ فعال؛ معمولاً بعد از خواب/ری‌استارت سرویس رخ می‌دهد
            self.client.send_message(chat_id, MSG_SESSION_EXPIRED)
            trace["status"] = "error"
            return
        if not text.strip():
            self.client.send_message(chat_id, MSG_EMPTY)
            trace["status"] = "empty"
            return
        if len(text.split()) > 1:
            self.client.send_message(chat_id, MSG_MULTI_WORDS)
            trace["status"] = "multi_words"
            return
        if not valid_word(text):
            self.client.send_message(chat_id, MSG_INVALID_CHAR)
            trace["status"] = "invalid"
            return
        script = detect_script(text)
        if script == "persian-only-letters":
            self.client.send_message(chat_id, MSG_PERSIAN_LETTER)
            trace["status"] = "persian_only"
            return

        normalized = normalize_word(text)
        if not normalized:
            self.client.send_message(chat_id, MSG_EMPTY)
            trace["status"] = "empty"
            return

        self.client.send_message(chat_id, MSG_PROCESSING)

        # رفع ابهام ریشه
        from .morphology import resolve_roots
        res = resolve_roots(text, normalized, self.repo)
        if res.ambiguity:
            self._offer_root_options(chat_id, text, normalized, res, trace)
            return
        if not res.ok:
            self.client.send_message(chat_id, MSG_NOT_FOUND)
            trace["status"] = "not_found"
            return
        self._dispatch_root(chat_id, message_id, res.root, text, normalized, trace)

    # ---------- ابهام ----------
    def _offer_root_options(self, chat_id, word, normalized, res, trace=None):
        trace = trace if trace is not None else {}
        trace["status"] = "ambiguous"
        self.client.send_message(chat_id, "این واژه چند ریشه محتمل دارد. شماره ریشه موردنظر را بفرست:")
        opts = res.options
        lines = []
        for i, o in enumerate(opts, start=1):
            lines.append(f"{i}. {o.label()}")
        lines.append("شماره گزینه موردنظر را بفرستید.")
        self.client.send_message(chat_id, "\n".join(lines))
        self.pending[chat_id] = {"state": "choose-root",
                                 "options": [o.root for o in opts],
                                 "word": word,
                                 "normalized": normalized}

    def _pick_root(self, chat_id, message_id, pick: str, trace=None):
        state = self.pending.get(chat_id)
        idx = int(pick) - 1
        if not state or idx < 0 or idx >= len(state["options"]):
            self.client.send_message(chat_id, "شماره ریشه نامعتبر است. دوباره تلاش کنید یا واژه دیگری بفرستید.")
            if trace is not None:
                trace["status"] = "error"
            return
        root = state["options"][idx]
        word = state["word"]
        normalized = state["normalized"]
        self.pending.pop(chat_id, None)
        self._dispatch_root(chat_id, message_id, root, word, normalized, trace)

    # ---------- نتیجه ----------
    def _dispatch_root(self, chat_id, message_id, root, word, normalized, trace=None):
        trace = trace if trace is not None else {}
        result = search_root(root, self.repo)
        log.info("search root %s => %s ayat", root, result["unique_ayahs"])
        if result["unique_ayahs"] == 0:
            self.client.send_message(chat_id, "این ریشه در داده صرفی قرآن یافت نشد.")
            trace["status"] = "not_found"
            return
        bundle = generate_report_parts(root, word, normalized, result, self.repo,
                                       out_dir=self.out_dir)
        total = bundle.total_parts
        for i, path in enumerate(bundle.paths, start=1):
            if total > 1:
                caption = (
                    f"QuranA — گزارش «{root}» — بخش {i} از {total} — "
                    f"{result['distinct_word_forms']} واژه، {result['unique_ayahs']} آیه "
                    "در کل. همهٔ بخش‌ها را با هم به چت‌بات بدهید؛ متن پرامپت در پیام بعدی است.")
            else:
                caption = (
                    f"QuranA — گزارش واژه‌های هم‌ریشه «{root}» در قرآن کریم — "
                    f"{result['distinct_word_forms']} واژه، "
                    f"{result['unique_ayahs']} آیه. متن پرامپت گفت‌وگو در پیام بعدی است.")
            try:
                self.client.send_document(chat_id, path, caption=caption)
            except Exception as exc:
                log.exception("ارسال فایل شکست خورد")
                trace["status"] = "send_error"
                trace["error"] = type(exc).__name__
                self.client.send_message(chat_id, MSG_SEND_FAILED.format(err=exc))
                return

        # متن آمادهٔ کپی برای چت‌بات، همراه همان فایل(های) پیوست
        prompt = build_chat_prompt(root, word, normalized, result,
                                   part_count=total, report_id=bundle.report_id)
        try:
            self.client.send_message(chat_id, prompt)
        except Exception:
            log.exception("ارسال متن پرامپت شکست خورد (فایل قبلاً ارسال شده است)")

        # پیشنهاد ادامهٔ بررسی (بر پایهٔ هم‌نشینی در قرآن)
        if bundle.hints:
            try:
                self.client.send_message(chat_id, render_hint_message(bundle.hints))
            except Exception:
                log.exception("ارسال پیشنهاد ادامهٔ بررسی شکست خورد")

        # پرامپت تک‌فایلی برای /analyze؛ آنجا کل متن در یک درخواست می‌رود.
        analyze_prompt = prompt if total == 1 else build_chat_prompt(
            root, word, normalized, result, part_count=1)

        # ذخیرهٔ آخرین گزارش برای تحلیل اختیاری با /analyze
        self.last_report[chat_id] = {
            "root": root,
            "word": word,
            "normalized": normalized,
            "prompt": analyze_prompt,
            "report_paths": list(bundle.paths),
            "report_id": bundle.report_id,
        }
        while len(self.last_report) > LAST_REPORT_LIMIT:
            self.last_report.pop(next(iter(self.last_report)), None)

        trace.update(status="report", root=root, forms=result["distinct_word_forms"],
                     ayahs=result["unique_ayahs"], parts=total)

        if self.llm and self.llm.ready:
            try:
                self.client.send_message(chat_id, MSG_ANALYZE_HINT)
            except Exception:
                log.exception("ارسال راهنمای تحلیل هوشمند شکست خورد")

    # ---------- شناسهٔ گفت‌وگو / کانال ----------
    def _send_chat_id(self, chat_id, meta=None):
        extra = ""
        if meta is not None:
            rows = []
            if meta.chat_title:
                rows.append("عنوان: " + meta.chat_title)
            if meta.username:
                rows.append("نام کاربری: @" + meta.username.lstrip("@"))
            if meta.user_id:
                rows.append("شناسهٔ کاربر: " + str(meta.user_id))
            if rows:
                extra = "\n" + "\n".join(rows)
        self.client.send_message(chat_id, MSG_ID.format(
            chat_id=chat_id,
            chat_type=getattr(meta, "chat_type", "private") if meta else "private",
            extra=extra))

    def _send_forward_info(self, chat_id, meta):
        title = meta.forward_chat_title or "بدون عنوان"
        lines = [f"این پیام از کانال «{title}» فوروارد شده است.",
                 f"شناسهٔ کانال: {meta.forward_chat_id}"]
        if meta.forward_chat_username:
            lines.append("نام کاربری: @" + meta.forward_chat_username.lstrip("@"))
        lines.append("برای ثبت لاگ فعالیت، این شناسه را در ACTIVITY_LOG_CHAT_ID قرار دهید.")
        self.client.send_message(chat_id, "\n".join(lines))

    # ---------- تحلیل هوشمند (NVIDIA NIM / DeepSeek) ----------
    def _handle_analyze(self, chat_id, trace=None):
        trace = trace if trace is not None else {}
        trace["status"] = "analyze"
        if not (self.llm and self.llm.ready):
            self.client.send_message(chat_id, MSG_ANALYZE_DISABLED)
            return

        ctx = self.last_report.get(chat_id)
        paths = list(ctx.get("report_paths") or []) if ctx else []
        if ctx:
            trace["root"] = ctx.get("root", "")
        if not paths or not all(Path(p).exists() for p in paths):
            self.client.send_message(chat_id, MSG_ANALYZE_NO_REPORT)
            return

        with self._analyze_lock:
            if chat_id in self._analyzing:
                self.client.send_message(chat_id, MSG_ANALYZE_BUSY)
                return
            self._analyzing.add(chat_id)

        self.client.send_message(chat_id, MSG_ANALYZE_STARTED.format(root=ctx["root"]))

        if self.async_llm:
            t = threading.Thread(
                target=self._run_analysis,
                args=(chat_id, dict(ctx)),
                daemon=True,
                name=f"llm-analyze-{chat_id}",
            )
            t.start()
        else:
            self._run_analysis(chat_id, dict(ctx))

    def _run_analysis(self, chat_id, ctx: dict):
        try:
            paths = ctx.get("report_paths") or []
            report_text = "\n\n".join(
                Path(p).read_text(encoding="utf-8") for p in paths)
            analysis = self.llm.analyze_report(ctx["prompt"], report_text)
            header = f"تحلیل هوشمند قرآنی ریشهٔ «{ctx['root']}» (واژه: «{ctx['word']}»)\n\n"
            chunks = split_message(header + analysis, limit=3900)
            for chunk in chunks:
                self.client.send_message(chat_id, chunk)
        except LLMError as exc:
            log.warning("تحلیل هوشمند ناموفق برای chat=%s (%s): %s", chat_id, exc.code, exc.message)
            try:
                self.client.send_message(chat_id, MSG_ANALYZE_FAILED.format(err=exc.message))
            except Exception:
                log.exception("ارسال پیام خطای تحلیل هوشمند شکست خورد")
        except Exception as exc:
            log.exception("خطای پیش‌بینی‌نشده در تحلیل هوشمند برای chat=%s: %s", chat_id, exc)
            try:
                self.client.send_message(
                    chat_id,
                    MSG_ANALYZE_FAILED.format(err="خطای داخلی در پردازش تحلیل."),
                )
            except Exception:
                pass
        finally:
            with self._analyze_lock:
                self._analyzing.discard(chat_id)
