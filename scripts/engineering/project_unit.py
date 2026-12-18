# SPDX-FileCopyrightText: 2026 EPAM Systems, Inc.
# SPDX-License-Identifier: MIT
"""Accept verified ordinary Units under a recorded autonomous Construction grant."""

import json
import os
from pathlib import Path
import subprocess
from uuid import UUID, uuid5

import project_candidate as candidate
import project_correction as correction
import project_finish as finish
import project_method as method
import project_rework as rw
import project_stages as stages
import project_workflow as wf
import vision_dispatch as dispatch
import vision_execution as ec
from vision_execution import check, digest, read

REASON = "Superseded by autonomous Unit verification under the existing Construction grant. No Board response was recorded."


def home_for(folder, saved):
    path = folder / "automatic-units" / str(UUID(saved["interaction"]))
    check(path.resolve() == path)
    return path


def active(folder, saved):
    return saved.get("kind") == "workflow" and (home_for(folder, saved) / "request.json").is_file()


def checkpoint(host, scope, unit, action):
    """Use the host CLI without a person, session argument, override or user input."""
    check(action in ("status", "approve") and unit == wf.unit_name(scope))
    workspace = scope.parents[4]
    check(workspace.parent == host.ROOT / "workspaces" and workspace.resolve() == workspace)
    check((scope.parent / "active-intent").read_text().strip() == scope.name)
    root = host.ROOT / "aidlc-host"
    executable = root / "bin/aidlc"
    env = dict(
        HOME=str(Path.home()),
        PATH=str(root / "bin") + ":" + os.environ["PATH"],
        AIDLC_INSTALL_ROOT=str(root / "install"),
        AIDLC_BIN_DIR=str(root / "bin"),
    )
    output = subprocess.run(
        [
            str(executable),
            "engine",
            "bolt",
            "checkpoint",
            "--action",
            action,
            "--unit",
            unit,
            "--kind",
            "unit",
        ],
        env=env,
        cwd=workspace,
        capture_output=True,
        timeout=45,
        stdin=subprocess.DEVNULL,
    )
    check(output.returncode == 0, "Inspect the native Unit checkpoint before continuing")
    return json.loads(output.stdout)


def eligible(status, proof):
    """Default to a human stop for missing policy, stale evidence, or outstanding work."""
    return (
        status.get("kind") == "unit"
        and status.get("unit") == proof["unit"]
        and status.get("human_required") is False
        and status.get("approved") is False
        and all(
            status.get(k) is True for k in ("enabled", "ready", "verified", "command_authorized")
        )
        and status.get("errors") == []
        and not any(
            status.get(k)
            for k in (
                "rereview",
                "review_not_finished",
                "check_not_passed",
                "earlier_reply",
                "change_notices",
            )
        )
        and (not status.get("rechecked") or status["rechecked"].get("verdict") == "READY")
        and status.get("fingerprint") == proof["fingerprint"]
        and status.get("verification") == proof
        and status.get("verification_command") == proof["command_label"]
    )


def attest(host, board, cfg, task, home, tree, command):
    """Reconcile the current specialist decisions with their authentic Paperclip runs."""
    decisions = read(home / "decisions.json")
    check(set(decisions) == set(rw.ROLES) and len({d["run"] for d in decisions.values()}) == 3)
    for role, d in decisions.items():
        check(d["decision"] == "pass" and cfg[role] == d["agent"] and d["role"] == role)
        issue = board.call("/api/issues/" + str(UUID(d["task"])))
        slot = host.ROOT / "paperclip/agent-tools/vision-execution/slots" / issue["id"]
        check(
            issue["parentId"] == task["id"]
            and issue["assigneeAgentId"] == cfg[role]
            and issue["projectId"] == cfg["project"]
            and issue["companyId"] == cfg["company"]
        )
        check(dispatch.decision(board, cfg, role, issue, slot, d["key"], home) == d)
        ticket = read(slot / "input.json")
        check(wf.fingerprint(ticket["briefing"]) == d["key"] and ticket["parent"] == task["id"])
        if role == "reviewer":
            stamp = {k: d[k] for k in ("task", "run", "agent", "role", "key")}
            ec.verify_review_pages(slot, stamp, ticket["briefing"]["pages"])
        else:
            result = read(home / (role + "-result.json"))["summary"]
            check(
                result["passed"] is True and result["tree"] == tree and result["command"] == command
            )
    return decisions


