"""آزمون‌های هسته: نرمال‌سازی، Buckwalter، تشخیص ریشه، جست‌وجو، گزارش، منطق ربات."""
import re
import sys
from pathlib import Path

import pytest

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from src.text_normalizer import normalize_arabic, normalize_word, valid_word, detect_script
from src.buckwalter import buckwalter_to_arabic, arabic_to_buckwalter
from src.morphology import resolve_roots
from src.search_service import search_root
from src.report_generator import generate_report, generate_report_parts, pes_num
from src.bot_handler import (BotHandler, MSG_START, MSG_EMPTY, MSG_MULTI_WORDS,
                             MSG_INVALID_CHAR, MSG_PERSIAN_LETTER,
                             MSG_NOT_FOUND)


VERSE_HEADER_RE = re.compile(r"\[[^\]]*— سوره (\d+), آیه (\d+)\]")
PERSIAN_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789")


def verse_keys(text):
    return [(int(a), int(b)) for a, b in VERSE_HEADER_RE.findall(text)]


def ambiguous_norm(repo):
    """پیدا کردن یک فرم نرمال واقعی ابهامدار از داده صرفی."""
    row = repo._conn.execute(
        "SELECT norm FROM words w JOIN segments s ON w.surah=s.surah AND w.ayah=s.ayah "
        "AND w.word_pos=s.word_pos WHERE s.root != '' "
        "GROUP BY norm HAVING COUNT(DISTINCT root) > 1 LIMIT 1").fetchone()
    return row[0] if row else None


# ---------------- نرمال‌سازی ----------------
def test_strip_diacritics():
    assert normalize_arabic("بِسْمِ") == "بسم"
    assert normalize_arabic("ٱلرَّحْمَٰنِ") == "الرحمان"


def test_alef_variants():
    assert normalize_arabic("أ") == "ا"
    assert normalize_arabic("إ") == "ا"
    assert normalize_arabic("ٱ") == "ا"
    assert normalize_arabic("آ") == "ا"


def test_alf_zadeh_alef():
    assert normalize_arabic("ٱللَّهُ") == normalize_arabic("اللَّهُ")


def test_tah_marbuta_and_ya():
    assert normalize_arabic("كِتَابٌ") == "كتاب"
    assert normalize_arabic("عِلْمِى") == normalize_arabic("عِلْمِي")


def test_zwnj_removed():
    zwj = "\u200c"
    assert normalize_arabic("می" + zwj + "کنم") == "\u0645\u064a\u0643\u0646\u0645"


def test_superscript_alef_removed():
    assert normalize_arabic("مَٰلِكِ") == "مالك"


def test_persian_letters_detected():
    assert detect_script("پنجره") == "persian-only-letters"
    assert detect_script("گل") == "persian-only-letters"


def test_invalid_input():
    assert not valid_word("")
    assert not valid_word("سلام علیکم")
    assert not valid_word("abc")
    assert not valid_word("12")
    assert valid_word("عَلِمَ")
    assert valid_word("كَتَبَ")


# ---------------- Buckwalter (داده رسمی) ----------------
def test_buckwalter_decode_examples():
    assert normalize_arabic(buckwalter_to_arabic("n~aAsi")) == "ناس"
    assert normalize_arabic(buckwalter_to_arabic("Elm")) == "علم"
    assert normalize_arabic(buckwalter_to_arabic("{loHamodu")) == "الحمد"


def test_buckwalter_roundtrip_letters():
    assert arabic_to_buckwalter("كتب") == "ktb"
    assert normalize_arabic(buckwalter_to_arabic(arabic_to_buckwalter("كتب"))) == normalize_arabic("كتب")


# ---------------- تشخیص ریشه ----------------
def test_root_resolve_single(repo):
    res = resolve_roots("كَتَبَ", normalize_word("كَتَبَ"), repo)
    assert res.ok and res.root == "كتب"


def test_root_resolve_direct_root_word(repo):
    res = resolve_roots("علم", normalize_word("علم"), repo)
    if res.ambiguity:
        # اگر قرآن فرم‌هایی با ریشه‌های دیگر هم دارد، ابهام به کاربر نشان داده می‌شود
        assert len(res.options) >= 2
    else:
        assert res.ok and res.root == "علم"


