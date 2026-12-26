# SPDX-FileCopyrightText: 2026 EPAM Systems, Inc.
# SPDX-License-Identifier: MIT
"""Attest a native stop, collect delegated opinions and deliver a reviewed tree."""

import json
import os
from pathlib import Path
import re
import subprocess
import time

import project_candidate as candidate
import project_change as change
import project_delegated as delegated
import project_feedback as feedback
import project_handoff as handoff
import project_roles as roles
import project_stages as stages
import vision_decision_host as assessor
import vision_recheck as monitor
import vision_workflow as workflow
from vision_execution import check, digest, read


def proposal(pins, text, request, *, legacy=False):
    """Select exactly three reviewed, absent files under the registered component."""
    handoff.admission(text, request)
    trace = request["related"]
    component = trace["component"]
    if change.intake.automated(request):
        profile = change.profiles.pinned(pins)
        check(change.profiles.component(profile, component)["entry"] == pins["entry"])
        paths = change.intake.verified_addition(profile, request)
    else:
        paths = handoff.project_scope.addition_files(text, pins["entry"], trace)
    candidate.allowed(pins, paths)
    check(not {p.casefold() for p in paths}.intersection(p.casefold() for p in pins["existing"]))
    if not change.intake.automated(request):
        check(all(name in request["brief"]["acceptance"] for name in paths))
    module, test, doc = paths
    selected = dict(
        component=component,
        base=pins["main"],
        operation="add-module",
        files=[module, test, doc],
        anchor="",
        requirements=trace["requirements"],
        target="Add " + module,
        references=[
            p
            for p in (
                f"tests/test_{component.lower()}.py",
                "tests/test_protocol.py",
                str(Path(module).with_name("core.py")),
            )
            if p in pins["files"]
        ],
    )
    if change.intake.automated(request) and not legacy:
        # Use the same reviewed module and component dependencies at every handoff.
        spec = change.profiles.component(profile, component)
        (topic,) = change.intake.topics(profile, text)
        focus = Path(spec["entry"]).with_name(profile["intake"][topic]["module"] + ".py")
        runtime = str(focus.with_name("runtime.py"))
        required = [
            str(focus),
            *spec["references"],
            spec["entry"],
            "common/vision_common/protocol.py",
            profile["testRoot"] + "/fixtures.py",
            *selected["references"],
        ]
        if runtime in pins["files"]:
            required.append(runtime)
        selected["references"] = list(dict.fromkeys(required))
        check(all(p in pins["files"] for p in required), "Incomplete project reference set")
        check(not set(required).intersection(paths), "Read-only source overlaps proposed files")
    return selected


def references(run, selected):
    """Bind the complete read-only packet to the checked Git snapshot before any role runs."""
    data = {}
    for path in selected["references"]:
        change.profiles.path(path)
        check(path in run.files and path in run.pins["files"], "Missing project reference")
        check(
            digest(run.files[path].encode()) == run.pins["files"][path], "Changed project reference"
        )
        data[path] = run.files[path]
    check(
        sum(len(feedback.page_text(k + "\n" + v)) for k, v in data.items()) <= 28,
        "Project references leave no room for technical rework",
    )
    return data


def verify_native(scope):
    if stages.plan(scope)[0] == "-":
        import project_questions

        return project_questions.capture(scope)
    stage, next_stage, qid, thread, record = stages.native_gate(scope)
    check(stage == workflow.STAGE and next_stage == "user-stories")
    events = stages.events(scope)
    check(events[-1]["Event"] == "STAGE_AWAITING_APPROVAL")
    check(
        not any(e["Event"] in {"GATE_APPROVED", "GATE_REJECTED", "WORKFLOW_PARKED"} for e in events)
    )
    requested, reviewed = [
        e
        for e in events
        if e.get("Request Id") == record["request_id"]
        and e["Event"] in {"REVIEW_REQUESTED", "REVIEW_COMPLETED"}
    ]
    check(
        record["reviewer"]
        == reviewed["Reviewer"]
        == requested["Reviewer"]
        == "aidlc-product-lead-agent"
    )
    check(record["verdict"] == "READY" and reviewed["Review Verdict Dictated"] == "no")
    check(
        requested["Artifact Fingerprint"]
        == reviewed["Artifact Fingerprint"]
        == reviewed["Request Fingerprint"]
        == record["artifact_fingerprint"]
    )
    docs = stages.files(scope, stage)
    check(docs.get("requirements.md") and docs.get("requirements-analysis-questions.md"))
    trace = json.loads(docs["traceability.json"])
    check(trace["stage"] == stage and trace["ids"])
    folder = scope / "inception" / stage
    for note in sorted((folder / "reviews").glob("review-*.md")):
        check(note.resolve() == note and 0 < note.stat().st_size <= 65000)
        docs[str(note.relative_to(folder))] = note.read_text()
    check(any(k.startswith("reviews/") for k in docs))
    return dict(
        events=events,
        state=digest((scope / "aidlc-state.md").read_bytes()),
        stage=stage,
        question=qid,
        session=thread,
        review=record,
        native={k: digest(v.encode()) for k, v in docs.items()},
    )


