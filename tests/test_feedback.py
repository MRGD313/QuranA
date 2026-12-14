# -*- coding: utf-8 -*-
"""آزمون‌های پیشنهاد واژه‌های هم‌نشین و لاگ فعالیت کانال."""
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from src.activity_log import ActivityLogger, MAX_TEXT_CHARS
from src.bale_api import IncomingMessage, iter_messages
from src.bot_handler import BotHandler, MSG_PRIVACY
from src.report_generator import generate_report
from src.search_service import search_root
from src.semantic_hints import MAX_CANDIDATE_TOTAL, suggest_related_roots


# ---------------- پیشنهاد ادامهٔ پژوهش ----------------
def test_hints_are_quran_only_and_cited(repo):
    hints = suggest_related_roots(repo, "كتب", limit=3)
    assert len(hints) == 3
    assert all(h.root and h.root != "كتب" for h in hints)
    assert all(h.shared_verses >= 3 for h in hints)
    assert all(h.total_verses <= MAX_CANDIDATE_TOTAL for h in hints)
    assert all(1 <= h.example_surah <= 114 and h.example_ayah >= 1 for h in hints)
    # همان مجموعه در فراخوانی دوم (کش) یکسان است
    assert [h.root for h in suggest_related_roots(repo, "كتب")] == [h.root for h in hints]


def test_hints_exclude_self_and_unknown(repo):
    assert suggest_related_roots(repo, "زقشنف") == []
    for hint in suggest_related_roots(repo, "سجد"):
        assert hint.root != "سجد"


def test_report_contains_hint_section(repo, tmp_path):
    result = search_root("كتب", repo)
    path = generate_report("كتب", "كتاب", "كتاب", result, repo, out_dir=tmp_path)
    text = path.read_text(encoding="utf-8")
    assert "پیشنهاد ادامهٔ پژوهش" in text
    assert "هم‌نشینی آماری" in text
    for hint in suggest_related_roots(repo, "كتب"):
        assert f"ریشه «{hint.root}»" in text
        assert f"سوره {hint.example_surah}، آیه {hint.example_ayah}" in text


def test_bot_sends_hint_message_after_prompt(repo, fake_client, tmp_path):
    h = BotHandler(fake_client, repo, out_dir=tmp_path)
    h.handle_update(40, 1, "كتاب")
    texts = fake_client.texts()
    assert any("پژوهشگر قرآن" in t for t in texts)
    hints = [t for t in texts if "پیشنهاد ادامهٔ بررسی" in t]
    assert len(hints) == 1
    assert "همان واژه را به ربات بفرستید" in hints[0]


# ---------------- لاگ فعالیت ----------------
class _CaptureClient:
    def __init__(self, fail=False):
        self.sent = []
        self.fail = fail

    def send_message(self, chat_id, text, reply_to_message_id=None):
        if self.fail:
            raise RuntimeError("network down")
        self.sent.append((chat_id, text))


def _log_line(**overrides):
    fields = dict(chat_id=12345, user={"id": 9, "username": "ali", "first_name": "علی"},
                  text="كتاب", status="report", root="كتب", forms=61, ayahs=279,
                  parts=3, duration_ms=420)
    fields.update(overrides)
    return fields


def test_activity_full_identifiers():
    client = _CaptureClient()
    logger = ActivityLogger(client, "-100123", identifiers="full", background=False)
    logger.log(**_log_line())
    assert len(client.sent) == 1
    chat_id, text = client.sent[0]
    assert chat_id == "-100123"
    assert "@ali" in text and "id 9" in text and "علی" in text
    assert "ریشه «كتب»" in text and "۳ بخش" not in text and "3 بخش" in text
    assert "420 ms" in text
    assert "2026-12" in text or "2027-" in text  # تاریخ تهران


def test_activity_hash_hides_username():
    client = _CaptureClient()
    logger = ActivityLogger(client, "123", identifiers="hash", salt="s", background=False)
    logger.log(**_log_line())
    text = client.sent[0][1]
    assert "کاربر: #" in text
    assert "@ali" not in text and "id 9" not in text


