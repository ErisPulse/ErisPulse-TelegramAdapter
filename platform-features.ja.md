[English](platform-features.en.md) | [简体中文](platform-features.md) | [繁體中文](platform-features.zh-TW.md) | [日本語](platform-features.ja.md) | [Русский](platform-features.ru.md)

# Telegram プラットフォーム特性ドキュメント

TelegramAdapter は Telegram Bot API 上に構築され、複数のメッセージタイプとイベント処理に対応します。

---

## ドキュメント情報

- 対応モジュールバージョン: 4.3.5
- メンテナー: ErisPulse
- 最終更新: 2026-12-11

## 基本情報

- プラットフォーム概要：Telegram はクロスプラットフォームのインスタントメッセージングアプリ
- アダプター名：TelegramAdapter
- 対応プロトコル/API バージョン：Telegram Bot API
- セッションタイプマッピング：`private` → 送信時 `user`、`group`/`supergroup` → `group`、`channel` → `channel`

## 標準化アラインメント（4.3.3）

本節は 4.3.3 で完了した標準化アラインメント内容を説明：イベント変更、マルチアカウント規約、エラーコード規範、Send 規範。

### イベント変更

1. **グループ参加申請イベントの標準化**：
   - `detail_type` を `telegram_chat_join_request` から標準 `"group"` に変更、`sub_type="join"`
   - `@request.on_group_request()` がこのイベントを直接ヒット可能に
   - `request_id` 合成ルールは不変：`tjr_{chat_id}_{user_id}_{date}`
   - イベントは `event.approve()` / `event.reject()` で承認可能（`approveChatJoinRequest` / `declineChatJoinRequest` に対応）
2. **イベント `self.account_id` 注入**：全イベントが生成元アカウント名を保持；マルチアカウント下で `event.reply()` は自動的にそのアカウントで送信
3. **unknown イベント**：`self.user_id` に bot_id を充填（メッセージイベントの動作と一致）

リクエストイベントインターフェース規約は SDK 標準に準拠：docs/zh-CN/standards/request-action-spec.md（リクエストと承認アクション規範）。

### アカウントとマルチアカウント

`call_api` はアカウントフィールドの二重互換に対応：標準フィールド `account_id`（ApiDSL.Using はこの名を渡す）/ 旧エイリアス `_account_id`；フレームワーク ApiDSL が新旧アダプターに自動適応。

```python
from ErisPulse import sdk
telegram = sdk.adapter.get("telegram")

await telegram.Api.Using("main").get_self_info()        # 標準方式でアカウント指定
await telegram.Api.get_self_info(account_id="main")     # 標準フィールド account_id を明示的に渡す
```

### エラーコード規範

| retcode | 説明 |
|---------|------|
| 0 | 成功 |
| 33001 | ネットワークエラー（接続失敗、タイムアウトなど） |
| 34100 | プラットフォーム拒否（元レスポンスは `telegram_raw` フィールドに保持） |
| 10004 | 非対応の取得方式（Bot API リモートファイルはローカル `path` を提供しない） |
| 10002 | 非対応アクション（`get_friend_list` / `get_group_list`、Telegram Bot API に対応インターフェースなし；`upload_file` と分割転送アクションも同様、Bot API に独立アップロードエンドポイントなし） |

### Send 規範

- HTML メソッド名は `HTML`、`Html` は予約エイリアス
- `Location` シグネチャに `title` / `content` 任意パラメータを補完
- `AnswerCallback` / `Raw_json` は send_context アカウントを使用：イベント処理チェーン内で送信 DSL を呼ぶと現在のイベント所属アカウントで自動送信

## 標準 Api アクション（Api DSL）

アダプターは OB12 標準アクションを Telegram Bot API にマッピングし data フィールドを標準化：

| OB12 標準アクション | Telegram API | data フィールド |
|--------------|--------------|----------|
| get_self_info | getMe | user_id / user_name / user_displayname |
| get_user_info(user_id) | getChat | user_id / user_name / user_displayname |
| get_group_info(group_id) | getChat | group_id / group_name |
| get_group_member_info(group_id, user_id) | getChatMember | user_id / user_name / telegram_role |
| delete_message(message_id) | deleteMessage | メッセージ登録表から chat_id を自動補完 |
| leave_group(group_id) | leaveChat | - |

拡張アクション：get_group_admin_list(group_id)（管理者リスト）、get_chat_member_count(chat_id)（メンバー数）。

