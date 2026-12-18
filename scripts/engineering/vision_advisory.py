#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Read the current delivery plan and pinned Vision evidence in the owner's chat."""

import hashlib
import json
import os
from pathlib import Path
import re
import sys
from uuid import UUID

PLAN = "sdv_delivery_plan"
IMPACT = "vision_impact"
TOOLS = [
    {"name": PLAN, "description": "Read the SDV Lab delivery plan, progress and decision policy.",
     "annotations": {"readOnlyHint": True},
     "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False}},
    {"name": IMPACT,
     "description": "Map an ordinary Vision request to the draft contracts and tested work. "
                    "Omit the requirement to discover candidate IDs first.",
     "annotations": {"readOnlyHint": True},
     "inputSchema": {"type": "object", "additionalProperties": False,
                     "properties": {"requirement": {"type": "string",
                                                    "pattern": "^VP-RQ-0[1-8]$"}}}},
]


def require(condition):
    if not condition:
        raise ValueError("Unverified delivery evidence")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read_document(api, project, issue, key):
    """Only read documents on the configured project task. Never accept a caller URL."""
    require(re.fullmatch(r"SDV-[1-9]\d*", issue) and key in ("delivery-plan", "impact-analysis"))
    task = api("issues/" + issue)
    require(task["projectId"] == project["id"] and task["companyId"] == project["companyId"]
            and task["identifier"] == issue)
    doc = api("issues/" + str(UUID(task["id"])) + "/documents/" + key)
    require(doc["key"] == key and doc["latestRevisionId"] and doc["body"].strip())
    return {"link": f"/SDV/issues/{issue}#document-{key}", "revision": doc["latestRevisionId"],
            "body": doc["body"].strip()}


def traces(draft):
    """Summarize explicit relationships. A shared module can affect several requirements."""
    use_cases = {r["id"]: r["title"] for r in draft["useCases"]}
    designs = {r["id"]: r for r in draft["design"]}
    cases = {r["id"]: r for r in draft["testCases"]}
    rows = {}
    for requirement in draft["requirements"]:
        rid = requirement["id"]
        require(rid not in rows)
        design = [designs[i] for i in requirement["design"]]
        test = cases[requirement["testCase"]]
        rows[rid] = {
            "outcome": requirement["title"], "component": requirement["component"],
            "useCases": {k: use_cases[k] for k in requirement["useCases"]},
            "design": [d["title"] for d in design],
            "test": {"id": test["id"], "name": test["title"]},
            "implementation": [ref for d in design for ref in d["links"]],
            "testSources": test["links"],
        }
    return rows


def serve(ctx, tool, args, folder):
    """The host supplies the run identity. Only the authenticated coordinator has access."""
    require(tool in (PLAN, IMPACT) and isinstance(args, dict))
    require(not args or (tool == IMPACT and set(args) == {"requirement"} and
                         re.fullmatch(r"VP-RQ-0[1-8]", args["requirement"])))
    raw = (folder / "evidence.json").read_bytes()
    info = json.loads(raw)
    binding = info["binding"]
    run = ctx.api("heartbeat-runs/" + str(UUID(os.environ["PAPERCLIP_RUN_ID"])))
    chat = ctx.api("issues/" + str(UUID(run["issueId"])))
    project = ctx.api("projects/" + str(UUID(binding["project"])))
    ctx.authorize(binding, run, chat, project)
    manifest = json.loads((folder / "advisory.json").read_bytes())
    require(digest(raw) == manifest["catalogSha256"] and chat["id"] == manifest["chat"])
    issue = manifest["task"]
    if tool == PLAN:
        return read_document(ctx.api, project, issue, "delivery-plan")
    rows = traces(info["draft"])
    result = {
        "specification": info["draft"]["reviewStatus"],
        "specificationRevision": manifest["spec"],
        "observedAt": manifest["verifiedAt"],
        "repository": manifest["repository"],
        "snapshot": manifest["snapshot"],
        "action": "Advisory only. Refresh Git references and authority before any execution.",
        "plan": f"/SDV/issues/{issue}#document-delivery-plan",
    }
    if not args:
        result["catalog"] = {
            k: {n: v[n] for n in ("outcome", "component", "useCases", "test")}
            for k, v in rows.items()
        }
        return result
    key = args["requirement"]
    result["selected"] = rows[key]
    result["contract"] = ctx.trace(info["draft"], key)["requirement"]["contract"]
    result["sharedDesignCandidates"] = [
        k for k in rows if k != key and set(rows[k]["design"]) & set(rows[key]["design"])
    ]
    if key == manifest["requirement"]:
        doc = read_document(ctx.api, project, issue, "impact-analysis")
        require(doc["revision"] == manifest["revision"] and
                digest(doc["body"].encode()) == manifest["reportSha256"])
        result["comparison"] = doc
    else:
        result["comparison"] = "No new comparison for this requirement. Do not reuse another case."
    return result


def install(ctx, folder):
    """Extend the existing stdio server without changing the existing write tools."""
    previous = ctx.dispatch

    def dispatch(message):
        if message["method"] == "tools/list":
            response = previous(message)
            response["tools"].extend(TOOLS)
            return response
        params = message.get("params") or {}
        if message["method"] != "tools/call" or params.get("name") not in (PLAN, IMPACT):
            return previous(message)
        try:
            result = serve(ctx, params["name"], params.get("arguments", {}), folder)
            return {"content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}]}
        except (OSError, ValueError, LookupError, TypeError):
            return {"isError": True, "content": [{"type": "text", "text":
                    "Delivery evidence could not be verified. Hold the affected decision."}]}

    ctx.dispatch = dispatch


def main():
    folder = Path(__file__).resolve().parent
    sys.path.insert(0, str(folder))
    import context
    import coordinator_delivery

    install(context, folder)
    coordinator_delivery.main()


if __name__ == "__main__":
    main()
