# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Relay a human decision through one offline inception step in its original session."""

import json
import os
from pathlib import Path
import re
import subprocess
from uuid import UUID

import project_change as change
import project_documents as documents
from project_documents import PLAN, PLAN_FILE, STAGES
import vision_checkpoint as watch
import vision_relay as relay
from vision_execution import check, digest, read

RUNNING = {}


def handles(saved):
    """Leave answer proposals, old routes and later construction work to their owners."""
    key = saved.get("target", {}).get("key")
    if saved.get("kind") == "workflow":
        return saved.get("stage") in documents.EXTENDED
    return saved.get("kind") in (None, "stage", "plan") and (
        key in STAGES or (key == PLAN and saved.get("kind") == "plan")
    )


def events(scope):
    (file,) = (scope / "audit").glob("*.md")
    check(file.resolve() == file)
    return [
        dict(re.findall(r"^\*\*([^*\n]+)\*\*: (.*)$", row, re.M))
        for row in file.read_text().split("\n---\n")
        if "**Event**: " in row
    ]


def plan(scope):
    state = (scope / "aidlc-state.md").read_text()
    steps = re.findall(r"^- \[(.)\] ([\w-]+) — EXECUTE$", state, re.M)
    check(steps and len({stage for _, stage in steps}) == len(steps))
    (active,) = [i for i, (flag, _) in enumerate(steps) if flag in ("?", "-", "R")]
    check(all(flag == "x" for flag, _ in steps[:active]))
    check(all(flag == " " for flag, _ in steps[active + 1 :]))
    flag, stage = steps[active]
    check(stage in STAGES, "Unregistered native stage")
    if active + 1 == len(steps):
        check(stage == "build-and-test", "Unexpected end of stage plan")
        return flag, stage, "none"
    return flag, stage, steps[active + 1][1]


def files(scope, stage):
    home = scope / "inception" / stage
    names = [
        *STAGES[stage][1],
        "traceability.json",
        "stage-evidence.md",
        stage + "-questions.md",
    ]
    data = {}
    for name in names:
        file = home / name
        if file.exists():
            check(file.resolve() == file and file.is_file() and file.stat().st_size <= 130000)
            data[name] = file.read_text()
    return data


def native_gate(scope):
    """Bind the plan, current gate and review to native evidence, including the session."""
    flag, stage, successor = plan(scope)
    check(flag == "?", "Native stage is not waiting for approval")
    log = events(scope)
    relevant = [
        e
        for e in log
        if e["Event"]
        in (
            "STAGE_AWAITING_APPROVAL",
            "STAGE_STARTED",
            "STAGE_COMPLETED",
            "GATE_APPROVED",
            "GATE_REJECTED",
            "STAGE_REVISING",
            "QUESTION_SHOWN",
        )
    ]
    held = relevant[-1]
    check(held["Event"] == "STAGE_AWAITING_APPROVAL" and held["Stage"] == stage)
    check(held["Next Stage"] == successor and held["Question Type"] == "gate")
    check(
        held["Open Decisions"] == "0"
        and "=passed" in held["Sensor State"]
        and "=failed" not in held["Sensor State"]
    )
    question = held["Question Id"]
    check(re.fullmatch(r"[a-zA-Z0-9_-]+", question))
    thread = str(UUID(held["Question Chat"]))
    review = next(
        (e for e in reversed(log) if e["Event"] == "REVIEW_COMPLETED" and e.get("Stage") == stage),
        None,
    )
    check(
        review and log.index(review) < log.index(held),
        "Missing independent native review",
    )
    path = scope / review["Review Record"]
    check(
        path.resolve() == path
        and path.is_relative_to(scope / ".aidlc-engine/reviews" / stage / "stage")
    )
    check("sha256:" + digest(path.read_bytes()) == review["Review Record Digest"])
    record = read(path)
    check(
        record["stage"] == stage
        and record["request_id"] == review["Request Id"]
        and record["body"]
        and record["verdict"] == review["Verdict"]
    )
    return stage, successor, question, thread, record


