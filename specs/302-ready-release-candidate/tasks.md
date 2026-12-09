# F302 — задачи

- [ ] T001 Зафиксировать снимок готового кандидата и политику свежести в `scripts/release_candidate_state.py`; тесты `tests/governance/test_release_ready_candidate.py` покрывают отсутствие, истечение, подмену SHA/кандидата/доказательства/digest. (FR-001, FR-003, SC-002)
- [ ] T002 Разделить `scripts/release.sh` на `prepare` и `deploy` с общими функциями; старый путь `--deploy` остаётся композицией. (FR-002, FR-004, FR-007, SC-001, SC-004)
- [ ] T003 Подтверждение кеша серверных образов по точному SHA в `infra/scripts/release-images.py` и приём снимка в `infra/scripts/cd-remote.sh` без пересборки. (FR-002, FR-004)
- [ ] T004 Раздельные метки времени подготовки и выкладки в `scripts/release_timing.py` и отчёте `scripts/release_metrics.py`. (FR-005)
- [ ] T005 Приёмка: три последовательных серверных выпуска готового кандидата, замер p95 ≤ 5 минут, откат пути при превышении; публикация и лента проверяются как сегодня. (FR-006, SC-003)
- [ ] T006 Документация: `docs/agent-guidance/release-and-validation.md` — два режима, границы, когда кандидат `stale`. (FR-003, FR-007)
