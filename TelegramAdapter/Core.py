import asyncio
import base64
import html as _html
import io
import json
import os
import re
import time
from dataclasses import dataclass, field
from typing import Dict, List, Any, Optional, Union
from urllib.parse import unquote, urlparse
from urllib.request import url2pathname

from ErisPulse.Core import client
from ErisPulse.Core.Bases.adapter import BaseAdapter
from ErisPulse.Core.Bases import BotAccountConfig
from ErisPulse.Core.Event import register_event_mixin, unregister_platform_event_methods
from ErisPulse.Core.i18n import i18n
from .Converter import TelegramConverter


# 常见媒体格式的魔数前缀
_MEDIA_MAGIC_PREFIXES = (
    b"\x89PNG\r\n\x1a\n",
    b"\xff\xd8\xff",
    b"GIF87a",
    b"GIF89a",
    b"OggS",
    b"fLaC",
    b"ID3",
    b"RIFF",
    b"%PDF",
    b"PK\x03\x04",
    b"\x1a\x45\xdf\xa3",
)


def _looks_like_media_bytes(data: bytes) -> bool:
    """按魔数判断 bytes 是否为常见媒体/文件格式"""
    if any(data.startswith(prefix) for prefix in _MEDIA_MAGIC_PREFIXES):
        return True
    if len(data) > 12 and data[4:8] == b"ftyp":
        return True
    return len(data) > 2 and data[0] == 0xFF and data[1] & 0xE0 == 0xE0


def _decode_base64_media(value: str) -> Optional[bytes]:
    """标准 base64 字符串解码为 bytes（解码结果须通过魔数校验）；不满足返回 None"""
    if not value or value.strip() != value:
        return None
    try:
        decoded = base64.b64decode(value, validate=True)
    except Exception:
        return None
    return decoded if _looks_like_media_bytes(decoded) else None


def _decode_data_uri(value: str) -> Optional[bytes]:
    """data: URI 解码为 bytes；格式不合法或解码失败返回 None"""
    head, sep, payload = value.partition(",")
    if not sep or not head.startswith("data:"):
        return None
    if head.endswith(";base64"):
        try:
            return base64.b64decode(payload, validate=True)
        except Exception:
            return None
    return unquote(payload).encode("utf-8")


def _file_url_to_path(value: str) -> str:
    """file:// URL 剥前缀并转换为本地路径；其余字符串原样返回"""
    if value.startswith("file://"):
        return url2pathname(urlparse(value).path)
    return value


def _url_basename(url: str) -> Optional[str]:
    """URL path 末段作为文件名（unquote，天然剥去 query）；为空返回 None"""
    name = os.path.basename(unquote(urlparse(url).path))
    return name or None


def _forward_node_text(node: Dict) -> str:
    """提取合并转发节点 content 中全部 text 段文本（段间直接连接）"""
    data = node.get("data") or {}
    return "".join(
        str(seg.get("data", {}).get("text") or "")
        for seg in (data.get("content") or [])
        if isinstance(seg, dict) and seg.get("type") == "text"
    )


def _forward_nodes_plain(nodes, separator: str = "\n") -> str:
    """合并转发节点降级纯文本：每条「昵称: 正文」"""
    lines = []
    for node in nodes if isinstance(nodes, list) else [nodes]:
        if not isinstance(node, dict):
            continue
        data = node.get("data") or {}
        nickname = str(data.get("nickname") or "").strip()
        text = _forward_node_text(node).strip()
        if nickname and text:
            lines.append(f"{nickname}: {text}")
        elif text:
            lines.append(text)
    return separator.join(lines)


def _tg_forward_quote_block(nickname: str, text: str) -> str:
    header = f"<b>{_html.escape(nickname)}</b>\n" if nickname else ""
    return f"<blockquote>{header}{_html.escape(text)}</blockquote>"


def _build_forward_tg_html(nodes, title: str = "合并聊天记录", limit: int = 4096) -> str:
    """渲染合并转发为 Telegram 白名单 HTML（标题 + 每条 blockquote），总量不超过 limit"""
    entries = []
    for node in nodes if isinstance(nodes, list) else [nodes]:
        if not isinstance(node, dict):
            continue
        data = node.get("data") or {}
        nickname = str(data.get("nickname") or "").strip()
        text = _forward_node_text(node).strip()
        if text:
            entries.append((nickname, text))
    if not entries:
        return ""
    note = "\n<b>…（已截断）</b>"
    result = f"<b>{_html.escape(title)}</b>"
    for nickname, text in entries:
        block = _tg_forward_quote_block(nickname, text)
        if len(result) + 1 + len(block) + len(note) <= limit:
            result = f"{result}\n{block}"
            continue
        # 本块放不下：截断正文后收尾
        budget = limit - len(result) - 1 - len(note)
        keep = max(0, min(len(text), budget))
        block = _tg_forward_quote_block(nickname, text[:keep])
        while keep > 0 and len(result) + 1 + len(block) > limit - len(note):
            keep = max(0, keep - 16)
            block = _tg_forward_quote_block(nickname, text[:keep])
        result = f"{result}\n{block}{note}" if block else f"{result}{note}"
        break
    return result

try:
    from ErisPulse.runtime.tasks import spawn_background
except ImportError:  # pragma: no cover
    spawn_background = None

__version__ = "4.3.8"

# OneBot12 标准动作名：Bot API 无独立上传端点/分片接口（调用时返回 retcode=10002）
UNSUPPORTED_STANDARD_ACTIONS = frozenset(
    {
        "upload_file",
        "upload_file_fragmented",
        "upload_file_fragmented_prepare",
        "upload_file_fragmented_transfer",
        "upload_file_fragmented_finish",
        "get_file_fragmented",
        "get_file_fragmented_prepare",
        "get_file_fragmented_transfer",
    }
)

# 软依赖的框架最低版本（运行时检测，仅提示不强制）
MIN_FRAMEWORK_VERSION = (2, 7, 1)

REQUEST_CTX_TTL = 3600  # 请求上下文留存秒数，过期视同未留存

# ==================== 协议行为参数（集中定义） ====================
# 429 重试次数上限：call_api
RATE_LIMIT_MAX_RETRIES = 3
# 429 单次等待上限（秒）：retry_after / Retry-After 的钳制值
RATE_LIMIT_MAX_WAIT = 60.0
# 429 默认等待（秒）：响应未提供 retry_after / Retry-After 时的兜底值
RATE_LIMIT_DEFAULT_WAIT = 1.0
# 文本单条最大字符数：Send 对超限纯文本分片为多条 sendMessage
TEXT_CHUNK_SIZE = 4096
# 轮询失败重试间隔（秒）：_poll_updates
POLL_RETRY_DELAY = 5.0
# 轮询空闲间隔（秒）：_poll_updates
POLL_IDLE_DELAY = 1.0
# getUpdates 长轮询超时（秒）：_poll_updates
POLL_LONG_TIMEOUT = 60
# 消息登记表容量（条）：_register_outbound_message / _store_event_msg_id 超限淘汰最旧
MESSAGE_TARGETS_MAX = 800
# 媒体上传 POST 超时（秒）：_upload_file_and_call_api
UPLOAD_HTTP_TIMEOUT = 300

# 日志脱敏：Bot API URL 中的 token 形如 bot<id>:<secret>，掩码后保留端点名
TOKEN_MASK = "***"
_BOT_TOKEN_PATTERN = re.compile(r"bot\d+:[A-Za-z0-9_-]+")


def _mask_bot_token(text: Any, token: Optional[str] = None) -> str:
    """掩码文本中的 Bot token

    :param text: 待脱敏文本（URL / 响应 / 异常信息）
    :param token: 已知账户 token（提供时按字面量替换，覆盖无 bot 前缀的回显）
    :return: token 替换为 ``***`` 后的文本，其余内容原样保留
    """
    result = str(text)
    if token:
        result = result.replace(token, TOKEN_MASK)
    return _BOT_TOKEN_PATTERN.sub(f"bot{TOKEN_MASK}", result)


@dataclass
class TelegramAccountConfig(BotAccountConfig):
    token: str = field(
        default="",
        metadata={
            "description": {"i18n": "telegram.token", "default": "Telegram Bot Token"},
            "required": True,
            "secret": True,
            "ui": {
                "widget": "password",
                "group": "basic",
                "order": 2,
                "placeholder": {"i18n": "telegram.token.ph", "default": "请输入 Telegram Bot Token"},
            },
        },
    )


# 分组显示名（Dashboard 分区标题）
TelegramAccountConfig._schema_meta = {
    "group_labels": {
        "basic": {"i18n": "telegram.group.basic", "default": "基本设置"},
    }
}  # type: ignore[attr-defined]


