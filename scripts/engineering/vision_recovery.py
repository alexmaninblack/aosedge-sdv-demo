# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""SDV-37. Compare the exact candidate with its parent without hardware or live I/O."""

import json
import re
import shlex
import shutil
import subprocess
import tempfile
from pathlib import Path

import vision_candidate as vc
from vision_execution import check, digest

ENTRY = "apps/perception/vision_perception/__main__.py"
PIPE = "apps/perception/vision_perception/pipeline.py"
CASE = "tests/test_publication_recovery.py"
REQUIRED = {ENTRY, PIPE, CASE, "tests/test_pipeline.py", "README.md"}
CHECKS = (
    "environment",
    "base source",
    "base admission",
    "base behavior with new tests",
    "base model input routing",
    "base payload trace",
    "candidate model input routing",
    "candidate payload trace",
    "candidate SDV-47 cases",
    "concurrent output regression",
    "single-write recovery framing",
    "pre-publication rejection order",
    "candidate recovery 1",
    "candidate recovery 2",
    "candidate recovery 3",
    "candidate admission",
    "candidate source",
)
FOCUS = r"""
import sys, unittest

sys.path[:0] = ["common", "apps/perception", "apps/assessment", "tests"]
unittest.main(module=None, argv=["unittest", "-v", "test_publication_recovery"])
"""


TRACE = r"""
import hashlib, json, sys

sys.path[:0] = ["common", "apps/perception", "apps/assessment", "tests"]
import test_publication_recovery as fixture


def sha(rows):
    return hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest()


for path in ("main", "pipeline"):
    inputs = [
        fixture.action(n, outcome=fixture.p.Invalid("OUTAGE") if n in (3, 4, 7) else None)
        for n in range(1, 9)
    ]
    result = fixture.exercise(path, inputs)
    attempted = [number for kind, number in result.events if kind == "attempt"]
    accepted = [number for kind, number in result.events if kind == "accepted"]
    notices = []
    for index, (kind, value) in enumerate(result.events):
        if kind == "log" and value.get("reason") == "PUBLICATION_RECOVERED":
            assert index > 0 and result.events[index - 1][0] == "accepted"
            notices.append(result.events[index - 1][1])
    assert attempted == list(range(1, 9)) and accepted == [1, 2, 5, 6, 8]
    assert [v["frames"] for v, epoch in result.attempted] == [i.pair[1] for i in inputs]
    assert result.accepted == [result.attempted[n - 1] for n in accepted]
    other = [
        (kind, val)
        for kind, val in result.events
        if kind != "log" or val["reason"] != "PUBLICATION_RECOVERED"
    ]
    print(
        json.dumps(
            dict(
                path=path,
                attempted=attempted,
                accepted=accepted,
                recoveryAfter=notices,
                attemptsSha256=sha(result.attempted),
                acceptedSha256=sha(result.accepted),
                otherEventsSha256=sha(other),
                waits=result.waits,
            )
        )
    )
"""


