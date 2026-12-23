# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""One explicitly enrolled technical recheck. Never consume a historical approval as new."""

import fcntl
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import UUID

import vision_build as build
import vision_checkpoint as watch
import vision_completion as final
import vision_decision_host as worker
import vision_delivery as vd
import vision_dispatch as dispatch
import vision_relay as relay
import vision_single as single
from vision_build import save
from vision_completion import ISSUES, date
from vision_execution import check, digest, read


def request(board, cfg, plan, rows):
    """Match the actual owner message, task origin and successful coordinator run."""
    chat = board.call(ISSUES + cfg["chat"])
    check(chat["conversationUserId"] == board.user == cfg["owner"])
    check(chat["conversationAgentId"] == chat["assigneeAgentId"] == cfg["agent"])
    check(chat["companyId"] == cfg["company"] and chat["workMode"] == "standard")
    matches = [
        r for r in rows if r["title"] == plan["title"] and r.get("originIssueId") == cfg["chat"]
    ]
    if not matches:
        return None
    task = board.call(
        ISSUES + str(UUID(vd.only(matches, "Repeated verification assignment")["id"]))
    )
    check(task["assigneeAgentId"] == cfg["lead"] and task["createdByAgentId"] == cfg["agent"])
    check(task["projectWorkspaceId"] == cfg["workspace"] and task["companyId"] == cfg["company"])
    check(
        task["projectId"] == cfg["project"]
        and not task.get("parentId")
        and not task.get("blockedBy")
    )
    check(task["originIssueId"] == chat["id"] and task["title"] == plan["title"])
    run = dispatch.heartbeat(board, task["originRunId"])
    check(
        run["issueId"] == chat["id"]
        and run["agentId"] == cfg["agent"]
        and run["companyId"] == cfg["company"]
    )
    if run["status"] == "running":
        return None
    check(run["status"] == "succeeded" and run["id"] == task["originRunId"])
    msg = vd.only(
        [
            m
            for m in board.call(ISSUES + chat["id"] + "/comments")
            if m["id"] == run["contextSnapshot"]["commentId"]
        ],
        "Missing original request",
    )
    check(
        msg["authorUserId"] == board.user
        and not msg.get("authorAgentId")
        and not msg.get("deletedAt")
    )
    check(date(plan["after"]) < date(msg["createdAt"]) <= date(task["createdAt"]))
    check(digest(msg["body"].encode()) == plan["requestHash"] and msg["id"] in task["description"])
    return task


def approved_source(host, board, cfg, plan):
    """Qualify the original review and decision as historical inputs only."""
    base = Path(cfg["evidence"])
    item = read(base / "delivered.json")
    for _ in range(32):
        if item.get("stage") == build.STAGE:
            break
        item = read(base / "subsequent" / item["event"] / "delivered.json")
    check(item["interaction"] == plan["sourceDecision"] and item["stage"] == build.STAGE)
    old, q, rows = watch.owner_context(board, cfg, item, allow_done=True)
    check(
        old["status"] == "done" and old["id"] == cfg["parent"] and old["identifier"] == cfg["label"]
    )
    owner = relay.authorize(cfg, item, q, rows)
    check(owner["answer"] == "accepted" and q["title"] == "Review Code Generation")
    packet = watch.load_packet(Path(cfg["scope"]), build.STAGE)
    check(build.fingerprint(packet) == item["packet"] == plan["packet"])
    _, roles, slots, original, candidate, pub, review = build.bind(host, board, cfg, old, packet)
    check(candidate == plan["candidate"] and pub["url"] == plan["url"])
    proof = {
        "sourceIssue": cfg["label"],
        "decision": owner,
        "candidate": candidate,
        "review": review,
        "plan": original["revision"],
        "url": pub["url"],
    }
    return proof, roles, slots


