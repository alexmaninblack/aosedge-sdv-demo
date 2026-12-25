#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Reconcile one chat-originated test change using the M5 delivery host."""

import json
import subprocess
from uuid import UUID
from urllib.error import HTTPError

import vision_candidate as vc
import vision_execution as ec
from vision_execution import check, digest, read

ISSUES = "/api/issues/"
IMPACT = ISSUES + "SDV-30/documents/impact-analysis"
LABEL = "SDV-AUTONOMY-002"


def fingerprint(data):
    return digest(json.dumps(data, sort_keys=True, ensure_ascii=False).encode())


def heartbeat(board, uid):
    return board.call("/api/heartbeat-runs/" + str(UUID(uid)))


def authorize(board, cfg, parent, project):
    """Only an actual owner message in this coordinator's Auto chat can authorize work."""
    run = heartbeat(board, parent["originRunId"])
    check(
        board.user == project["decisionOwnerUserId"] == cfg["owner"]
        and run["agentId"] == cfg["agent"]
        and run["issueId"] == cfg["chat"]
        and run["companyId"] == parent["companyId"] == project["companyId"] == cfg["company"]
        and project["status"] == "in_progress"
        and project["leadAgentId"] == cfg["lead"]
        and project["id"] == cfg["project"]
        and parent["projectWorkspaceId"] == cfg["workspace"]
        and ec.is_parent(cfg, parent)
        and parent["status"] == "backlog"
    )
    chat = board.call(ISSUES + cfg["chat"])
    check(
        chat["conversationUserId"] == cfg["owner"]
        and chat["workMode"] == "standard"
        and chat["conversationAgentId"] == cfg["agent"]
    )
    msg = ec.source_message(
        board.call(ISSUES + cfg["chat"] + "/comments"),
        cfg,
        run["contextSnapshot"]["commentId"],
        latest=False,
    )
    check(ec.parent_body(cfg, msg)["description"] == parent["description"])
    impact = board.call(IMPACT)
    check(
        impact["latestRevisionId"] == cfg["impactRevision"]
        and digest(impact["body"].encode()) == cfg["impactHash"],
        "Impact analysis changed",
    )
    return msg, impact["body"], run["status"]


def brief(cfg, msg, impact, decisions, role, root):
    """Provide evidence as data. No command, path or source selection comes from the model."""
    src = cfg["source"]
    b = dict(
        request=msg["body"],
        analysis=impact,
        baseline=cfg["base"],
        sourceOfTests=cfg["tests"],
        allowedPath=vc.TEST,
        previousDecisions=decisions,
        scope="Only the seven recovery tests. Keep the existing behavior and contract. "
        "Offline synthetic inputs only. No baseline approval or publication.",
        diff=vc.cmd(
            src,
            "git",
            "diff",
            "--full-index",
            "--binary",
            cfg["base"],
            cfg["tests"],
            "--",
            vc.TEST,
        ).decode(),
        implementation={
            p: vc.git(src, "show", cfg["base"] + ":" + p) for p in (vc.TEMPORAL, vc.CORE)
        },
    )
    if role in ("qa", "reviewer"):
        b["candidate"] = read(root / "engineer-result.json")["summary"]["candidate"]
    if role == "reviewer":
        b["verification"] = read(root / "qa-result.json")["summary"]
    return b


