"""标准文件动作的 10002 信号与平台失败透传回归测试（离线桩）。"""

import asyncio
from types import SimpleNamespace

import pytest

from TelegramAdapter import Core as tg_core
from TelegramAdapter.Core import TelegramAdapter


class _StubResponse:
    def __init__(self, payload):
        self._payload = payload

    async def json(self):
        return self._payload


def _make_adapter():
    a = TelegramAdapter.__new__(TelegramAdapter)
    a._platform = None
    a._accounts_data = {"main": SimpleNamespace(enabled=True, token="test-token")}
    a.logger = SimpleNamespace(
        debug=lambda *args, **kwargs: None,
        info=lambda *args, **kwargs: None,
        warning=lambda *args, **kwargs: None,
        error=lambda *args, **kwargs: None,
    )
    return a


@pytest.mark.parametrize(
    "endpoint, params",
    [
        ("upload_file", {"type": "data", "name": "a.png", "data": b"x"}),
        ("get_file", {"file_id": "f1"}),
        ("upload_file_fragmented", {"stage": "prepare", "name": "a.bin", "total_size": 1}),
        ("upload_file_fragmented_prepare", {"name": "a.bin", "total_size": 1}),
        ("upload_file_fragmented_transfer", {"file_id": "f1", "offset": 0, "data": b"x"}),
        ("upload_file_fragmented_finish", {"file_id": "f1", "sha256": "0"}),
        ("get_file_fragmented", {"stage": "prepare", "file_id": "f1"}),
        ("get_file_fragmented_prepare", {"file_id": "f1"}),
        ("get_file_fragmented_transfer", {"file_id": "f1", "offset": 0, "size": 1}),
    ],
)
def test_unsupported_file_actions_return_10002(monkeypatch, endpoint, params):
    a = _make_adapter()

    def forbidden_network(*args, **kwargs):
        raise AssertionError("不支持的标准动作不得发起平台请求")

    monkeypatch.setattr(tg_core.client, "post", forbidden_network)

    resp = asyncio.run(a.call_api(endpoint, **params))

    assert resp["status"] == "failed"
    assert resp["retcode"] == 10002


def test_platform_failure_passthrough(monkeypatch):
    a = _make_adapter()

    async def fake_post(url, **kwargs):
        return _StubResponse(
            {"ok": False, "error_code": 400, "description": "Bad Request: chat not found"}
        )

    monkeypatch.setattr(tg_core.client, "post", fake_post)

    resp = asyncio.run(a.call_api("sendMessage", chat_id=1, text="hi"))

    assert resp["status"] == "failed"
    assert resp["retcode"] == 34100
    assert resp["message"] == "Bad Request: chat not found"
    assert resp["telegram_raw"]["error_code"] == 400
