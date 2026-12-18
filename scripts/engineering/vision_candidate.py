#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Stage and test one reviewed regression increment in a private local clone."""

import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from datetime import datetime, timezone

from vision_execution import check, digest

TEST = "tests/test_assessment.py"
TEMPORAL = "common/vision_common/temporal.py"
CORE = "apps/assessment/vision_assessment/core.py"
REPO = "alexmaninblack/vision-pilot-services"


def now():
    return datetime.now(timezone.utc).isoformat()


def cmd(cwd, *args):
    p = subprocess.run(args, cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
    check(p.returncode == 0, "Source operation failed: " + args[0])
    return p.stdout


def git(cwd, *args):
    return cmd(cwd, "git", *args).decode().strip()


def live(cfg):
    """Refresh every remote input, including PRs that might duplicate the assignment."""
    src = cfg["source"]
    check(git(src, "remote", "get-url", "origin") == f"https://github.com/{REPO}.git")
    base = cmd(src, "gh", "api", "repos/" + REPO + "/commits/main", "--jq", ".sha").decode().strip()
    prs = json.loads(
        cmd(
            src,
            "gh",
            "pr",
            "list",
            "--repo",
            REPO,
            "--state",
            "open",
            "--limit",
            "100",
            "--json",
            "number,headRefOid,baseRefOid,isDraft,files",
        )
    )
    check(
        base == cfg["base"]
        and {str(p["number"]): p["headRefOid"] for p in prs} == cfg["heads"]
        and all(
            p["baseRefOid"] == base and p["isDraft"] and TEST not in {f["path"] for f in p["files"]}
            for p in prs
        ),
        "The baseline or open PR scope changed. Reassess coverage.",
    )
    pins = json.loads(git(src, "show", base + ":dependencies/integration-contract.json"))
    check(
        digest(Path(cfg["contract"]).read_bytes()) == pins["sourceSha256"]
        and digest(cmd(src, "git", "show", base + ":" + pins["projectionPath"]))
        == pins["projectionSha256"],
        "Integration contract drift",
    )
    check(git(src, "rev-parse", cfg["tests"] + "^") == base, "Unexpected test ancestry")
    test = cmd(src, "git", "show", cfg["tests"] + ":" + TEST)
    check(
        digest(test) == cfg["testHash"]
        and cmd(src, "git", "show", cfg["spec"] + ":" + TEST) == test,
        "Recovery test source drift",
    )
    return {
        "checkedAt": now(),
        "main": base,
        "drafts": cfg["heads"],
        "tests": cfg["tests"],
        "contractSha256": pins["sourceSha256"],
    }


def identify(cfg, root):
    clone = root / "candidate"
    check(
        git(clone, "rev-parse", "HEAD") == cfg["base"]
        and git(clone, "diff", "--cached", "--name-only") == TEST
        and not git(clone, "diff", "--name-only")
        and not git(clone, "ls-files", "--others")
        and digest((clone / TEST).read_bytes()) == cfg["testHash"],
        "Candidate changed",
    )
    patch = cmd(clone, "git", "diff", "--cached", "--full-index", "--binary")
    tree = git(clone, "write-tree")
    check(
        patch
        == cmd(
            cfg["source"],
            "git",
            "diff",
            "--full-index",
            "--binary",
            cfg["base"],
            cfg["tests"],
            "--",
            TEST,
        ),
        "Unexpected patch",
    )
    return dict(
        base=cfg["base"],
        tree=tree,
        patchSha256=digest(patch),
        testSource=cfg["tests"],
        testSha256=cfg["testHash"],
        paths=[TEST],
    )


def stage(cfg, root):
    clone = root / "candidate"
    git(root, "clone", "--no-local", "--no-checkout", cfg["source"], str(clone))
    git(clone, "checkout", "--detach", cfg["base"])
    check(not git(clone, "status", "--porcelain"))
    path = clone / TEST
    check(not path.is_symlink() and path.is_file())
    path.write_bytes(cmd(cfg["source"], "git", "show", cfg["tests"] + ":" + TEST))
    git(clone, "add", "--", TEST)
    git(clone, "diff", "--cached", "--check")
    result = identify(cfg, root)
    (root / "coverage.patch").write_bytes(
        cmd(clone, "git", "diff", "--cached", "--full-index", "--binary")
    )
    return dict(
        passed=True,
        candidate=result,
        provenance=git(
            cfg["source"], "show", "-s", "--format=%H %an <%ae>%n%(trailers)", cfg["tests"]
        ),
    )


def test(cfg, root, candidate):
    """Execute local Python only. All writes are confined to the scratch directory."""
    clone = root / "candidate"
    check(identify(cfg, root) == candidate)
    rows = []
    specific = [
        "-c",
        "import sys,unittest;sys.path[:0]=['common','apps/assessment','tests'];"
        "unittest.main(module=None,argv=['unittest','-v',"
        "'test_assessment.AssessmentRecoveryTests'])",
    ]
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        scratch = Path(tmp) / "scratch"
        scratch.mkdir()
        policy = (
            "(version 1) (allow default) (deny network*) (deny file-write*) "
            "(allow file-write* (subpath " + json.dumps(str(scratch.resolve())) + "))"
        )

        def run(src, name, args, count, fault=False):
            p = subprocess.run(
                ["sandbox-exec", "-p", policy, cfg["python"], "-I", "-B", *args],
                cwd=src,
                stdin=subprocess.DEVNULL,
                env={"TMPDIR": str(scratch), "PATH": "/usr/bin:/bin", "LC_ALL": "C"},
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                timeout=75,
            )
            raw = p.stdout
            (root / (name + ".txt")).write_bytes(raw)
            check(
                re.findall(rb"^Ran (\d+) tests in ", raw, re.M) == [str(count).encode()],
                "Unexpected test count: " + name,
            )
            if fault:
                check(
                    p.returncode == 1
                    and b"FAILED (failures=1)" in raw
                    and b"FAIL: test_gap_of_exactly_one_second_preserves" in raw,
                    "Boundary control did not detect the expected fault",
                )
            else:
                check(p.returncode == 0 and raw.rstrip().endswith(b"\nOK"), "Tests failed: " + name)
            rows.append(
                dict(
                    suite=name,
                    tests=count,
                    exitCode=p.returncode,
                    intentionalFault=fault,
                    sha256=digest(raw),
                )
            )

        base = Path(tmp) / "baseline"
        git(root, "clone", "--no-local", "--no-checkout", str(clone), str(base))
        git(base, "checkout", "--detach", cfg["base"])
        run(base, "baseline", ["tools/check.py"], 54)
        run(clone, "recovery", specific, 7)
        run(clone, "candidate-suite", ["tools/check.py"], 61)
        mutated = Path(tmp) / "negative"
        shutil.copytree(clone, mutated, ignore=shutil.ignore_patterns(".git"))
        gate = mutated / TEMPORAL
        source = gate.read_bytes()
        check(source.count(b"elapsed>1000000000") == 1)
        gate.write_bytes(source.replace(b"elapsed>1000000000", b"elapsed>=1000000000"))
        run(mutated, "boundary-control", specific, 7, True)
        run(clone, "recovery-repeat", specific, 7)
    check(identify(cfg, root) == candidate)
    combined = b"".join(
        (row["suite"] + "\n").encode() + (root / (row["suite"] + ".txt")).read_bytes() + b"\n"
        for row in rows
    )
    (root / "run.log").write_bytes(combined)
    return dict(
        candidate=candidate,
        checks=rows,
        passed=True,
        completedAt=now(),
        logSha256=digest(combined),
        scope="Offline macOS Python, fake fusion and synthetic input",
        log=combined.decode(),
    )


def prove(cfg, root, candidate, record):
    check(identify(cfg, root) == candidate == record["candidate"] and record["passed"])
    check(digest((root / "coverage.patch").read_bytes()) == candidate["patchSha256"])
    check(digest((root / "run.log").read_bytes()) == record["logSha256"])
    for row in record["checks"]:
        check(digest((root / (row["suite"] + ".txt")).read_bytes()) == row["sha256"])
