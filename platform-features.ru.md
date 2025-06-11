[English](platform-features.en.md) | [简体中文](platform-features.md) | [繁體中文](platform-features.zh-TW.md) | [日本語](platform-features.ja.md) | [Русский](platform-features.ru.md)

# Возможности платформы Telegram

TelegramAdapter построен на Telegram Bot API, поддерживает различные типы сообщений и обработку событий.

---

## Информация о документе

- Версия модуля: 4.3.5
- Сопровождающий: ErisPulse
- Обновлено: 2026-12-11

## Общие сведения

- Платформа: Telegram — кроссплатформенное приложение мгновенных сообщений
- Имя адаптера: TelegramAdapter
- Поддерживаемая версия протокола/API: Telegram Bot API
- Сопоставление типов сессий: `private` → при отправке `user`, `group`/`supergroup` → `group`, `channel` → `channel`

## Выравнивание по стандарту (4.3.3)

Этот раздел описывает выравнивание по стандарту, завершённое в 4.3.3: изменения событий, соглашения мультиаккаунта, спецификация кодов ошибок и спецификация Send.

### Изменения событий

1. **Стандартизация события заявки на вступление в группу**:
   - `detail_type` изменён с `telegram_chat_join_request` на стандартный `"group"`, `sub_type="join"`
   - `@request.on_group_request()` теперь напрямую перехватывает это событие
   - Правило синтеза `request_id` неизменно: `tjr_{chat_id}_{user_id}_{date}`
   - Событие можно одобрить через `event.approve()` / `event.reject()` (соответствует `approveChatJoinRequest` / `declineChatJoinRequest`)
2. **Внедрение `self.account_id` в события**: все события несут имя породившего их аккаунта; в мультиаккаунтном режиме `event.reply()` автоматически отправляет через этот аккаунт
3. **События unknown**: `self.user_id` заполняется bot_id (согласованно с поведением событий сообщений)

Соглашения интерфейса событий запросов следуют стандарту SDK: docs/zh-CN/standards/request-action-spec.md (спецификация действий запросов и одобрения).

### Аккаунты и мультиаккаунт

`call_api` поддерживает двойную совместимость полей аккаунта: стандартное поле `account_id` (ApiDSL.Using передаёт это имя) / старый псевдоним `_account_id`; ApiDSL фреймворка автоматически адаптируется к старым и новым адаптерам.

```python
from ErisPulse import sdk
telegram = sdk.adapter.get("telegram")

await telegram.Api.Using("main").get_self_info()        # Указание аккаунта стандартным способом
await telegram.Api.get_self_info(account_id="main")     # Явная передача стандартного поля account_id
```

### Спецификация кодов ошибок

| retcode | Описание |
|---------|------|
| 0 | Успех |
| 33001 | Сетевая ошибка (сбой соединения, таймаут и т.п.) |
| 34100 | Отказ платформы (исходный ответ сохраняется в поле `telegram_raw`) |
| 10004 | Неподдерживаемый способ получения (удалённые файлы Bot API не предоставляют локальный `path`) |
| 10002 | Неподдерживаемое действие (`get_friend_list` / `get_group_list`, нет соответствующего эндпоинта Telegram Bot API; также `upload_file` и действия фрагментированной передачи, у Bot API нет отдельного эндпоинта загрузки) |

### Спецификация Send

- Имя HTML-метода — `HTML`; `Html` — зарезервированный псевдоним
- Сигнатура `Location` дополнена необязательными параметрами `title` / `content`
- `AnswerCallback` / `Raw_json` используют аккаунт send_context: при вызове DSL отправки в цепочке обработки событий автоматически используется аккаунт текущего события

## Стандартные Api-действия (Api DSL)

Адаптер сопоставляет стандартные действия OB12 с Telegram Bot API и стандартизует поля data:

| Стандартное действие OB12 | Telegram API | Поля data |
|--------------|--------------|----------|
| get_self_info | getMe | user_id / user_name / user_displayname |
| get_user_info(user_id) | getChat | user_id / user_name / user_displayname |
| get_group_info(group_id) | getChat | group_id / group_name |
| get_group_member_info(group_id, user_id) | getChatMember | user_id / user_name / telegram_role |
| delete_message(message_id) | deleteMessage | chat_id автоматически дополняется из реестра сообщений |
| leave_group(group_id) | leaveChat | - |

