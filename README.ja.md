[English](README.md) | [简体中文](README.zh-CN.md) | [繁體中文](README.zh-TW.md) | [日本語](README.ja.md) | [Русский](README.ru.md)

<div align="center">

<img src="https://raw.githubusercontent.com/ErisPulse/ErisPulse/main/.github/assets/ErisPulseLogo.png" width="180" alt="ErisPulse-TelegramAdapter" />

# ErisPulse-TelegramAdapter

**ErisPulse Telegram アダプター — Bot API、マルチアカウント & リッチメディア**

<p>
  <a href="https://github.com/ErisPulse/ErisPulse/blob/main/LICENSE"><img src="https://img.shields.io/badge/License-MIT-blue?style=for-the-badge" alt="License"></a>
  <img src="https://raw.githubusercontent.com/ErisPulse/.github/main/assets/badges/adapter.svg" alt="ErisPulse">
</p>

</div>

---

[ErisPulse](https://github.com/ErisPulse/ErisPulse/) フレームワーク用 Telegram Bot API アダプター。マルチアカウント、送受信の複数メッセージタイプ、プラットフォーム固有イベント処理に対応。

## インストール

```bash
epsdk install TelegramAdapter
```

## 設定

`config/config.toml` に追加：

```toml
[Telegram_Adapter.accounts.default]
token = "YOUR_BOT_TOKEN"
enabled = true

# マルチアカウント例
[Telegram_Adapter.accounts.bot2]
token = "ANOTHER_BOT_TOKEN"
enabled = true
```

### 設定フィールド

| フィールド | 型 | 必須 | 説明 |
|-------|------|----------|-------------|
| `token` | string | はい | Telegram Bot Token |
| `bot_id` | string | いいえ | Token から自動抽出；手動入力不要 |
| `enabled` | bool | いいえ | 有効にするか（デフォルト true） |

### 旧設定互換

旧 single-token 形式も引き続き対応：

```toml
[Telegram_Adapter]
token = "YOUR_BOT_TOKEN"
```

マルチアカウント対応のため新形式への移行を推奨。

### プロキシ

プロキシ経由で Telegram API に接続する必要がある場合は、システムレベルのプロキシ環境変数（`ALL_PROXY`、`HTTPS_PROXY` など）を設定してください。

## クイックスタート

```python
from ErisPulse import sdk
from ErisPulse.Core.Event import command, message

@command("hello")
async def hello_handler(event):
    await event.reply("Telegram からこんにちは！")

async def main():
    await sdk.run(keep_running=True)

if __name__ == "__main__":
    import asyncio
    asyncio.run(main())
```

## メッセージ送信

すべての送信メソッドはチェーン DSL で呼び出します：

```python
telegram = sdk.adapter.get("telegram")

# テキストメッセージ
await telegram.Send.To("user", "123456789").Text("Hello World!")

# Markdown / HTML 形式
await telegram.Send.To("group", "-1001234567890").Markdown("*bold*")
await telegram.Send.To("user", "123456789").Html("<b>bold</b>")

# メディアメッセージ（URL・file_id・bytes 対応）
await telegram.Send.To("user", "123456789").Image("https://example.com/photo.jpg")
await telegram.Send.To("user", "123456789").Image(image_bytes, caption="画像キャプション")

# ステッカー
await telegram.Send.To("user", "123456789").Sticker("CAACAgIAAxkBAA...")

# 位置
await telegram.Send.To("user", "123456789").Location(39.9042, 116.4074)
```

### チェーン修飾

```python
# @ユーザー（Telegram entities で実装）
await telegram.Send.To("group", "-1001234567890").At("6117725680").Text("Hello!")

# メッセージに返信
await telegram.Send.To("group", "-1001234567890").Reply("12345").Text("返信内容")

# インラインキーボード
keyboard = [[{"text": "ボタン 1", "callback_data": "btn1"}]]
await telegram.Send.To("group", "-1001234567890").Keyboard(keyboard).Text("選択してください:")

# コンテンツ保護 + サイレント送信
await telegram.Send.To("group", "-1001234567890").ProtectContent().Silent().Text("機密メッセージ")
```

### メッセージ操作

```python
# メッセージ編集
await telegram.Send.To("user", "123456789").Edit(123, "新しい内容")

# メッセージ撤回
await telegram.Send.To("user", "123456789").Recall(123)

# メッセージ転送
await telegram.Send.To("user", "123456789").Forward(from_chat_id="-1001234567890", message_id=456)

# メッセージコピー（送信元なし）
await telegram.Send.To("user", "123456789").CopyMessage(from_chat_id="-1001234567890", message_id=456)

# コールバッククエリに応答
await telegram.Send.AnswerCallback("callback_query_id", text="処理済み")
```

## イベントタイプ

Telegram のイベント変換は OneBot12 標準に準拠し、プラットフォーム拡張は `telegram_` 接頭辞を使用。

### メッセージイベント

| Telegram タイプ | OB12 detail_type | 説明 |
|---------------|------------------|-------------|
| `message` / `edited_message` | `private` / `group` / `channel` | プライベート / グループ / チャンネルメッセージ |
| `channel_post` / `edited_channel_post` | `channel` | チャンネルメッセージ |

### 通知イベント

| detail_type | 説明 |
|-------------|-------------|
| `telegram_callback_query` | コールバッククエリ（ボタンクリック） |
| `telegram_poll` | 投票イベント |
| `telegram_poll_answer` | 投票回答 |
| `telegram_my_chat_member` | ボット自身のメンバーステータス変更 |
| `telegram_chat_member` | チャットメンバー変更 |

### リクエストイベント

| detail_type | 説明 |
|-------------|-------------|
| `telegram_inline_query` | インラインクエリ |
| `telegram_chat_join_request` | チャット参加リクエスト |
| `telegram_shipping_query` | 配送クエリ |
| `telegram_pre_checkout_query` | 決済前クエリ |

### メッセージセグメントタイプ

| タイプ | 説明 |
|------|-------------|
| `text` | プレーンテキスト |
| `mention` | @ユーザー（`user_id`, `user_name`） |
| `reply` | 返信参照 |
| `image` | 画像 |
| `video` | 動画 |
| `voice` | 音声 |
| `audio` | オーディオ |
| `file` | ファイル |
| `location` | 位置 |
| `telegram_sticker` | ステッカー（拡張） |
| `telegram_animation` | GIF アニメーション（拡張） |
| `telegram_contact` | 連絡先（拡張） |
| `telegram_inline_keyboard` | インラインキーボード（拡張） |

## Event Mixin メソッド

アダプターは以下のプラットフォーム固有メソッドを登録（`platform == "telegram"` 時に利用可能）：

```python
from ErisPulse.Core.Event import message

@message.on_message()
async def handle(event):
    if event.get("platform") != "telegram":
        return

    # メッセージ属性
    event.is_bot_message()        # ボット由来か
    event.is_edited_message()     # 編集済みメッセージか
    event.is_topic_message()      # トピックメッセージか

    # チャット情報
    event.get_chat_title()        # チャットタイトル
    event.get_chat_username()     # チャットユーザー名
    event.get_forward_from()      # 転送元
    event.get_topic_id()          # トピック ID

    # コールバッククエリ
    event.get_callback_data()     # callback_data
    event.get_callback_id()       # callback_query_id

    # メッセージセグメントデータ
    event.get_sticker_info()      # ステッカー情報
    event.get_contact_info()      # 連絡先情報
    event.get_location()          # 位置情報
    event.get_inline_keyboard()   # インラインキーボード
```

## 動作モード

**Polling（ロングポーリング）**モードのみ対応。各アカウントは独立してポーリングし、複数 Bot の並行動作に対応。

## 注意事項

- メディア内容は URL・file_id・bytes の 3 入力方式に対応
- HTML 形式メッセージは非対応タグを自動サニタイズ
- すべての送信メソッドは `asyncio.Task` オブジェクトを返す；await は任意
- セッションタイプマッピング：`private` → 送信時 `user`、`group`/`supergroup` → `group`、`channel` → `channel`

## 参考リンク

- [ErisPulse メインリポジトリ](https://github.com/ErisPulse/ErisPulse/)
- [Telegram Bot API 公式ドキュメント](https://core.telegram.org/bots/api)
