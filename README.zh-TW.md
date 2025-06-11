[English](README.md) | [簡體中文](README.zh-CN.md) | [繁體中文](README.zh-TW.md) | [日本語](README.ja.md) | [Русский](README.ru.md)

<div align="center">

<img src="https://raw.githubusercontent.com/ErisPulse/ErisPulse/main/.github/assets/ErisPulseLogo.png" width="180" alt="ErisPulse-TelegramAdapter" />

# ErisPulse-TelegramAdapter

**ErisPulse Telegram 適配器 — Bot API，多帳戶 + 富媒體**

<p>
  <a href="https://github.com/ErisPulse/ErisPulse/blob/main/LICENSE"><img src="https://img.shields.io/badge/License-MIT-blue?style=for-the-badge" alt="License"></a>
  <img src="https://raw.githubusercontent.com/ErisPulse/.github/main/assets/badges/adapter.svg" alt="ErisPulse">
</p>

</div>

---


基於 [ErisPulse](https://github.com/ErisPulse/ErisPulse/) 框架的 Telegram Bot API 適配器，支持多帳號、多種訊息類型收發和平台特有事件處理。

## 安裝

```bash
epsdk install TelegramAdapter
```

## 配置

在 `config/config.toml` 中添加：

```toml
[Telegram_Adapter.accounts.default]
token = "YOUR_BOT_TOKEN"
enabled = true

# 多账号示例
[Telegram_Adapter.accounts.bot2]
token = "ANOTHER_BOT_TOKEN"
enabled = true
```

### 配置欄位

| 欄位 | 類型 | 必填 | 說明 |
|------|------|------|------|
| `token` | string | 是 | Telegram Bot Token |
| `bot_id` | string | 否 | 自動從 Token 提取，無需手動填寫 |
| `enabled` | bool | 否 | 是否啟用（預設 true） |

### 舊版配置相容

舊版單 token 格式仍可使用：

```toml
[Telegram_Adapter]
token = "YOUR_BOT_TOKEN"
```

建議遷移到新格式以支持多帳號。

### 代理

如需通過代理連線 Telegram API，請設置系統級代理環境變量（如 `ALL_PROXY`、`HTTPS_PROXY`）。

## 快速開始

```python
from ErisPulse import sdk
from ErisPulse.Core.Event import command, message

@command("hello")
async def hello_handler(event):
    await event.reply("Hello from Telegram!")

async def main():
    await sdk.run(keep_running=True)

if __name__ == "__main__":
    import asyncio
    asyncio.run(main())
```

## 訊息發送

所有發送方法通過鏈式 DSL 調用：

```python
telegram = sdk.adapter.get("telegram")

# 文本消息
await telegram.Send.To("user", "123456789").Text("Hello World!")

# Markdown / HTML 格式
await telegram.Send.To("group", "-1001234567890").Markdown("*粗体*")
await telegram.Send.To("user", "123456789").Html("<b>粗体</b>")

# 媒体消息（支持 URL、file_id、bytes）
await telegram.Send.To("user", "123456789").Image("https://example.com/photo.jpg")
await telegram.Send.To("user", "123456789").Image(image_bytes, caption="图片说明")

# 贴纸
await telegram.Send.To("user", "123456789").Sticker("CAACAgIAAxkBAA...")

# 位置
await telegram.Send.To("user", "123456789").Location(39.9042, 116.4074)
```

### 鏈式修飾

```python
# @用户（通过 Telegram entities 实现）
await telegram.Send.To("group", "-1001234567890").At("6117725680").Text("你好！")

# 回复消息
await telegram.Send.To("group", "-1001234567890").Reply("12345").Text("回复内容")

# 内联键盘
keyboard = [[{"text": "按钮1", "callback_data": "btn1"}]]
await telegram.Send.To("group", "-1001234567890").Keyboard(keyboard).Text("请选择：")

# 保护内容 + 静默发送
await telegram.Send.To("group", "-1001234567890").ProtectContent().Silent().Text("机密消息")
```

### 訊息操作

```python
# 编辑消息
await telegram.Send.To("user", "123456789").Edit(123, "新内容")

# 撤回消息
await telegram.Send.To("user", "123456789").Recall(123)

# 转发消息
await telegram.Send.To("user", "123456789").Forward(from_chat_id="-1001234567890", message_id=456)

# 复制消息（不带来源）
await telegram.Send.To("user", "123456789").CopyMessage(from_chat_id="-1001234567890", message_id=456)

# 应答回调查询
await telegram.Send.AnswerCallback("callback_query_id", text="已处理")
```

## 事件類型

Telegram 事件轉換遵循 OneBot12 標準，平台擴展使用 `telegram_` 前綴。

### 訊息事件

| Telegram 類型 | OB12 detail_type | 說明 |
|---|---|---|
| `message` / `edited_message` | `private` / `group` / `channel` | 私聊/群聊/頻道訊息 |
| `channel_post` / `edited_channel_post` | `channel` | 頻道訊息 |

### 通知事件

| detail_type | 說明 |
|---|---|
| `telegram_callback_query` | 回調查詢（按鈕點擊） |
| `telegram_poll` | 投票事件 |
| `telegram_poll_answer` | 投票答案 |
| `telegram_my_chat_member` | Bot 自身成員狀態變更 |
| `telegram_chat_member` | 聊天成員變更 |

### 請求事件

| detail_type | 說明 |
|---|---|
| `telegram_inline_query` | 內聯查詢 |
| `telegram_chat_join_request` | 加入聊天請求 |
| `telegram_shipping_query` | 運費查詢 |
| `telegram_pre_checkout_query` | 預付款查詢 |

### 訊息段類型

| 類型 | 說明 |
|---|---|
| `text` | 純文字 |
| `mention` | @用戶（`user_id`, `user_name`） |
| `reply` | 回覆引用 |
| `image` | 圖片 |
| `video` | 視頻 |
| `voice` | 語音 |
| `audio` | 音頻 |
| `file` | 文件 |
| `location` | 位置 |
| `telegram_sticker` | 貼紙（擴展） |
| `telegram_animation` | GIF 動畫（擴展） |
| `telegram_contact` | 聯繫人（擴展） |
| `telegram_inline_keyboard` | 內聯鍵盤（擴展） |

## Event Mixin 方法

適配器註冊了以下平台專有方法（`platform == "telegram"` 時可用）：

```python
from ErisPulse.Core.Event import message

@message.on_message()
async def handle(event):
    if event.get("platform") != "telegram":
        return

    # 消息属性
    event.is_bot_message()        # 是否来自机器人
    event.is_edited_message()     # 是否编辑过的消息
    event.is_topic_message()      # 是否话题消息

    # 聊天信息
    event.get_chat_title()        # 聊天标题
    event.get_chat_username()     # 聊天用户名
    event.get_forward_from()      # 转发来源
    event.get_topic_id()          # 话题 ID

    # 回调查询
    event.get_callback_data()     # callback_data
    event.get_callback_id()       # callback_query_id

    # 消息段数据
    event.get_sticker_info()      # 贴纸信息
    event.get_contact_info()      # 联系人信息
    event.get_location()          # 位置信息
    event.get_inline_keyboard()   # 内联键盘
```

## 運行模式

僅支持 **Polling（長輪詢）** 模式。每個帳號獨立輪詢，支持多 Bot 並行運行。

## 注意事項

- 媒體內容支持 URL、file_id、bytes 三種輸入方式
- HTML 格式訊息會自動清洗不支持的標籤
- 所有發送方法返回 `asyncio.Task` 對象，可選擇是否 `await`
- 會話類型映射：`private` → 發送時用 `user`，`group`/`supergroup` → `group`，`channel` → `channel`

## 參考連結

- [ErisPulse 主庫](https://github.com/ErisPulse/ErisPulse/)
- [Telegram Bot API 官方文件](https://core.telegram.org/bots/api)