def assign(
    host,
    board,
    cfg,
    parent,
    role,
    folder,
    briefing,
    rows,
    *,
    scope_review=False,
    candidate=False,
    method=False,
    parity=False,
    correction=False,
    performance=False,
):
    """Reconcile a lost create or wake response by identity before any other action."""
    key = fingerprint(briefing)
    body = dict(
        projectId=cfg["project"],
        projectWorkspaceId=ec.workspace(cfg, role),
        parentId=parent["id"],
        title=ec.JOBS[role],
        description=ec.detail(role, parent, key),
        assigneeAgentId=cfg[role],
    )
    if scope_review:
        import project_change as change

        check(role == "lead")
        title, description = change.lead_review(parent, key, briefing)
        body.update(title=title, description=description)
    attempt = role
    if scope_review and "engineeringConflict" in briefing:
        attempt = "design-" + key[:16]
    if performance:
        check(not (method or parity or scope_review or candidate or correction))
        body.update(
            title=ec.performance_title(role, briefing),
            description=ec.performance_detail(
                role, parent, key, briefing.get("intervals"), briefing.get("trial")
            ),
        )
        attempt = "performance-" + role + "-" + key[:16]
    if correction:
        check(not (method or parity or scope_review or candidate) and role in ec.RETURN_JOBS)
        body.update(
            title=ec.review_job(briefing, role),
            description=ec.return_detail(role, parent, key, briefing.get("mode")),
        )
        attempt = "correction-" + role + "-" + key[:16]
    if parity:
        check(not (method or scope_review or candidate) and role in ec.PARITY_JOBS)
        body.update(title=ec.PARITY_JOBS[role], description=ec.parity_detail(role, parent, key))
        attempt = "parity-" + role + "-" + key[:16]
    if method:
        check(not scope_review and not candidate and role in ec.METHOD_JOBS)
        body.update(title=ec.METHOD_JOBS[role], description=ec.method_detail(role, parent, key))
        attempt = "method-" + role + "-" + key[:16]
    if candidate:
        check(not scope_review and role in ec.CANDIDATE_JOBS)
        body.update(title=ec.CANDIDATE_JOBS[role])
        attempt = "candidate-" + role
    matches = [r for r in rows if r.get("parentId") == parent["id"] and r["title"] == body["title"]]
    # A host operator can retire one failed inspection before any execution.
    # A normal cancellation never grants retry authority.
    recovery = folder / "retired-inspection.json"
    if role == "lead" and recovery.exists():
        old = read(recovery)
        prior = board.call(ISSUES + str(UUID(old["task"])))
        previous = host.ROOT / "paperclip/agent-tools/vision-execution/slots" / prior["id"]
        check(
            prior["status"] == "cancelled"
            and old["key"] == key
            and all(prior[k] == v for k, v in body.items())
            and not prior.get("executionRunId")
            and read(previous / "input.json")["key"] == key
            and not any(
                (previous / name).exists()
                for name in ["request.json", "decision.json", "result.json"]
            )
        )
        attempt = "lead-recheck"
        matches = [r for r in matches if r["id"] != prior["id"]]
    if not matches:
        host.vd.journal(folder, "assign-" + attempt, "started")
        matches = [
            board.call(
                "/api/companies/" + cfg["company"] + "/issues",
                "POST",
                dict(
                    body,
                    status="backlog",
                    idempotencyKey=("scope-" if scope_review else "vp07-")
                    + parent["id"]
                    + "-"
                    + attempt,
                ),
            )
        ]
    check(len(matches) == 1, "Ambiguous assignment")
    uid = str(UUID(matches[0]["id"]))
    item = board.call(ISSUES + uid)
    check(
        all(item[k] == v for k, v in body.items()) and item["companyId"] == cfg["company"],
        "Assignment changed",
    )
    slot = host.ROOT / "paperclip/agent-tools/vision-execution/slots" / uid
    slot.mkdir(mode=0o700, exist_ok=True)
    check(not slot.is_symlink() and slot.resolve() == slot)
    ticket = dict(task=uid, parent=parent["id"], role=role, key=key, briefing=briefing)
    if performance:
        ticket["kind"] = ec.PERFORMANCE
    if scope_review:
        ticket["kind"] = "project-change"
    if candidate:
        ticket["kind"] = "project-candidate"
    if method:
        ticket["kind"] = "unit-method"
    if parity:
        ticket["kind"] = "unit-parity"
    if correction:
        ticket["kind"] = "coverage-return"
    if not (slot / "input.json").exists():
        check(item["status"] == "backlog")
        host.write(slot / "input.json", ticket)
    check(read(slot / "input.json") == ticket)
    if item["status"] == "backlog":
        host.vd.journal(folder, "wake-" + attempt, "started")
        board.call(ISSUES + uid, "PATCH", {"status": "todo"})
        host.audit(item["identifier"], role)
    return item, slot, key


def action(host, board, cfg, project, parent, child, role, root, slot, key):
    """Perform a pinned operation only on a matching live specialist tool request."""
    private = root / (role + "-result.json")
    if not (slot / "request.json").exists():
        return
    check(role in ec.OPERATORS)
    req = read(slot / "request.json")
    check(
        req
        == read(slot / "inspected.json")
        == dict(task=child["id"], run=req["run"], agent=cfg[role], role=role, key=key)
    )
    if not private.exists():
        run = heartbeat(board, req["run"])
        check(ec.task_context(cfg, project, parent, child, run) == role)
        check(not (slot / "result.json").exists())
        snapshot = vc.live(cfg)
        host.vd.journal(root, "execute-" + role, "started")
        if role == "engineer":
            result = vc.stage(cfg, root)
        else:
            candidate = read(root / "engineer-result.json")["summary"]["candidate"]
            result = vc.test(cfg, root, candidate)
        host.write(private, dict(dispatch=req, summary=result, snapshot=snapshot))
    recorded = read(private)
    check(recorded["dispatch"] == req and recorded["summary"]["passed"] is True)
    shared = dict(dispatch=req, summary=recorded["summary"])
    if not (slot / "result.json").exists():
        host.write(slot / "result.json", shared)
    check(read(slot / "result.json") == shared)


