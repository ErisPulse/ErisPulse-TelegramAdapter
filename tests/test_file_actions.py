"""标准文件动作的真实能力与失败透传回归测试（离线桩）。"""

import asyncio
from types import SimpleNamespace

import pytest

from TelegramAdapter import Core as tg_core
from TelegramAdapter.Core import TelegramAdapter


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
    monkeypatch.setattr(tg_core.client, "get", forbidden_network)

    resp = asyncio.run(a.call_api(endpoint, **params))

    assert resp["status"] == "failed"
    assert resp["retcode"] == 10002


def test_get_file_url_returns_download_address(monkeypatch):
    a = _make_adapter()
    seen = {}

    async def fake_post(url, **kwargs):
        seen["url"] = url
        seen["json"] = kwargs.get("json")
        return _StubResponse(
            {
                "ok": True,
                "result": {
                    "file_id": "F1",
                    "file_path": "documents/report.pdf",
                    "file_size": 42,
                },
            }
        )

    monkeypatch.setattr(tg_core.client, "post", fake_post)

    resp = asyncio.run(a.call_api("get_file", file_id="F1", type="url"))

    assert resp["status"] == "ok"
    assert resp["data"]["url"] == "https://api.telegram.org/file/bottest-token/documents/report.pdf"
    assert resp["data"]["name"] == "report.pdf"
    assert seen["url"].endswith("/getFile")
    assert seen["json"] == {"file_id": "F1"}


def test_get_file_data_downloads_bytes(monkeypatch):
    a = _make_adapter()

    async def fake_post(url, **kwargs):
        return _StubResponse(
            {"ok": True, "result": {"file_path": "photos/a.jpg", "file_size": 3}}
        )

    async def fake_get(url):
        return _StubResponse(body=b"IMG")

    monkeypatch.setattr(tg_core.client, "post", fake_post)
    monkeypatch.setattr(tg_core.client, "get", fake_get)

    resp = asyncio.run(a.call_api("get_file", file_id="F1", type="data"))

    assert resp["status"] == "ok"
    assert resp["data"]["data"] == b"IMG"
    assert resp["data"]["name"] == "a.jpg"


def test_get_file_path_form_returns_10004(monkeypatch):
    a = _make_adapter()

    def forbidden_network(*args, **kwargs):
        raise AssertionError("path 请求不应发起网络调用")

    monkeypatch.setattr(tg_core.client, "post", forbidden_network)
    monkeypatch.setattr(tg_core.client, "get", forbidden_network)

    resp = asyncio.run(a.call_api("get_file", file_id="F1", type="path"))

    assert resp["status"] == "failed"
    assert resp["retcode"] == 10004


def test_get_file_platform_error_passthrough(monkeypatch):
    a = _make_adapter()

    async def fake_post(url, **kwargs):
        return _StubResponse(
            {"ok": False, "error_code": 400, "description": "Bad Request: invalid file_id"}
        )

    monkeypatch.setattr(tg_core.client, "post", fake_post)

    resp = asyncio.run(a.call_api("get_file", file_id="bad", type="url"))

    assert resp["status"] == "failed"
    assert resp["retcode"] == 34100
    assert resp["message"] == "Bad Request: invalid file_id"
    assert resp["telegram_raw"]["error_code"] == 400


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