ROUTING = r"""
import sys

sys.path[:0] = ["common", "apps/perception", "apps/assessment", "tests"]
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import Mock, patch
import numpy as np
from vision_perception import runtime
from test_publication_recovery import pair

images = pair(3)[2]
colors = [31, 169]
mapping = [[[1.0, 0.0, shift], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]] for shift in (3.0, 9.0)]
calls = []


def decode(raw, flag):
    return np.full((720, 1280, 3), colors[images.index(raw.tobytes())], np.uint8)


def resize(image, shape, **args):
    assert image.shape == (640, 1280, 3) and np.all(image == 169)
    return np.full((512, 1024, 3), 169, np.uint8)


def warp(image, matrix, shape, **args):
    key = (int(image[0, 0, 0]), int(matrix[0, 2]))
    calls.append(key)
    return np.full((512, 1024, 3), sum(key), np.uint8)


r = runtime.Runtime.__new__(runtime.Runtime)
r.np = np
r.cv2 = SimpleNamespace(
    imdecode=decode,
    resize=resize,
    warpPerspective=warp,
    IMREAD_COLOR=1,
    INTER_LINEAR=1,
    BORDER_REFLECT_101=4,
)
r.ort = SimpleNamespace(RunOptions=Mock)
r.names = dict(autospeed=["current"], autosteer=["current"], autodrive=["old", "new"])
r.sessions = {k: Mock() for k in r.names}
for k, shapes in [
    ("autospeed", [(1, 8, 10752)]),
    ("autosteer", [(1, 1, 64, 1)] * 2),
    ("autodrive", [(1, 1)] * 3),
]:
    r.sessions[k].run.return_value = [np.zeros(s, np.float32) for s in shapes]
with ThreadPoolExecutor(max_workers=3) as r.pool, patch.object(runtime, "outputs"):
    r.run(images, mapping)
assert calls == [(31, 3), (169, 9)]
for name, session in r.sessions.items():
    session.run.assert_called_once()
    values = session.run.call_args.args[1]
    assert list(values) == r.names[name]
    if name == "autodrive":
        for k, v in [("old", 34), ("new", 178)]:
            np.testing.assert_allclose(values[k][0, 0], (v / 255 - 0.485) / 0.229, rtol=1e-5)
    else:
        np.testing.assert_allclose(values["current"], 169 / 255, rtol=1e-5)
print(
    "PASS  AC1.3.1  Runtime.run: Speed and Steer current. Drive previous then current with distinct mappings. Synthetic decoder, warps, sessions and model outputs."
)
"""


def identify(source, base, head):
    """Bind the patch, tree, parent and allowed file set to the published head."""
    check(re.fullmatch("[0-9a-f]{40}", head) and re.fullmatch("[0-9a-f]{40}", base))
    check(vc.git(source, "rev-parse", "HEAD") == head)
    check(vc.git(source, "rev-list", "--parents", "-1", head) == head + " " + base)
    check(not vc.git(source, "status", "--porcelain", "--ignored"))
    tree = vc.git(source, "rev-parse", head + "^{tree}")
    paths = set(vc.git(source, "diff", "--name-only", base, head).splitlines())
    check(REQUIRED <= paths <= REQUIRED | {"tests/fixtures.py"})
    check(
        all(
            (source / path).is_file() and (source / path).resolve() == source / path
            for path in paths
        )
    )
    vc.git(source, "diff", "--check", base, head)
    patch = vc.cmd(source, "git", "diff", "--full-index", "--binary", base, head)
    return {
        "base": base,
        "head": head,
        "tree": tree,
        "paths": sorted(paths),
        "patchSha256": digest(patch),
    }


