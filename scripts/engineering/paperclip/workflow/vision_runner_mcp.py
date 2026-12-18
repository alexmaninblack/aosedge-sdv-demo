#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Expose the allowlisted Vision Pilot offline run on a private MCP stdio channel."""

import json
import os
import re
import subprocess
import sys
import time
from uuid import UUID

sys.path.insert(0, "/workflow")
from adapter import DELEGATED_MARKER, DELEGATED_TITLE, SERVICES_REPO, SERVICES_REVISION, WORKSPACE_RESULT, current_run, request

TASK_TITLE = "Verify native Codex and call Vision Runner"
SOURCE_PATHS = ("common/vision_common/temporal.py", "apps/assessment/vision_assessment/core.py",
                "apps/assessment/vision_assessment/__main__.py", "tests/test_protocol.py")
READ_TOOL = {
    "name": "read_vision_sources",
    "description": "Read numbered Vision timing implementation and test lines from the pinned Git commit.",
    "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
}
TOOL = {
    "name": "run_vision_runner",
    "description": "Record the source answer and run the pinned Vision Services protocol checks offline.",
    "inputSchema": {
        "type": "object",
        "required": ["sourceAnswer"],
        "additionalProperties": False,
        "properties": {"sourceAnswer": {"type": "string", "description": "English answer with pinned GitHub source links."}},
    },
}


def read_vision_sources():
    git = ["git", "-C", "/paperclip/source/vision-pilot-services"]
    source_base = f"{SERVICES_REPO.removesuffix('.git')}/blob/{SERVICES_REVISION}"
    sections = []
    for path in SOURCE_PATHS:
        source = subprocess.check_output([*git, "show", f"{SERVICES_REVISION}:{path}"], text=True, timeout=10)
        numbered = "\n".join(f"{number}: {line}" for number, line in enumerate(source.splitlines(), 1))
        sections.append(f"{source_base}/{path}\n{numbered}")
    return "\n\n".join(sections)


def delegate_runner_task(issue, idempotency_key=None):
    workspaces = request(f"/api/projects/{issue['projectId']}/workspaces")
    primary, = [w for w in workspaces if w.get("isPrimary") and w.get("repoUrl") == SERVICES_REPO]
    runner_id = os.environ["SDV_VISION_RUNNER"]
    child = request(f"/api/companies/{issue['companyId']}/issues", "POST", {
        "idempotencyKey": idempotency_key or f"native-vision-protocol:{issue['id']}",
        "parentId": issue["id"], "projectId": issue["projectId"], "projectWorkspaceId": primary["id"],
        "title": DELEGATED_TITLE,
        "description": f"{DELEGATED_MARKER}\n\nRun the pinned Vision Services protocol suite offline and return the evidence to the parent task.",
        "assigneeAgentId": runner_id, "status": "todo",
        "executionWorkspaceSettings": {
            "mode": "isolated_workspace",
            "workspaceStrategy": {"type": "git_worktree", "baseRef": SERVICES_REVISION},
        },
    })
    if child.get("parentId") != issue["id"] or child.get("assigneeAgentId") != runner_id:
        raise RuntimeError("The runner assignment does not match the native test task")
    return child


def run_vision_runner(source_answer):
    if not isinstance(source_answer, str) or not 1 <= len(source_answer.strip()) <= 3500:
        raise ValueError("Provide a short English source answer")
    source_base = f"{SERVICES_REPO.removesuffix('.git')}/blob/{SERVICES_REVISION}/"
    if not re.search(re.escape(source_base) + r"[A-Za-z0-9_./-]+#L\d+", source_answer):
        raise ValueError("The answer must link to the pinned source revision and line")

    run = current_run()
    issue_id = str(UUID(run.get("issueId") or os.environ["PAPERCLIP_TASK_ID"]))
    base = f"/api/issues/{issue_id}"
    issue = request(base)
    agent_id = os.environ["PAPERCLIP_AGENT_ID"]
    if (issue["projectId"] != os.environ["SDV_VISION_PROJECT"] or issue["assigneeAgentId"] != agent_id
            or issue["title"] != TASK_TITLE or issue.get("parentId") or issue["status"] not in {"todo", "in_progress"}):
        raise RuntimeError("The Vision Runner tool is only available to the isolated native Codex test task")

    own_comments = [c["body"] for c in request(base + "/comments") if c.get("authorAgentId") == agent_id]
    if not any(body.startswith("### Source answer\n") for body in own_comments):
        request(base + "/comments", "POST", {"body": "### Source answer\n\n" + source_answer.strip()})

    child = delegate_runner_task(issue)
    child_path = f"/api/issues/{child['id']}"
    prefix = issue["identifier"].rsplit("-", 1)[0]
    task_url = f"/{prefix}/issues/{child['identifier']}"
    for _ in range(34):
        child = request(child_path)
        if child["status"] in {"done", "blocked", "cancelled"}:
            break
        time.sleep(2)
    if child["status"] != "done":
        raise RuntimeError(f"Vision Runner reached {child['status']}. See {task_url}.")

    report = request(child_path + f"/documents/{WORKSPACE_RESULT}")
    log = re.search(r"\[Offline test log\]\((/api/attachments/[0-9a-f-]+/content)\)", report["body"])
    if not log or "11/11 passed" not in report["body"]:
        raise RuntimeError(f"Vision Runner did not publish a passing report and log. See {task_url}.")

    result = {
        "runnerTask": child["identifier"], "status": "passed", "passed": 11,
        "sourceRevision": SERVICES_REVISION,
        "report": f"{task_url}#document-{WORKSPACE_RESULT}", "log": log[1],
    }
    if not any(body.startswith("### Vision Runner result\n") for body in own_comments):
        request(base + "/comments", "POST", {"body": (
            "### Vision Runner result\n\n"
            f"**11 of 11 offline protocol checks passed** in {result['runnerTask']}.\n\n"
            f"[Verification report]({result['report']}) · [Offline test log]({result['log']})"
        )})
    request(base, "PATCH", {"status": "done"})
    return result


def respond(message):
    method = message.get("method")
    params = message.get("params") or {}
    if method == "initialize":
        return {"protocolVersion": params["protocolVersion"], "capabilities": {"tools": {}},
                "serverInfo": {"name": "Vision Runner", "version": "1.0"}}
    if method == "tools/list":
        return {"tools": [READ_TOOL, TOOL]}
    if method == "tools/call" and params.get("name") == READ_TOOL["name"]:
        return {"content": [{"type": "text", "text": read_vision_sources()}]}
    if method == "tools/call" and params.get("name") == TOOL["name"]:
        try:
            result = run_vision_runner(params.get("arguments", {}).get("sourceAnswer"))
        except (KeyError, OSError, RuntimeError, ValueError) as error:
            return {"content": [{"type": "text", "text": str(error)}], "isError": True}
        return {"content": [{"type": "text", "text": json.dumps(result)}]}
    if method == "ping":
        return {}
    raise NotImplementedError


def main(handler=respond):
    for line in sys.stdin:
        message = json.loads(line)
        if "id" not in message:
            continue
        reply = {"jsonrpc": "2.0", "id": message["id"]}
        try:
            reply["result"] = handler(message)
        except NotImplementedError:
            reply["error"] = {"code": -32601, "message": "Method not found"}
        print(json.dumps(reply), flush=True)


if __name__ == "__main__":
    main()