def test_activity_none_has_no_user_line():
    client = _CaptureClient()
    logger = ActivityLogger(client, "123", identifiers="none", background=False)
    logger.log(**_log_line())
    assert "کاربر:" not in client.sent[0][1]


def test_activity_truncates_and_never_raises():
    client = _CaptureClient(fail=True)
    logger = ActivityLogger(client, "123", identifiers="full", background=False)
    logger.log(**_log_line(text="ا" * (MAX_TEXT_CHARS + 50)))  # نباید استثنا بدهد
    assert client.sent == []

    empty = ActivityLogger(_CaptureClient(), "", background=False)
    assert not empty.ready
    empty.log(**_log_line())  # no-op


def test_handler_logs_activity_and_privacy(repo, fake_client, tmp_path):
    log_client = _CaptureClient()
    activity = ActivityLogger(log_client, "-100999", identifiers="full",
                             background=False)
    h = BotHandler(fake_client, repo, out_dir=tmp_path, activity=activity)

    h.handle_update(50, 1, "/start")
    assert MSG_PRIVACY in fake_client.texts()

    meta = IncomingMessage(chat_id=50, message_id=2, text="كتاب",
                           user_id=77, username="sara", first_name="سارا")
    h.handle_update(50, 2, "كتاب", meta=meta)
    assert log_client.sent
    line = log_client.sent[-1][1]
    assert "-100999" == log_client.sent[-1][0]
    assert "@sara" in line and "«كتاب»" in line
    assert "گزارش ارسال شد" in line


def test_group_messages_are_not_logged(repo, fake_client, tmp_path):
    log_client = _CaptureClient()
    activity = ActivityLogger(log_client, "-100999", identifiers="full",
                              background=False)
    h = BotHandler(fake_client, repo, out_dir=tmp_path, activity=activity)
    meta = IncomingMessage(chat_id=-55, message_id=1, text="كتاب",
                           chat_type="group")
    h.handle_update(-55, 1, "كتاب", meta=meta)
    assert log_client.sent == []


# ---------------- شناسهٔ کانال ----------------
def test_id_command_and_forwarded_channel(repo, fake_client, tmp_path):
    h = BotHandler(fake_client, repo, out_dir=tmp_path)
    h.handle_update(60, 1, "/id", meta=IncomingMessage(chat_id=60, message_id=1,
                                                      text="/id"))
    assert "شناسهٔ این گفت‌وگو: 60" in fake_client.last_text()

    fwd = IncomingMessage(chat_id=60, message_id=2, text="خبر کانال",
                          forward_chat_id=-100777, forward_chat_title="کانال تست")
    h.handle_update(60, 2, "خبر کانال", meta=fwd)
    text = fake_client.last_text()
    assert "شناسهٔ کانال: -100777" in text and "کانال تست" in text


def test_channel_posts_are_ignored_except_id(repo, fake_client, tmp_path):
    h = BotHandler(fake_client, repo, out_dir=tmp_path)
    post = IncomingMessage(chat_id=-100555, message_id=1, text="كتاب",
                           chat_type="channel", chat_title="کانال")
    h.handle_update(-100555, 1, "كتاب", meta=post)
    assert fake_client.sent == []
    assert fake_client.docs == []

    h.handle_update(-100555, 2, "/id", meta=IncomingMessage(
        chat_id=-100555, message_id=2, text="/id", chat_type="channel",
        chat_title="کانال"))
    assert "شناسهٔ این گفت‌وگو: -100555" in fake_client.last_text()


def test_iter_messages_extracts_metadata():
    update = {"update_id": 1, "message": {
        "message_id": 7, "text": "کتاب",
        "chat": {"id": 5, "type": "private"},
        "from": {"id": 9, "username": "ali", "first_name": "علی"},
    }}
    (msg,) = list(iter_messages([update]))
    assert (msg.chat_id, msg.text, msg.chat_type) == (5, "کتاب", "private")
    assert msg.user()["username"] == "ali"
    # سازگاری عقب‌رو
    assert list(iter_messages([update]))[0].message_id == 7