def test_root_ambiguity(repo):
    norm = ambiguous_norm(repo)
    if norm is None:
        pytest.skip("واژه ابهامدار در داده نیست")
    res = resolve_roots(norm, norm, repo)
    assert "ریشه" not in ""  # noop بر درستی متغیر
    assert res.ambiguity == (not res.ok and bool(res.options))
    if res.ambiguity:
        assert len(res.options) >= 2


def test_root_not_exist(repo):
    res = resolve_roots("زقشنف", normalize_word("زقشنف"), repo)
    assert not res.ok and not res.ambiguity


def test_lemma_fallback_resolves_istikbar(repo):
    """«استکبار» مدخل است و در متن «استكبارًا» آمده؛ باید با مدخل پیدا شود."""
    res = resolve_roots("استکبار", normalize_word("استکبار"), repo)
    assert res.ok and not res.ambiguity and res.root == "كبر"
    result = search_root(res.root, repo)
    assert result["unique_ayahs"] == 153


def test_lemma_fallback_resolves_inflected_lemma(repo):
    """واژه‌ای که فقط صورت جمع/مصدرش در متن آمده هم با مدخل پیدا شود."""
    for word in ["استكبار", "استکبار"]:
        res = resolve_roots(word, normalize_word(word), repo)
        assert res.ok and res.root == "كبر"


def test_article_prefix_fallback_resolves_sabireen(repo):
    """«صابرین» بدون «ال» در قرآن نیامده؛ باید با حذف پیشوند ال پیدا شود."""
    for word in ["صابرین", "صابرين", "الصابرين", "والصابرين"]:
        res = resolve_roots(word, normalize_word(word), repo)
        assert res.ok and not res.ambiguity and res.root == "صبر", word
    result = search_root("صبر", repo)
    assert result["unique_ayahs"] == 93


@pytest.mark.parametrize("word", ["آیه", "آیة", "آیات", "آيَاتُ", "آیٰت", "ٔایٰت", "الایات"])
def test_hamza_variants_resolve_to_ayah_root(repo, word):
    """همزهٔ مستقل/ترکیبی و املای فارسی نباید باعث «یافت نشد» شوند."""
    res = resolve_roots(word, normalize_word(word), repo)
    assert res.ok and not res.ambiguity
    assert res.root == "ايي"
    result = search_root(res.root, repo)
    assert result["distinct_word_forms"] == 45
    assert result["lexical_events"] == 382
    assert result["unique_ayahs"] == 353


def test_persian_ayat_offers_disambiguation(repo):
    """«آیت/ایت» فارسی با فعل «ٱئْتِ» عربی هم‌شکل است؛ نباید خودکار انتخاب شود."""
    res = resolve_roots("آیت", normalize_word("آیت"), repo)
    assert res.ambiguity and not res.ok
    roots = {o.root for o in res.options}
    assert {"اتي", "ايي"} <= roots
    ayah_option = next(o for o in res.options if o.root == "ايي")
    assert "آیت" in ayah_option.hint


def test_arabic_eeti_is_not_hijacked(repo):
    """املای عربی «إِيتِ» (با ی عربی) نباید گزینهٔ فارسی بگیرد."""
    res = resolve_roots("إِيتِ", normalize_word("إِيتِ"), repo)
    assert res.ok and not res.ambiguity and res.root == "اتي"


# ---------------- جست‌وجو و آیات ----------------
def test_search_root_real_data(repo):
    result = search_root("كتب", repo)
    assert result["unique_ayahs"] == len(result["ayat"])
    keys = [(g.surah, g.ayah) for g in result["ayat"]]
    assert keys == sorted(keys)
    assert len(keys) == len(set(keys))
    assert result["lexical_events"] >= result["distinct_word_forms"]
    assert result["unique_ayahs"] > 0


def test_occurrence_word_in_ayah(repo):
    result = search_root("علم", repo)
    for g in result["ayat"][:80]:
        for occ in g.words:
            assert occ.word_arabic in g.text


def test_sorting_and_dedup(repo):
    result = search_root("بسم", repo)
    assert len({(g.surah, g.ayah) for g in result["ayat"]}) == len(result["ayat"])


# ---------------- گزارش ----------------
def test_report_generation_utf8(repo, tmp_path):
    result = search_root("سجد", repo)
    path = generate_report("سجد", "سَجَدَ", "سجد", result, repo, out_dir=tmp_path)
    data = path.read_bytes()
    text = data.decode("utf-8")
    assert "گزارش واژه‌های هم‌ریشه در قرآن کریم" in text
    assert "مدخل نمونه:" in text
    assert "تعداد آیات یکتا: " + str(result["unique_ayahs"]) in text
    for g in result["ayat"][:30]:
        assert g.text in text