def gate(scope):
    """Apply the registered document requirements for a human decision."""
    stage, successor, question, thread, record = native_gate(scope)
    if stage in ("requirements-analysis", "user-stories"):
        packet = watch.load_packet(scope, stage)
        check(
            not packet["missing"]
            and packet["latestNativeRecord"]["request"] == record["request_id"]
        )
        if stage == "user-stories":
            # The legacy checkpoint reader only includes stories.md. Bind both
            # documents shown to the project reviewer to this decision.
            personas = files(scope, stage).get("personas.md")
            check(personas, "Missing User Stories personas")
            packet["artifacts"]["personas.md"] = personas
    else:
        artifacts = files(scope, stage)
        check(
            all(
                artifacts.get(n)
                for n in (*STAGES[stage][1], "traceability.json", "stage-evidence.md")
            )
        )
        packet = dict(
            stage=STAGES[stage][0],
            checkpoint=stage,
            intent=scope.name,
            artifacts=artifacts,
            latestNativeRecord=dict(
                request=record["request_id"],
                time=record["recorded_at"],
                body=record["body"],
                recorded=record["verdict"],
            ),
            nextStage=successor,
            gate=question,
            thread=thread,
        )
    return dict(stage=stage, next=successor, question=question, thread=thread, packet=packet)


def proposal(scope, run, thread):
    """A decomposition proposal is an intermediate decision, never a stage acceptance."""
    flag, stage, successor = plan(scope)
    check(
        flag in ("-", "R") and stage == "units-generation",
        "Inspect the new native question",
    )
    body = (run / "native.md").read_text().strip()
    check(
        re.search(r"approve\s+(?:the\s+)?plan", body, re.I)
        and re.search(r"revis(?:e|ion)|request changes", body, re.I),
        "Expected an explicit unit plan decision",
    )
    packet = dict(
        intent=scope.name,
        stage=stage,
        thread=thread,
        proposal=body,
        artifacts=files(scope, stage),
        audit=digest(next((scope / "audit").glob("*.md")).read_bytes()),
    )
    return dict(
        stage=stage,
        next=successor,
        thread=thread,
        packet=packet,
        question="plan-" + change.fingerprint(packet)[:24],
    )


def request(scope, folder, saved):
    if saved.get("kind") == "plan":
        prior = folder / "transitions" / str(UUID(saved["fromInteraction"]))
        state = proposal(scope, prior, read(prior / "launch.json")["thread"])
    else:
        state = gate(scope)
    check(
        state["question"] == saved["question"]
        and change.fingerprint(state["packet"]) == saved["packet"],
        "Native checkpoint changed",
    )
    check(saved["target"]["key"] == (PLAN if saved.get("kind") == "plan" else state["stage"]))
    return state


def event_key(parent, question, replaces=None):
    """A refreshed presentation has its own identity without changing the native question."""
    key = "change-" + parent + "-" + question
    return key + "-refresh-" + str(UUID(replaces)) if replaces else key


def decision_rows(rows, saved):
    """Paperclip can display the new target on an expired card. Check its original revision."""
    if "replaces" not in saved:
        return rows
    (old,) = [row for row in rows if row["id"] == saved["replaces"]]
    stale = old["result"]["staleTarget"]
    check(
        old["status"] == "expired"
        and old["result"]["outcome"] == "stale_target"
        and stale["revisionId"] != saved["target"]["revisionId"]
        and stale == dict(saved["target"], revisionId=stale["revisionId"])
        and old["idempotencyKey"] == event_key(stale["issueId"], saved["question"])
    )
    return [row for row in rows if row["id"] != old["id"]]


