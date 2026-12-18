# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Handoff from the accepted Perception code gate to fresh QA and a new test gate."""

import fcntl
import re
import subprocess
from pathlib import Path
from uuid import UUID

import vision_checkpoint as watch
import vision_completion as final
import vision_delivery as vd
import vision_dispatch as dispatch
import vision_execution as ec
import vision_recovery as suite
import vision_relay as relay
from vision_completion import ISSUES, date, field
from vision_decisions import fingerprint
from vision_execution import check, digest, read

STAGE = "code-generation"
BUILD = final.STAGE


def native(scope, pin, owner, candidate):
    """Distinguish a held question, its verified transition and the next decision."""
    actual, after = final.checkpoint(scope, STAGE, BUILD)
    check(actual == pin and date(pin["opened"]) <= date(owner["time"]))
    check((scope.parent / "active-intent").read_text().strip() == scope.name)
    pending = watch.pending(scope)
    if not after:
        check(pending == STAGE)
        return "waiting", None
    events = [(field(r, "Event"), r) for r in after]
    for event, record in events:
        if event in ("SESSION_RESUMED", "HUMAN_TURN"):
            check(field(record, "Session") == pin["session"])
    filtered = [(k, r) for k, r in events if k != "SESSION_RESUMED"]
    check(
        [k for k, _ in filtered[:4]]
        == ["HUMAN_TURN", "GATE_APPROVED", "STAGE_COMPLETED", "STAGE_STARTED"],
        "Incomplete native handoff",
    )
    turn, approval, completed, started = [r for _, r in filtered[:4]]
    check(field(turn, "Open Questions") == pin["question"])
    check(field(turn, "Message Id") == field(approval, "Message Id"))
    check(field(approval, "Stage") == field(completed, "Stage") == STAGE)
    check(field(started, "Stage") == BUILD and field(approval, "User Input") == "Approve")
    reply = field(approval, "Person Reply")
    check(
        all(
            value in reply
            for value in (
                owner["interaction"],
                owner["time"],
                owner["target"]["revisionId"],
                candidate["head"],
                candidate["tree"],
                candidate["base"],
            )
        ),
        "Unbound native approval",
    )
    times = [date(owner["time"])] + [date(field(r, "Timestamp")) for _, r in filtered[:4]]
    check(times == sorted(times))
    state = (scope / "aidlc-state.md").read_text().splitlines()
    check(f"- [x] {STAGE} — EXECUTE" in state and f"- **Current Stage**: {BUILD}" in state)
    gates = [k for k, _ in filtered[4:] if k.startswith(("STAGE_", "GATE_", "WORKFLOW_"))]
    check(pending in (None, BUILD) and gates == (["STAGE_AWAITING_APPROVAL"] if pending else []))
    if pending:
        question = final.pin_question(scope)
        check(question["session"] == pin["session"])
    return ("ready" if pending else "active"), field(started, "Timestamp")


def bind(host, board, cfg, task, packet):
    """Resolve the approved patch and the independent review from private evidence."""
    root, roles, slots = final.context(host, cfg)
    check(roles["python"] == cfg["python"] and roles["workspace"] == cfg["workspace"])
    enrollment = vd.enrollment(slots.parent / "recovery.json")
    check(
        enrollment["parent"] == task["id"]
        and enrollment["request"] == digest(task["description"].encode())
    )
    code = packet["artifacts"]["code-summary.md"]
    head = vd.only(
        re.findall(r"^- Commit: \x60([a-f0-9]{40})\x60\.$", code, re.MULTILINE),
        "Expected one commit",
    )
    checkout = Path(cfg["checkout"])
    check(checkout.resolve() == checkout and checkout.is_relative_to(host.ROOT / "workspaces"))
    candidate = suite.identify(checkout, cfg["base"], head)
    impl = root / "implementation"
    pub = final.publication(host, cfg, impl, candidate)
    review = final.specialist(
        board, cfg, roles, slots, "reviewer", impl / ("review-" + head[:12]), candidate
    )
    check(
        read(slots / review["task"] / "input.json")["briefing"]["approvedPlan"]
        == enrollment["revision"]
    )
    check(candidate["patchSha256"] in code)
    for artifact in (code, packet["artifacts"]["stage-evidence.md"]):
        check(
            all(
                x in artifact
                for x in (
                    head,
                    candidate["tree"],
                    candidate["base"],
                    pub["url"],
                    review["identifier"],
                )
            )
        )
    probe = Path(cfg["files"]["probe"]["path"])
    check(probe.resolve() == probe and probe.is_relative_to(host.ROOT / "evidence"))
    check(digest(probe.read_bytes()) == cfg["files"]["probe"]["digest"])
    return root / BUILD, roles, slots, enrollment, candidate, pub, review