class TelegramEventMixin:

    def is_bot_message(self) -> bool:
        from_user = self.get("telegram_raw", {}).get("message", {}).get("from", {})
        if not from_user:
            from_user = (
                self.get("telegram_raw", {}).get("edited_message", {}).get("from", {})
            )
        return from_user.get("is_bot", False)

    def get_update_id(self) -> int:
        return self.get("telegram_raw", {}).get("update_id", 0)

    def get_chat_title(self) -> str:
        chat = self.get("telegram_chat", {})
        return chat.get("title", "") if chat else ""

    def get_chat_username(self) -> str:
        chat = self.get("telegram_chat", {})
        return chat.get("username", "") if chat else ""

    def is_edited_message(self) -> bool:
        return "telegram_edit_time" in self

    def get_callback_data(self) -> str:
        return self.get("telegram_callback_data")

    def get_callback_id(self) -> str:
        return self.get("telegram_callback_id", "")

    def get_inline_keyboard(self):
        for seg in self.get("message", []):
            if seg.get("type") == "telegram_inline_keyboard":
                return seg.get("data", {}).get("inline_keyboard")
        return None

    def get_sticker_info(self) -> dict:
        for seg in self.get("message", []):
            if seg.get("type") == "telegram_sticker":
                return seg.get("data", {})
        return None

    def get_contact_info(self) -> dict:
        for seg in self.get("message", []):
            if seg.get("type") == "telegram_contact":
                return seg.get("data", {})
        return None

    def get_location(self) -> dict:
        for seg in self.get("message", []):
            if seg.get("type") == "location":
                return seg.get("data", {})
        return None

    def get_forward_from(self) -> dict:
        raw = self.get("telegram_raw", {})
        msg = raw.get("message") or raw.get("edited_message") or raw.get("channel_post") or {}
        forward = msg.get("forward_from") or msg.get("forward_from_chat")
        return forward

    def is_topic_message(self) -> bool:
        return "thread_id" in self

    def get_topic_id(self) -> str:
        return self.get("thread_id")


register_event_mixin("telegram", TelegramEventMixin)


