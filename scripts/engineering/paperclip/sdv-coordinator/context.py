# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT

"""Serve the owner-scoped Vision briefing over stdio. No general file or HTTP tool."""

import json
import os
from pathlib import Path
import re
import sys
from urllib.request import build_opener, HTTPRedirectHandler, Request
from uuid import UUID


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def api(path, body=None, *, raw=False, method=None):
    req = Request("http://127.0.0.1:3100/api/" + path, headers={
        "Authorization": "Bearer " + os.environ["PAPERCLIP_API_KEY"],
        "X-Paperclip-Run-Id": os.environ["PAPERCLIP_RUN_ID"],
        "Content-Type": "application/json",
    }, data=None if body is None else json.dumps(body).encode(), method=method)
    with build_opener(NoRedirect).open(req, timeout=6) as response:
        if raw:
            data = response.read(256 * 1024 + 1)
            if len(data) > 256 * 1024:
                raise ValueError("Unexpected protocol attachment size")
            return data
        return json.load(response)


def authorize(binding, run, issue, project):
    """The owner may consult the exported evidence only through this coordinator."""
    agent = binding["agent"]
    if not (
        run["agentId"] == agent == issue["assigneeAgentId"]
        and run["issueId"] == issue["id"]
        and run["companyId"] == project["companyId"] == issue["companyId"] == binding["company"]
        and project["id"] == binding["project"]
        and project["decisionOwnerUserId"] == binding["owner"]
        and issue["conversationAgentId"] == agent
        and issue["conversationUserId"] == binding["owner"]
        and run["status"] == "running"
    ):
        raise ValueError("Outside the authorized owner conversation")


def trace(draft, requirement_id):
    """Follow explicit references instead of assuming identifiers have matching suffixes."""
    def resolve(collection, record_id):
        record, = [item for item in draft[collection] if item["id"] == record_id]
        return record

    req = resolve("requirements", requirement_id)
    return {
        "useCases": [resolve("useCases", uid) for uid in req["useCases"]],
        "requirement": req,
        "design": [resolve("design", did) for did in req["design"]],
        "testCase": resolve("testCases", req["testCase"]),
    }


def lookup(info, name, args):
    summary = info["summary"]
    if name == "vision_status" and args == {}:
        return summary
    if name == "vision_trace" and set(args) == {"requirement"}:
        chain = trace(info["draft"], args["requirement"])
        result = summary["recordedCheck"]
        chain["verification"] = result if chain["testCase"]["id"] == result["id"] else {
            "status": "Planned in Test Cases. No linked result in this export."}
        return dict(chain, observed=summary["observed"], links=summary["links"])
    raise ValueError("Unsupported query")


HANDOFF = "Assign the offline protocol check to Vision Pilot Project Agent in Vision Pilot."
TITLE = "Verify the Vision Services protocol offline"


def prepare(binding, run, issue, project, comments):
    """Only the live owner's exact standalone message may queue this one named assignment."""
    messages = [c for c in comments if c.get("authorUserId") and not c.get("deletedAt")]
    last = max(messages, key=lambda c: c["createdAt"])
    if not (issue["workMode"] == "standard"
            and last["id"] == run["contextSnapshot"]["commentId"]
            and last["authorUserId"] == binding["owner"]
            and last["body"].strip() == HANDOFF
            and project["leadAgentId"] == binding["lead"]
            and project["status"] == "in_progress"):
        raise ValueError("Explicit owner instruction in Auto required")
    return {
        "idempotencyKey": "sdv-vision-check:" + last["id"],
        "title": TITLE,
        "projectId": binding["project"], "projectWorkspaceId": binding["workspace"],
        "assigneeAgentId": binding["lead"], "status": "backlog",
        "description": (
            "SDV-COORD-001 · Verify the coordinator handoff for VP-UC-03 and VP-RQ-07. "
            "Explain how the timing gate treats exactly one second and a longer gap. "
            "Cite the pinned implementation and the test. Wait for the owner's explicit "
            "offline request in this task before calling Vision Runner. Return its log, "
            "report and receipt. This protocol suite is separate from VP-TC-07. "
            "No source change, build, deployment, hardware, approval or release."
        ),
    }


