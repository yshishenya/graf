# T112. Подготовка проверки PostgreSQL с TLS, 7 декабря 2026

Повторное независимое ревью проекта `a32497eee9e876a225190b4c5b379900b6f472fc`
дало P1=0/P2=0. Основа прежнего сценария
`8a0e949d0f30482b7108f0a0c07f23f0106ccaa3`. В условиях `Pool.close` сохраняются
точные ORM root/Session, а отсутствие транзакции относится к старому backend.
Полоса работы — `high-risk-product`, локальная диагностика существующей T112.
[Проверенный проект](t112-tls-close-design-20261207.md).

Подготовлены два отдельных TLS-сценария с тем же синтетическим обработчиком и
теми же проверками очистки. Сценарии добавляют проверку доверия к сертификату,
факт TLS у трёх соединений до и после замены и сверку журнала вех. Обычная
фикстура сохраняет прежнюю команду запуска. TLS-ветвь использует временные
сертификаты, Docker Desktop, существующий образ и случайный порт loopback.
Подготовка схемы идёт с `verify-full`. Клиентский контекст проверяет IP и CA.

## Проверки подготовки

- `Ruff`, `git diff --check`, `validate-agent-context.py` и разбор Bash прошли.
- Штатный `--collect-only` завершился кодом 0. Выбраны ровно `tls-control` и
  `tls-target-eof-held`, digest `a04d25a68054a9b4a56589b2f92ce90e2567ca2911507aea2939c8d3683cf124`.
  Временная копия удалена. PostgreSQL не запускался.
- 10 проверок существующей изолированной фикстуры прошли за 22,39 с. Они
  подменяют выполнение Docker-команд и проверяют обработку ошибок и очистку.
  Один прежний `PytestAssertRewriteWarning` зафиксирован.

| Материал | SHA-256 |
| --- | --- |
| `apps/server/tests/conftest.py` | `92f67c70ea3e9545526b6b4b1c152d74958a4f2cef4a200dd37dcfe94db3d4c2` |
| `apps/server/tests/fixtures/postgres_test_database.py` | `8f589c3bfd2a2e2dddbc84510288be5e7c62229af331309a61e5a1b59a530c1d` |
| `apps/server/tests/contract/test_result_view_http_budget.py` | `3f0050faaf9c169796906afdf8e203a233f29d05695cf63bce87f2d37e774a9f` |
| `t112-tls-close-probe-20261207.py` | `9c13e3aaa95b88a720081edb066727a51397ea574c727caafbd639b54650daca` |
| `apps/server/scripts/run_local_postgres_tests.sh` | `b5858c56db899be16cdf842c42ecd87aa1984cac94f56015051eeb4e96240d07` |
| `/private/tmp/graf-t112-tls-close-run-20261207.sh` | `a22b2e480e6577a51e26d45568191ed63a9ac543aabaa66ecf4953262ae5de3c` |
| `/private/tmp/graf-t112-tls-close-run-20261207-collect.log` | `2c295b67633f7368155d6bab26ca4086df07664cf258733892fac872f06bee82` |

Конкретная реализация и команда `native` требуют отдельного независимого
заключения. Настоящая PostgreSQL в этой подготовке не запускалась. Успешный
сбор тестов и проверки с подменой Docker не доказывают TLS, ответ HTTP, очистку
или сохранность остальных соединений. Код приложения и рабочий сбор не менялись.