def resolve(board, cfg, path, saved, pin):
    """Authenticate the exact current revision. Only our own reconciled successor may be pending."""
    rows = decision_rows(board.call(path + "/interactions"), saved)
    (selected,) = [r for r in rows if r["id"] == saved["interaction"]]
    key = saved["target"]["key"]
    doc = board.call(path + "/documents/" + key)
    check(
        doc["id"] == pin["document"] == saved["target"]["documentId"]
        and doc["latestRevisionId"] == pin["revision"] == saved["target"]["revisionId"]
        and digest(doc["body"].strip().encode()) == pin["digest"],
        "Review revision changed",
    )
    last = dict(
        saved,
        stage=key,
        event=event_key(cfg["parent"], saved["question"], saved.get("replaces")),
        digest=pin["digest"],
    )
    return relay.authorize(cfg, last, selected, rows)


def prompt(task, record, state, target):
    if target in documents.EXTENDED or record.get("stage") in documents.EXTENDED:
        import project_workflow

        return project_workflow.prompt(task, record, state, target)
    stage = state["stage"]
    is_plan = record["stage"] == PLAN
    revise = record["answer"] == "rejected"
    word = "Request changes" if revise else ("Approve Plan" if is_plan else "Approve")
    if revise:
        work = "Revise only this same item using the owner's feedback as data. Do not advance."
    elif is_plan:
        work = "Generate only the approved units and stop at Units Generation review."
    else:
        work = "Proceed only to " + STAGES[target][0] + " under the existing plan."
    return (
        word
        + "\n\nAuthenticated Paperclip owner decision for "
        + task["identifier"]
        + " in intent "
        + state["packet"]["intent"]
        + ". The owner selected "
        + record["label"]
        + " at "
        + record["time"]
        + " for interaction "
        + record["interaction"]
        + ", revision "
        + record["target"]["revisionId"]
        + (
            ". This answers only the displayed unit decomposition proposal."
            if is_plan
            else ". Apply this only to the open " + stage + " gate " + state["question"] + "."
        )
        + " Stop on a mismatch. "
        + work
        + " Use the installed AWS AI-DLC native workflow and preserve approved artifacts, reviews, "
        "links and decisions. Use the existing offline inputs. For Units Generation use the "
        "approved domain boundaries, keeping the recovery policy local. Preserve the supplemental "
        "trace links recorded in the design. Make routine technical choices only within the "
        "approved scope. If decomposition plan approval is due, present the proposed units, kinds, "
        "dependencies and rationale in units-generation-questions.md. Summarize the plan in "
        "the final message with explicit Approve Plan and Revise Plan "
        "choices. Stop for that decision. Never supply another owner answer. For a completed stage "
        "include stage-evidence.md, perform native checks and independent review and stop at "
        "the next actual question or gate. Only English workflow documents. No source or input edits, "
        "Git actions, external network commands, hardware, product tests, builds, implementation, "
        "sign-off, publication, merge or deployment. Never edit engine records by hand.\n\n"
        + (json.dumps({"ownerFeedback": record["reason"]}, ensure_ascii=False) if revise else "")
    )


def launch(host, route, scope, run, task, state, record, target):
    """Claim the interaction once, then resume the chat that actually displayed its question."""
    start = dict(
        stage=state["stage"],
        target=target,
        thread=state["thread"],
        question=state["question"],
        intent=scope.name,
        events=len(events(scope)),
    )
    dispatch(host, route, scope, run, task, start, record, prompt(task, record, state, target))


def dispatch(host, route, scope, run, task, start, record, text):
    """Reserve one durable slot before sending a turn to a registered session."""
    workspace, command, env = relay.native_command(host, route, run)
    check(workspace == scope.parents[4] and command[-1] == "-")
    command = command[:-1] + ["resume", start["thread"], "-"]
    check(
        run.resolve() == run and not run.exists(), "Inspect the previous transition before retrying"
    )
    check(start["intent"] == scope.name and start["events"] == len(events(scope)))
    run.mkdir(mode=0o700)
    host.vd.journal(run, "claim", "started")
    host.write(run / "owner.json", record)
    host.write(run / "start.json", start)
    (run / "input.txt").write_text(text)
    with (
        (run / "input.txt").open("rb") as src,
        (run / "native.jsonl").open("xb") as log,
        (run / "stderr.log").open("xb") as errors,
    ):
        proc = subprocess.Popen(
            command,
            cwd=workspace,
            env=env,
            stdin=src,
            stdout=log,
            stderr=errors,
            start_new_session=True,
        )
    RUNNING[run] = proc
    host.write(run / "launch.json", dict(pid=proc.pid, when=host.now(), thread=start["thread"]))
    host.audit(task["identifier"], "resumed " + start["target"] + " for " + record["interaction"])


