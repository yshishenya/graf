"""Paired shadow measurement for the F301 trial; reports data, never a verdict
until the required sample exists. Every pair binds the same PR/diff on both
sides and keeps queue and cache state visible.
"""

from __future__ import annotations

import argparse
import datetime
import json
import math
from pathlib import Path
import sys


REQUIRED_PAIRS = 20


def parse_time(value):
    if not isinstance(value, str) or not value.endswith("Z"):
        return None
    try:
        return datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def minutes(start, finish):
    first, last = parse_time(start), parse_time(finish)
    return round((last - first).total_seconds() / 60, 1) if first and last else None


def percentile(values, q):
    ordered = sorted(value for value in values if value is not None)
    if not ordered:
        return None
    return ordered[max(0, math.ceil(q * len(ordered)) - 1)]


def summarize(pairs):
    eligible, excluded = [], []
    for row in pairs:
        if not isinstance(row, dict) or row.get("class") not in {"sources", "metadata"}:
            excluded.append({"pr": row.get("pr") if isinstance(row, dict) else None, "reason": "class_unknown"})
            continue
        if row.get("head_sha") != row.get("shadow_head_sha", row.get("head_sha")):
            excluded.append({"pr": row.get("pr"), "reason": "different_head"})
            continue
        main = minutes(row.get("main_started_at"), row.get("main_finished_at"))
        shadow = minutes(row.get("shadow_started_at"), row.get("shadow_finished_at"))
        if main is None or shadow is None or row.get("cache") == "unknown" or row.get("runner") != row.get("shadow_runner"):
            excluded.append({"pr": row.get("pr"), "reason": "incomparable"})
            continue
        eligible.append({"pr": row.get("pr"), "main": main, "shadow": shadow, "delta": round(shadow - main, 1),
                         "main_status": row.get("main_status"), "shadow_status": row.get("shadow_status")})
    deltas = [row["delta"] for row in eligible]
    result = {
        "pairs": len(eligible),
        "excluded": excluded,
        "delta_p95_minutes": percentile(deltas, 0.95),
        "shadow_p95_minutes": percentile([row["shadow"] for row in eligible], 0.95),
        "failures": sum(1 for row in eligible if row["shadow_status"] != "success"),
        "thresholds_met": None,
    }
    if len(eligible) >= REQUIRED_PAIRS and deltas:
        result["thresholds_met"] = (
            result["delta_p95_minutes"] <= 5 and result["shadow_p95_minutes"] <= 32.6
        )
    return result


def main(argv):
    parser = argparse.ArgumentParser()
    parser.add_argument("--pairs", type=Path, required=True)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        pairs = json.loads(args.pairs.read_text(encoding="utf-8"))
        if not isinstance(pairs, list):
            raise ValueError("pairs must be a list")
    except (OSError, ValueError) as exc:
        print(f"f301_shadow_pairs: cannot read pairs: {exc}", file=sys.stderr)
        return 1
    result = summarize(pairs)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    else:
        print(f"pairs={result['pairs']} excluded={len(result['excluded'])}"
              f" delta_p95={result['delta_p95_minutes']}"
              f" shadow_p95={result['shadow_p95_minutes']}"
              f" thresholds_met={result['thresholds_met']}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