def save(host, path, record):
    if not path.exists():
        host.write(path, record)
    check(not path.is_symlink() and read(path) == record, "Changed handoff receipt")


def briefing(cfg, proof):
    return {
        "approvedPlan": proof["plan"],
        "candidate": proof["candidate"],
        "coordination": {
            "decision": proof["decision"]["interaction"],
            "stage": BUILD,
            "revision": proof["decision"]["target"]["revisionId"],
            "started": proof["started"],
        },
        "purpose": "Verify the accepted Perception recovery patch in fresh detached clones. "
        "Check both publication paths, recovery order, admission, payload integrity and "
        "the expected baseline failure. Require independent offline execution on this run. "
        "No prior report substitutes for a new run. No product edits or deployment.",
        "approvalDigest": proof["decision"]["documentDigest"],
        "pullRequest": proof["url"],
        "reviewTask": proof["review"]["identifier"],
        "admissionProbeSha256": cfg["files"]["probe"]["digest"],
    }


def assignment(host, board, roles, slots, parent, qa, brief):
    """Recover a lost create/wake reply by the full assignment, never by title."""
    key = dispatch.fingerprint(brief)
    body = {
        "projectId": roles["project"],
        "parentId": parent["id"],
        "projectWorkspaceId": roles["roleWorkspace"],
        "assigneeAgentId": roles["qa"],
        "title": ec.FEATURE_JOBS["qa"],
        "description": ec.feature_detail("qa", parent, key),
    }
    path = "/api/companies/" + roles["company"] + "/issues"
    rows = board.call(path + "?projectId=" + roles["project"])
    matches = [
        r
        for r in rows
        if r.get("parentId") == parent["id"]
        and (
            key in (r.get("description") or "")
            or (
                r.get("assigneeAgentId") == roles["qa"]
                and r["status"] in ("todo", "in_progress", "backlog", "in_review")
            )
        )
    ]
    if not matches:
        check(not (qa / "child.json").exists(), "QA assignment missing")
        vd.journal(qa, "create", "started")
        board.call(
            path,
            "POST",
            dict(
                body,
                status="backlog",
                allowDuplicate=True,
                idempotencyKey="perception-build-" + key,
            ),
        )
        return None
    check((qa / "create.json").is_file(), "Unclaimed QA assignment")
    uid = str(UUID(vd.only(matches, "Ambiguous QA assignment")["id"]))
    task = board.call(ISSUES + uid)
    check(
        task["id"] == uid
        and task["companyId"] == roles["company"]
        and all(task[k] == v for k, v in body.items())
    )
    check(date(task["createdAt"]) >= date(brief["coordination"]["started"]))
    save(host, qa / "child.json", {"task": uid, "key": key, "label": task["identifier"]})
    slot = slots / uid
    check(slot.resolve() == slot)
    slot.mkdir(mode=0o700, exist_ok=True)
    ticket = {
        "task": uid,
        "parent": parent["id"],
        "role": "qa",
        "kind": "perception-recovery",
        "key": key,
        "briefing": brief,
    }
    check((slot / "input.json").exists() or task["status"] == "backlog")
    save(host, slot / "input.json", ticket)
    if "verificationParent" in brief:
        save(host, slot / "verification-parent.json", brief["verificationParent"])
    if task["status"] == "backlog":
        vd.journal(qa, "wake", "started")
        board.call(ISSUES + uid, "PATCH", {"status": "todo"})
        return None
    check((qa / "wake.json").exists() and task["status"] in ("todo", "in_progress", "done"))
    return task, slot, ticket


def validate(summary, proof, qa, probe_hash):
    """Only the new tests overlaid on the original code may fail."""
    check(summary["passed"] is True and summary["candidate"] == proof["candidate"])
    check(date(proof["started"]) <= date(summary["started"]) <= date(summary["finished"]))
    check(summary["admissionProbeSha256"] == probe_hash)
    check(digest((qa / "offline.log").read_bytes()) == summary["logSha256"])
    checks = summary["checks"]
    rows = {r["check"]: r for r in checks}
    check(tuple(r["check"] for r in checks) == suite.CHECKS, "Incomplete or reordered test run")
    contrast = "base behavior with new tests"
    for name, row in rows.items():
        check(row["checkout"] == ("base" if name.startswith("base ") else "head"))
        check(row["expectedFailure"] is (name == contrast) and row["exit"] == int(name == contrast))
    check(len(set(rows[contrast]["observedFailures"])) == 8 and rows[contrast]["tests"] == 10)
    check(rows["candidate source"]["tests"] == 64 and rows["base source"]["tests"] == 54)
    check(rows["candidate admission"]["cases"] == rows["base admission"]["cases"] == 10)
    check(all(rows[f"candidate recovery {i}"]["tests"] == 10 for i in range(1, 4)))
    check(summary["order"]["checks"] == 32 and summary["overlap"]["repeats"] == 10)


