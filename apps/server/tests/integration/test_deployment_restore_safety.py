"""Execute rehearsal shells with synthetic Docker/MinIO; never contact a server."""

import fcntl
import os
import shutil
import signal
import subprocess
import sys
import time
from contextlib import suppress
from pathlib import Path

import pytest

REPO = Path(__file__).parents[4]
DOCKER = r"""#!/usr/bin/env python3
import importlib.util,json,os,pathlib,shutil,subprocess,sys,time
root=pathlib.Path(os.environ['RESTORE_TEST_ROOT']); a=sys.argv[1:]
failure=os.environ.get('RESTORE_TEST_FAILURE','')
if a[0]=='start' and not os.environ.get('RESTORE_READER_PYTHON'):
 python=os.environ['RESTORE_TEST_PYTHON']
 os.execve(python,[python,__file__,*a],dict(os.environ,RESTORE_READER_PYTHON='1'))
for stage in root.glob('graf-rec-restore.*'):
 if stage.stat().st_mode & 0o777 != 0o700:sys.exit(9)
 log=stage/'commands.log'
 if log.exists() and log.stat().st_mode & 0o777 != 0o600:sys.exit(9)
with (root/'calls').open('a') as log:log.write(repr(a)+'\n')
reader=root/'reader-container.json'
def hold(target):
 if os.environ.get('RESTORE_TEST_CREATE_WAIT')==target:
  (root/'create-started').touch()
  while not (root/'create-release').exists():time.sleep(0.01)
if a[0]=='create':
 name=a[a.index('--name')+1]; label=a[a.index('--label')+1].split('=',1)
 image=a[a.index('--entrypoint')+2]
 row={'Id':'a'*64,'Name':'/'+name,'Image':image,'Config':{'Labels':dict([label])},
      'State':{'Running':False,'Status':'created','ExitCode':0},'args':a}
 if failure=='reader-collision':row['Config']['Labels']={}
 reader.write_text(json.dumps(row))
 hold('reader-create')
 print('a'*64)
 sys.exit(7 if failure in ('reader-collision','reader-create-unknown') else 0)
if a[:2]==['container','inspect']:
 if failure=='reader-inspect':sys.exit(7)
 print(json.dumps([json.loads(reader.read_text())]));sys.exit(0)
if a[0]=='start':
 hold('reader-start')
 row=json.loads(reader.read_text());row['State']['Running']=True;reader.write_text(json.dumps(row))
 hold('reader-readback')
 if failure=='reader-get':sys.exit(7)
 mounts={}
 for index,value in enumerate(row['args']):
  if value=='--mount':
   parts=dict(item.split('=',1) for item in row['args'][index+1].split(',') if '=' in item)
   mounts[parts['destination']]=parts['source']
 assert all('readonly' in row['args'][i+1] for i,x in enumerate(row['args']) if x=='--mount')
 assert '--read-only' in row['args'] and row['args'][row['args'].index('--user')+1]==f'{os.geteuid()}:{os.getegid()}'
 def load(name,path):
  spec=importlib.util.spec_from_file_location(name,path);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
 helpers=load('object_unit',os.environ['RESTORE_TEST_OBJECT_HELPERS'])
 checker=load('object_checker',mounts['/checker.py'])
 client=helpers.Client(root/'restored-objects')
 if failure=='reader-corrupt':client.data['object']=b'X'*len(client.data['object'])
 if failure=='reader-source-change':(root/'backup/minio-objects/object').write_bytes(b'changed')
 import minio
 minio.Minio=lambda *args,**kwargs:client
 checker.Path=lambda p: pathlib.Path(mounts.get(str(p),p))
 import contextlib,io
 output=io.StringIO()
 with contextlib.redirect_stdout(output):
  status=checker.main(['verify',mounts['/source'],mounts['/manifest'],row['Config']['Labels']['org.2brain.graf.restore-readback']])
 (root/'reader-output').write_text(output.getvalue());sys.stdout.write(output.getvalue())
 row['State']={'Running':False,'Status':'exited','ExitCode':status};reader.write_text(json.dumps(row))
 sys.exit(status)
if a[:2]==['rm','--force']:
 if os.environ.get('RESTORE_TEST_CLEANUP_WAIT'):
  (root/'cleanup-started').touch()
  deadline=time.monotonic()+10
  while not (root/'cleanup-release').exists():
   if time.monotonic()>deadline:sys.exit(7)
   time.sleep(0.01)
 if failure=='reader-cleanup':sys.exit(7)
 row=json.loads(reader.read_text());assert row['Config']['Labels'].get('org.2brain.graf.restore-readback')
 reader.unlink()
 if failure=='reader-cleanup-source-change':(root/'backup/minio-objects/object').write_bytes(b'changed during cleanup')
 if failure=='reader-manifest-replace':
  manifest=next(root.glob('graf-rec-restore.*/object-manifest.json'))
  replacement=manifest.with_suffix('.replacement');replacement.write_bytes(manifest.read_bytes());replacement.chmod(0o600)
  replacement.replace(manifest)
 if failure=='reader-parent-replace':
  manifest=next(root.glob('graf-rec-restore.*/object-manifest.json'));parent=manifest.parent
  parent.rename(root/'replaced-staging');parent.mkdir(mode=0o700)
  (parent/'foreign-keep').write_text('foreign data')
  (root/'replaced-staging/object-manifest.json').rename(manifest)
 sys.exit(0)
if a[:2]==['container','ls']:
 if failure=='reader-cleanup-readback':sys.exit(7)
 if reader.exists():print('a'*64)
 sys.exit(0)
if a[0]=='compose' and 'ps' in a:
 if os.environ.get('RESTORE_TEST_FORWARD'):
  print(('1' if a[-1]=='rec-postgres' else '2')*64)
 else:print('synthetic-postgres')
 sys.exit(0)
if a[0]=='exec' or (a[0]=='compose' and 'exec' in a):
 if a[0]=='exec':
  assert os.environ.get('RESTORE_TEST_FORWARD') and a[1:3]==['-i','1'*64]
  cmd=a[3:]
 else:cmd=a[a.index('rec-postgres')+1:]
 tool=cmd[0]
 if tool=='createdb':
  schema=cmd[-1].startswith('rec_restore_schema_')
  if os.environ.get('RESTORE_TEST_CREATE_WAIT')==('schema' if schema else 'database'):
   import time
   (root/'create-started').touch()
   deadline=time.monotonic()+10
   while not (root/'create-release').exists():
    if time.monotonic()>deadline:sys.exit(7)
    time.sleep(0.01)
  if failure==('schema-create' if schema else 'createdb'):
   (root/('foreign-schema' if schema else 'foreign-db')).write_text(cmd[-1]);sys.exit(7)
  (root/('owned-schema' if schema else 'owned-db')).write_text(cmd[-1]);sys.exit(0)
 if tool=='dropdb':
  hold('shell-database-cleanup')
  schema=cmd[-1].startswith('rec_restore_schema_')
  if failure==('schema-cleanup' if schema else 'database-cleanup'):sys.exit(7)
  target=root/('owned-schema' if schema else 'owned-db')
  target.unlink();sys.exit(0)
 if tool=='pg_restore':
  sys.stdin.buffer.read();sys.exit(7 if failure=='restore' else 0)
 if tool=='psql':
  if '-Atqc' in cmd:
   schema='rec_restore_schema_' in cmd[-1]
   if failure==('schema-readback' if schema else 'database-readback'):sys.exit(7)
   print('1' if (root/('owned-schema' if schema else 'owned-db')).exists() else '0');sys.exit(0)
  sys.stdin.read();sys.exit(7 if failure=='schema-restore' else 0)
 if tool=='sh':
  command=cmd[2]
  stage=root/'container-stage'
  if 'mktemp ' in command:
   if os.environ.get('RESTORE_TEST_CREATE_WAIT')=='staging':
    import time
    (root/'create-started').touch()
    while not (root/'create-release').exists():time.sleep(0.01)
   if failure=='staging-create':sys.exit(7)
   stage.mkdir(mode=0o700);print('/var/lib/postgresql/data/twobrain-rec-backup.TEST123');sys.exit(0)
  if 'rm -rf ' in command:
   if failure=='staging-cleanup':sys.exit(7)
   shutil.rmtree(stage);sys.exit(0)
  if 'exec psql ' in command:
   sys.stdin.read()
   if failure=='inventory':sys.exit(7)
   for artifact in ('schema.sql','inventory.jsonl'):
    (stage/artifact).write_text('synthetic');(stage/artifact).chmod(0o600)
   sys.exit(0)
 sys.exit(8)
if a[0]=='cp':
 if failure=='metadata-copy':sys.exit(7)
 artifact=a[1].rsplit('/',1)[1];assert artifact in ('schema.sql','inventory.jsonl')
 if failure=='metadata-link':pathlib.Path(a[2]).symlink_to(root/'unrelated');sys.exit(0)
 if failure=='metadata-hardlink':os.link(root/'unrelated',a[2]);sys.exit(0)
 shutil.copyfile(root/'container-stage'/artifact,a[2]);sys.exit(0)
if a[0]=='run':
 cmd=a[a.index('-c')+1]
 env=dict(os.environ)
 for flag_index,value in enumerate(a):
  if value=='-v':
   mount=a[flag_index+1]; source,dest,*_=mount.split(':')
   cmd=cmd.replace(dest,source)
  if value=='-e':
   key,value=a[flag_index+1].split('=',1)
   env[key]=value
 os.umask(0o022)
 sys.exit(subprocess.call(['sh','-c',cmd],env=env))
sys.exit(8)
"""
MC = r"""#!/usr/bin/env python3
import json,os,pathlib,shutil,sys
root=pathlib.Path(os.environ['RESTORE_TEST_ROOT']);a=sys.argv[1:]
failure=os.environ.get('RESTORE_TEST_FAILURE','')
if a[0]=='alias':sys.exit(0)
if a[0]=='mb':
 if os.environ.get('RESTORE_TEST_CREATE_WAIT')=='bucket':
  import time
  (root/'create-started').touch()
  deadline=time.monotonic()+10
  while not (root/'create-release').exists():
   if time.monotonic()>deadline:sys.exit(7)
   time.sleep(0.01)
 if failure=='bucket-create':
  (root/'foreign-bucket').write_text(a[-1]);sys.exit(0 if '--ignore-existing' in a else 7)
 (root/'owned-bucket').write_text(a[-1]);sys.exit(0)
if a[0]=='mirror':
 if os.environ.get('RESTORE_TEST_WAIT'):
  import time
  (root/'mirror-started').touch()
  deadline=time.monotonic()+10
  while not (root/'mirror-release').exists():
   if time.monotonic()>deadline:sys.exit(7)
   time.sleep(0.01)
 if failure=='mirror':sys.exit(7)
 shutil.copytree(a[-2],root/'restored-objects');sys.exit(0)
if a[0]=='rb':
 if (root/'reader-container.json').exists():sys.exit(9)
 if os.environ.get('RESTORE_TEST_CREATE_WAIT')=='shell-bucket-cleanup':
  import time
  (root/'create-started').touch()
  while not (root/'create-release').exists():time.sleep(0.01)
 if failure=='bucket-cleanup':sys.exit(7)
 target=root/('owned-bucket' if (root/'owned-bucket').exists() else 'foreign-bucket')
 target.unlink();sys.exit(0)
if a[0]=='ls':
 if failure=='bucket-readback':sys.exit(7)
 if (root/'owned-bucket').exists():print(json.dumps({'key':(root/'owned-bucket').read_text().split('/')[-1]+'/'}))
 sys.exit(0)
sys.exit(8)
"""


