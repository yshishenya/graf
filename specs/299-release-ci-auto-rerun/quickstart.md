# Проверка F299 без выпуска

Из корня репозитория:

```sh
bash -n scripts/release.sh
scripts/release.sh --help
python3 -m pytest -q tests/governance/test_release_ci_retry.py tests/governance/test_release_timing.py tests/governance/test_release_driver_retry.py tests/governance/test_release_driver_cleanup.py tests/governance/test_release_candidate.py
python3 scripts/check_spec_kit_governance.py
```

Сквозной `test_release_driver_retry.py` создаёт одноразовый репозиторий с локальным тегом, подставными `gh` и `sleep`; открытие черновика, CI и скачивание — имитации. Не запускать настоящий драйвер с номером версии ради этой проверки.

Проверить: успех сразу; два инфраструктурных отказа и успех; три отказа; два запуска разных кандидатов на одном SHA (несовпадающая резервация — ноль повторов); продуктовая или смешанная причина и недоступность API. Доказательство читается лишь после успеха. Сравнить исходный код выхода, счётчик повторов, содержимое и права журнала/JSON. Записи прежнего запуска сохраняются. Вывод посторонних команд не сохраняется. До слияния обязательны три проверки на текущем SHA; сам выпуск и merge не входят.
