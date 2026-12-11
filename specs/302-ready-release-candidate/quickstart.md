# F302 — быстрая проверка

1. `pytest tests/governance/test_release_ready_candidate.py` — снимок готового кандидата: свежий, отсутствующий, истёкший, подменённый SHA/кандидат/доказательство/digest.
2. `pytest tests/governance/test_release_driver_retry.py tests/governance/test_release_timing.py` — режимы драйвера и метки.
3. Сухой прогон на тестовом кандидате: `scripts/release.sh prepare <версия>` без production, затем `scripts/release.sh deploy <версия>`.
4. Реальный выпуск: замер времени `deploy` и `deploy_total`; проверка журнала и публичного health.
