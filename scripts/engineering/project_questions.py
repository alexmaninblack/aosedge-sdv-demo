# SPDX-FileCopyrightText: 2026 EPAM Systems, Inc.
# SPDX-License-Identifier: MIT
"""Preserve an unanswered native intake and resolve bounded technical choices separately."""

from pathlib import PurePosixPath
import re
from types import SimpleNamespace
from uuid import UUID

import project_change as change
import project_roles as roles
import project_sources as sources
import project_stages as stages
import vision_workflow as workflow
from vision_execution import check, digest, read

FILE = "requirements-analysis-questions.md"
MODE = "delegated-clarification"


def capture(scope):
    """Recognize the live answer-mode prompt only. Never accept a missing or failed review."""
    check(stages.plan(scope) == ("-", workflow.STAGE, "user-stories"))
    qid, text = workflow.unanswered(scope)
    events = stages.events(scope)
    last = events[-1]
    forbidden = {
        "GATE_APPROVED",
        "GATE_REJECTED",
        "WORKFLOW_PARKED",
        "STAGE_AWAITING_APPROVAL",
        "REVIEW_REQUESTED",
        "REVIEW_COMPLETED",
        "STAGE_REVISING",
    }
    check(not any(item["Event"] in forbidden for item in events))
    check(last["Question Id"] == qid and last["Question Type"] == "answer-mode")
    session = str(UUID(last["Question Chat"]))
    answers = re.findall(r"^\[Answer\]:(.*)$", text, re.M)
    check(answers and all(not a.strip() for a in answers), "Do not replace an existing answer")
    directory = scope / "inception" / workflow.STAGE
    files = {}
    for file in directory.rglob("*"):
        check(file.resolve() == file)
        if file.is_file():
            check(file.stat().st_size <= 130000)
            files[file.relative_to(directory).as_posix()] = digest(file.read_bytes())
    check(FILE in files and "requirements.md" not in files and "traceability.json" not in files)
    return dict(
        events=events,
        state=digest((scope / "aidlc-state.md").read_bytes()),
        stage=workflow.STAGE,
        question=qid,
        session=session,
        native=files,
        review=dict(kind=MODE, question=qid, session=session),
    )


def examples(run, selected):
    """Read comparable additions from pinned draft heads. They are advisory data only."""
    profile = change.profiles.pinned(run.pins)
    target = PurePosixPath(selected["files"][0])
    suffix = target.stem.rpartition("_")[2]
    items = {}
    for pr in run.pins["openWork"]:
        for name in pr["files"]:
            path = PurePosixPath(name)
            if (
                path.parent != target.parent
                or name in run.pins["existing"]
                or not re.fullmatch(r"[a-z][a-z0-9_]*\.py", path.name)
                or path.stem.rpartition("_")[2] != suffix
            ):
                continue
            check(re.fullmatch(r"[0-9a-f]{40}", pr["head"]))
            body = sources.cmd(
                run.cfg["source"],
                "gh",
                "api",
                "repos/" + profile["repository"] + "/contents/" + name + "?ref=" + pr["head"],
                "-H",
                "Accept: application/vnd.github.raw+json",
            )
            check(0 < len(body) <= 32000)
            items[name] = dict(
                pr=pr["number"], head=pr["head"], sha256=digest(body), source=body.decode()
            )
            if len(items) == 3:
                return items
    return items


def verdict(text):
    return text.splitlines()[0].strip("* ").upper()