def pause(run):
    """Only the conductor parks. Never answer, confirm, waive or approve an Inception gate."""
    path = run.native / "before.json"
    scope = run.scope
    if not path.exists():
        run.save(path, verify_native(scope))
    before = read(path)
    check(workflow.current(run.ws) == scope)
    if stages.events(scope) == before["events"]:
        check(verify_native(scope) == before)
        root = run.host.ROOT / "aidlc-host"
        env = dict(
            HOME=str(Path.home()),
            PATH=str(root / "bin") + ":" + os.environ["PATH"],
            AIDLC_INSTALL_ROOT=str(root / "install"),
            AIDLC_BIN_DIR=str(root / "bin"),
            TMPDIR=os.environ.get("TMPDIR", str(run.native)),
            AIDLC_UNATTENDED="1",
        )
        run.host.vd.journal(run.native, "park", "started")
        result = subprocess.run(
            [root / "bin/aidlc", "engine", "orchestrate", "park"],
            env=env,
            cwd=run.ws,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=60,
            check=True,
        )
        run.save(run.native / "park-result.json", json.loads(result.stdout))
    now = stages.events(scope)
    check((run.native / "park.json").exists() and now[:-1] == before["events"])
    proof = dict(
        event=now[-1],
        history=change.fingerprint(now),
        state=digest((scope / "aidlc-state.md").read_bytes()),
        native=before["native"],
    )
    if before["review"].get("kind") == "delegated-clarification":
        proof["clarification"] = before["review"]
    handoff.parked(scope, proof)
    run.host.audit(scope.name, "Parked without owner decision")
    return run.save(run.native / "parked.json", proof), before["review"]


def publish(run, key, title, body):
    check(not re.search("[\u0400-\u04ff]", body))
    path = run.native / "documents" / key
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    check(path.resolve() == path)
    run.host.report(run.board, run.ipath, key, title, body, path)
    return read(path / "document.json")


def authority(run, *, legacy=False):
    """Keep the original delivery request and analysis assignment independently verifiable."""
    owner = run.board.call(run.chat + "/comments/" + run.original["id"])
    check(
        owner["body"] == run.text
        and owner.get("clientRequestId") == run.original.get("clientRequestId")
    )
    check(
        owner["authorUserId"] == run.board.user == run.cfg["owner"]
        and not owner.get("authorAgentId")
    )
    check(
        owner["issueId"] == run.cfg["chat"]
        and not owner.get("deletedAt")
        and not owner.get("createdByRunId")
    )
    check(owner["updatedAt"] == owner["createdAt"] and not owner.get("onBehalfOfUserId"))
    check(not owner.get("derivedAuthorAgentId") and owner.get("authorType", "user") == "user")
    check(
        run.message["id"] == run.request["message"] and run.message["body"] == run.request["text"]
    )
    if run.original["id"] != run.message["id"]:
        check(owner["id"] in run.message["body"] and owner["createdAt"] < run.message["createdAt"])
        check(run.message["body"].split("\n\n")[0] == run.text.split("\n\n")[0])
    check(len({run.cfg[k] for k in ("agent", "lead", "engineer", "qa", "reviewer")}) == 5)
    if not change.intake.automated(run.request):
        check(run.request["brief"]["replyLanguage"] == "English")
    return proposal(run.pins, run.text, run.request, legacy=legacy)