Расширенные действия: get_group_admin_list(group_id) (список админов), get_chat_member_count(chat_id) (число участников).

```python
from ErisPulse import sdk
telegram = sdk.adapter.get("telegram")

result = await telegram.Api.get_self_info()
result = await telegram.Api.get_group_info(group_id=-100123)
result = await telegram.Api.get_group_admin_list(-100123)
await telegram.Api.delete_message(message_id=55)   # автодополнение chat_id
result = await telegram.Api.Using("main").get_self_info()
```

> В Telegram Bot API нет эндпоинтов списка друзей/групп; get_friend_list/get_group_list явно возвращают
> retcode=10002 (неподдерживаемое действие). `get_file` разрешает `file_path` через `getFile`: `type=url` возвращает
> `https://api.telegram.org/file/bot<token>/<file_path>`, `type=data` скачивает байты, `type=path` возвращает 10004.
> `upload_file` и действия фрагментированной передачи по-прежнему возвращают 10002 (у Bot API нет отдельного эндпоинта загрузки; файлы передаются через multipart-методы отправки),
> и фреймворк при 10002 откатывается к локальному бэкенду `sdk.file`.

---

## Операции запросов (Request DSL)

Обрабатывает заявки на вступление в группу на основе approveChatJoinRequest / declineChatJoinRequest. С 4.3.3 `chat_join_request` сопоставляется со стандартным событием запроса `group` (`sub_type="join"`), и `@request.on_group_request()` теперь перехватывает напрямую:

```python
from ErisPulse.Core.Event import request

@request.on_group_request()
async def handle_join_request(event):
    if event.get("platform") != "telegram":
        return
    # event["request_id"] — синтезированный идентификатор (tjr_{chat_id}_{user_id}_{date}, правило неизменно)
    if event.get("sub_type") == "join":
        await event.approve()          # Одобрить (approveChatJoinRequest)
    # await event.reject()             # Отклонить (declineChatJoinRequest)

# Ручной вызов (сначала нужно получить соответствующее событие запроса для регистрации контекста)
await telegram.Request(event["request_id"]).accept()
await telegram.Request(event["request_id"]).reject()
await telegram.Request(event["request_id"]).Using("main").accept()
```

---
## Поддерживаемые типы отправки сообщений

Все методы отправки используют цепочечный синтаксис, например:
```python
from ErisPulse.Core import adapter
telegram = adapter.get("telegram")

await telegram.Send.To("user", user_id).Text("Hello World!")
```

### Базовые методы отправки

| Метод | Описание | Параметры |
|------|------|------|
| `.Text(text)` | Отправить текстовое сообщение | `text: str` |
| `.Face(emoji)` | Отправить эмодзи-кубик | `emoji: str` (одно из официальных значений эмодзи-кубика) |
| `.Markdown(text, content_type)` | Отправить сообщение формата Markdown | `content_type` по умолчанию `"MarkdownV2"` |
| `.HTML(text)` | Отправить сообщение формата HTML (`Html` — зарезервированный псевдоним) | `text: str` |
| `.MergeForward(nodes, title)` | Отправить сообщение сводной пересылки (заголовок + blockquote на каждый элемент, обрезка на 4096) | `nodes: List[Dict]`, `title: str` |
| `.Sticker(file)` | Отправить стикер | `file: str (file_id/URL) \| bytes` |
| `.Location(lat, lng, title="", content="")` | Отправить местоположение (необязательные заголовок и содержимое) | `latitude: float, longitude: float, title: str, content: str` |
| `.Venue(lat, lng, title, addr)` | Отправить место | Включает заголовок и адрес |
| `.Contact(phone, first, last)` | Отправить контакт | Включает номер телефона и имя |

### Методы отправки медиа

Все медиа-методы поддерживают две формы ввода: `bytes` (загрузка) и `str` (file_id / URL):

