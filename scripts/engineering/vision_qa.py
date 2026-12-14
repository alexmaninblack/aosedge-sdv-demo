#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Validate a scoped MCP dispatch before serving it or replaying it in isolation."""

import argparse
import fcntl
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from vision_delivery import (REPO, UUID, Board, Hold, checked_dir, command, digest,
                             enrollment, journal, only, read, require,
                             validate_results, verify_git)


def authorize(board, cfg, dispatch, manifest, replay):
    """Match the owner, assigned workspace and exact Paperclip run before execution."""
    for name in ("issueId", "agentId", "runId"):
        require(re.fullmatch(UUID, dispatch[name]), "Invalid dispatch")
    require(dispatch == dict(issueId=cfg["task"], agentId=cfg["qaAgent"],
                             candidate=cfg["sha"], runId=dispatch["runId"]) and
            manifest == dict(issueId=cfg["task"], agentId=cfg["qaAgent"],
                             projectId=cfg["project"], candidate=cfg["sha"], tree=cfg["tree"]),
            "Unexpected QA task, agent or candidate")
    project = board.call("/api/projects/" + cfg["project"])
    parent = "/api/issues/" + cfg["issueId"]
    issue = board.call(parent)
    require(project["decisionOwnerUserId"] == board.user and
            project["companyId"] == cfg["company"] == issue["companyId"] and
            issue["projectId"] == cfg["project"] and issue["id"] == cfg["issueId"],
            "Wrong Vision project or decision owner")
    questions = board.call(parent + "/interactions")
    approval = only((q for q in questions if q["id"] == cfg["approval"]),
                    "Expected the Code Generation decision")
    target = approval["payload"]["target"]
    doc = board.call(parent + "/documents/generation-review")
    require(approval["kind"] == "request_confirmation" and
            approval["status"] == approval["result"]["outcome"] == "accepted" and
            approval["resolverPolicy"] == approval["effectiveResolverPolicy"] == "human_only" and
            approval["resolvedByUserId"] == board.user == approval["addresseeUserId"] and
            not approval.get("resolvedByAgentId") and
            approval["payload"]["acceptLabel"] == "Approve"
            and target["issueId"] == cfg["issueId"] and target["type"] == "issue_document"
            and target["key"] == "generation-review" and target["documentId"] == doc["id"]
            and target["revisionId"] == cfg["approvalRevision"] == doc["latestRevisionId"]
            and cfg["sha"][:7] in doc["body"]
            and digest(doc["body"].strip().encode()) == cfg["generationSha256"],
            "Code Generation approval is missing or stale")
    for q in questions:
        if q["id"] != approval["id"] and q["createdAt"] >= approval["createdAt"]:
            other = (q.get("payload") or {}).get("target") or {}
            require(replay and other.get("documentId") != doc["id"],
                    "A later decision prevents this dispatch")
    task = board.call("/api/issues/" + cfg["task"])
    run = board.call("/api/heartbeat-runs/" + dispatch["runId"])
    selection = task["workspaceSelection"]
    snapshot = run["contextSnapshot"]
    require(task["id"] == cfg["task"] == snapshot["issueId"] and
            task["identifier"] == cfg["qaTask"] and task["parentId"] == cfg["issueId"] and
            task["projectId"] == snapshot["projectId"] == cfg["project"] and
            task["assigneeAgentId"] == run["agentId"] == cfg["qaAgent"] and
            run["id"] == dispatch["runId"] and run["startedAt"] >= approval["resolvedAt"]
            and selection["source"] == "explicit" and
            selection["selection"]["kind"] == "configured_source" and
            selection["selection"]["projectWorkspaceId"] ==
            snapshot["paperclipWorkspace"]["workspaceId"] == cfg["workspaceId"],
            "Unexpected execution binding")
    if replay:
        require(run["status"] == "succeeded" and task["status"] == "done"
                and dispatch["runId"] == cfg["qaRun"], "No matching completed dispatch")
    else:
        require(issue["status"] in ("todo", "in_progress", "in_review") and
                task["status"] in ("todo", "in_progress") and run["status"] == "running",
                "QA run is no longer active")
    return task, run


def result(cfg, dispatch, task, run, output, replay):
    """Only make an independently checked, matching receipt eligible for handoff."""
    receipt = read(output / "vision-candidate-receipt.json")
    logs = {"source": (output / "vision-source-macos-arm64.txt").read_bytes(),
            "linux": (output / "vision-protocol-linux-arm64.txt").read_bytes()}
    gate = dict(cfg, qaRun=dispatch["runId"])
    validate_results(gate, run, task, dispatch, receipt, logs, cfg, active=not replay)
    return dict(dispatch=dispatch, receipt=receipt)


def publish(control, payload):
    """Publish a complete file once, without replacing a competing result."""
    path = control / "result.json"
    if not path.exists():
        with tempfile.NamedTemporaryFile(mode="w", dir=control) as stream:
            json.dump(payload, stream)
            stream.flush()
            os.fsync(stream.fileno())
            try:
                os.link(stream.name, path)
            except FileExistsError:
                pass
    require(not path.is_symlink() and read(path) == payload, "Another result owns the slot")


