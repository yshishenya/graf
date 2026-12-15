"""Extract typed deployment measurements from a deployment log.

The deployment log may contain private paths, settings and provider output.
This parser prints only the closed set of numeric facts the journal accepts and
never echoes an unmatched line, so the driver can record them without storing
command output.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path


STEPS = {
    "release_images_prepare",
    "backup",
    "migration",
    "runtime_up",
    "production_smoke",
    "post_deploy_prepare",
    "public_health",
    "final_temporal_readiness",
    "post_deploy_verify",
    "deploy_total",
}
STEP_LINE = re.compile(r"step_duration_seconds=([a-z_]+)=([0-9]{1,6})")
SOURCE_LINE = re.compile(r"image_prepare_source=(build|cache)")


def measurements(lines):
    """Return ordered typed facts; a conflicting duplicate suppresses the name."""
    steps = {}
    conflicts = set()
    for line in lines:
        match = STEP_LINE.fullmatch(line.strip())
        if match is None or match.group(1) not in STEPS:
            continue
        name, seconds = match.group(1), int(match.group(2))
        if name in steps and steps[name] != seconds:
            conflicts.add(name)
            continue
        steps[name] = seconds
    sources = {
        match.group(1)
        for line in lines
        if (match := SOURCE_LINE.fullmatch(line.strip())) is not None
    }
    # Two contradictory markers mean the log was altered; record neither.
    source = sources.pop() if len(sources) == 1 else None
    facts = []
    if source is not None:
        facts.append(f"deploy_source={source}")
    for name in sorted(steps):
        if name not in conflicts:
            facts.append(f"deploy_step={name} {steps[name]}")
    return facts


def main(argv):
    try:
        (path,) = argv
        lines = Path(path).read_text(encoding="utf-8", errors="replace").splitlines()
    except (OSError, ValueError, UnicodeError):
        return 0  # Measurement is optional; the deployment result stays authoritative.
    for fact in measurements(lines):
        print(fact)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
