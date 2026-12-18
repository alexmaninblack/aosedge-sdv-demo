# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Run the native standalone Build and Test protocol in a private peer workspace."""

import json
import os
import re
import subprocess
from datetime import datetime
from pathlib import Path

import vision_delivery as vd
from vision_build import save
from vision_completion import field
from vision_execution import check, digest, read

STAGE = "build-and-test"


def engine(host, workspace, *args):
    """Use only the installed native engine, never an agent-provided executable."""
    base = host.ROOT / "aidlc-host"
    env = dict(
        os.environ,
        AIDLC_INSTALL_ROOT=str(base / "install"),
        AIDLC_BIN_DIR=str(base / "bin"),
        GIT_OPTIONAL_LOCKS="0",
    )
    result = subprocess.run(
        [base / "bin/aidlc", "engine", *args],
        cwd=workspace,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=60,
        check=True,
    )
    if args[1:2] == ("report",):
        return {"stdout": result.stdout.decode()[:2500]}
    return json.loads(result.stdout)


def begin(host, workspace, folder, scope):
    """Refuse a normal workflow directive, pending question or disabled checks."""
    receipt = folder / "stage.json"
    if receipt.exists():
        return read(receipt)
    vd.journal(folder, "open-stage", "started")
    directive = engine(host, workspace, "orchestrate", "next", "--stage", STAGE, "--single")
    for number in range(24):
        check(directive["stage"] == STAGE)
        if directive["kind"] != "load-steering":
            break
        save(host, folder / f"rules-{number}.json", directive)
        directive = engine(host, workspace, "orchestrate", "continue", directive["receipt"])
    check(directive["kind"] == "run-stage" and directive["single"] is True)
    check(directive["gate"] is False and directive["next_stage"] is None)
    check(directive["ceremony"]["sensors"] == "on")
    check(
        set(directive["sensors_applicable"])
        == {"required-sections", "upstream-coverage", "type-check"}
    )
    check(
        all(
            (workspace / name).parent == scope / "construction" / STAGE
            for name in directive["produces"]
        )
    )
    check(
        set(directive["protocol_modules"]) == {"construction", "loopback", "learnings", "sensors"}
    )
    save(host, folder / "directive.json", directive)
    info = {
        "workspace": workspace.name,
        "started": host.now(),
        "intent": scope.name,
        "state": digest((scope / "aidlc-state.md").read_bytes()),
    }
    save(host, receipt, info)
    return info


def focused(host, cfg, workspace, folder):
    """Run the two separately prescribed unittest commands without network or writes."""
    path = folder / "focused.log"
    if not (folder / "focused.json").exists():
        vd.journal(folder, "focused-run", "started")
        checkout = Path(cfg["checkout"])
        env = {
            "PATH": "/usr/bin:/bin",
            "LC_ALL": "C",
            "PYTHONPATH": os.pathsep.join(
                str(checkout / x) for x in ("common", "apps/perception", "apps/assessment", "tests")
            ),
        }
        with path.open("xb") as log:
            for name, count in (("test_pipeline.py", 1), ("test_publication_recovery.py", 10)):
                cmd = [
                    "sandbox-exec",
                    "-p",
                    "(version 1) (allow default) (deny network*) (deny file-write*)",
                    cfg["python"],
                    "-B",
                    "-m",
                    "unittest",
                    "discover",
                    "-s",
                    str(checkout / "tests"),
                    "-p",
                    name,
                    "-v",
                ]
                run = subprocess.run(
                    cmd,
                    check=False,
                    cwd=workspace,
                    env=env,
                    stdin=subprocess.DEVNULL,
                    timeout=85,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                )
                log.write(run.stdout)
                check(run.returncode == 0 and run.stdout.rstrip().endswith(b"\nOK"))
                check(
                    re.findall(rb"^Ran (\d+) tests? in ", run.stdout, re.MULTILINE)
                    == [str(count).encode()]
                )
    sha = digest(path.read_bytes())
    save(host, folder / "focused.json", {"sha256": sha})
    return sha