def execute(root, cfg, board, replay, wait):
    for field in ("project", "issueId", "task", "qaAgent", "workspaceId", "approval"):
        require(re.fullmatch(UUID, cfg[field]), "Invalid enrollment ID")
    for key in ("base", "sha", "tree"):
        require(re.fullmatch(r"[a-f0-9]{40}", cfg[key]), "Invalid Git identity")
    source = checked_dir(root / "workspaces", cfg["checkout"])
    runner = root / "deployment/workflow/verify_vision_candidate.py"
    python = root / "workspaces" / cfg["python"]
    require(python.parent.resolve().is_relative_to(root / "workspaces") and
            python.name == "python" and python.is_file(), "Invalid test environment")
    require(digest(runner.read_bytes()) == cfg["runnerSha256"], "Unexpected executor")
    control = checked_dir(root / ("evidence" if replay else "paperclip/agent-tools"),
                          cfg["archive" if replay else "control"])
    output_root = checked_dir(root / "evidence", cfg["output"])
    require(not output_root.is_relative_to(control), "Use separate host evidence")
    request = control / "request.json"
    deadline = time.monotonic() + wait
    while not request.exists() and time.monotonic() < deadline:
        time.sleep(1)
    require(request.is_file() and not request.is_symlink(), "No MCP request in this slot")
    dispatch = read(request)
    manifest = read(control / "manifest.json")
    task, run = authorize(board, cfg, dispatch, manifest, replay)
    if replay:
        require(read(control / "result.json") == result(cfg, dispatch, task, run, control, True),
                "Saved evidence does not match the recorded run")
    verify_git(source, cfg, cfg)
    require(command("docker", "image", "inspect", "--format", "{{.Id}} {{.Architecture}}",
                    cfg["image"]).strip() == cfg["image"] + " arm64", "Pinned image missing")
    folder = output_root / (("replay-" if replay else "dispatch-") + dispatch["runId"])
    folder.mkdir(mode=0o700, exist_ok=True)
    require(not folder.is_symlink(), "Unsafe evidence location")
    with (folder / "worker.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        output = folder / "qa"
        request_key = digest(json.dumps([cfg, dispatch, manifest], sort_keys=True).encode())
        key_path = folder / "enrollment.sha256"
        if key_path.exists():
            require(key_path.read_text().strip() == request_key, "Run enrollment changed")
        else:
            require(not (folder / "execute.json").exists() and not output.exists(),
                    "Unbound previous attempt")
            with key_path.open("x") as stream:
                stream.write(request_key + "\n")
                stream.flush()
                os.fsync(stream.fileno())
        if not (output / "vision-candidate-receipt.json").exists():
            require(replay or not (control / "result.json").exists(), "Slot already has a result")
            journal(folder, "execute", "started")
            with tempfile.TemporaryDirectory(dir=folder) as temp:
                checkout = Path(temp) / "source"
                command("git", "clone", "--no-local", "--no-checkout", str(source), str(checkout))
                command("git", "-C", str(checkout), "checkout", "--detach", cfg["sha"])
                command("git", "-C", str(checkout), "remote", "set-url", "origin",
                        f"https://github.com/{REPO}.git")
                verify_git(checkout, cfg, cfg)
                signers = command("git", "-C", str(checkout), "log", "-1",
                                  "--format=%(trailers:key=Signed-off-by,valueonly)")
                require(signers.strip(), "Missing DCO trailer")
                require(digest(runner.read_bytes()) == cfg["runnerSha256"],
                        "Executor changed during preparation")
                command(sys.executable, "-IB", str(runner), str(checkout), cfg["sha"],
                        str(python), str(output), timeout=260)
                verify_git(checkout, cfg, cfg)
        require(dispatch == read(request) and manifest == read(control / "manifest.json"),
                "Dispatch changed while executing")
        task, run = authorize(board, cfg, dispatch, manifest, replay)
        verify_git(source, cfg, cfg)
        payload = result(cfg, dispatch, task, run, output, replay)
        if not replay:
            publish(control, payload)
        journal(folder, "execute", "observed")
        return "replay_passed" if replay else "result_delivered"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("enrollment", type=Path)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--replay", action="store_true", help="Isolated run, no delivery")
    modes.add_argument("--serve", action="store_true", help="Serve one authorized MCP slot")
    parser.add_argument("--wait", type=int, default=0, metavar="SECONDS")
    args = parser.parse_args()
    os.umask(0o077)
    require(0 <= args.wait <= 3600, "Invalid wait")
    root = args.root.resolve(strict=True)
    cfg = enrollment(args.enrollment)
    board = Board(root / "credentials/first-owner.json")
    print(execute(root, cfg, board, args.replay, args.wait))


if __name__ == "__main__":
    try:
        main()
    except (Hold, LookupError, TypeError, OSError, ValueError, subprocess.SubprocessError) as error:
        print("Hold:", error if isinstance(error, Hold) else type(error).__name__, file=sys.stderr)
        sys.exit(1)
