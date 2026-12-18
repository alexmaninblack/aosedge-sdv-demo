# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Complete an enrolled Vision feature using the native, task-originated chat delivery."""

import fcntl
import re
import subprocess
from datetime import datetime
from pathlib import Path
from uuid import UUID

import vision_checkpoint as watch
import vision_delivery as vd
import vision_dispatch as dispatch
import vision_relay as relay
from vision_decisions import fingerprint
from vision_execution import check, digest, read

STAGE = "build-and-test"
ISSUES = "/api/issues/"
date = datetime.fromisoformat


def field(record, label):
    values = re.findall(r"^\*\*" + re.escape(label) + r"\*\*: (.+)$", record, re.MULTILINE)
    return vd.only(values, "Missing or ambiguous native " + label)


def checkpoint(scope, stage=STAGE, following="none"):
    """Read the last native question for this transition and all later events."""
    audit = vd.only((scope / "audit").glob("*.md"), "Ambiguous intent audit")
    check(audit.resolve() == audit)
    records = [r for r in audit.read_text().split("\n---\n") if "**Event**: " in r]
    index = max(
        i
        for i, r in enumerate(records)
        if field(r, "Event") == "STAGE_AWAITING_APPROVAL" and field(r, "Stage") == stage
    )
    gate = records[index]
    check(
        field(gate, "Next Stage") == following
        and field(gate, "Open Decisions") == "0"
        and field(gate, "Question Type") == "gate"
        and "=failed" not in gate,
        "Unexpected native approval boundary",
    )
    question = field(gate, "Question Id")
    check(re.fullmatch(r"[a-f0-9]{8,64}", question))
    return {
        "question": question,
        "session": str(UUID(field(gate, "Question Chat"))),
        "opened": field(gate, "Timestamp"),
        "digest": digest(gate.strip().encode()),
    }, records[index + 1 :]


def pin_question(scope, stage=STAGE, following="none"):
    """Freeze the native question when offering the corresponding decision."""
    pin, after = checkpoint(scope, stage, following)
    check(watch.pending(scope) == stage and not after, "Question is no longer new")
    return pin


def native(scope, last, owner, head, task):
    """Correlate question → human turn → native message → ordered completion events."""
    pin, after = checkpoint(scope)
    check((scope.parent / "active-intent").read_text().strip() == scope.name)
    check(last.get("native", pin) == pin, "Native question changed")
    check(date(pin["opened"]) <= date(owner["time"]))
    state = (scope / "aidlc-state.md").read_text().splitlines()
    events = [field(r, "Event") for r in after]
    if f"- [?] {STAGE} — EXECUTE" in state and not after:
        check(last.get("native") == pin, "Cannot relay an unpinned question")
        return "waiting"
    check(
        "- **Status**: Completed" in state
        and "- **Next Action**: Workflow complete" in state
        and f"- [x] {STAGE} — EXECUTE" in state
        and watch.pending(scope) is None,
        "Reconcile the unfinished native attempt",
    )
    sequence = [
        "HUMAN_TURN",
        "GATE_APPROVED",
        "STAGE_COMPLETED",
        "PHASE_VERIFIED",
        "WORKFLOW_COMPLETED",
    ]
    check(
        [e for e in events if e not in ("SESSION_RESUMED", "PHASE_COMPLETED")] == sequence,
        "Incomplete or repeated final transition",
    )
    turn, approval, stage, phase, done = [after[events.index(e)] for e in sequence]
    check(
        field(turn, "Session") == pin["session"]
        and field(turn, "Open Questions") == pin["question"]
    )
    check(field(turn, "Message Id") == field(approval, "Message Id"))
    check(field(approval, "Stage") == field(stage, "Stage") == STAGE)
    check(field(approval, "User Input") == "Approve" and owner["answer"] == "accepted")
    check(field(phase, "Phase boundary") == "construction → end")
    reply = field(approval, "Person Reply")
    check(
        all(
            v in reply
            for v in (
                owner["interaction"],
                owner["target"]["revisionId"],
                owner["time"],
                head,
                scope.name,
            )
        )
    )
    times = [date(owner["time"])] + [
        date(field(r, "Timestamp")) for r in (turn, approval, stage, phase, done)
    ]
    check(times == sorted(times), "Out-of-order completion")
    if task["status"] == "done":
        check(date(task["completedAt"]) >= times[-1], "Premature task completion")
    return "complete"


