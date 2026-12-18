# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT

"""Wrap the existing Vision MCP adapter with scoped evidence-only completion."""

import json
from pathlib import Path
import sys

from context import api, protocol_status, TITLE

TOOL = "complete_vision_handoff"
RECOVERY = (
    "SDV-COORD-001 automated recovery from Codex Desktop. The existing runner report, log and "
    "receipt have been reconciled. Use vision_project.complete_vision_handoff to record the "
    "disposition for this offline task only. Do not start any test again. No approval or "
    "deployment is requested."
)


def finish(info, issue, run):
    """Only close a protocol assignment that has already returned its own evidence."""
    b = info["binding"]
    if not (issue["title"] == TITLE and issue["description"].startswith("SDV-COORD-001 · ")
            and issue["companyId"] == b["company"] == run["companyId"]
            and issue["projectId"] == b["project"] and issue["projectWorkspaceId"] == b["workspace"]
            and issue["createdByAgentId"] == b["agent"] and issue["originIssueId"]
            and issue["assigneeAgentId"] == b["lead"] == run["agentId"]
            and run["issueId"] == issue["id"] and run["status"] == "running"
            and issue["status"] == "in_progress" and issue["workMode"] == "standard"
            and not issue.get("executionPolicy") and not issue.get("executionState")):
        raise ValueError("This is not a running coordinator protocol task")
    path = "issues/" + issue["id"]
    result = protocol_status(info, {"id": issue["originIssueId"]})
    if (not isinstance(result, dict) or result.get("task") != "/SDV/issues/" + issue["identifier"]
            or not result.get("receipt")):
        raise ValueError("The exact protocol report, log and receipt must already be verified")
    if api(path + "/interactions"):
        raise ValueError("Leave tasks with decision records for the owner")
    owner = api("projects/" + b["project"])["decisionOwnerUserId"]
    comments = api(path + "/comments")
    people = sorted((c for c in comments if c.get("authorUserId") and not c.get("deletedAt")),
                    key=lambda c: c["createdAt"])
    if len(people) == 2 and people[-1]["authorUserId"] == owner and people[-1]["body"] == RECOVERY:
        people.pop()
    human, = people
    command = "Please run the Vision Services protocol checks offline."
    if (owner != b["owner"] or human["authorUserId"] != owner
            or human["body"].strip() not in (command, chr(96) + command + chr(96))):
        raise ValueError("A single explicit decision-owner request is required")
    evidence = [c["body"] for c in comments if c.get("authorAgentId") == b["lead"]
                and not c.get("deletedAt") and "#comment-" + human["id"] in c["body"]]
    if not (any("### Source answer" in body and "/blob/" + result["sourceRevision"] + "/" in body
                for body in evidence)
            and any(all(result[key] in body for key in ("report", "log", "receipt")) for body in evidence)):
        raise ValueError("The lead has not returned the source answer and links")
    fresh = api(path)
    if any(fresh.get(k) != issue.get(k) for k in ("status", "description", "updatedAt", "assigneeAgentId",
                                                   "projectId", "executionRunId")):
        raise ValueError("Assignment changed during verification")
    updated = api(path, {"status": "done", "comment": (
        "Offline handoff complete. The Vision lead verified the child receipt, source pin and matching log. "
        "This result covers the protocol suite only. "
        f"[Report]({result['report']}) · [Log]({result['log']}) · [Receipt]({result['receipt']})")},
        method="PATCH")
    if updated["status"] != "done" or api(path)["status"] != "done":
        raise ValueError("Disposition not confirmed")
    return dict(result, status="done")


def main():
    sys.path.insert(0, "/paperclip/agent-tools/vision-project-agent")
    import vision_project_mcp as lead

    def respond(message):
        params = message.get("params") or {}
        if message.get("method") == "tools/list":
            return {"tools": [*lead.TOOLS, {
                "name": TOOL, "description": "Complete a coordinator protocol task from the returned links and verified receipt only. Never starts or repeats checks.",
                "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False}}]}
        explicit = message.get("method") == "tools/call" and params.get("name") == TOOL
        previous = None if explicit else lead.respond(message)
        if not explicit and (params.get("name") != "run_vision_runner" or previous.get("isError")):
            return previous
        try:
            if explicit and params.get("arguments"):
                raise ValueError("No parameters allowed")
            run, issue = lead.task_context()
            if not explicit and issue["title"] != TITLE:
                return previous
            info = json.loads(Path(__file__).with_name("lead.json").read_text())
            result = finish(info, issue, run)
            if previous is not None:
                previous["content"].append({"type": "text", "text": "The offline assignment is now done."})
                return previous
            return {"content": [{"type": "text", "text": json.dumps(result)}]}
        except (KeyError, OSError, RuntimeError, TypeError, ValueError) as error:
            reason = str(error) if isinstance(error, ValueError) else type(error).__name__
            if hasattr(error, "code"):
                reason += " " + str(error.code)
            if previous:
                previous["content"].append({"type": "text", "text": "Result retained. Closure pending. " + reason})
                return previous
            return {"isError": True, "content": [{"type": "text", "text": "Closure pending. " + reason}]}

    return lead.main(respond)


if __name__ == "__main__":
    main()