| Метод | Описание |
|------|------|
| `.Image(file, caption, content_type)` | Отправить изображение |
| `.Video(file, caption, content_type)` | Отправить видео |
| `.Voice(file, caption)` | Отправить голосовое |
| `.Audio(file, caption, content_type)` | Отправить аудио |
| `.File(file, caption)` | Отправить файл |
| `.Document(file, caption, content_type)` | Псевдоним File |

### Методы управления сообщениями

| Метод | Описание |
|------|------|
| `.Edit(message_id, text, content_type)` | Редактировать существующее сообщение |
| `.Recall(message_id)` | Удалить указанное сообщение |
| `.Forward(from_chat_id, message_id)` | Переслать сообщение (с сохранением источника) |
| `.CopyMessage(from_chat_id, message_id)` | Копировать сообщение (без источника) |
| `.AnswerCallback(callback_query_id, text, show_alert)` | Ответить на callback-запрос (использует аккаунт send_context) |

### Отправка сырых сообщений

- `.Raw_ob12(message: List[Dict])`: отправить сообщение стандартного формата OneBot12
- `.Raw_json(json_str: str)`: отправить сообщение сырого формата JSON (использует аккаунт send_context)

### Цепочечные методы-модификаторы

| Метод | Описание |
|------|------|
| `.At(user_id)` | @ указанного пользователя (через entities Telegram, можно многократно) |
| `.AtAll()` | @ всех (отправляет текст `@All`) |
| `.Reply(message_id)` | Ответить на указанное сообщение |
| `.Keyboard(inline_keyboard)` | Задать inline-клавиатуру (`list[list[dict]]`) |
| `.ProtectContent(protect)` | Защитить содержимое (запрет пересылки и сохранения) |
| `.Silent(silent)` | Тихая отправка (без уведомления пользователя) |

### Примеры отправки

```python
# Базовая отправка текста
await telegram.Send.To("user", user_id).Text("Hello World!")

# Сообщение с inline-клавиатурой
from ErisPulse import sdk
telegram = sdk.adapter.get("telegram")
keyboard = [
    [{"text": "Кнопка 1", "callback_data": "btn1"}, {"text": "Кнопка 2", "callback_data": "btn2"}],
    [{"text": "Перейти на сайт", "url": "https://example.com"}],
]
await telegram.Send.To("group", group_id).Keyboard(keyboard).Text("Выберите:")

# Отправка медиа (форма URL)
await telegram.Send.To("group", group_id).Image("https://example.com/image.jpg", caption="Изображение")

# @пользователь
await telegram.Send.To("group", group_id).At("6117725680").Text("Привет!")

# Ответ + защита содержимого
await telegram.Send.To("group", group_id).Reply("12345").ProtectContent().Text("Конфиденциальное сообщение")

# Тихая отправка
await telegram.Send.To("group", group_id).Silent().Text("Тихое уведомление")

# Сообщение формата HTML (Html — старый псевдоним)
await telegram.Send.To("user", user_id).HTML("<b>жирный</b> <i>курсив</i>")

# Отправка местоположения (с заголовком)
await telegram.Send.To("user", user_id).Location(39.9042, 116.4074, title="Тяньаньмэнь", content="Центр Пекина")

# Ответ на callback-запрос
await telegram.Send.AnswerCallback(callback_query_id, text="Обработано", show_alert=False)

# Составное сообщение OneBot12
ob12_message = [
    {"type": "text", "data": {"text": "Составное сообщение:"}},
    {"type": "mention", "data": {"user_id": "6117725680", "user_name": "Имя пользователя"}},
    {"type": "reply", "data": {"message_id": "12345"}},
    {"type": "image", "data": {"file": "https://http.cat/200"}}
]
await telegram.Send.To("group", group_id).Raw_ob12(ob12_message)

# Отправка стикера
await telegram.Send.To("user", user_id).Sticker("CAACAgIAAxkBAA...")  # file_id
```

## Специфичные типы событий платформы

Преобразование событий Telegram следует стандарту OneBot12, расширения платформы — через префикс `telegram_`.