def decision(board, cfg, role, child, slot, key, root, *, performance=False, allow_revision=False):
    """A tool call without a successful run and an agent-authored verdict is insufficient."""
    revision = allow_revision and child["status"] == "blocked"
    check(
        revision or child["status"] not in ("blocked", "cancelled", "canceled"),
        "Specialist requested revision",
    )
    if not revision and child["status"] != "done":
        return None
    d = read(slot / "decision.json")
    req = dict(task=child["id"], run=d["run"], agent=cfg[role], role=role, key=key)
    verdict = dict(req, decision="pass", reason=d["reason"])
    if revision:
        ticket = read(slot / "input.json")
        check(
            not performance
            and role in ("qa", "reviewer")
            and ticket["kind"] == "coverage-return"
            and ticket["briefing"]["mode"] == "unsigned"
            and ticket["role"] == role
            and ticket["task"] == child["id"]
            and ticket["parent"] == child["parentId"]
            and ticket["key"] == key == fingerprint(ticket["briefing"])
            and child["assigneeAgentId"] == cfg[role]
            and not child.get("activeRecoveryAction")
            and 20 <= len(d["reason"].strip()) <= 6000,
            "Unbound revision request",
        )
        verdict["decision"] = "revise"
    if performance:
        ticket = read(slot / "input.json")
        allowed = ec.INTERVAL_ROUTES if ticket["briefing"].get("intervals") else ec.ROUTES
        check(ticket["kind"] == ec.PERFORMANCE and d["decision"] in allowed)
        verdict["decision"] = d["decision"]
    if role in ec.PARITY_JOBS and child.get("title") == ec.PARITY_JOBS[role]:
        check(
            d["method"] in ec.PARITY_METHODS and read(slot / "input.json")["kind"] == "unit-parity"
        )
        verdict["method"] = d["method"]
    if child.get("title") == ec.METHOD_JOBS.get(role) and role in ec.METHOD_JOBS:
        check(d["method"] in ec.UNIT_METHODS and read(slot / "input.json")["kind"] == "unit-method")
        verdict["method"] = d["method"]
    check(d == verdict and read(slot / "inspected.json") == req)
    if revision and role == "qa" and not (slot / "request.json").exists():
        check(
            not any(
                p.exists()
                for p in (slot / "result.json", root / "qa-result.json", root / "verify.json")
            ),
            "Incomplete QA request",
        )
    elif role in ec.OPERATORS:
        check(
            req == read(root / (role + "-result.json"))["dispatch"] == read(slot / "request.json")
        )
    run = heartbeat(board, req["run"])
    check(
        run["issueId"] == child["id"]
        and run["agentId"] == cfg[role]
        and run["companyId"] == cfg["company"]
    )
    if run["status"] == "running":
        return None
    if revision:
        check(
            run["id"] == req["run"]
            and not child.get("executionRunId")
            and not child.get("checkoutRunId"),
            "Unfinished specialist return",
        )
    check(run["status"] == "succeeded", "Specialist run did not finish")
    comments = board.call(ISSUES + child["id"] + "/comments")
    match = [
        c
        for c in comments
        if c.get("authorAgentId") == cfg[role]
        and c.get("createdByRunId") == req["run"]
        and not c.get("deletedAt")
        and c["body"] == ec.decision_text(d)
    ]
    check(len(match) == 1, "Missing agent verdict")
    return dict(d, identifier=child["identifier"], comment=match[0]["id"])


