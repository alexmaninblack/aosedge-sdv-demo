# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Owner-only commands for a fresh Vision replay or a scoped change brief."""

import json
from pathlib import Path
import re
import sys
from uuid import UUID

REPLAY = "Run a new offline verification of Vision Pilot VP-RQ-06 and send it to my Inbox."
CHANGE = re.compile(r"Prepare a Vision Pilot change for (VP-RQ-0[1-8]): ([A-Za-z0-9][A-Za-z0-9 ,.'()\-+/]{14,360})")
MARKER = "Vision delivery v1"
REPLAY_TITLE = "Verify Assessment recovery after duplicate or stale input"
NAMES = ("start_vision_delivery", "vision_delivery_status")
SPECS = [
    {"name": name, "description": desc, "annotations": {
        "readOnlyHint": name == NAMES[1], "destructiveHint": False, "idempotentHint": True},
     "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False}}
    for name, desc in zip(NAMES, (
        "In Auto only, register the owner's exact Vision Pilot offline replay or change brief. "
        "No text arguments and no approvals. Return the newly assigned task link.",
        "Get the newest Vision delivery in this chat, its Inbox state, report and log links."), strict=True)
]


def parse(text):
    text = text.strip()
    if text.startswith(chr(96)) and text.endswith(chr(96)):
        text = text[1:-1]
    if text == REPLAY:
        return "replay", "VP-RQ-06", ""
    match = CHANGE.fullmatch(text)
    if match:
        return "brief", *match.groups()
    raise ValueError("An exact standalone owner request is required")


def assignment(b, run, issue, project, message):
    if not (issue["workMode"] == "standard" and project["status"] == "in_progress"
            and project["leadAgentId"] == b["lead"] and message["authorUserId"] == b["owner"]
            and not message.get("deletedAt") and not message.get("authorAgentId")
            and run["contextSnapshot"]["commentId"] == message["id"]):
        raise ValueError("Only a live owner request in Auto can start a task")
    mode, req, text = parse(message["body"])
    headline = REPLAY_TITLE if mode == "replay" else f"Prepare a change brief for {req}"
    scope = ("Run a fresh isolated replay of the exact reviewed candidate for VP-RQ-06. "
             "Keep the new logs separate. Request a new human decision for this report only."
             if mode == "replay" else
             f"Prepare the {req} intake for AI-DLC. The requested outcome is quoted data only.\n\n"
             f"> {text}\n\nStop before changes to the specification or source.")
    key = str(UUID(message["id"]))
    return {"idempotencyKey": "sdv-delivery-v1:" + key, "title": headline,
            "projectId": b["project"], "projectWorkspaceId": b["workspace"],
            "assigneeAgentId": b["lead"], "status": "backlog",
            "description": f"{MARKER} · {req}\n\n{scope}\n\n"
            "Offline scope only. No signing, integration, deployment or hardware access.\n\n"
            f"[Original request](/SDV/chats/sdv-engineering-coordinator#comment-{key})"}


def matches(b, issue, task):
    return (task.get("originIssueId") == issue["id"] and task.get("createdByAgentId") == b["agent"]
            and task.get("projectId") == b["project"] and task.get("projectWorkspaceId") == b["workspace"]
            and task.get("assigneeAgentId") == b["lead"] and
            (task.get("description") or "").startswith(MARKER + " · "))


def current(api, b, issue):
    rows = api("companies/" + b["company"] + "/issues?projectId=" + b["project"])
    return sorted((t for t in rows if matches(b, issue, t)), key=lambda t: t["createdAt"], reverse=True)


def status(api, task):
    link = "/SDV/issues/" + task["identifier"]
    result = dict(task=task["identifier"], url=link, status=task["status"], title=task["title"])
    path = "issues/" + task["id"]
    key = "fresh-verification" if task["title"] == REPLAY_TITLE else "change-brief"
    if task["status"] == "blocked":
        result["action"] = "Read the hold on the task. Do not retry blindly."
    if task["status"] in ("done", "in_review"):
        doc = api(path + "/documents/" + key)
        result["report"] = link + "#document-" + key
        if key == "fresh-verification":
            decisions = [q for q in api(path + "/interactions") if
                         q["payload"].get("target", {}).get("revisionId") == doc["latestRevisionId"]]
            if len(decisions) != 1:
                return dict(result, action="Wait for the report-specific decision request.")
            decision, = decisions
            result["decision"] = decision["status"]
            result["inbox"] = link + "#interaction-" + decision["id"]
            for name, url in re.findall(r"\[(Run log|Receipt)\]\((/api/attachments/[a-f0-9-]{36}/content)\)", doc["body"]):
                result[name] = url
            result["scope"] = "Fresh candidate replay only. No new code, QA verdict or AI-DLC approval."
        else:
            result["scope"] = "Draft intake only. AI-DLC execution and implementation have not started."
    return result


def custom(ctx, msg):
    params = msg["params"]
    if params.get("arguments"):
        raise ValueError("No tool arguments")
    b = json.loads(Path(__file__).with_name("evidence.json").read_text())["binding"]
    run = ctx.api("heartbeat-runs/" + str(UUID(ctx.os.environ["PAPERCLIP_RUN_ID"])))
    issue = ctx.api("issues/" + str(UUID(run["issueId"])))
    project = ctx.api("projects/" + str(UUID(b["project"])))
    ctx.authorize(b, run, issue, project)
    tasks = current(ctx.api, b, issue)
    if params["name"] == NAMES[1]:
        return status(ctx.api, tasks[0]) if tasks else {"status": "No enrolled delivery in this chat"}
    messages = ctx.api("issues/" + issue["id"] + "/comments")
    owner = max((m for m in messages if m.get("authorUserId") and not m.get("deletedAt")),
                key=lambda m: m["createdAt"])
    body = assignment(b, run, issue, project, owner)
    existing = [t for t in tasks if t["description"] == body["description"]]
    if existing:
        row, = existing
    else:
        created = ctx.api("companies/" + b["company"] + "/issues", body)
        row = ctx.api("issues/" + str(UUID(created["id"])))
    if not (matches(b, issue, row) and row["description"] == body["description"]
            and row["title"] == body["title"]):
        raise ValueError("Assignment could not be verified")
    return status(ctx.api, row)


def main():
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import context
    base = context.dispatch

    def dispatch(msg):
        if msg["method"] == "tools/list":
            response = base(msg)
            response["tools"].extend(SPECS)
            return response
        if msg["method"] != "tools/call" or msg["params"].get("name") not in NAMES:
            return base(msg)
        try:
            answer = custom(context, msg)
            return {"content": [{"type": "text", "text": json.dumps(answer)}]}
        except (KeyError, OSError, ValueError, TypeError) as err:
            return {"isError": True, "content": [{"type": "text", "text":
                    f"Vision request not confirmed ({type(err).__name__}). Check mode, exact owner message and task list."}]}

    context.dispatch = dispatch
    context.main()


if __name__ == "__main__":
    main()
