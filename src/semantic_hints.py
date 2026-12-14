"""پیشنهاد ریشه‌های هم‌نشین، فقط بر پایهٔ دادهٔ خود قرآن.

روش (بدون هیچ منبع بیرونی، مترادف‌فهرست یا حدس مدل زبانی):

1. آیات یکتاهای ریشهٔ ورودی از جدول ``segments`` استخراج می‌شود.
2. برای هر ریشهٔ دیگر، تعداد آیات مشترک با آن آیات شمرده می‌شود.
3. ریشه‌های فاقد صورت محتوایی (اسم/فعل/صفت/اسم خاص) در همان آیات مشترک
   کنار گذاشته می‌شوند تا حروف و نقش‌نماها پیشنهاد نشوند.
4. امتیاز شباهت جاکارد: ``shared / (n_root + n_candidate - shared)``؛
   این امتیاز ریشه‌های کم‌رخداد را که فقط تصادفی یکی‌دو آیه مشترک دارند
   جریمه می‌کند.

خروجی فقط «پیشنهاد ادامهٔ بررسی» است، نه داوری معنایی (مترادف/متضاد).
هر پیشنهاد با تعداد آیات مشترک و یک آیهٔ نمونه مستند می‌شود.
"""
from dataclasses import dataclass

MIN_SHARED_VERSES = 3
MAX_CANDIDATES = 200
CONTENT_TAGS = ("N", "V", "ADJ", "PN")
# ریشه‌های بسیار فراگیر تقریباً با همه‌چیز هم‌نشین‌اند و پیشنهادشان کم‌اطلاع
# است؛ به‌جای حذف دستی، با سقف آماری کنار گذاشته می‌شوند.
MAX_CANDIDATE_TOTAL = 800
_CACHE = {}
_CACHE_LIMIT = 128


@dataclass
class RootHint:
    root: str
    lemma: str
    shared_verses: int
    total_verses: int
    score: float
    example_surah: int
    example_ayah: int

    @property
    def example(self) -> str:
        return f"{self.example_surah}:{self.example_ayah}"


def _co_occurrence(conn, root: str):
    cur = conn.execute(
        "SELECT s.root AS root, COUNT(DISTINCT s.surah * 1000 + s.ayah) AS shared "
        "FROM segments AS s "
        "JOIN (SELECT DISTINCT surah, ayah FROM segments WHERE root = ?) AS t "
        "  ON s.surah = t.surah AND s.ayah = t.ayah "
        "WHERE s.root != '' AND s.root != ? "
        "GROUP BY s.root HAVING shared >= ? "
        "ORDER BY shared DESC LIMIT ?",
        (root, root, MIN_SHARED_VERSES, MAX_CANDIDATES))
    return [(r["root"], r["shared"]) for r in cur]


def _totals(conn, roots):
    roots = list(roots)
    if not roots:
        return {}
    marks = ",".join("?" * len(roots))
    cur = conn.execute(
        f"SELECT root, COUNT(DISTINCT surah * 1000 + ayah) AS total "
        f"FROM segments WHERE root IN ({marks}) GROUP BY root", roots)
    return {r["root"]: r["total"] for r in cur}


def _content_roots_shared(conn, root: str):
    """ریشه‌هایی که در آیات مشترک، دست‌کم یک صورت محتوایی دارند."""
    marks = ",".join("?" * len(CONTENT_TAGS))
    cur = conn.execute(
        f"SELECT DISTINCT s.root FROM segments AS s "
        f"JOIN (SELECT DISTINCT surah, ayah FROM segments WHERE root = ?) AS t "
        f"  ON s.surah = t.surah AND s.ayah = t.ayah "
        f"WHERE s.tag IN ({marks}) AND s.root != '' AND s.root != ?",
        (root, *CONTENT_TAGS, root))
    return {r[0] for r in cur}


def _example_verse(conn, root: str, candidate: str):
    row = conn.execute(
        "SELECT MIN(s.surah * 1000 + s.ayah) FROM segments AS s "
        "JOIN (SELECT DISTINCT surah, ayah FROM segments WHERE root = ?) AS t "
        "  ON s.surah = t.surah AND s.ayah = t.ayah "
        "WHERE s.root = ?", (root, candidate)).fetchone()
    if not row or not row[0]:
        return None
    return divmod(int(row[0]), 1000)


def suggest_related_roots(repo, root: str, limit: int = 3) -> list:
    """حداکثر ``limit`` ریشهٔ هم‌نشین با مستند قرآنی برمی‌گرداند."""
    if not root or limit <= 0:
        return []
    key = (str(repo.db_path), root, limit)
    cached = _CACHE.get(key)
    if cached is not None:
        return list(cached)

    conn = repo._conn
    target_total = conn.execute(
        "SELECT COUNT(DISTINCT surah * 1000 + ayah) FROM segments WHERE root = ?",
        (root,)).fetchone()[0]
    if not target_total:
        _remember(key, [])
        return []

    pairs = _co_occurrence(conn, root)
    if not pairs:
        _remember(key, [])
        return []
    totals = _totals(conn, (candidate for candidate, _ in pairs))
    content = _content_roots_shared(conn, root)

    ranked = []
    for candidate, shared in pairs:
        total = totals.get(candidate, 0)
        if candidate not in content or total <= 0 or total > MAX_CANDIDATE_TOTAL:
            continue
        score = shared / (target_total + total - shared)
        ranked.append((score, shared, candidate))
    ranked.sort(key=lambda item: (-item[0], -item[1], item[2]))

    hints = []
    seen = set()
    for score, shared, candidate in ranked:
        if candidate in seen:
            continue
        example = _example_verse(conn, root, candidate)
        if not example:
            continue
        seen.add(candidate)
        hints.append(RootHint(
            root=candidate,
            lemma=repo.lemma_example(candidate) or "",
            shared_verses=shared,
            total_verses=totals[candidate],
            score=round(score, 4),
            example_surah=example[0],
            example_ayah=example[1],
        ))
        if len(hints) >= limit:
            break

    _remember(key, hints)
    return list(hints)


def _remember(key, hints):
    if len(_CACHE) >= _CACHE_LIMIT:
        _CACHE.pop(next(iter(_CACHE)), None)
    _CACHE[key] = list(hints)
