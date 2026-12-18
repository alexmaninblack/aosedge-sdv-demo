# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Assess a scoped AI-DLC checkpoint. This MCP server cannot answer a human gate."""

import hashlib
import json
import os
import sys
from pathlib import Path
from uuid import UUID

HERE = Path(__file__).resolve().parent
READ = "read_pending_decision"
RECORD = "record_assessment"
OPTIONS = ("verified", "technical_gap", "conflict", "outside_scope", "insufficient_evidence")
FIELDS = {
    "assessment": {"type": "string", "enum": list(OPTIONS)},
    "scopeFit": {
        "type": "string",
        "description": "Compatibility with the request and existing requirements.",
    },
    "evidence": {
        "type": "string",
        "description": "Verification, review findings and remaining gaps.",
    },
    "recommendation": {
        "type": "string",
        "description": "Next action, reason and any owner decision.",
    },
}
for field in ("scopeFit", "evidence", "recommendation"):
    FIELDS[field].update(minLength=15, maxLength=2400)
    FIELDS[field]["description"] += " Use 1-3 short sentences, one line, no links or mentions."


def check(condition):
    if not condition:
        raise ValueError("Decision scope or evidence changed")


def fingerprint(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def route(facts, assessment):
    """Choose one allowed action. The agent can narrow authority, never expand it."""
    check(assessment in OPTIONS and facts["authority"] in {"owner", "technical"})
    check(
        facts["action"] in ("repeat_admission", "verify_records")
        and type(facts["reviewClear"]) is bool
    )
    if assessment in {"conflict", "outside_scope"}:
        return "escalate"
    if assessment != "verified" or not facts["reviewClear"]:
        return "return_to_project"
    return "check_then_owner" if facts["authority"] == "owner" else "check_only"


def validate(args):
    check(
        set(args) in (set(FIELDS), {"assessment", "r01", "r02", "recommendation"})
        and args["assessment"] in OPTIONS
    )
    for k in set(args) - {"assessment"}:
        value = args[k]
        check(isinstance(value, str) and 15 <= len(value.strip()) <= 2400)
        check(value.isprintable() and not any(s in value for s in ("@", "://", "](", "<", ">")))


def comment(d):
    args = d["answers"]
    validate(args)
    if "scopeFit" in args:
        return (
            "## Engineering assessment\n\n"
            f"**Scope** {args['scopeFit']}\n\n**Evidence** {args['evidence']}\n\n"
            f"**Recommendation** {args['recommendation']}\n\n"
            "This assessment grants no human approval, sign-off or release authority."
        )
    return (
        "## Engineering assessment\n\n"
        f"**R-01** {args['r01']}\n\n**R-02** {args['r02']}\n\n"
        f"**Recommendation** {args['recommendation']}\n\n"
        "This assessment grants no human approval, sign-off or release authority."
    )


def authorize(cfg, ticket, run, task, project, parent):
    check(run["status"] == "running" and task["status"] in ("todo", "in_progress"))
    role = ticket["role"]
    check(
        role in ("agent", "reviewer", "lead")
        and len({cfg["reviewer"], cfg["agent"], cfg["lead"]}) == 3
    )
    if role == "lead":
        check(ticket["brief"]["checkpoint"] == "plan-clarification")
    check(task["assigneeAgentId"] == run["agentId"] == cfg[role])
    check(
        cfg["company"]
        == task["companyId"]
        == run["companyId"]
        == project["companyId"]
        == parent["companyId"]
    )
    check(project["decisionOwnerUserId"] == cfg["owner"] and project["status"] == "in_progress")
    check(cfg["lead"] == project["leadAgentId"] == parent["assigneeAgentId"])
    check(cfg["project"] == task["projectId"] == project["id"] == parent["projectId"])
    check(task["parentId"] == parent["id"] == ticket["parent"] == cfg["parent"])
    check(
        run["issueId"] == task["id"] == ticket["task"]
        and (parent["status"] in ("blocked", "in_review", "in_progress")
             or (parent["status"] == "backlog"
                 and ticket["brief"].get("checkpoint") == "project-clarification"))
    )
    check(ticket["key"] == fingerprint(ticket["brief"]) and ticket["key"] in task["description"])
    check(all(task[k] == v for k, v in ticket["assignment"].items()))


def once(path, data):
    if not path.exists():
        with path.open("x") as stream:
            json.dump(data, stream)
    check(json.loads(path.read_bytes()) == data)


def serve(api, name, args):
    cfg = json.loads((HERE / "binding.json").read_bytes())
    rid = str(UUID(os.environ["PAPERCLIP_RUN_ID"]))
    run = api("heartbeat-runs/" + rid)
    check(run["id"] == rid)
    uid = str(UUID(run["issueId"]))
    slot = HERE / "slots" / uid
    check(slot.resolve() == slot)
    ticket = json.loads((slot / "input.json").read_bytes())
    if ticket["brief"].get("checkpoint") == "offline-recheck":
        check(ticket["role"] == "agent" and ticket["brief"]["policy"]["authority"] == "technical")
        check(ticket["brief"]["policy"]["action"] == "verify_records")
        check(ticket["brief"]["sourceParent"] == cfg["parent"])
        cfg = dict(cfg, parent=str(UUID(ticket["parent"])))
    if ticket["brief"].get("checkpoint") == "project-clarification":
        brief = ticket["brief"]
        check(ticket["role"] == "agent" and brief["policy"] == {
            "authority": "owner", "action": "verify_records", "reviewClear": False})
        parent = api("issues/" + str(UUID(ticket["parent"])))
        check(parent["createdByAgentId"] == cfg["agent"] and parent["originIssueId"])
        check(parent["originRunId"] == brief["originRun"])
        check(parent["description"] == brief["assignment"]
              and parent["description"].startswith("Project change v1 · "))
        check(parent["id"] == ticket["parent"] and not parent.get("parentId"))
        cfg = dict(cfg, parent=parent["id"])
    path = "issues/" + uid
    task = api(path)
    authorize(
        cfg, ticket, run, task, api("projects/" + cfg["project"]), api("issues/" + cfg["parent"])
    )
    who = {"task": uid, "run": rid, "agent": run["agentId"], "key": ticket["key"]}
    inspection = slot / f"inspected-{rid}.json"
    if name == READ and not args:
        check(not (slot / "decision.json").exists())
        once(inspection, who)
        return ticket["brief"]
    check(name == RECORD and json.loads(inspection.read_bytes()) == who)
    check(set(args) == set(FIELDS))
    validate(args)
    if ticket["brief"]["policy"]["action"] == "repeat_admission":
        args = dict(args)
        args["r01"] = args.pop("scopeFit")
        args["r02"] = args.pop("evidence")
    action = (
        route(ticket["brief"]["policy"], args["assessment"])
        if ticket["role"] == "agent"
        else "advise"
    )
    decision = dict(who, answers=args, route=action)
    check(not (slot / "decision.json").exists())
    once(slot / "decision.json", decision)
    check(
        api(path, {"status": "done", "comment": comment(decision)}, method="PATCH")["status"]
        == "done"
    )
    return {"recorded": True, "route": decision["route"], "humanDecision": False}


def main():
    sys.path.insert(0, str(HERE.parent / "sdv-coordinator"))
    import context

    base = context.dispatch

    def dispatch(message):
        if message["method"] == "tools/list":
            return {
                "tools": [
                    {
                        "name": name,
                        "description": description,
                        "annotations": {"readOnlyHint": name == READ, "destructiveHint": False},
                        "inputSchema": {
                            "type": "object",
                            "properties": props,
                            "required": list(props),
                            "additionalProperties": False,
                        },
                    }
                    for name, description, props in [
                        (READ, "Inspect evidence for this assigned checkpoint only.", {}),
                        (
                            RECORD,
                            "Record a technical assessment in the assigned child task. No approval.",
                            FIELDS,
                        ),
                    ]
                ]
            }
        if message["method"] != "tools/call":
            return base(message)
        try:
            p = message["params"]
            result = serve(context.api, p["name"], p.get("arguments", {}))
            return {"content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}]}
        except (OSError, ValueError, TypeError, KeyError) as exc:
            return {
                "isError": True,
                "content": [
                    {
                        "type": "text",
                        "text": "Decision unavailable. Check assignment, run, evidence and plain English fields. "
                        + type(exc).__name__,
                    }
                ],
            }

    context.dispatch = dispatch
    context.main()


if __name__ == "__main__":
    main()
