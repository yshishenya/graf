"""Offline fake GitHub client for the F302 draft-release test; never calls GitHub.

It keeps one release in a JSON state file and answers only the requests the
release driver makes on the decide -> deploy -> publish path.  Every call is
appended to the shared call log so the test can check the order of events.
"""

import hashlib
import json
import os
import re
import sys
from pathlib import Path

args = sys.argv[1:]
work = Path(os.environ["FIXTURE"])
with (work / "calls").open("a") as log:
    print(json.dumps(["gh", *args]), file=log)
state_path = work / "gh_state.json"
state = json.loads(state_path.read_text()) if state_path.exists() else {"release": None}
release = state["release"]


def save():
    state_path.write_text(json.dumps(state))


def digest(path):
    return "sha256:" + hashlib.sha256(Path(path).read_bytes()).hexdigest()


def flag(name):
    return name in args


def value(name):
    return args[args.index(name) + 1]


def unsupported():
    raise SystemExit(f"unexpected fixture request: {args}")


if args[:2] == ["release", "list"]:
    print("v2099.01.01.1")
elif args[:2] == ["repo", "view"]:
    print("fixture/graf")
elif args[:2] == ["release", "view"]:
    if release is None or release["tag"] != args[2]:
        raise SystemExit(1)
    if not flag("--json"):
        print(release["tag"])
    elif value("--json") == "isDraft,targetCommitish":
        print(json.dumps({"isDraft": release["draft"], "targetCommitish": release["target"]}))
    elif value("--json") == "isDraft":
        print(str(release["draft"]).lower())
    elif value("--json") == "assets":
        wanted = re.search(r'name=="([^"]+)"', value("--jq")).group(1)
        if wanted in release["assets"]:
            print(json.dumps({"name": wanted, "size": 1, "apiUrl": f"https://fixture.invalid/{wanted}"}))
    else:
        unsupported()
elif args[:2] == ["release", "create"]:
    state["release"] = {"tag": args[2], "draft": True, "target": value("--target"), "assets": {}}
    save()
elif args[:2] == ["release", "edit"]:
    if release is None:
        raise SystemExit(1)
    if flag("--draft=false"):
        release["draft"] = False
    if flag("--target"):
        release["target"] = value("--target")
    save()
elif args[:2] == ["release", "upload"]:
    if release is None or not release["draft"]:
        raise SystemExit("fixture: uploads go to a draft only")
    for item in args[3:]:
        path = item.split("#", 1)[0]
        name = Path(path).name
        current = release["assets"].get(name)
        if current is not None and current != digest(path):
            raise SystemExit(f"fixture: asset {name} already exists with different bytes")
        release["assets"][name] = digest(path)
        stored = work / "gh_assets"
        stored.mkdir(exist_ok=True)
        (stored / name).write_bytes(Path(path).read_bytes())
    save()
elif args[:2] == ["release", "delete"]:
    if release is None or not release["draft"]:
        raise SystemExit("fixture: only a draft may be deleted")
    state["release"] = None
    save()
elif args[:1] == ["api"] and any("/releases?" in a for a in args):
    wants_draft = ".draft==false" not in value("--jq")
    if release is not None and release["draft"] == wants_draft:
        hidden = set(os.environ.get("FIXTURE_NO_DIGEST", "").split(","))
        for name, value_digest in sorted(release["assets"].items()):
            shown = "none" if name in hidden else value_digest
            print(f"{name} {shown} https://fixture.invalid/{name}")
elif args[:1] == ["api"] and "application/octet-stream" in " ".join(args):
    name = args[-1].rsplit("/", 1)[-1]
    sys.stdout.buffer.write((work / "gh_assets" / name).read_bytes())
else:
    unsupported()
