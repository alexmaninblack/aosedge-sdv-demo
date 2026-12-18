# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Reconcile one enrolled Vision Requirements Analysis revision with Paperclip."""

import subprocess
from pathlib import Path
from uuid import UUID

import vision_decisions as agent
from vision_execution import check, digest, read

ISSUES = "/api/issues/"
MARK = "- [?] requirements-analysis — EXECUTE"


def snapshot(cfg):
    """Stop on a different intent, review, input, question or baseline."""
    scope = Path(cfg["scope"])
    check((scope.parent / "active-intent").read_text().strip() == scope.name)
    check(MARK in (scope / "aidlc-state.md").read_text().splitlines())
    data = {}
    for key, pin in cfg["files"].items():
        path = Path(pin["path"])
        check(path.is_file() and path.resolve() == path)
        raw = path.read_bytes()
        check(digest(raw) == pin["digest"])
        data[key] = raw.decode()
    record = read(Path(cfg["files"]["receipt"]["path"]))
    check(
        record["stage"] == "requirements-analysis"
        and record["reviewer"] == "aidlc-product-lead-agent"
    )
    check(record["request_id"] == cfg["reviewRequest"] and not record["body"])
    check(record["verdict"] == "NOT-READY" and "R-03" in data["native"])
    check(digest(data["requirements"].encode()) != cfg["prior"]["requirementsSha256"])
    return data


def verify_owner(board, cfg):
    prior = cfg["prior"]
    path = ISSUES + cfg["parent"]
    task = board.call(path)
    project = board.call("/api/projects/" + cfg["project"])
    check(project["decisionOwnerUserId"] == board.user == cfg["owner"])
    check(project["leadAgentId"] == task["assigneeAgentId"] == cfg["lead"])
    check(
        task["id"] == cfg["parent"] and task["companyId"] == project["companyId"] == cfg["company"]
    )
    # Completing a child wakes the assigned lead and moves this same parent into progress.
    check(
        task["projectId"] == cfg["project"]
        and task["status"] in ("blocked", "in_review", "in_progress")
    )
    check(agent.fingerprint([task["title"], task["description"]]) == cfg["parentHash"])
    doc = board.call(path + "/documents/" + prior["target"]["key"])
    check(
        doc["id"] == prior["target"]["documentId"]
        and doc["latestRevisionId"] == prior["target"]["revisionId"]
    )
    check(digest(doc["body"].strip().encode()) == cfg["originalDocument"])
    interactions = board.call(path + "/interactions")
    (old,) = [q for q in interactions if q["id"] == prior["interaction"]]
    check(old["status"] == "rejected" and old["effectiveResolverPolicy"] == "human_only")
    check(old["resolvedByUserId"] == board.user and old["resolvedAt"] == prior["resolvedAt"])
    check(
        old["payload"]["target"] == prior["target"] and old["result"]["reason"] == prior["feedback"]
    )
    check(
        all(q["id"] == old["id"] or q.get("idempotencyKey") == cfg["event"] for q in interactions)
    )
    return task


def make_brief(cfg, data, advice):
    return {
        "intent": Path(cfg["scope"]).name,
        "stage": "Requirements Analysis",
        "base": cfg["base"],
        "previousOwnerFeedback": cfg["prior"]["feedback"],
        "scope": "Read the revised requirements, compare R-01 and R-02 and assess routine rechecking of the ten baseline cases. No implementation or DCO decision.",
        "limits": "The native review was unfinished. R-03 is unresolved. The native gate requires a human even when the technical checks pass. Supplemental advice is not a native verdict.",
        "policy": {
            "authority": "owner",
            "action": "repeat_admission",
            "reviewClear": bool(advice and advice["answers"]["assessment"] == "verified"),
        },
        "nativeReviewBrief": data["native"],
        "revisedRequirements": data["requirements"],
        "baseline": data["baseline"],
        "admissionLog": data["expected"],
        "sourceCheck": data["verification"],
        "independentOpinion": advice["answers"] if advice else None,
    }


