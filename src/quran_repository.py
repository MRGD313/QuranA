"""دسترسی به متن قرآن و داده‌های صرفی ذخیره‌شده در quran.db.

جدول‌ها و ساختار:
  ayat(surah, ayah, text)               -- متن Uthmani (بدون بسم‌الله پیش‌سرهای تکراری)
  words(surah, ayah, word_pos, buck, arabic, norm)
  segments(surah, ayah, word_pos, seg_pos, buck, tag, lemma, root, features)
"""
import sqlite3
from pathlib import Path

# پیشوندهای عربی «ال» به‌همراه حروف پیش از آن (و/ف/ب/ك/ل) که در رسم‌الخط
# قرآن به واژه می‌چسبند. ترتیب: بلندترها اول.
_AL_PREFIXES = (
    "وبال", "فبال", "وكال", "فكال", "ولل", "فلل",
    "وال", "فال", "بال", "كال", "لل", "ال",
)


class QuranRepository:
    def __init__(self, db_path):
        self.db_path = Path(db_path)
        self._conn = None
        self._surah_names = {}

    def connect(self):
        if not self.db_path.exists():
            raise FileNotFoundError(f"پایگاه داده پیدا نشد: {self.db_path} (ابتدا scripts/prepare_data.py را اجرا کنید)")
        # check_same_thread=False: در حالت webhook، درخواست‌ها در threadهای
        # جداگانهٔ سرور HTTP پردازش می‌شوند. دسترسی‌ها با قفل BotHandler
        # سریال می‌شوند و پایگاه داده فقط خوانده می‌شود.
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        cols = {r["name"] for r in self._conn.execute("PRAGMA table_info(words)")}
        self._has_norm_loose = "norm_loose" in cols
        self._load_surah_names()
        return self

    def close(self):
        if self._conn:
            self._conn.close()
            self._conn = None

    def _load_surah_names(self):
        cur = self._conn.execute("SELECT index_, name_ar, name_en FROM surahs")
        self._surah_names = {r["index_"]: (r["name_ar"], r["name_en"]) for r in cur}

    def surah_name(self, surah_no: int):
        return self._surah_names.get(surah_no, ("", ""))

    def get_ayah(self, surah: int, ayah: int) -> str:
        cur = self._conn.execute("SELECT text FROM ayat WHERE surah=? AND ayah=?", (surah, ayah))
        row = cur.fetchone()
        return row["text"] if row else None

    def distinct_roots(self):
        cur = self._conn.execute("SELECT DISTINCT root FROM segments WHERE root != '' ORDER BY root")
        return [r["root"] for r in cur]

    def lemmas_by_norm(self, norm):
        """تمام واژه‌های قرآنی که فرم نرمال‌شده‌شان با ورودی برابر است.

        علاوه بر تطبیق دقیق، نسخهٔ بدون همزهٔ مستقل (ء) هم بررسی می‌شود؛ چون
        رسم‌الخط عثمانی همزه را گاهی مستقل (ءَايَة) و گاهی ترکیبی (ٱلْـَٔايَة)
        می‌نویسد و نرمال‌سازی ترکیبی را حذف می‌کند.
        """
        loose = norm.replace("\u0621", "")
        if getattr(self, "_has_norm_loose", False):
            where = "words.norm=? OR words.norm_loose=?"
        else:
            # سازگاری با پایگاه داده‌های قدیمی (قبل از افزودن ستون)
            where = "words.norm=? OR REPLACE(words.norm, '\u0621', '')=?"
        cur = self._conn.execute(
            "SELECT DISTINCT segments.root AS root, segments.lemma AS lemma, "
            "segments.lemma_norm AS lemma_norm, COALESCE(words.surface, words.arabic) AS arabic "
            "FROM segments JOIN words ON segments.surah=words.surah "
            "AND segments.ayah=words.ayah AND segments.word_pos=words.word_pos "
            "WHERE (" + where + ") AND segments.root != ''", (norm, loose))
        rows = [dict(r) for r in cur]
        out = []
        seen = set()
        for r in rows:
            key = (r["arabic"], r["lemma"], r["root"])
            if key not in seen:
                seen.add(key)
                out.append(r)
        return out

    def lemmas_by_lemma_norm(self, norm):
        """واژه‌هایی که مدخل (lemma) نرمال‌شده‌شان با ورودی برابر است.

        برای واژه‌هایی که در متن قرآن فقط با اعراب/پسوند آمده‌اند: مثلاً
        «استکبار» در قرآن به‌صورت «ٱسْتِكْبَارًا» (نرمال: استكبارا) آمده،
        ولی مدخل آن «استکبار» است.
        """
        loose = norm.replace("\u0621", "")
        cur = self._conn.execute(
            "SELECT DISTINCT segments.root AS root, segments.lemma AS lemma, "
            "segments.lemma_norm AS lemma_norm, COALESCE(words.surface, words.arabic) AS arabic "
            "FROM segments JOIN words ON segments.surah=words.surah "
            "AND segments.ayah=words.ayah AND segments.word_pos=words.word_pos "
            "WHERE (segments.lemma_norm=? OR REPLACE(segments.lemma_norm, '\u0621', '')=?) "
            "AND segments.root != ''", (norm, loose))
        rows = [dict(r) for r in cur]
        out, seen = [], set()
        for r in rows:
            key = (r["arabic"], r["lemma"], r["root"])
            if key not in seen:
                seen.add(key)
                out.append(r)
        return out

    def lemmas_by_prefixed_norm(self, norm):
        """واژه‌هایی که پس از حذف «ال» (و حروف پیش از آن) با ورودی برابرند.

        مثال: «صابرین» در قرآن همیشه با «ال» یا پیشوند آمده
        (ٱلصَّٰبِرِينَ، وَٱلصَّٰبِرِينَ، لِلصَّٰبِرِينَ)؛ این روش آن‌ها را پیدا می‌کند.
        """
        if len(norm) < 2:
            return []
        cur = self._conn.execute(
            "SELECT DISTINCT segments.root AS root, segments.lemma AS lemma, "
            "segments.lemma_norm AS lemma_norm, COALESCE(words.surface, words.arabic) AS arabic, "
            "words.norm AS norm "
            "FROM segments JOIN words ON segments.surah=words.surah "
            "AND segments.ayah=words.ayah AND segments.word_pos=words.word_pos "
            "WHERE words.norm LIKE ? AND segments.root != ''", ("%" + norm,))
        out, seen = [], set()
        for r in cur:
            full = r["norm"] or ""
            stripped = None
            for prefix in _AL_PREFIXES:
                if full.startswith(prefix) and full[len(prefix):] == norm:
                    stripped = full[len(prefix):]
                    break
            if stripped is None:
                continue
            key = (r["arabic"], r["lemma"], r["root"])
            if key not in seen:
                seen.add(key)
                out.append(dict(r))
        return out

    def lemma_example(self, root):
        """پرتکرارترین مدخل (lemma) یک ریشه، برای نمایش کنار ریشه."""
        cur = self._conn.execute(
            "SELECT lemma FROM segments WHERE root=? AND lemma != '' "
            "GROUP BY lemma ORDER BY COUNT(*) DESC LIMIT 1", (root,))
        row = cur.fetchone()
        return row["lemma"] if row else ""

    def roots_by_norm(self, norm):
        """ریشه‌هایی که شکل نرمال‌شده آنها با ورودی برابر است (مثلاً ورودی خود ریشه است)."""
        cur = self._conn.execute(
            "SELECT DISTINCT root FROM segments WHERE root != ''")
        return [r["root"] for r in cur if r["root"] == norm]

    def occurrences_of_root(self, root):
        """تمام رخدادهای یک ریشه در قرآن: هر segment با واژه پوشاننده."""
        cur = self._conn.execute(
            "SELECT w.surah, w.ayah, w.word_pos, COALESCE(w.surface, w.arabic) AS word_arabic, "
            "w.arabic AS decoded, w.norm, "
            "s.tag, s.lemma, s.lemma_norm "
            "FROM segments s JOIN words w ON "
            "w.surah=s.surah AND w.ayah=s.ayah AND w.word_pos=s.word_pos "
            "WHERE s.root=? ORDER BY w.surah, w.ayah, w.word_pos", (root,))
        rows = [dict(r) for r in cur]
        for r in rows:
            r["arabic"] = r["word_arabic"]  # فرم واقعی متن قرآن (نسخه مرجع)
        return rows

    def word_form_by_surah_ayah_pos(self, surah, ayah, word_pos):
        cur = self._conn.execute(
            "SELECT COALESCE(surface, arabic) AS arabic, norm FROM words WHERE surah=? AND ayah=? AND word_pos=?",
            (surah, ayah, word_pos))
        row = cur.fetchone()
        return dict(row) if row else None

    def stats(self):
        ayat_count = self._conn.execute("SELECT COUNT(*) AS c FROM ayat").fetchone()["c"]
        word_count = self._conn.execute("SELECT COUNT(*) AS c FROM words").fetchone()["c"]
        seg_count = self._conn.execute("SELECT COUNT(*) AS c FROM segments").fetchone()["c"]
        root_count = self._conn.execute("SELECT COUNT(DISTINCT root) AS c FROM segments WHERE root != ''").fetchone()["c"]
        return {"ayat": ayat_count, "words": word_count, "segments": seg_count, "roots": root_count}
