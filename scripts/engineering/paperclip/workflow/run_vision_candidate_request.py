#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Execute a pinned Vision offline request after Paperclip QA dispatches it."""

import argparse
import json
from pathlib import Path
import time

from verify_vision_candidate import git, verify


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("control", type=Path)
    parser.add_argument("worktree", type=Path)
    parser.add_argument("test_python", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    manifest = json.loads((args.control / "manifest.json").read_bytes())
    target = args.control / "request.json"
    for _ in range(240):
        if target.exists():
            break
        time.sleep(1)
    else:
        raise SystemExit("No Paperclip QA request was received")
    dispatch = json.loads(target.read_bytes())
    if any(dispatch[key] != manifest[key] for key in ("issueId", "agentId", "candidate")):
        raise SystemExit("The request does not match the authorized candidate")
    if git(args.worktree, "rev-parse", "HEAD^{tree}") != manifest["tree"]:
        raise SystemExit("The candidate checkout has an unexpected source tree")
    output = args.output.resolve()
    code = verify(args.worktree.resolve(), manifest["candidate"], args.test_python.absolute(), output)
    receipt = json.loads((output / "vision-candidate-receipt.json").read_bytes())
    pending = args.control / "result.partial"
    pending.write_text(json.dumps({"dispatch": dispatch, "receipt": receipt}) + "\n")
    pending.replace(args.control / "result.json")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