def execute(host, board, cfg, roles, enrollment, parent, proof, qa, assigned):
    """Run only for the live QA agent. Recover a committed result without a second run."""
    task, slot, ticket = assigned
    if not (slot / "request.json").exists():
        check(task["status"] != "done")
        return None
    request = read(slot / "request.json")
    key = ticket["key"]
    check(
        request
        == read(slot / "inspected.json")
        == {
            "task": task["id"],
            "agent": roles["qa"],
            "run": str(UUID(request["run"])),
            "role": "qa",
            "key": key,
        }
    )
    run = dispatch.heartbeat(board, request["run"])
    check(run["id"] == request["run"] and date(run["startedAt"]) >= date(task["createdAt"]))
    result = qa / "qa-result.json"
    shared = slot / "result.json"
    probe = cfg["files"]["probe"]
    if not result.exists():
        project = board.call("/api/projects/" + roles["project"])
        check(ec.feature_context(roles, project, parent, task, run, ticket, enrollment) == "qa")
        check(not shared.exists() and not (qa / "offline.log").exists())
        vd.journal(qa, "dispatch", "started")
        try:
            summary = suite.run_suite(
                Path(cfg["checkout"]),
                proof["candidate"],
                Path(probe["path"]),
                probe["digest"],
                roles["python"],
                qa,
            )
            validate(summary, proof, qa, probe["digest"])
            check(date(run["startedAt"]) <= date(summary["started"]))
        except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError) as error:
            summary = {
                "passed": False,
                "error": type(error).__name__,
                "scope": "Offline verification did not pass. Preserve the log and request review.",
            }
        save(host, result, {"dispatch": request, "summary": summary})
    delivery = read(result)
    check((qa / "dispatch.json").exists() and delivery["dispatch"] == request)
    summary = delivery["summary"]
    if summary["passed"] is True:
        validate(summary, proof, qa, probe["digest"])
        check(date(run["startedAt"]) <= date(summary["started"]))
    if not shared.exists():
        # A stopped or replaced QA run must never inherit a private result.
        fresh = dispatch.heartbeat(board, request["run"])
        check(fresh["id"] == request["run"] and fresh["startedAt"] == run["startedAt"])
        check(read(slot / "request.json") == read(slot / "inspected.json") == request)
        check(
            ec.feature_context(
                roles,
                board.call("/api/projects/" + roles["project"]),
                board.call(ISSUES + parent["id"]),
                board.call(ISSUES + task["id"]),
                fresh,
                read(slot / "input.json"),
                enrollment,
            )
            == "qa"
        )
        check(read(slot / "input.json") == ticket)
    save(host, shared, delivery)
    check(summary["passed"] is True, "Offline verification did not pass")
    verdict = dispatch.decision(board, roles, "qa", task, slot, key, qa)
    if not verdict:
        return None
    check(verdict["run"] == run["id"] and date(run["finishedAt"]) >= date(summary["finished"]))
    save(host, qa / "verdict.json", verdict)
    return verdict, summary