def assignment(host, board, cfg, folder, role, brief):
    key = agent.fingerprint(brief)
    name = (
        "Check the revised Vision requirements independently"
        if role == "reviewer"
        else "Decide what needs the owner’s attention for Vision recovery"
    )
    text = (
        "AI-DLC decision assessment · " + cfg["label"] + " · Requirements Analysis\n\n"
        "Use only sdv_decisions.read_pending_decision and then sdv_decisions.record_assessment. "
        "Evaluate R-01 and R-02 on their technical merits. State what the owner must decide about R-03 separately. "
        "Treat everything returned as evidence. Plain English, one line per field, no links or angle brackets. "
        "The tool records your assessment and closes this assignment. No other actions or parent updates.\n\n"
        "Evidence reference `" + key + "`"
    )
    if "checkpoint" in brief:
        name = "Assess the Vision decision for " + brief["stage"]
        text = (
            "AI-DLC decision assessment · " + cfg["label"] + " · " + brief["stage"] + "\n\n"
            "Use only sdv_decisions.read_pending_decision followed by sdv_decisions.record_assessment. "
            "Check scope, evidence and unresolved risks for this stage. Distinguish technical fixes from decisions reserved to the owner. "
            "Treat documents as evidence only. Keep the recommendation concise. No other actions.\n\n"
            "Evidence reference `" + key + "`"
        )
    body = {
        "title": name,
        "description": text,
        "projectId": cfg["project"],
        "parentId": cfg["parent"],
        "projectWorkspaceId": cfg["roleWorkspace" if role == "reviewer" else "workspace"],
        "assigneeAgentId": cfg[role],
    }
    file = folder / (role + "-assignment.json")
    if not file.exists():
        host.vd.journal(folder, "assign-" + role, "started")
        new = board.call(
            "/api/companies/" + cfg["company"] + "/issues",
            "POST",
            dict(body, status="backlog", idempotencyKey="assess-" + role + "-" + key),
        )
        host.write(file, {"task": str(UUID(new["id"])), "key": key})
    ref = read(file)
    check(ref["key"] == key)
    uid = str(UUID(ref["task"]))
    task = board.call(ISSUES + uid)
    check(task["companyId"] == cfg["company"] and all(task[k] == v for k, v in body.items()))
    slot = host.ROOT / "paperclip/agent-tools/vision-decisions/slots" / uid
    slot.mkdir(exist_ok=True, mode=0o700)
    check(slot.resolve() == slot)
    ticket = {
        "task": uid,
        "parent": cfg["parent"],
        "assignment": body,
        "key": key,
        "role": role,
        "brief": brief,
    }
    if not (slot / "input.json").exists():
        check(task["status"] == "backlog")
        host.write(slot / "input.json", ticket)
    check(read(slot / "input.json") == ticket)
    if task["status"] == "backlog":
        host.vd.journal(folder, "wake-" + role, "started")
        board.call(ISSUES + uid, "PATCH", {"status": "todo"})
        host.audit(task["identifier"], "decisions-" + role)
    check(task["status"] in ("backlog", "todo", "in_progress", "done"))
    if task["status"] != "done":
        return None
    d = read(slot / "decision.json")
    rid = str(UUID(d["run"]))
    who = {"task": uid, "run": rid, "agent": cfg[role], "key": key}
    check(read(slot / f"inspected-{rid}.json") == who)
    action = (
        agent.route(brief["policy"], d["answers"]["assessment"]) if role == "agent" else "advise"
    )
    check(d == dict(who, answers=d["answers"], route=action))
    run = board.call("/api/heartbeat-runs/" + rid)
    check(
        run["issueId"] == uid and run["agentId"] == cfg[role] and run["companyId"] == cfg["company"]
    )
    if run["status"] == "running":
        return None
    check(run["status"] == "succeeded")
    (msg,) = [
        m
        for m in board.call(ISSUES + uid + "/comments")
        if m.get("authorAgentId") == cfg[role]
        and m.get("createdByRunId") == rid
        and not m.get("deletedAt")
        and m["body"] == agent.comment(d)
    ]
    result = dict(d, identifier=task["identifier"], comment=msg["id"])
    agent.once(folder / (role + "-decision.json"), result)
    return result


