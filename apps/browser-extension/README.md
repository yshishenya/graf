# GRAF Meeting Bridge (Chromium MV3 + Firefox)

Необязательное расширение для максимально точного распознавания встреч в фоновых вкладках браузеров (Chrome, Яндекс Браузер, Edge, Brave, Opera, Vivaldi, Arc, Firefox).

## Что передаёт расширение
Только обезличенные метаданные через локальный канал Native Messaging (`pro.2brain.graf.bridge`) → Unix-сокет `bridge.sock` (`0600`):
- `origin` (только схема + домен, **без** пути, query-параметров и фрагментов),
- `pathClass` (`meeting_room`, `landing`, `settings`, `page`),
- `pageState` (`joined_meeting`, `waiting_room`, `join_page`, `landing_page`, `unknown`),
- `sanitizedTitle` (очищенный заголовок без URL, email, кодов комнат и секретов),
- `micActive`, `audible`, `browser`, `tabId`, `observedAt`.

Содержимое страниц, сообщения чатов, cookie, токены и пароли **не читаются и не отправляются**.

## Файлы
- `manifest.json` — Manifest V3 (Chromium-браузеры).
- `manifest.firefox.json` — порт для Firefox (`gecko`).
- `classifier.js` — чистая логика классификации и очистки (тесты: `node --test apps/browser-extension/classifier.test.js`).
- `meeting-probe.js` — лёгкий контент-скрипт определения `joined_meeting` / `waiting_room`.
- `background.js` — фоновый обработчик вкладок и отправки в `pro.2brain.graf.bridge`.
- `native_host.py` — мост `stdio` ↔ `bridge.sock` (для macOS Native Messaging).