def disposition(task, folder, scope, run, events, files, proof, review):
    """Link a retained native review to the exact independently reviewed delta."""
    base = candidate.manifest(folder / "signed/candidate")
    changed = {k: v for k, v in files.items() if base.get(k) != v}
    check(base.keys() <= files.keys())
    candidate.allowed(read(folder / "pins.json"), set(changed))
    record = read(run / "owner.json")
    if record.get("kind") != "coverage-return":
        check(rw.source_map(events, task) == changed)
        manifest = digest((wf.directory(scope, wf.CODE) / "source-manifest.json").read_bytes())
        check(
            rw.source_digest(task, manifest, changed)
            == json.loads(events[-1]["Asked Evidence"])[wf.CODE][1]
        )
        return {}, [], changed
    home = rw.home_for(folder, dict(interaction=record["original"]))
    route = read(home / "route.json")
    info = route["info"]
    cut = info["events"]
    evidence = read(home / "source-proof.json")
    manifest = digest((wf.directory(scope, wf.CODE) / "source-manifest.json").read_bytes())
    targets = info.get("targets", [rw.TARGET])
    actual = rw.bind_sources(task, manifest, events, cut, files, proof, targets)
    check(
        route["dispatch"] == run.name
        and wf.fingerprint(events[:cut]) == info["history"]
        and record["tree"] == wf.fingerprint(files)
        and info["parent"] == task["id"]
        and read(home / "verified.json") == proof
        and rw.corrected(home, info)[1] == files
        and evidence["source"] == actual
        and evidence["verification"] == proof["id"]
        and evidence["command"] == proof["command_sha256"]
        and evidence["review"] == record["decisions"]
        and evidence["review"] == wf.fingerprint(read(home / "decisions.json"))
    )
    # A new native recheck supersedes all previous finding IDs.
    closed = info.get("findings", [info["item"]]) if review["digest"] == info["review"] else []
    return (
        dict(
            original=record["original"],
            review=evidence["review"],
            source=actual,
            decisions=read(home / "decisions.json"),
        ),
        closed,
        changed,
    )


def inspect(host, cfg, task, folder, scope, state, run):
    """Return no automatic route unless all represented reviews and the proof match."""
    if (
        state["stage"] != wf.CODE
        or state["packet"]["kind"] != "unit"
        or not (folder / method.METHOD / "selection.json").exists()
    ):
        return None
    log = stages.events(scope)
    last = log[-1]
    grants = [e for e in log if e["Event"] == "AUTONOMY_MODE_SET"]
    if (
        not grants
        or grants[-1].get("Mode") != "autonomous"
        or "- **Construction Autonomy Mode**: autonomous"
        not in wf.text_file(scope, scope / "aidlc-state.md").splitlines()
        or last.get("Kind") != "unit"
        or last.get("Question Type") != "unit-checkpoint"
    ):
        return None
    cmd = rw.contract(cfg, task, folder, scope)
    proof = rw.proof(scope, cmd)
    unit = proof["unit"]
    status = checkpoint(host, scope, unit, "status")
    if not eligible(status, proof):
        return None
    ad = read(scope / ".aidlc-engine/active-directive.json")
    check(
        ad["stage"] == wf.CODE
        and ad["unit"] == unit
        and ad["kind"] == "run-stage"
        and last["Question Id"] == state["question"]
        and last["Question Chat"] == state["thread"]
        and last["Unit"] == unit
        and last["Fingerprint"] == proof["fingerprint"]
        and state["packet"]["audit"] == wf.fingerprint(log)
        and proof["verified"] is True
        and status["proof_path"]
        == str(scope / ".aidlc-construction-checkpoints" / unit / "unit.json")
        and len({cfg[r] for r in ec.ROLES}) == len(ec.ROLES)
    )
    flags = wf.plan(scope)
    check(status["stages"] == [s for s in flags if s in wf.docs.BY_UNIT])
    completed = {}
    for stage in status["stages"]:
        if flags[stage] == "S":
            continue
        review = wf.review(scope, log, stage, True)
        event = next(
            e for e in reversed(log) if e["Event"] == "REVIEW_COMPLETED" and e["Stage"] == stage
        )
        record = read(scope / event["Review Record"])
        if review["verdict"] != "READY" or event.get("Unit") != unit:
            return None
        completed[stage] = review["digest"]
        if stage != wf.CODE and any(
            i["status"] not in ("Resolved", "Fixed", "Closed") for i in record["findings"]
        ):
            return None
    check(stage == wf.CODE and completed[stage] == review["digest"])
    export = candidate.work(scope, task)
    files = candidate.product_files(export, folder)
    closure, closed, changed = disposition(task, folder, scope, run, log, files, proof, review)
    groups = correction.classify(
        record,
        task,
        scope.name,
        unit,
        changed,
        wf.text_file(scope, wf.directory(scope, wf.CODE) / method.PLAN),
        read(folder / method.METHOD / "scope.json")["baseline"]["criteria"],
    )
    if groups["conflict"] or groups["repair"] != closed:
        return None
    return dict(
        mode="evidence",
        unit=unit,
        proof=proof,
        tests=rw.count(proof["stderr_tail"]),
        tree=wf.fingerprint(candidate.manifest(export)),
        review=review["digest"],
        reviews=completed,
        grant=grants[-1]["Message Id"],
        closure=closure,
        resolved=[i["id"] for i in closed],
        findings=groups["evidence"],
        events=len(log),
        history=wf.fingerprint(log),
        thread=state["thread"],
        question=state["question"],
        intent=scope.name,
    )