### Сопоставление detail_type событий сообщений

| Telegram chat.type | OneBot12 detail_type | Тип цели отправки |
|---|---|---|
| `private` | `private` | `user` |
| `group` | `group` | `group` |
| `supergroup` | `group` | `group` |
| `channel` | `channel` | `channel` |

### Специфичные типы событий

| detail_type | Описание |
|---|---|
| `telegram_callback_query` | Callback-запрос (нажатие кнопки inline-клавиатуры) |
| `telegram_inline_query` | Inline-запрос |
| `telegram_chosen_inline_result` | Выбранный inline-результат |
| `telegram_poll` | Событие опроса |
| `telegram_poll_answer` | Ответ на опрос |
| `telegram_my_chat_member` | Изменение собственного статуса участника бота |
| `telegram_chat_member` | Изменение участника чата |
| `telegram_shipping_query` | Запрос доставки |
| `telegram_pre_checkout_query` | Предварительный запрос оплаты |

> Запрос на вступление в чат (chat_join_request) стандартизован в событие запроса `group` (`sub_type="join"`),
> `telegram_chat_join_request` больше не используется как detail_type; связанные поля платформы
> (`telegram_chat_join_request_id`, `telegram_chat` и т.д.) сохраняются.

### Стандартные типы сегментов сообщения

Преобразованные сегменты используют стандартный формат OneBot12:

| Тип сегмента | Описание | Поля data |
|---|---|---|
| `text` | Обычный текст (без @имени) | `text` |
| `mention` | @пользователь (стандарт OB12) | `user_id`, `user_name` |
| `reply` | Ссылка на ответ | `message_id`, `user_id` |
| `image` | Изображение | `file_id`, `url` |
| `video` | Видео | `file_id`, `url`, `duration`, `width`, `height` |
| `voice` | Голосовое | `file_id`, `url`, `duration` |
| `audio` | Аудио | `file_id`, `url`, `duration`, `title`, `performer` |
| `file` | Файл | `file_id`, `url`, `file_name`, `file_size`, `mime_type` |
| `location` | Местоположение | `latitude`, `longitude`, необязательные `title`, `address` |

### Расширенные сегменты платформы

Расширенные сегменты с префиксом `telegram_`:

| Тип сегмента | Описание | Поля data |
|---|---|---|
| `telegram_sticker` | Стикер | `file_id`, `emoji`, `sticker_type`, `url` |
| `telegram_animation` | GIF-анимация | `file_id`, `url`, `duration`, `caption` |
| `telegram_contact` | Контакт | `phone_number`, `first_name`, `last_name`, `user_id` |
| `telegram_inline_keyboard` | Inline-клавиатура | `inline_keyboard` |

### Примеры событий

#### Групповое сообщение (с @упоминанием)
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

#### Событие заявки на вступление (после стандартизации)
```python
{
  "type": "request",
  "detail_type": "group",
  "sub_type": "join",
  "platform": "telegram",
  "user_id": "6117725680",
  "user_nickname": "Ник заявителя",
  "request_id": "tjr_-1002850921906_6117725680_1731212345",
  "group_id": "-1002850921906",
  "comment": "Название ссылки-приглашения",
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

#### Событие callback-запроса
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

#### Событие inline-запроса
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

#### Сообщение с inline-клавиатурой
```python
{
  "type": "message",
  "detail_type": "group",
  "message": [
    {"type": "text", "data": {"text": "Выберите:"}},
    {
      "type": "telegram_inline_keyboard",
      "data": {
        "inline_keyboard": [
          [{"text": "Кнопка 1", "callback_data": "btn1"}],
          [{"text": "Перейти", "url": "https://example.com"}]
        ]
      }
    }
  ]
}
```

## Методы расширения Event Mixin

Адаптер регистрирует следующие специфичные для платформы методы, доступные только при `platform == "telegram"`:

### Связанные с сообщением

| Метод | Тип возврата | Описание |
|------|----------|------|
| `is_bot_message()` | `bool` | От бота ли сообщение |
| `is_edited_message()` | `bool` | Отредактированное ли сообщение |
| `is_topic_message()` | `bool` | Сообщение темы/Topic ли |
| `get_update_id()` | `int` | Получить Telegram update ID |
| `get_chat_title()` | `str` | Получить название чата |
| `get_chat_username()` | `str` | Получить имя пользователя чата |
| `get_forward_from()` | `dict` | Получить информацию об источнике пересылки |
| `get_topic_id()` | `str` | Получить ID темы |

### Связанные с callback-запросом

| Метод | Тип возврата | Описание |
|------|----------|------|
| `get_callback_data()` | `str` | Получить callback_data callback-запроса |
| `get_callback_id()` | `str` | Получить ID callback-запроса (для ответа) |

### Извлечение данных сегментов

| Метод | Тип возврата | Описание |
|------|----------|------|
| `get_inline_keyboard()` | `list` | Получить inline-клавиатуру сообщения |
| `get_sticker_info()` | `dict` | Получить информацию о стикере |
| `get_contact_info()` | `dict` | Получить информацию о контакте |
| `get_location()` | `dict` | Получить информацию о местоположении |

### Пример использования

```python
from ErisPulse.Core.Event import message, notice

