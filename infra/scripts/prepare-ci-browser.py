"""Install the pinned Playwright tools' resources. Retry only an observed APT archive 404."""
import os
import re
import subprocess
import tempfile
import time

CLI = 'apps/server/tests/browser/node_modules/.bin/playwright'
ENGINES = ('chromium', 'webkit')
MAX_DIAGNOSTIC_BYTES = 2 * 1024 * 1024
ORIGIN = r'https://security\.ubuntu\.com/ubuntu'
PACKAGE = r'[a-z0-9][a-z0-9.+-]*'
VERSION = r'[0-9][a-zA-Z0-9.+~:-]*'
NOT_FOUND = r'404 +Not Found \[IP: [0-9a-fA-F:.]+ 443\]'
ERR = re.compile(rf'Err:\d+ {ORIGIN} noble-security/(?:main|universe|restricted|multiverse) amd64 ({PACKAGE}) (amd64|all) ({VERSION})')
FETCH = re.compile(rf'E: Failed to fetch {ORIGIN}/pool/(?:main|universe|restricted|multiverse)/[a-z0-9]+/{PACKAGE}/({PACKAGE})_({VERSION})_(amd64|all)\.deb\s+{NOT_FOUND}')
SUMMARY = 'E: Unable to fetch some archives, maybe run apt-get update or try with --fix-missing?'
FOOTER = ['Failed to install browser dependencies', 'Error: Installation process exited with code: 100']
# Fail closed on unfamiliar output. Only ordinary apt progress and package listings
# can accompany the single observed Err -> 404 diagnostic.
PROGRESS = re.compile(
    r'(?:Installing dependencies\.\.\.|Switching to root user to install dependencies\.\.\.|'
    r'Reading (?:package lists|state information)\.\.\.|Building dependency tree\.\.\.|'
    r'(?:Suggested|Recommended) packages:|The following (?:additional packages will be installed|NEW packages will be installed|packages will be upgraded):|'
    r'  [a-z0-9][a-z0-9.+:-]*(?: +[a-z0-9][a-z0-9.+:-]*)* *|'
    r'[a-z0-9.+:-]+ (?:is already the newest version \([\w.+:~-]+\)|set to manually installed)\.|'
    r'\d+ upgraded, \d+ newly installed, \d+ to remove and \d+ not upgraded\.|'
    r'Need to get [\d.,]+ [kMGT]?B(?:/[\d.,]+ [kMGT]?B)? of archives\.|After this operation, [\d.,]+ [kMGT]?B of additional disk space will be used\.|'
    r'(?:Get|Hit):\d+ https?://\S+ [\w./+~:% -]+(?: \[[\d.,]+ [kMGT]?B\])?|'
    r'Fetched [\d.,]+ [kMGT]?B in [\w .]+(?: \([\d.,]+ [kMGT]?B/s\))?)'
)


def package_404(stdout, stderr):
    if not stdout.endswith(b'\n') or not stderr.endswith(b'\n'):
        return False
    try:
        lines, errors = (value.decode('ascii').splitlines() for value in (stdout, stderr))
    except UnicodeDecodeError:
        return False
    if lines[-2:] != FOOTER or len(errors) != 2 or errors[1] != SUMMARY:
        return False
    package = FETCH.fullmatch(errors[0])
    if not package:
        return False
    name, version, arch = package.groups()
    progress = iter(lines[:-2])
    matched = False
    for line in progress:
        entry = ERR.fullmatch(line)
        if entry:
            if matched or entry.groups() != (name, arch, version) or not re.fullmatch(' +' + NOT_FOUND, next(progress, '')):
                return False
            matched = True
        elif line and not PROGRESS.fullmatch(line):
            return False
    return matched


def install(*, sleep=time.sleep):
    env = {**os.environ, 'LC_ALL': 'C'}
    for attempt in (1, 2):
        # Never publish arbitrary installer output. Inspect a complete bounded
        # diagnostic, not the tail of a truncated log or just the first error.
        with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
            rc = subprocess.run([CLI, 'install-deps', *ENGINES], env=env, stdout=out, stderr=err).returncode
            if rc == 0:
                print(f'browser_dependencies attempt={attempt} rc=0', flush=True)
                break
            retry = False
            if rc == 1 and attempt == 1 and out.tell() + err.tell() <= MAX_DIAGNOSTIC_BYTES:
                out.seek(0)
                err.seek(0)
                retry = package_404(out.read(), err.read())
            reason = 'ubuntu_security_deb_404' if retry else ('retry_exhausted' if attempt == 2 else 'unclassified')
            print(f'browser_dependencies attempt={attempt} rc={rc} reason={reason} retry={int(retry)}', flush=True)
            if not retry:
                return rc
        sleep(10)
    rc = subprocess.run([CLI, 'install', *ENGINES], env=env,
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode
    print(f'browser_binaries rc={rc}', flush=True)
    return rc


if __name__ == '__main__':
    raise SystemExit(install())