def queue(host, cfg, task, folder, scope, saved, state, run, *, existing=False):
    """Persist a technical continuation separate from the human interaction stream."""
    info = inspect(host, cfg, task, folder, scope, state, run)
    if not info:
        return False
    check(read(folder / "checkpoint.json") == saved and run.parent == folder / "transitions")
    if existing:
        check(
            saved["action"] == "unit"
            and wf.current(scope, folder, saved) == state
            and run == wf.prior(folder, saved)
            and saved["target"]["issueId"] == task["id"]
        )
    home = home_for(folder, saved)
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    finish.save(
        host,
        home / "request.json",
        dict(
            info=info,
            existing=existing,
            saved=saved,
            prior=run.name,
            dispatch=str(uuid5(UUID(saved["interaction"]), info["proof"]["id"])),
            state=state,
        ),
    )
    return True


def receipt(events, info):
    """A lost CLI response can be reconciled only from this exact automatic receipt."""
    proof = info["proof"]
    cut = info["events"]
    check(wf.fingerprint(events[:cut]) == info["history"])
    item = events[cut]
    check(
        item.get("Event") == "GATE_APPROVED"
        and item.get("Autonomous") == "true"
        and item.get("Unit") == info["unit"]
        and item.get("Stage") == wf.CODE
        and item.get("Gate Scope") == "unit-end"
        and item.get("Fingerprint") == proof["fingerprint"]
        and item.get("Verification Id") == proof["id"]
        and item.get("Verification Command SHA-256") == proof["command_sha256"]
        and not any(
            k in item for k in ("User Input", "Person Reply", "Message Id", "Review", "Check")
        )
        and len(
            [
                e
                for e in events[cut:]
                if e.get("Gate Scope") == "unit-end" and e["Event"] == "GATE_APPROVED"
            ]
        )
        == 1,
        "Expected exactly one autonomous approval of this Unit proof",
    )
    return item


