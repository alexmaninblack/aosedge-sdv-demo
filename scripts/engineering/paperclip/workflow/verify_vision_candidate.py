#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Verify an exact Vision Services candidate and retain its offline evidence."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tempfile


REPOSITORY = "https://github.com/alexmaninblack/vision-pilot-services.git"
IMAGE = "sha256:bb52ad41dac133a319dc0b1200d039e321b483fc47c17aa75aa4b568ef89a70b"


def git(worktree, *args):
    return subprocess.check_output(["git", "-C", str(worktree), *args], text=True).strip()


def run_check(command, cwd, target):
    with target.open("wb") as log:
        run = subprocess.run(command, cwd=cwd, stdout=log, stderr=subprocess.STDOUT, timeout=120, check=False)
    content = target.read_bytes()
    count = re.search(rb"^Ran (\d+) tests? in ", content, re.MULTILINE)
    return {
        "exitCode": run.returncode,
        "tests": int(count[1]) if count else 0,
        "passed": run.returncode == 0 and bool(count) and content.rstrip().endswith(b"OK"),
        "log": target.name,
        "logSha256": hashlib.sha256(content).hexdigest(),
    }


def verify(worktree, commit, test_python, output):
    if not re.fullmatch(r"[0-9a-f]{40}", commit) or git(worktree, "rev-parse", "HEAD") != commit:
        raise SystemExit("The checkout HEAD must equal the full requested candidate commit")
    if git(worktree, "remote", "get-url", "origin") != REPOSITORY or git(worktree, "status", "--porcelain", "--untracked-files=all"):
        raise SystemExit("Use a clean checkout belonging to Vision Services")
    output.mkdir(parents=True, exist_ok=False)
    tree = git(worktree, "rev-parse", f"{commit}^{{tree}}")
    # Export Git objects so only committed candidate bytes enter either test.
    with tempfile.TemporaryDirectory(prefix="candidate-", dir=output) as directory:
        snapshot = Path(directory)
        with tempfile.TemporaryFile(dir=output) as archive:
            subprocess.run(["git", "-C", str(worktree), "archive", "--format=tar", commit], stdout=archive, check=True)
            archive.seek(0)
            subprocess.run(["tar", "-xf", "-", "-C", directory], stdin=archive, check=True)
        protocol = run_check([
            "docker", "run", "--rm", "--network", "none", "--read-only",
            "--security-opt", "no-new-privileges:true", "--cap-drop", "ALL",
            "--mount", f"type=bind,src={snapshot},dst=/checkout,readonly",
            "-e", "PYTHONDONTWRITEBYTECODE=1", "-e", "PYTHONPATH=/checkout/common",
            "--workdir", "/checkout", IMAGE, "python3", "-m", "unittest", "discover", "-s", "tests",
            "-p", "test_protocol.py", "-v",
        ], snapshot, output / "vision-protocol-linux-arm64.txt")
        source = run_check([
            "sandbox-exec", "-p", "(version 1) (allow default) (deny network*)",
            str(test_python), "-B", "tools/check.py",
        ], snapshot, output / "vision-source-macos-arm64.txt")
    passed = protocol["passed"] and source["passed"]
    receipt = {
        "repository": REPOSITORY,
        "candidate": commit,
        "tree": tree,
        "result": "passed" if passed else "failed",
        "checks": {
            "linuxArm64Protocol": {"imageId": IMAGE, "network": "disabled", **protocol},
            "macosArm64Source": {"network": "denied by macOS sandbox", **source},
        },
    }
    (output / "vision-candidate-receipt.json").write_text(json.dumps(receipt, indent=2) + "\n")
    print(json.dumps(receipt, indent=2))
    return 0 if passed else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("worktree", type=Path)
    parser.add_argument("commit")
    parser.add_argument("test_python", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    return verify(args.worktree.resolve(), args.commit, args.test_python.absolute(), args.output.resolve())


if __name__ == "__main__":
    raise SystemExit(main())
