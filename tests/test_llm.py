"""آزمون‌های ماژول تحلیل هوشمند (NVIDIA NIM / DeepSeek) و دستور /analyze."""
import sys
import threading
import time
from pathlib import Path

import pytest
import requests

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from src.bot_handler import (
    BotHandler,
    MSG_ANALYZE_BUSY,
    MSG_ANALYZE_DISABLED,
    MSG_ANALYZE_HINT,
    MSG_ANALYZE_NO_REPORT,
)
from src.llm_client import (
    DEFAULT_NIM_BASE_URL,
    LLMClient,
    LLMError,
    split_message,
    strip_think_tags,
)


class _DummyResponse:
    def __init__(self, status_code=200, json_data=None, text=""):
        self.status_code = status_code
        self._json_data = json_data
        self.text = text

    def json(self):
        if self._json_data is None:
            raise ValueError("not json")
        return self._json_data


class _FakeSession:
    def __init__(self, response=None, exc=None):
        self.response = response
        self.exc = exc
        self.calls = []

    def post(self, url, headers=None, json=None, timeout=None):
        self.calls.append({"url": url, "headers": headers, "json": json, "timeout": timeout})
        if self.exc is not None:
            raise self.exc
        return self.response


class _FakeLLM:
    def __init__(self, ready=True, reply="تحلیل نمونهٔ قرآنی", error=None, delay=0.0):
        self._ready = ready
        self.reply = reply
        self.error = error
        self.delay = delay
        self.calls = []
        self.done_event = threading.Event()

    @property
    def ready(self):
        return self._ready

    def analyze_report(self, prompt: str, report_text: str) -> str:
        self.calls.append((prompt, report_text))
        if self.delay:
            time.sleep(self.delay)
        try:
            if self.error is not None:
                raise self.error
            return self.reply
        finally:
            self.done_event.set()


# ---------------- ابزارک‌ها ----------------
def test_strip_think_tags():
    raw = "<think>استدلال داخلی مدل</think>\n\nجمع‌بندی نهایی به فارسی."
    assert strip_think_tags(raw) == "جمع‌بندی نهایی به فارسی."
    assert strip_think_tags("متن ساده") == "متن ساده"
    assert strip_think_tags("") == ""


def test_split_message_respects_limit():
    assert split_message("", limit=100) == []
    assert split_message("سلام دنیا", limit=100) == ["سلام دنیا"]

    long_text = "\n\n".join([f"بند {i}: " + ("قرآن " * 20) for i in range(15)])
    chunks = split_message(long_text, limit=300)
    assert len(chunks) > 1
    assert all(len(c) <= 300 for c in chunks)
    assert "بند 0:" in chunks[0]
    assert "بند 14:" in chunks[-1]


# ---------------- کلاینت NVIDIA NIM ----------------
def test_llm_client_not_ready_without_key():
    client = LLMClient("")
    assert not client.ready
    with pytest.raises(LLMError) as exc_info:
        client.analyze_report("پرامپت", "متن گزارش")
    assert exc_info.value.code == "not_configured"


def test_llm_client_endpoint_normalization():
    c1 = LLMClient("nvapi-test", base_url=DEFAULT_NIM_BASE_URL)
    assert c1.endpoint == "https://integrate.api.nvidia.com/v1/chat/completions"
    c2 = LLMClient("nvapi-test", base_url="https://example.com/v1/chat/completions/")
    assert c2.endpoint == "https://example.com/v1/chat/completions"


def test_llm_client_analyze_success_and_strips_think():
    resp = _DummyResponse(
        status_code=200,
        json_data={
            "choices": [
                {"message": {"content": "<think>trace</think>\nخلاصهٔ تحلیل ریشه."}}
            ]
        },
    )
    session = _FakeSession(response=resp)
    client = LLMClient("nvapi-test", model="deepseek-ai/deepseek-v4.1-flash", session=session)

    out = client.analyze_report("پرامپت آزمایشی", "متن گزارش آزمایشی")
    assert out == "خلاصهٔ تحلیل ریشه."
    assert len(session.calls) == 1
    call = session.calls[0]
    assert call["url"] == "https://integrate.api.nvidia.com/v1/chat/completions"
    assert call["headers"]["Authorization"] == "Bearer nvapi-test"
    assert call["json"]["model"] == "deepseek-ai/deepseek-v4.1-flash"
    assert call["json"]["stream"] is False