def test_report_filename_safe(repo, tmp_path):
    result = search_root("سجد", repo)
    path = generate_report("سجد", "سَجَدَ", "سجد", result, repo, out_dir=tmp_path)
    assert path.suffix == ".txt"
    bad = set('\\/:*?"<>|')
    assert not any(c in path.name for c in bad)


# ---------------- گزارش چندبخشی ----------------
def test_report_parts_cover_every_verse_once(repo, tmp_path):
    """هر آیه دقیقاً یک‌بار، به‌ترتیب، و هیچ بخشی از سقف نویسه بیشتر نشود."""
    result = search_root("سجد", repo)
    limit = 12000
    bundle = generate_report_parts("سجد", "سَجَدَ", "سجد", result, repo,
                                   out_dir=tmp_path, max_chars=limit)
    assert bundle.total_parts > 1, "گزارش باید در این سقف چندبخشی شود"
    assert len(bundle.paths) == bundle.total_parts

    texts = [p.read_text(encoding="utf-8") for p in bundle.paths]
    assert all(len(t) <= limit for t in texts), "هیچ بخشی نباید از سقف بیشتر شود"
    keys = [k for t in texts for k in verse_keys(t)]
    expected = [(g.surah, g.ayah) for g in result["ayat"]]
    assert keys == expected, "ترتیب و شمار آیات باید عیناً حفظ شود"
    assert len(set(keys)) == len(keys), "هیچ آیه‌ای نباید تکرار شود"

    for i, text in enumerate(texts, start=1):
        assert f"شناسهٔ گزارش: {bundle.report_id}" in text
        assert f"شمارهٔ بخش: {pes_num(i)} از {pes_num(bundle.total_parts)}" in text
        assert "=== پایان بخش" in text
        assert f"-P{i} ===" in text
    # آمار و منابع فقط یک‌بار (در بخش آخر)
    assert texts[-1].count("تعداد آیات یکتا: " + str(result["unique_ayahs"])) == 1
    assert sum(t.count("آمار نهایی") for t in texts) == 1
    assert sum(t.count("منابع و محدودیت‌ها") for t in texts) == 1


def test_report_part_names_and_single_file(repo, tmp_path):
    result = search_root("سجد", repo)
    bundle = generate_report_parts("سجد", "سَجَدَ", "سجد", result, repo,
                                   out_dir=tmp_path, max_chars=10 ** 9)
    assert bundle.total_parts == 1
    assert "part" not in bundle.paths[0].name
    text = bundle.paths[0].read_text(encoding="utf-8")
    assert "شمارهٔ بخش: ۱ از ۱" in text
    assert "=== پایان گزارش" in text

    split = generate_report_parts("سجد", "سَجَدَ", "سجد", result, repo,
                                  out_dir=tmp_path, max_chars=12000)
    names = [p.name for p in split.paths]
    assert names[0].endswith("part1of%d.txt" % split.total_parts)
    assert names[-1].endswith(f"part{split.total_parts}of{split.total_parts}.txt")


def test_forms_do_not_straddle_parts(repo, tmp_path):
    """فهرست واژه‌ها هم اگر بزرگ باشد باید شماره‌گذاری پیوسته داشته باشد."""
    result = search_root("اتي", repo)
    bundle = generate_report_parts("اتي", "اتي", "اتي", result, repo,
                                   out_dir=tmp_path, max_chars=9000)
    texts = [p.read_text(encoding="utf-8") for p in bundle.paths]
    numbers = []
    for text in texts:
        numbers += [int(n.translate(PERSIAN_DIGITS))
                    for n in re.findall(r"^([۰-۹]+)\. واژه: ", text, re.M)]
    assert numbers == list(range(1, result["distinct_word_forms"] + 1))


# ---------------- منطق ربات (بله) ----------------
def test_start_message(repo, fake_client):
    h = BotHandler(fake_client, repo)
    h.handle_update(1, 1, "/start")
    assert fake_client.last_text() == MSG_START


def test_empty_message(repo, fake_client):
    h = BotHandler(fake_client, repo)
    h.handle_update(1, 1, "")
    assert fake_client.last_text() == MSG_EMPTY