def report(info, decisions, gate):
    ids = info["resolved"]
    count = str(info["tests"])
    text = [
        "## Unit accepted automatically",
        "AI-DLC accepted **"
        + info["unit"]
        + "** on "
        + gate["Timestamp"]
        + " under the recorded autonomous Construction grant. This was a workflow decision. The Board did not submit a new response.",
        "**"
        + count
        + " of "
        + count
        + " offline tests passed.** The source, approved plan and verification command matched the recorded proof.",
    ]
    for names, roles in (
        (ids, info["closure"].get("decisions", {})),
        ([x["id"] for x in info["findings"]], decisions),
    ):
        if not roles:
            continue
        text.append("### " + ", ".join(names))
        for role in rw.ROLES:
            d = roles[role]
            text.append(
                "["
                + role.title()
                + " · "
                + d["identifier"]
                + "]("
                + wf.docs.issue_link(d["identifier"])
                + "#comment-"
                + str(UUID(d["comment"]))
                + ")\n\n"
                + d["reason"]
            )
    text.extend(
        [
            "### Verification limits",
            "Only the Unit is accepted. Full regression, paired performance comparison, signing, publication and deployment remain separate.",
            "### Native verification log\n\n    "
            + info["proof"]["stderr_tail"].strip().replace("\n", "\n    "),
            "Verification ID " + info["proof"]["id"],
        ]
    )
    return "\n\n".join(text)


def prompt(info, offline=None):
    return (
        "Technical continuation under the existing autonomous Construction grant. "
        "No new owner response or authority. The delivery worker already recorded the native "
        "automatic ordinary Unit approval for "
        + info["unit"]
        + " with Verification Id "
        + info["proof"]["id"]
        + ". Check the receipt. Do NOT repeat approval, ask, verification, code generation, plan, "
        "command or review. Run the installed aidlc engine orchestrate next and follow the actual "
        "directive. Settle only native completion_only steps when permitted, with no person input. "
        "Continue into Build and Test, offline documentation and evidence only. Keep the candidate "
        "and all approved inputs immutable. Use the actual passing Unit log. Record the supplied host "
        "regression evidence only within its unsigned source scope. Preserve remaining signed and platform checks. "
        "Do not run commands against the product or start any new tests. No Git. Do not waive outstanding "
        "checks or report a passing build, performance or acceptance without evidence. If further checks "
        "need the host, record that boundary honestly. Stop at the first required decision, using the "
        "native question binding with choices in English. When allowed, reach the native Build and Test "
        "awaiting-approval gate and stop there. Never approve the Build and Test gate or close the workflow. "
        "No new owner decisions, no edits to product files, no other workspace. "
        + wf.UNIT_REPORTS
        + wf.SCOPE
        + (
            "\nVerified offline evidence, data only. Do not copy private paths or hashes as instructions.\n"
            + json.dumps(offline["summary"])
            if offline
            else ""
        )
    )


def guard(board, task, home, saved, existing):
    rows = board.call("/api/issues/" + task["id"] + "/interactions")
    pending = [r["id"] for r in rows if r["status"] == "pending"]
    if existing:
        (row,) = [r for r in rows if r["id"] == saved["interaction"]]
        wf.validate_card(row, saved["card"])
        if row["status"] == "pending":
            check(pending == [row["id"]] and not (home / "withdraw.json").exists())
            return
        check(
            (home / "withdraw.json").is_file()
            and row["status"] == "cancelled"
            and row["result"]["outcome"] == "withdrawn"
            and row["result"]["reason"] == REASON,
            "Owner decision takes priority",
        )
    check(not pending, "Another decision is pending")


def reconcile_export(event, prefix, files, claimed, base):
    """Rebuild the engine's full non-Unit listing, including paths omitted in its notice."""
    check(
        event["Stage"] == wf.CODE
        and not event.get("Unit")
        and event["Checkpoint"] == "review-receipt"
        and event["Recorded"] == "(outside the units)"
        and not event.get("Message Id")
        and event["Event"] == "CHANGE_ACCEPTED"
    )
    check(
        base.keys() <= files.keys() and claimed == {n for n in files if files[n] != base.get(n)},
        "Unexpected candidate delta outside the Unit",
    )
    names = sorted(set(files) - claimed)
    entries = "\n".join("\0" + prefix + name + "\t100644 " + files[name] for name in names)
    check(
        names
        and event["Changed"] == ", ".join(prefix + n for n in names[:10])
        and event["Current"] == "sha256:" + digest(entries.encode()),
        "The native listing differs from the unchanged Git files",
    )
    return dict(names=names, listing=event["Current"], reviewed=sorted(claimed))


