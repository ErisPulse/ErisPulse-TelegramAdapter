"""协议健壮性：429 退避、offset 不重不丢、文本超 4096 分片（离线桩，无真实网络）。"""

import asyncio
from types import SimpleNamespace
from typing import ClassVar

import pytest

from TelegramAdapter import Core as tg_core
from TelegramAdapter.Core import TelegramAdapter


class _NullLogger:
    def debug(self, *args, **kwargs):
        pass

    def info(self, *args, **kwargs):
        pass

    def warning(self, *args, **kwargs):
        pass

    def error(self, *args, **kwargs):
        pass


class _StubResponse:
    def __init__(self, status, payload, headers=None):
        self.status = status
        self._payload = payload
        self.headers = headers or {}

    async def json(self):
        return self._payload


def _make_adapter():
    a = TelegramAdapter.__new__(TelegramAdapter)
    a._platform = None
    a._accounts_data = {"main": SimpleNamespace(enabled=True, token="test-token")}
    a.logger = _NullLogger()
    return a


@pytest.fixture
def sleeps(monkeypatch):
    recorded = []

    async def fake_sleep(seconds):
        recorded.append(seconds)

    monkeypatch.setattr(tg_core.asyncio, "sleep", fake_sleep)
    return recorded


def test_call_api_retries_on_429_with_retry_after(monkeypatch, sleeps):
    """429 按 parameters.retry_after 退避重试，成功后返回 ok。"""
    a = _make_adapter()
    responses = [
        _StubResponse(429, {"ok": False, "error_code": 429, "parameters": {"retry_after": 2}}),
        _StubResponse(429, {"ok": False, "error_code": 429, "parameters": {"retry_after": 1}}),
        _StubResponse(200, {"ok": True, "result": {"message_id": 7}}),
    ]
    calls = []

    async def fake_post(url, **kwargs):
        calls.append(url)
        return responses[len(calls) - 1]

    monkeypatch.setattr(tg_core.client, "post", fake_post)

    resp = asyncio.run(a.call_api("sendMessage", chat_id="c1", text="hi"))

    assert resp["status"] == "ok"
    assert len(calls) == 3
    assert sleeps == [2, 1]


def test_call_api_429_retry_exhaustion(monkeypatch, sleeps):
    """429 重试达上限后按平台失败透传，不再无限重试。"""
    a = _make_adapter()
    calls = []

    async def fake_post(url, **kwargs):
        calls.append(url)
        return _StubResponse(429, {"ok": False, "error_code": 429, "parameters": {"retry_after": 1}})

    monkeypatch.setattr(tg_core.client, "post", fake_post)

    resp = asyncio.run(a.call_api("sendMessage", chat_id="c1", text="hi"))

    assert resp["status"] == "failed"
    assert resp["retcode"] == 34100
    assert len(calls) == tg_core.RATE_LIMIT_MAX_RETRIES + 1
    assert len(sleeps) == tg_core.RATE_LIMIT_MAX_RETRIES


def test_call_api_429_header_fallback_and_cap(monkeypatch, sleeps):
    """响应体无 retry_after 时读 Retry-After 头，等待被封顶。"""
    a = _make_adapter()
    responses = [
        _StubResponse(429, {"ok": False}, {"Retry-After": "120"}),
        _StubResponse(200, {"ok": True, "result": {"message_id": 7}}),
    ]
    calls = []

    async def fake_post(url, **kwargs):
        calls.append(url)
        return responses[len(calls) - 1]

    monkeypatch.setattr(tg_core.client, "post", fake_post)

    resp = asyncio.run(a.call_api("sendMessage", chat_id="c1", text="hi"))

    assert resp["status"] == "ok"
    assert sleeps == [tg_core.RATE_LIMIT_MAX_WAIT]


class _PollHarness(TelegramAdapter):
    accounts: ClassVar[dict] = {"main": SimpleNamespace(token="test-token")}

    def __init__(self):
        self._platform = None
        self._accounts_data = dict(self.accounts)
        self._converters = {}
        self._message_targets = {}
        self._pending_requests = {}
        self._running = True
        self.logger = _NullLogger()