CASE_TRACE = r"""
import sys, json

sys.path[:0] = ["common", "apps/perception", "apps/assessment", "tests"]
from test_publication_recovery import exercise, action, recovery, p


def sequence(r, event):
    return [v for k, v in r.events if k == event]


def expect(value):
    if not value:
        raise AssertionError("Unexpected event sequence")


def report(path, scenario, r, **observed):
    print(
        json.dumps(
            dict(
                path=path,
                case=scenario,
                attempted=sequence(r, "attempt"),
                accepted=sequence(r, "accepted"),
                notices=len(recovery(r)),
                **observed,
            )
        )
    )


for path in ("main", "pipeline"):
    for fault in ("write", "flush"):
        r = exercise(
            path,
            [
                action(1, outcome=p.Invalid("OUTAGE")),
                action(2),
                action(3),
                action(4, outcome=p.Invalid("OUTAGE")),
            ],
            notice_error=fault,
        )
        unavailable = [v["reason"] for v in r.logs if v["state"] == "UNAVAILABLE"]
        expect(sequence(r, "attempt") == [1, 2, 3, 4] and sequence(r, "accepted") == [2, 3])
        expect(
            sequence(r, "diagnostic_error") == [fault]
            and r.notice_writes == 1
            and r.notice_flushes == int(fault == "flush")
        )
        expect(
            len(recovery(r)) == int(fault == "flush")
            and unavailable == ["OUTAGE", "OUTAGE"]
            and r.waits.count(0.1) == 2
        )
        expect(
            r.events.index(("accepted", 2))
            < r.events.index(("diagnostic_error", fault))
            < r.events.index(("attempt", 3))
        )
        report(
            path,
            "stdout " + fault + " failure",
            r,
            failedAfter=2,
            noticeAttempts=r.notice_writes,
            normalThirdSilent=True,
            failureReasons=unavailable,
            backoffs=r.waits.count(0.1),
        )
    for pending in (False, True):
        reverse = action(2, error="reversed-frame")
        a, b = reverse.pair[1]
        a["frame"], b["frame"] = b["frame"], a["frame"]
        expect(a["frame"] > b["frame"])
        r = exercise(
            path,
            [action(1, outcome=OSError() if pending else None), reverse, action(3)],
            camera=True,
        )
        expect(r.inferred == [1, 3] and sequence(r, "attempt") == [1, 3])
        expect(
            sequence(r, "accepted") == ([3] if pending else [1, 3])
            and len(recovery(r)) == int(pending)
        )
        if pending:
            expect(r.events[r.events.index(("accepted", 3)) + 1] == ("log", recovery(r)[0]))
        report(
            path,
            "strictly reversed pair",
            r,
            frames=[a["frame"], b["frame"]],
            pending=pending,
            inferred=r.inferred,
            noticeAfter=[3] if pending else [],
        )
    end = exercise(path, [action(1, outcome=OSError())], stop_in_publish=True)
    fresh = exercise(path, [action(3)])
    expect(sequence(end, "attempt") == [1] and not end.accepted and not recovery(end))
    expect(sequence(fresh, "accepted") == [3] and not recovery(fresh))
    report(
        path,
        "fresh lifetime following unresolved outage",
        fresh,
        lastLifetimeAttempted=[1],
        lastLifetimeAccepted=[],
        lastLifetimeNotices=0,
    )
    for fault in ("write", "flush"):
        r = exercise(
            path,
            [action(1, outcome=p.Invalid("OUTAGE")), action(2), action(3)],
            notice_error=fault,
            notice_exception=ValueError,
        )
        errors = [v["reason"] for v in r.logs if v["state"] == "UNAVAILABLE"]
        expect(sequence(r, "attempt") == [1, 2, 3] and sequence(r, "accepted") == [2, 3])
        expect(
            sequence(r, "diagnostic_error") == [fault]
            and r.notice_writes == 1
            and r.notice_flushes == int(fault == "flush")
        )
        expect(
            len(recovery(r)) == int(fault == "flush")
            and errors == ["OUTAGE"]
            and r.waits.count(0.1) == 1
        )
        expect(
            r.events.index(("accepted", 2))
            < r.events.index(("diagnostic_error", fault))
            < r.events.index(("attempt", 3))
        )
        report(
            path,
            "closed stream ValueError on " + fault,
            r,
            failedAfter=2,
            noticeAttempts=r.notice_writes,
            normalThirdSilent=True,
            failureReasons=errors,
            backoffs=r.waits.count(0.1),
        )
    for pending in (False, True):
        reverse = action(2, error="reversed-sensor")
        a, b = reverse.pair[1]
        a["sensorSimulationTimeNs"] = a["simulationTimeNs"] + 60_000_000
        b["sensorSimulationTimeNs"] = b["simulationTimeNs"] - 60_000_000
        delta = b["sensorSimulationTimeNs"] - a["sensorSimulationTimeNs"]
        expect(
            delta == -20_000_000
            and b["simulationTimeNs"] - a["simulationTimeNs"] == 100_000_000
        )
        r = exercise(
            path,
            [action(1, outcome=OSError() if pending else None), reverse, action(3)],
            camera=True,
        )
        expect(r.inferred == [1, 3] and sequence(r, "attempt") == [1, 3])
        expect("SENSOR_TIME_REGRESSION" in [row["reason"] for row in r.logs])
        expect(
            sequence(r, "accepted") == ([3] if pending else [1, 3])
            and len(recovery(r)) == int(pending)
        )
        if pending:
            expect(r.events[r.events.index(("accepted", 3)) + 1] == ("log", recovery(r)[0]))
        report(
            path,
            "strictly reversed sensor time",
            r,
            deltaNs=delta,
            pending=pending,
            inferred=r.inferred,
            noticeAfter=[3] if pending else [],
        )
"""