```python
from ErisPulse import sdk
telegram = sdk.adapter.get("telegram")

result = await telegram.Api.get_self_info()
result = await telegram.Api.get_group_info(group_id=-100123)
result = await telegram.Api.get_group_admin_list(-100123)
await telegram.Api.delete_message(message_id=55)   # chat_id 自動補完
result = await telegram.Api.Using("main").get_self_info()
```

> Telegram Bot API に友達リスト/グループリスト取得インターフェースはなく、get_friend_list/get_group_list は明示的に
> retcode=10002（非対応アクション）を返す。`get_file` は `getFile` で `file_path` を解決：`type=url` は
> `https://api.telegram.org/file/bot<token>/<file_path>` を返し、`type=data` はバイトをダウンロード、`type=path` は 10004 を返す。
> `upload_file` と分割転送アクションは引き続き 10002 を返す（Bot API に独立アップロードエンドポイントなし、ファイルは multipart 送信メソッドで転送）、
> フレームワークは 10002 時に `sdk.file` ローカルバックエンドへフォールバック。

---

## リクエスト操作（Request DSL）

グループ参加申請を処理、approveChatJoinRequest / declineChatJoinRequest ベース。4.3.3 以降 `chat_join_request` は標準 `group` リクエストイベント（`sub_type="join"`）にマッピングされ、`@request.on_group_request()` が直接ヒット：

```python
from ErisPulse.Core.Event import request

@request.on_group_request()
async def handle_join_request(event):
    if event.get("platform") != "telegram":
        return
    # event["request_id"] は合成識別子（tjr_{chat_id}_{user_id}_{date}、ルール不変）
    if event.get("sub_type") == "join":
        await event.approve()          # 承認（approveChatJoinRequest）
    # await event.reject()             # 拒否（declineChatJoinRequest）

# 手動呼び出し（先に対応リクエストイベントを受信してコンテキスト登録が必要）
await telegram.Request(event["request_id"]).accept()
await telegram.Request(event["request_id"]).reject()
await telegram.Request(event["request_id"]).Using("main").accept()
```

---
## 対応メッセージ送信タイプ

すべての送信メソッドはチェーン構文で実装、例：
```python
from ErisPulse.Core import adapter
telegram = adapter.get("telegram")

await telegram.Send.To("user", user_id).Text("Hello World!")
```

### 基本送信メソッド

| メソッド | 説明 | パラメータ |
|------|------|------|
| `.Text(text)` | プレーンテキストメッセージ送信 | `text: str` |
| `.Face(emoji)` | 絵文字サイコロ送信 | `emoji: str`（公式のサイコロ絵文字値） |
| `.Markdown(text, content_type)` | Markdown 形式メッセージ送信 | `content_type` デフォルト `"MarkdownV2"` |
| `.HTML(text)` | HTML 形式メッセージ送信（`Html` は予約エイリアス） | `text: str` |
| `.MergeForward(nodes, title)` | まとめ転送メッセージ送信（タイトル + 各項目 blockquote 引用ブロック、4096 で切り捨て） | `nodes: List[Dict]`, `title: str` |
| `.Sticker(file)` | ステッカー送信 | `file: str (file_id/URL) \| bytes` |
| `.Location(lat, lng, title="", content="")` | 位置送信（タイトルと内容任意） | `latitude: float, longitude: float, title: str, content: str` |
| `.Venue(lat, lng, title, addr)` | 地点送信 | タイトルと住所を含む |
| `.Contact(phone, first, last)` | 連絡先送信 | 電話番号と姓名を含む |

### メディア送信メソッド

すべてのメディアメソッドは `bytes`（アップロード）と `str`（file_id / URL）の 2 入力に対応：

| メソッド | 説明 |
|------|------|
| `.Image(file, caption, content_type)` | 画像送信 |
| `.Video(file, caption, content_type)` | 動画送信 |
| `.Voice(file, caption)` | 音声送信 |
| `.Audio(file, caption, content_type)` | オーディオ送信 |
| `.File(file, caption)` | ファイル送信 |
| `.Document(file, caption, content_type)` | File のエイリアス |

### メッセージ管理メソッド