@pytest.mark.asyncio
async def test_offset_advances_past_failed_update(monkeypatch, sleeps):
    """分发失败的 update 不重发：offset 在分发前推进到批内最大 update_id+1。"""
    from ErisPulse.Core import adapter as adapter_mgr

    a = _PollHarness()
    emitted = []

    class _Converter:
        def convert(self, update):
            uid = update.get("update_id")
            if uid == 10:
                raise ValueError("convert boom")
            return {"type": "message", "message_id": str(uid), "self": {}}

    a._converters["main"] = _Converter()
    offsets = []

    async def fake_call_api(endpoint, **params):
        offsets.append(params.get("offset"))
        if len(offsets) == 1:
            return {"status": "ok", "data": [{"update_id": 10}, {"update_id": 11}]}
        a._running = False
        return {"status": "ok", "data": []}

    async def fake_emit(event):
        emitted.append(event["message_id"])

    a.call_api = fake_call_api
    monkeypatch.setattr(adapter_mgr, "emit", fake_emit)

    await asyncio.wait_for(a._poll_updates("main"), timeout=2)

    assert emitted == ["11"]
    assert offsets == [0, 12]


@pytest.mark.asyncio
async def test_update_missing_update_id_skipped(monkeypatch, sleeps):
    """缺失/非法 update_id 的更新跳过不崩溃，其余更新正常分发。"""
    from ErisPulse.Core import adapter as adapter_mgr

    a = _PollHarness()
    emitted = []

    class _Converter:
        def convert(self, update):
            return {"type": "message", "message_id": str(update["update_id"]), "self": {}}

    a._converters["main"] = _Converter()
    offsets = []

    async def fake_call_api(endpoint, **params):
        offsets.append(params.get("offset"))
        if len(offsets) == 1:
            return {"status": "ok", "data": [{"message": {}}, {"update_id": "bad"}, {"update_id": 5}]}
        a._running = False
        return {"status": "ok", "data": []}

    async def fake_emit(event):
        emitted.append(event["message_id"])

    a.call_api = fake_call_api
    monkeypatch.setattr(adapter_mgr, "emit", fake_emit)

    await asyncio.wait_for(a._poll_updates("main"), timeout=2)

    assert emitted == ["5"]
    assert offsets == [0, 6]


def _make_send():
    adapter = _make_adapter()
    return TelegramAdapter.Send(adapter, "group", "c1", "main")


@pytest.mark.asyncio
async def test_text_at_limit_single_call():
    """恰好 4096 字符单条发送。"""
    send = _make_send()
    result = await send._convert_ob12_to_telegram(
        [{"type": "text", "data": {"text": "a" * tg_core.TEXT_CHUNK_SIZE}}]
    )
    assert isinstance(result, dict)
    assert result["endpoint"] == "sendMessage"
    assert len(result["params"]["text"]) == tg_core.TEXT_CHUNK_SIZE


@pytest.mark.asyncio
async def test_text_over_limit_chunked():
    """超过 4096 字符按上限顺序分片为多条 sendMessage。"""
    send = _make_send()
    size = tg_core.TEXT_CHUNK_SIZE
    result = await send._convert_ob12_to_telegram(
        [{"type": "text", "data": {"text": "a" * (size * 2 + 1)}}]
    )
    assert isinstance(result, list)
    assert [len(c["params"]["text"]) for c in result] == [size, size, 1]
    assert all(c["endpoint"] == "sendMessage" for c in result)
    assert "".join(c["params"]["text"] for c in result) == "a" * (size * 2 + 1)


@pytest.mark.asyncio
async def test_chunk_entities_sliced_and_reply_first_only():
    """跨片 mention 实体按片切分偏移；reply 修饰仅作用首片。"""
    send = _make_send()
    size = tg_core.TEXT_CHUNK_SIZE
    send._reply_message_id = "9"
    result = await send._convert_ob12_to_telegram(
        [
            {"type": "text", "data": {"text": "a" * (size - 1)}},
            {"type": "mention", "data": {"user_id": "123", "user_name": "bob"}},
        ]
    )
    assert isinstance(result, list) and len(result) == 2
    first, second = result
    assert first["params"]["reply_to_message_id"] == 9
    assert "reply_to_message_id" not in second["params"]
    assert first["params"]["entities"] == [
        {"type": "text_mention", "offset": size - 1, "length": 1, "user": {"id": 123}}
    ]
    assert second["params"]["entities"] == [
        {"type": "text_mention", "offset": 0, "length": 2, "user": {"id": 123}}
    ]


@pytest.mark.asyncio
async def test_rich_text_not_chunked():
    """富文本（parse_mode）不分片，避免切分破坏标记结构。"""
    send = _make_send()
    size = tg_core.TEXT_CHUNK_SIZE
    result = await send._convert_ob12_to_telegram(
        [{"type": "markdown", "data": {"markdown": "a" * (size + 10)}}]
    )
    assert isinstance(result, dict)
    assert result["params"]["parse_mode"] == "Markdown"