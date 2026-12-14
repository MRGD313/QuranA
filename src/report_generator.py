"""تولید فایل متنی گزارش واژه‌های هم‌ریشه (UTF-8، بدون بازنویسی متن آیات).

چرا چندبخشی؟
    برخی چت‌بات‌ها (مثلاً DeepSeek) فایل متنی بزرگ را کامل نمی‌خوانند و صریح
    می‌گویند «فقط بخشی از فایل خوانده شد». اگر گزارش یک فایل بزرگ باشد، مدل
    ممکن است با دیدن بخشی از آیات، تحلیلی ناقص ولی مطمئن ارائه دهد.
    بنابراین گزارش‌های بزرگ به بخش‌هایی با سقف نویسه تقسیم می‌شوند.

قواعد هر بخش:
    - شناسهٔ مشترک گزارش (RPT-XXXXXXXX) و شمارهٔ «k از n» دارد؛
    - تعداد آیات همان بخش و بازهٔ آیات را اعلام می‌کند؛
    - با خط پایان یکتا (RPT-XXXXXXXX-Pk) بسته می‌شود تا مدل بتواند
      کامل‌بودن دریافت را بررسی کند؛
    - هیچ آیه‌ای بین دو بخش نصف نمی‌شود؛ هر آیه دقیقاً در یک بخش است.
"""
import hashlib
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone, timedelta
from pathlib import Path

from config import (QURAN_TEXT_SOURCE, MORPHOLOGY_SOURCE, REPORTS_DIR,
                    REPORT_PART_MAX_CHARS)
from .semantic_hints import suggest_related_roots

TEHRAN_TZ = timezone(timedelta(hours=3, minutes=30))
WIDTH = 60
# فضای تقریبی سرصفحه + پاصفحهٔ هر بخش که هنگام بسته‌بندی رزرو می‌شود.
_PART_OVERHEAD = 2400


def _line(char="=", width=WIDTH):
    return char * width


@dataclass
class _Item:
    """یک بلوک اتمی از گزارش (فهرست واژه یا یک آیهٔ کامل)."""
    text: str
    surah: int = 0
    ayah: int = 0

    @property
    def has_ayah(self) -> bool:
        return self.surah > 0


# ---------------- نام و شناسه ----------------
def _stamp() -> str:
    return datetime.now(TEHRAN_TZ).strftime("%Y%m%d_%H%M%S")


def _safe_stem(root: str) -> str:
    return re.sub(r"[\\/:*?\"<>|\s]+", "_", root).strip("_")


def _report_filename(root: str, stamp: str, part: int = 0, total: int = 0) -> str:
    stem = _safe_stem(root)
    if total > 1:
        return f"quran_roots_{stem}_{stamp}_part{part}of{total}.txt"
    return f"quran_roots_{stem}_{stamp}.txt"


def _report_id(root: str, stamp: str, unique_ayahs: int) -> str:
    digest = hashlib.sha1(f"{root}|{stamp}|{unique_ayahs}".encode("utf-8")).hexdigest()
    return "RPT-" + digest[:8].upper()


# ---------------- ساخت بلوک‌ها ----------------
def _forms_items(result: dict, budget: int) -> list:
    """فهرست واژه‌های هم‌ریشه؛ در صورت نیاز به چند بلوک شکسته می‌شود."""
    forms = result.get("forms") or {}
    if not forms:
        return [_Item(
            "فهرست واژه‌های هم‌ریشه\n" + _line("-") + "\n\n"
            "واژه‌ای برای این ریشه یافت نشد.\n")]

    blocks = []
    for i, (key, info) in enumerate(
            sorted(forms.items(), key=lambda x: (-x[1]["count"], x[0][0])), start=1):
        arabic_word, norm = key
        vocalized = "، ".join(sorted(info.get("vocalized", []))) or "—"
        tags = "، ".join(sorted(info["tags"])) or "نامشخص"
        blocks.append((
            i,
            f"{pes_num(i)}. واژه: {arabic_word}\n"
            f"   صورت اعراب‌گذاری‌شده: {vocalized}\n"
            f"   صورت نرمال‌شده (برای جست‌وجو): {norm}\n"
            f"   نوع صرفی: {tags}\n"
            f"   تعداد رخداد: {info['count']}\n\n",
        ))

    chunks = []
    cur, cur_len, cur_start = [], 0, 1
    for number, text in blocks:
        if cur and cur_len + len(text) > budget:
            chunks.append((cur_start, number - 1, "".join(t for _n, t in cur)))
            cur, cur_len, cur_start = [], 0, number
        cur.append((number, text))
        cur_len += len(text)
    if cur:
        chunks.append((cur_start, cur[-1][0], "".join(t for _n, t in cur)))

    items = []
    for idx, (start_no, end_no, body) in enumerate(chunks):
        if idx == 0:
            title = "فهرست واژه‌های هم‌ریشه"
        else:
            title = (f"فهرست واژه‌های هم‌ریشه (ادامه: واژهٔ {pes_num(start_no)} "
                     f"تا {pes_num(end_no)})")
        items.append(_Item(title + "\n" + _line("-") + "\n\n" + body))
    return items