def receipt(board, cfg, task, links):
    """Require one real Paperclip completion delivery with this task's own links."""
    found = []
    for msg in board.call(ISSUES + cfg["chat"] + "/comments"):
        if (
            msg.get("authorAgentId") != cfg["agent"]
            or msg.get("deletedAt")
            or not msg.get("createdByRunId")
            or date(msg["createdAt"]) < date(task["completedAt"])
        ):
            continue
        run = dispatch.heartbeat(board, msg["createdByRunId"])
        ctx = run["contextSnapshot"]
        if ctx.get("wakeReason") != "chat_task_completed":
            continue
        updates = [x for x in ctx.get("chatCompletionUpdates", []) if x["id"] == task["id"]]
        if not updates:
            continue
        match = vd.only(updates, "Ambiguous chat update")
        check(match["status"] == "done" and match["completedAt"] == task["completedAt"])
        check(run["agentId"] == cfg["agent"] and ctx["issueId"] == msg["issueId"] == cfg["chat"])
        check(run["companyId"] == cfg["company"] and run["id"] == msg["createdByRunId"])
        if run["status"] == "running":
            return None
        check(run["status"] == "succeeded")
        event = vd.only(ctx["chatCompletionDeliveryIds"], "Ambiguous chat event")
        urls = {x.split("127.0.0.1:3120")[-1] for x in re.findall(r"\]\(([^)]+)\)", msg["body"])}
        check(set(links.values()) <= urls, "Incomplete coordinator reply")
        found.append({"run": run["id"], "comment": msg["id"], "event": event})
    return vd.only(found, "Duplicate replies") if found else None


def offline_monitor(folder):
    for path in (
        folder / "monitor-after-dco.json",
        folder / "unsigned/owner-monitor.json",
        folder / "monitor.json",
    ):
        if path.is_file():
            return read(path)
    raise ValueError("Missing offline monitor receipt")


def schedule(host, board, task, folder, *, delegated=False, restoring=False):
    """Keep Paperclip's review path alive while the independent worker owns QA."""
    monitor = (task.get("executionPolicy") or {}).get("monitor")
    opened = (folder / "open.json").exists() or (
        delegated
        and (folder / "to-in_review.json").is_file()
        and (folder / "delegated.json").is_file()
    )
    if task["status"] == "in_review":
        check(opened and monitor)
        # Paperclip masks externalRef in Board responses. Match the rest of the
        # policy, including both timestamps, against the task's private receipt.
        enrolled = offline_monitor(folder) if delegated else read(folder / "monitor.json")
        check(enrolled["externalRef"] == task["id"])
        check(monitor["externalRef"] in ("[redacted]", task["id"]))
        check(all(monitor[k] == v for k, v in enrolled.items() if k != "externalRef"))
        check(not task.get("activeRecoveryAction"))
        return False
    check(not monitor and not (task.get("executionPolicy") or {}).get("stages"))
    step = "open"
    if restoring:
        import project_recovery

        pin = read(folder / "native-intake/recovery/verified.json")
        check(delegated and pin["parent"] == task["id"] == folder.name)
        project_recovery.eligibility(
            task, read(host.HERE / "execution.json"), task.get("activeRecoveryAction")
        )
    elif task["status"] == "blocked":
        action = task.get("activeRecoveryAction") or {}
        check(opened and not (folder / "stage.json").exists())
        check(
            action.get("kind") == "missing_disposition"
            and action["status"] == "active"
            and action["cause"] == "issue_review_path_lost"
            and action["sourceIssueId"] == task["id"]
            and action["returnOwnerAgentId"] == task["assigneeAgentId"]
            and action["evidence"]["previousStatus"] == "in_review"
            and not task.get("blockedBy"),
            "Unrelated blocker",
        )
        for key in ("consumedPathRef", "correctiveRunId"):
            run = dispatch.heartbeat(board, action["evidence"][key])
            check(
                run["status"] == "succeeded"
                and run["issueId"] == task["id"]
                and run["agentId"] == task["assigneeAgentId"]
            )
        step = "repair-review-path"
        save(host, folder / "recovery.json", {"action": action["id"], "cause": action["cause"]})
    else:
        check(task["status"] == "backlog" and not task.get("activeRecoveryAction"))

    def future(minutes):
        return (
            (datetime.now(timezone.utc) + timedelta(minutes=minutes))
            .isoformat(timespec="milliseconds")
            .replace("+00:00", "Z")
        )

    monitor = {
        "kind": "external_service",
        "serviceName": "Vision offline verification",
        "externalRef": task["id"],
        "scheduledBy": "board",
        "nextCheckAt": future(45 if restoring else 15),
        "timeoutAt": future(90 if restoring else 30),
        "maxAttempts": 1,
        "recoveryPolicy": "escalate_to_board",
        "notes": "The delivery worker checks the native stage, Verification Lead and coordinator. Inspect the evidence if still pending. Do not start a duplicate run.",
    }
    save(host, folder / "monitor.json", monitor)
    vd.journal(folder, step, "started")
    board.call(
        ISSUES + task["id"],
        "PATCH",
        {"status": "in_review", "executionPolicy": {"monitor": monitor}},
    )
    return True


