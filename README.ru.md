[English](README.md) | [简体中文](README.zh-CN.md) | [繁體中文](README.zh-TW.md) | [日本語](README.ja.md) | [Русский](README.ru.md)

<div align="center">

<img src="https://raw.githubusercontent.com/ErisPulse/ErisPulse/main/.github/assets/ErisPulseLogo.png" width="180" alt="ErisPulse-TelegramAdapter" />

# ErisPulse-TelegramAdapter

**Адаптер ErisPulse для Telegram — Bot API, мультиаккаунт и rich media**

<p>
  <a href="https://github.com/ErisPulse/ErisPulse/blob/main/LICENSE"><img src="https://img.shields.io/badge/License-MIT-blue?style=for-the-badge" alt="License"></a>
  <img src="https://raw.githubusercontent.com/ErisPulse/.github/main/assets/badges/adapter.svg" alt="ErisPulse">
</p>

</div>

---

Адаптер Telegram Bot API для фреймворка [ErisPulse](https://github.com/ErisPulse/ErisPulse/), поддерживает несколько аккаунтов, различные типы сообщений для отправки/получения и специфичную для платформы обработку событий.

## Установка

```bash
epsdk install TelegramAdapter
```

## Настройка

Добавьте в `config/config.toml`:

```toml
[Telegram_Adapter.accounts.default]
token = "YOUR_BOT_TOKEN"
enabled = true

# Пример нескольких аккаунтов
[Telegram_Adapter.accounts.bot2]
token = "ANOTHER_BOT_TOKEN"
enabled = true
```

### Поля конфигурации

| Поле | Тип | Обязательно | Описание |
|-------|------|----------|-------------|
| `token` | string | Да | Token бота Telegram |
| `bot_id` | string | Нет | Автоматически извлекается из Token; вручную заполнять не нужно |
| `enabled` | bool | Нет | Включён ли (по умолчанию true) |

### Совместимость со старой конфигурацией

Старый формат с одним token всё ещё поддерживается:

```toml
[Telegram_Adapter]
token = "YOUR_BOT_TOKEN"
```

Для поддержки нескольких аккаунтов рекомендуется перейти на новый формат.

### Прокси

Если нужно подключаться к Telegram API через прокси, задайте системные переменные окружения прокси (например `ALL_PROXY`, `HTTPS_PROXY`).

## Быстрый старт

```python
from ErisPulse import sdk
from ErisPulse.Core.Event import command, message

@command("hello")
async def hello_handler(event):
    await event.reply("Привет из Telegram!")

async def main():
    await sdk.run(keep_running=True)

if __name__ == "__main__":
    import asyncio
    asyncio.run(main())
```

## Отправка сообщений

Все методы отправки вызываются через цепочечный DSL:

```python
telegram = sdk.adapter.get("telegram")

# Текстовое сообщение
await telegram.Send.To("user", "123456789").Text("Hello World!")

# Форматы Markdown / HTML
await telegram.Send.To("group", "-1001234567890").Markdown("*bold*")
await telegram.Send.To("user", "123456789").Html("<b>bold</b>")

# Медиа-сообщения (поддерживаются URL, file_id, bytes)
await telegram.Send.To("user", "123456789").Image("https://example.com/photo.jpg")
await telegram.Send.To("user", "123456789").Image(image_bytes, caption="Подпись изображения")

# Стикер
await telegram.Send.To("user", "123456789").Sticker("CAACAgIAAxkBAA...")

# Местоположение
await telegram.Send.To("user", "123456789").Location(39.9042, 116.4074)
```

### Цепочечные модификаторы

```python
# @пользователь (реализовано через entities Telegram)
await telegram.Send.To("group", "-1001234567890").At("6117725680").Text("Hello!")

# Ответ на сообщение
await telegram.Send.To("group", "-1001234567890").Reply("12345").Text("Текст ответа")

# Inline-клавиатура
keyboard = [[{"text": "Кнопка 1", "callback_data": "btn1"}]]
await telegram.Send.To("group", "-1001234567890").Keyboard(keyboard).Text("Выберите:")

# Защита содержимого + тихая отправка
await telegram.Send.To("group", "-1001234567890").ProtectContent().Silent().Text("Конфиденциальное сообщение")
```

### Операции с сообщениями

```python
# Редактирование сообщения
await telegram.Send.To("user", "123456789").Edit(123, "Новое содержимое")

# Отзыв сообщения
await telegram.Send.To("user", "123456789").Recall(123)

# Пересылка сообщения
await telegram.Send.To("user", "123456789").Forward(from_chat_id="-1001234567890", message_id=456)

# Копирование сообщения (без источника)
await telegram.Send.To("user", "123456789").CopyMessage(from_chat_id="-1001234567890", message_id=456)

# Ответ на callback-запрос
await telegram.Send.AnswerCallback("callback_query_id", text="Обработано")
```

## Типы событий

Преобразование событий Telegram следует стандарту OneBot12, расширения платформы используют префикс `telegram_`.

### События сообщений

| Тип Telegram | OB12 detail_type | Описание |
|---------------|------------------|-------------|
| `message` / `edited_message` | `private` / `group` / `channel` | Личное / групповое / канальное сообщение |
| `channel_post` / `edited_channel_post` | `channel` | Сообщение канала |

### События уведомлений

| detail_type | Описание |
|-------------|-------------|
| `telegram_callback_query` | Callback-запрос (нажатие кнопки) |
| `telegram_poll` | Событие опроса |
| `telegram_poll_answer` | Ответ на опрос |
| `telegram_my_chat_member` | Изменение собственного статуса участника бота |
| `telegram_chat_member` | Изменение участника чата |

### События запросов

| detail_type | Описание |
|-------------|-------------|
| `telegram_inline_query` | Inline-запрос |
| `telegram_chat_join_request` | Запрос на вступление в чат |
| `telegram_shipping_query` | Запрос доставки |
| `telegram_pre_checkout_query` | Предварительный запрос оплаты |

### Типы сегментов сообщения

| Тип | Описание |
|------|-------------|
| `text` | Обычный текст |
| `mention` | @пользователь (`user_id`, `user_name`) |
| `reply` | Ссылка на ответ |
| `image` | Изображение |
| `video` | Видео |
| `voice` | Голосовое |
| `audio` | Аудио |
| `file` | Файл |
| `location` | Местоположение |
| `telegram_sticker` | Стикер (расширение) |
| `telegram_animation` | GIF-анимация (расширение) |
| `telegram_contact` | Контакт (расширение) |
| `telegram_inline_keyboard` | Inline-клавиатура (расширение) |

## Методы Event Mixin

Адаптер регистрирует следующие специфичные для платформы методы (доступны при `platform == "telegram"`):

```python
from ErisPulse.Core.Event import message

@message.on_message()
async def handle(event):
    if event.get("platform") != "telegram":
        return

    # Атрибуты сообщения
    event.is_bot_message()        # От бота ли
    event.is_edited_message()     # Отредактированное ли сообщение
    event.is_topic_message()      # Сообщение темы ли

    # Информация о чате
    event.get_chat_title()        # Название чата
    event.get_chat_username()     # Имя пользователя чата
    event.get_forward_from()      # Источник пересылки
    event.get_topic_id()          # ID темы

    # Callback-запрос
    event.get_callback_data()     # callback_data
    event.get_callback_id()       # callback_query_id

    # Данные сегментов сообщения
    event.get_sticker_info()      # Информация о стикере
    event.get_contact_info()      # Информация о контакте
    event.get_location()          # Информация о местоположении
    event.get_inline_keyboard()   # Inline-клавиатура
```

## Режим работы

Поддерживается только режим **Polling (long polling)**. Каждый аккаунт опрашивает независимо, поддерживая параллельную работу нескольких ботов.

## Примечания

- Медиа-содержимое поддерживает три способа ввода: URL, file_id и bytes
- Сообщения формата HTML автоматически очищают неподдерживаемые теги
- Все методы отправки возвращают объекты `asyncio.Task`; await необязателен
- Сопоставление типов сессий: `private` → при отправке `user`, `group`/`supergroup` → `group`, `channel` → `channel`

## Ссылки

- [Основной репозиторий ErisPulse](https://github.com/ErisPulse/ErisPulse/)
- [Официальная документация Telegram Bot API](https://core.telegram.org/bots/api)
