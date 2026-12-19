# -*- coding: utf-8 -*-
"""آزمون‌های لاگ فعالیت کانال، شناسهٔ گفت‌وگو و کانال."""
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from src.activity_log import ActivityLogger, MAX_TEXT_CHARS
from src.bale_api import IncomingMessage, iter_messages
from src.bot_handler import BotHandler, MSG_START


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
    logger = ActivityLogger(client, "-100123", background=False)
    logger.log(**_log_line())
    assert len(client.sent) == 1
    chat_id, text = client.sent[0]
    assert chat_id == "-100123"
    assert "@ali" in text and "id 9" in text and "علی" in text
    assert "ریشه «كتب»" in text and "۳ بخش" not in text and "3 بخش" in text
    assert "420 ms" in text
    assert "زمان (تهران):" in text and ("2026-" in text or "2027-" in text)
    assert logger.last_ok is True and logger.last_error == ""


def test_activity_always_includes_username():
    client = _CaptureClient()
    logger = ActivityLogger(client, "123", background=False)
    logger.log(**_log_line())
    assert "@ali" in client.sent[0][1]
    assert "id 9" in client.sent[0][1]


def test_activity_truncates_and_never_raises():
    client = _CaptureClient(fail=True)
    logger = ActivityLogger(client, "123", background=False)
    logger.log(**_log_line(text="ا" * (MAX_TEXT_CHARS + 50)))  # نباید استثنا بدهد
    assert client.sent == []
    assert logger.last_ok is False and "RuntimeError" in logger.last_error

    empty = ActivityLogger(_CaptureClient(), "", background=False)
    assert not empty.ready
    empty.log(**_log_line())  # no-op


def test_welcome_message_has_philosophy_and_no_slow_note(repo, fake_client, tmp_path):
    h = BotHandler(fake_client, repo, out_dir=tmp_path)
    h.handle_update(50, 1, "/start")
    # فقط یک پیام خوش‌آمد؛ بدون پیام جداگانهٔ لاگ/حریم خصوصی
    assert fake_client.texts() == [MSG_START]
    for phrase in ["فقط قرآن", "عربی، نه ترجمه", "هم‌ریشه‌ها هم‌محورند",
                   "منابع رسمی قرآن"]:
        assert phrase in MSG_START
    assert "یک دقیقه" not in MSG_START
    assert "ثبت می‌شود" not in MSG_START and "لاگ" not in MSG_START


def test_welcome_adds_analyze_line_when_llm_ready(repo, fake_client, tmp_path):
    class _ReadyLLM:
        ready = True

    h = BotHandler(fake_client, repo, out_dir=tmp_path, llm_client=_ReadyLLM())
    h.handle_update(50, 1, "/start")
    assert fake_client.last_text().startswith(MSG_START)
    assert "/analyze" in fake_client.last_text()


def test_handler_logs_activity_without_user_notice(repo, fake_client, tmp_path):
    log_client = _CaptureClient()
    activity = ActivityLogger(log_client, "-100999")
    h = BotHandler(fake_client, repo, out_dir=tmp_path, activity=activity)

    h.handle_update(50, 1, "/start")
    assert fake_client.texts() == [MSG_START]   # هیچ پیام حریم خصوصی/لاگ به کاربر نمی‌رود
    # حتی /start هم در کانال لاگ ثبت می‌شود
    assert log_client.sent and "پیام: «/start»" in log_client.sent[-1][1]

    meta = IncomingMessage(chat_id=50, message_id=2, text="كتاب",
                           user_id=77, username="sara", first_name="سارا")
    h.handle_update(50, 2, "كتاب", meta=meta)
    assert log_client.sent
    line = log_client.sent[-1][1]
    assert "-100999" == log_client.sent[-1][0]
    assert "@sara" in line and "id 77" in line and "سارا" in line
    assert "«كتاب»" in line and "زمان (تهران):" in line
    assert "گزارش ارسال شد" in line


def test_group_messages_are_not_logged(repo, fake_client, tmp_path):
    log_client = _CaptureClient()
    activity = ActivityLogger(log_client, "-100999")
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