def _suggestion_block(hints: list) -> str:
    """پیشنهاد ادامهٔ پژوهش؛ کاملاً برگرفته از همنشینی در قرآن."""
    if not hints:
        return ""
    lines = [
        _line("-"),
        "پیشنهاد ادامهٔ پژوهش (بر اساس هم‌نشینی در آیات این گزارش)",
        _line("-"),
        "",
    ]
    for i, hint in enumerate(hints, start=1):
        lemma = f" (مدخل نمونه: {hint.lemma})" if hint.lemma else ""
        lines.append(
            f"{pes_num(i)}. ریشه «{hint.root}»{lemma} — "
            f"{pes_num(hint.shared_verses)} آیهٔ مشترک با این ریشه؛ "
            f"این ریشه در {pes_num(hint.total_verses)} آیهٔ قرآن آمده است — "
            f"نمونه: سوره {hint.example_surah}، آیه {hint.example_ayah}")
    lines += [
        "",
        "این پیشنهادها فقط از هم‌نشینی آماری در خود قرآن ساخته شده‌اند، نه از "
        "فهرست مترادف/متضاد بیرونی یا حدس مدل زبانی.",
        "برای بررسی هر کدام، همان واژه یا ریشه را به ربات بفرستید.",
        "",
    ]
    return "\n".join(lines) + "\n"


def _stats_block(result: dict, hints: list = None) -> str:
    """آمار نهایی، پیشنهاد ادامه و منابع؛ به آخرین آیهٔ گزارش چسبانده می‌شود."""
    return (
        _line("-") + "\n"
        "آمار نهایی\n"
        + _line("-") + "\n"
        "\n"
        f"تعداد واژه‌های قرآنی متمایز: {result['distinct_word_forms']}\n"
        f"تعداد رخدادهای صرفی: {result['lexical_events']}\n"
        f"تعداد آیات یکتا: {result['unique_ayahs']}\n"
        "\n"
        + _suggestion_block(hints or [])
        + _line("-") + "\n"
        "منابع و محدودیت‌ها\n"
        + _line("-") + "\n"
        "\n"
        "منبع متن قرآن: " + QURAN_TEXT_SOURCE + "\n"
        "نسخه یا شناسه انتشار: فایل رسمی قابل دانلود از tanzil.net (قابل بررسی و تکرار).\n"
        "منبع داده صرفی: " + MORPHOLOGY_SOURCE +
        " — ریشه‌ها بر اساس بررسی نویسه‌به‌نویسه تطبیق داده شدند.\n"
        "محدودیت‌های احتمالی: در برخی آیه‌های ابتدایی سوره‌ها، بسم‌الله پیش‌آمده در متن "
        "جهت جست‌وجو حذف شده اما در نمایش متن آیات موجود است و بازنویسی نشده است.\n"
        "تمام آیات به‌ترتیب و بدون تکرار از متن مرجع استخراج و در بخش‌های همین گزارش "
        "گنجانده شده‌اند.\n"
    )