| メソッド | 説明 |
|------|------|
| `.Edit(message_id, text, content_type)` | 既存メッセージ編集 |
| `.Recall(message_id)` | 指定メッセージ削除 |
| `.Forward(from_chat_id, message_id)` | メッセージ転送（送信元保持） |
| `.CopyMessage(from_chat_id, message_id)` | メッセージコピー（送信元なし） |
| `.AnswerCallback(callback_query_id, text, show_alert)` | コールバッククエリ応答（send_context アカウント使用） |

### 生メッセージ送信

- `.Raw_ob12(message: List[Dict])`：OneBot12 標準形式メッセージ送信
- `.Raw_json(json_str: str)`：生 JSON 形式メッセージ送信（send_context アカウント使用）

### チェーン修飾メソッド

| メソッド | 説明 |
|------|------|
| `.At(user_id)` | 指定ユーザーを @（Telegram entities で実装、複数回呼び出し可） |
| `.AtAll()` | @全員（`@All` テキストを送信） |
| `.Reply(message_id)` | 指定メッセージに返信 |
| `.Keyboard(inline_keyboard)` | インラインキーボード設定（`list[list[dict]]`） |
| `.ProtectContent(protect)` | コンテンツ保護（転送と保存を防止） |
| `.Silent(silent)` | サイレント送信（ユーザーに通知しない） |

### 送信例

```python
# 基本テキスト送信
await telegram.Send.To("user", user_id).Text("Hello World!")

# インラインキーボード付きメッセージ
from ErisPulse import sdk
telegram = sdk.adapter.get("telegram")
keyboard = [
    [{"text": "ボタン1", "callback_data": "btn1"}, {"text": "ボタン2", "callback_data": "btn2"}],
    [{"text": "公式サイト", "url": "https://example.com"}],
]
await telegram.Send.To("group", group_id).Keyboard(keyboard).Text("選択してください：")

# メディア送信（URL 方式）
await telegram.Send.To("group", group_id).Image("https://example.com/image.jpg", caption="画像")

# @ユーザー
await telegram.Send.To("group", group_id).At("6117725680").Text("こんにちは！")

# 返信 + コンテンツ保護
await telegram.Send.To("group", group_id).Reply("12345").ProtectContent().Text("機密メッセージ")

# サイレント送信
await telegram.Send.To("group", group_id).Silent().Text("サイレント通知")

# HTML 形式メッセージ（Html は旧名エイリアス）
await telegram.Send.To("user", user_id).HTML("<b>太字</b> <i>斜体</i>")

# 位置送信（タイトル付き）
await telegram.Send.To("user", user_id).Location(39.9042, 116.4074, title="天安門", content="北京市中心")

# コールバッククエリ応答
await telegram.Send.AnswerCallback(callback_query_id, text="処理済み", show_alert=False)

# OneBot12 組み合わせメッセージ
ob12_message = [
    {"type": "text", "data": {"text": "複雑メッセージ："}},
    {"type": "mention", "data": {"user_id": "6117725680", "user_name": "ユーザー名"}},
    {"type": "reply", "data": {"message_id": "12345"}},
    {"type": "image", "data": {"file": "https://http.cat/200"}}
]
await telegram.Send.To("group", group_id).Raw_ob12(ob12_message)

# ステッカー送信
await telegram.Send.To("user", user_id).Sticker("CAACAgIAAxkBAA...")  # file_id
```

## プラットフォーム固有イベントタイプ

Telegram のイベント変換は OneBot12 標準に準拠し、`telegram_` 接頭辞でプラットフォーム拡張を提供。

### メッセージイベント detail_type マッピング

| Telegram chat.type | OneBot12 detail_type | 送信ターゲットタイプ |
|---|---|---|
| `private` | `private` | `user` |
| `group` | `group` | `group` |
| `supergroup` | `group` | `group` |
| `channel` | `channel` | `channel` |

### 固有イベントタイプ

| detail_type | 説明 |
|---|---|
| `telegram_callback_query` | コールバッククエリ（インラインキーボードボタンクリック） |
| `telegram_inline_query` | インラインクエリ |
| `telegram_chosen_inline_result` | 選択されたインライン結果 |
| `telegram_poll` | 投票イベント |
| `telegram_poll_answer` | 投票回答 |
| `telegram_my_chat_member` | Bot 自身メンバーステータス変更 |
| `telegram_chat_member` | チャットメンバー変更 |
| `telegram_shipping_query` | 配送クエリ |
| `telegram_pre_checkout_query` | 決済前クエリ |