def complete(host, board, cfg, parent, root, verdicts, msg):
    candidate = read(root / "engineer-result.json")["summary"]["candidate"]
    result = read(root / "qa-result.json")["summary"]
    vc.prove(cfg, root, candidate, result)
    fresh = vc.live(cfg)
    receipt = root / "receipt.json"
    values = dict(
        request=msg["id"],
        task=parent["identifier"],
        analysis=cfg["impactRevision"],
        candidate=candidate,
        decisions=verdicts,
        checks=result["checks"],
        logSha256=result["logSha256"],
        completedAt=result["completedAt"],
    )
    if not receipt.exists():
        host.write(receipt, dict(values, remote=fresh))
    saved = read(receipt)
    check(saved == dict(values, remote=saved["remote"]))
    links = {}
    for label, file in [
        ("Log", "run.log"),
        ("Patch", "coverage.patch"),
        ("Receipt", "receipt.json"),
    ]:
        links[label] = host.attach(board, parent, file + ".txt", (root / file).read_bytes(), root)
    links_text = " · ".join(f"[{title}]({url})" for title, url in links.items())
    roles_text = "\n\n".join(
        f"**{role.title()}** · [{r['identifier']}](/SDV/issues/{r['identifier']})"
        f" · Pass\n\n{r['reason']}"
        for role, r in verdicts.items()
    )
    report = f"""**Offline checks and independent review passed.** Seven recovery tests are staged
in one isolated local candidate. Production code did not change.

{links_text} · [Impact analysis](/SDV/issues/SDV-30#document-impact-analysis)

## What the tests protect

VP-UC-03 → VP-RQ-07 → Assessment recovery → VP-TC-07.
A gap of exactly one second keeps tracking. A longer gap forces a warm-up
before a fresh match can restore output. Missing context prevents a valid assessment.

| Check | Result |
| --- | --- |
| Unchanged main | 54 of 54 passed |
| Recovery tests | 7 of 7 passed twice |
| Full candidate | 61 of 61 passed |
| Temporary faulty copy | The exact one-second test caught the deliberately wrong boundary |

## Decisions on the same change

{roles_text}

## Reproduction and limits

Base {candidate["base"]}. Local tree {candidate["tree"]}.
Only {vc.TEST} was taken from {candidate["testSource"]}. The receipt identifies
the patch, files, runs and log. Apply the patch to a clean copy of the base
and run the Python check suite with tools/check.py. The log includes the
intentional failure from a separate disposable copy.

Offline synthetic inputs and fake fusion only. This is a staged test change.
No new commit, PR, merge, acceptance, hardware check or deployment."""
    host.report(
        board,
        ISSUES + parent["id"],
        "offline-delivery",
        "Assessment recovery verification",
        report,
        root,
    )
    pointer = "/SDV/issues/" + parent["identifier"] + "#document-offline-delivery"
    host.transition(
        board,
        parent,
        "done",
        f"Offline candidate verified and reviewed. [Report]({pointer}) · {links_text}",
        root,
    )


def process(host, board, cfg, parent, rows, folder):
    project = board.call("/api/projects/" + cfg["project"])
    msg, impact, status = authorize(board, cfg, parent, project)
    if status == "running":
        return
    check(status == "succeeded", "Coordinator run did not finish")
    if not (folder / "analysis.json").exists():
        host.write(
            folder / "analysis.json",
            dict(snapshot=vc.live(cfg), request=msg["id"], impact=cfg["impactRevision"]),
        )
    verdicts = {}
    for role in ec.ROLES:
        briefing = brief(cfg, msg, impact, verdicts, role, folder)
        child, slot, key = assign(host, board, cfg, parent, role, folder, briefing, rows)
        action(host, board, cfg, project, parent, child, role, folder, slot, key)
        verdict = decision(board, cfg, role, child, slot, key, folder)
        if not verdict:
            return
        verdicts[role] = verdict
    complete(host, board, cfg, parent, folder, verdicts, msg)


def tick(host, board):
    """Poll beside the existing delivery routes. Ignore unrelated projects and conversations."""
    cfg = read(host.HERE / "execution.json")
    check(len({cfg[r] for r in (*ec.ROLES, "agent")}) == 5, "Roles must be independent")
    rows = board.call("/api/companies/" + cfg["company"] + "/issues?projectId=" + cfg["project"])
    matches = [r for r in rows if ec.is_parent(cfg, r)]
    active = [r for r in matches if r["status"] == "backlog"]
    for row in active:
        uid = str(UUID(row["id"]))
        folder = host.ROOT / "evidence/coordinator" / LABEL / uid
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        parent = board.call(ISSUES + uid)
        try:
            check(len(matches) == 1, "Duplicate coordinator assignment")
            process(host, board, cfg, parent, rows, folder)
        except HTTPError:
            raise
        except (
            ValueError,
            KeyError,
            TypeError,
            OSError,
            subprocess.SubprocessError,
            host.vd.Hold,
        ) as e:
            reason = str(e)[:160] if isinstance(e, (ValueError, host.vd.Hold)) else type(e).__name__
            host.audit(row["identifier"], "Paused " + reason)
            host.write(folder / "hold.json", dict(time=vc.now(), reason=reason))
            if not (folder / "to-blocked.json").exists():
                host.transition(
                    board,
                    parent,
                    "blocked",
                    "Local delivery paused. Check the latest "
                    "assignment and its evidence before resuming. No release action.",
                    folder,
                )
    return len(active)
