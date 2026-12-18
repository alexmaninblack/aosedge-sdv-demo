#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Read pinned Vision sources and delegate explicit offline requests from a project chat."""

import json
import os
import re
import subprocess
import time
from uuid import UUID

from vision_runner_mcp import SOURCE_PATHS, TOOL, delegate_runner_task, main, respond as base_respond
from adapter import (PROTOCOL_REQUEST, SERVICES_REPO, SERVICES_REVISION, WORKSPACE_RESULT,
                     current_run, post_project_reply, project_reply_link, request)


GIT = ["git", "-C", "/paperclip/source/vision-pilot-services"]
SOURCE_BASE = f"{SERVICES_REPO.removesuffix('.git')}/blob/{SERVICES_REVISION}/"
SOURCE_ROOTS = ("README.md", "common/vision_common", "apps", "tests/test_protocol.py")
ANSWER_SCHEMA = {"type": "object", "required": ["sourceAnswer"], "additionalProperties": False,
                 "properties": {"sourceAnswer": {"type": "string"}}}
TOOLS = [
    {"name": "read_vision_sources", "description": "Read numbered first-party Vision source and test lines at the verified revision. Omit paths to see the timing files; use listOnly to discover eligible files.",
     "inputSchema": {"type": "object", "additionalProperties": False, "properties": {
         "paths": {"type": "array", "maxItems": 6, "items": {"type": "string"}}, "listOnly": {"type": "boolean"},
     }}},
    {"name": "record_vision_answer", "description": "Post the English answer with pinned GitHub line links to the current Vision task.",
     "inputSchema": ANSWER_SCHEMA},
    {**TOOL, "description": "Post the English answer and delegate the offline Vision suite when the decision owner explicitly requested it. Return the actual report and log."},
]


def task_context():
    run = current_run()
    task = str(UUID(run.get("issueId") or os.environ["PAPERCLIP_TASK_ID"]))
    issue = request(f"/api/issues/{task}")
    agent = os.environ["PAPERCLIP_AGENT_ID"]
    if (run.get("agentId") != agent or issue.get("assigneeAgentId") != agent
            or issue.get("projectId") != os.environ["SDV_VISION_PROJECT"] or issue["status"] == "cancelled"):
        raise RuntimeError("The Vision tools require an assigned task in Vision Pilot")
    return run, issue


def input_comment(run, issue):
    comments = request(f"/api/issues/{issue['id']}/comments")
    human = sorted((item for item in comments if item.get("authorUserId") and not item.get("deletedAt")),
                   key=lambda item: item["createdAt"])
    context = run.get("contextSnapshot") or {}
    wake_id = context.get("commentId") or run.get("wakeCommentId") or os.environ.get("PAPERCLIP_WAKE_COMMENT_ID")
    comment = next((item for item in human if item["id"] == wake_id), human[-1] if human else None)
    if comment is None:
        raise RuntimeError("A human comment in the assigned task is required")
    replies = [item["body"] for item in comments if item.get("authorAgentId") == run["agentId"]]
    return comment, replies, comment is human[-1]


def eligible_paths():
    paths = subprocess.check_output([*GIT, "ls-tree", "-r", "--name-only", SERVICES_REVISION, "--", *SOURCE_ROOTS],
                                    text=True, timeout=10).splitlines()
    return [path for path in paths if path.endswith((".md", ".py"))]


def source_lines(path):
    return subprocess.check_output([*GIT, "show", f"{SERVICES_REVISION}:{path}"], text=True, timeout=10).splitlines()


def read_sources(paths=None, listOnly=False):
    task_context()
    allowed = eligible_paths()
    if listOnly:
        return {"revision": SERVICES_REVISION, "paths": allowed}
    paths = SOURCE_PATHS if paths is None else paths
    if not isinstance(paths, (tuple, list)) or not 1 <= len(paths) <= 6 or any(path not in allowed for path in paths):
        raise ValueError("Select one to six files from the pinned Vision source catalog")
    sections = []
    for path in paths:
        numbered = "\n".join(f"{number}: {line}" for number, line in enumerate(source_lines(path), 1))
        sections.append(f"{SOURCE_BASE}{path}\n{numbered}")
    text = "\n\n".join(sections)
    if len(text) > 160_000:
        raise ValueError("Select a smaller set of source files")
    return text