class TelegramAdapter(BaseAdapter):

    min_sdk_version = "2.7.1"

    AccountConfigClass = TelegramAccountConfig

    class Send(BaseAdapter.Send):

        def __init__(self, adapter, target_type=None, target_id=None, account_id=None, rules=None):
            super().__init__(adapter, target_type, target_id, account_id, rules)
            self._inline_keyboard = None
            self._protect_content = False
            self._silent = False

        def Text(self, text: str):
            return self.Raw_ob12([{"type": "text", "data": {"text": text}}])

        def Image(self, file, caption: str = "", content_type: str = None):
            return self.Raw_ob12(
                [{"type": "image", "data": {"file": file, "caption": caption, "content_type": content_type}}]
            )

        def Video(self, file, caption: str = "", content_type: str = None):
            return self.Raw_ob12(
                [{"type": "video", "data": {"file": file, "caption": caption, "content_type": content_type}}]
            )

        def Voice(self, file, caption: str = ""):
            return self.Raw_ob12(
                [{"type": "audio", "data": {"file": file, "caption": caption}}]
            )

        def Audio(self, file, caption: str = "", content_type: str = None):
            return self.Raw_ob12(
                [{"type": "audio", "data": {"file": file, "caption": caption, "content_type": content_type}}]
            )

        def File(self, file, caption: str = "", filename=None):
            data = {"file": file, "caption": caption}
            if filename:
                data["filename"] = filename
            return self.Raw_ob12([{"type": "file", "data": data}])

        def Document(self, file, caption: str = "", content_type: str = None, filename=None):
            data = {"file": file, "caption": caption, "content_type": content_type}
            if filename:
                data["filename"] = filename
            return self.Raw_ob12([{"type": "file", "data": data}])

        def Sticker(self, file):
            if isinstance(file, bytes):
                return asyncio.create_task(self._send_sticker_bytes(file))
            ctx = self.send_context
            return asyncio.create_task(
                self._adapter.call_api(
                    _account_id=ctx.get("account_id"),
                    endpoint="sendSticker", chat_id=ctx["target_id"], sticker=file,
                )
            )

        def Location(self, latitude: float, longitude: float, title: str = "", content: str = ""):
            # title/content 为标准签名参数，Telegram sendLocation 不支持，保留签名兼容
            ctx = self.send_context
            return asyncio.create_task(
                self._adapter.call_api(
                    _account_id=ctx.get("account_id"),
                    endpoint="sendLocation", chat_id=ctx["target_id"],
                    latitude=latitude, longitude=longitude,
                )
            )

        def Venue(self, latitude: float, longitude: float, title: str, address: str):
            ctx = self.send_context
            return asyncio.create_task(
                self._adapter.call_api(
                    _account_id=ctx.get("account_id"),
                    endpoint="sendVenue", chat_id=ctx["target_id"],
                    latitude=latitude, longitude=longitude, title=title, address=address,
                )
            )

        def Contact(self, phone_number: str, first_name: str, last_name: str = ""):
            ctx = self.send_context
            return asyncio.create_task(
                self._adapter.call_api(
                    _account_id=ctx.get("account_id"),
                    endpoint="sendContact", chat_id=ctx["target_id"],
                    phone_number=phone_number, first_name=first_name, last_name=last_name,
                )
            )

        def Face(self, emoji: str):
            ctx = self.send_context
            return asyncio.create_task(
                self._adapter.call_api(
                    _account_id=ctx.get("account_id"),
                    endpoint="sendDice", chat_id=ctx["target_id"], emoji=emoji,
                )
            )

        def Markdown(self, text: str, content_type: str = "Markdown"):
            params = {"chat_id": self.send_context["target_id"], "text": text, "parse_mode": content_type}
            self._apply_common_params(params)
            self._reset_modifiers()
            return asyncio.create_task(
                self._adapter.call_api(_account_id=self.send_context.get("account_id"), endpoint="sendMessage", **params)
            )

        def HTML(self, text: str):
            params = {
                "chat_id": self.send_context["target_id"],
                "text": self._sanitize_html_for_tg(text),
                "parse_mode": "HTML",
            }
            self._apply_common_params(params)
            self._reset_modifiers()
            return asyncio.create_task(
                self._adapter.call_api(_account_id=self.send_context.get("account_id"), endpoint="sendMessage", **params)
            )

        # Html 为旧名，保留为 HTML 的别名
        Html = HTML

        def MergeForward(self, nodes, title: str = "合并聊天记录"):
            """发送合并转发消息（Telegram HTML 白名单：标题 + 每条 blockquote 引用块）

            :param nodes: go-cqhttp 扩展的 OneBot v11 合并转发节点数组（或单节点 dict）
            :param title: 标题
            :return: asyncio.Task
            """
            if isinstance(nodes, dict):
                nodes = [nodes]
            return asyncio.create_task(
                self._do_send_merge_forward(
                    [n for n in nodes if isinstance(n, dict)], title
                )
            )

        async def _do_send_merge_forward(self, nodes, title: str = "合并聊天记录"):
            text = _build_forward_tg_html(nodes, title)
            if not text:
                return self._adapter.make_error(
                    retcode=10006, message="MergeForward: 节点无有效文本内容"
                )
            params = {
                "chat_id": self.send_context["target_id"],
                "text": self._sanitize_html_for_tg(text),
                "parse_mode": "HTML",
            }
            self._apply_common_params(params)
            return await self._do_send({"endpoint": "sendMessage", "params": params})

        def Edit(self, message_id: int, text: str, content_type: str = None):
            ctx = self.send_context
            params = {"chat_id": ctx["target_id"], "message_id": message_id, "text": text}
            if content_type:
                params["parse_mode"] = content_type
            return asyncio.create_task(
                self._adapter.call_api(_account_id=ctx.get("account_id"), endpoint="editMessageText", **params)
            )

        def Recall(self, message_id: int):
            ctx = self.send_context
            return asyncio.create_task(
                self._adapter.call_api(
                    _account_id=ctx.get("account_id"),
                    endpoint="deleteMessage", chat_id=ctx["target_id"], message_id=message_id,
                )
            )

        def Forward(self, from_chat_id: str, message_id: int):
            ctx = self.send_context
            return asyncio.create_task(
                self._adapter.call_api(
                    _account_id=ctx.get("account_id"),
                    endpoint="forwardMessage", chat_id=ctx["target_id"],
                    from_chat_id=from_chat_id, message_id=message_id,
                )
            )

        def CopyMessage(self, from_chat_id: str, message_id: int):
            ctx = self.send_context
            return asyncio.create_task(
                self._adapter.call_api(
                    _account_id=ctx.get("account_id"),
                    endpoint="copyMessage", chat_id=ctx["target_id"],
                    from_chat_id=from_chat_id, message_id=message_id,
                )
            )

        def AnswerCallback(self, callback_query_id: str, text: str = "", show_alert: bool = False):
            ctx = self.send_context
            return asyncio.create_task(
                self._adapter.call_api(
                    _account_id=ctx.get("account_id"),
                    endpoint="answerCallbackQuery",
                    callback_query_id=callback_query_id, text=text, show_alert=show_alert,
                )
            )

        def Raw_ob12(self, message: list, **kwargs):
            # node 段解析：纯 node 列表自动路由合并转发；混合列表降级为纯文本
            if message and all(
                isinstance(seg, dict) and seg.get("type") == "node" for seg in message
            ):
                return asyncio.create_task(
                    self._do_send_merge_forward([seg for seg in message])
                )
            message = [
                {"type": "text", "data": {"text": _forward_nodes_plain(seg)}}
                if isinstance(seg, dict) and seg.get("type") == "node"
                else seg
                for seg in message
            ]

            async def _send():
                converted = await self._convert_ob12_to_telegram(message, **kwargs)
                if isinstance(converted, dict):
                    if "endpoint" not in converted:
                        self._reset_modifiers()
                        return converted
                    result = await self._do_send(converted)
                    self._adapter._register_outbound_message(result, self.send_context)
                    return result
                elif isinstance(converted, list):
                    results = []
                    for call in converted:
                        if "endpoint" not in call:
                            self._reset_modifiers()
                            return call
                        result = await self._do_send(call)
                        if isinstance(result, dict) and result.get("status") == "failed":
                            self._reset_modifiers()
                            return result
                        results.append(result)
                    self._reset_modifiers()
                    result = results[-1] if results else None
                    self._adapter._register_outbound_message(result, self.send_context)
                    return result

            return asyncio.create_task(_send())

        def Raw_json(self, json_str: str):
            data = json.loads(json_str)

            async def _send():
                endpoint = data.pop("endpoint", "sendMessage")
                return await self._adapter.call_api(
                    _account_id=self.send_context.get("account_id"), endpoint=endpoint, **data
                )

            return asyncio.create_task(_send())

        def At(self, user_id: str):
            self._at_user_ids.append(user_id)
            return self

        def AtAll(self):
            self._at_all = True
            return self

        def Reply(self, message_id: str):
            self._reply_message_id = message_id
            return self

        def Keyboard(self, inline_keyboard):
            """
            附加内联键盘

            :param inline_keyboard: 兼容两种输入：
                - 通用标准结构：[[{"label": "..", "type": "callback|link", "data": ".."}]]
                - 原生结构：[[{"text": "..", "callback_data": ".."} 或 {"text": "..", "url": ".."}]]
            :return: Send 实例，支持链式调用

            :example:
            >>> rows = [[{"label": "选项A", "type": "callback", "data": "vote:A"}]]
            >>> await telegram.Send.To("group", chat_id).Keyboard(rows).Text("请选择")
            """
            self._inline_keyboard = self._normalize_keyboard(inline_keyboard)
            return self

        @staticmethod
        def _normalize_keyboard(keyboard):
            """通用 rows 结构 → TG inline_keyboard；原生结构原样透传（向后兼容）"""
            if not isinstance(keyboard, list):
                return keyboard
            try:
                return [
                    [TelegramAdapter.Send._normalize_tg_button(b) for b in row]
                    for row in keyboard
                ]
            except (TypeError, AttributeError):
                return keyboard

        @staticmethod
        def _normalize_tg_button(b):
            """单个按钮：通用 {label,type,data} → {text, callback_data|url}；原生透传"""
            if not isinstance(b, dict):
                return b
            if "text" in b and ("callback_data" in b or "url" in b):
                return b  # 原生结构
            label = b.get("label", "")
            if b.get("type") == "link":
                return {"text": label, "url": b.get("data", "")}
            return {"text": label, "callback_data": b.get("data", "")}

        def ProtectContent(self, protect: bool = True):
            self._protect_content = protect
            return self

        def Silent(self, silent: bool = True):
            self._silent = silent
            return self

        @staticmethod
        def _escape_markdown_v2(text: str) -> str:
            return re.sub(r'([_*\[\]()~`>#+\-=|{}.!])', r'\\\1', text)

        @staticmethod
        def _escape_html(text: str) -> str:
            return text.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')

        @staticmethod
        def _sanitize_html_for_tg(text: str) -> str:
            text = re.sub(r'<h[1-6][^>]*>', '<b>', text, flags=re.IGNORECASE)
            text = re.sub(r'</h[1-6]>', '</b>\n', text, flags=re.IGNORECASE)
            text = re.sub(r'<br\s*/?>', '\n', text, flags=re.IGNORECASE)
            text = re.sub(r'</p>', '\n', text, flags=re.IGNORECASE)
            text = re.sub(r'<p[^>]*>', '', text, flags=re.IGNORECASE)
            text = re.sub(r'<hr\s*/?>', '\n', text, flags=re.IGNORECASE)
            text = re.sub(r'<li[^>]*>', '\u2022 ', text, flags=re.IGNORECASE)
            text = re.sub(r'</li>', '\n', text, flags=re.IGNORECASE)

            supported = {
                'b', 'strong', 'i', 'em', 'u', 'ins', 's', 'strike', 'del',
                'code', 'pre', 'a', 'tg-spoiler', 'blockquote', 'tg-emoji',
            }

            def _strip_tag(m):
                tag_match = re.match(r'</?(\w+[\w-]*)', m.group(0))
                if tag_match:
                    return m.group(0) if tag_match.group(1).lower() in supported else ''
                return m.group(0)

            text = re.sub(r'</?[\w][\w-]*(?:\s[^>]*)?/?>', _strip_tag, text)
            text = re.sub(r'\s+style=["\'][^"\']*["\']', '', text, flags=re.IGNORECASE)

            lines = [re.sub(r'[ \t]+', ' ', line.strip()) for line in text.split('\n')]
            text = '\n'.join(lines)
            text = re.sub(r'\n{3,}', '\n\n', text)
            return text.strip()

        def _reset_modifiers(self):
            self._at_user_ids = []
            self._reply_message_id = None
            self._at_all = False
            self._inline_keyboard = None
            self._protect_content = False
            self._silent = False

        def _apply_common_params(self, params: dict):
            if self._reply_message_id:
                try:
                    params["reply_to_message_id"] = int(self._reply_message_id)
                except (ValueError, TypeError) as e:
                    # 回复目标非整数时软降级为不带回复参数
                    self._adapter.logger.debug(f"reply message_id 非整数，忽略回复参数 ({self._reply_message_id!r}): {e}")
            if self._protect_content:
                params["protect_content"] = True
            if self._silent:
                params["disable_notification"] = True
            if self._inline_keyboard:
                params["reply_markup"] = {"inline_keyboard": self._inline_keyboard}

        def _add_mention_entity(self, entities: list, text_parts: list, user_id: str, name: str):
            start_pos = len("".join(text_parts))
            text_parts.append(name)
            if str(user_id).isdigit():
                entities.append({
                    "type": "text_mention",
                    "offset": start_pos,
                    "length": len(name),
                    "user": {"id": int(user_id)},
                })
            else:
                entities.append({
                    "type": "mention",
                    "offset": start_pos,
                    "length": len(name),
                })

        async def _send_sticker_bytes(self, file_data: bytes):
            import aiohttp

            ctx = self.send_context
            bot_name, bot = self._adapter._resolve_account(ctx.get("account_id"))
            url = f"https://api.telegram.org/bot{bot.token}/sendSticker"

            data = aiohttp.FormData()
            data.add_field("sticker", io.BytesIO(file_data), filename="sticker.webp", content_type="image/webp")
            data.add_field("chat_id", str(ctx["target_id"]))

            if self._reply_message_id:
                try:
                    data.add_field("reply_to_message_id", str(int(self._reply_message_id)))
                except (ValueError, TypeError) as e:
                    # 回复目标非整数时软降级为不带回复参数
                    self._adapter.logger.debug(f"reply message_id 非整数，忽略回复参数 ({self._reply_message_id!r}): {e}")
            if self._protect_content:
                data.add_field("protect_content", "true")
            if self._silent:
                data.add_field("disable_notification", "true")

            try:
                resp = await client.post(url, data=data)
                raw_response = await resp.json()
                self._reset_modifiers()
                return self._adapter._format_telegram_response(raw_response)
            except Exception as e:
                self._reset_modifiers()
                return self._adapter.make_error(message=_mask_bot_token(e, bot.token), raw=None)

        async def _do_send(self, call: Dict) -> Dict:
            endpoint = call["endpoint"]
            params = call["params"]
            ctx = self.send_context

            file_data = params.pop("_media_file_data", None)
            if file_data is not None:
                return await self._upload_file_and_call_api(
                    endpoint, params.pop("_field_name"), file_data,
                    _account_id=ctx.get("account_id"), **params
                )

            self._reset_modifiers()
            return await self._adapter.call_api(
                _account_id=ctx.get("account_id"), endpoint=endpoint, **params
            )

        async def _upload_file_and_call_api(self, endpoint, field_name, file, **kwargs):
            import aiohttp

            account_id = kwargs.pop("_account_id", None)
            bot_name, bot = self._adapter._resolve_account(account_id)
            upload_filename = kwargs.pop("_media_filename", None) or f"file.{field_name}"

            if "content_type" in kwargs:
                ct = kwargs.pop("content_type")
                if ct is not None:
                    kwargs["parse_mode"] = ct

            if self._reply_message_id and "reply_to_message_id" not in kwargs:
                try:
                    kwargs["reply_to_message_id"] = int(self._reply_message_id)
                except (ValueError, TypeError) as e:
                    # 回复目标非整数时软降级为不带回复参数
                    self._adapter.logger.debug(f"reply message_id 非整数，忽略回复参数 ({self._reply_message_id!r}): {e}")
            if self._protect_content:
                kwargs["protect_content"] = "true"
            if self._silent:
                kwargs["disable_notification"] = "true"
            if self._inline_keyboard:
                kwargs["reply_markup"] = json.dumps({"inline_keyboard": self._inline_keyboard})

            url = f"https://api.telegram.org/bot{bot.token}/{endpoint}"
            data = aiohttp.FormData()
            data.add_field(field_name, io.BytesIO(file) if isinstance(file, bytes) else file,
                           filename=upload_filename, content_type="application/octet-stream")

            for key, value in kwargs.items():
                data.add_field(key, json.dumps(value) if isinstance(value, (dict, list)) else str(value))

            try:
                resp = await client.post(url, data=data, timeout=UPLOAD_HTTP_TIMEOUT)
                raw_response = await resp.json()
                self._reset_modifiers()
                return self._adapter._format_telegram_response(raw_response)
            except Exception as e:
                self._reset_modifiers()
                return self._adapter.make_error(message=_mask_bot_token(e, bot.token), raw=None)

        async def _convert_ob12_to_telegram(self, message_segments: list, **kwargs) -> Union[Dict, List[Dict]]:
            """OneBot12 消息段 → Bot API 调用参数（单个调用 dict 或调用列表）

            纯文本超过 ``TEXT_CHUNK_SIZE`` 字符时按上限顺序分片为多条
            sendMessage（reply/键盘修饰仅作用首片，mention 实体按片切分偏移）；
            富文本（parse_mode）与媒体段不分片。
            """
            text_parts = []
            entities = []
            media_segment = None
            extra_media_segments = []
            reply_message_id = None
            parse_mode = None
            rich_text = False

            for segment in message_segments:
                seg_type = segment.get("type")
                data = segment.get("data", {})

                if seg_type == "text":
                    text_parts.append(data.get("text", ""))

                elif seg_type in ("image", "video", "voice", "file", "audio"):
                    if media_segment is None:
                        media_segment = {"type": seg_type, "data": data}
                    else:
                        extra_media_segments.append({"type": seg_type, "data": data})

                elif seg_type == "mention":
                    user_id = data.get("user_id", "")
                    user_name = data.get("user_name", f"@{user_id}" if user_id else "")
                    self._add_mention_entity(entities, text_parts, user_id, user_name)

                elif seg_type == "reply":
                    msg_id = data.get("message_id")
                    if msg_id:
                        try:
                            reply_message_id = int(msg_id)
                        except (ValueError, TypeError) as e:
                            # 回复目标非整数时软降级为不带回复参数
                            self._adapter.logger.debug(f"reply 段 message_id 非整数，忽略回复参数 ({msg_id!r}): {e}")

                elif seg_type == "markdown":
                    text_parts.append(data.get("markdown", ""))
                    parse_mode = data.get("content_type", "Markdown")
                    rich_text = True

                elif seg_type == "html":
                    text_parts.append(self._sanitize_html_for_tg(data.get("html", "")))
                    parse_mode = "HTML"
                    rich_text = True

                elif seg_type == "telegram_sticker":
                    file_data = data.get("file_id") or data.get("file", "")
                    if isinstance(file_data, bytes):
                        media_segment = {"type": "sticker", "data": data}
                    else:
                        text_parts.append(data.get("emoji", ""))

                elif seg_type == "telegram_inline_keyboard":
                    self._inline_keyboard = data.get("inline_keyboard", [])

                elif seg_type == "keyboard":
                    # 标准 keyboard 段（跨平台通用）→ inline_keyboard
                    rows = data.get("rows", [])
                    self._inline_keyboard = [
                        [
                            self._normalize_tg_button(b)
                            for b in row
                        ]
                        for row in rows
                    ]

                else:
                    self._adapter.logger.warning(f"未处理的消息段类型，已跳过: {seg_type}")

            for user_id in self._at_user_ids:
                self._add_mention_entity(entities, text_parts, user_id, f"@{user_id}")

            full_text = "".join(text_parts)
            if self._at_all:
                full_text = "@All " + full_text

            ctx = self.send_context
            params = {"chat_id": ctx["target_id"]}
            self._apply_common_params(params)

            final_reply_id = reply_message_id or self._reply_message_id
            if final_reply_id and "reply_to_message_id" not in params:
                try:
                    params["reply_to_message_id"] = int(final_reply_id)
                except (ValueError, TypeError) as e:
                    # 回复目标非整数时软降级为不带回复参数
                    self._adapter.logger.debug(f"reply message_id 非整数，忽略回复参数 ({final_reply_id!r}): {e}")

            if media_segment and media_segment["type"] == "sticker":
                sticker_file = media_segment["data"].get("file_id") or media_segment["data"].get("file", b"")
                if isinstance(sticker_file, bytes):
                    call = {
                        "endpoint": "sendSticker",
                        "params": {**params, "_field_name": "sticker", "_media_file_data": sticker_file},
                    }
                else:
                    params["sticker"] = sticker_file
                    call = {"endpoint": "sendSticker", "params": params}
            elif media_segment:
                call = self._build_media_params(params, media_segment, full_text, parse_mode, rich_text)
            else:
                call = self._build_text_params(params, full_text, parse_mode, rich_text, entities)

            # 纯文本超过 TEXT_CHUNK_SIZE 分片为多条 sendMessage；
            # 富文本（parse_mode）不分片，避免切分破坏标记结构
            extra_text_calls = []
            if (
                not media_segment
                and not rich_text
                and "endpoint" in call
                and len(full_text) > TEXT_CHUNK_SIZE
            ):
                text_calls = []
                for start in range(0, len(full_text), TEXT_CHUNK_SIZE):
                    end = start + TEXT_CHUNK_SIZE
                    chunk_params = {**call["params"], "text": full_text[start:end]}
                    if start > 0:
                        # reply/键盘修饰仅作用于首片
                        chunk_params.pop("reply_to_message_id", None)
                        chunk_params.pop("reply_markup", None)
                    chunk_entities = self._slice_entities(entities, start, end)
                    if chunk_entities:
                        chunk_params["entities"] = chunk_entities
                    else:
                        chunk_params.pop("entities", None)
                    text_calls.append({"endpoint": "sendMessage", "params": chunk_params})
                call = text_calls[0]
                extra_text_calls = text_calls[1:]

            if "endpoint" not in call:
                return call

            calls = [call, *extra_text_calls]
            for seg in extra_media_segments:
                seg_params = {"chat_id": ctx["target_id"]}
                if final_reply_id:
                    try:
                        seg_params["reply_to_message_id"] = int(final_reply_id)
                    except (ValueError, TypeError) as e:
                        # 回复目标非整数时软降级为不带回复参数
                        self._adapter.logger.debug(f"reply message_id 非整数，忽略回复参数 ({final_reply_id!r}): {e}")
                extra_call = self._build_media_params(seg_params, seg, "", None, False)
                if "endpoint" not in extra_call:
                    return extra_call
                calls.append(extra_call)

            return calls[0] if len(calls) == 1 else calls

        @staticmethod
        def _slice_entities(entities: list, start: int, end: int) -> list:
            """按文本片区间切分 mention 实体，偏移换算为片内相对值

            :param entities: 全文实体列表（offset/length 与文本同单位）
            :param start: 片在全文中的起始偏移
            :param end: 片在全文中的结束偏移（不含）
            :return: [list] 片内实体列表（无交集时为空列表）
            """
            sliced = []
            for ent in entities or []:
                offset = ent.get("offset", 0)
                length = ent.get("length", 0)
                lo = max(offset, start)
                hi = min(offset + length, end)
                if hi > lo:
                    sliced.append({**ent, "offset": lo - start, "length": hi - lo})
            return sliced

        def _build_media_params(self, params: dict, media_segment: dict, caption: str, parse_mode: str, rich_text: bool) -> dict:
            seg_type = media_segment["type"]
            data = media_segment["data"]

            endpoint_map = {
                "image": ("sendPhoto", "photo"),
                "video": ("sendVideo", "video"),
                "voice": ("sendVoice", "voice"),
                "audio": ("sendAudio", "audio"),
                "file": ("sendDocument", "document"),
            }
            endpoint, field_name = endpoint_map.get(seg_type, ("sendDocument", "document"))

            media_file = data.get("file_id") or data.get("url") or data.get("file", "")
            caption = caption or data.get("caption", "")

            effective_parse = data.get("content_type") or parse_mode

            upload_data = None
            derived_name = None
            resolve_error = ""
            if isinstance(media_file, bytes):
                upload_data = media_file
            elif isinstance(media_file, str) and media_file:
                upload_data, derived_name, resolve_error = self._resolve_media_string(media_file, seg_type)

            if resolve_error:
                return self._adapter.make_error(retcode=10002, message=resolve_error)

            if upload_data is not None:
                filename = (
                    data.get("filename")
                    or data.get("file_name")
                    or derived_name
                    or self._default_media_filename(seg_type, upload_data)
                )
                if effective_parse:
                    params["parse_mode"] = effective_parse
                    if not rich_text:
                        caption = self._escape_text_by_parse_mode(caption, effective_parse)
                params["caption"] = caption
                return {
                    "endpoint": endpoint,
                    "params": {
                        **params,
                        "_field_name": field_name,
                        "_media_file_data": upload_data,
                        "_media_filename": filename,
                    },
                }

            params[field_name] = media_file
            if effective_parse:
                params["parse_mode"] = effective_parse
                if not rich_text:
                    caption = self._escape_text_by_parse_mode(caption, effective_parse)
            params["caption"] = caption
            return {"endpoint": endpoint, "params": params}

        @staticmethod
        def _resolve_media_string(value: str, seg_type: str) -> tuple:
            """字符串媒体形态分类解析：http(s) 与 file_id 透传；file://、base64/data:、本地路径解析为 bytes。

            返回 (bytes 或 None, 派生文件名或 None, 错误信息)；bytes 为 None 且无错误表示透传。
            """
            if value.startswith(("http://", "https://")):
                return None, _url_basename(value), ""
            if value.startswith("data:"):
                decoded = _decode_data_uri(value)
                if decoded is None:
                    return None, None, f"媒体段 data: URI 解码失败({seg_type})"
                return decoded, None, ""
            decoded = _decode_base64_media(value)
            if decoded is not None:
                return decoded, None, ""
            local = _file_url_to_path(value)
            if os.path.isfile(local):
                try:
                    with open(local, "rb") as f:
                        return f.read(), os.path.basename(local), ""
                except OSError as e:
                    return None, None, f"媒体文件读取失败({seg_type}): {e}"
            if value.startswith("file://"):
                return None, None, f"媒体文件不存在({seg_type}): {local}"
            return None, None, ""

        @staticmethod
        def _default_media_filename(seg_type: str, data: bytes) -> str:
            """按段类型与 bytes 魔数生成默认上传文件名（真实扩展名）"""
            if seg_type == "image":
                return "image.jpg" if data.startswith(b"\xff\xd8\xff") else "image.png"
            return {
                "video": "video.mp4",
                "voice": "voice.mp3",
                "audio": "audio.mp3",
                "file": "file.bin",
                "sticker": "sticker.webp",
            }.get(seg_type, "file.bin")

        def _build_text_params(self, params: dict, text: str, parse_mode: str, rich_text: bool, entities: list) -> dict:
            text = text or " "

            if parse_mode:
                params["parse_mode"] = parse_mode
                if not rich_text:
                    text = self._escape_text_by_parse_mode(text, parse_mode)

            params["text"] = text

            if parse_mode and entities:
                entities = []

            if entities:
                params["entities"] = entities

            return {"endpoint": "sendMessage", "params": params}

        def _escape_text_by_parse_mode(self, text: str, mode: str) -> str:
            if mode == "MarkdownV2":
                return self._escape_markdown_v2(text)
            if mode == "HTML":
                return self._escape_html(text)
            return text

    class Api(BaseAdapter.Api):
        """
        Telegram 标准 API 动作实现（ApiDSL）

        将 OB12 标准动作映射到 Telegram Bot API，并标准化 data 字段。

        {!--< tips >!--}
        1. get_self_info → getMe
        2. get_user_info / get_group_info → getChat（Telegram 无独立用户信息API）
        3. get_group_member_info → getChatMember
        4. delete_message → deleteMessage（自动按消息登记表补全 chat_id）
        5. leave_group → leaveChat
        6. 不支持的动作（如 get_friend_list / get_group_list）返回 retcode=10002
        {!--< /tips >!--}
        """

        async def get_self_info(self) -> dict:
            r = await self._adapter.call_api("getMe", _account_id=self._account_id)
            if r.get("status") != "ok":
                return r
            u = r.get("data") or {}
            r["data"] = {
                "user_id": str(u.get("id", "")),
                "user_name": u.get("username", ""),
                "user_displayname": " ".join(
                    filter(None, [u.get("first_name", ""), u.get("last_name", "")])
                ),
            }
            return r

        async def get_user_info(self, user_id: str) -> dict:
            return await self._get_chat_info(user_id, is_group=False)

        async def get_group_info(self, group_id: str) -> dict:
            return await self._get_chat_info(group_id, is_group=True)

        async def get_group_member_info(self, group_id: str, user_id: str) -> dict:
            r = await self._adapter.call_api(
                "getChatMember", _account_id=self._account_id,
                chat_id=int(group_id) if str(group_id).lstrip("-").isdigit() else group_id,
                user_id=int(user_id) if str(user_id).isdigit() else user_id,
            )
            if r.get("status") != "ok":
                return r
            m = r.get("data") or {}
            u = m.get("user", {}) or {}
            r["data"] = {
                "user_id": str(u.get("id", "")),
                "user_name": u.get("username", ""),
                "user_displayname": " ".join(
                    filter(None, [u.get("first_name", ""), u.get("last_name", "")])
                ),
                "telegram_role": m.get("status", ""),
            }
            return r

        async def get_group_admin_list(self, group_id: str) -> dict:
            """获取群管理员列表（扩展动作）"""
            r = await self._adapter.call_api(
                "getChatAdministrators", _account_id=self._account_id,
                chat_id=int(group_id) if str(group_id).lstrip("-").isdigit() else group_id,
            )
            if r.get("status") != "ok":
                return r
            admins = []
            for m in r.get("data") or []:
                u = m.get("user", {}) or {}
                admins.append({
                    "user_id": str(u.get("id", "")),
                    "user_name": u.get("username", ""),
                    "user_displayname": " ".join(
                        filter(None, [u.get("first_name", ""), u.get("last_name", "")])
                    ),
                    "telegram_role": m.get("status", ""),
                })
            r["data"] = admins
            return r

        async def delete_message(self, message_id: str) -> dict:
            return await self._ad_delete_message(str(message_id))

        async def leave_group(self, group_id: str) -> dict:
            return await self._adapter.call_api(
                "leaveChat", _account_id=self._account_id,
                chat_id=int(group_id) if str(group_id).lstrip("-").isdigit() else group_id,
            )

        async def get_friend_list(self) -> dict:
            return self._adapter.make_error(retcode=10002, message="Telegram 不支持获取好友列表")

        async def get_group_list(self) -> dict:
            return self._adapter.make_error(retcode=10002, message="Telegram 不支持获取群组列表")

        async def get_chat_member_count(self, chat_id: str) -> dict:
            """获取聊天成员数（扩展动作）"""
            return await self._adapter.call_api(
                "getChatMemberCount", _account_id=self._account_id,
                chat_id=int(chat_id) if str(chat_id).lstrip("-").isdigit() else chat_id,
            )

        async def _get_chat_info(self, chat_id: str, *, is_group: bool) -> dict:
            r = await self._adapter.call_api(
                "getChat", _account_id=self._account_id,
                chat_id=int(chat_id) if str(chat_id).lstrip("-").isdigit() else chat_id,
            )
            if r.get("status") != "ok":
                return r
            c = r.get("data") or {}
            if is_group:
                r["data"] = {
                    "group_id": str(c.get("id", "")),
                    "group_name": c.get("title", ""),
                }
            else:
                r["data"] = {
                    "user_id": str(c.get("id", "")),
                    "user_name": c.get("username", ""),
                    "user_displayname": " ".join(
                        filter(None, [c.get("first_name", ""), c.get("last_name", "")])
                    ),
                }
            return r

        async def get_status(self) -> dict:
            ad = self._adapter
            bots = []
            for name, bot_id in ad._bot_ids.items():
                bots.append({
                    "self": {"platform": ad.platform, "user_id": bot_id, "account_id": name},
                    "online": ad._running and name in ad._poll_tasks,
                })
            return ad.make_response(data={"good": any(b["online"] for b in bots), "bots": bots})

        async def get_version(self) -> dict:
            from . import __version__

            return self._adapter.make_response(
                data={"impl": "ErisPulse-TelegramAdapter", "version": __version__, "onebot_version": "12"}
            )

        async def get_supported_actions(self) -> dict:
            actions = {
                "get_self_info", "get_user_info", "get_group_info", "get_group_member_info",
                "delete_message", "leave_group", "get_status", "get_version",
                "get_supported_actions", "get_group_admin_list", "get_chat_member_count",
            }
            return self._adapter.make_response(data=sorted(actions))

    class Request(BaseAdapter.Request):
        """
        Telegram 请求操作 DSL

        处理加群/进群申请（chat_join_request），基于
        approveChatJoinRequest / declineChatJoinRequest 动作。
        """

        async def _do_accept(self, **kwargs) -> dict:
            return await self._adapter._handle_chat_join_request(self._request_id, True, **kwargs)

        async def _do_reject(self, **kwargs) -> dict:
            return await self._adapter._handle_chat_join_request(self._request_id, False, **kwargs)

    def __init__(self, sdk_ref=None):
        super().__init__(sdk_ref)
        self._poll_tasks: Dict[str, asyncio.Task] = {}
        self._converters: Dict[str, TelegramConverter] = {}
        self._bot_ids: Dict[str, str] = {}
        self._message_targets: Dict[str, str] = {}
        self._pending_requests: Dict[str, dict] = {}
        self._running = False
        self._register_i18n()
        self._register_event_methods()
        self._migrate_legacy_config()
        self._check_framework_version()
        self._get_logger().info(f"TelegramAdapter v{__version__} 已加载")

    @staticmethod
    def _parse_version(version_str: str) -> tuple:
        """解析版本号为可比较的三元组（忽略 dev/预发布后缀，如 2.8.0-dev.3 → (2, 8, 0)）"""
        parts = []
        for piece in str(version_str).split("."):
            digits = "".join(ch for ch in piece if ch.isdigit())
            parts.append(int(digits) if digits else 0)
        while len(parts) < 3:
            parts.append(0)
        return tuple(parts[:3])

    def _check_framework_version(self):
        """软依赖检测：框架版本过低时打警告（不阻断加载）"""
        try:
            from importlib.metadata import version as _pkg_version

            raw = _pkg_version("ErisPulse")
        except Exception as e:
            # 框架未以分发包安装时取不到版本，跳过版本提示
            self._get_logger().debug(f"读取框架版本失败，跳过版本提示: {e}")
            return
        try:
            if self._parse_version(raw) < MIN_FRAMEWORK_VERSION:
                self._get_logger().warning(
                    f"当前 ErisPulse 版本 {raw} 过低：TelegramAdapter v{__version__} 需要 >= "
                    f"{'.'.join(map(str, MIN_FRAMEWORK_VERSION))}"
                    "（BaseConverter / Api DSL / Request DSL / spawn_background 等特性），"
                    "部分功能可能不可用，建议升级框架"
                )
        except Exception as e:
            # 版本比较失败不阻断加载，仅放弃过低版本提示
            self._get_logger().debug(f"框架版本比较失败，跳过版本提示: {e}")

    def _migrate_legacy_config(self):
        """将旧版扁平配置（[Telegram_Adapter] token=...）迁移到 accounts 结构"""
        try:
            from ErisPulse.Core import config as config_mgr

            key = self._get_config_key()
            data = config_mgr.getConfig(key)
            if not isinstance(data, dict):
                return
            accounts = data.get("accounts")
            if isinstance(accounts, dict) and accounts:
                return
            token = data.get("token")
            if not token:
                return
            data["accounts"] = {"default": {"token": token, "enabled": True}}
            config_mgr.setConfig(key, data)
            self.logger.info("已将旧版扁平配置迁移到 accounts.default")
        except Exception as e:
            self.logger.debug(f"旧配置迁移检查跳过: {e}")

    def _register_i18n(self):
        """注册配置字段与日志消息的 i18n 翻译"""
        try:
            from ErisPulse.runtime.config_schema import register_config_i18n
            register_config_i18n(TelegramAccountConfig, "zh-CN", domain="telegram")
            register_config_i18n(TelegramAccountConfig, "en", {
                "telegram.token": "Telegram Bot Token",
                "telegram.token.ph": "Enter your Telegram Bot Token",
                "telegram.group.basic": "Basic Settings",
            }, domain="telegram")
        except Exception as e:
            # best-effort：旧框架无配置 i18n 注册 API 时跳过，配置字段描述用声明默认值
            self._get_logger().debug(f"注册配置字段 i18n 失败: {e}")

        zh_CN = {
            "telegram.bot_id_pending": "待确认",
            "telegram.old_config_detected": "检测到旧格式配置，建议迁移到新格式",
            "telegram.migration_guide": "迁移方法：将现有配置移动到 Telegram_Adapter.accounts.default 下",
            "telegram.temp_loaded_old_config": "已临时加载旧配置为默认bot，请尽快迁移到新格式",
            "telegram.no_config_create_default": "未找到配置文件，创建默认bot配置",
            "telegram.save_default_failed": "保存默认bot配置失败: {error}",
            "telegram.missing_token": "Bot {name} 缺少token配置，已跳过",
            "telegram.accounts_loaded": "Telegram适配器初始化完成，共加载 {count} 个机器人",
            "telegram.register_event_methods_failed": "注册Telegram事件扩展方法失败: {error}",
            "telegram.api_unexpected_format": "API 返回了意外格式: {type}",
            "telegram.api_request": "Telegram API请求: {url}",
            "telegram.api_response": "Telegram API响应: {response}",
            "telegram.api_call_failed": "调用Telegram API失败: {error}",
            "telegram.api_error": "API调用失败: {error}",
            "telegram.rate_limited": "Telegram API 限流(429)，{seconds}秒后重试（第 {attempt} 次）",
            "telegram.update_missing_id": "Bot {name} 更新缺少有效 update_id，已跳过",
            "telegram.dispatch_failed": "Bot {name} 更新 {update_id} 分发失败（不重发）: {error}",
            "telegram.fetch_updates_failed": "Bot {name} 获取更新失败: {message}",
            "telegram.poll_updates_failed": "Bot {name} 轮询更新失败: {error}",
            "telegram.bot_started_polling": "Bot {name} (bot_id: {bot_id}) 已启动（polling模式）",
            "telegram.adapter_started": "Telegram适配器启动完成，共 {count} 个机器人",
            "telegram.adapter_shutdown": "Telegram适配器已关闭",
        }
        en = {
            "telegram.bot_id_pending": "pending",
            "telegram.old_config_detected": "Old config format detected, please migrate to the new format",
            "telegram.migration_guide": "To migrate: move existing config under Telegram_Adapter.accounts.default",
            "telegram.temp_loaded_old_config": "Temporarily loaded old config as default bot, please migrate ASAP",
            "telegram.no_config_create_default": "No config found, creating default bot config",
            "telegram.save_default_failed": "Failed to save default bot config: {error}",
            "telegram.missing_token": "Bot {name} missing token config, skipped",
            "telegram.accounts_loaded": "Telegram adapter initialized, loaded {count} bot(s)",
            "telegram.register_event_methods_failed": "Failed to register Telegram event methods: {error}",
            "telegram.api_unexpected_format": "API returned unexpected format: {type}",
            "telegram.api_request": "Telegram API request: {url}",
            "telegram.api_response": "Telegram API response: {response}",
            "telegram.api_call_failed": "Telegram API call failed: {error}",
            "telegram.api_error": "API call failed: {error}",
            "telegram.rate_limited": "Telegram API rate limited (429), retrying in {seconds}s (attempt {attempt})",
            "telegram.update_missing_id": "Bot {name} update missing valid update_id, skipped",
            "telegram.dispatch_failed": "Bot {name} update {update_id} dispatch failed (not redelivered): {error}",
            "telegram.fetch_updates_failed": "Bot {name} failed to fetch updates: {message}",
            "telegram.poll_updates_failed": "Bot {name} poll updates failed: {error}",
            "telegram.bot_started_polling": "Bot {name} (bot_id: {bot_id}) started (polling mode)",
            "telegram.adapter_started": "Telegram adapter started, {count} bot(s) total",
            "telegram.adapter_shutdown": "Telegram adapter shut down",
        }
        try:
            i18n.register("zh-CN", zh_CN, domain="telegram")
            i18n.register("en", en, domain="telegram")
        except Exception as e:
            # best-effort：i18n 注册失败不阻断加载，日志消息用 default 兜底文本
            self._get_logger().debug(f"注册日志消息 i18n 失败: {e}")

    def _get_bot_id(self, account_name: str) -> str:
        return self._bot_ids.get(account_name, "")

    def _bot_id_display(self, account_name: str) -> str:
        return self._bot_ids.get(account_name, i18n.t("telegram.bot_id_pending", default="待确认"))

    def _get_config_key(self) -> str:
        return "Telegram_Adapter"

    # 账户加载使用框架默认实现（AccountConfigClass 模板 + 校验），
    # 旧版扁平配置迁移见 _migrate_legacy_config；空 token 账户在 start() 中跳过。

    def _register_event_methods(self):
        try:
            pass
        except Exception as e:
            self.logger.warning(i18n.t("telegram.register_event_methods_failed", error=e, default="注册Telegram事件扩展方法失败: {error}"))

    # ==================== 消息/请求登记表 ====================

    def _register_outbound_message(self, result: dict, send_context: dict):
        """登记出站消息的 message_id → chat_id 映射（供 delete_message 使用）"""
        if not isinstance(result, dict) or result.get("status") != "ok":
            return
        msg_id = str(result.get("message_id", ""))
        chat_id = str(send_context.get("target_id", ""))
        if msg_id and chat_id:
            self._message_targets[msg_id] = chat_id
            while len(self._message_targets) > MESSAGE_TARGETS_MAX:
                self._message_targets.pop(next(iter(self._message_targets)), None)

    def _store_event_msg_id(self, event: dict):
        """登记入站消息的 message_id → chat_id 映射（供 delete_message 使用）"""
        msg_id = str(event.get("message_id", ""))
        if not msg_id:
            return
        chat_id = event.get("group_id") or event.get("channel_id") or event.get("user_id", "")
        if chat_id:
            self._message_targets[msg_id] = str(chat_id)
            while len(self._message_targets) > MESSAGE_TARGETS_MAX:
                self._message_targets.pop(next(iter(self._message_targets)), None)

    def _register_request(self, event: dict, account_name: str):
        """登记请求事件上下文（供 Request DSL 审批使用）"""
        request_id = str(event.get("request_id", ""))
        if not request_id:
            return
        now = time.time()
        for k, c in list(self._pending_requests.items()):
            if now - c.get("ts", 0) > REQUEST_CTX_TTL:
                self._pending_requests.pop(k, None)
        self._pending_requests[request_id] = {
            "chat_id": event.get("telegram_chat_id") or event.get("group_id") or event.get("channel_id", ""),
            "user_id": event.get("user_id", ""),
            "account_name": account_name,
            "ts": now,
        }
        while len(self._pending_requests) > 512:
            self._pending_requests.pop(next(iter(self._pending_requests)), None)

    async def _handle_chat_join_request(
        self, request_id: Optional[str], approve: bool, *, account_id: Optional[str] = None, **kwargs
    ) -> dict:
        """审批加群申请（approveChatJoinRequest / declineChatJoinRequest）"""
        if not request_id:
            return self.make_error(retcode=34001, message="缺少 request_id")
        ctx = self._pending_requests.get(request_id)
        if not ctx:
            return self.make_error(retcode=34001, message=f"请求 {request_id} 不存在或已过期")
        if time.time() - ctx.get("ts", 0) > REQUEST_CTX_TTL:
            self._pending_requests.pop(request_id, None)
            self.logger.warning(f"请求 {request_id} 上下文已过期，视同未留存")
            return self.make_error(retcode=34001, message=f"请求 {request_id} 不存在或已过期")
        chat_id = ctx.get("chat_id", "")
        user_id = ctx.get("user_id", "")
        if not chat_id or not user_id:
            return self.make_error(retcode=34003, message="请求上下文缺少 chat_id/user_id")
        endpoint = "approveChatJoinRequest" if approve else "declineChatJoinRequest"
        result = await self.call_api(
            endpoint, _account_id=account_id or ctx.get("account_name"),
            chat_id=int(chat_id) if str(chat_id).lstrip("-").isdigit() else chat_id,
            user_id=int(user_id) if str(user_id).isdigit() else user_id,
        )
        if result.get("status") == "ok":
            self._pending_requests.pop(request_id, None)
        return result

    async def _ad_delete_message(self, message_id: str, account_id: Optional[str] = None) -> dict:
        """按消息登记表撤回消息（deleteMessage 需要 chat_id + message_id）"""
        chat_id = self._message_targets.get(message_id)
        if not chat_id:
            return self.make_error(retcode=34001, message=f"未找到消息 {message_id} 的目标上下文，无法撤回")
        return await self.call_api(
            "deleteMessage", _account_id=account_id,
            chat_id=int(chat_id) if str(chat_id).lstrip("-").isdigit() else chat_id,
            message_id=int(message_id) if str(message_id).isdigit() else message_id,
        )

    def _format_telegram_response(self, raw_response: dict) -> dict:
        if not isinstance(raw_response, dict):
            return self.make_error(
                retcode=34100,
                message=i18n.t("telegram.api_unexpected_format", type=type(raw_response), default="API 返回了意外格式: {type}"),
                raw=raw_response,
            )

        result = raw_response.get("result")
        is_ok = raw_response.get("ok", False)
        message_id = str(result.get("message_id", "")) if isinstance(result, dict) else ""

        resp = self.make_response(
            status="ok" if is_ok else "failed",
            retcode=0 if is_ok else 34100,
            data=result,
            message_id=message_id,
            message="" if is_ok else raw_response.get("description", "Unknown error"),
            raw=raw_response,
        )
        resp["telegram_raw"] = raw_response
        return resp

    @staticmethod
    def _attachment_name(file_path: str) -> str:
        """从 Bot API file_path 提取文件名"""
        value = str(file_path or "").replace("\\", "/")
        name = value.rsplit("/", 1)[-1]
        return name or "file"

    async def _handle_get_file(
        self, account_name: str, account, params: Dict, echo: Optional[str]
    ) -> dict:
        """标准 get_file：经 getFile 解析 file_path 并返回下载地址或字节

        Bot API 无独立上传端点；下载地址形如
        ``https://api.telegram.org/file/bot<token>/<file_path>``。
        ``type=url`` 返回该地址，``type=data`` 下载字节，``type=path``
        无法提供本地路径（返回 10004）。

        :param account_name: 账户名
        :param account: 账户配置实例（提供 bot token）
        :param params: 动作参数（file_id/type）
        :param echo: 回显字段
        :return: 标准响应（data.url 或 data.data）
        """
        file_id = str(params.get("file_id") or "")
        get_type = str(params.get("type") or "url").lower()
        if not file_id:
            return self._file_action_echo(
                self.make_error(retcode=10003, message="get_file 缺少 file_id"), echo
            )
        if get_type not in ("url", "data", "path"):
            return self._file_action_echo(
                self.make_error(retcode=10004, message=f"不支持的获取方式: {get_type}"),
                echo,
            )
        if get_type == "path":
            return self._file_action_echo(
                self.make_error(
                    retcode=10004,
                    message="Bot API 远程文件不支持本地 path 获取",
                ),
                echo,
            )

        result = await self.call_api(
            "getFile", _account_id=account_name, file_id=file_id
        )
        if result.get("status") != "ok":
            return self._file_action_echo(result, echo)
        data = result.get("data") or {}
        file_path = str(data.get("file_path") or "")
        if not file_path:
            return self._file_action_echo(
                self.make_error(
                    retcode=34100, message="getFile 响应缺少 file_path", raw=result.get("telegram_raw")
                ),
                echo,
            )

        download_url = f"https://api.telegram.org/file/bot{account.token}/{file_path}"
        name = self._attachment_name(file_path)
        if get_type == "url":
            response = self.make_response(
                status="ok",
                retcode=0,
                data={"url": download_url, "name": name, "file_size": data.get("file_size")},
                message_id="",
                message="",
                raw=result.get("telegram_raw"),
            )
            response["telegram_raw"] = result.get("telegram_raw")
            return self._file_action_echo(response, echo)

        try:
            resp = await client.get(download_url)
            body = await resp.read()
        except Exception as e:
            self.logger.error(
                i18n.t("telegram.download_error", error=_mask_bot_token(e, account.token), default="下载 Telegram 文件失败: {error}")
            )
            return self._file_action_echo(
                self.make_error(retcode=33001, message=f"下载文件失败: {_mask_bot_token(e, account.token)}"), echo
            )
        response = self.make_response(
            status="ok",
            retcode=0,
            data={"data": body, "name": name, "file_size": data.get("file_size")},
            message_id="",
            message="",
            raw=result.get("telegram_raw"),
        )
        response["telegram_raw"] = result.get("telegram_raw")
        return self._file_action_echo(response, echo)

    def _file_action_echo(self, response: dict, echo: Optional[str]) -> dict:
        """为文件动作响应补充 echo 字段"""
        if echo:
            response["echo"] = echo
        return response

    def _rate_limit_wait(self, resp, raw_response) -> float:
        """解析 429 响应的退避等待秒数

        优先读响应体 ``parameters.retry_after``（秒），其次读 ``Retry-After``
        响应头（秒）；均缺失或非法时用 ``RATE_LIMIT_DEFAULT_WAIT``，结果钳制到
        ``[0, RATE_LIMIT_MAX_WAIT]``。

        :param resp: HTTP 响应对象（提供 headers）
        :param raw_response: 解析后的响应体（可能非 dict）
        :return: [float] 等待秒数
        """
        wait = None
        if isinstance(raw_response, dict):
            params = raw_response.get("parameters")
            if isinstance(params, dict):
                try:
                    wait = float(params.get("retry_after"))
                except (TypeError, ValueError):
                    wait = None
        if wait is None:
            try:
                wait = float(resp.headers.get("Retry-After"))
            except (TypeError, ValueError, AttributeError):
                wait = None
        if wait is None or wait < 0:
            wait = RATE_LIMIT_DEFAULT_WAIT
        return min(wait, RATE_LIMIT_MAX_WAIT)

    async def call_api(self, endpoint: str, _account_id: str = None, **params):
        """
        调用 Telegram Bot API（标准文件动作前置拦截 + 原始方法透传）

        不支持的标准动作返回 retcode=10002；Bot API 真实失败透传
        retcode=34100（原始响应保留在 telegram_raw）。
        HTTP 429 按 parameters.retry_after / Retry-After 退避重试，最多
        ``RATE_LIMIT_MAX_RETRIES`` 次，单次等待封顶 ``RATE_LIMIT_MAX_WAIT``；
        重试耗尽后按普通失败透传。
        日志与错误信息中的 bot token 一律掩码为 ``***``。

        :param endpoint: Bot API 方法名（如 sendMessage）或标准动作名
        :param _account_id: 账户标识（旧参数名，与 params 内 account_id 双兼容）
        :param params: 方法参数
        :return: 标准响应字典（status / retcode / data / message_id / message）
        :raises ValueError: 无可用账户时由账户解析抛出
        """
        # 标准字段 account_id 与旧名 _account_id 双兼容（ApiDSL.Using 传标准名）
        account_id = params.pop("account_id", None) or _account_id
        account_name, account = self._resolve_account(account_id)
        echo = params.pop("echo", None)
        if endpoint == "get_file":
            return await self._handle_get_file(account_name, account, params, echo)
        if endpoint in UNSUPPORTED_STANDARD_ACTIONS:
            return self.make_error(
                retcode=10002,
                message=f"Telegram 适配器不支持的标准动作: {endpoint}",
            )
        url = f"https://api.telegram.org/bot{account.token}/{endpoint}"

        try:
            for attempt in range(RATE_LIMIT_MAX_RETRIES + 1):
                resp = await client.post(url, json=params)
                raw_response = await resp.json()
                if resp.status == 429 and attempt < RATE_LIMIT_MAX_RETRIES:
                    wait = self._rate_limit_wait(resp, raw_response)
                    self.logger.warning(
                        i18n.t(
                            "telegram.rate_limited", seconds=wait, attempt=attempt + 1,
                            default="Telegram API 限流(429)，{seconds}秒后重试（第 {attempt} 次）",
                        )
                    )
                    await asyncio.sleep(wait)
                    continue
                break

            self.logger.debug(i18n.t("telegram.api_request", url=_mask_bot_token(url, account.token), default="Telegram API请求: {url}"))
            self.logger.debug(i18n.t("telegram.api_response", response=_mask_bot_token(raw_response, account.token), default="Telegram API响应: {response}"))

            if not isinstance(raw_response, dict):
                error_resp = self.make_error(
                    retcode=34100,
                    message=i18n.t("telegram.api_unexpected_format", type=type(raw_response), default="API 返回了意外格式: {type}"),
                    raw=raw_response,
                )
                if echo:
                    error_resp["echo"] = echo
                return error_resp

            response = self._format_telegram_response(raw_response)
            if echo:
                response["echo"] = echo
            return response

        except Exception as e:
            safe_error = _mask_bot_token(e, account.token)
            self.logger.error(i18n.t("telegram.api_call_failed", error=safe_error, default="调用Telegram API失败: {error}"))
            error_resp = self.make_error(
                retcode=33001,
                message=i18n.t("telegram.api_error", error=safe_error, default="API调用失败: {error}"),
                raw=None,
            )
            if echo:
                error_resp["echo"] = echo
            return error_resp

    async def _poll_updates(self, account_name: str):
        """getUpdates 长轮询循环（offset 先推进后分发，不重复投递）

        投递口径（at-most-once）：每批更新到达后先把 offset 推进到批内最大
        ``update_id + 1``，再逐条转换/分发；转换或分发异常仅记录日志，不重试、
        不在后续轮询中重复投递该更新。缺失有效 ``update_id`` 的更新跳过并留痕。

        :param account_name: [str] 账户名。
        :return: [None] 无返回值；``self._running`` 为 False 时退出。
        """
        account = self.accounts.get(account_name)
        converter = self._converters.get(account_name)
        if not account or not converter:
            return

        offset = 0

        while self._running:
            try:
                response = await self.call_api("getUpdates", _account_id=account_name, offset=offset, timeout=POLL_LONG_TIMEOUT)

                if response.get("status") != "ok":
                    self.logger.error(i18n.t("telegram.fetch_updates_failed", name=account_name, message=response.get('message'), default="Bot {name} 获取更新失败: {message}"))
                    await asyncio.sleep(POLL_RETRY_DELAY)
                    continue

                updates = response.get("data")
                if isinstance(updates, list) and updates:
                    valid = []
                    for update in updates:
                        update_id = update.get("update_id") if isinstance(update, dict) else None
                        if not isinstance(update_id, int):
                            self.logger.warning(i18n.t("telegram.update_missing_id", name=account_name, default="Bot {name} 更新缺少有效 update_id，已跳过"))
                            continue
                        valid.append((update_id, update))
                    if valid:
                        # offset 在分发前推进：分发失败的更新不会重复投递
                        offset = max(offset, max(uid for uid, _ in valid) + 1)
                    from ErisPulse.Core import adapter as adapter_mgr
                    for update_id, update in valid:
                        try:
                            onebot_event = converter.convert(update)
                            if onebot_event:
                                if onebot_event.get("type") == "message":
                                    self._store_event_msg_id(onebot_event)
                                elif onebot_event.get("type") == "request":
                                    self._register_request(onebot_event, account_name)
                                onebot_event["self"]["account_id"] = account_name
                                await adapter_mgr.emit(onebot_event)
                        except Exception as e:
                            self.logger.error(i18n.t("telegram.dispatch_failed", name=account_name, update_id=update_id, error=_mask_bot_token(e, account.token), default="Bot {name} 更新 {update_id} 分发失败（不重发）: {error}"))
                await asyncio.sleep(POLL_IDLE_DELAY)
            except asyncio.CancelledError:
                # shutdown 取消轮询任务属正常停止路径
                self.logger.debug(f"Bot {account_name} 轮询任务已取消")
                return
            except Exception as e:
                self.logger.error(i18n.t("telegram.poll_updates_failed", name=account_name, error=_mask_bot_token(e, account.token), default="Bot {name} 轮询更新失败: {error}"))
                await asyncio.sleep(POLL_RETRY_DELAY)

    async def start(self):
        self._running = True

        for account_name, account in self.enabled_accounts.items():
            if not account.token:
                self.logger.warning(i18n.t("telegram.missing_token", name=account_name, default="Bot {name} 缺少token配置，已跳过"))
                continue

            converter = TelegramConverter(account.token)
            self._converters[account_name] = converter

            bot_id = converter.bot_id
            try:
                me = await self.call_api("getMe", _account_id=account_name)
                if me.get("status") == "ok" and isinstance(me.get("data"), dict):
                    me_data = me["data"]
                    bot_id = str(me_data.get("id", "")) or bot_id
                    converter._bot_username = me_data.get("username", "")
            except Exception as e:
                # getMe 失败不阻断启动，bot_id 回退 token 推导值
                self.logger.debug(f"Bot {account_name} getMe 失败，bot_id 回退 token 推导值: {_mask_bot_token(e, account.token)}")

            if bot_id:
                converter.bot_id = bot_id
                self._bot_ids[account_name] = bot_id

            await self.emit_meta("connect", bot_id)
            coro = self._poll_updates(account_name)
            # 生命周期任务使用 spawn_background（owner 归属，shutdown 自动回收）
            self._poll_tasks[account_name] = (
                spawn_background(coro) if spawn_background is not None else asyncio.create_task(coro)
            )
            self.logger.info(
                i18n.t("telegram.bot_started_polling", name=account_name, bot_id=self._bot_id_display(account_name), default="Bot {name} (bot_id: {bot_id}) 已启动（polling模式）")
            )

        self.logger.info(i18n.t("telegram.adapter_started", count=len(self.enabled_accounts), default="Telegram适配器启动完成，共 {count} 个机器人"))

    async def shutdown(self):
        self._running = False

        for task in self._poll_tasks.values():
            if not task.done():
                task.cancel()
        if self._poll_tasks:
            await asyncio.gather(*self._poll_tasks.values(), return_exceptions=True)
        self._poll_tasks.clear()

        for account_name, account in self.enabled_accounts.items():
            try:
                await self.emit_meta("disconnect", self._get_bot_id(account_name))
            except Exception as e:
                # best-effort：disconnect 元事件发射失败不阻断后续资源清理
                self.logger.debug(f"Bot {account_name} 关闭时发射 disconnect 元事件失败: {e}")

        try:
            unregister_platform_event_methods("telegram")
        except Exception as e:
            # best-effort：旧框架无注销 API 或已注销时跳过
            self.logger.debug(f"注销 telegram 平台事件扩展方法失败: {e}")

        self.logger.info(i18n.t("telegram.adapter_shutdown", default="Telegram适配器已关闭"))
