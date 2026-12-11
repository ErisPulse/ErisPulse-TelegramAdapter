"""异常路径契约：回复目标非整数软降级留痕、getMe 失败不阻断启动、关闭清理失败留痕、i18n/版本检测失败软降级。"""

import asyncio
import logging
import types

import pytest

import TelegramAdapter.Core as core
from TelegramAdapter.Core import TelegramAdapter


def make_adapter(monkeypatch):
    adapter = TelegramAdapter.__new__(TelegramAdapter)
    adapter.logger = logging.getLogger("tg-exc-test")
    adapter._platform = "telegram"
    adapter._running = False
    adapter._poll_tasks = {}
    adapter._converters = {}
    adapter._bot_ids = {}
    adapter._message_targets = {}
    adapter._pending_requests = {}
    adapter._accounts_data = {
        "bot": types.SimpleNamespace(enabled=True, token="123456:TEST-TOKEN")
    }
    monkeypatch.setattr(
        TelegramAdapter, "accounts", property(lambda self: self._accounts_data)
    )
    return adapter


def make_send(adapter):
    send = TelegramAdapter.Send(adapter, "group", "-1001", "bot")
    return send


def test_apply_common_params_bad_reply_id_soft_degrades(monkeypatch, caplog):
    """Reply 修饰非整数：debug 留痕，发送参数不带 reply_to_message_id。"""
    adapter = make_adapter(monkeypatch)
    send = make_send(adapter)
    send.Reply("not-a-number")

    params = {}
    with caplog.at_level(logging.DEBUG):
        send._apply_common_params(params)

    assert "reply_to_message_id" not in params
    assert any(
        r.levelno == logging.DEBUG and "忽略回复参数" in r.message
        for r in caplog.records
    )


@pytest.mark.asyncio
async def test_reply_segment_bad_id_soft_degrades(monkeypatch, caplog):
    """reply 段 message_id 非整数：debug 留痕，文本调用仍正常构建。"""
    adapter = make_adapter(monkeypatch)
    send = make_send(adapter)

    with caplog.at_level(logging.DEBUG):
        call = await send._convert_ob12_to_telegram(
            [
                {"type": "reply", "data": {"message_id": "abc"}},
                {"type": "text", "data": {"text": "hello"}},
            ]
        )

    assert isinstance(call, dict)
    assert call["endpoint"] == "sendMessage"
    assert "reply_to_message_id" not in call["params"]
    assert any(
        r.levelno == logging.DEBUG and "忽略回复参数" in r.message
        for r in caplog.records
    )


def test_framework_version_read_failure_logged(monkeypatch, caplog):
    """框架版本读取失败：debug 留痕后跳过版本提示，不抛出。"""
    adapter = make_adapter(monkeypatch)
    import importlib.metadata

    def boom(name):
        raise RuntimeError("stub missing distribution")

    monkeypatch.setattr(importlib.metadata, "version", boom)
    with caplog.at_level(logging.DEBUG):
        adapter._check_framework_version()

    assert any(
        r.levelno == logging.DEBUG and "读取框架版本失败" in r.message
        for r in caplog.records
    )


def test_framework_version_compare_failure_logged(monkeypatch, caplog):
    """框架版本比较失败：debug 留痕，不阻断加载。"""
    adapter = make_adapter(monkeypatch)
    import importlib.metadata

    monkeypatch.setattr(importlib.metadata, "version", lambda name: "0.0.1")

    def bad_parse(value):
        raise ValueError("stub parse failure")

    monkeypatch.setattr(adapter, "_parse_version", bad_parse)
    with caplog.at_level(logging.DEBUG):
        adapter._check_framework_version()

    assert any(
        r.levelno == logging.DEBUG and "框架版本比较失败" in r.message
        for r in caplog.records
    )


def test_register_i18n_failure_soft_degrades(monkeypatch, caplog):
    """i18n 注册失败：debug 留痕，不抛出（日志消息走 default 兜底）。"""
    adapter = make_adapter(monkeypatch)

    def boom(*args, **kwargs):
        raise RuntimeError("stub i18n unavailable")

    monkeypatch.setattr(core.i18n, "register", boom)
    from ErisPulse.runtime import config_schema

    monkeypatch.setattr(
        config_schema, "register_config_i18n", boom, raising=False
    )
    with caplog.at_level(logging.DEBUG):
        adapter._register_i18n()

    messages = [r.message for r in caplog.records if r.levelno == logging.DEBUG]
    assert any("注册配置字段 i18n 失败" in m for m in messages)
    assert any("注册日志消息 i18n 失败" in m for m in messages)


@pytest.mark.asyncio
async def test_start_getme_failure_logged_not_blocking(monkeypatch, caplog):
    """getMe 抛错：debug 留痕（含 bot 名、不含 token），轮询任务照常启动。"""
    adapter = make_adapter(monkeypatch)

    async def boom(endpoint, **kwargs):
        raise ConnectionError("stub network down")

    monkeypatch.setattr(adapter, "call_api", boom)

    async def emit_meta(*args, **kwargs):
        return None

    monkeypatch.setattr(adapter, "emit_meta", emit_meta)

    started = []

    def fake_spawn(coro):
        coro.close()
        task = asyncio.get_running_loop().create_future()
        task.set_result(None)
        started.append(task)
        return task

    monkeypatch.setattr(core, "spawn_background", fake_spawn)

    with caplog.at_level(logging.DEBUG):
        await adapter.start()

    assert "bot" in adapter._poll_tasks
    assert any(
        r.levelno == logging.DEBUG and "getMe 失败" in r.message and "bot" in r.message
        for r in caplog.records
    )
    assert all("TEST-TOKEN" not in r.message for r in caplog.records)


@pytest.mark.asyncio
async def test_shutdown_cleanup_failures_logged(monkeypatch, caplog):
    """shutdown：disconnect 元事件与平台方法注销失败均 debug 留痕，关闭流程完成。"""
    adapter = make_adapter(monkeypatch)
    adapter._running = True

    async def bad_emit(*args, **kwargs):
        raise RuntimeError("stub emit failure")

    monkeypatch.setattr(adapter, "emit_meta", bad_emit)

    def bad_unregister(platform):
        raise RuntimeError("stub unregister failure")

    monkeypatch.setattr(core, "unregister_platform_event_methods", bad_unregister)

    with caplog.at_level(logging.DEBUG):
        await adapter.shutdown()

    assert adapter._running is False
    messages = [r.message for r in caplog.records if r.levelno == logging.DEBUG]
    assert any("disconnect 元事件失败" in m and "bot" in m for m in messages)
    assert any("注销 telegram 平台事件扩展方法失败" in m for m in messages)