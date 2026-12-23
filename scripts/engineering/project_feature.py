# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Expose one registered change route and read-only progress through Paperclip MCP."""

import importlib
import json
import os
import sys
from pathlib import Path
from uuid import UUID

HERE = Path(__file__).resolve().parent
if __name__ == "__main__":
    sys.path[:0] = [str(HERE), str(HERE.parent / "sdv-coordinator")]
change = importlib.import_module("project_change")


STATUS = "feature_progress"


def check(test):
    if not test:
        raise ValueError("Unverified authority, request or trace")


def from_file(name):
    return json.loads((HERE / name).read_bytes())


def execute(context, name, args):
    api = context.api
    cfg = from_file("binding.json")
    profile = change.profiles.registered(cfg)
    check(name in (STATUS, change.TOOL))
    run = api("heartbeat-runs/" + str(UUID(os.environ["PAPERCLIP_RUN_ID"])))
    chat = api("issues/" + cfg["chat"])
    project = api("projects/" + cfg["project"])
    context.authorize(cfg, run, chat, project)
    check(project["leadAgentId"] == cfg["lead"] and project["status"] == "in_progress")
    if name == change.TOOL or "inspectComponent" in args or "analyzeRequest" in args:
        info = json.loads((HERE.parent / "sdv-coordinator/evidence.json").read_bytes())
        change.profiles.check_trace(profile, info["draft"])
    if name == STATUS and "analyzeRequest" in args:
        check(args["analyzeRequest"] is True and set(args) <= {"analyzeRequest", "interpretation"})
        msg = change.source(cfg, chat, project, run, api("issues/" + cfg["chat"] + "/comments"))
        return change.analyze(
            profile, info["draft"], msg, from_file("catalog.json"), args.get("interpretation")
        )
    if name == change.TOOL:
        return change.delegate(
            api,
            cfg,
            info["draft"],
            chat,
            project,
            run,
            args,
            from_file("catalog.json"),
            require_analysis=bool(profile.get("intake")),
        )
    if name == STATUS and set(args) == {"inspectComponent"}:
        owner = change.source(cfg, chat, project, run, api("issues/" + cfg["chat"] + "/comments"))
        change.actionable(owner["body"], profile["name"])
        check(change.scope.offline_request(owner["body"]))
        component = args["inspectComponent"]
        data = change.catalog_component(
            profile, info["draft"], from_file("catalog.json"), component
        )
        return change.profiles.adapter(profile).inspect({component: data}, component)
    if name == STATUS and not args and run["contextSnapshot"].get("chatCompletionUpdates"):
        results = []
        for update in run["contextSnapshot"]["chatCompletionUpdates"]:
            result = change.completion_result(api, cfg, update["id"])
            if result:
                results.append(result)
        if results:
            return dict(completed=results)
    if name == STATUS and not args and not run["contextSnapshot"].get("chatCompletionUpdates"):
        comment = run["contextSnapshot"].get("commentId")
        if comment:
            matching = change.matches(api, cfg, {"id": str(UUID(comment))})
            if not matching:
                return {"status": "No assignment for this message"}
            if len(matching) == 1 and matching[0]["description"].startswith(change.MARKER):
                row = matching[0]
                return dict(
                    **change.reply_metadata(row),
                    task=row["identifier"],
                    url="/SDV/issues/" + row["identifier"],
                    status=row["status"],
                    scope=change.scope_summary(row),
                )
    raise ValueError("No matching registered project request")


def tools(cfg):
    profile = change.profiles.registered(cfg)
    return [
        dict(
            name=STATUS,
            description="Use analyzeRequest=true on the original change. Inspect a component for an anchored fix. With no arguments read the task and verified links.",
            inputSchema=dict(
                type="object",
                properties={
                    "inspectComponent": dict(type="string", enum=list(profile["components"])),
                    **(
                        {
                            "analyzeRequest": dict(type="boolean", const=True),
                            "interpretation": dict(type="string", enum=list(profile["intake"])),
                        }
                        if profile.get("intake")
                        else {}
                    ),
                },
                additionalProperties=False,
            ),
        ),
        change.schema(),
    ]


def main():
    context = importlib.import_module("context")
    original = context.dispatch

    def serve(msg):
        if msg["method"] == "tools/list":
            return {"tools": tools(from_file("binding.json"))}
        if msg["method"] != "tools/call":
            return original(msg)
        try:
            p = msg["params"]
            result = execute(context, p["name"], p.get("arguments", {}))
            return {"content": [{"type": "text", "text": json.dumps(result)}]}
        except (ValueError, TypeError, KeyError, OSError) as exc:
            if isinstance(exc, ValueError) and str(exc).startswith(
                tuple("Invalid " + k + "." for k in (*change.FIELDS, "scope", "project profile"))
            ):
                return {
                    "isError": True,
                    "content": [{"type": "text", "text": str(exc)}],
                }
            return {
                "isError": True,
                "content": [
                    {
                        "type": "text",
                        "text": "Handoff unconfirmed. "
                        "Check the task before retrying. " + type(exc).__name__,
                    }
                ],
            }

    context.dispatch = serve
    context.main()


if __name__ == "__main__":
    main()