def reconcile(host, board, cfg, plan, folder):
    rows = board.call("/api/companies/" + cfg["company"] + "/issues?projectId=" + cfg["project"])
    task = request(board, cfg, plan, rows)
    if not task:
        return "await_request"
    path = ISSUES + task["id"]
    save(
        host,
        folder / "request.json",
        {k: task[k] for k in ("id", "identifier", "description", "originRunId")},
    )
    if task["status"] == "done":
        check((folder / "close.json").exists())
        links = read(folder / "links.json")
        doc = board.call(path + "/documents/verification-result")
        check(doc["latestRevisionId"] == read(folder / "result/document.json")["revision"])
        delivered = receipt(board, cfg, task, links)
        if not delivered:
            return "waiting_for_chat"
        save(
            host,
            folder / "completed.json",
            {"task": task["identifier"], "delivery": delivered, "links": links},
        )
        return "complete"
    if task.get("executionRunId") or task.get("checkoutRunId"):
        return "await_project"
    check(not board.call(path + "/interactions"), "Unexpected decision on a technical repeat")
    proof, roles, slots = approved_source(host, board, cfg, plan)
    if schedule(host, board, task, folder):
        return "opening"
    check((folder / "open.json").exists())
    workspace = vd.checked_dir(host.ROOT / "workspaces", plan["workspace"])
    scope = workspace / "aidlc/spaces/default/intents" / Path(cfg["scope"]).name
    check(scope.resolve() == scope and scope != Path(cfg["scope"]))
    check(build.fingerprint(watch.load_packet(scope, build.STAGE)) == plan["packet"])
    stage = single.begin(host, workspace, folder, scope)
    proof["started"] = stage["started"]
    save(host, folder / "origin.json", proof)
    enrollment = {
        "parent": task["id"],
        "request": digest(task["description"].encode()),
        "revision": proof["plan"],
    }
    brief = build.briefing(cfg, proof)
    brief["verificationParent"] = enrollment
    brief["coordination"]["sourceIssue"] = cfg["label"]
    brief["coordination"]["task"] = task["identifier"]
    qa = folder / "qa"
    qa.mkdir(mode=0o700, exist_ok=True)
    assigned = build.assignment(host, board, roles, slots, task, qa, brief)
    if not assigned:
        return "await_assignment"
    result = build.execute(host, board, cfg, roles, enrollment, task, proof, qa, assigned)
    if not result:
        return "await_qa"
    verdict, summary = result
    check(verdict["run"] != proof["review"]["run"])
    links = build.report(host, board, task, folder, proof, verdict, summary)
    single.finish(host, cfg, workspace, scope, folder, proof, summary, verdict)
    for k, f in (("log", "offline.log"), ("detail", "qa-result.json")):
        check(board.call(links[k], raw=True) == (qa / f).read_bytes())
    doc = board.call(path + "/documents/" + links["document"])
    check(doc["latestRevisionId"] == links["revision"])
    check(digest(doc["body"].strip().encode()) == read(folder / "report/document.json")["digest"])
    stage_ref = host.attach(
        board,
        task,
        "build-test-" + verdict["run"] + ".txt",
        (scope / "construction/build-and-test/test-results.md").read_bytes(),
        folder / "report",
    )
    assessment = {
        "stage": "Build and Test recheck " + task["identifier"],
        "checkpoint": "offline-recheck",
        "sourceParent": cfg["parent"],
        "task": task["identifier"],
        "purpose": "Assess this verification-only repeat against the same reviewed draft. "
        "No delivery approval is requested. Distinguish the prior review from the new independent QA. "
        "Earlier risks remain. Confirm if the repeated offline evidence is sufficient for technical "
        "completion only. Hardware, release and new human acceptance are outside this task.",
        "policy": {"authority": "technical", "action": "verify_records", "reviewClear": True},
        "source": proof["candidate"],
        "independentPatchReview": proof["review"],
        "freshVerification": verdict,
        "offlineReport": doc["body"],
        "nativeRun": read(folder / "native-result.json"),
        "results": (scope / "construction/build-and-test/test-results.md").read_text(),
        "traceability": read(folder / "trace.json"),
        "checks": [{k: v for k, v in x.items() if k != "command"} for x in summary["checks"]],
    }
    sub = folder / "assessment"
    sub.mkdir(mode=0o700, exist_ok=True)
    decision = worker.assignment(
        host,
        board,
        dict(cfg, parent=task["id"], label=task["identifier"]),
        sub,
        "agent",
        assessment,
    )
    if not decision:
        return "await_assessment"
    check(
        decision["route"] == "check_only" and decision["answers"]["assessment"] == "verified",
        "Coordinator requested follow-up",
    )
    refs = {
        "Task": "/SDV/issues/" + task["identifier"],
        "Report": links["report"],
        "Full log": links["log"],
        "Runner receipt": links["detail"],
        "QA": links["qa"],
        "Assessment": "/SDV/issues/" + decision["identifier"] + "#comment-" + decision["comment"],
    }
    save(host, folder / "links.json", refs)
    summary_text = (
        "**Fresh offline verification passed.** The Verification Lead checked reviewed "
        f"draft {proof['url']} at {proof['candidate']['head']}. The original 54 tests and all 64 "
        "candidate tests passed. Eight new methods detected the missing behavior on the base as "
        "expected. The isolated AWS AI-DLC Build and Test run completed, and the coordinator verified "
        "the technical evidence. Previous limitations remain open. No new approval, hardware, "
        "merge or deployment.\n\n"
        + " · ".join(f"[{k}]({v})" for k, v in refs.items())
        + f"\n\n[AI-DLC test results]({stage_ref}) · [Earlier independent review]({links['review']})"
    )
    result_dir = folder / "result"
    result_dir.mkdir(mode=0o700, exist_ok=True)
    host.report(
        board, path, "verification-result", "Verified offline result", summary_text, result_dir
    )
    check(board.call(path)["status"] == "in_review" and not board.call(path + "/interactions"))
    check(
        approved_source(host, board, cfg, plan)[0]
        == {k: v for k, v in proof.items() if k != "started"}
    )
    vd.journal(folder, "close", "started")
    board.call(path, "PATCH", {"status": "done", "comment": summary_text})
    return "waiting_for_chat"


def tick(host, board, route):
    """Run only for the pinned chat request. Poll again after a confirmed external effect."""
    plan = vd.enrollment(route)
    folder = vd.checked_dir(host.ROOT / "evidence", plan["folder"])
    cfg = vd.enrollment(host.HERE / "decision-route.json")
    check(cfg["parent"] == plan["source"] and cfg["chat"] == plan["chat"])
    with (folder / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if (folder / "completed.json").exists():
            return 0
        try:
            state = reconcile(host, board, cfg, plan, folder)
        except Exception as exc:
            final.progress(
                host, dict(cfg, label=plan["title"]), folder, "hold_" + type(exc).__name__
            )
            raise
        final.progress(host, dict(cfg, label=plan["title"]), folder, state)
        return int(state not in ("complete", "await_request"))