def decide(run, task, selected, park, question, *, verify=False, inspect_return=False):
    """The architect proposes, product formalizes and a separate reviewer challenges the choice."""
    home = run.native / "clarification"
    pin = getattr(run, "clarification_return", None)
    legacy = False
    if inspect_return or (pin and not verify):
        check(not (inspect_return and (verify or pin)))
        check((home / "examples.json").is_file() and not (home / "decision.json").exists())
        check(not (run.native / "review-stop.json").exists())
        saved = read(home / "conflict.json")
        check(len(saved["proof"]) == 6 and verdict(saved["reason"]) == "RETURN")
        check(not pin or change.fingerprint(saved) == pin)
        check(
            {path.name for path in (home / "roles").iterdir()}
            == {f"{i + 1}-{row['stages'][0]}" for i, row in enumerate(saved["proof"])}
        )
    elif verify:
        check((home / "decision.json").is_file() and (home / "examples.json").is_file())
        previous = read(home / "decision.json")
        legacy = "reviewVersion" not in previous
        check(legacy or previous["reviewVersion"] == 2)
        check(not pin or previous.get("priorReturn") == pin)
        if previous.get("priorReturn"):
            check(not legacy)
            pin = previous["priorReturn"]
            check(change.fingerprint(read(home / "conflict.json")) == pin)
        else:
            check(not (home / "conflict.json").exists())
    else:
        check(
            not (home / "conflict.json").exists(),
            "Verify the saved return before continuing",
        )
        home.mkdir(mode=0o700, exist_ok=True)
    check(home.resolve() == home)
    source = run.scope / "inception" / workflow.STAGE / FILE
    check(source.resolve() == source and digest(source.read_bytes()) == park["native"][FILE])
    check(question == park["clarification"])
    refs = home / "examples.json"
    if not refs.is_file():
        run.save(refs, examples(run, selected))
    evidence = dict(
        assignment=task["description"],
        selection=selected,
        trace=read(run.folder / "briefing.json")["trace"],
        lead=run.lead["reason"],
        nativeQuestion=source.read_text(),
        stop=question,
        examples=read(refs),
        references={p: run.files[p] for p in selected["references"]},
        baseline=run.pins["main"],
    )
    proxy = SimpleNamespace(native=home, ws=run.ws, save=run.save, host=run.host)
    common = (
        "The native stage stopped at an unanswered clarification before any native review. "
        "This is a delegated engineering decision. Never fill native answers. Use matching "
        "draft examples only as nonbinding conventions. Decide reversible implementation "
        "details of a NEW isolated offline addition within the reviewed assignment only. "
        "First line ESCALATE if any question changes an existing contract, product behavior, "
        "acceptance, risk, rights, deployment, or requires missing owner input. Give the "
        "conflict, alternatives and recommendation. Otherwise follow the first-line rule below. "
    )
    specs = [
        (
            "architect",
            ["contract-design"],
            "First line TECHNICAL. Choose the exact interface and "
            "values yourself for every unanswered item. Explain why, citing relevant draft evidence.",
        ),
        (
            "product",
            [workflow.STAGE],
            "First line TECHNICAL. Write the delegated requirements "
            "including the exact chosen interface, mapping and tests, maintaining the original limits.",
        ),
        (
            "product-lead",
            [workflow.STAGE],
            "First line PASS or RETURN. Independently check the "
            "decision and requirements against all questions, trace, exclusions and acceptance. "
            "Identify exact technical corrections if needed. No owner decision is being requested.",
        ),
    ]
    proof, prior, findings = [], {}, []
    for attempt in range(roles.REVIEW_LIMIT):
        frozen = (inspect_return or pin) and attempt < 2
        packet = evidence if frozen or legacy else roles.correction(evidence, findings)
        for name, steps, mission in specs:
            body, record = roles.advice(
                proxy,
                len(proof) + 1,
                (name, steps, common + mission),
                packet,
                prior,
                verify=bool(verify or frozen),
            )
            check(record["session"] not in {p["session"] for p in proof} | {question["session"]})
            proof.append(record)
            prior[str(attempt) + "-" + name] = body
            if verdict(body) == "ESCALATE":
                check(not verify and not frozen)
                if not pin:
                    run.save(home / "conflict.json", dict(reason=body, proof=proof))
                roles.stop_review(
                    run,
                    "Requirements",
                    "owner",
                    body,
                    "Unresolved product or authority conflict",
                )
            check(
                verdict(body) in ({"PASS", "RETURN"} if name == "product-lead" else {"TECHNICAL"})
            )
        if frozen:
            check(verdict(body) == "RETURN")
            findings.append(body)
            if attempt == 1:
                record = dict(reason=body, proof=proof)
                check(record == read(home / "conflict.json"))
                check(roles.finding_key(body) != roles.finding_key(findings[0]))
                if inspect_return:
                    return change.fingerprint(record)
            continue
        if verdict(body) == "PASS":
            prefix = str(attempt) + "-"
            decision = dict(
                kind=MODE,
                question=question["question"],
                proof=proof,
                inputs=change.fingerprint(evidence),
                body=body,
                requirement=prior[prefix + "architect"] + "\n\n" + prior[prefix + "product"],
            )
            if not legacy:
                decision["reviewVersion"] = 2
                if pin:
                    decision["priorReturn"] = pin
            if verify:
                check(read(home / "decision.json") == decision)
                return decision
            return run.save(home / "decision.json", decision)
        if verify:
            findings.append(body)
        else:
            roles.record_return(run, "Requirements", findings, body)
    raise ValueError("Missing complete clarification decision")