def test_llm_client_rejects_oversized_report():
    client = LLMClient("nvapi-test", max_input_chars=5000, session=_FakeSession())
    with pytest.raises(LLMError) as exc_info:
        client.analyze_report("پرامپت", "آ" * 6000)
    assert exc_info.value.code == "too_large"


@pytest.mark.parametrize(
    "status_code,expected_code",
    [(401, "auth"), (403, "auth"), (429, "rate_limit"), (404, "model_not_found"), (500, "http_500")],
)
def test_llm_client_http_errors(status_code, expected_code):
    resp = _DummyResponse(status_code=status_code, json_data={"error": {"message": "fail"}})
    client = LLMClient("nvapi-test", session=_FakeSession(response=resp))
    with pytest.raises(LLMError) as exc_info:
        client.chat("سلام")
    assert exc_info.value.code == expected_code
    assert "nvapi-test" not in exc_info.value.message


def test_llm_client_timeout_and_network_errors():
    c_timeout = LLMClient("nvapi-test", session=_FakeSession(exc=requests.Timeout()))
    with pytest.raises(LLMError) as exc1:
        c_timeout.chat("سلام")
    assert exc1.value.code == "timeout"

    c_net = LLMClient("nvapi-test", session=_FakeSession(exc=requests.ConnectionError("boom")))
    with pytest.raises(LLMError) as exc2:
        c_net.chat("سلام")
    assert exc2.value.code == "network"


# ---------------- یکپارچگی با BotHandler ----------------
def test_analyze_disabled_without_llm(repo, fake_client, tmp_path):
    h = BotHandler(fake_client, repo, out_dir=tmp_path)
    h.handle_update(1, 1, "/analyze")
    assert fake_client.last_text() == MSG_ANALYZE_DISABLED


def test_analyze_requires_prior_report(repo, fake_client, tmp_path):
    llm = _FakeLLM(ready=True)
    h = BotHandler(fake_client, repo, out_dir=tmp_path, llm_client=llm)
    h.handle_update(1, 1, "/analyze")
    assert fake_client.last_text() == MSG_ANALYZE_NO_REPORT
    assert llm.calls == []


def test_word_then_analyze_flow(repo, fake_client, tmp_path):
    llm = _FakeLLM(ready=True, reply="معنای محوری ریشهٔ «كتب» ثبت و نوشتن است.")
    h = BotHandler(fake_client, repo, out_dir=tmp_path, llm_client=llm)

    h.handle_update(5, 1, "كتاب")
    assert fake_client.docs
    assert fake_client.last_text() == MSG_ANALYZE_HINT

    h.handle_update(5, 2, "/تحلیل")
    assert len(llm.calls) == 1
    assert any("معنای محوری" in t for t in fake_client.texts())


def test_analyze_error_reported_cleanly(repo, fake_client, tmp_path):
    llm = _FakeLLM(ready=True, error=LLMError("rate_limit", "سقف موقت پر شده است."))
    h = BotHandler(fake_client, repo, out_dir=tmp_path, llm_client=llm)

    h.handle_update(6, 1, "كتاب")
    h.handle_update(6, 2, "/analyze")
    assert any("سقف موقت پر شده است." in t for t in fake_client.texts())


def test_analyze_async_and_busy_guard(repo, fake_client, tmp_path):
    llm = _FakeLLM(ready=True, reply="تحلیل ناهمزمان انجام شد.", delay=0.15)
    h = BotHandler(fake_client, repo, out_dir=tmp_path, llm_client=llm, async_llm=True)

    h.handle_update(9, 1, "كتاب")
    h.handle_update(9, 2, "/analyze")
    # درخواست دوم هنگام اجرای تحلیل اول باید پیام انتظار بگیرد
    h.handle_update(9, 3, "/analyze")
    assert any(t == MSG_ANALYZE_BUSY for t in fake_client.texts())

    assert llm.done_event.wait(timeout=5)
    # کمی فرصت برای ارسال پیام نهایی در thread پس‌زمینه
    deadline = time.time() + 2
    while time.time() < deadline and not any("تحلیل ناهمزمان انجام شد." in t for t in fake_client.texts()):
        time.sleep(0.02)
    assert any("تحلیل ناهمزمان انجام شد." in t for t in fake_client.texts())
    assert len(llm.calls) == 1