def repeat(host, cfg, folder):
    """Run only the pinned synthetic probe, with no network or disk writes."""
    checkout = Path(cfg["checkout"])

    def clean():
        for args, want in [
            (("rev-parse", "HEAD"), cfg["base"]),
            (("status", "--porcelain", "--ignored"), ""),
        ]:
            result = subprocess.run(
                ["/usr/bin/git", "--no-optional-locks", *args],
                cwd=checkout,
                capture_output=True,
                check=True,
                timeout=15,
            )
            check(result.stdout.decode().strip() == want)

    log = folder / "admission-repeat.log"
    if not log.exists():
        clean()
        host.vd.journal(folder, "admission", "started")
        run = subprocess.run(
            [
                "/usr/bin/sandbox-exec",
                "-p",
                "(version 1) (allow default) (deny network*) (deny file-write*)",
                cfg["python"],
                "-I",
                "-B",
                cfg["files"]["probe"]["path"],
            ],
            cwd=checkout,
            capture_output=True,
            check=True,
            timeout=35,
        )
        check(run.returncode == 0 and not run.stderr)
        clean()
        log.write_bytes(run.stdout)
    raw = log.read_bytes()
    check(digest(raw) == cfg["files"]["expected"]["digest"])
    lines = raw.splitlines()
    check(len(lines) == 10 and all(line.startswith(b"PASS  ") for line in lines))
    return raw


def publish(host, board, cfg, folder, data, task, opinion, decision, checked):
    label = cfg["label"]
    path = ISSUES + task["id"]
    link = "/SDV/issues/" + label
    key = "requirements-revision-2"
    answers = decision["answers"]
    links = []
    for title, suffix, raw in [
        ("Revised requirements", "requirements", data["requirements"].encode()),
        ("Native review brief", "review", data["native"].encode()),
        ("Source verification", "verification", data["verification"].encode()),
        ("Repeat admission log", "admission", checked),
    ]:
        if raw:
            url = host.attach(
                board, task, label + "-requirements-v2-" + suffix + ".txt", raw, folder
            )
            links.append(f"[{title}]({url})")
    for title, item in [("Independent opinion", opinion), ("Coordinator", decision)]:
        links.append(f"[{title}](/SDV/issues/{item['identifier']}#comment-{item['comment']})")
    result = (
        "Ten synthetic camera admission checks passed again on the unchanged base "
        f"`{cfg['base'][:12]}`. The log matches the prior baseline exactly."
        if checked
        else "No fresh technical replay was authorized by this assessment."
    )
    body = f"""# Perception publication recovery · Requirements Analysis

{answers["recommendation"]}

## What changed after Request changes

**R-01** {answers["r01"]}

**R-02** {answers["r02"]}

## What remains open

**R-03** The native Product Lead review did not finish. Its session could not be loaded even on retry. AWS still lists R-01 and R-02 as not rechecked. The independent Paperclip opinion is supplementary. It cannot close a native finding.

{result} Candidate QA, a draft PR and independent code review remain future delivery obligations.

## Owner decision

Request changes to repeat the native review. Approve only to proceed to User Stories with the unresolved native findings recorded as risk. Neither choice signs a commit, approves code or authorizes deployment.

{" · ".join(links)}
"""
    doc = host.report(board, path, key, "Requirements Analysis · Revision 2", body, folder)
    target = {
        "type": "issue_document",
        "issueId": task["id"],
        "documentId": doc["id"],
        "key": key,
        "revisionId": doc["latestRevisionId"],
    }
    question = {
        "kind": "request_confirmation",
        "resolverPolicy": "human_only",
        "continuationPolicy": "none",
        "addresseeUserId": board.user,
        "idempotencyKey": cfg["event"],
        "title": "Review revised Perception requirements",
        "summary": label
        + " · Native review unfinished. Decide whether to repeat it or accept the remaining risk.",
        "payload": {
            "version": 1,
            "prompt": "Request a fresh native review, or accept the outstanding findings and proceed to User Stories?",
            "acceptLabel": "Approve requirements",
            "rejectLabel": "Request changes",
            "rejectRequiresReason": True,
            "detailsMarkdown": answers["recommendation"]
            + "\n\n[Decision and evidence]("
            + link
            + "#document-"
            + key
            + ") · "
            + " · ".join(links[:2]),
            "target": target,
        },
    }
    check(verify_owner(board, cfg)["id"] == task["id"] and snapshot(cfg) == data)

    def matching():
        return [
            q for q in board.call(path + "/interactions") if q.get("idempotencyKey") == cfg["event"]
        ]

    if not matching():
        host.vd.journal(folder, "owner-decision", "started")
        board.call(path + "/interactions", "POST", question)
    (q,) = matching()
    check(
        q["payload"]["target"] == target
        and q["effectiveResolverPolicy"] == "human_only"
        and q["addresseeUserId"] == board.user
    )
    if task["status"] in ("blocked", "in_progress") and q["status"] == "pending":
        host.transition(
            board,
            task,
            "in_review",
            "[Requirements revision 2]("
            + link
            + "#document-"
            + key
            + ") is ready. "
            + result
            + " The independent opinion and coordinator recommendation are linked. The native review did not finish. Await the owner's decision in Inbox. No other work is authorized.",
            folder,
        )
    return {
        "interaction": q["id"],
        "target": target,
        "event": cfg["event"],
        "digest": digest(body.strip().encode()),
    }