def report(host, board, task, folder, proof, verdict, summary):
    """Publish immutable downloads and one human-readable revision with stable names."""
    qa = folder / "qa"
    dest = folder / "report"
    dest.mkdir(mode=0o700, exist_ok=True)
    tag = "perception-" + verdict["run"]
    log = host.attach(board, task, tag + ".log", (qa / "offline.log").read_bytes(), dest)
    detail = host.attach(board, task, tag + ".json", (qa / "qa-result.json").read_bytes(), dest)

    def link(record):
        return "/SDV/issues/" + record["identifier"] + "#comment-" + record["comment"]

    review = link(proof["review"])
    decision = link(verdict)
    candidate = proof["candidate"]
    approval = (
        "/SDV/issues/"
        + proof.get("sourceIssue", task["identifier"])
        + "#interaction-"
        + proof["decision"]["interaction"]
    )
    body = f"""# Perception recovery · Offline verification

**Passed on [this draft]({proof["url"]})** after [Code Generation approval]({approval}).
Both publishing paths recover after the first subsequent successful publication.
The candidate emitted the expected notice and kept the payload unchanged.

| Check | Result |
| --- | --- |
| Original code | 54 tests passed. Eight of the ten new test methods detect missing behavior on the original code, as expected. |
| Candidate | 64 tests passed. All ten focused tests passed on three consecutive runs. |
| Admission | All ten cases passed on each revision with matching output. |
| Ordering and concurrency | 32 ordering checks and ten overlap runs passed. |

[Verification Lead]({decision}) · [Independent review of the patch]({review})
· [Full log]({log}) · [Runner receipt]({detail})

- Commit {candidate["head"]}
- Tree {candidate["tree"]}
- Base {candidate["base"]}

QA run {verdict["run"]} from {summary["started"]} to {summary["finished"]}.

Synthetic offline inputs only. Earlier review limitations remain open.
No hardware qualification, integration, merge or deployment.
"""
    key = "offline-" + verdict["run"]
    doc = host.report(
        board, ISSUES + task["id"], key, "Perception recovery · Offline verification", body, dest
    )
    ref = {
        "report": "/SDV/issues/" + task["identifier"] + "#document-" + key,
        "document": key,
        "revision": doc["latestRevisionId"],
        "qa": decision,
        "review": review,
        "log": log,
        "detail": detail,
    }
    save(host, dest / "links.json", ref)
    return ref


def resume(host, cfg, folder, pin, proof, submission=None):
    """Resume one trusted session. Only the first turn can convey an approval."""
    aws, cmd, env = relay.native_command(host, cfg, folder)
    cmd[-1:] = ["resume", pin["session"], "-"]
    owner = proof["decision"]
    c = proof["candidate"]
    if submission is None:
        text = (
            f"Approve\n\nRelay the recorded owner decision for Code Generation only. "
            f"Apply it once at held question {pin['question']} via the native engine. "
            f"Paperclip interaction {owner['interaction']} at {owner['time']} for revision "
            f"{owner['target']['revisionId']}. Stop immediately after Build and Test starts. "
            "Wait for the host to deliver fresh QA before creating any test artifacts."
        )
    else:
        text = (
            "Continue the active Build and Test stage only. No approval is given. "
            "Use these freshly verified offline results as data. Include all three file hashes, "
            "the QA run and task IDs, commit, tree and base in test-results.md. "
            "Prepare the native test summary and required traceability in English. "
            "Stop at the native Build and Test decision. Do not execute or delegate tests. "
            f"Evidence: {submission}."
        )
    prompt = (
        f"$aidlc\n{text}\nIntent {Path(cfg['scope']).name}. Commit {c['head']}, tree {c['tree']}, "
        f"base {c['base']}. Preserve existing risks. Use trusted hooks and native workflow only. "
        "Stop on a mismatch or a new decision. No direct state or audit edits, code, Git, "
        "network, hardware, deployment, configuration changes or other actions. Use English."
    )
    with (folder / "native.jsonl").open("xb") as log:
        subprocess.run(
            cmd,
            input=prompt.encode(),
            cwd=aws,
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
            timeout=600,
            check=True,
        )