> チャット参加リクエスト（chat_join_request）は `group` リクエストイベント（`sub_type="join"`）に標準化済み、
> detail_type として `telegram_chat_join_request` は使用しない；関連プラットフォームフィールド
> （`telegram_chat_join_request_id`、`telegram_chat` など）は引き続き保持。

### 標準メッセージセグメントタイプ

変換後のセグメントは OneBot12 標準形式を使用：

| セグメントタイプ | 説明 | data フィールド |
|---|---|---|
| `text` | プレーンテキスト（@ユーザー名を含まない） | `text` |
| `mention` | @ユーザー（標準 OB12） | `user_id`, `user_name` |
| `reply` | 返信参照 | `message_id`, `user_id` |
| `image` | 画像 | `file_id`, `url` |
| `video` | 動画 | `file_id`, `url`, `duration`, `width`, `height` |
| `voice` | 音声 | `file_id`, `url`, `duration` |
| `audio` | オーディオ | `file_id`, `url`, `duration`, `title`, `performer` |
| `file` | ファイル | `file_id`, `url`, `file_name`, `file_size`, `mime_type` |
| `location` | 位置 | `latitude`, `longitude`, 任意 `title`, `address` |

### プラットフォーム拡張セグメント

`telegram_` 接頭辞で識別する拡張セグメント：

| セグメントタイプ | 説明 | data フィールド |
|---|---|---|
| `telegram_sticker` | ステッカー | `file_id`, `emoji`, `sticker_type`, `url` |
| `telegram_animation` | GIF アニメーション | `file_id`, `url`, `duration`, `caption` |
| `telegram_contact` | 連絡先 | `phone_number`, `first_name`, `last_name`, `user_id` |
| `telegram_inline_keyboard` | インラインキーボード | `inline_keyboard` |

### イベント例

#### グループメッセージ（@メンション含む）
```python
{
  "type": "message",
  "detail_type": "group",
  "platform": "telegram",
  "user_id": "6117725680",
  "user_nickname": "WSu2059",
  "group_id": "-1002850921906",
  "message_id": "172",
  "message": [
    {"type": "text", "data": {"text": "/it.echo "}},
    {"type": "mention", "data": {"user_id": "", "user_name": "@nm123_91178"}}
  ],
  "alt_message": "/it.echo @nm123_91178",
  "self": {
    "platform": "telegram",
    "user_id": "6117725680",
    "account_id": "default"
  },
  "telegram_chat": {
    "id": -1002850921906,
    "title": "ErisPulse",
    "username": "erispulse",
    "type": "supergroup"
  }
}
```

#### グループ参加申請イベント（標準化後）
```python
{
  "type": "request",
  "detail_type": "group",
  "sub_type": "join",
  "platform": "telegram",
  "user_id": "6117725680",
  "user_nickname": "申請者ニックネーム",
  "request_id": "tjr_-1002850921906_6117725680_1731212345",
  "group_id": "-1002850921906",
  "comment": "招待リンク名",
  "self": {
    "platform": "telegram",
    "user_id": "6117725680",
    "account_id": "default"
  },
  "telegram_chat_join_request_id": "",
  "telegram_chat": {
    "id": -1002850921906,
    "title": "ErisPulse",
    "type": "supergroup"
  }
}
```

#### コールバッククエリイベント
```python
{
  "type": "notice",
  "detail_type": "telegram_callback_query",
  "user_id": "123456",
  "user_nickname": "YingXinche",
  "telegram_callback_id": "cb_123",
  "telegram_callback_data": "callback_data",
  "message_id": "msg_456"
}
```

#### インラインクエリイベント
```python
{
  "type": "request",
  "detail_type": "telegram_inline_query",
  "user_id": "789012",
  "user_nickname": "YingXinche",
  "telegram_query_id": "iq_789",
  "telegram_query_text": "search_text",
  "telegram_query_offset": "0"
}
```

#### インラインキーボード付きメッセージ
```python
{
  "type": "message",
  "detail_type": "group",
  "message": [
    {"type": "text", "data": {"text": "選択してください："}},
    {
      "type": "telegram_inline_keyboard",
      "data": {
        "inline_keyboard": [
          [{"text": "ボタン1", "callback_data": "btn1"}],
          [{"text": "開く", "url": "https://example.com"}]
        ]
      }
    }
  ]
}
```

## Event Mixin 拡張メソッド

アダプターは以下のプラットフォーム固有メソッドを登録、`platform == "telegram"` 時のみ利用可能：

