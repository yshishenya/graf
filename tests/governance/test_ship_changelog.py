"""Changelog catch-up after `ship.py` releases (F304): the released text is archived, nothing is lost."""
from __future__ import annotations

import importlib.util
from pathlib import Path
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('ship_changelog', ROOT / 'scripts' / 'ship_changelog.py')
MODULE = importlib.util.module_from_spec(spec)
spec.loader.exec_module(MODULE)

CHANGELOG = '''# История изменений

## [Unreleased]

### Добавлено
- _Пока нет записей._

## [2026.12.10.8] - 2026-12-11

<!-- Release features: F302 -->

### Изменено
- Старая запись. (Фича 302, issue #8210, tasks [T001])
'''


def fragment(feature, text, tasks='[T005]', category='Changed'):
    return (f'schema_version: 1\nfeature_id: {feature}\ncategory: {category}\nsummary: "{text}"\nissue: 8272\n'
            f'tasks: {tasks}\ncompatibility: "Нет."\nknown_limitations:\n  - "Ограничение."\n'
            f'release_notes: "Заметка: {text}"\n')


@pytest.fixture
def repo(tmp_path, monkeypatch):
    work = tmp_path / 'work'
    subprocess.run(['git', 'init', '--quiet', '-b', 'master', str(work)], check=True)

    def run(*args):
        return subprocess.run(['git', *args], cwd=work, check=True, text=True, capture_output=True).stdout.strip()

    def commit(message, files, tag=None):
        for name, content in files.items():
            path = work / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding='utf-8')
        run('add', '-A')
        run('commit', '--quiet', '-m', message)
        if tag:
            run('tag', '-a', tag, '-m', tag)

    run('config', 'user.email', 'ship@example.invalid')
    run('config', 'user.name', 'ship')
    commit('base', {'CHANGELOG.md': CHANGELOG, 'changes/unreleased/README.md': 'not a fragment',
                    'changes/releases/v2026.12.10.8/F302.yaml': fragment(302, 'Старая запись.')}, tag='v2026.12.10.8')
    monkeypatch.setattr(MODULE, 'ROOT', work)
    return work, commit


def apply(work):
    text, files, versions = MODULE.plan((work / 'CHANGELOG.md').read_text(encoding='utf-8'))
    done = MODULE.already_archived(files)
    return text, files, versions, done


def test_each_release_gets_its_own_section_with_the_text_it_was_released_with(repo):
    work, commit = repo
    commit('one', {'changes/unreleased/F304.yaml': fragment(304, 'Первая версия.')}, tag='v2026.12.11.1')
    commit('two', {'changes/unreleased/F304.yaml': fragment(304, 'Вторая версия.', '[T005, T006]'),
                   'changes/unreleased/F305.yaml': fragment(305, 'Новая возможность.', category='Added')},
           tag='v2026.12.12.1')
    text, files, versions, done = apply(work)
    assert versions == ['v2026.12.11.1', 'v2026.12.12.1']
    assert files['changes/releases/v2026.12.11.1/F304.yaml'].decode() == fragment(304, 'Первая версия.')
    assert files['changes/releases/v2026.12.12.1/F304.yaml'].decode() == fragment(304, 'Вторая версия.', '[T005, T006]')
    assert set(files) == {'changes/releases/v2026.12.11.1/F304.yaml', 'changes/releases/v2026.12.12.1/F304.yaml',
                          'changes/releases/v2026.12.12.1/F305.yaml'}
    headings = MODULE.HEADING.findall(text)
    assert headings == ['2026.12.12.1', '2026.12.11.1', '2026.12.10.8']         # newest first, history kept
    assert text.startswith(CHANGELOG.split('## [2026.12.10.8]')[0]) and text.endswith(CHANGELOG.split('## [Unreleased]')[1].split('## [2026.12.10.8]')[1])
    newest = text.split('## [2026.12.11.1]')[0]
    assert '<!-- Release features: F304 F305 -->' in newest
    assert ('- Вторая версия. (Фича 304, issue #8272, tasks [T005, T006]); совместимость: Нет.; '
            'release notes: Заметка: Вторая версия.; ограничения: Ограничение.') in newest
    assert '### Добавлено\n- Новая возможность.' in newest
    assert '### Важно\n- _Пока нет записей._' in newest
    assert [path.name for path in done] == ['F304.yaml', 'F305.yaml']             # both were released in full