def specialist(board, cfg, roles, slots, role, folder, candidate):
    verdict = read(folder / "verdict.json")
    uid = str(UUID(verdict["task"]))
    task = board.call(ISSUES + uid)
    slot = slots / uid
    ticket = read(slot / "input.json")
    check(slot.resolve() == slot and ticket["task"] == task["id"] == uid)
    check(ticket["role"] == role and ticket["parent"] == task["parentId"] == cfg["parent"])
    check(ticket["kind"] == "perception-recovery")
    check(task["assigneeAgentId"] == roles[role] and task["projectId"] == cfg["project"])
    check(
        task["companyId"] == cfg["company"] and task["projectWorkspaceId"] == cfg["roleWorkspace"]
    )
    check(ticket["briefing"]["candidate"] == candidate, "Different specialist candidate")
    if role == "reviewer":
        reviewed = ticket["briefing"]["summary"]
        check(reviewed["passed"] is True and reviewed["candidate"] == candidate)
    key = dispatch.fingerprint(ticket["briefing"])
    check(ticket["key"] == key)
    check(
        dispatch.decision(board, roles, role, task, slot, key, folder) == verdict,
        "Unverified specialist decision",
    )
    return verdict


def context(host, cfg):
    """Use one private role binding for verification and completion."""
    root = Path(cfg["relayRoot"]).parent
    check(root.resolve() == root and root.is_relative_to(host.ROOT / "evidence"))
    roles = vd.enrollment(host.HERE / "execution.json")
    for key in (
        "company",
        "agent",
        "lead",
        "reviewer",
        "roleWorkspace",
        "project",
        "owner",
        "base",
        "chat",
    ):
        check(roles[key] == cfg[key])
    check(len({roles[k] for k in ("qa", "reviewer", "engineer", "lead", "agent")}) == 5)
    return root, roles, host.ROOT / "paperclip/agent-tools/vision-execution/slots"


def publication(host, cfg, implementation, candidate):
    """Check the publication receipt against the checkout and live draft PR."""
    head, tree = candidate["head"], candidate["tree"]
    check(all(re.fullmatch(r"[a-f0-9]{40}", s) for s in (head, tree, cfg["base"])))
    check(candidate["base"] == cfg["base"])
    pub = read(implementation / ("publication-" + head[:12]) / "published.json")
    prefix = "https://github.com/" + vd.REPO + "/pull/"
    number = int(pub["url"].removeprefix(prefix))
    check(pub["url"] == prefix + str(number) and pub["draft"] is True)
    check(pub["head"] == head and pub["tree"] == tree and pub["base"] == cfg["base"])
    checkout = Path(cfg["checkout"])
    check(checkout.resolve() == checkout and checkout.is_relative_to(host.ROOT / "workspaces"))
    vd.verify_git(
        checkout, {"sha": head, "tree": tree}, {"pullRequest": number, "base": cfg["base"]}
    )
    return pub


def checked_links(host, board, cfg, packet):
    """Bind the final packet to the actual draft, both specialist runs and downloads."""
    root, roles, slots = context(host, cfg)
    qa = root / "build-and-test/qa"
    report = root / "build-and-test/report"
    implementation = root / "implementation"
    result = read(qa / "qa-result.json")
    summary = result["summary"]
    candidate = summary["candidate"]
    head, tree = candidate["head"], candidate["tree"]
    check(summary["passed"] is True)
    check(digest((qa / "offline.log").read_bytes()) == summary["logSha256"])
    check(
        summary["checks"]
        and all(
            row["exit"] == (1 if row["expectedFailure"] is True else 0)
            and (not row["expectedFailure"] or row["checkout"] == "base")
            for row in summary["checks"]
        ),
        "Unexpected QA failure",
    )
    proofs = {
        digest((qa / name).read_bytes())
        for name in ("offline.log", "qa-result.json", "verdict.json")
    }
    results = packet["artifacts"]["test-results.md"]
    check(all(v in results for v in (*proofs, head, tree, cfg["base"])), "Unbound QA files")
    pub = publication(host, cfg, implementation, candidate)
    verify = specialist(board, cfg, roles, slots, "qa", qa, candidate)
    review = specialist(
        board, cfg, roles, slots, "reviewer", implementation / ("review-" + head[:12]), candidate
    )
    check(verify["run"] in results and verify["task"] in results)
    check(verify["run"] != review["run"])
    ref = read(report / "links.json")
    meta = read(report / "document.json")
    check(re.fullmatch(r"[a-z0-9-]+", ref["document"]))
    doc = board.call(ISSUES + cfg["parent"] + "/documents/" + ref["document"])
    check(
        doc["id"] == meta["document"]
        and doc["latestRevisionId"] == meta["revision"] == ref["revision"]
    )
    check(digest(doc["body"].strip().encode()) == meta["digest"])
    check(ref["report"] == "/SDV/issues/" + cfg["label"] + "#document-" + ref["document"])
    for key, agent in (("qa", verify), ("review", review)):
        check(ref[key] == "/SDV/issues/" + agent["identifier"] + "#comment-" + agent["comment"])
    for key, name in (("detail", "qa-result.json"), ("log", "offline.log")):
        check(re.fullmatch("/api/attachments/" + vd.UUID + "/content", ref[key]))
        check(board.call(ref[key], raw=True) == (qa / name).read_bytes(), "Attachment changed")
    check(
        all(
            s in doc["body"]
            for s in (head, tree, pub["url"], ref["log"], ref["detail"], ref["review"], ref["qa"])
        )
    )
    return head, {
        "Draft PR": pub["url"],
        "Report": ref["report"],
        "Full log": ref["log"],
        "Runner receipt": ref["detail"],
        "Independent review": ref["review"],
    }