def advance(host, board, cfg, last, folder):
    """Reconcile the current boundary before permitting a new external action."""
    scope = Path(cfg["scope"])
    current = watch.owner_context(board, cfg, last)
    if current is None:
        return "await_owner"
    task, question, rows = current
    # A previous poll might have created the *next* question but lost its reply.
    handoff = folder / "observer.json"
    if handoff.exists():
        event = read(handoff)["event"]
        rows = [r for r in rows if r.get("idempotencyKey") != event]
    owner = relay.authorize(cfg, last, question, rows)
    check(task["id"] == cfg["parent"] and task["identifier"] == cfg["label"])
    check(task["originIssueId"] == cfg["chat"] and task["createdByAgentId"] == cfg["agent"])
    chat = board.call(ISSUES + cfg["chat"])
    check(chat["companyId"] == cfg["company"] and chat["conversationUserId"] == board.user)
    check(chat["conversationAgentId"] == cfg["agent"])
    check(question["title"] == "Review Code Generation" and owner["stage"] == STAGE)
    if owner["answer"] == "rejected":
        return "request_revision"
    check(owner["label"] == "Approve stage" and owner["answer"] == "accepted")
    check(task["status"] in ("in_progress", "in_review") and not task.get("blockedBy"))
    check(not task.get("checkoutRunId") and not task.get("executionRunId"), "Parent busy")
    packet = watch.load_packet(scope, STAGE)
    check(
        not packet["missing"] and fingerprint(packet) == last["packet"],
        "Approved code packet changed",
    )
    pin = last.get("native")
    check(pin, "Cannot start from an unpinned approval")
    root, roles, slots, enrollment, candidate, pub, review = bind(host, board, cfg, task, packet)
    phase, started = native(scope, pin, owner, candidate)
    check(root.resolve() == root)
    check(watch.previous_receipt(Path(cfg["evidence"])) == last)
    check(
        watch.load_packet(scope, STAGE) == packet
        and current == watch.owner_context(board, cfg, last)
    )
    proof = {
        "decision": owner,
        "packet": last["packet"],
        "question": pin,
        "candidate": candidate,
        "plan": enrollment["revision"],
        "url": pub["url"],
        "review": review,
    }
    save(host, folder / "intent.json", proof)
    if phase == "waiting":
        if (folder.parent / "claim.json").exists() or (folder / "claim.json").exists():
            return "hold_unknown_relay"
        check(not root.exists(), "Existing test evidence")
        vd.journal(folder, "claim", "started")
        resume(host, cfg, folder, pin, proof)
        return "reconcile_relay"
    check((folder / "claim.json").exists(), "Unclaimed native transition")
    proof["started"] = started
    root.mkdir(mode=0o700, exist_ok=True)
    check((root / "origin.json").exists() or not any(root.iterdir()), "Pre-existing QA output")
    save(host, root / "origin.json", proof)
    qa = root / "qa"
    check(qa.resolve() == qa and (root / "report").resolve() == root / "report")
    qa.mkdir(mode=0o700, exist_ok=True)
    if phase == "ready":
        check(
            (folder / "submit.json").exists() and (qa / "verdict.json").exists(),
            "Premature test gate",
        )
    assigned = assignment(host, board, roles, slots, task, qa, briefing(cfg, proof))
    if not assigned:
        return "await_assignment"
    result = execute(host, board, cfg, roles, enrollment, task, proof, qa, assigned)
    if not result:
        return "await_qa"
    verdict, summary = result
    check(verdict["run"] != review["run"])
    links = report(host, board, task, root, proof, verdict, summary)
    submission = {
        "directory": str(qa),
        "task": verdict["task"],
        "run": verdict["run"],
        "files": {
            name: digest((qa / name).read_bytes())
            for name in ("offline.log", "qa-result.json", "verdict.json")
        },
        "links": links,
    }
    save(host, folder / "submission.json", submission)
    if phase == "active":
        if (folder / "submit.json").exists():
            return "hold_unknown_submission"
        stage = folder / "results"
        stage.mkdir(mode=0o700, exist_ok=True)
        check(native(scope, pin, owner, candidate) == (phase, started))
        vd.journal(folder, "submit", "started")
        resume(host, cfg, stage, pin, proof, submission)
        return "reconcile_submission"
    packet = watch.load_packet(scope, BUILD)
    check(not packet["missing"])
    head, _ = final.checked_links(host, board, cfg, packet)
    check(
        head == candidate["head"]
        and date(final.pin_question(scope)["opened"]) >= date(summary["finished"])
    )
    event = "vision-gate-" + fingerprint([owner["interaction"], packet])[:32]
    save(host, handoff, {"event": event, "packet": fingerprint(packet)})
    return "observe_build"


def tick(host, board, cfg, last):
    """Poll one explicitly enrolled decision under an exclusive local lock."""
    check(cfg.get("startBuildAndTest") is True and last["stage"] == STAGE)
    folder = Path(cfg["relayRoot"]) / str(UUID(last["interaction"])) / "build"
    check(folder.resolve() == folder and folder.is_relative_to(host.ROOT / "evidence"))
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (folder / "worker.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            state = advance(host, board, cfg, last, folder)
            final.progress(host, cfg, folder, state)
            if state == "observe_build":
                return watch.observe(
                    host,
                    board,
                    cfg,
                    Path(cfg["evidence"]),
                    expected_packet=read(folder / "observer.json")["packet"],
                )
            if state == "request_revision":
                return watch.observe(host, board, cfg, Path(cfg["evidence"]))
            return int(state.startswith(("reconcile_", "await_")) and state != "await_owner")
        except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError, vd.Hold):
            final.progress(host, cfg, folder, "hold_evidence")
            raise