def coordinator(run, task, selected, report, design, review, previous):
    """The technical verdict cannot authorize a signature, deployment or native transition."""
    cfg = dict(run.cfg, parent=task["id"], label=task["identifier"])
    brief = dict(
        checkpoint="project-clarification",
        stage=selected["component"] + " offline module handoff",
        policy={"authority": "owner", "action": "verify_records", "reviewClear": False},
        originRun=task["originRunId"],
        assignment=task["description"],
        requestReference=run.original["id"],
        selection=selected,
        originalMeaning="New offline helper as specified in the acceptance criteria. Separate delegated "
        "delivery with technical decisions by agents, owner DCO on the exact change, independent signed "
        "checks and a single draft. The analysis-only instruction applies to the now parked native intent.",
        trace=run.request["related"],
        revision=report["revision"],
        design=design,
        review=review["body"],
        lead=run.lead["reason"],
        previous=previous,
        openWork=run.pins["openWork"],
        references=references(run, selected)
        if change.intake.automated(run.request)
        else {k: run.files[k] for k in ("common/vision_common/protocol.py", "tests/fixtures.py")},
        mission="Assess only the technical readiness of the separate offline addition, using the "
        "registered scope, actual validator, trace and review. Address each advisory finding. "
        "The original request is available in your chat at requestReference. Check any disputed "
        "paraphrase against it. Earlier review findings are challenges, never new owner mandates. "
        "Keep delegated technical choices separate from owner approvals. "
        "Are the original behavior, measurable checks and design sufficient for offline engineering? "
        "Describe any concrete technical gaps. This is a technical assessment only. Do not approve "
        "a native gate, answer for the owner, claim test success, grant DCO or publish anything.",
    )
    here = run.native / ("assessment-" + change.fingerprint(brief)[:16])
    here.mkdir(mode=0o700, exist_ok=True)
    run.save(here / "brief.json", brief)
    result = handoff.wait(
        lambda: assessor.assignment(run.host, run.board, cfg, here, "agent", brief), 600
    )
    check(result["agent"] == cfg["agent"])
    return result


def returned_design(reviews, proof, decision):
    """Bind the preceding rejections without turning either into an approval."""
    return dict(
        kind="returned-design",
        findings=reviews,
        proof=change.fingerprint(proof),
        decision=change.fingerprint(decision),
    )


def design_inputs(run, task, selected, requirement, review, *, legacy=False):
    """Use a shared source packet. Reconstruct older inputs only to verify saved receipts."""
    return dict(
        assignment=task["description"],
        scope=selected,
        trace=run.request["related"],
        requirement=requirement,
        findings=review["body"],
        lead=run.lead["reason"],
        openWork=run.pins["openWork"],
        earlier=[],
        source=references(run, selected)
        if not legacy and change.intake.automated(run.request)
        else {
            k: run.files[k]
            for k in ("common/vision_common/protocol.py", "tests/fixtures.py", run.pins["entry"])
        },
    )


def with_source(evidence, message, original, delegated):
    """Keep the original intent distinct from an agent's expanded acceptance examples."""
    return dict(
        evidence,
        originalRequest=dict(messageId=message, text=original),
        interpretation=(
            "The original request is primary evidence of intent. The English assignment is a "
            "Coordinator paraphrase. Preserve every requested outcome, test and scope limit. "
            "Do not turn wording added by an agent into a new owner restriction. Reconcile "
            "each review finding against the original. Distinguish the requested behavior "
            "on supported input from validation of unsupported input. No new permissions. "
            "Report any real conflict with the original, existing contracts or risk limits."
        ),
        decisionSource=(
            "The requirement and findings are a reviewed Paperclip technical decision. "
            "Apply it within scope. The native question remains unanswered. A reviewer "
            "may challenge any decision with evidence. A reviewer cannot make a new "
            "owner requirement by calling a technical question an owner decision."
            if delegated
            else "Native requirements and independent review."
        ),
    )