def delivery(board, cfg, task, owner, links):
    """Match the automatic reply to its task, decision and run. Never send a chat message."""
    replies = board.call(ISSUES + cfg["chat"] + "/comments")
    found = []
    for msg in replies:
        if (
            msg.get("authorAgentId") != cfg["agent"]
            or msg.get("deletedAt")
            or date(msg["createdAt"]) < date(task["completedAt"])
        ):
            continue
        if not msg.get("createdByRunId"):
            continue
        run = dispatch.heartbeat(board, msg["createdByRunId"])
        ctx = run["contextSnapshot"]
        if ctx.get("wakeReason") != "chat_task_completed":
            continue
        updates = [s for s in ctx["chatCompletionUpdates"] if s["id"] == task["id"]]
        if not updates:
            continue
        update = vd.only(updates, "Duplicate task completion")
        event = str(UUID(vd.only(ctx["chatCompletionDeliveryIds"], "Ambiguous delivery")))
        check(msg["issueId"] == ctx["issueId"] == cfg["chat"])
        check(run["agentId"] == cfg["agent"] and run["id"] == msg["createdByRunId"])
        check(run["companyId"] == cfg["company"] and run["status"] in ("running", "succeeded"))
        check(update["status"] == "done" and update["completedAt"] == task["completedAt"])
        decision = vd.only(
            (
                d
                for d in update["recordedOutputDecisions"]
                if d["interactionId"] == owner["interaction"]
            ),
            "Wrong chat decision",
        )
        check(decision["outcome"] == "approve")
        check(decision["target"]["revisionId"] == owner["target"]["revisionId"])
        check(decision["target"]["key"] == owner["target"]["key"])
        if run["status"] == "running":
            return None
        check(
            set(links.values()) <= set(re.findall(r"\]\(([^)]+)\)", msg["body"])),
            "Incomplete coordinator response",
        )
        found.append({"event": event, "run": run["id"], "comment": msg["id"]})
    return vd.only(found, "Duplicate coordinator replies") if found else None


def resume(host, cfg, folder, pin, owner, head):
    """Relay exactly one verified human answer in the session holding the question."""
    aws, cmd, env = relay.native_command(host, cfg, folder)
    cmd[-1:] = ["resume", pin["session"], "-"]
    message = (
        "$aidlc\nApprove\n\n"
        f"Relay only the recorded owner decision for the held Build and Test question "
        f"{pin['question']} of intent {Path(cfg['scope']).name}. "
        f"Paperclip interaction {owner['interaction']} at {owner['time']} on revision "
        f"{owner['target']['revisionId']} for candidate {head}. "
        "Apply once through the native engine and verify completion. Stop at any mismatch "
        "or further question. Keep open findings. No edits to code, policies, hooks or "
        "audit. No Git, network, tests, hardware, deployment or other actions. Use English."
    )
    with (folder / "native.jsonl").open("xb") as log:
        subprocess.run(
            cmd,
            input=message.encode(),
            cwd=aws,
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
            timeout=600,
            check=True,
        )