def test_the_release_date_is_utc_whatever_the_time_zone_of_the_release_host(repo, monkeypatch):
    work, commit = repo
    # 01:27 on the 12th at UTC+3 is still the 11th in UTC, where the version number counts its day.
    monkeypatch.setenv('GIT_COMMITTER_DATE', '2026-12-12T01:27:15+03:00')
    commit('late', {'changes/unreleased/F304.yaml': fragment(304, 'Поздно.')}, tag='v2026.12.11.2')
    text, _files, _versions, _done = apply(work)
    assert '## [2026.12.11.2] - 2026-12-11\n' in text


def test_a_fragment_changed_after_the_release_stays_unreleased(repo):
    work, commit = repo
    commit('one', {'changes/unreleased/F304.yaml': fragment(304, 'Выпущено.')}, tag='v2026.12.11.1')
    commit('later', {'changes/unreleased/F304.yaml': fragment(304, 'Ещё не выпущено.')})
    _text, files, versions, done = apply(work)
    assert versions == ['v2026.12.11.1'] and done == []
    assert 'Выпущено.' in files['changes/releases/v2026.12.11.1/F304.yaml'].decode()


def test_a_release_without_fragments_and_an_untouched_fragment_add_nothing(repo):
    work, commit = repo
    commit('code only', {'file': 'x'}, tag='v2026.12.11.1')
    commit('one', {'changes/unreleased/F304.yaml': fragment(304, 'Выпущено.')}, tag='v2026.12.11.2')
    commit('code again', {'file': 'y'}, tag='v2026.12.11.3')
    text, files, versions, _done = apply(work)
    assert versions == ['v2026.12.11.2']                       # the fragment is listed once, where it changed
    assert list(files) == ['changes/releases/v2026.12.11.2/F304.yaml']
    assert MODULE.HEADING.findall(text) == ['2026.12.11.2', '2026.12.10.8']


def test_the_command_changes_the_tree_only_with_apply_and_is_safe_to_repeat(repo, capsys, monkeypatch):
    work, commit = repo
    commit('one', {'changes/unreleased/F304.yaml': fragment(304, 'Выпущено.')}, tag='v2026.12.11.1')
    before = (work / 'CHANGELOG.md').read_text(encoding='utf-8')
    monkeypatch.setattr('sys.argv', ['ship_changelog.py'])
    assert MODULE.main() == 0
    assert 'changelog=pending' in capsys.readouterr().out
    assert (work / 'CHANGELOG.md').read_text(encoding='utf-8') == before
    monkeypatch.setattr('sys.argv', ['ship_changelog.py', '--apply'])
    assert MODULE.main() == 0
    assert 'changelog=applied' in capsys.readouterr().out
    assert (work / 'changes/releases/v2026.12.11.1/F304.yaml').is_file()
    assert not (work / 'changes/unreleased/F304.yaml').exists()
    assert (work / 'changes/unreleased/README.md').is_file()
    after = (work / 'CHANGELOG.md').read_text(encoding='utf-8')
    assert MODULE.main() == 0
    assert 'changelog=up_to_date' in capsys.readouterr().out
    assert (work / 'CHANGELOG.md').read_text(encoding='utf-8') == after


def test_an_unreadable_released_fragment_stops_the_command(repo):
    work, commit = repo
    commit('bad', {'changes/unreleased/F304.yaml': 'feature_id: 999\n'}, tag='v2026.12.11.1')
    with pytest.raises(MODULE.ChangelogError, match='не читается'):
        apply(work)


def test_the_real_changelog_keeps_the_layout_this_command_extends():
    text = (ROOT / 'CHANGELOG.md').read_text(encoding='utf-8')
    first, second = list(MODULE.HEADING.finditer(text))[:2]
    assert text.index('## [Unreleased]') < first.start()
    newest = text[first.start():second.start()]
    assert '<!-- Release features: ' in newest
    assert [line[4:] for line in newest.splitlines() if line.startswith('### ')] == list(MODULE.SECTIONS)