def attest_source_return(run, task, selected, park):
    """Reconstruct a completed, unsigned review that used the earlier partial source set."""
    root = run.native
    check("clarification" in park and not any(root.glob("assessment-*")))
    check({d.name for d in root.glob("refinement-*")} == {"refinement-0"})
    for home in (root, root / "refinement-0"):
        directory = home / "roles"
        check(directory.resolve() == directory and len(list(directory.iterdir())) == 6)
    old = proposal(run.pins, run.request["text"], run.request, legacy=True)
    check(dict(old, references=selected["references"]) == selected)
    packet = references(run, selected)
    check(set(old["references"]) < set(packet), "No additional verified references")
    check(
        not any((root / k).exists() for k in ("transfer.json", "reservation.json", "binding.json"))
    )
    import project_questions

    decision = project_questions.decide(run, task, old, park, park["clarification"], verify=True)
    history = with_source(
        design_inputs(run, task, old, decision["requirement"], decision, legacy=True),
        run.request["message"],
        run.request["text"],
        True,
    )
    check(set(history["source"]) < set(packet))
    first, proof = roles.design(run, history, verify=True, first_return=True)
    last, proof = roles.revise(run, history, first, proof, verify=True)
    check(
        not {r["session"] for r in proof.values()}.intersection(
            r["session"] for r in decision["proof"]
        )
    )
    added = sorted(set(packet) - set(history["source"]))
    check(
        any(Path(name).name in last["review"] for name in added),
        "No missing reference identified by the reviewer",
    )
    receipt = dict(
        returned_design([first["review"], last["review"]], proof, decision),
        addedReferences={name: run.pins["files"][name] for name in added},
        packet=change.fingerprint(packet),
    )
    return receipt, decision, last, proof


def technical(run, task, selected, park, review):
    returned = getattr(run, "design_return", None)
    correction = None
    folder = run.scope / "inception" / workflow.STAGE
    inputs = run.ws / "inputs" / task["identifier"].lower()
    check((inputs / "coordinator.md").read_text() == task["description"])
    check(all((inputs / "source" / k).read_text() == v for k, v in run.files.items()))
    if "clarification" in park:
        import project_questions

        if returned and "addedReferences" in returned:
            receipt, review, last, proof = attest_source_return(run, task, selected, park)
            check(receipt == returned)
            correction = last, proof
        elif returned:
            old = proposal(run.pins, run.text, run.request, legacy=True)
            review = project_questions.decide(run, task, old, park, review, verify=True)
            earlier, receipts = roles.design(
                run,
                design_inputs(run, task, old, review["requirement"], review, legacy=True),
                verify=True,
            )
            check(returned == returned_design(earlier, receipts, review))
        else:
            review = project_questions.decide(run, task, selected, park, review)
        handoff.parked(run.scope, park)
        requirement = review["requirement"]
        title = "Technical clarification and delegated requirements"
        heading = (
            "## Native question preserved without an owner answer\n\n"
            "Native analysis stopped before review. The architect and product agent "
            "resolved the technical question in Paperclip. The independent product lead "
            "reviewed their requirements. No native approval or signature was granted.\n\n"
        )
    else:
        requirement = (folder / "requirements.md").read_text()
        title = "Native requirements and independent review"
        heading = (
            "## Native analysis · paused\n\nThe native review remains on record. No owner approval was "
            "recorded. Technical decisions appear separately in the delegated design.\n\n"
        )
    report = publish(
        run,
        "requirements-analysis",
        title,
        heading + requirement + "\n\n---\n\n" + review["body"],
    )
    evidence = with_source(
        design_inputs(run, task, selected, requirement, review),
        run.original["id"],
        run.text,
        "clarification" in park,
    )
    if returned:
        evidence["earlier"].append(returned)
    revision = getattr(run, "refinement", None)
    arbitration = getattr(run, "engineering_pin", None)
    if arbitration:
        import project_escalation

        ruling = project_escalation.verified_return(
            run, task, selected, park, evidence, arbitration
        )
    revised = None
    for _ in range(2):
        if arbitration:
            design, proof = project_escalation.resolve(run, evidence, *ruling)
        elif correction:
            design, proof = roles.revise(run, evidence, *correction)
            correction = None
        elif revision:
            check(returned and "clarification" in park)
            original = dict(
                evidence, **design_inputs(run, task, old, requirement, review, legacy=True)
            )
            original["earlier"] = [returned]
            prior, receipts = roles.design(run, original, verify=True, correct=True)
            check(change.fingerprint(receipts) == revision)
            design, proof = roles.revise(run, evidence, prior, receipts)
            revision = None
        else:
            design, proof = roles.design(run, evidence, correct="clarification" in park)
        if "revised-requirements" in design:
            check("clarification" in park)
            review = dict(review, requirement=design["revised-requirements"], body=design["review"])
            evidence.update(requirement=review["requirement"], findings=review["body"])
            revised = review["requirement"]
        elif revised:
            design = {"revised-requirements": revised, **design}
        work = roles.project_team.work_record(
            proof, review.get("proof", []) if "clarification" in park else []
        )
        handoff.parked(run.scope, park)
        verdict = coordinator(run, task, selected, report, design, review, evidence["earlier"])
        if (
            verdict["answers"]["assessment"] == "verified"
            and verdict["route"] == "return_to_project"
        ):
            break
        if verdict["answers"]["assessment"] != "technical_gap":
            check(verdict["route"] == "escalate")
            roles.stop_review(
                run,
                "Coordinator review",
                "owner",
                "\n\n".join(str(value) for value in verdict["answers"].values()),
                "Coordinator escalated a conflict",
            )
        evidence["earlier"].append(verdict)
    else:
        roles.stop_review(
            run,
            "Coordinator review",
            "technical",
            "\n\n".join(str(value) for value in verdict["answers"].values()),
            "Coordinator returned unresolved technical findings",
        )
    details = "\n\n".join(
        "## " + k.replace("-", " ").title() + "\n\n" + body for k, body in design.items()
    )
    decision = "\n\n".join(v for k, v in verdict["answers"].items() if k != "assessment")
    if arbitration:
        lead = arbitration["engineeringDecision"]
        decision = (
            f"[Engineering Lead decision](/SDV/issues/{lead['identifier']}#comment-{lead['comment']})"
            + "\n\n"
            + decision
        )
    note = (
        (
            "## Current requirements\n\nThe reviewed technical revision below supersedes "
            "the initial delegated summaries. The original owner request and native history "
            "remain unchanged.\n\n"
            if "revised-requirements" in design
            else ""
        )
        + "## Technical decision\n\n[Coordinator assessment](/SDV/issues/"
        + verdict["identifier"]
        + "#comment-"
        + verdict["comment"]
        + ") · [Requirements evidence](/SDV/issues/"
        + task["identifier"]
        + "#document-requirements-analysis)\n\n"
        + decision
        + "\n\nThese advisory sessions used the installed AI-DLC roles and methods outside "
        "the parked native intent. No native approval, DCO or release is recorded.\n\n"
        + details
        + work
    )
    doc = publish(run, "delegated-design", "Delegated engineering decisions and design", note)
    routing = dict(design=proof, coordinator=verdict, requirement=report, document=doc)
    if arbitration:
        routing["engineeringDecision"] = arbitration["engineeringDecision"]
    if change.intake.automated(run.request):
        routing["readOnlySources"] = {
            name: run.pins["files"][name] for name in selected["references"]
        }
    if returned:
        routing["priorDesign"] = returned
    if "clarification" in park:
        routing["clarification"] = read(run.native / "clarification/decision.json")
        if "revised-requirements" in design:
            routing["revisedRequirements"] = design["revised-requirements"]
    return routing, design