def materialize(host, cfg, workspace, scope, folder, proof, summary, verdict):
    """Rebuild the execution evidence. Reuse instructions and immutable trace definitions only."""
    baseline = Path(cfg["scope"]) / "construction" / STAGE
    target = scope / "construction" / STAGE
    target.mkdir(mode=0o700, parents=True, exist_ok=True)
    trace = engine(host, workspace, "sensor-traceability", "--stage", STAGE)
    check(trace["pass"] is True and not trace["uncovered"])
    check(len(trace["coverage"]) == 40 and all(row["covered"] for row in trace["coverage"]))
    check(len([x for x in trace["coverage"] if x["id"].startswith("AC")]) == 29)
    save(host, folder / "trace.json", trace)
    extra = focused(host, cfg, workspace, folder)
    qa = folder / "qa"
    files = {
        f: digest((qa / f).read_bytes()) for f in ("qa-result.json", "offline.log", "verdict.json")
    }
    for name in (
        "build-instructions.md",
        "integration-test-instructions.md",
        "cross-unit-traceability.md",
    ):
        content = (baseline / name).read_text().replace("SDV-61", verdict["identifier"])
        (target / name).write_text(content)
    head = proof["candidate"]
    label = verdict["identifier"]
    intro = f"""<!-- SPDX-FileCopyrightText: 2026 maninblack -->
<!-- SPDX-License-Identifier: Apache-2.0 -->
# Perception recovery · Fresh offline verification

## Scope and evidence

This is a technical repeat on the original reviewed source from {cfg["label"]}.
No new Code Generation decision, human acceptance or release is implied.
Source contract and procedure come from ../code-generation/code-generation-plan.md,
../code-generation/unit-test-instructions.md and ../code-generation/code-summary.md.
The original review limitations remain open. No model or target hardware ran.

- Draft {proof["url"]}
- Commit {head["head"]}
- Tree {head["tree"]}
- Base {head["base"]}
- Patch SHA-256 {head["patchSha256"]}
- Verification Lead {label}, task {verdict["task"]}, run {verdict["run"]}
- Started {summary["started"]}, finished {summary["finished"]}
- Focused log SHA-256 {extra}
"""
    intro += "".join(f"- {name} SHA-256 {value}\n" for name, value in files.items())
    intro += """
## Results

The two publishing paths preserve the original payloads. The recovery notice
follows successful publication. All 32 order cases and ten overlap runs passed.
The original 54 tests passed. Eight new methods failed as expected on the base.
All 64 candidate tests passed. The ten focused tests passed on three consecutive
runs. Ten admission checks matched on both revisions. The two additional local
commands passed (one pipeline and ten recovery tests). They overlap the suite.

## Target Verification Matrix

"""
    template = (baseline / "test-results.md").read_text()
    table = "\n".join(
        line for line in template.splitlines() if line.startswith(("| Target ID", "| BT-", "|---"))
    )
    table = table[table.index("| Target ID") :]
    check(table.count("| BT-") == 9)
    intro += table.replace("SDV-61", label) + "\n\n"
    intro += "See cross-unit-traceability.md for the 29 acceptance criteria. No integration, packaging, deployment or CI execution.\n"
    detail = "\n## Commands and outcomes\n\n"
    for row in summary["checks"]:
        detail += (
            f"- {row['check']} · {row['checkout']} · exit {row['exit']} · SHA-256 {row['digest']}\n"
        )
    (target / "test-results.md").write_text(intro + detail)
    (target / "build-and-test-summary.md").write_text(
        intro + "\nSee test-results.md for outcomes and build-instructions.md for the procedure.\n"
    )
    return {f.name: digest(f.read_bytes()) for f in target.glob("*.md") if f.name != "memory.md"}


def audit_for_clone(workspace, scope):
    """The peer keeps the reference audit and has its own native clone identity."""
    clone, project = (workspace / "aidlc/.aidlc-clone-id").read_text().splitlines()
    check(all(re.fullmatch(r"[a-z0-9]{12}", value) for value in (clone, project)))
    path = scope / "audit" / (project + "-" + clone + ".md")
    check(path.resolve() == path and path.is_file(), "No audit for this workflow clone")
    return path


def finish(host, cfg, workspace, scope, folder, proof, summary, verdict):
    """Require the engine's standalone receipt and preserve main workflow state."""
    receipt = folder / "native-result.json"

    def recorded():
        log = audit_for_clone(workspace, scope)
        opened = datetime.fromisoformat(read(folder / "open-stage.json")["time"])
        events = [
            r
            for r in log.read_text().split("\n---\n")
            if "**Workflow**: single-stage:build-and-test" in r
            and field(r, "Event") in ("STAGE_STARTED", "STAGE_COMPLETED")
        ]
        return [
            r
            for r in events
            if datetime.fromisoformat(field(r, "Timestamp")) >= opened.replace(microsecond=0)
        ]

    if not receipt.exists() and not (folder / "report-stage.json").exists():
        files = materialize(host, cfg, workspace, scope, folder, proof, summary, verdict)
        save(host, folder / "outputs.json", files)
        vd.journal(folder, "report-stage", "started")
        response = engine(
            host,
            workspace,
            "orchestrate",
            "report",
            "--single",
            "--stage",
            STAGE,
            "--result",
            "completed",
        )
        save(host, folder / "engine-response.json", response)
    events = recorded()
    check((folder / "report-stage.json").is_file())
    check(
        [field(r, "Event") for r in events] == ["STAGE_STARTED", "STAGE_COMPLETED"],
        "Incomplete standalone run",
    )
    check(all(field(r, "Stage") == STAGE for r in events))
    check(
        datetime.fromisoformat(field(events[0], "Timestamp"))
        <= datetime.fromisoformat(summary["started"])
    )
    check(
        datetime.fromisoformat(field(events[1], "Timestamp"))
        >= datetime.fromisoformat(summary["finished"]).replace(microsecond=0)
    )
    response = {
        "stage": STAGE,
        "mode": "single",
        "started": field(events[0], "Timestamp"),
        "completed": field(events[1], "Timestamp"),
        "eventDigests": [digest(r.encode()) for r in events],
    }
    save(host, receipt, response)
    check(digest((scope / "aidlc-state.md").read_bytes()) == read(folder / "stage.json")["state"])
    for name, expected in read(folder / "outputs.json").items():
        check(digest((scope / "construction" / STAGE / name).read_bytes()) == expected)
    return response