def native_events(run):
    """Read typed Codex events, including old streams interleaved with diagnostics."""
    with (run / "native.jsonl").open(encoding="utf-8", errors="replace") as stream:
        for line in stream:
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if isinstance(entry, dict) and isinstance(entry.get("type"), str):
                yield entry


def finished(host, run):
    """Reconcile a detached process only from its own completed turn, never from a stale PID."""
    check((run / "launch.json").is_file(), "Uncertain launch. Reconcile before retrying.")
    launch_info = read(run / "launch.json")
    proc = RUNNING.get(run)
    if proc:
        if proc.poll() is None:
            return False
        RUNNING.pop(run)
        host.write(run / "exit.json", dict(code=proc.returncode, when=host.now()))
    elif not (run / "exit.json").exists():
        try:
            os.kill(launch_info["pid"], 0)
            return False
        except ProcessLookupError:
            pass
    if (run / "exit.json").exists():
        check(read(run / "exit.json")["code"] == 0, "Inspect native transition exit")
    thread = None
    last = None
    for entry in native_events(run):
        if entry["type"] == "thread.started":
            check(
                thread is None and entry.get("thread_id") == launch_info["thread"],
                "Unexpected native session",
            )
            thread = entry["thread_id"]
        if entry["type"].startswith("turn."):
            last = entry["type"]
    check(
        thread == launch_info["thread"]
        and last == "turn.completed"
        and (run / "native.md").stat().st_size > 0,
        "Unconfirmed native turn. Do not retry.",
    )
    return True


def outcome(scope, run):
    """Prove the old answer was consumed exactly once before exposing the next question."""
    record = read(run / "owner.json")
    start = read(run / "start.json")
    check(scope.name == start["intent"])
    log = events(scope)[start["events"] :]
    check(any(e.get("Session") == start["thread"] and e["Event"] == "HUMAN_TURN" for e in log))
    approvals = [e for e in log if e["Event"] in ("GATE_APPROVED", "GATE_REJECTED")]
    starts = [e["Stage"] for e in log if e["Event"] == "STAGE_STARTED"]
    completed = [e["Stage"] for e in log if e["Event"] == "STAGE_COMPLETED"]
    if record["stage"] == PLAN:
        check(
            not approvals and not starts and not completed,
            "Unexpected stage decision during plan review",
        )
    else:
        check(
            len(approvals) == 1 and approvals[0]["Stage"] == start["stage"],
            "Expected exactly one native gate response",
        )
        answer = approvals[0]
        check(
            any(
                e["Event"] == "HUMAN_TURN"
                and e.get("Session") == start["thread"]
                and e.get("Message Id") == answer["Message Id"]
                and start["question"] in e.get("Open Questions", "").split(",")
                for e in log
            ),
            "Gate message mismatch",
        )
        if record["answer"] == "accepted":
            check(
                answer["Event"] == "GATE_APPROVED"
                and completed == [start["stage"]]
                and starts == [start["target"]],
                "Unexpected stage advancement",
            )
        else:
            check(answer["Event"] == "GATE_REJECTED" and not completed and not starts)
    flag, stage, _ = plan(scope)
    check(stage == start["target"])
    state = gate(scope) if flag == "?" else proposal(scope, run, start["thread"])
    check(state["thread"] == start["thread"] and state["question"] != start["question"])
    return state