def registration(run, task, selected, design, routing):
    brief = run.request["brief"]
    trace = ", ".join(
        item
        for name in ("useCases", "requirements", "testCases")
        for item in run.request["related"][name]
    )
    label = Path(selected["files"][0]).stem.replace("_", " ")
    subject = selected["component"].lower() + ": add an offline " + label + " helper"
    check(len(subject) <= 72)
    summary = (
        "Add a standalone offline "
        + label
        + " helper for "
        + selected["component"]
        + " diagnostics. Preserve existing behavior and interfaces. Trace "
        + trace
        + "."
    )
    boundary = (
        "The native analysis is parked without an owner decision. "
        "This separate Paperclip assignment implements the owner's original offline request. "
        "The coordinator verified technical readiness in "
        + routing["coordinator"]["identifier"]
        + ". Only the three new files below are authorized. Do not edit any existing file. "
        "No sign-off, network, publication, equipment, build or deployment by the engineer. "
        "Follow the reviewed validation and error contract. Reuse existing validators only "
        "when compatible with it. Include an English public docstring and SPDX "
        "headers in both Python files. Use the existing offline unittest framework and fixtures. "
        "Include an assertion failure on unchanged source before the first function import. "
        "Document the user story, requirement, design, implementation, test steps, expected results, "
        "recovery and limitations in English. Trace " + trace + "."
    )
    if "clarification" in routing:
        table = routing.get("revisedRequirements", routing["clarification"]["requirement"])
    else:
        native = (run.scope / "inception" / workflow.STAGE / "requirements.md").read_text()
        table = "\n".join(line for line in native.splitlines() if line.startswith("|"))
    check(len(table) <= 12500)
    acceptance = "\n\n".join(
        [
            boundary,
            brief["acceptance"],
            design["functional-design"],
            "Apply the proposed checks within this scope, including identity and side effects. "
            "Use only synthetic Python tests, no real services. Keep the four-field JSON under "
            "14000 characters. Prefer compact data-driven subtests.",
            table,
        ]
    )
    scope = dict(
        selected,
        owner=run.cfg["owner"],
        chat=run.cfg["chat"],
        project=run.cfg["project"],
        clientRequestId=delegated.request_key(run.message),
        message=run.message["id"],
        originRun=run.request["run"],
        request=run.message["body"],
        authorization=run.original["id"],
        replyLanguage=brief["replyLanguage"],
        route="offline-addition",
        limit="draft",
        draftAuthorized=True,
        subject=subject,
        summary=summary,
        acceptance=acceptance,
        rationale=[
            "Diagnostic consumers need a consistent reading of a validated message without changing the running service.",
            summary,
            "Exercise the offline contract with synthetic messages and compare the unchanged baseline with the candidate. Hardware and deployment are outside this change.",
        ],
    )
    original = change.origin(run.original)
    if "readOnlySources" in routing:
        scope["readOnlySources"] = routing["readOnlySources"]
    note = (
        "## Offline addition\n\n"
        + original
        + " · [Delegated design](/SDV/issues/"
        + task["identifier"]
        + "#document-delegated-design)\n\n"
        + summary
        + "\n\n"
        + acceptance
        + "\n\n## Files at "
        + scope["base"]
        + "\n\n"
        + "\n".join("- " + name for name in selected["files"])
        + "\n\nOnly an exact-change DCO can authorize signing. Fresh tests, QA and separate review "
        "of that commit are required before one draft PR. No merge or deployment."
    )
    doc = publish(run, "offline-scope", "Offline change and acceptance criteria", note)
    bound = dict(
        parent=task["id"],
        source=run.request["message"],
        scope=scope,
        inputs=change.fingerprint(run.pins),
    )
    policies = {row["policy"] for row in routing["design"].values() if "policy" in row}
    if policies:
        check(len(policies) == 1, "Different team policies in the same design")
        bound["teamPolicy"] = policies.pop()
    return doc, bound


