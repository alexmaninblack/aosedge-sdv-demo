#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Submit a single pinned offline check from its assigned Paperclip QA run."""

import json
import os
from pathlib import Path
import sys
import time
from uuid import UUID

sys.path.insert(0, "/workflow")
from adapter import current_run, request


ROOT = Path(__file__).resolve().parent
TOOL = {
    "name": "verify_candidate",
    "description": "Run both offline checks on the signed Vision candidate authorized for this QA task and return the machine receipt.",
    "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
}


def verify_candidate():
    control = ROOT / "control"
    manifest = json.loads((control / "manifest.json").read_bytes())
    run = current_run()
    task = str(UUID(run.get("issueId") or os.environ["PAPERCLIP_TASK_ID"]))
    agent = os.environ["PAPERCLIP_AGENT_ID"]
    if task != manifest["issueId"] or agent != manifest["agentId"] or run.get("agentId") != agent:
        raise RuntimeError("This candidate check is scoped to its assigned QA task and agent")
    issue = request(f"/api/issues/{task}")
    if issue["assigneeAgentId"] != agent or issue["projectId"] != manifest["projectId"] or issue["status"] not in {"todo", "in_progress"}:
        raise RuntimeError("The candidate QA assignment is unavailable")

    dispatch = {"issueId": task, "agentId": agent, "runId": str(UUID(run["id"])), "candidate": manifest["candidate"]}
    target = control / "request.json"
    if not target.exists():
        pending = control / f"{dispatch['runId']}.partial"
        pending.write_text(json.dumps(dispatch) + "\n")
        try:
            os.link(pending, target)
        except FileExistsError:
            pass
        finally:
            pending.unlink()
    if json.loads(target.read_bytes()) != dispatch:
        raise RuntimeError("Another QA run has already dispatched this candidate")

    result = control / "result.json"
    for _ in range(120):
        if result.exists():
            outcome = json.loads(result.read_bytes())
            if outcome["dispatch"] != dispatch:
                raise RuntimeError("The offline result does not match this QA run")
            return outcome
        time.sleep(1)
    raise RuntimeError("The offline executor did not return a result within 120 seconds")


def main():
    for line in sys.stdin:
        message = json.loads(line)
        if "id" not in message:
            continue
        method = message.get("method")
        reply = {"jsonrpc": "2.0", "id": message["id"]}
        if method == "initialize":
            reply["result"] = {"protocolVersion": message["params"]["protocolVersion"], "capabilities": {"tools": {}},
                               "serverInfo": {"name": "Vision Candidate Verification", "version": "1.0"}}
        elif method == "tools/list":
            reply["result"] = {"tools": [TOOL]}
        elif method == "tools/call" and message.get("params", {}).get("name") == TOOL["name"]:
            try:
                value = verify_candidate()
                reply["result"] = {"content": [{"type": "text", "text": json.dumps(value)}]}
            except (KeyError, OSError, RuntimeError, ValueError) as error:
                reply["result"] = {"content": [{"type": "text", "text": str(error)}], "isError": True}
        elif method == "ping":
            reply["result"] = {}
        else:
            reply["error"] = {"code": -32601, "message": "Method not found"}
        print(json.dumps(reply), flush=True)


if __name__ == "__main__":
    main()