def advance(host, board, cfg, last, folder):
    """Advance by at most one external effect. Reconcile from evidence after every restart."""
    scope = Path(cfg["scope"])
    current = watch.owner_context(board, cfg, last, allow_done=True)
    if current is None:
        return "await_owner"
    task, question, rows = current
    owner = relay.authorize(cfg, last, question, rows)
    check(task["id"] == cfg["parent"] and task["identifier"] == cfg["label"])
    check(task["originIssueId"] == cfg["chat"] and task["createdByAgentId"] == cfg["agent"])
    check(question["title"] == "Review Build and Test")
    check(owner["stage"] == STAGE and owner["label"] in ("Approve stage", "Request changes"))
    if owner["answer"] == "rejected":
        return "request_revision"
    check(task["status"] in ("in_review", "done") and not task.get("blockedBy"))
    # Historical completions may be verified, but never start a write from an unpinned gate.
    check(task["status"] == "done" or last.get("native"), "No enrolled native question")
    check(not task.get("checkoutRunId") and not task.get("executionRunId"), "Parent busy")
    chat = board.call(ISSUES + cfg["chat"])
    check(chat["companyId"] == cfg["company"] and chat["conversationUserId"] == board.user)
    check(chat["conversationAgentId"] == cfg["agent"])
    packet = watch.load_packet(scope, STAGE)
    check(not packet["missing"] and fingerprint(packet) == last["packet"], "Stage content changed")
    head, links = checked_links(host, board, cfg, packet)
    links["Approval"] = "/SDV/issues/" + cfg["label"] + "#interaction-" + owner["interaction"]
    phase = native(scope, last, owner, head, task)
    step = vd.next_step(task["status"], owner["answer"], phase, False)
    proof = {"decision": owner, "packet": last["packet"], "head": head, "links": links}
    intent = folder / "intent.json"
    if intent.exists():
        check(read(intent) == proof, "Attempt evidence changed")
    if step == "return_result":
        reply = delivery(board, cfg, task, owner, links)
        if not reply:
            return "waiting_for_chat"
        host.write(folder / "completed.json", dict(proof, delivery=reply))
        return "complete"

    # Existing manual transfers also leave a claim in the parent directory.
    name = "claim" if step == "relay" else "close"
    if (folder / (name + ".json")).exists() or (
        step == "relay" and (folder.parent / "claim.json").exists()
    ):
        return "hold_unknown_" + step
    fresh, decision, interactions = watch.owner_context(board, cfg, last)
    check(relay.authorize(cfg, last, decision, interactions) == owner)
    for key in (
        "id",
        "status",
        "updatedAt",
        "originIssueId",
        "createdByAgentId",
        "checkoutRunId",
        "executionRunId",
        "blockedBy",
    ):
        check(fresh.get(key) == task.get(key), "Task changed during finalization")
    check(watch.previous_receipt(Path(cfg["evidence"])) == last)
    check(
        watch.load_packet(scope, STAGE) == packet
        and native(scope, last, owner, head, fresh) == phase
    )
    if not intent.exists():
        host.write(intent, proof)
    vd.journal(folder, name, "started")
    if step == "relay":
        resume(host, cfg, folder, last["native"], owner, head)
        return "reconcile_relay"
    check(step == "close")
    refs = " · ".join(f"[{title}]({url})" for title, url in links.items())
    board.call(
        ISSUES + task["id"],
        "PATCH",
        {
            "status": "done",
            "comment": f"Offline Build and Test accepted for {head}. AI-DLC completed. "
            f"{refs}\n\nPreserve earlier findings. No merge or deployment.",
        },
    )
    return "reconcile_close"


def tick(host, board, cfg, last):
    """Run only for the explicitly enrolled final gate, under a per-decision lock."""
    check(cfg.get("finalizeBuildAndTest") is True and last["stage"] == STAGE)
    root = Path(cfg["relayRoot"])
    folder = root / str(UUID(last["interaction"])) / "completion"
    check(folder.resolve() == folder and folder.is_relative_to(host.ROOT / "evidence"))
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (folder / "worker.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        receipt = folder / "completed.json"
        if receipt.exists():
            saved = read(receipt)
            check(
                saved["decision"]["target"] == last["target"]
                and saved["packet"] == last["packet"]
                and saved["decision"]["interaction"] == last["interaction"]
                and saved["decision"]["answer"] == "accepted"
                and all(saved["delivery"][key] for key in ("run", "event", "comment"))
            )
            progress(host, cfg, folder, "complete")
            return 0
        try:
            state = advance(host, board, cfg, last, folder)
        except (ValueError, KeyError, TypeError, vd.Hold):
            progress(host, cfg, folder, "hold_evidence")
            raise
        progress(host, cfg, folder, state)
        if state == "request_revision":
            return watch.observe(host, board, cfg, Path(cfg["evidence"]))
        return int(state in ("reconcile_relay", "reconcile_close", "waiting_for_chat"))


def progress(host, cfg, folder, state):
    """Keep ambiguous outcomes visible without logging decisions or personal data."""
    path = folder / "progress.json"
    if not path.exists() or read(path)["state"] != state:
        host.write(path, {"state": state, "time": host.now()})
        host.audit(cfg["label"], state)