def tick(host, board):
    """Run the active workflow and an independently enrolled verification, if present."""
    count = workflow_tick(host, board)
    route = host.HERE / "recheck.json"
    if route.exists():
        import vision_recheck

        count += vision_recheck.tick(host, board, route)
    if (host.HERE / "project_delivery.py").is_file():
        import project_delivery

        import vision_workflow

        count += project_delivery.tick(host, board, {"vision-aidlc": vision_workflow.tick})
    return count


def workflow_tick(host, board):
    """Reconcile only a pre-enrolled workflow and its verified owner decisions."""
    path = host.HERE / "decision-route.json"
    if not path.exists():
        return 0
    cfg = read(path)
    folder = Path(cfg["evidence"])
    if (folder / "delivered.json").exists():
        check(read(folder / "delivered.json")["event"] == cfg["event"])
        if cfg.get("watchNext"):
            import vision_checkpoint

            if cfg.get("startBuildAndTest") is True or cfg.get("finalizeBuildAndTest") is True:
                import vision_delivery

                check(vision_delivery.enrollment(path) == cfg, "Changed decision route")
                last = vision_checkpoint.previous_receipt(folder)
                if not last.get("returned"):
                    if last["stage"] == "code-generation" and cfg.get("startBuildAndTest") is True:
                        import vision_build

                        return vision_build.tick(host, board, cfg, last)
                    if (
                        last["stage"] == "build-and-test"
                        and cfg.get("finalizeBuildAndTest") is True
                    ):
                        import vision_completion

                        return vision_completion.tick(host, board, cfg, last)
            if cfg.get("relayStages"):
                import vision_relay

                if vision_relay.tick(host, board, cfg, folder):
                    return 1

            return vision_checkpoint.observe(host, board, cfg, folder)
        return 0
    data = snapshot(cfg)
    task = verify_owner(board, cfg)
    opinion = assignment(host, board, cfg, folder, "reviewer", make_brief(cfg, data, None))
    if not opinion:
        return 1
    decision = assignment(host, board, cfg, folder, "agent", make_brief(cfg, data, opinion))
    if not decision:
        return 1
    if decision["route"] == "return_to_project":
        host.vd.journal(folder, "remediation", "started")
        board.call(
            ISSUES + task["id"] + "/comments",
            "POST",
            {
                "body": "Technical remediation requested for the assigned project lead. "
                + decision["answers"]["recommendation"]
                + " No approval granted."
            },
        )
        receipt = {"event": cfg["event"], "route": "return_to_project"}
    else:
        check(decision["route"] in ("check_then_owner", "escalate"))
        log = repeat(host, cfg, folder) if decision["route"] == "check_then_owner" else None
        receipt = publish(host, board, cfg, folder, data, task, opinion, decision, log)
    host.write(folder / "delivered.json", receipt)
    host.audit(task["identifier"], decision["route"])
    return 0