def _verse_items(result: dict, repo, hints: list = None) -> list:
    """هر آیه یک بلوک اتمی؛ تیتر بخش به اولین بلوک چسبیده است."""
    root = result["root"]
    items = []
    heading_done = False
    for group in result["ayat"]:
        name_ar, _name_en = repo.surah_name(group.surah)
        word_list = "؛ ".join(
            o.word_arabic for o in sorted(group.words, key=lambda o: o.word_pos))
        text = (
            f"[{name_ar} — سوره {group.surah}, آیه {group.ayah}]\n"
            "\n"
            # متن عربی آیه عیناً از منبع مرجع، بدون هیچ تغییری
            f"{group.text}\n"
            "\n"
            f"واژه یا واژه‌های هم‌ریشه موجود در آیه: {word_list}\n"
            f"ریشه صرفی: {root}\n"
            "\n"
        )
        if not heading_done:
            text = "آیات قرآن\n" + _line("-") + "\n\n" + text
            heading_done = True
        items.append(_Item(text, group.surah, group.ayah))
    if items:
        # آمار، پیشنهاد ادامه و منابع همیشه در آخرین بلوک آیات می‌مانند.
        items[-1].text += _stats_block(result, hints)
    return items


def _pack(items: list, budget: int) -> list:
    """بسته‌بندی حریصانهٔ بلوک‌ها؛ هر بلوک کامل در یک بخش می‌ماند."""
    parts, cur, cur_len = [], [], 0
    for item in items:
        if cur and cur_len + len(item.text) > budget:
            parts.append(cur)
            cur, cur_len = [], 0
        cur.append(item)
        cur_len += len(item.text)
    if cur:
        parts.append(cur)
    return parts or [[]]


# ---------------- رندر بخش‌ها ----------------
def _header_lines(idx: int, total: int, items: list, root: str, input_word: str,
                  normalized: str, result: dict, lemma: str, report_id: str,
                  now: str) -> list:
    lines = []
    add = lines.append
    ayahs = [it for it in items if it.has_ayah]
    add(_line())
    add("گزارش واژه‌های هم‌ریشه در قرآن کریم — QuranA")
    add(_line())
    add("")
    add("شناسهٔ گزارش: " + report_id)
    if total > 1:
        add(f"شمارهٔ بخش: {pes_num(idx)} از {pes_num(total)}")
        add("وضعیت: این گزارش چندبخشی است؛ تحلیل کامل فقط با خواندن همهٔ بخش‌ها معتبر است.")
    else:
        add("شمارهٔ بخش: ۱ از ۱ (فایل کامل و بخش‌بندی‌نشده)")
    if ayahs:
        first, last = ayahs[0], ayahs[-1]
        add(f"آیات این بخش: {pes_num(len(ayahs))} آیه — از «سوره {first.surah}، "
            f"آیه {first.ayah}» تا «سوره {last.surah}، آیه {last.ayah}»")
    else:
        add("آیات این بخش: ۰ آیه (این بخش فقط فهرست واژه‌ها را دارد)")
    if total > 1:
        add(f"مجموع آیات گزارش در همهٔ بخش‌ها: {pes_num(result['unique_ayahs'])} آیه")
    else:
        add(f"مجموع آیات گزارش: {pes_num(result['unique_ayahs'])} آیه")
    add("")
    add("کلمه ورودی:    " + input_word)
    add("صورت نرمال‌شده: " + normalized)
    add("ریشه تشخیص‌داده‌شده: " + root)
    if lemma:
        add("مدخل نمونه: " + lemma)
    add("وضعیت اطمینان تحلیل: ریشه بر اساس داده رسمی Quranic Arabic Corpus 0.4 استخراج شد.")
    add("منبع داده صرفی: " + MORPHOLOGY_SOURCE)
    add("نسخه متن قرآن: " + QURAN_TEXT_SOURCE)
    add("تاریخ تولید:   " + now)
    add("")
    if total > 1:
        add("راهنمای خواندن: پیش از تحلیل، بخش‌های دریافتی را فهرست کن، «آیات این بخش» را "
            "جمع بزن (باید با مجموع کل برابر باشد) و ببین خط پایان هر بخش را داری.")
    else:
        add("راهنمای خواندن: پیش از تحلیل، «آیات این بخش» را با تعداد آیات قابل مشاهده "
            "مقایسه کن و مطمئن شو خط پایان گزارش را می‌بینی.")
    add("")
    return lines