@message.on_message()
async def handle_message(event):
    if event.get("platform") != "telegram":
        return

    # Атрибуты сообщения
    if event.is_bot_message():
        return  # Игнорировать сообщения ботов

    if event.is_edited_message():
        print("Это отредактированное сообщение")

    # Информация о чате
    title = event.get_chat_title()
    username = event.get_chat_username()

    # Источник пересылки
    forward = event.get_forward_from()

    # Данные сегментов
    sticker = event.get_sticker_info()
    contact = event.get_contact_info()
    location = event.get_location()
    keyboard = event.get_inline_keyboard()

    # Тема
    if event.is_topic_message():
        topic_id = event.get_topic_id()

@notice.on_notice()
async def handle_notice(event):
    if event.get("platform") != "telegram":
        return

    if event.get("detail_type") == "telegram_callback_query":
        callback_data = event.get_callback_data()
        callback_id = event.get_callback_id()

        # Ответ на callback-запрос
        telegram = sdk.adapter.get("telegram")
        await telegram.Send.AnswerCallback(callback_id, text="Нажато")

        # Ответ (в мультиаккаунтном режиме автоматически обрабатывается аккаунтом события)
        await event.reply(f"Вы нажали: {callback_data}")
```

## Поля расширения

- Все специфичные поля помечены префиксом `telegram_`
- Сырые данные сохраняются в поле `telegram_raw`
- Исходный тип события сохраняется в поле `telegram_raw_type`
- `self.account_id` события — имя аккаунта, породившего событие (в мультиаккаунтном режиме `event.reply()` автоматически обрабатывается этим аккаунтом)
- Сообщения канала используют `detail_type="channel"`
- Личные сообщения используют `detail_type="private"` (при отправке преобразовать в `user`)
- Сообщения темы содержат поле `thread_id`
- `@` упоминания используют стандартный тип сегмента `mention` (`type: "mention"`); текст не содержит @имени

## Параметры конфигурации

Адаптер Telegram поддерживает мультиаккаунтную конфигурацию:

### Пример конфигурации
```toml
[Telegram_Adapter.accounts.default]
token = "YOUR_BOT_TOKEN"
enabled = true

[Telegram_Adapter.accounts.bot2]
token = "ANOTHER_BOT_TOKEN"
enabled = true
```

### Режим работы

Адаптер Telegram поддерживает только режим **Polling**; режим Webhook удалён.

### Настройка прокси

Для подключения к Telegram API через прокси используйте системный прокси (переменные окружения `ALL_PROXY` / `HTTPS_PROXY`).

### Миграция старой конфигурации

Старая конфигурация с одним token автоматически совместима:
```toml
# Старый формат (всё ещё применим, но рекомендуется миграция)
[Telegram_Adapter]
token = "YOUR_BOT_TOKEN"
```

Рекомендуется миграция на новый формат:
```toml
[Telegram_Adapter.accounts.default]
token = "YOUR_BOT_TOKEN"
enabled = true
```