def checked_answer(answer):
    if not isinstance(answer, str) or not 1 <= len(answer.strip()) <= 3500:
        raise ValueError("Provide a short English answer")
    links = re.findall(re.escape(SOURCE_BASE) + r"([A-Za-z0-9_./-]+)#L(\d+)(?:-L(\d+))?", answer)
    allowed = eligible_paths()
    if not links or any(path not in allowed or not 1 <= int(start) <= int(end or start) <= len(source_lines(path))
                        for path, start, end in links):
        raise ValueError("Link to valid line ranges in the pinned Vision source")
    return answer.strip()


def record_answer(sourceAnswer, run_checks=False):
    run, issue = task_context()
    comment, replies, latest = input_comment(run, issue)
    path = f"/api/issues/{issue['id']}"
    comment_id = comment["id"]
    if run_checks:
        project = request(f"/api/projects/{issue['projectId']}")
        if (issue["status"] not in {"todo", "in_progress"} or not latest
                or comment["authorUserId"] != project.get("decisionOwnerUserId")
                or not PROTOCOL_REQUEST.search(comment["body"].strip())):
            raise RuntimeError("The project decision owner must explicitly request the offline protocol suite in the latest comment")
    answer = checked_answer(sourceAnswer)
    if not any(project_reply_link(comment_id, "answer") in reply for reply in replies):
        post_project_reply(path, comment_id, "answer", "### Source answer\n\n" + answer)
    if not run_checks:
        return {"status": "answered", "revision": SERVICES_REVISION}

    child = delegate_runner_task(issue, f"vision-protocol:{issue['id']}:{comment_id}")
    child_path = f"/api/issues/{child['id']}"
    task_url = f"/{issue['identifier'].rsplit('-', 1)[0]}/issues/{child['identifier']}"
    for _ in range(34):
        child = request(child_path)
        if child["status"] in {"done", "blocked", "cancelled"}:
            break
        time.sleep(2)
    if child["status"] != "done":
        raise RuntimeError(f"Vision Runner reached {child['status']}. See {task_url}.")
    report = request(child_path + f"/documents/{WORKSPACE_RESULT}")
    links = dict(re.findall(r"\[(Run receipt|Offline test log)\]\((/api/attachments/[0-9a-f-]+/content)\)", report["body"]))
    if set(links) != {"Run receipt", "Offline test log"}:
        raise RuntimeError(f"Vision Runner has no complete evidence. See {task_url}.")
    receipt = request(links["Run receipt"])
    if (receipt.get("issueId") != child["id"] or receipt.get("sourceRevision") != SERVICES_REVISION
            or receipt.get("status") != "passed" or receipt.get("exitCode") != 0 or receipt.get("offlinePassed") != 11):
        raise RuntimeError(f"Vision Runner has no passing receipt for the requested revision. See {task_url}.")
    result = {"runnerTask": child["identifier"], "status": "passed", "passed": receipt["offlinePassed"],
              "sourceRevision": SERVICES_REVISION, "report": f"{task_url}#document-{WORKSPACE_RESULT}",
              "log": links["Offline test log"], "receipt": links["Run receipt"]}
    if not any(project_reply_link(comment_id, "result") in reply for reply in replies):
        post_project_reply(path, comment_id, "result", (
            f"### Vision Runner result\n\n**11 of 11 offline protocol checks passed** in {result['runnerTask']}.\n\n"
            f"[Verification report]({result['report']}) · [Offline test log]({result['log']}) · [Run receipt]({result['receipt']})"
        ))
    return result


def respond(message):
    method = message.get("method")
    if method == "tools/list":
        return {"tools": TOOLS}
    if method != "tools/call":
        return base_respond(message)
    params = message.get("params") or {}
    args = params.get("arguments") or {}
    try:
        name = params.get("name")
        if name == "read_vision_sources":
            result = read_sources(**args)
        elif name == "record_vision_answer":
            result = record_answer(args["sourceAnswer"])
        elif name == "run_vision_runner":
            result = record_answer(args["sourceAnswer"], run_checks=True)
        else:
            raise NotImplementedError
    except (KeyError, OSError, RuntimeError, TypeError, ValueError, subprocess.SubprocessError) as error:
        return {"content": [{"type": "text", "text": str(error)}], "isError": True}
    return {"content": [{"type": "text", "text": result if isinstance(result, str) else json.dumps(result)}]}


if __name__ == "__main__":
    main(respond)