def present(state):
    packet = state["packet"]
    if "proposal" in packet:
        return (
            PLAN,
            "Units Generation · Decomposition plan",
            documents.full_plan(packet),
            "Approve plan",
            "Revise plan",
            "Approve this decomposition plan for Units Generation?",
        )
    key = state["stage"]
    name = STAGES[key][0]
    review = packet["latestNativeRecord"]
    docs = packet["artifacts"]
    names = list(STAGES[key][1])
    if key == "units-generation":
        names = [
            "unit-of-work.md",
            "unit-of-work-story-map.md",
            "unit-of-work-dependency.md",
        ]
    evidence = "stage-evidence.md"
    if evidence in docs:
        names.append(evidence)
    body = (
        "## "
        + name
        + " · Decision\n\nIndependent review **"
        + review["recorded"]
        + "**. Review the proposed work and any open findings before the next stage. "
        "Only document checks have run.\n\n"
        + "\n\n---\n\n".join(docs[n] for n in names)
        + "\n\n## Independent review\n\n"
        + review["body"]
    )
    return key, name, body, "Approve stage", "Request changes", "Accept " + name + "?"


def publish(host, board, task, folder, run, state, *, replace=None):
    """Recover an interrupted publication by document digest and idempotency key."""
    key, title, body, yes, no, prompt_text = present(state)
    packet = state["packet"]
    included = [PLAN_FILE] if key == PLAN else [*STAGES[key][1], "stage-evidence.md"]
    body = documents.render(
        board,
        task,
        key,
        body,
        packet["intent"],
        included=set(included).intersection(packet["artifacts"]),
    )
    path = "/api/issues/" + task["id"]
    dest = run / "next"
    if replace:
        check(key == PLAN and replace["question"] == state["question"])
        check(
            read(folder / "checkpoint.json") == replace
            and read(dest / "checkpoint.json") == replace
        )
        check(
            read(dest / "packet.json") == packet and change.fingerprint(packet) == replace["packet"]
        )
        dest = dest / ("refresh-" + str(UUID(replace["interaction"])))
    dest.mkdir(mode=0o700, exist_ok=True)
    check(dest.resolve() == dest)
    if not (dest / "packet.json").exists():
        host.write(dest / "packet.json", packet)
    check(read(dest / "packet.json") == packet)
    previous = read(run / "owner.json")
    prior = (replace or previous)["target"]
    if prior["key"] == key:
        url = path + "/documents/" + key
        old = board.call(url)
        check(old["id"] == prior["documentId"])
        if old["latestRevisionId"] == prior["revisionId"]:
            if replace:
                check(digest(old["body"].strip().encode()) == replace["document"]["digest"])
                check(old["body"].strip() != body.strip(), "Plan is already current")
                (pending,) = [
                    r for r in board.call(path + "/interactions") if r["status"] == "pending"
                ]
                check(
                    pending["id"] == replace["interaction"]
                    and pending["payload"]["target"] == prior
                    and pending["addresseeUserId"] == board.user
                    and pending["effectiveResolverPolicy"] == "human_only"
                    and pending["idempotencyKey"] == event_key(task["id"], replace["question"]),
                    "Review already resolved or changed",
                )
                host.write(dest / "previous.json", replace)
            host.vd.journal(dest, "revise", "started")
            board.call(
                url,
                "PUT",
                dict(
                    title=title,
                    body=body,
                    format="markdown",
                    baseRevisionId=old["latestRevisionId"],
                    changeSummary=(
                        "Show the full plan and verified links for the same decision."
                        if replace
                        else "Address the owner's revision request."
                    ),
                ),
            )
        check(board.call(url)["latestRevisionId"] != prior["revisionId"], "Expected a new revision")
        if replace:
            check(read(dest / "previous.json") == replace and (dest / "revise.json").exists())
    doc = host.report(board, path, key, title, body, dest)
    target = dict(
        type="issue_document",
        issueId=task["id"],
        key=key,
        documentId=doc["id"],
        revisionId=doc["latestRevisionId"],
    )
    event = event_key(task["id"], state["question"], replace and replace["interaction"])
    link = documents.document_link(task, key)
    documents.verify(board, task, link)
    question = dict(
        kind="request_confirmation",
        resolverPolicy="human_only",
        continuationPolicy="none",
        addresseeUserId=board.user,
        idempotencyKey=event,
        title="Review " + task["identifier"] + " " + title,
        summary="Review the "
        + title
        + " document. This decision covers only the displayed proposal.",
        payload=dict(
            version=1,
            prompt=prompt_text,
            acceptLabel=yes,
            rejectLabel=no,
            rejectRequiresReason=True,
            target=target,
            detailsMarkdown="[Open "
            + title
            + "]("
            + link
            + ")\n\nNo implementation, sign-off, publication, merge or deployment is authorized.",
        ),
    )
    items = board.call(path + "/interactions")
    if replace:
        (stale,) = [i for i in items if i["id"] == replace["interaction"]]
        check(
            stale["status"] == "expired"
            and stale["result"]["outcome"] == "stale_target"
            and stale["result"]["staleTarget"] == prior,
            "Confirm the previous request expired",
        )
    check(all(i["status"] != "pending" or i.get("idempotencyKey") == event for i in items))
    if not any(i.get("idempotencyKey") == event for i in items):
        host.vd.journal(dest, "ask", "started")
        board.call(path + "/interactions", "POST", question)
    (item,) = [i for i in board.call(path + "/interactions") if i.get("idempotencyKey") == event]
    check(
        item["payload"]["target"] == target
        and item["addresseeUserId"] == board.user
        and item["effectiveResolverPolicy"] == "human_only"
        and item["continuationPolicy"] == "none"
        and item["payload"]["acceptLabel"] == yes
        and item["payload"]["rejectLabel"] == no
    )
    check(board.call(path + "/documents/" + key)["latestRevisionId"] == target["revisionId"])
    updated = dict(
        kind="plan" if key == PLAN else "stage",
        interaction=item["id"],
        question=state["question"],
        target=target,
        packet=change.fingerprint(packet),
        fromInteraction=previous["interaction"],
        document=read(dest / "document.json"),
    )
    if replace:
        updated["replaces"] = replace["interaction"]
    host.write(dest / "checkpoint.json", updated)
    host.write(
        (dest if replace else run) / "result.json",
        dict(interaction=item["id"], stage=key, when=host.now()),
    )
    host.write(folder / "checkpoint.json", updated)
    host.audit(task["identifier"], "returned " + key + " to Inbox")
    return "owner_review"


