# SPDX-FileCopyrightText: 2026 EPAM Systems, Inc.
# SPDX-License-Identifier: MIT
"""One diagnostic guard comparison in two disposable, network-denied exports."""

import json
import math
import os
from pathlib import Path
import shutil
import statistics
import sys
import time

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import project_candidate as candidate
import project_regression as regression
from vision_execution import check, digest, read

ENTRY = "apps/assessment/vision_assessment/__main__.py"
OLD = "if recovery.confirmed(value['state']):"
NEW = "if recovery.pending and recovery.confirmed(value['state']):"
ARMS = ("control", "guard")
RULE = (
    "One diagnostic comparison. Alternate control first and guard first across 20 pairs. "
    "Keep all 40 arms and the unchanged workload, 30 s warm-up, at least 120 s and 1000 "
    "results per arm. Mean gap per arm is (elapsed minus summed latencies)/(count minus 1). "
    "Use guard minus control and the paired one-sided 97.5% Student t upper bound with 19 "
    "degrees of freedom. Only a strictly negative upper bound and equivalent behavior "
    "support proposing a new candidate. Stop after this comparison. This cannot pass NFR2."
)


def prepare(home, src):
    """Export the exact source and fixture. Change one short circuit in the second copy."""
    files = candidate.manifest(src)
    text = (src / ENTRY).read_text()
    check(text.count(OLD) == 1 and NEW not in text and "if not self.pending or state!=" in text)
    variant = text.replace(OLD, NEW)
    expected = {"control": files, "guard": {**files, ENTRY: digest(variant.encode())}}
    for arm in ARMS:
        dest = home / arm
        check(dest.resolve() == dest)
        if not dest.exists():
            shutil.copytree(src, dest, symlinks=True, ignore=shutil.ignore_patterns(".git"))
            if arm == "guard":
                (dest / ENTRY).write_text(variant)
        check(candidate.manifest(dest) == expected[arm] and not (dest / ".git").exists())
    return expected


def verify(cfg, home, job):
    """Execute the full suites and compare complete finite replay records on both arms."""
    records = {}
    for arm in ARMS:
        dest = home / arm
        check(candidate.manifest(dest) == job["files"][arm])
        run = candidate.execute(cfg, dest, ["tools/check.py"], 80, observe=True)
        record = regression.outcome(run)
        record["inventory"] = regression.inventory(dest)
        check(record["passed"] and record["tests"] == len(record["inventory"]) == job["tests"])
        out, _ = candidate.execute(cfg, dest, ["-c", regression.PREFIX], 20)
        record["prefix"] = json.loads(out)
        check(candidate.manifest(dest) == job["files"][arm])
        records[arm] = record
    control, guard = (records[k] for k in ARMS)
    prefix = control["prefix"]
    check(control["inventory"] == guard["inventory"] and prefix == guard["prefix"])
    check(prefix["inputs"] == 1024 and prefix["accepted"] == 1021 and prefix["recoveries"] == 2)
    return records


def sequence(i):
    return ARMS[0 if i % 4 in (0, 3) else 1]


def calculate(rows):
    """Do not compute or return a release verdict from a diagnostic contrast."""
    check(len(rows) == 40 and all(r["arm"] == sequence(i) for i, r in enumerate(rows)))
    gaps = []
    for i in range(0, 40, 2):
        pair = {r["arm"]: r["gapNs"] for r in rows[i : i + 2]}
        gaps.append(pair["guard"] - pair["control"])
    mean = statistics.fmean(gaps)
    upper = mean + 2.093024054408263 * statistics.stdev(gaps) / math.sqrt(20)
    check(math.isfinite(upper))
    return dict(pairsNs=gaps, meanNs=mean, upperNs=upper, supportsProposal=upper < 0)


def observation(job, i, data, wall):
    raw = json.loads(data)
    values = candidate.sample(raw, wall)
    check(raw["workload"] == job["workload"] and raw["parity"] == job["parity"])
    gap = (raw["elapsedNs"] - sum(raw["latenciesNs"])) / (values["count"] - 1)
    return dict(values, arm=sequence(i), raw=digest(data), wall=wall, gapNs=gap)


def run(home):
    job = read(home / "trial.json")
    check(job["protocol"] == RULE and job["runner"] == digest(Path(__file__).read_bytes()))
    with (home / "started").open("x") as f:
        f.write(str(os.getpid()))
    rows = []
    for i in range(40):
        arm = sequence(i)
        root = home / arm
        check(not (home.parents[2] / "hold.json").exists())
        check(candidate.manifest(root) == job["files"][arm])
        check(digest(Path(job["python"]).read_bytes()) == job["runtime"])
        start = time.monotonic_ns()
        out, _ = candidate.execute(job, root, [candidate.REPLAY], 1200)
        wall = time.monotonic_ns() - start
        with (home / f"sample-{i:02}.json").open("xb") as f:
            f.write(out)
        rows.append(observation(job, i, out, wall))
        check(candidate.manifest(root) == job["files"][arm])
        with (home / f"metric-{i:02}.json").open("x") as f:
            json.dump(rows[-1], f)
    return dict(rows=rows, result=calculate(rows))


def audit(home, job):
    """Reconstruct every arm from the raw signal before giving the result to QA."""
    check(read(home / "trial.json") == job and len(list(home.glob("sample-*.json"))) == 40)
    rows = []
    for i in range(40):
        row = read(home / f"metric-{i:02}.json")
        raw = (home / f"sample-{i:02}.json").read_bytes()
        check(observation(job, i, raw, row["wall"]) == row)
        rows.append(row)
    result = dict(rows=rows, result=calculate(rows))
    check(read(home / "outcome.json") == result)
    return result


if __name__ == "__main__":
    target = Path(sys.argv[1]).resolve()
    os.umask(0o077)
    try:
        data = run(target)
    except Exception as exc:
        data = {"failure": type(exc).__name__}
    with (target / "outcome.partial").open("x") as file:
        json.dump(data, file)
    os.link(target / "outcome.partial", target / "outcome.json")
    (target / "outcome.partial").unlink()
