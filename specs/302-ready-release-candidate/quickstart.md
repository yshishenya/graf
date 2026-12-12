# F302 — быстрая проверка

1. `pytest tests/governance/test_release_ready_candidate.py` — снимок готового кандидата: свежий, отсутствующий, истёкший, подменённый SHA/кандидат/доказательство/digest, файлы черновика.
2. `pytest tests/governance/test_release_driver_retry.py tests/governance/test_release_timing.py` — режимы драйвера и метки.
3. `pytest tests/governance/test_release_draft_attach.py` — настоящий драйвер с поддельными `gh` и скриптами выкладки: подпись в черновик при подготовке, публикация после `deploy_result=pass`, appcast последним, удаление черновика при провале выкладки, повторная подготовка без второй подписи.
4. Сухой прогон на тестовом кандидате: `scripts/release.sh prepare <версия>` без production, затем `scripts/release.sh <версия> --from deploy` (предварительный прогон без `--deploy`).
5. Реальный выпуск: замер времени `deploy` и `deploy_total`, `app-attach:draft` в подготовке и `publish` после go; проверка журнала и публичного health.
