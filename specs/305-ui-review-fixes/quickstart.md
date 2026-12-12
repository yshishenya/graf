# Validation quickstart: Feature 305

## Автоматические проверки

Из корня репозитория:

```sh
cd apps/server && uv run --extra dev ruff check src tests
bash apps/server/scripts/run_local_postgres_tests.sh --focused tests/unit tests/contract \
  tests/integration/test_admin_web_forms.py tests/integration/test_cabinet_meeting_list.py \
  tests/integration/test_cabinet_manual_upload.py
cd apps/macos && swift build && swift test
git diff --check
```

Браузерные тесты кабинета (нужен пакет `playwright` версии 1.62 и браузеры в кэше):

```sh
GRAF_NODE_MODULES=<папка с node_modules/playwright> \
  bash apps/server/scripts/run_local_postgres_tests.sh --focused <файлы с browser-тестами>
```

Известные падения, воспроизводимые на чистом master до этой работы:
`test_summary_type_slot_contract::…no_unclassified_newest_row_fallback`,
`test_openapi_contract_drift::test_runtime_openapi_matches_committed_contract`.

## Установленный GRAF Dev (только через dev-harness)

status → build → promote → status → smoke; затем:

1. Системное меню на русском, меню «Запись» в трёх состояниях (нет записи, запись, микрофон выключен), ⌘W.
2. ⌘Q во время записи: вопрос, «Продолжить запись» по умолчанию; без записи выход без вопроса.
3. Карточка «записывать после отсчёта»: наведение останавливает отсчёт.
4. Ответ сервера 5xx: «сервер недоступен».

## Windows

Сборка и ручная проверка вне этой среды: подписи индикатора, трея и кнопки при выключенном микрофоне.