def claim(run):
    """Own only this issue until a sealed precommit review can be handed to the installed worker."""
    receipt = run.native / "reservation.json"
    flag = run.folder / "hold.json"
    run.save(
        receipt,
        dict(
            reason="Dedicated offline handoff in progress",
            parent=run.folder.name,
            message=run.message["id"],
            intent=run.scope.name,
        ),
    )
    if not flag.exists():
        os.link(receipt, flag)
    check(flag.samefile(receipt))
    # Drain any poll that read the backlog before the reservation became visible.
    status = run.host.HERE / "log/status.json"
    stamp = read(status)["time"]
    handoff.wait(lambda: read(status)["time"] > stamp and read(status)["state"] == "ready", 120)
    check(flag.samefile(receipt))
    return flag, receipt


def verified_documents(run, record):
    for key, name in (
        ("requirements-analysis", "requirement"),
        ("delegated-design", "document"),
        ("offline-scope", "scope"),
    ):
        data = run.board.call(run.ipath + "/documents/" + key)
        check(
            record[name]
            == dict(
                document=data["id"],
                revision=data["latestRevisionId"],
                digest=digest(data["body"].strip().encode()),
            )
        )


def prepare(run, record, bound):
    """Reconcile the reservation on restart. Never create or consume an owner interaction here."""
    host, board, cfg, folder = run.host, run.board, run.cfg, run.folder
    scope = bound["scope"]
    root = delegated.location(host, scope["clientRequestId"])
    flag, receipt = claim(run)
    check(not (root / "dco.json").exists() and not (folder / "unsigned/decision.json").exists())
    verified_documents(run, record)
    check(not board.call(run.ipath + "/interactions"))
    handoff.parked(run.scope, record["park"])
    import project_recovery

    def available():
        return project_recovery.idle(host, board, cfg, board.call(run.ipath), folder)

    task = handoff.wait(available)
    monitor.schedule(host, board, task, folder, delegated=True)
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    run.save(root / "scope.json", scope)
    run.save(root / "bound.json", bound)
    run.save(folder / "delegated.json", bound)
    prior = None
    deadline = time.monotonic() + 1800
    while time.monotonic() < deadline:
        check(flag.samefile(receipt) and not (root / "dco.json").exists())
        check(not (folder / "checkpoint.json").exists())
        task = board.call(run.ipath)
        check(task["status"] == "in_review" and not task.get("activeRecoveryAction"))
        feedback.reconcile_window(host, task, folder)
        observed = workflow.monitored_parent(host, board, task, folder)
        check(
            workflow.verified(board, cfg, run.draft, run.project, observed, observing=True)
            == run.request
        )
        rows = board.call(
            "/api/companies/" + cfg["company"] + "/issues?projectId=" + cfg["project"]
        )
        state = delegated.advance(
            host,
            board,
            cfg,
            run.project,
            task,
            folder,
            rows,
            run.request,
            run.draft,
            precommit_only=True,
        )
        if state == "engineering" and any(folder.glob("route-notice-reserved-*.json")):
            project_recovery.queue(
                host,
                folder,
                "resumed",
                "The offline handoff resumed from the accepted design. Engineering is in progress. "
                "The original request and reviews remain in effect. No owner decision was recorded.",
            )
        if state != prior:
            host.audit(task["identifier"], state)
            prior = state
        if state == "await_authority":
            break
        time.sleep(3)
    else:
        raise TimeoutError("Offline review incomplete")
    check(not board.call(run.ipath + "/interactions"))
    selected = authority(run)
    check(selected == {k: scope[k] for k in selected})
    check(workflow.current(run.ws) == run.scope)
    handoff.parked(run.scope, record["park"])
    verified_documents(run, record)
    check(workflow.sources(host, cfg, run.draft, run.project, scope["component"])[0] == run.pins)
    work = feedback.current(folder)
    seal = candidate.seal_export(host, work / "export", work)
    check(sorted(scope["files"]) == seal["names"])
    for role in ("qa", "reviewer"):
        result = read(work / "unsigned" / (role + "-verdict.json"))
        check(result["agent"] == cfg[role] and result["decision"] == "pass")
    tests = read(work / "unsigned/qa-result.json")["summary"]
    check(tests["revision"] == seal["tree"] and tests["passed"] is True)
    run.save(
        run.native / "released.json",
        dict(
            binding=record["registration"],
            tree=seal["tree"],
            ownerDecision=False,
            destination="installed-worker",
        ),
    )
    check(flag.samefile(receipt) and not (root / "dco.json").exists())
    flag.unlink()
    host.audit(task["identifier"], "Reviewed tree returned to the installed DCO worker")