def protocol_status(info, issue):
    """Reconcile the latest coordinator handoff and its exact runner child."""
    b = info["binding"]
    tasks = api("companies/" + b["company"] + "/issues?projectId=" + b["project"])
    owned = [t for t in tasks if t.get("originIssueId") == issue["id"]
             and t.get("createdByAgentId") == b["agent"] and t["projectId"] == b["project"]
             and t["title"] == TITLE and t.get("assigneeAgentId") == b["lead"]]
    if not owned:
        return "No visible matching handoff in this conversation"
    parent = max(owned, key=lambda row: row["createdAt"])
    result = {"task": "/SDV/issues/" + parent["identifier"], "status": parent["status"],
              "offline": "No verified result for this assignment yet"}
    children = [t for t in tasks if t.get("parentId") == parent["id"]
                and t["projectId"] == b["project"] and t["createdByAgentId"] == b["lead"]
                and t.get("assigneeAgentId") == b["runner"] and t["title"] == "Run Vision Services protocol checks"]
    if len(children) != 1:
        return result
    child = children[0]
    result.update(child="/SDV/issues/" + child["identifier"], childStatus=child["status"])
    if child["status"] != "done":
        return result
    key = "offline-workspace-result"
    doc = api("issues/" + str(UUID(child["id"])) + "/documents/" + key)
    if doc["issueId"] != child["id"]:
        raise ValueError("Wrong result document")
    links = re.findall(r"\[(Offline test log|Run receipt)\]\((/api/attachments/[0-9a-f-]{36}/content)\)", doc["body"])
    if len(links) != 2 or len(dict(links)) != 2:
        raise ValueError("Missing or duplicate attachments")
    paths = dict(links)
    log = api(paths["Offline test log"][5:], raw=True)
    receipt = json.loads(api(paths["Run receipt"][5:], raw=True))
    if not (receipt["issueId"] == child["id"] and receipt["exitCode"] == 0
            and receipt["status"] == "passed" and receipt["offlinePassed"] == 11
            and receipt["sourceRevision"] == info["summary"]["specification"]["githubMain"]
            and receipt["sourceRepository"] == "https://github.com/alexmaninblack/vision-pilot-services.git"
            and log == receipt["offlineLog"].encode() and b"Ran 11 tests" in log and log.rstrip().endswith(b"OK")):
        raise ValueError("Receipt and log do not prove this task")
    return dict(result, report=result["child"] + "#document-" + key,
                offline="11/11 protocol checks passed. Separate from VP-TC-07 and native AI-DLC stages.",
                sourceRevision=receipt["sourceRevision"], log=paths["Offline test log"], receipt=paths["Run receipt"])


def serve(info, run, issue, project, name, args):
    b = info["binding"]
    authorize(b, run, issue, project)
    if name == "prepare_vision_check" and args == {}:
        body = prepare(b, run, issue, project, api("issues/" + issue["id"] + "/comments"))
        row = api("companies/" + b["company"] + "/issues", body)
        if not (row["projectId"] == b["project"] and row["assigneeAgentId"] == b["lead"]
                and row["createdByAgentId"] == b["agent"] and row["title"] == body["title"]):
            raise ValueError("Task binding mismatch")
        return {"task": row["identifier"], "status": row["status"],
                "url": "/SDV/issues/" + row["identifier"], "owner": "Vision Pilot Project Agent"}
    answer = lookup(info, name, args)
    if name == "vision_status":
        answer = dict(answer)
        try:
            projects = api("companies/" + b["company"] + "/projects")
            answer["currentlyVisibleProjects"] = [p["name"] for p in projects
                                                   if p["id"] == b["project"] or p["visibility"] != "private"]
        except (OSError, ValueError, KeyError, TypeError):
            answer["currentlyVisibleProjects"] = "Live project list unavailable"
        try:
            answer["latestProtocolHandoff"] = protocol_status(info, issue)
        except (OSError, ValueError, KeyError, TypeError):
            answer["latestProtocolHandoff"] = "Unable to verify live protocol evidence. Do not infer success."
    return answer


def dispatch(message):
    method = message["method"]
    if method == "initialize":
        return {"protocolVersion": message["params"]["protocolVersion"],
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "SDV Lab coordinator", "version": "1.0"}}
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": [
            {"name": "vision_status", "description": "Read the dated Vision scope, verification, decision and rollout evidence.",
             "annotations": {"readOnlyHint": True}, "inputSchema": {
                 "type": "object", "properties": {}, "additionalProperties": False}},
            {"name": "vision_trace", "description": "Follow one VP-RQ identifier through the exported project definition and evidence.",
             "annotations": {"readOnlyHint": True}, "inputSchema": {
                 "type": "object", "properties": {"requirement": {"type": "string"}},
                 "required": ["requirement"], "additionalProperties": False}},
            {"name": "prepare_vision_check", "description": "Create a single pending Vision protocol assignment on the exact owner instruction in Auto. Does not execute a test.",
             "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": True},
             "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False}},
        ]}
    if method != "tools/call":
        raise NotImplementedError
    try:
        info = json.loads(Path(__file__).with_name("evidence.json").read_text())
        binding = info["binding"]
        run = api("heartbeat-runs/" + str(UUID(os.environ["PAPERCLIP_RUN_ID"])))
        issue = api("issues/" + str(UUID(run["issueId"])))
        project = api("projects/" + str(UUID(binding["project"])))
        params = message["params"]
        answer = serve(info, run, issue, project, params["name"], params.get("arguments", {}))
        return {"content": [{"type": "text", "text": json.dumps(answer, ensure_ascii=False)}]}
    except (OSError, ValueError, KeyError, TypeError) as error:
        # Keep server responses, account identifiers and auth material out of replies.
        detail = type(error).__name__
        if hasattr(error, "code"):
            detail += " " + str(error.code)
        if isinstance(error, KeyError):
            detail += " in expected fields"
        return {"isError": True, "content": [{"type": "text",
                "text": f"Vision evidence unavailable for this request ({detail})."}]}


def main():
    for line in sys.stdin:
        message = json.loads(line)
        if "id" not in message:
            continue
        reply = {"jsonrpc": "2.0", "id": message["id"]}
        try:
            reply["result"] = dispatch(message)
        except NotImplementedError:
            reply["error"] = {"code": -32601, "message": "Method not found"}
        print(json.dumps(reply), flush=True)


if __name__ == "__main__":
    main()