OVERLAP = r"""
import sys, json

sys.path[:0] = ["common", "apps/perception", "apps/assessment", "tests"]
from test_publication_recovery import pipeline_output_overlap

for i in range(10):
    raw, events, locks = pipeline_output_overlap()
    lines = raw.splitlines()
    if not raw.endswith("\n") or len(lines) != 3:
        raise AssertionError(repr(raw))
    try:
        records = [json.loads(line) for line in lines]
    except ValueError as exc:
        raise AssertionError("Invalid records " + repr(raw)) from exc
    reasons = [x["reason"] for x in records]
    if reasons != ["OUTAGE", "PUBLICATION_RECOVERED", "CAPTURE_OVERLAP"]:
        raise AssertionError(reasons)
    if [v for k, v in events if k == "attempt"] != [1, 2] or [
        v for k, v in events if k == "accepted"
    ] != [2]:
        raise AssertionError(events)
    if events.index(("accepted", 2)) >= events.index(("log", "PUBLICATION_RECOVERED")):
        raise AssertionError(events)
    if len(locks) != 1 or locks[0].lock.locked():
        raise AssertionError("Unexpected output lock state")
    print(
        json.dumps(
            {
                "repeat": i + 1,
                "validJsonLines": len(records),
                "reasons": reasons,
                "acceptedBeforeNotice": True,
                "lockReleased": True,
            }
        )
    )
"""


LINE_CASE = r"""
import sys, json
from unittest.mock import patch

sys.path[:0] = ["common", "apps/perception", "apps/assessment", "tests"]
import test_publication_recovery as f

runs = []
for path in ("main", "pipeline"):
    parts = []
    orphan = []

    class Boundary(f.Diagnostics):
        def write(self, text):
            if text == "\n" and not orphan and parts and parts[-1].endswith("}"):
                orphan.append(text)
                raise OSError("synthetic separate newline failure")
            if "PUBLICATION_RECOVERED" in text:
                parts.append(text)
            return super().write(text)

    with patch.object(f, "Diagnostics", Boundary):
        r = f.exercise(
            path,
            [
                f.action(1, outcome=f.p.Invalid("OUTAGE")),
                f.action(2),
                f.action(3),
                f.action(4, outcome=f.p.Invalid("LATER_OUTAGE")),
            ],
        )
    reasons = [x["reason"] for x in r.logs]
    assert (
        len(parts) == 1
        and parts[0].endswith("\n")
        and not orphan
        and json.loads(parts[0])["reason"] == "PUBLICATION_RECOVERED"
    )
    assert (
        reasons == ["OUTAGE", "PUBLICATION_RECOVERED", "LATER_OUTAGE"]
        and r.waits.count(0.1) == 2
    )
    assert [v for k, v in r.events if k == "accepted"] == [2, 3]
    print(
        json.dumps(
            dict(
                path=path,
                noticeWrites=len(parts),
                includesNewline=True,
                separateNewlineCalls=len(orphan),
                readableReasons=reasons,
                backoffs=2,
            )
        )
    )
"""


ORDER_CASE = r"""
import sys, json
from copy import deepcopy

sys.path[:0] = ["common", "apps/perception", "apps/assessment", "tests"]
from test_publication_recovery import exercise, action, recovery, p, pair

errors = [
    "no-pair",
    "duplicate",
    "missing-calibration",
    "mismatched-calibration",
    "inference",
    "validation",
    "preparation",
    "combined",
]
for path in ("main", "pipeline"):
    for pending in [False, True]:
        for error in errors:
            first = action(1, outcome=p.Invalid("OUTAGE") if pending else None)
            inputs = [first]
            faults = (
                ["duplicate", "missing-calibration", "mismatched-calibration", "inference"]
                if error == "combined"
                else [error]
            )
            for i, fault in enumerate(faults, 2):
                bad = action(i, error=fault)
                if fault == "duplicate":
                    bad.pair = deepcopy(first.pair)
                inputs.append(bad)
            n = len(inputs) + 1
            inputs.append(action(n))
            res = exercise(path, inputs)
            attempts = [1, n]
            accepts = [n] if pending else [1, n]
            assert [v["frames"] for v, _ in res.attempted] == [pair(k)[1] for k in attempts]
            assert [v["frames"] for v, _ in res.accepted] == [pair(k)[1] for k in accepts]
            ix = [
                i
                for i, (k, v) in enumerate(res.events)
                if k == "log" and v["reason"] == "PUBLICATION_RECOVERED"
            ]
            assert len(recovery(res)) == len(ix) == int(pending)
            acceptance = res.events.index(("accepted", n))
            assert not pending or ix == [acceptance + 1]
            print(
                json.dumps(
                    dict(
                        path=path,
                        case=error,
                        pending=pending,
                        attempts=attempts,
                        accepted=accepts,
                        freshAcceptanceIndex=acceptance,
                        noticeIndices=ix,
                    )
                )
            )
"""