def deliver(run):
    """Move from a verified pause to the standard unsigned review and owner DCO boundary."""
    task = run.board.call(run.ipath)
    selected = authority(run)
    if change.intake.automated(run.request):
        packet = references(run, selected)
        inspection = read(run.folder / "briefing.json")["inspectionSources"]
        check(
            inspection and all(packet.get(k) == v for k, v in inspection.items()),
            "Missing reviewed source",
        )
    parked, review = pause(run)
    if "clarification" in parked:
        import project_recovery

        project_recovery.queue(
            run.host,
            run.folder,
            "clarification",
            "Native Requirements Analysis paused with a technical question. The original owner "
            "request and project review are preserved. The architect, product agent and independent "
            "reviewer are checking it separately. No owner action is needed at this point.",
        )
    routing, design = technical(run, task, selected, parked, review)
    if "clarification" in parked:
        project_recovery.queue(
            run.host,
            run.folder,
            "reviewed",
            "The team resolved the technical question. See [the decision and review]("
            + "/SDV/issues/"
            + task["identifier"]
            + (
                "#document-delegated-design). "
                if "revisedRequirements" in routing
                else "#document-requirements-analysis). "
            )
            + "Engineering and offline checks follow. DCO is still required before a commit.",
        )
    doc, bound = registration(run, task, selected, design, routing)
    record = dict(
        routing,
        scope=doc,
        park=parked,
        registration=change.fingerprint(bound),
        origin=run.original["id"],
        analysis=run.message["id"],
        authorizesSignOff=False,
        authorizesMerge=False,
        authorizesDeployment=False,
    )
    run.save(run.native / "transfer.json", record)
    run.save(run.native / "binding.json", bound)
    run.refresh()
    prepare(run, record, bound)
