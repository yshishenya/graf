# GRAF Meeting Bridge — материалы для магазинов расширений

Единое расширение для GRAF Desktop: точное распознавание встреч в фоновых вкладках браузеров (включая корпоративные и self-hosted ВКС) и передача безопасного состояния микрофона/вкладки локальному приложению.

## Основные сведения
- **Название:** `GRAF Meeting Bridge`
- **Версия:** `1.0.0`
- **Категория:** Productivity (Продуктивность)
- **Сайт:** `https://rec.2brain.pro`
- **Политика конфиденциальности:** `https://rec.2brain.pro/privacy/extension`
- **Поддержка:** `yan@shishenya.ru`
- **Native Messaging Host:** `pro.2brain.graf.bridge`
- **Firefox Gecko ID:** `bridge@graf.2brain.pro`

## Описание (RU)
**Краткое (до 132 символов):**
Локальный мост метаданных встреч для GRAF Desktop. Не читает содержимое страниц, чаты, cookie, пароли и параметры ссылок.

**Подробное:**
GRAF Meeting Bridge помогает настольному приложению GRAF Desktop точнее распознавать активные онлайн-встречи даже в фоновых вкладках любого браузера — Google Chrome, Яндекс Браузера, Microsoft Edge, Brave, Vivaldi, Opera, Arc и Firefox.

Как это работает:
- Расширение отправляет минимальные метаданные только локально на ваш компьютер через системный канал Native Messaging (`pro.2brain.graf.bridge`).
- Передаются только домен (`origin`, без пути и параметров URL), тип страницы (`meeting_room`, `landing`, `settings`, `page`), состояние встречи (`joined_meeting`, `waiting_room`, `join_page`, `landing_page`, `unknown`), очищенный заголовок (отбрасывается целиком при ссылках, email, токенах или если состоит из кода комнаты), а также признаки звука и микрофона вкладки.
- Содержимое страниц, переписка в чатах, cookie, пароли и токены никогда не читаются и не отправляются в интернет.
- Расширение не работает как самостоятельный сервис и предназначено исключительно для пользователей GRAF Desktop.

## Description (EN)
**Short (<= 132 chars):**
Local meeting metadata bridge for GRAF Desktop. Never reads page contents, chats, cookies, passwords, or URL parameters.

**Detailed:**
GRAF Meeting Bridge helps the GRAF Desktop application accurately detect active online meetings even in background browser tabs across Chrome, Yandex Browser, Microsoft Edge, Brave, Vivaldi, Opera, Arc, and Firefox.

Privacy-by-design:
- Sends minimal metadata strictly locally on your computer via Native Messaging (`pro.2brain.graf.bridge`).
- Only shares origin (scheme + domain, no path/query/hash), coarse page class, meeting state (`joined_meeting`, `waiting_room`, etc.), a sanitized tab title with meeting codes/emails stripped, and tab audio/mic flags.
- Never reads page bodies, chat messages, cookies, tokens, or passwords, and never makes network requests of its own.
- Requires GRAF Desktop installed on the same computer.

## Single Purpose Statement (для Chrome Web Store / Edge Add-ons)
Provide minimal, locally routed meeting-tab status metadata to the user's installed GRAF Desktop application via Native Messaging so GRAF can accurately start/stop meeting recording in background tabs.

## Обоснование разрешений (Permission Justifications)
- `tabs`: Needed solely to observe tab `audible` status, domain origin, and tab lifecycle (`onUpdated` / `onRemoved`) to detect when a meeting tab starts or closes.
- `nativeMessaging`: Needed to deliver sanitized tab metadata locally to the installed GRAF Desktop app over the `pro.2brain.graf.bridge` native messaging host (no remote server egress from the extension).
- `https://*/*`: Users join meetings on arbitrary corporate and self-hosted domains (Jitsi, BigBlueButton, LiveKit, Nextcloud Talk, custom enterprise portals) that cannot be enumerated statically in advance. The content script only inspects coarse meeting-state UI markers locally and never sends page text, paths, query strings, cookies, or credentials.

## Данные о приватности (Privacy Practices / Data Usage)
- Удалённая передача с расширением: **нет** (всё идёт строго в локальный Native Messaging host на компьютере пользователя).
- Собираются ли персональные данные для рекламы, продажи или профилирования: **нет**.
- Ограничение использования (Limited Use): **подтверждено**.

## После публикации
Когда магазины выдадут постоянные идентификаторы, обновите `apps/browser-extension/distribution.json` и `apps/macos/RecApp/Resources/browser-extension-distribution.json`, чтобы включить автоматическое предложение `External Extensions` и ссылки в один клик на macOS и Windows.