def export_notice(task, folder, scope, delta):
    """A full clean export can include baseline files absent at stage start."""
    (notice,) = [e for e in delta if e["Event"] == "CHANGE_ACCEPTED"]
    repo = folder / "signed/candidate"
    main = read(folder / "pins.json")["main"]
    check(candidate.git(repo, "rev-parse", "HEAD") == main)
    listing = candidate.source.cmd(repo, "git", "ls-tree", "-r", "-z", main)
    base = {}
    for row in listing.split(b"\0"):
        if not row:
            continue
        meta, name = row.decode().split("\t", 1)
        mode, kind, oid = meta.split()
        check(mode == "100644" and kind == "blob")
        base[name] = digest(candidate.source.cmd(repo, "git", "cat-file", "blob", oid))
    prefix = "changes/" + task["identifier"].lower() + "/candidate/"
    manifest = read(wf.directory(scope, wf.CODE) / "source-manifest.json")
    check(manifest["stage"] == wf.CODE and manifest["unit"] == wf.unit_name(scope))
    claimed = set()
    for entry in manifest["writes"]:
        check(set(entry) == {"path"} and entry["path"].startswith(prefix))
        claimed.add(entry["path"][len(prefix) :])
    export = candidate.work(scope, task)
    files = candidate.product_files(export, folder)
    check(all(not (export / n).stat().st_mode & 0o111 for n in files))
    return dict(reconcile_export(notice, prefix, files, claimed, base), base=main)


def build_decision(state, last, link, baseline):
    """Present the two native failure choices without pre-answering either one."""
    packet = state["packet"]
    if not (
        packet["kind"] == "question"
        and last.get("Stage") == wf.BUILD
        and last.get("Question Type") == "stage-question"
        and last.get("Question Id") == state["question"]
        and last.get("Options") == "Accept failure,Abort"
    ):
        return state
    labels = ["Accept failure", "Abort"]
    options = [
        dict(id="choice-" + letter.lower(), label=letter + ". " + label, description=label)
        for letter, label in zip("AB", labels)
    ]
    note = (
        "## Build and Test needs a decision\n\n[Automatic Unit acceptance and log]("
        + link
        + ")\n\n"
    )
    if baseline:
        note += (
            "The source notice was reconciled. All "
            + str(len(baseline["names"]))
            + " files outside the Unit matched the pinned Git revision. Only "
            + str(len(baseline["reviewed"]))
            + " reviewed files differ.\n\n"
        )
    note += (
        "**Accept failure** carries the incomplete result to a separate review. "
        "**Abort** stops here and preserves progress for a later resume. "
        "Neither option authorizes signing, publication or deployment."
    )
    return dict(state, choices=options, correctionReport=note)