def test_multi_word_message(repo, fake_client):
    h = BotHandler(fake_client, repo)
    h.handle_update(1, 1, "سلام علیکم")
    assert fake_client.last_text() == MSG_MULTI_WORDS


def test_latin_input(repo, fake_client):
    h = BotHandler(fake_client, repo)
    h.handle_update(1, 1, "arabic123")
    assert fake_client.last_text() == MSG_INVALID_CHAR


def test_persian_only_letters_input(repo, fake_client):
    h = BotHandler(fake_client, repo)
    h.handle_update(1, 1, "پنجره")
    assert fake_client.last_text() == MSG_PERSIAN_LETTER


def test_word_not_found(repo, fake_client):
    h = BotHandler(fake_client, repo)
    h.handle_update(1, 1, "زقشنف")
    assert fake_client.last_text() == MSG_NOT_FOUND
    assert fake_client.docs == []


def test_word_to_report(repo, fake_client, tmp_path):
    h = BotHandler(fake_client, repo, out_dir=tmp_path)
    h.handle_update(1, 1, "كتاب")
    assert fake_client.docs, "باید فایل ارسال شود"
    chat_id, path, caption = fake_client.docs[-1]
    assert chat_id == 1 and path.exists() and path.suffix == ".txt"
    assert "كتب" in caption
    # پس از فایل‌ها، متن پرامپت آمادهٔ کپی ارسال می‌شود
    texts = fake_client.texts()
    prompt = next(t for t in texts if "پژوهشگر قرآن" in t)
    assert "متنی پیوست" in prompt
    assert "«كتب»" in prompt and "«كتاب»" in prompt
    assert "قرآن را با قرآن" in prompt
    assert len(prompt) <= 4000
    assert "سه واژه" in prompt
    assert "مترادف" in prompt and "متضاد" in prompt


def test_prompt_builder_is_root_specific():
    from src.prompt_builder import build_chat_prompt
    result = {"distinct_word_forms": 12, "lexical_events": 34, "unique_ayahs": 20}
    p = build_chat_prompt("حسن", "محسنین", "محسنین", result)
    assert "«حسن»" in p and "«محسنین»" in p
    assert "12" in p and "34" in p and "20" in p
    assert "یک هستهٔ معنایی مشترک" in p
    assert "چه می‌کنند و چه نمی‌کنند" in p
    assert "بازبینی نقادانه" in p
    assert "تعارض" in p and "توجیه اجباری" in p
    assert "آیات ناهم" in p
    assert "سوره:آیه" in p
    assert len(p) <= 4000


def test_prompt_single_file_has_coverage_guard():
    from src.prompt_builder import build_chat_prompt
    result = {"distinct_word_forms": 5, "lexical_events": 9, "unique_ayahs": 7}
    p = build_chat_prompt("علم", "علم", "علم", result)
    assert "پیش از تحلیل پوشش را بررسی کن" in p
    assert "=== پایان گزارش ===" in p
    assert "فایل ناقص" in p
    assert "در 3 فایل" not in p


def test_prompt_multi_part_requires_all_parts():
    from src.prompt_builder import build_chat_prompt
    result = {"distinct_word_forms": 45, "lexical_events": 382, "unique_ayahs": 353}
    p = build_chat_prompt("ايي", "آیه", "ايه", result,
                          part_count=3, report_id="RPT-TEST1234")
    assert "در 3 فایل جداگانه" in p
    assert "بخش 1 از 3" in p and "بخش 3 از 3" in p
    assert "RPT-TEST1234" in p
    assert "پایان بخش" in p
    assert "همهٔ 353 آیه را در نظر بگیرد" in p
    assert "تحلیل را شروع نکن" in p
    assert len(p) <= 4000


def test_bot_sends_every_part_then_one_prompt(repo, fake_client, tmp_path):
    """گزارش چندبخشی: همهٔ بخش‌ها ارسال شوند و فقط یک پرامپت بیاید."""
    h = BotHandler(fake_client, repo, out_dir=tmp_path)
    h.handle_update(30, 1, "كتاب")
    docs = [d for d in fake_client.docs if d[0] == 30]
    assert len(docs) > 1, "گزارش «كتاب» در سقف پیش‌فرض باید چندبخشی شود"
    assert all("بخش" in (d[2] or "") for d in docs)
    assert docs[0][1].name.endswith(f"part1of{len(docs)}.txt")

    prompts = [t for t in fake_client.texts() if "پژوهشگر قرآن" in t]
    assert len(prompts) == 1, "پرامپت باید یک‌بار ارسال شود"
    assert f"بخش 1 از {len(docs)}" in prompts[0]
    assert "پایان بخش" in prompts[0]

    stored = h.last_report[30]
    assert len(stored["report_paths"]) == len(docs)
    # پرامپت /analyze باید تک‌فایلی باشد، چون کل متن یک‌جا به مدل می‌رود
    assert "فایل جداگانه" not in stored["prompt"]