@pytest.fixture
def restore_env(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    bindir = tmp_path / "bin"
    bindir.mkdir()
    (bindir / "python3").symlink_to(sys.executable)
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    for name in ("rehearse-rec-restore.sh", "rec-db-backup-inventory.sql"):
        shutil.copyfile(REPO / "infra/scripts" / name, scripts / name)
    (scripts / "rehearse-rec-restore.sh").chmod(0o700)
    shutil.copyfile(REPO / "infra/scripts/rec-object-verify.py", scripts / "rec-object-verify.py")
    (scripts / "release-images.py").write_text("print('sha256:' + 'b' * 64)\n")
    # Shell ownership/signal tests isolate the verifier. Native snapshot tests
    # execute the real verifier against migration-backed PostgreSQL metadata.
    (scripts / "rec-db-verify.py").write_text(
        "import os,sys\nsys.exit(7 if os.environ.get('RESTORE_TEST_FAILURE') == "
        "('preflight' if len(sys.argv)==3 else 'comparison') else 0)\n"
    )
    for name, text in [("docker", DOCKER), ("mc", MC)]:
        p = bindir / name
        p.write_text(text)
        p.chmod(0o700)
    backup = tmp_path / "backup"
    backup.mkdir()
    (backup / "postgres.dump").write_bytes(b"synthetic database")
    (backup / "schema.sql").write_text("synthetic schema")
    (backup / "minio-objects").mkdir(mode=0o700)
    (backup / "minio-objects/object").write_bytes(b"synthetic object bytes")
    (backup / "minio-objects/object").chmod(0o600)
    for name in ["user", "password", "unrelated"]:
        (tmp_path / name).write_text("synthetic")
    return {
        "PATH": str(bindir) + os.pathsep + os.environ["PATH"],
        "LANG": "C.UTF-8",
        "RESTORE_TEST_ROOT": str(tmp_path),
        "RESTORE_TEST_OBJECT_HELPERS": str(REPO / "apps/server/tests/unit/test_rec_object_verify.py"),
        "RESTORE_TEST_PYTHON": sys.executable,
        "RESTORE_BACKUP_REFERENCE": str(backup),
        "GRAF_RELEASE_MC_IMAGE": "synthetic-mc",
        "TWOBRAIN_MINIO_ROOT_USER_FILE": str(tmp_path / "user"),
        "TWOBRAIN_MINIO_ROOT_PASSWORD_FILE": str(tmp_path / "password"),
        "TMPDIR": str(tmp_path),
    }


def rehearsal(env):
    return subprocess.run(
        [str(Path(env["RESTORE_TEST_ROOT"]) / "scripts/rehearse-rec-restore.sh"), "--execute"],
        cwd=env["RESTORE_TEST_ROOT"],
        env=env,
        text=True,
        capture_output=True,
        timeout=15,
    )


def test_forward_restore_cannot_resolve_stores_in_a_project_from_the_environment(restore_env):
    import ast

    root = Path(restore_env["RESTORE_TEST_ROOT"])
    scripts = root / "scripts"
    (scripts / "release-images.py").write_text('print("synthetic-mc")\n')
    (scripts / "verify-rec-object-backup.py").touch()
    backup = root / "backup"
    for artifact in ("inventory.jsonl", "checksums.sha256", "minio-inventory.jsonl"):
        (backup / artifact).touch()
    result = subprocess.run(
        [str(scripts / "rehearse-rec-restore.sh"), "--execute", "--forward-attempt", "a" * 32],
        cwd=root, env={**restore_env, "COMPOSE_PROJECT_NAME": "unrelated-project"},
        text=True, capture_output=True, timeout=15,
    )
    assert result.returncode == 1  # Fake stores do not provide valid container IDs.
    calls = [ast.literal_eval(line) for line in (root / "calls").read_text().splitlines()]
    assert calls == [
        ["compose", "--project-name", "twobrain-rec", "-f", "infra/docker-compose.yml", "ps", "-q", service]
        for service in ("rec-postgres", "rec-minio")
    ]


@pytest.mark.parametrize("failure", ["", "attestation", "object-verification"])
def test_forward_restore_uses_attested_copy_without_legacy_reader(restore_env, failure):
    root = Path(restore_env["RESTORE_TEST_ROOT"])
    scripts = root / "scripts"
    backup = root / "backup"
    for artifact in ("inventory.jsonl", "checksums.sha256", "minio-inventory.jsonl"):
        (backup / artifact).write_text(artifact)
    (scripts / "release-images.py").write_text("""
import os, sys
from pathlib import Path
action, lock, descriptor, attempt_key, attempt, backup_key, backup, stage_key, stage = sys.argv[1:]
assert (action, lock, attempt_key, attempt, backup_key, stage_key) == (
    'check-forward-backup', '--deployment-lock-fd', '--attempt-id', 'a' * 32,
    '--backup-directory', '--rehearsal-copy',
)
assert os.path.samestat(os.fstat(int(descriptor)), os.stat('.git/twobrain-rec-deploy.lock'))
assert Path(backup) == Path(os.environ['RESTORE_BACKUP_REFERENCE'])
for artifact in ('postgres.dump', 'schema.sql', 'inventory.jsonl', 'checksums.sha256', 'minio-inventory.jsonl'):
    assert (Path(backup) / artifact).read_bytes() == (Path(stage) / artifact).read_bytes()
assert Path(stage).name == 'attested'
Path('attestation-checked').touch()
if os.environ.get('RESTORE_TEST_FAILURE') == 'attestation':
    sys.exit(7)
print('pinned-synthetic-mc')
""")
    (scripts / "verify-rec-object-backup.py").write_text(r"""
import os, sys
from pathlib import Path
action, source, artifact, bucket = sys.argv[1:]
assert bucket.startswith('twobrain-rec-restore-rehearsal-')
if action == '--prepare-rehearsal':
    assert Path(source) == Path(os.environ['RESTORE_BACKUP_REFERENCE'])
    assert Path(artifact).parent.name == 'attested'
    print("printf '%s\\n' restored-manifest")
else:
    assert action == '--verify-rehearsal' and Path(source).parent.name == 'attested'
    assert Path(artifact).read_text() == 'restored-manifest\n'
    Path('object-verification-reached').touch()
    sys.exit(7 if os.environ.get('RESTORE_TEST_FAILURE') == 'object-verification' else 0)
""")
    result = subprocess.run(
        [str(scripts / "rehearse-rec-restore.sh"), "--execute", "--forward-attempt", "a" * 32],
        cwd=root, env={**restore_env, "RESTORE_TEST_FORWARD": "1", "RESTORE_TEST_FAILURE": failure},
        text=True, capture_output=True, timeout=15,
    )
    assert not (root / "owned-db").exists() and not (root / "owned-schema").exists()
    assert not (root / "owned-bucket").exists() and not (root / "container-stage").exists()
    assert not list(root.glob("graf-rec-restore.*"))
    assert (root / "attestation-checked").exists(), result.stdout + result.stderr
    if failure == "attestation":
        assert not (root / "calls").exists()
    else:
        assert (root / "object-verification-reached").exists(), result.stdout + result.stderr
        calls = (root / "calls").read_text()
        assert "'exec', '-i', '" + "1" * 64 in calls
        assert "'--network', 'container:" + "2" * 64 in calls
        assert "pinned-synthetic-mc" in calls
        assert "mc mirror" not in calls and "'create'" not in calls
    if failure:
        assert result.returncode != 0 and "restore_rehearsal_result=pass" not in result.stdout
    else:
        assert result.returncode == 0, result.stdout + result.stderr
        assert result.stdout.splitlines() == [
            "restore_rehearsal_result=pass",
            f"backup_reference={backup}",
            "postgres_restore_result=pass",
            "object_restore_mode=verified-forward-manifest",
            "cleanup_result=pass",
        ]


def test_restore_cleans_only_confirmed_own_targets_before_pass(restore_env):
    root = Path(restore_env["RESTORE_TEST_ROOT"])
    r = rehearsal(restore_env)
    assert r.returncode == 0, r.stderr
    assert r.stdout.splitlines() == [
        "restore_rehearsal_result=pass",
        f"backup_reference={root / 'backup'}",
        "postgres_restore_result=pass",
        "object_restore_mode=verified-legacy-file-readback",
        "cleanup_result=pass",
    ]
    assert not (root / "owned-db").exists() and not (root / "owned-bucket").exists()
    assert not list(root.glob("graf-rec-restore.*"))
    assert (root / "unrelated").read_text() == "synthetic"
    assert "/postgres.dump'" not in (root / "calls").read_text()  # No shared container dump.
    assert not (root / "owned-schema").exists() and not (root / "container-stage").exists()


def test_restore_runs_object_reader_before_bucket_cleanup(restore_env):
    root = Path(restore_env["RESTORE_TEST_ROOT"])
    result = rehearsal(restore_env)
    assert result.returncode == 0, result.stdout + result.stderr
    calls = (root / "calls").read_text()
    assert "'create'" in calls and "'start', '--attach'" in calls
    assert calls.index("'start', '--attach'") < calls.index("mc rb ")
    assert "'rm', '--force'" in calls
    assert calls.index("'rm', '--force'") < calls.index("mc rb ")


@pytest.mark.parametrize("failure", ["reader-corrupt", "reader-get", "reader-source-change", "reader-cleanup-source-change", "reader-manifest-replace", "reader-parent-replace", "reader-create-unknown",
                                     "reader-collision", "reader-inspect", "reader-cleanup", "reader-cleanup-readback"])
def test_restore_reader_failure_rejects_pass_and_preserves_unknown_targets(restore_env, failure):
    root = Path(restore_env["RESTORE_TEST_ROOT"])
    result = rehearsal({**restore_env, "RESTORE_TEST_FAILURE": failure})
    assert result.returncode != 0 and "restore_rehearsal_result=pass" not in result.stdout
    unknown = failure in {"reader-collision", "reader-inspect", "reader-cleanup", "reader-cleanup-readback",
                          "reader-manifest-replace", "reader-parent-replace"}
    assert (root / "owned-bucket").exists() == unknown
    assert bool(list(root.glob("graf-rec-restore.*"))) == unknown
    if failure != "reader-parent-replace":
        assert not (root / "owned-db").exists() and not (root / "owned-schema").exists()
    if failure == "reader-collision":
        assert (root / "reader-container.json").exists()
        assert "'rm', '--force'" not in (root / "calls").read_text()
    if failure == "reader-parent-replace":
        foreign = next(root.glob("graf-rec-restore.*/foreign-keep"))
        assert foreign.read_text() == "foreign data"
        assert sorted(p.name for p in foreign.parent.iterdir()) == ["foreign-keep", "object-manifest.json"]
    if not unknown:
        assert not (root / "reader-container.json").exists()


@pytest.mark.parametrize("phase", ["readback", "cleanup"])
def test_restore_reader_timeout_is_bounded_and_preserves_unconfirmed_cleanup(restore_env, phase):
    root = Path(restore_env["RESTORE_TEST_ROOT"])
    support = root / "support"
    support.mkdir()
    (support / "sitecustomize.py").write_text(
        "import os,pathlib,signal,sys,threading,time\n"
        "if sys.argv[1:2] == ['container']:\n"
        + (
            " def trigger():\n"
            "  while not pathlib.Path(os.environ['RESTORE_TEST_ROOT'],'create-started').exists():time.sleep(0.01)\n"
            "  signal.setitimer(signal.ITIMER_REAL,0.1)\n"
            " threading.Thread(target=trigger,daemon=True).start()\n"
            if phase == "readback" else
            " original=signal.setitimer\n"
            " signal.setitimer=lambda which,seconds:original(which,min(seconds,1))\n"
        )
    )
    env = {**restore_env, "PYTHONPATH": str(support)}
    if phase == "readback":
        env["RESTORE_TEST_CREATE_WAIT"] = "reader-readback"
    else:
        env["RESTORE_TEST_CLEANUP_WAIT"] = "1"
    started = time.monotonic()
    result = rehearsal(env)
    assert time.monotonic() - started < 10
    assert result.returncode != 0 and "restore_rehearsal_result=pass" not in result.stdout
    assert not (root / "owned-db").exists() and not (root / "owned-schema").exists()
    assert (root / "unrelated").read_text() == "synthetic"
    if phase == "cleanup":
        assert (root / "cleanup-started").exists() and (root / "reader-container.json").exists()
        assert (root / "owned-bucket").exists()
        stages = list(root.glob("graf-rec-restore.*"))
        assert len(stages) == 1 and not (stages[0] / "object-manifest.json.cleanup").exists()
        assert "mc rb " not in (root / "calls").read_text()
    else:
        assert (root / "create-started").exists()
        assert not (root / "reader-container.json").exists() and not (root / "owned-bucket").exists()
        assert not list(root.glob("graf-rec-restore.*"))


@pytest.mark.parametrize("phase", ["reader-container-cleanup", "shell-bucket-cleanup", "shell-database-cleanup"])
@pytest.mark.parametrize("timeout", [False, True])
def test_restore_shell_cleanup_has_one_deadline_and_survives_stop(restore_env, phase, timeout):
    root = Path(restore_env["RESTORE_TEST_ROOT"])
    env = {**restore_env, "RESTORE_TEST_CREATE_WAIT": phase}
    event = "create-started"
    if phase == "reader-container-cleanup":
        env["RESTORE_TEST_CLEANUP_WAIT"] = "1"
        event = "cleanup-started"
    if timeout:
        support = root / "support"
        support.mkdir()
        (support / "sitecustomize.py").write_text(
            "import os,pathlib,signal,sys\n"
            "if sys.argv[0] == '-':\n"
            " original=signal.setitimer\n"
            " def timer(which,seconds):\n"
            "  if seconds>0 and sys._getframe(1).f_locals.get('deadline') is not None:\n"
            "   with pathlib.Path(os.environ['RESTORE_TEST_ROOT'],'cleanup-timers').open('a') as log:log.write('start\\n')\n"
            "  return original(which,min(seconds,2))\n"
            " signal.setitimer=timer\n"
        )
        env["PYTHONPATH"] = str(support)
    first = subprocess.Popen([str(root / "scripts/rehearse-rec-restore.sh"), "--execute"],
                             cwd=root, env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        deadline = time.monotonic() + 8
        while not (root / event).exists() and first.poll() is None and time.monotonic() < deadline:
            time.sleep(0.01)
        assert (root / event).exists()
        assert (root / "reader-container.json").exists() == (phase == "reader-container-cleanup")
        second = rehearsal(restore_env)
        assert second.returncode != 0 and "deployment_or_rehearsal_running" in second.stdout
        for stop in (signal.SIGHUP, signal.SIGINT, signal.SIGTERM):
            first.send_signal(stop)
            time.sleep(0.02)
        if timeout:
            output, error = first.communicate(timeout=8)
        else:
            assert first.poll() is None
            (root / "create-release").touch()
            (root / "cleanup-release").touch()
            output, error = first.communicate(timeout=8)
    finally:
        (root / "create-release").touch()
        (root / "cleanup-release").touch()
        if first.poll() is None:
            first.kill()
            first.communicate(timeout=8)
    assert first.returncode != 0, error
    assert "restore_rehearsal_result=failed" in output and "restore_rehearsal_result=pass" not in output
    assert (root / "unrelated").read_text() == "synthetic"
    if timeout:
        assert "cleanup_timeout_resources_unverified" in output
        assert (root / "cleanup-timers").read_text() == "start\n"
        assert (root / "owned-db").exists() and (root / "owned-schema").exists()
        assert list(root.glob("graf-rec-restore.*"))
        if phase == "reader-container-cleanup":
            assert (root / "reader-container.json").exists() and (root / "owned-bucket").exists()
            assert not list(root.glob("graf-rec-restore.*/object-manifest.json.cleanup"))
            assert "mc rb " not in (root / "calls").read_text()
    else:
        assert not (root / "owned-db").exists() and not (root / "owned-schema").exists()
        assert not (root / "owned-bucket").exists() and not list(root.glob("graf-rec-restore.*"))


@pytest.mark.parametrize("stop", [signal.SIGHUP, signal.SIGINT, signal.SIGTERM])
@pytest.mark.parametrize("target", ["reader-create", "reader-start", "reader-readback"])
def test_restore_reader_stop_finishes_cleanup_under_lock(restore_env, stop, target):
    root = Path(restore_env["RESTORE_TEST_ROOT"])
    first = subprocess.Popen([str(root / "scripts/rehearse-rec-restore.sh"), "--execute"],
                             cwd=root, env={**restore_env, "RESTORE_TEST_CREATE_WAIT": target,
                                            "RESTORE_TEST_CLEANUP_WAIT": "1"},
                             text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        deadline = time.monotonic() + 8
        while not (root / "create-started").exists() and first.poll() is None and time.monotonic() < deadline:
            time.sleep(0.01)
        assert (root / "create-started").exists()
        first.send_signal(stop)
        deadline = time.monotonic() + 5
        while not (root / "cleanup-started").exists() and first.poll() is None and time.monotonic() < deadline:
            time.sleep(0.01)
        assert (root / "cleanup-started").exists()
        second = rehearsal(restore_env)
        assert second.returncode != 0 and "deployment_or_rehearsal_running" in second.stdout
        # Repeated stops do not interrupt deletion of our own reader container.
        first.send_signal(stop)
    finally:
        (root / "create-release").touch()
        (root / "cleanup-release").touch()
        output, error = first.communicate(timeout=15)
    assert first.returncode != 0, error
    assert "restore_rehearsal_result=pass" not in output
    assert not (root / "reader-container.json").exists() and not (root / "owned-bucket").exists()
    assert not list(root.glob("graf-rec-restore.*"))


@pytest.mark.parametrize("phase", ["before-cleanup", "during-cleanup"])
@pytest.mark.parametrize("mode", ["legacy", "forward"])
@pytest.mark.parametrize(("victim", "loss"), [
    ("coordinator", signal.SIGKILL), ("limiter", signal.SIGKILL), ("shell", signal.SIGKILL),
    ("limiter", signal.SIGSTOP), ("shell", signal.SIGSTOP),
], ids=["coordinator-killed", "limiter-killed", "shell-killed", "limiter-stopped", "shell-stopped"])
def test_restore_stops_its_group_on_supervision_loss(restore_env, phase, mode, victim, loss):
    root = Path(restore_env["RESTORE_TEST_ROOT"])
    support = root / "support"
    support.mkdir()
    (support / "sitecustomize.py").write_text("""
import os, subprocess
from pathlib import Path

spawn = subprocess.Popen
def identify_limiter(args, *rest, **options):
    if args[:1] == ["sh"] and args[1].endswith("rehearse-rec-restore.sh"):
        root = Path(os.environ["RESTORE_TEST_ROOT"])
        (root / "synthetic-limiter").write_text(str(os.getpid()))
        process = spawn(args, *rest, **options)
        (root / "synthetic-shell").write_text(str(process.pid))
        return process
    return spawn(args, *rest, **options)
subprocess.Popen = identify_limiter
""")
    args = [str(root / "scripts/rehearse-rec-restore.sh"), "--execute"]
    env = {**restore_env, "PYTHONPATH": str(support),
           "RESTORE_TEST_CREATE_WAIT": "schema" if phase == "before-cleanup" else "shell-bucket-cleanup"}
    if mode == "forward":
        args.extend(["--forward-attempt", "a" * 32])
        env["RESTORE_TEST_FORWARD"] = "1"
        for name in ("inventory.jsonl", "checksums.sha256", "minio-inventory.jsonl"):
            (root / "backup" / name).touch()
        (root / "scripts/verify-rec-object-backup.py").touch()
    first = subprocess.Popen(
        args, cwd=root, env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    stopped_limiter = None
    try:
        marker = root / "create-started"
        deadline = time.monotonic() + 8
        while not marker.exists() and first.poll() is None and time.monotonic() < deadline:
            time.sleep(0.01)
        assert marker.exists()
        limiter = int((root / "synthetic-limiter").read_text())
        shell = int((root / "synthetic-shell").read_text())
        assert limiter != first.pid and limiter == os.getpgid(limiter)
        assert shell != limiter and os.getpgid(shell) == limiter

        with (root / ".git/twobrain-rec-deploy.lock").open() as lock, pytest.raises(BlockingIOError):
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        os.kill({"coordinator": first.pid, "limiter": limiter, "shell": shell}[victim], loss)
        if victim == "limiter" and loss == signal.SIGSTOP:
            stopped_limiter = limiter
        output, errors = first.communicate(timeout=4)
        assert first.returncode == (-signal.SIGKILL if victim == "coordinator" else 1), errors
        assert "restore_rehearsal_result=pass" not in output
        if victim != "coordinator":
            assert "reason=cleanup_timeout_resources_unverified" in output
        with (root / ".git/twobrain-rec-deploy.lock").open() as lock:
            deadline = time.monotonic() + 1
            while True:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        raise
                    time.sleep(0.01)
    finally:
        if first.poll() is None:
            if stopped_limiter is not None:
                with suppress(ProcessLookupError, PermissionError):
                    os.killpg(stopped_limiter, signal.SIGKILL)
            first.kill()
            first.communicate(timeout=5)
    assert (root / "owned-db").exists()
    assert (root / "owned-bucket").exists() == (phase == "during-cleanup")
    assert (root / "unrelated").read_text() == "synthetic"


def test_restore_cannot_succeed_after_coordinator_observes_limiter_stop(restore_env):
    root = Path(restore_env["RESTORE_TEST_ROOT"])
    support = root / "support"
    support.mkdir()
    (support / "sitecustomize.py").write_text("""
import os
from types import SimpleNamespace

waitid = os.waitid
def observe_stop_before_success(idtype, pid, options):
    status = waitid(idtype, pid, options)
    # Model STOP already observed followed by CONT and exit before the group signal.
    if options & os.WSTOPPED and not options & os.WNOHANG and status.si_code == os.CLD_EXITED:
        assert status.si_status == 0
        return SimpleNamespace(si_code=os.CLD_STOPPED)
    return status
os.waitid = observe_stop_before_success
""")
    result = rehearsal({**restore_env, "PYTHONPATH": str(support)})
    assert result.returncode == 1, result.stderr
    assert result.stdout.endswith("reason=cleanup_timeout_resources_unverified\n")
    assert not (root / "owned-db").exists() and not (root / "owned-bucket").exists()


def test_restore_never_launches_commands_when_coordinator_dies_before_limiter_is_ready(restore_env):
    root = Path(restore_env["RESTORE_TEST_ROOT"])
    support = root / "support"
    support.mkdir()
    (support / "sitecustomize.py").write_text("""
import os, time
from pathlib import Path
original = os.setsid
def delayed_setsid():
    root = Path(os.environ["RESTORE_TEST_ROOT"])
    (root / "limiter-waiting").touch()
    deadline = time.monotonic() + 5
    while not (root / "limiter-release").exists() and time.monotonic() < deadline:
        time.sleep(0.01)
    return original()
os.setsid = delayed_setsid
""")
    coordinator = subprocess.Popen(
        [str(root / "scripts/rehearse-rec-restore.sh"), "--execute"],
        cwd=root, env={**restore_env, "PYTHONPATH": str(support)},
        text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    try:
        marker = root / "limiter-waiting"
        deadline = time.monotonic() + 5
        while not marker.exists() and coordinator.poll() is None and time.monotonic() < deadline:
            time.sleep(0.01)
        assert marker.exists()
        coordinator.kill()
        coordinator.wait(timeout=2)
    finally:
        (root / "limiter-release").touch()
        if coordinator.poll() is None:
            coordinator.kill()
        output, errors = coordinator.communicate(timeout=5)
    assert coordinator.returncode == -signal.SIGKILL, errors
    assert not output and not errors
    assert not (root / "calls").exists()
    assert not list(root.glob("graf-rec-restore.*"))


def test_restore_bounds_stalled_shell_launch_after_coordinator_dies(restore_env):
    root = Path(restore_env["RESTORE_TEST_ROOT"])
    support = root / "support"
    support.mkdir()
    (support / "sitecustomize.py").write_text("""
import os, subprocess, time
from pathlib import Path
spawn = subprocess.Popen
def delay_shell(args, *rest, **options):
    if args[:1] == ["sh"] and args[1].endswith("rehearse-rec-restore.sh"):
        (Path(os.environ["RESTORE_TEST_ROOT"]) / "shell-launch-blocked").touch()
        time.sleep(30)
    return spawn(args, *rest, **options)
subprocess.Popen = delay_shell
""")
    coordinator = subprocess.Popen(
        [str(root / "scripts/rehearse-rec-restore.sh"), "--execute"],
        cwd=root, env={**restore_env, "PYTHONPATH": str(support)},
        text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    try:
        marker = root / "shell-launch-blocked"
        deadline = time.monotonic() + 5
        while not marker.exists() and coordinator.poll() is None and time.monotonic() < deadline:
            time.sleep(0.01)
        assert marker.exists()
        coordinator.kill()
    finally:
        if coordinator.poll() is None:
            coordinator.kill()
        output, errors = coordinator.communicate(timeout=7)
    assert coordinator.returncode == -signal.SIGKILL, errors
    assert not output and not errors and not (root / "calls").exists()


@pytest.mark.parametrize("boundary", [
    "reader-staging", "shell-staging", "shell-helper", "shell-notification",
    "acknowledgement", "missing-arm", "stale-ack", "reader-launch", "reader-helper",
    "reader-stop-before-arm", "reader-stop-after-ack",
])
def test_restore_cleanup_starts_its_deadline_before_staging(restore_env, boundary):
    root = Path(restore_env["RESTORE_TEST_ROOT"])
    script = root / "scripts/rehearse-rec-restore.sh"
    helper = root / "scripts/rec-object-verify.py"
    source = script if boundary.startswith("shell-") or boundary == "acknowledgement" else helper
    env = dict(restore_env)
    delay = (
        "open(os.path.join(os.environ['RESTORE_TEST_ROOT'], 'cleanup-boundary'), 'w').close(); "
        "time.sleep(30)"
    )
    if boundary == "acknowledgement":
        anchor = "                readbacks.send(message[:1] + str(deadline).encode('ascii'))"
        replacement = f"                {delay}\n{anchor}"
    elif boundary == "shell-staging":
        anchor = '  if ! staging_owned 2>/dev/null; then reader_safe=0; failed=1; fi'
        replacement = f"  python3 -c \"import os,time; {delay}\"\n{anchor}"
        env["RESTORE_TEST_FAILURE"] = "mirror"
    elif boundary == "shell-helper":
        anchor = '  if ! cleanup_deadline="$(GRAF_RESTORE_CLEANUP_FD='
        replacement = '  : > "$RESTORE_TEST_ROOT/cleanup-boundary"\n  sleep 30\n' + anchor
        env["RESTORE_TEST_FAILURE"] = "mirror"
    elif boundary == "shell-notification":
        anchor = "            message, ancillary, flags, _ = requests.recvmsg("
        replacement = f"            {delay.replace('sleep(30)', 'sleep(1.25)')}\n{anchor}"
        env["RESTORE_TEST_FAILURE"] = "mirror"
    elif boundary in {"reader-staging", "reader-stop-after-ack"}:
        anchor = "        try:\n            require(identity(manifest.parent.lstat())[:5] == parent_identity)"
        if boundary == "reader-stop-after-ack":
            delay = delay.replace("time.sleep(30)", "os.kill(os.getpid(), signal.SIGSTOP)")
        replacement = anchor.replace("        try:\n", f"        try:\n            {delay}\n")
    elif boundary in {"reader-launch", "reader-helper"}:
        anchor = ("def exec_container(configuration_fd):\n" if boundary == "reader-launch"
                  else "def request_container(arguments):\n")
        replacement = anchor + f"    {delay}\n"
    elif boundary == "reader-stop-before-arm":
        anchor = "        until = cleanup_deadline(join=False)"
        stopped = delay.replace("time.sleep(30)", "os.kill(os.getpid(), signal.SIGSTOP)")
        replacement = f"        {stopped}\n{anchor}"
    elif boundary == "missing-arm":
        anchor = "        until = cleanup_deadline(join=False)"
        replacement = "        os._exit(1)"
    else:
        anchor = "        response = control.recv(65)"
        replacement = f"        if not join:\n            os._exit(1)\n{anchor}"
    original = source.read_text()
    assert original.count(anchor) == 1
    source.write_text(original.replace(anchor, replacement))
    helper_text = helper.read_text()
    budget = "cutoff = time.monotonic() + 60\n"
    assert helper_text.count(budget) == 1
    helper.write_text(helper_text.replace(budget, "cutoff = time.monotonic() + 1\n"))
    if boundary.startswith("shell-"):
        shell_text = script.read_text()
        assert shell_text.count("deadline = idle_at + 60") == 1
        script.write_text(shell_text.replace("deadline = idle_at + 60", "deadline = idle_at + 1"))

    result = rehearsal(env)
    assert result.returncode == 1, result.stderr
    assert "reason=cleanup_timeout_resources_unverified" in result.stdout
    assert "restore_rehearsal_result=pass" not in result.stdout
    assert (root / "cleanup-boundary").exists() == (boundary not in {"missing-arm", "stale-ack"})
    calls = (root / "calls").read_text()
    assert "mc rb " not in calls and "'dropdb'" not in calls and "'rm', '--force'" not in calls
    assert (root / "owned-db").exists() and (root / "owned-bucket").exists()
    assert (root / "unrelated").read_text() == "synthetic"


def test_restore_accepts_reader_confirmation_queued_before_exit(restore_env):
    root = Path(restore_env["RESTORE_TEST_ROOT"])
    script = root / "scripts/rehearse-rec-restore.sh"
    anchor = "                readbacks.send(message[:1] + str(deadline).encode('ascii'))"
    original = script.read_text()
    assert original.count(anchor) == 1
    script.write_text(original.replace(anchor, anchor + "\n"
        "                os.waitid(os.P_PID, reader.pid, os.WEXITED | os.WNOWAIT)"))

    result = rehearsal(restore_env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "restore_rehearsal_result=pass" in result.stdout
    assert not (root / "reader-container.json").exists()
    assert not (root / "owned-db").exists() and not (root / "owned-bucket").exists()


def test_restore_rejects_a_reader_stopped_before_start_permission(restore_env):
    root = Path(restore_env["RESTORE_TEST_ROOT"])
    helper = root / "scripts/rec-object-verify.py"
    original = helper.read_text()
    anchor = "def exec_container(configuration_fd):\n"
    assert original.count(anchor) == 1
    marker = root / "reader-exec-reached"
    helper.write_text(original.replace(anchor, anchor
        + "    signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
        + "    Path(os.environ['RESTORE_TEST_ROOT'], 'reader-exec-reached').touch()\n"
        + "    time.sleep(1)\n"))
    first = subprocess.Popen(
        [str(root / "scripts/rehearse-rec-restore.sh"), "--execute"], cwd=root, env=restore_env,
        text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    try:
        started = time.monotonic() + 8
        while not marker.exists() and first.poll() is None and time.monotonic() < started:
            time.sleep(0.01)
        assert marker.exists()
        first.terminate()
        output, errors = first.communicate(timeout=3)
    finally:
        if first.poll() is None:
            first.kill()
            first.communicate(timeout=5)
    assert first.returncode == 1, errors
    assert "restore_rehearsal_result=pass" not in output
    assert "reason=cleanup_timeout_resources_unverified" in output
    assert not (root / "reader-container.json").exists()
    assert (root / "owned-db").exists() and (root / "owned-bucket").exists()


def test_restore_never_publishes_pass_when_coordinator_dies_before_publication(restore_env):
    root = Path(restore_env["RESTORE_TEST_ROOT"])
    script = root / "scripts/rehearse-rec-restore.sh"
    publication_boundary = '  if [ "$result" = 0 ]; then\n'
    original = script.read_text()
    assert original.count(publication_boundary) == 1
    delay_to_deadline = """\
    : > "${RESTORE_TEST_ROOT}/publication-delayed"
    python3 - "$cleanup_deadline" <<'PY_TEST_DELAY'
import sys, time
time.sleep(max(0, float(sys.argv[1]) - time.monotonic()) + 0.02)
PY_TEST_DELAY
"""
    helper = root / "scripts/rec-object-verify.py"
    helper_text = helper.read_text()
    assert helper_text.count("cutoff = time.monotonic() + 60\n") == 1
    helper.write_text(helper_text.replace("cutoff = time.monotonic() + 60\n", "cutoff = time.monotonic() + 5\n"))
    script.write_text(original.replace(publication_boundary, publication_boundary + delay_to_deadline))

    supervisor = subprocess.Popen(
        [str(script), "--execute"], cwd=root, env=restore_env,
        text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    try:
        marker = root / "publication-delayed"
        deadline = time.monotonic() + 10
        while not marker.exists() and supervisor.poll() is None and time.monotonic() < deadline:
            time.sleep(0.01)
        assert marker.exists()
        supervisor.kill()
        output, errors = supervisor.communicate(timeout=8)
    finally:
        if supervisor.poll() is None:
            supervisor.kill()
            supervisor.wait(timeout=3)
    assert supervisor.returncode == -signal.SIGKILL, errors
    assert "restore_rehearsal_result=pass" not in output
    assert not (root / "owned-db").exists() and not (root / "owned-bucket").exists()
    assert not list(root.glob("graf-rec-restore.*"))


def test_restore_receipt_is_ascii_despite_python_stdout_encoding(restore_env):
    root = Path(restore_env["RESTORE_TEST_ROOT"])
    script = root / "scripts/rehearse-rec-restore.sh"
    original = script.read_text()
    producer = '    exec python3 - "$cleanup_deadline" "$reference" "$object_mode"'
    assert original.count(producer) == 1
    script.write_text(original.replace(producer, "    PYTHONIOENCODING=utf-16 " + producer.lstrip()))
    result = rehearsal(restore_env)
    assert result.returncode == 0, result.stderr
    assert result.stdout == (
        f"restore_rehearsal_result=pass\nbackup_reference={root / 'backup'}\n"
        "postgres_restore_result=pass\nobject_restore_mode=verified-legacy-file-readback\n"
        "cleanup_result=pass\n"
    )


@pytest.mark.parametrize("deadline_offset", [1, -1])
def test_cleanup_receipt_full_pipe_cannot_delay_bounded_refusal(deadline_offset):
    script = (REPO / "infra/scripts/rehearse-rec-restore.sh").read_text()
    _, start, section = script.partition("<<'PY_RECEIPT'\n")
    producer, end, _ = section.partition("\nPY_RECEIPT\n")
    assert start and end
    reader, writer = os.pipe()
    with os.fdopen(reader, "rb") as output, os.fdopen(writer, "wb") as full_pipe:
        os.set_blocking(full_pipe.fileno(), False)
        with suppress(BlockingIOError):
            while True:
                os.write(full_pipe.fileno(), b"f" * 512)
        os.set_blocking(full_pipe.fileno(), True)
        completed = subprocess.run(
            [sys.executable, "-c", producer, str(time.monotonic() + deadline_offset),
             "/synthetic/reference", "verified-legacy-file-readback"],
            stdout=full_pipe, stderr=subprocess.PIPE, timeout=4,
        )
        assert os.get_blocking(full_pipe.fileno())
        full_pipe.close()
        assert completed.returncode == 1 and not completed.stderr
        assert b"restore_rehearsal_result=pass" not in output.read()


@pytest.mark.parametrize(
    "failure",
    [
        "createdb",
        "restore",
        "bucket-create",
        "mirror",
        "database-cleanup",
        "bucket-cleanup",
        "bucket-readback",
        "schema-create", "schema-restore", "schema-cleanup", "schema-readback",
        "staging-create", "staging-cleanup", "inventory", "metadata-copy", "metadata-link", "metadata-hardlink", "comparison",
        "database-readback",
    ],
)
def test_restore_failure_never_passes_and_never_deletes_unowned_target(restore_env, failure):
    root = Path(restore_env["RESTORE_TEST_ROOT"])
    original_mode = (root / "unrelated").stat().st_mode
    r = rehearsal({**restore_env, "RESTORE_TEST_FAILURE": failure})
    assert r.returncode != 0
    assert "restore_rehearsal_result=pass" not in r.stdout
    calls = (root / "calls").read_text()
    if failure == "createdb":
        assert "'dropdb'" not in calls
        assert (root / "foreign-db").exists()
    if failure == "bucket-create":
        assert "mc rb " not in calls
        assert (root / "foreign-bucket").exists()
    if failure == "schema-create":
        assert (root / "foreign-schema").exists()
    if failure != "schema-cleanup":
        assert not (root / "owned-schema").exists()
    if failure not in ["database-cleanup", "bucket-cleanup", "bucket-readback"]:
        assert not (root / "owned-db").exists() and not (root / "owned-bucket").exists()
    assert (root / "unrelated").read_text() == "synthetic"
    assert (root / "unrelated").stat().st_mode == original_mode
    assert not list(root.glob("graf-rec-restore.*"))


@pytest.mark.parametrize(
    "kind", ["missing", "empty", "dump-link", "objects-link", "reference-link"]
)
def test_restore_rejects_incomplete_explicit_copy_before_docker(restore_env, kind):
    root = Path(restore_env["RESTORE_TEST_ROOT"])
    dump = root / "backup/postgres.dump"
    if kind in ["missing", "empty", "dump-link"]:
        dump.unlink()
        if kind == "empty":
            dump.touch()
        if kind == "dump-link":
            dump.symlink_to(root / "unrelated")
    elif kind == "objects-link":
        (root / "backup/minio-objects").rename(root / "original-objects")
        (root / "foreign-objects").mkdir()
        (root / "backup/minio-objects").symlink_to(
            root / "foreign-objects", target_is_directory=True
        )
    else:
        (root / "backup").rename(root / "foreign-backup")
        (root / "backup").symlink_to(root / "foreign-backup", target_is_directory=True)
    r = rehearsal(restore_env)
    assert r.returncode != 0 and "restore_rehearsal_result=pass" not in r.stdout
    assert not (root / "calls").exists()


def test_scheduled_restore_selects_only_complete_dated_graf_copies(restore_env):
    root = Path(restore_env["RESTORE_TEST_ROOT"])
    copies = root / "backups"
    copies.mkdir()
    for name in ["20261027T010101Z", "20261028T010101Z", "nginx-edge-20990101T010101Z"]:
        p = copies / name
        p.mkdir()
        (p / "postgres.dump").write_bytes(b"synthetic")
        (p / "minio-objects").mkdir()
    (copies / "20990101T010101Z").mkdir()  # Later incomplete directory.
    link = copies / "20990101T020202Z"
    link.symlink_to(copies / "20261028T010101Z", target_is_directory=True)
    ssh = root / "bin/ssh"
    ssh.write_text("""#!/usr/bin/env python3
import os,pathlib,subprocess,sys
command=sys.argv[-1]
if 'python3 -' in command:
 sys.exit(subprocess.call(['sh','-c',command]))
pathlib.Path(os.environ['RESTORE_TEST_ROOT'],'selected-command').write_text(command)
print('restore_rehearsal_result=pass')
""")
    ssh.chmod(0o700)
    env = {**restore_env, "TWOBRAIN_DEPLOY_HOST": "synthetic", "TWOBRAIN_DEPLOY_PATH": str(root)}
    env.pop("RESTORE_BACKUP_REFERENCE", None)
    r = subprocess.run(
        [str(REPO / "infra/scripts/rehearse-restore-scheduled.sh"), "--execute"],
        env=env,
        text=True,
        capture_output=True,
        timeout=15,
    )
    assert r.returncode == 0, r.stderr
    assert str(copies / "20261028T010101Z") in (root / "selected-command").read_text()
    assert "nginx-edge" not in (root / "selected-command").read_text()


@pytest.mark.parametrize(
    "case", ["legacy", "forward", "missing-reference", "empty-reference", "missing-field", "duplicate-field",
             "different-copy", "unverified-mode", "wrong-mode", "failed", "blocked", "dry-run", "ssh-failure",
             "extra-lf", "missing-lf", "nul", "unexpected-stderr"],
)
def test_strict_schedule_requires_exact_restore_receipt(restore_env, case):
    root = Path(restore_env["RESTORE_TEST_ROOT"])
    reference = root / "backup"
    ssh = root / "bin/ssh"
    ssh.write_text("""#!/usr/bin/env python3
import os, pathlib, sys
pathlib.Path(os.environ['RESTORE_TEST_ROOT'], 'selected-command').write_text(sys.argv[-1])
sys.stdout.buffer.write(bytes.fromhex(os.environ['RESTORE_TEST_RECEIPT']))
if os.environ['RESTORE_TEST_RECEIPT_STDERR']:
 print('unexpected diagnostic', file=sys.stderr)
sys.exit(int(os.environ['RESTORE_TEST_SSH_STATUS']))
""")
    ssh.chmod(0o700)
    mode = "verified-forward-manifest" if case in {"forward", "wrong-mode"} else "verified-legacy-file-readback"
    receipt = [
        "restore_rehearsal_result=pass",
        f"backup_reference={reference}",
        "postgres_restore_result=pass",
        f"object_restore_mode={mode}",
        "cleanup_result=pass",
    ]
    if case == "missing-field":
        receipt.pop(2)
    if case == "duplicate-field":
        receipt.append(receipt[-1])
    if case == "different-copy":
        receipt[1] += "-other"
    if case == "unverified-mode":
        receipt[3] = "object_restore_mode=legacy-file-mirror"
    if case in {"failed", "blocked", "dry-run"}:
        receipt.insert(0, f"restore_rehearsal_result={case}")
    args = ["--execute", "--require-verified"]
    if case != "missing-reference":
        args += ["--backup-reference", "" if case == "empty-reference" else str(reference)]
    if case == "forward":
        args += ["--forward-attempt", "a" * 32]
    receipt_bytes = ("\n".join(receipt) + "\n").encode()
    if case == "extra-lf":
        receipt_bytes += b"\n"
    if case == "missing-lf":
        receipt_bytes = receipt_bytes[:-1]
    if case == "nul":
        receipt_bytes = receipt_bytes[:-1] + b"\0\n"
    result = subprocess.run(
        [str(REPO / "infra/scripts/rehearse-restore-scheduled.sh"), *args],
        env={**restore_env, "TWOBRAIN_DEPLOY_HOST": "synthetic", "TWOBRAIN_DEPLOY_PATH": str(root),
             "TWOBRAIN_RESTORE_BACKUP_REFERENCE": str(reference), "RESTORE_TEST_RECEIPT": receipt_bytes.hex(),
             "RESTORE_TEST_RECEIPT_STDERR": "1" if case == "unexpected-stderr" else "",
             "RESTORE_TEST_SSH_STATUS": "1" if case == "ssh-failure" else "0"},
        text=True, capture_output=True, timeout=15,
    )
    if case in {"missing-reference", "empty-reference"}:
        assert result.returncode == 2 and not (root / "selected-command").exists()
    else:
        command = (root / "selected-command").read_text()
        assert f"RESTORE_BACKUP_REFERENCE='{reference}'" in command
        assert command.endswith("--forward-attempt " + "a" * 32 if case == "forward" else "--execute")
        if case in {"legacy", "forward"}:
            assert result.returncode == 0
            assert result.stdout.encode() == receipt_bytes
        else:
            assert result.returncode == 1
            assert "restore_rehearsal_schedule_result=blocked" in result.stdout
            assert "restore_rehearsal_result=pass" not in result.stdout
            reason = "restore_rehearsal_failed" if case == "ssh-failure" else "restore_rehearsal_receipt_invalid"
            assert f"reason={reason}\n" in result.stdout
            assert "unexpected diagnostic" not in result.stdout
            assert result.stderr == ""


@pytest.mark.parametrize("stop", [None, signal.SIGHUP, signal.SIGINT, signal.SIGTERM])
def test_strict_schedule_waits_for_ssh_after_complete_receipt(restore_env, stop):
    root = Path(restore_env["RESTORE_TEST_ROOT"])
    reference = root / "backup"
    ssh = root / "bin/ssh"
    ssh.write_text("""#!/usr/bin/env python3
import os, pathlib, signal, sys, time
root = pathlib.Path(os.environ['RESTORE_TEST_ROOT'])
signal.signal(signal.SIGTERM, signal.SIG_IGN)
print(os.environ['RESTORE_TEST_RECEIPT'], flush=True)
(root / 'ssh-ready.tmp').write_text(str(os.getpid()))
(root / 'ssh-ready.tmp').rename(root / 'ssh-ready')
while not (root / 'ssh-done').exists():
 time.sleep(0.01)
print()
""")
    ssh.chmod(0o700)
    receipt = "\n".join((
        "restore_rehearsal_result=pass", f"backup_reference={reference}",
        "postgres_restore_result=pass", "object_restore_mode=verified-legacy-file-readback",
        "cleanup_result=pass",
    ))
    child = subprocess.Popen(
        [str(REPO / "infra/scripts/rehearse-restore-scheduled.sh"),
         "--execute", "--require-verified", "--backup-reference", str(reference)],
        env={**restore_env, "TWOBRAIN_DEPLOY_HOST": "synthetic", "TWOBRAIN_DEPLOY_PATH": str(root),
             "RESTORE_TEST_RECEIPT": receipt},
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True, text=True,
    )
    try:
        marker = root / "ssh-ready"
        deadline = time.monotonic() + 3
        while not marker.exists() and child.poll() is None and time.monotonic() < deadline:
            time.sleep(0.01)
        assert marker.exists()
        ssh_pid = int(marker.read_text())
        assert child.poll() is None
        if stop == signal.SIGINT:
            os.killpg(child.pid, stop)
        elif stop is not None:
            child.send_signal(stop)
        else:
            (root / "ssh-done").touch()
        output, errors = child.communicate(timeout=5)
        assert child.returncode == (1 if stop is None else 128 + stop)
        assert "restore_rehearsal_result=pass" not in output
        assert not errors
        with pytest.raises(ProcessLookupError):
            os.kill(ssh_pid, 0)
    finally:
        (root / "ssh-done").touch()
        if child.returncode is None:
            with suppress(ProcessLookupError):
                os.killpg(child.pid, signal.SIGKILL)
        child.wait()


@pytest.mark.parametrize("fault", ["cancel-before-spawn", "read-error"])
def test_strict_schedule_fails_safely_at_ssh_boundary(restore_env, fault):
    root = Path(restore_env["RESTORE_TEST_ROOT"])
    ssh = root / "bin/ssh"
    ssh.write_text("#!/usr/bin/env python3\nimport time\ntime.sleep(5)\n")
    ssh.chmod(0o700)
    (root / "sitecustomize.py").write_text("""
import os, select, signal, subprocess
from pathlib import Path

if os.environ["RESTORE_TEST_FAULT"] == "cancel-before-spawn":
    install = signal.signal
    def cancel_during_setup(signum, handler):
        result = install(signum, handler)
        if signum == signal.SIGTERM:
            os.kill(os.getpid(), signum)
        return result
    signal.signal = cancel_during_setup
else:
    def fail_read(*args):
        raise OSError("synthetic I/O failure")
    select.select = fail_read

spawn = subprocess.Popen
def record_ssh(args, **kwargs):
    assert args[0] == "ssh" and "synthetic" in args
    child = spawn(args, **kwargs)
    Path(os.environ["RESTORE_TEST_ROOT"], "spawned-ssh").write_text(str(child.pid))
    return child
subprocess.Popen = record_ssh
""")
    result = subprocess.run(
        [str(REPO / "infra/scripts/rehearse-restore-scheduled.sh"),
         "--execute", "--require-verified", "--backup-reference", str(root / "backup")],
        env={**restore_env, "TWOBRAIN_DEPLOY_HOST": "synthetic", "TWOBRAIN_DEPLOY_PATH": str(root),
             "PYTHONPATH": str(root), "RESTORE_TEST_FAULT": fault},
        capture_output=True, text=True, timeout=8,
    )
    assert result.returncode == (128 + signal.SIGTERM if fault == "cancel-before-spawn" else 1)
    assert "reason=restore_rehearsal_failed\n" in result.stdout
    assert "restore_rehearsal_result=pass" not in result.stdout
    assert not result.stderr
    marker = root / "spawned-ssh"
    if fault == "cancel-before-spawn":
        assert not marker.exists()
    else:
        with pytest.raises(ProcessLookupError):
            os.kill(int(marker.read_text()), 0)


def test_restore_rejects_parallel_attempt_under_existing_deploy_lock(restore_env):
    import time

    root = Path(restore_env["RESTORE_TEST_ROOT"])
    first = subprocess.Popen(
        [str(root / "scripts/rehearse-rec-restore.sh"), "--execute"],
        cwd=root,
        env={**restore_env, "RESTORE_TEST_WAIT": "1"},
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        deadline = time.monotonic() + 5
        while (
            not (root / "mirror-started").exists()
            and first.poll() is None
            and time.monotonic() < deadline
        ):
            time.sleep(0.01)
        assert (root / "mirror-started").exists()
        second = rehearsal(restore_env)
        assert second.returncode != 0
        assert "deployment_or_rehearsal_running" in second.stdout
    finally:
        (root / "mirror-release").touch()
        output, error = first.communicate(timeout=15)
    assert first.returncode == 0, error
    assert "restore_rehearsal_result=pass" in output
    assert not (root / "owned-db").exists() and not (root / "owned-bucket").exists()


def test_restore_wrapper_terminate_keeps_lock_until_child_cleanup(restore_env):
    import time

    root = Path(restore_env["RESTORE_TEST_ROOT"])
    first = subprocess.Popen(
        [str(root / "scripts/rehearse-rec-restore.sh"), "--execute"],
        cwd=root,
        env={**restore_env, "RESTORE_TEST_WAIT": "1"},
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        deadline = time.monotonic() + 5
        while (
            not (root / "mirror-started").exists()
            and first.poll() is None
            and time.monotonic() < deadline
        ):
            time.sleep(0.01)
        assert (root / "mirror-started").exists()
        first.terminate()
        second = rehearsal(restore_env)
        assert second.returncode != 0
        assert "deployment_or_rehearsal_running" in second.stdout
        assert (root / "owned-db").exists() and (root / "owned-bucket").exists()
    finally:
        (root / "mirror-release").touch()
        output, error = first.communicate(timeout=15)
    assert not (root / "owned-db").exists() and not (root / "owned-bucket").exists()
    assert not list(root.glob("graf-rec-restore.*"))
    assert first.returncode != 0, error
    assert "restore_rehearsal_result=pass" not in output


@pytest.mark.parametrize("stop", [signal.SIGHUP, signal.SIGINT, signal.SIGTERM])
@pytest.mark.parametrize("target", ["database", "bucket", "schema", "staging"])
@pytest.mark.parametrize("create_succeeds", [True, False])
def test_restore_stop_during_creation_records_ownership_before_cleanup(
    restore_env, stop, target, create_succeeds
):
    root = Path(restore_env["RESTORE_TEST_ROOT"])
    failure = "" if create_succeeds else {"database": "createdb", "bucket": "bucket-create",
                                         "schema": "schema-create", "staging": "staging-create"}[target]
    first = subprocess.Popen(
        [str(root / "scripts/rehearse-rec-restore.sh"), "--execute"],
        cwd=root,
        env={**restore_env, "RESTORE_TEST_CREATE_WAIT": target, "RESTORE_TEST_FAILURE": failure},
        # Non-interactive launchers can pass an ignored INT to the supervisor.
        preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_IGN),
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        deadline = time.monotonic() + 5
        while (
            not (root / "create-started").exists()
            and first.poll() is None
            and time.monotonic() < deadline
        ):
            time.sleep(0.01)
        assert (root / "create-started").exists()
        first.send_signal(stop)
        second = rehearsal(restore_env)
        assert second.returncode != 0
        assert "deployment_or_rehearsal_running" in second.stdout
    finally:
        (root / "create-release").touch()
        output, error = first.communicate(timeout=15)
    assert first.returncode != 0, error
    assert "restore_rehearsal_result=pass" not in output
    assert not (root / "owned-db").exists() and not (root / "owned-bucket").exists()
    assert not list(root.glob("graf-rec-restore.*"))
    assert not (root / "owned-schema").exists() and not (root / "container-stage").exists()
    if not create_succeeds and target != "staging":
        foreign = {"database": "foreign-db", "bucket": "foreign-bucket", "schema": "foreign-schema"}[target]
        assert (root / foreign).exists()
    assert (root / "unrelated").read_text() == "synthetic"


@pytest.mark.parametrize("stop", [signal.SIGHUP, signal.SIGINT, signal.SIGTERM])
def test_restore_supervisor_defers_signal_before_child_exists(restore_env, stop):
    root = Path(restore_env["RESTORE_TEST_ROOT"])
    support = root / "python-support"
    support.mkdir()
    (support / "sitecustomize.py").write_text("""import os,pathlib,signal,subprocess
original = subprocess.Popen
def spawn(args, *a, **kw):
    if isinstance(args, list) and args[0] == 'sh':
        pathlib.Path(os.environ['RESTORE_TEST_ROOT'], 'early-signal').touch()
        os.kill(os.getpid(), int(os.environ['RESTORE_TEST_EARLY_SIGNAL']))
        child = original(args, *a, **kw)
        pathlib.Path(os.environ['RESTORE_TEST_ROOT'], 'early-child').touch()
        return child
    return original(args, *a, **kw)
subprocess.Popen = spawn
""")
    r = rehearsal(
        {**restore_env, "PYTHONPATH": str(support), "RESTORE_TEST_EARLY_SIGNAL": str(stop)}
    )
    assert (root / "early-signal").exists() and (root / "early-child").exists()
    assert r.returncode != 0
    assert "restore_rehearsal_result=pass" not in r.stdout
    assert not (root / "owned-db").exists() and not (root / "owned-bucket").exists()
    assert not list(root.glob("graf-rec-restore.*"))
