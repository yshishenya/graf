"""The ffmpeg install of the full check survives a transient package-source error without weakening apt (F304)."""
from __future__ import annotations

import os
from pathlib import Path
import re
import shutil
import subprocess
import textwrap

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / 'infra/scripts/install-ci-ffmpeg.sh'


def run(tmp_path, *, present=False, plan=(), **env):
    """Run the real script with fake `sudo`, `apt-get`, `ffmpeg` and `sleep`; `plan` lists the result of each `apt-get` call."""
    bin_dir = tmp_path / 'bin'
    bin_dir.mkdir(exist_ok=True)
    log = tmp_path / 'calls'
    log.write_text('')
    (tmp_path / 'plan').write_text('\n'.join(plan) + '\n')

    def tool(name, body):
        path = bin_dir / name
        path.write_text('#!/usr/bin/env bash\n' + textwrap.dedent(body))
        path.chmod(0o755)

    tool('sudo', 'exec "$@"\n')
    tool('sleep', f'echo "sleep $*" >> "{log}"\n')
    tool('apt-get', f'''
        echo "apt-get $*" >> "{log}"
        n=$(grep -c '^apt-get' "{log}")
        step=$(sed -n "${{n}}p" "{tmp_path}/plan")
        [[ "${{step:-ok}}" == ok ]]
    ''')
    if present:
        tool('ffmpeg', 'exit 0\n')
        tool('ffprobe', 'exit 0\n')
    # `command -v` must not find a real ffmpeg of the host. A runner image may keep ffmpeg in
    # /usr/bin next to bash, so the host directories are not filtered: the few real tools the
    # script and the fakes need are linked into a private directory that holds no ffmpeg.
    bash = shutil.which('bash')
    if present:
        path = f'{bin_dir}:/usr/bin:/bin'
    else:
        real_tools = tmp_path / 'real-tools'
        real_tools.mkdir(exist_ok=True)
        for name in ('bash', 'env', 'grep', 'sed', 'seq'):
            found = shutil.which(name)
            if found and not (real_tools / name).exists():
                (real_tools / name).symlink_to(found)
        path = f'{bin_dir}:{real_tools}'
    result = subprocess.run([bash, '-c', f'set -euo pipefail; source {SCRIPT}; install_ci_ffmpeg'], env=dict(os.environ, PATH=path, **env), text=True, capture_output=True)
    return result, log.read_text().splitlines()


def test_nothing_is_installed_when_ffmpeg_is_already_there(tmp_path):
    result, calls = run(tmp_path, present=True)
    assert result.returncode == 0 and 'ci_ffmpeg=present' in result.stdout and calls == []


def test_a_clean_run_updates_and_installs_once(tmp_path):
    result, calls = run(tmp_path, plan=['ok', 'ok'])
    assert result.returncode == 0 and 'ci_ffmpeg=installed attempts=1' in result.stdout
    assert calls == ['apt-get update', 'apt-get install -y --no-install-recommends ffmpeg']


@pytest.mark.parametrize('plan, attempts', [(['fail', 'ok', 'ok'], 2), (['ok', 'fail', 'ok', 'ok'], 2),
                                            (['fail', 'fail', 'ok', 'ok'], 3)])
def test_a_transient_error_is_tried_again_after_a_pause(tmp_path, plan, attempts):
    result, calls = run(tmp_path, plan=plan, GRAF_APT_PAUSE_SECONDS='7')
    assert result.returncode == 0 and f'ci_ffmpeg=installed attempts={attempts}' in result.stdout
    assert calls.count('sleep 7') == attempts - 1


def test_an_error_that_does_not_go_away_fails_the_job_after_the_attempts(tmp_path):
    result, calls = run(tmp_path, plan=['fail'] * 3)
    assert result.returncode == 100 and 'ci_ffmpeg=failed attempts=3' in result.stderr
    assert [call for call in calls if call.startswith('apt-get')] == ['apt-get update'] * 3
    assert calls.count('sleep 20') == 2                     # no pause after the last attempt


@pytest.mark.parametrize('settings', [dict(GRAF_APT_ATTEMPTS='0'), dict(GRAF_APT_ATTEMPTS='9'), dict(GRAF_APT_ATTEMPTS='x'),
                                      dict(GRAF_APT_PAUSE_SECONDS='-1'), dict(GRAF_APT_PAUSE_SECONDS='1000')])
def test_odd_retry_settings_are_refused(tmp_path, settings):
    result, calls = run(tmp_path, **settings)
    assert result.returncode == 2 and calls == []


def test_apt_is_never_told_to_skip_a_check():
    text = SCRIPT.read_text()
    code = '\n'.join(line for line in text.splitlines() if not line.lstrip().startswith('#'))
    for forbidden in ('--fix-missing', 'allow-unauthenticated', 'allow-insecure', 'AllowInsecure', '--force-yes', 'trusted=yes'):
        assert forbidden not in code


def test_the_fast_lane_installs_ffmpeg_only_through_the_script():
    text = (ROOT / '.github/workflows/governance-fast.yml').read_text()
    assert 'sudo apt-get install -y --no-install-recommends ffmpeg' not in text
    assert text.index('source infra/scripts/prepare-ci-apt.sh') < text.index('source infra/scripts/install-ci-ffmpeg.sh') < text.index('install_ci_ffmpeg\n')


def test_the_full_check_installs_ffmpeg_only_through_the_script():
    jobs = yaml.load((ROOT / '.github/workflows/release-full.yml').read_text(), Loader=yaml.BaseLoader)['jobs']
    steps = [step for job in jobs.values() for step in job.get('steps', []) if step.get('name') == 'Prepare pinned browser test resources']
    assert len(steps) == 2
    for step in steps:
        lines = [line.strip() for line in step['run'].splitlines() if line.strip()]
        assert lines.index('source infra/scripts/prepare-ci-apt.sh') < lines.index('source infra/scripts/install-ci-ffmpeg.sh')
        assert lines.index('source infra/scripts/install-ci-ffmpeg.sh') + 1 == lines.index('install_ci_ffmpeg')
        assert 'apt-get' not in step['run']
        assert lines.index('install_ci_ffmpeg') < lines.index('ffmpeg -nostdin -version >/dev/null')


def test_running_the_file_directly_does_the_same(tmp_path):
    result = subprocess.run(['bash', str(SCRIPT)], env=dict(os.environ, GRAF_APT_ATTEMPTS='9'), text=True, capture_output=True)
    assert result.returncode == 2 and 'invalid_retry_settings' in result.stderr