def test_bot_single_part_keeps_old_caption(repo, fake_client, tmp_path):
    h = BotHandler(fake_client, repo, out_dir=tmp_path)
    h.handle_update(31, 1, "سجد")
    docs = [d for d in fake_client.docs if d[0] == 31]
    assert len(docs) == 1
    assert "بخش" not in (docs[0][2] or "")
    assert "گزارش واژه‌های هم‌ریشه" in docs[0][2]


def test_prompt_not_sent_when_document_fails(repo, fake_client, tmp_path):
    fake_client.fail_document = RuntimeError("network down")
    h = BotHandler(fake_client, repo, out_dir=tmp_path)
    h.handle_update(1, 1, "كتاب")
    assert fake_client.docs == []
    assert not any("پژوهشگر قرآن" in t for t in fake_client.texts())
    assert any("ارسال فایل به بله با خطا" in t for t in fake_client.texts())


def test_prompt_failure_does_not_break_flow(repo, fake_client, tmp_path):
    fake_client.fail_message_contains = "پژوهشگر قرآن"
    h = BotHandler(fake_client, repo, out_dir=tmp_path)
    h.handle_update(1, 1, "كتاب")
    assert fake_client.docs, "فایل باید قبل از خطای پرامپت ارسال شده باشد"
    assert not any("پژوهشگر قرآن" in t for t in fake_client.texts())


def test_ambiguous_flow_with_digit(repo, fake_client, tmp_path):
    norm = ambiguous_norm(repo)
    if norm is None:
        pytest.skip("واژه ابهامدار در داده نیست")
    if not resolve_roots(norm, norm, repo).ambiguity:
        pytest.skip("نخستین فرم پیدا شده مستقیماً تطبیق ریشه بود")

    h = BotHandler(fake_client, repo, out_dir=tmp_path)
    h.handle_update(10, 1, norm)
    assert any("شماره" in t for t in fake_client.texts())
    h.handle_update(10, 2, "1")
    assert any(cid == 10 for (cid, _p, _c) in fake_client.docs)


def test_doc_send_failure_handled(repo, fake_client, tmp_path):
    fake_client.fail_document = RuntimeError("network down")
    h = BotHandler(fake_client, repo, out_dir=tmp_path)
    h.handle_update(1, 1, "كتاب")
    texts = fake_client.texts()
    assert any("ارسال فایل به بله با خطا" in t for t in texts)


def test_user_isolation(repo, fake_client, tmp_path):
    h = BotHandler(fake_client, repo, out_dir=tmp_path)
    norm = ambiguous_norm(repo)
    if norm is not None and resolve_roots(norm, norm, repo).ambiguity:
        h.handle_update(1, 1, norm)
        assert 1 in h.pending
    h.handle_update(2, 1, "كتاب")
    assert any(cid == 2 for (cid, _p, _c) in fake_client.docs)


def test_persian_ayat_choice_flow(repo, fake_client, tmp_path):
    """کاربر «آیت» را می‌فرستد؛ ربات باید گزینه‌ها را نشان دهد و انتخاب درست کار کند."""
    h = BotHandler(fake_client, repo, out_dir=tmp_path)
    h.handle_update(7, 1, "آیت")
    assert any("آیت" in t for t in fake_client.texts())
    options = h.pending[7]["options"]
    assert "ايي" in options
    pick = str(options.index("ايي") + 1)
    h.handle_update(7, 2, pick)
    docs = [d for d in fake_client.docs if d[0] == 7]
    assert docs and "ايي" in docs[-1][2]


# ---------------- اتصال بله ----------------
def test_bale_client_requires_token():
    from src.bale_api import BaleClient
    c = BaleClient("")
    assert not c.ready
    with pytest.raises(RuntimeError):
        c.get_updates()
