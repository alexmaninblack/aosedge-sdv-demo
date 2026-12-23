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


def decide(run, task, selected, park, question, *, verify=False):
    """The architect proposes, product formalizes and a separate reviewer challenges the choice."""
    home = run.native / "clarification"
    if verify:
        check((home / "decision.json").is_file() and (home / "examples.json").is_file())
        check(not (home / "conflict.json").exists())
    else:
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
        references={p: run.files[p] for p in selected["references"] if p in run.files},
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
    proof, prior = [], {}
    for attempt in range(2):
        for name, steps, mission in specs:
            body, record = roles.advice(
                proxy,
                len(proof) + 1,
                (name, steps, common + mission),
                evidence,
                prior,
                verify=verify,
            )
            check(record["session"] not in {p["session"] for p in proof} | {question["session"]})
            proof.append(record)
            prior[str(attempt) + "-" + name] = body
            if verdict(body) == "ESCALATE":
                check(not verify)
                run.save(home / "conflict.json", dict(reason=body, proof=proof))
                raise ValueError("Unresolved product or authority conflict")
            check(
                verdict(body) in ({"PASS", "RETURN"} if name == "product-lead" else {"TECHNICAL"})
            )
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
            if verify:
                check(read(home / "decision.json") == decision)
                return decision
            return run.save(home / "decision.json", decision)
    check(not verify)
    run.save(home / "conflict.json", dict(reason=body, proof=proof))
    raise ValueError("Independent clarification review requires escalation")
