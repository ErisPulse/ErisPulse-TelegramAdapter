"""日志脱敏回归测试（离线桩）：Bot token 不得出现在日志与错误信息中。"""

import asyncio
from types import SimpleNamespace

from TelegramAdapter import Core as tg_core
from TelegramAdapter.Core import TelegramAdapter

FAKE_TOKEN = "123456789:AAFakeSecretForOfflineTests"
FAKE_SECRET = "AAFakeSecretForOfflineTests"


class _StubResponse:
    def __init__(self, payload=None, body=None, status=200, headers=None):
        self._payload = payload
        self._body = body
        self.status = status
        self.headers = headers or {}

    async def json(self):
        return self._payload

    async def read(self):
        return self._body


class _CapturingLogger:
    def __init__(self):
        self.messages = []

    def _capture(self, *args, **kwargs):
        self.messages.append(" ".join(str(a) for a in args))

    debug = info = warning = error = _capture


def _make_adapter():
    a = TelegramAdapter.__new__(TelegramAdapter)
    a._platform = None
    a._accounts_data = {"main": SimpleNamespace(enabled=True, token=FAKE_TOKEN)}
    a.logger = _CapturingLogger()
    a._register_i18n()
    return a


def _all_logs(a):
    return "\n".join(a.logger.messages)


def test_mask_helper_keeps_endpoint():
    masked = tg_core._mask_bot_token(
        f"https://api.telegram.org/bot{FAKE_TOKEN}/sendMessage"
    )
    assert FAKE_SECRET not in masked
    assert masked == "https://api.telegram.org/bot***/sendMessage"


def test_call_api_debug_logs_mask_token(monkeypatch):
    a = _make_adapter()

    async def fake_post(url, **kwargs):
        return _StubResponse({"ok": True, "result": {"message_id": 1}})

    monkeypatch.setattr(tg_core.client, "post", fake_post)

    resp = asyncio.run(a.call_api("sendMessage", chat_id="1", text="hi"))

    assert resp["status"] == "ok"
    logs = _all_logs(a)
    assert FAKE_SECRET not in logs
    assert FAKE_TOKEN not in logs
    # 保留可诊断的非敏感部分：端点名与掩码标记
    assert "sendMessage" in logs
    assert "bot***" in logs


def test_call_api_error_log_and_message_mask_token(monkeypatch):
    a = _make_adapter()

    async def failing_post(url, **kwargs):
        raise RuntimeError(
            f"Cannot connect to https://api.telegram.org/bot{FAKE_TOKEN}/sendMessage"
        )

    monkeypatch.setattr(tg_core.client, "post", failing_post)

    resp = asyncio.run(a.call_api("sendMessage", chat_id="1", text="hi"))

    assert resp["status"] == "failed"
    assert FAKE_SECRET not in _all_logs(a)
    assert FAKE_SECRET not in str(resp.get("message", ""))


def test_get_file_download_error_log_masks_token(monkeypatch):
    a = _make_adapter()

    async def fake_post(url, **kwargs):
        return _StubResponse(
            {"ok": True, "result": {"file_path": "photos/a.jpg", "file_size": 3}}
        )

    async def failing_get(url):
        raise RuntimeError(
            f"Cannot connect to https://api.telegram.org/file/bot{FAKE_TOKEN}/photos/a.jpg"
        )

    monkeypatch.setattr(tg_core.client, "post", fake_post)
    monkeypatch.setattr(tg_core.client, "get", failing_get)

    resp = asyncio.run(a.call_api("get_file", file_id="F1", type="data"))

    assert resp["status"] == "failed"
    assert FAKE_SECRET not in _all_logs(a)


def test_response_log_masks_embedded_token(monkeypatch):
    a = _make_adapter()

    async def fake_post(url, **kwargs):
        # 响应体意外回显 token 时同样不得整条落日志
        return _StubResponse(
            {"ok": True, "result": {"message_id": 1, "echo": FAKE_TOKEN}}
        )

    monkeypatch.setattr(tg_core.client, "post", fake_post)

    asyncio.run(a.call_api("sendMessage", chat_id="1", text="hi"))

    assert FAKE_SECRET not in _all_logs(a)