"""Exercise the browser preparation command with a disposable local Playwright CLI."""
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
HELPER = ROOT / 'infra/scripts/prepare-ci-browser.py'
URL = 'https://security.ubuntu.com/ubuntu/pool/main/c/cups/libcups2t64_2.4.7-1.2ubuntu7.16_amd64.deb'
NOT_FOUND = '404  Not Found [IP: 91.189.92.23 443]'
SUMMARY = 'E: Unable to fetch some archives, maybe run apt-get update or try with --fix-missing?'
ERR = 'Err:2 https://security.ubuntu.com/ubuntu noble-security/main amd64 libcups2t64 amd64 2.4.7-1.2ubuntu7.16'
OUT = f'{ERR}\n  {NOT_FOUND}\nFetched 1 MB in 1s\nFailed to install browser dependencies\nError: Installation process exited with code: 100\n'
STDERR = f'E: Failed to fetch {URL}  {NOT_FOUND}\n{SUMMARY}\n'
FAIL = (1, OUT, STDERR)
OK = (0, '', '')
DEPS = ['install-deps', 'chromium', 'webkit']
BROWSERS = ['install', 'chromium', 'webkit']


@pytest.mark.parametrize('sequence,expected,rc', [
    ([OK, OK], [DEPS, BROWSERS], 0),
    ([FAIL, OK, OK], [DEPS, DEPS, BROWSERS], 0),
    ([(1, 'Installing dependencies...\nGet:1 https://archive.ubuntu.com/ubuntu noble InRelease [126 kB]\n'
          'Reading package lists...\nThe following NEW packages will be installed:\n  libcups2t64\n'
          'Need to get 1 MB/2 MB of archives.\n' + OUT, STDERR), OK, OK], [DEPS, DEPS, BROWSERS], 0),
    ([(1, OUT, STDERR.rstrip())], [DEPS], 1),
    ([(1, OUT.replace('404  Not Found', '503  Service Unavailable'), STDERR)], [DEPS], 1),
    ([(1, OUT + 'W: incomplete data\n', STDERR)], [DEPS], 1),
    ([FAIL, FAIL], [DEPS, DEPS], 1),
    ([OK, FAIL], [DEPS, BROWSERS], 1),
    ([(2, OUT, STDERR)], [DEPS], 2),
    ([(1, OUT.replace('100', '127'), STDERR)], [DEPS], 1),
    ([(1, OUT.replace(ERR, ''), STDERR)], [DEPS], 1),
    ([(1, OUT, STDERR.replace(SUMMARY, ''))], [DEPS], 1),
    ([(1, OUT, STDERR.replace('/pool/', '/dists/'))], [DEPS], 1),
    ([(1, OUT, STDERR.replace('ubuntu.com/', 'ubuntu.com.example/'))], [DEPS], 1),
    ([(1, OUT, STDERR.replace('libcups2t64_', 'other_'))], [DEPS], 1),
    ([(1, OUT, 'W: GPG error: NO_PUBKEY\n' + STDERR)], [DEPS], 1),
    ([(1, OUT, STDERR + 'E: Hash Sum mismatch\n')], [DEPS], 1),
    ([(1, OUT.replace(ERR, 'Err:1 https://bad.invalid bad\n' + ERR), STDERR)], [DEPS], 1),
    ([(1, OUT, 'private-value\n' + STDERR)], [DEPS], 1),
])
def test_browser_preparation(tmp_path, monkeypatch, capsys, sequence, expected, rc):
    spec = importlib.util.spec_from_file_location('browser_prepare', HELPER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.chdir(tmp_path)
    cli = Path('apps/server/tests/browser/node_modules/.bin/playwright')
    cli.parent.mkdir(parents=True)
    cli.write_text('''#!/usr/bin/env python3
import json, pathlib, sys
p = pathlib.Path('calls'); n = len(p.read_text().splitlines()) if p.exists() else 0
with p.open('a') as stream: print(json.dumps(sys.argv[1:]), file=stream)
rc, out, err = json.loads(pathlib.Path('sequence').read_text())[n]
sys.stdout.write(out); sys.stderr.write(err); sys.exit(rc)
''')
    cli.chmod(0o755)
    Path('sequence').write_text(json.dumps(sequence))
    delays = []
    assert module.install(sleep=delays.append) == rc
    assert [json.loads(line) for line in Path('calls').read_text().splitlines()] == expected
    assert delays == ([10] if expected.count(DEPS) == 2 else [])
    captured = capsys.readouterr()
    assert URL not in captured.out + captured.err and 'private-value' not in captured.out + captured.err