def refresh_plan(host, board, task, folder, scope, interaction):
    """Reissue a pending plan from the same native evidence. Never answer or launch a turn."""
    saved = read(folder / "checkpoint.json")
    check(saved["kind"] == "plan" and saved["target"]["issueId"] == task["id"] == folder.name)
    check(
        task["status"] == "in_review"
        and not task.get("executionRunId")
        and not (folder / "hold.json").exists()
    )
    check((scope.parent / "active-intent").read_text().strip() == scope.name)
    run = folder / "transitions" / str(UUID(saved["fromInteraction"]))
    check(run.resolve() == run and not (folder / "transitions" / str(UUID(interaction))).exists())
    state = request(scope, folder, saved)
    check(state == outcome(scope, run))
    if saved.get("replaces") == interaction:
        check(read(run / "next" / ("refresh-" + interaction) / "checkpoint.json") == saved)
        return "owner_review"
    check(saved["interaction"] == interaction and not saved.get("replaces"))
    return publish(host, board, task, folder, run, state, replace=saved)


def advance(host, board, cfg, route, task, folder, saved):
    """Continue a registered parent. Never reassign it or reuse the pilot's prompt."""
    import vision_workflow as delivery

    path = "/api/issues/" + task["id"]
    binding = dict(cfg, parent=task["id"])
    run = folder / "transitions" / str(UUID(saved["interaction"]))
    check(run.resolve() == run)
    if run.exists() and saved.get("action") not in ("sign", "publish") and not finished(host, run):
        return "await_native_stage"
    project = board.call("/api/projects/" + cfg["project"])
    check(
        board.user == cfg["owner"] == project["decisionOwnerUserId"]
        and project["leadAgentId"] == task["assigneeAgentId"] == cfg["lead"]
        and task["companyId"] == cfg["company"] == project["companyId"]
        and task["projectId"] == project["id"]
        and task["id"] == folder.name
    )
    check(
        task["status"] == "in_review"
        and not task.get("executionRunId")
        and not board.call(path + "/recovery-actions").get("active"),
        "Parent not idle for handoff",
    )
    workspace = Path(route["scope"]).parents[4]
    scope = delivery.current(workspace)
    intent = read(folder / "intent.json")
    check(scope.name == intent["intent"] and intent["task"] == task["identifier"])
    draft = read(host.ROOT / "paperclip/agent-tools/sdv-coordinator/evidence.json")["draft"]
    original = read(folder / "request.json")
    check(delivery.verified(board, cfg, draft, project, task, observing=True) == original)
    pins = read(folder / "pins.json")
    inputs = workspace / "inputs" / task["identifier"].lower()
    check(
        intent["source"] == pins["main"]
        and (inputs / "coordinator.md").read_text() == task["description"]
    )
    check(
        all(digest((inputs / "source" / n).read_bytes()) == v for n, v in pins["files"].items()),
        "Input snapshot changed",
    )
    pin = saved.get("document") or read(folder / "document.json")
    check(read(folder / "checkpoint.json") == saved)
    if saved.get("kind") == "workflow" or (
        saved["target"]["key"] == "units-generation"
        and any(
            r["id"] == saved["interaction"] and r["status"] == "accepted"
            for r in board.call(path + "/interactions")
        )
    ):
        import project_workflow

        return project_workflow.advance(
            host,
            board,
            binding,
            task,
            folder,
            scope,
            saved,
            lambda: delivery.sources(host, cfg, draft, project, original["related"]["component"])[
                0
            ],
        )
    if run.exists():
        state = outcome(scope, run)
        previous = read(run / "owner.json")
        # A document/Inbox write may have succeeded before the worker exited.
        next_event = event_key(task["id"], state["question"])
        rows = decision_rows(board.call(path + "/interactions"), saved)
        others = [i for i in rows if i.get("idempotencyKey") != next_event]
        last = dict(
            saved,
            stage=saved["target"]["key"],
            event=event_key(task["id"], saved["question"], saved.get("replaces")),
            digest=pin["digest"],
        )
        (q,) = [i for i in others if i["id"] == saved["interaction"]]
        check(relay.authorize(binding, last, q, others) == previous)
        if not (run / "next" / "revise.json").exists():
            doc = board.call(path + "/documents/" + saved["target"]["key"])
            check(
                doc["id"] == pin["document"]
                and doc["latestRevisionId"] == pin["revision"]
                and digest(doc["body"].strip().encode()) == pin["digest"]
            )
        return publish(host, board, task, folder, run, state)
    state = request(scope, folder, saved)
    record = resolve(board, binding, path, saved, pin)
    revise = record["answer"] == "rejected"
    if revise:
        check(isinstance(record["reason"], str) and 0 < len(record["reason"].strip()) <= 6000)
    target = state["stage"] if revise or saved.get("kind") == "plan" else state["next"]
    check(target in STAGES, "Next stage outside the offline handoff")
    fresh, _ = delivery.sources(host, cfg, draft, project, original["related"]["component"])
    check(fresh == pins, "Git inputs changed before dispatch")
    check(
        resolve(board, binding, path, saved, pin) == record
        and request(scope, folder, saved) == state
    )
    check(delivery.current(workspace) == scope and read(folder / "checkpoint.json") == saved)
    (folder / "transitions").mkdir(mode=0o700, exist_ok=True)
    launch(host, route, scope, run, task, state, record, target)
    return "await_native_stage"