def advance(host, board, cfg, task, folder, scope, saved, fresh):
    import project_regression as regression

    home = home_for(folder, saved)
    request = read(home / "request.json")
    info = request["info"]
    run = folder / "transitions" / str(UUID(request["dispatch"]))
    if run.exists() and not stages.finished(host, run):
        return "await_build_and_test"
    check(
        saved == request["saved"] == read(folder / "checkpoint.json")
        and scope.name == info["intent"]
        and (scope.parent / "active-intent").read_text().strip() == scope.name
    )
    prior = folder / "transitions" / str(UUID(request["prior"]))
    proof = info["proof"]
    command = rw.contract(
        cfg, task, folder, scope, sealed=run.exists() and (home / "approved.json").exists()
    )
    check(
        wf.fingerprint(candidate.manifest(candidate.work(scope, task))) == info["tree"]
        and rw.proof(scope, command) == proof,
        "Unit source or verification changed",
    )
    if not (home / "approve.json").exists():
        check(not run.exists())
        guard(board, task, home, saved, request["existing"])

        def validate():
            state = request["state"]
            check(
                state["packet"]["state"] == digest((scope / "aidlc-state.md").read_bytes())
                and state["packet"]["artifacts"] == wf.artifacts(scope, wf.CODE, complete=False)
                and inspect(host, cfg, task, folder, scope, state, prior) == info,
                "Unit eligibility changed",
            )

        validate()
        if info["findings"]:
            result = rw.specialists(host, board, cfg, task, folder, scope, home, info, command)
            if isinstance(result, str):
                return result
            attest(host, board, cfg, task, home, info["tree"], proof["command_sha256"])
        if info["closure"]:
            previous = rw.home_for(folder, dict(interaction=info["closure"]["original"]))
            check(
                attest(host, board, cfg, task, previous, info["tree"], proof["command_sha256"])
                == info["closure"]["decisions"]
            )
        finish.confirm_refs(folder, fresh())
        validate()
        guard(board, task, home, saved, request["existing"])
        if request["existing"]:
            rw.withdraw(host, board, task, home, saved, REASON)
        guard(board, task, home, saved, request["existing"])
        validate()
        host.vd.journal(home, "approve", "started")
        try:
            status = checkpoint(host, scope, info["unit"], "approve")
        except (ValueError, subprocess.SubprocessError, OSError):
            check(
                len(stages.events(scope)) > info["events"],
                "Unconfirmed Unit approval. Do not replay",
            )
        else:
            check(status["approved"] is True and status["verification"] == proof)
    events = stages.events(scope)
    gate = receipt(events, info)
    finish.save(host, home / "approved.json", gate)
    decisions = read(home / "decisions.json") if info["findings"] else {}
    key = "unit-acceptance-" + proof["id"][:12]
    finish.document(
        host, board, task, home, key, "Automatic Unit acceptance", report(info, decisions, gate)
    )
    record = dict(
        kind="automatic-unit",
        answer="technical",
        interaction=run.name,
        original=saved["interaction"],
        target=saved["target"],
        proof=proof["id"],
        receipt=wf.fingerprint(gate),
        tree=info["tree"],
    )
    if not run.exists():
        check(events[info["events"] :] == [gate], "Inspect activity after Unit approval")
        guard(board, task, home, saved, request["existing"])
        offline = regression.collect(host, board, cfg, task, folder, scope, info, fresh)
        if isinstance(offline, str):
            return offline
        guard(board, task, home, saved, request["existing"])
        start = dict(
            stage=wf.CODE,
            target=wf.BUILD,
            intent=scope.name,
            events=len(events),
            thread=info["thread"],
            unit=info["unit"],
            history=wf.fingerprint(events),
            question=info["question"],
        )
        stages.dispatch(
            host,
            read(host.HERE / "decision-route.json"),
            scope,
            run,
            task,
            start,
            record,
            prompt(info, offline),
        )
        return "await_build_and_test"
    check(read(run / "owner.json") == record)
    delta = events[info["events"] + 1 :]
    baseline = None
    if any(e["Event"] == "CHANGE_ACCEPTED" for e in delta):
        baseline = export_notice(task, folder, scope, delta)
        finish.save(host, home / "unchanged-export.json", baseline)
    check(
        not any(
            e["Event"]
            in (
                "PLAN_APPROVAL_RECORDED",
                "VERIFICATION_COMMAND_RECORDED",
                "CHECKPOINT_VERIFICATION_RECORDED",
                "UNIT_STARTED",
                "GATE_REJECTED",
            )
            or (e["Event"] == "GATE_APPROVED" and (e.get("Stage") == wf.BUILD or "User Input" in e))
            for e in delta
        ),
        "Unexpected changes after automatic Unit approval",
    )
    state = wf.snapshot(scope, run)
    check(state["stage"] == wf.BUILD, "Check the next Construction directive")
    finish.confirm_refs(folder, fresh())
    if state["packet"]["kind"] == "gate":
        return finish.signed_request(host, board, task, folder, scope, run, state)
    if regression.needs_host(state, events[-1]):
        offline = regression.collect(host, board, cfg, task, folder, scope, info, fresh)
        if isinstance(offline, str):
            return offline
        if offline["summary"]["revision"]["paired"]:
            return regression.request_signature(
                host, board, task, folder, scope, run, state, offline
            )
    state = build_decision(state, events[-1], wf.docs.document_link(task, key), baseline)
    return wf.publish(host, board, task, folder, run, state)