def run_suite(source, expected, probe, probe_sha, python, folder):
    """Run the pinned Perception contract in two detached, isolated source clones."""
    start = vc.now()
    rows = []
    check(digest(probe.read_bytes()) == probe_sha)
    check(expected == identify(source, expected["base"], expected["head"]))
    log = folder / "offline.log"
    with tempfile.TemporaryDirectory(dir=folder) as temp, log.open("xb") as out:
        working = Path(temp).resolve()
        scratch = working / "scratch"
        scratch.mkdir()
        policy = (
            "(version 1) (allow default) (deny network*) (deny file-write*) "
            "(allow file-write* (subpath " + json.dumps(str(scratch)) + "))"
        )

        def run(path, name, args, count=None, negative=False):
            if args[0] == "-c":
                scripts = working / "probes"
                scripts.mkdir(exist_ok=True)
                name_to_path = {
                    ORDER_CASE: "order",
                    FOCUS: "focus",
                    TRACE: "payload",
                    ROUTING: "routing",
                    CASE_TRACE: "cases",
                    OVERLAP: "overlap",
                    LINE_CASE: "newline",
                }
                code = args[1]
                filename = name_to_path.get(code, "environment") + ".py"
                target = scripts / filename
                if not target.exists():
                    target.write_text(code + "\n")
                    out.write(
                        ("\n## Probe source ../probes/" + filename + "\n" + code + "\n").encode()
                    )
                check(target.read_text() == code + "\n")
                args = ["../probes/" + filename]
            argv = [python, "-I", "-B", *args]
            out.write(("\n## " + name + "\n" + shlex.join(argv) + "\n").encode())
            out.flush()
            p = subprocess.run(
                ["sandbox-exec", "-p", policy, *argv],
                check=False,
                cwd=path,
                env={"PATH": "/usr/bin:/bin", "TMPDIR": str(scratch), "LC_ALL": "C"},
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                timeout=85,
            )
            raw = p.stdout
            out.write(raw)
            out.write(f"\nExit code {p.returncode}\n".encode())
            out.flush()
            row = {
                "check": name,
                "checkout": path.name,
                "command": shlex.join(argv),
                "exit": p.returncode,
                "digest": digest(raw),
                "expectedFailure": negative,
            }
            if count is not None:
                check(
                    re.findall(rb"^Ran (\d+) tests? in ", raw, re.MULTILINE)
                    == [str(count).encode()],
                    name + " count",
                )
                row["tests"] = count
                if negative:
                    check(
                        p.returncode == 1
                        and re.search(rb"FAILED \(failures=[1-9]\d*\)\s*$", raw)
                        and b"AssertionError" in raw
                        and b"ERROR:" not in raw,
                        name + " negative control",
                    )
                    row["observedFailures"] = sorted(
                        {v.decode() for v in re.findall(rb"^FAIL: (\w+)", raw, re.MULTILINE)}
                    )
                    check(len(row["observedFailures"]) == 8)
                else:
                    check(p.returncode == 0 and raw.rstrip().endswith(b"\nOK"), name)
            else:
                check(p.returncode == 0, name)
                if name.endswith("admission"):
                    check(len(re.findall(b"^PASS  ", raw, re.MULTILINE)) == 10)
                    row["cases"] = 10
            rows.append(row)
            return raw

        base = working / "base"
        candidate = working / "head"
        for path, ref in [(base, expected["base"]), (candidate, expected["head"])]:
            vc.git(working, "clone", "--no-local", "--no-checkout", str(source), str(path))
            vc.git(path, "checkout", "--detach", ref)
            check(vc.git(path, "rev-parse", "HEAD") == ref)
            check(not vc.git(path, "status", "--porcelain", "--ignored"))
        check(identify(candidate, expected["base"], expected["head"]) == expected)
        out.write((json.dumps(expected, indent=2) + "\n").encode())
        run(
            candidate,
            "environment",
            [
                "-c",
                "import sys,numpy; print(sys.version,numpy.__version__); assert sys.version_info[:2]==(3,12) and numpy.__version__=='2.4.4'",
            ],
        )
        run(base, "base source", ["tools/check.py"], 54)
        before = run(base, "base admission", [str(probe)])
        for file in [CASE, "tests/fixtures.py"]:
            if file in expected["paths"]:
                shutil.copyfile(candidate / file, base / file)
        check(not vc.git(base, "diff", "--name-only", "--", "apps", "common"))
        run(base, "base behavior with new tests", ["-c", FOCUS], 10, negative=True)
        traces = []
        for path, label in ((base, "base"), (candidate, "candidate")):
            run(path, label + " model input routing", ["-c", ROUTING])
            data = run(path, label + " payload trace", ["-c", TRACE])
            samples = [json.loads(line) for line in data.splitlines()]
            check([x["path"] for x in samples] == ["main", "pipeline"])
            check(all(x["recoveryAfter"] == ([] if label == "base" else [5, 8]) for x in samples))
            traces.append(samples)
        for before_trace, after_trace in zip(*traces, strict=True):
            check(
                dict(before_trace, recoveryAfter=[5, 8]) == after_trace,
                "Payload or failure behavior changed",
            )
        outcomes = run(candidate, "candidate SDV-47 cases", ["-c", CASE_TRACE])
        observations = [json.loads(line) for line in outcomes.splitlines()]
        check(len(observations) == 18)
        overlaps = run(candidate, "concurrent output regression", ["-c", OVERLAP])
        overlap_checks = [json.loads(line) for line in overlaps.splitlines()]
        check(len(overlap_checks) == 10)
        lines = run(candidate, "single-write recovery framing", ["-c", LINE_CASE])
        line_checks = [json.loads(line) for line in lines.splitlines()]
        check(len(line_checks) == 2)
        sequence = run(candidate, "pre-publication rejection order", ["-c", ORDER_CASE])
        ordered = [json.loads(line) for line in sequence.splitlines()]
        check(len(ordered) == 32)
        for i in range(1, 4):
            run(candidate, "candidate recovery " + str(i), ["-c", FOCUS], 10)
        check(run(candidate, "candidate admission", [str(probe)]) == before)
        run(candidate, "candidate source", ["tools/check.py"], 64)
        check(identify(candidate, expected["base"], expected["head"]) == expected)
    check(identify(source, expected["base"], expected["head"]) == expected)
    return {
        "passed": True,
        "candidate": expected,
        "traces": traces,
        "caseEvidence": observations,
        "order": {
            "checks": len(ordered),
            "paths": ["main", "pipeline"],
            "cases": [x["case"] for x in ordered[:8]],
            "pending": "For each pending case the one notice index equals the fresh acceptance index plus one. Pair 3 for single faults and pair 6 for combined faults. Both exact attempted and accepted capture identities checked.",
            "clean": "No notice. Per-case traces are in the log.",
        },
        "lines": line_checks,
        "overlap": {"first": overlap_checks[0], "repeats": len(overlap_checks)},
        "checks": rows,
        "execution": "Each command is in checks[].command with checkout base or head as cwd. Eight helper scripts under ../probes are embedded verbatim in the offline log. The base behavior check overlays only the new test file on unmodified base production code. A mismatching result or missing case blocks verification.",
        "started": start,
        "finished": vc.now(),
        "logSha256": digest(log.read_bytes()),
        "admissionProbeSha256": probe_sha,
        "scope": "Fresh detached clones on external SSD. Isolated synthetic Python checks only. Network denied. No real models, device, timing qualification, packaging, integration, or deployment.",
    }