def _footer_lines(idx: int, total: int, items: list, result: dict,
                  report_id: str) -> list:
    lines = []
    add = lines.append
    ayahs = [it for it in items if it.has_ayah]
    add(_line("-"))
    if total > 1:
        add(f"=== پایان بخش {pes_num(idx)} از {pes_num(total)} — "
            f"شناسهٔ {report_id}-P{idx} ===")
    else:
        add(f"=== پایان گزارش — شناسهٔ {report_id}-P1 ===")
    if ayahs:
        add(f"آخرین آیهٔ این بخش: سوره {ayahs[-1].surah}، آیه {ayahs[-1].ayah}")
    if idx < total:
        add("ادامهٔ گزارش در بخش بعدی است.")
        add(f"بخش‌های باقی‌مانده: {pes_num(total - idx)}")
    else:
        add(f"همهٔ {pes_num(result['unique_ayahs'])} آیهٔ گزارش در {pes_num(total)} "
            "بخش ارائه شد.")
    add("")
    return lines


def _render_part(idx: int, total: int, items: list, root: str, input_word: str,
                 normalized: str, result: dict, lemma: str, report_id: str,
                 now: str) -> str:
    header = _header_lines(idx, total, items, root, input_word, normalized,
                           result, lemma, report_id, now)
    footer = _footer_lines(idx, total, items, result, report_id)
    body = "\n\n".join(item.text.strip("\n") for item in items)
    text = "\n".join(header) + "\n" + body + "\n\n" + "\n".join(footer)
    return text.replace("\r\n", "\n") + "\n"


@dataclass
class ReportBundle:
    """نتیجهٔ تولید گزارش: یک یا چند فایل بخش‌بندی‌شده."""
    paths: list
    report_id: str
    total_parts: int
    unique_ayahs: int
    hints: list = field(default_factory=list)

    @property
    def single(self) -> bool:
        return self.total_parts == 1


# ---------------- API ----------------
def generate_report_parts(root: str, input_word: str, normalized: str, result: dict,
                          repo, out_dir: Path = None, max_chars: int = None,
                          hints: list = None) -> ReportBundle:
    """تولید گزارش؛ اگر از سقف نویسه بیشتر شود، چند فایل بخش‌بندی‌شده می‌سازد."""
    out_dir = Path(out_dir) if out_dir else REPORTS_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    limit = int(max_chars or REPORT_PART_MAX_CHARS)
    stamp = _stamp()
    report_id = _report_id(root, stamp, result.get("unique_ayahs", 0))
    now = datetime.now(TEHRAN_TZ).strftime("%Y-%m-%d %H:%M:%S")
    lemma = repo.lemma_example(root) or ""

    budget = max(2000, limit - _PART_OVERHEAD)
    if hints is None:
        try:
            hints = suggest_related_roots(repo, root)
        except Exception:
            # پیشنهادها بخش اختیاری‌اند و نباید تولید گزارش را بشکنند.
            hints = []
    hints = list(hints or [])
    verse_items = _verse_items(result, repo, hints)
    assert verse_items, "گزارش خالی است"

    texts = []
    for _attempt in range(6):
        items = _forms_items(result, budget) + verse_items
        groups = _pack(items, budget)
        texts = [_render_part(i, len(groups), g, root, input_word, normalized,
                              result, lemma, report_id, now)
                 for i, g in enumerate(groups, start=1)]
        longest = max(len(t) for t in texts)
        if longest <= limit:
            break
        budget = max(1000, budget - (longest - limit + 100))

    paths = []
    total = len(texts)
    for i, text in enumerate(texts, start=1):
        path = out_dir / _report_filename(root, stamp, i, total)
        path.write_bytes(text.encode("utf-8"))
        paths.append(path)
    return ReportBundle(paths=paths, report_id=report_id, total_parts=total,
                        unique_ayahs=result.get("unique_ayahs", 0), hints=hints)


def generate_report(root: str, input_word: str, normalized: str, result: dict,
                    repo, out_dir: Path = None) -> Path:
    """گزارش تک‌فایلی (بدون بخش‌بندی) — برای تحلیل محلی و سازگاری عقب‌رو."""
    return generate_report_parts(root, input_word, normalized, result, repo,
                                 out_dir=out_dir, max_chars=10 ** 9).paths[0]


PES_DIGITS = "۰۱۲۳۴۵۶۷۸۹"


def pes_num(n: int) -> str:
    return "".join(PES_DIGITS[int(d)] for d in str(n))