### メッセージ関連

| メソッド | 戻り値型 | 説明 |
|------|----------|------|
| `is_bot_message()` | `bool` | メッセージがボット由来か判定 |
| `is_edited_message()` | `bool` | 編集済みメッセージか判定 |
| `is_topic_message()` | `bool` | トピック/Topic メッセージか判定 |
| `get_update_id()` | `int` | Telegram update ID 取得 |
| `get_chat_title()` | `str` | チャットタイトル取得 |
| `get_chat_username()` | `str` | チャットユーザー名取得 |
| `get_forward_from()` | `dict` | 転送元情報取得 |
| `get_topic_id()` | `str` | トピック ID 取得 |

### コールバッククエリ関連

| メソッド | 戻り値型 | 説明 |
|------|----------|------|
| `get_callback_data()` | `str` | コールバッククエリの callback_data 取得 |
| `get_callback_id()` | `str` | コールバッククエリ ID 取得（応答用） |

### セグメントデータ抽出

| メソッド | 戻り値型 | 説明 |
|------|----------|------|
| `get_inline_keyboard()` | `list` | メッセージ内インラインキーボード取得 |
| `get_sticker_info()` | `dict` | ステッカー情報取得 |
| `get_contact_info()` | `dict` | 連絡先情報取得 |
| `get_location()` | `dict` | 位置情報取得 |

### 使用例

```python
from ErisPulse.Core.Event import message, notice

@message.on_message()
async def handle_message(event):
    if event.get("platform") != "telegram":
        return

    # メッセージ属性
    if event.is_bot_message():
        return  # ボットメッセージを無視

    if event.is_edited_message():
        print("これは編集済みメッセージです")

    # チャット情報
    title = event.get_chat_title()
    username = event.get_chat_username()

    # 転送元
    forward = event.get_forward_from()

    # セグメントデータ
    sticker = event.get_sticker_info()
    contact = event.get_contact_info()
    location = event.get_location()
    keyboard = event.get_inline_keyboard()

    # トピック
    if event.is_topic_message():
        topic_id = event.get_topic_id()

@notice.on_notice()
async def handle_notice(event):
    if event.get("platform") != "telegram":
        return

    if event.get("detail_type") == "telegram_callback_query":
        callback_data = event.get_callback_data()
        callback_id = event.get_callback_id()

        # コールバッククエリ応答
        telegram = sdk.adapter.get("telegram")
        await telegram.Send.AnswerCallback(callback_id, text="クリック済み")

        # 返信（マルチアカウント下でイベント所属アカウントが自動受理）
        await event.reply(f"クリックしました：{callback_data}")
```

## 拡張フィールド説明

- すべての固有フィールドは `telegram_` 接頭辞で識別
- 生データは `telegram_raw` フィールドに保持
- 元イベントタイプは `telegram_raw_type` フィールドに保持
- イベント `self.account_id` はイベント生成元アカウント名（マルチアカウント下で `event.reply()` はそのアカウントが自動受理）
- チャンネルメッセージは `detail_type="channel"` を使用
- プライベートメッセージは `detail_type="private"` を使用（送信時 `user` に変換）
- トピックメッセージは `thread_id` フィールドを含む
- `@` メンションは標準 `mention` セグメントタイプ（`type: "mention"`）を使用、テキストに @ユーザー名を含まない

## 設定オプション

Telegram アダプターはマルチアカウント設定に対応：

### 設定例
```toml
[Telegram_Adapter.accounts.default]
token = "YOUR_BOT_TOKEN"
enabled = true

[Telegram_Adapter.accounts.bot2]
token = "ANOTHER_BOT_TOKEN"
enabled = true
```

### 動作モード

Telegram アダプターは **Polling（ポーリング）**モードのみ対応、Webhook モードは削除済み。

### プロキシ設定

プロキシ経由で Telegram API に接続する場合はシステムレベルプロキシを使用（環境変数 `ALL_PROXY` / `HTTPS_PROXY`）。

### 旧設定移行

旧 single-token 設定は自動互換：
```toml
# 旧形式（引き続き使用可能だが移行推奨）
[Telegram_Adapter]
token = "YOUR_BOT_TOKEN"
```

新形式への移行を推奨：
```toml
[Telegram_Adapter.accounts.default]
token = "YOUR_BOT_TOKEN"
enabled = true
```
