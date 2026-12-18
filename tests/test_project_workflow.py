# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Rehearse serial Vision decisions without a session, credentials, devices or a remote."""

import json
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/engineering"))
import project_candidate as candidate
import project_profile as profiles
import project_finish as finish
import project_method as method
import project_parity as parity
import project_rework as rework
import project_workflow as wf
import project_documents as docs
import vision_delivery as vd

sys.path.pop(0)


def uid():
    return str(uuid4())


def write(file, data):
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(json.dumps(data))


class Flow(unittest.TestCase):
    def test_retained_fingerprint_needs_current_source_receipt(self):
        task = dict(identifier="VP-99")
        name = rework.TARGET
        prefix = "changes/vp-99/candidate/"
        prior = {name: "a" * 64}
        updated = {name: "b" * 64}
        start = rework.source_digest(task, "manifest", prior)
        end = rework.source_digest(task, "manifest", updated)
        question = {
            "Question Type": "unit-checkpoint",
            "Kind": "unit",
            "Event": "DECISION_RECORDED",
            "Fingerprint": "retained",
            "Asked Evidence": json.dumps(
                {
                    wf.CODE: [
                        "doc",
                        start,
                        {"\0" + prefix + name: "100644 " + prior[name]},
                    ]
                }
            ),
        }
        current = dict(
            Event="CHANGE_ACCEPTED",
            Stage=wf.CODE,
            Unit="u",
            Recorded=start,
            Current=end,
            Changed=prefix + name,
            Checkpoint="review-receipt",
        )
        proof = {
            "Event": "CHECKPOINT_VERIFICATION_RECORDED",
            "Verification Id": "fresh",
        }
        unit = dict(id="fresh", fingerprint="retained", unit="u")

        def verify(events):
            return rework.bind_sources(
                task, "manifest", [question, *events, question], 1, updated, unit
            )

        self.assertEqual(verify([current, proof]), end)
        compact = {**question, "Asked Evidence": json.dumps({wf.CODE: ["doc", start]})}
        self.assertEqual(
            rework.bind_sources(
                task, "manifest", [question, current, proof, compact], 1, updated, unit
            ),
            end,
        )
        compact["Asked Evidence"] = json.dumps({wf.CODE: ["different", start]})
        with self.assertRaises(ValueError):
            rework.bind_sources(
                task, "manifest", [question, current, proof, compact], 1, updated, unit
            )
        for events in (
            [proof],
            [proof, current],
            [dict(current, Current=start), proof],
            [dict(current, Changed="wrong"), proof],
            [current, proof, proof],
            [current, {**proof, "Verification Id": "old"}],
        ):
            with self.assertRaises(ValueError):
                verify(events)

    def test_return_requires_a_single_registered_gap_even_when_ready(self):
        prefix = "changes/vp-99/candidate/"
        row = dict(
            id="R-01",
            severity="Major",
            status="New",
            location=prefix + rework.TARGET + " > test_i1_real",
            finding="Repeated inputs missing for AC1.2.1",
            required_action="Check pending recovery",
        )
        record = dict(verdict="READY", findings=[row, dict(row, severity="Minor")])
        self.assertEqual(rework.finding(record, prefix), row)
        for field, value in (
            ("status", "Closed"),
            ("severity", "Critical"),
            ("finding", "Repeat AC2.1.1"),
            ("location", "apps/assessment/module.py"),
            ("required_action", "change design"),
        ):
            self.assertIsNone(rework.finding(dict(findings=[{**row, field: value}]), prefix))
        record["findings"].append(row)
        self.assertIsNone(rework.finding(record, prefix))

    def test_return_can_only_add_one_new_method(self):
        source = (
            "class " + rework.CLASS + "(unittest.TestCase):\n    def test_existing(self): pass\n"
        )
        method_text = (
            "def "
            + rework.NEW_TEST
            + "(self):\n    with self.subTest():\n        h=Harness([])\n        self.assertTrue(h.policy.pending)\n        self.assertEqual((h.sink.attempts,h.sink.flushes),(0,0))"
        )
        updated = rework.insert(source, method_text)
        self.assertIn("def test_existing", updated)
        self.assertEqual(updated.count("def test_"), 2)
        for invalid in (
            "@decorator\n" + method_text,
            method_text + "\nopen('x')",
            method_text + "\n    import os",
            method_text + "\n    self.skipTest('no')",
            method_text.replace(rework.NEW_TEST, "test_existing"),
        ):
            with self.assertRaises(ValueError):
                rework.insert(source, invalid)
        with self.assertRaises(ValueError):
            rework.insert(updated, method_text)

    def test_preview_key_is_unique_and_does_not_authorize_another_agent(self):
        slot = self.folder
        job = dict(task=uid(), role="engineer", agent=uid(), key="sealed", run=uid())
        write(slot / "inspected.json", job)
        args = dict(addition="a")
        write(
            slot / "preview-1-result.json",
            dict(dispatch=job, summary=dict(passed=False)),
        )
        self.assertFalse(method.ec.preview(slot, job, args)["passed"])
        self.assertFalse((slot / "request.json").exists())
        with self.assertRaises(ValueError):
            method.ec.inspect_slot(slot, dict(job, run=uid()))
        write(
            slot / "preview-2-result.json",
            dict(dispatch=job, summary=dict(passed=True)),
        )
        write(slot / "preview-2.json", dict(job, addition="b"))
        write(slot / "result.json", dict(dispatch=job, summary=dict(passed=True)))
        for _ in range(2):
            self.assertTrue(method.ec.preview(slot, job, dict(addition="b"))["passed"])
        self.assertEqual(wf.read(slot / "request.json"), job)
        with self.assertRaises(ValueError):
            method.ec.preview(slot, job, dict(addition="c"))

    def test_withdraw_is_not_a_board_decision_and_recovers_lost_response(self):
        self.publish(self.open("contract-design"))
        row = self.rows[-1]
        row["createdByUserId"] = self.cfg["owner"]
        saved = wf.read(self.folder / "checkpoint.json")
        api = Mock()

        def call(path, method="GET", data=None):
            if path.endswith("/withdraw"):
                self.assertEqual(method, "POST")
                row.update(
                    status="cancelled",
                    result=dict(outcome="withdrawn", reason=data["reason"]),
                )
                raise TimeoutError()
            return self.api(path)

        api.side_effect = call
        board = SimpleNamespace(user=self.cfg["owner"], call=api)
        with self.assertRaises(TimeoutError):
            rework.withdraw(self.host, board, self.task, self.folder, saved)
        rework.withdraw(self.host, board, self.task, self.folder, saved)
        row["status"] = "accepted"
        with self.assertRaises(ValueError):
            rework.withdraw(self.host, board, self.task, self.folder, saved)
        self.assertEqual(sum(c.args[0].endswith("/withdraw") for c in api.call_args_list), 1)

    def test_command_receipt_requires_one_exact_owner_reply(self):
        body = dict(
            Stage=wf.CODE,
            Session="chat",
            Checkpoint="Construction Verification Command",
        )
        body.update({"Command Label": "command", "Command SHA-256": wf.digest(b"command")})
        question = dict(body, Event="DECISION_RECORDED")
        question.update(
            {
                "Question Type": "verification-command",
                "Question Chat": "chat",
                "Question Id": "q",
            }
        )
        turn = {
            "Event": "HUMAN_TURN",
            "Session": "chat",
            "Message Id": "m",
            "Open Questions": "q",
        }
        start = dict(question="q", thread="chat", stage=wf.CODE, events=1, intent=self.scope.name)
        owner = dict(
            kind="command",
            answer="accepted",
            proposedCommand="command",
            stage=wf.CODE,
            interaction=self.run.name,
            time="instant",
            target=dict(revisionId="rev"),
        )
        receipt = dict(body, Event="VERIFICATION_COMMAND_RECORDED", Details="Approve")
        receipt.update(
            {
                "User Input": "Approve",
                "Message Id": "m",
                "Person Reply": "question q. instant " + self.run.name + " rev",
            }
        )
        write(self.run / "start.json", start)
        write(self.run / "owner.json", owner)
        write(self.run / "exit.json", dict(code=0))
        (self.scope / wf.COMMAND).write_text("command")
        self.log = [question, turn, receipt]
        self.audit()
        self.assertEqual(len(wf.validate_turn(self.scope, self.run, owner)), 2)
        sub = self.run / "method-turn"
        write(
            sub / "start.json",
            dict(
                start,
                question="new",
                events=3,
                history=wf.fingerprint(wf.stages.events(self.scope)),
            ),
        )
        self.assertTrue(wf.recorded_reply(sub, self.log, 1, "q"))
        self.assertFalse(wf.recorded_reply(sub, self.log, 1, "other"))
        for field in (
            "Command Label",
            "Command SHA-256",
            "User Input",
            "Message Id",
            "Session",
            "Person Reply",
            "Stage",
            "Details",
        ):
            with self.subTest(field=field), self.assertRaises(ValueError):
                wf.command_receipt(
                    [question], [turn, {**receipt, field: "other"}], start, turn, owner
                )
        for events in ([turn], [turn, receipt, receipt], [receipt, turn]):
            with self.assertRaises(ValueError):
                wf.command_receipt([question], events, start, turn, owner)
        (self.scope / wf.COMMAND).write_text("replacement")
        with self.assertRaises(ValueError):
            wf.validate_turn(self.scope, self.run, owner)

    def test_read_only_fixture_is_separate_from_changes_and_rechecked(self):
        repo = self.folder / "signed/candidate"
        repo.mkdir(parents=True)
        base = "d" * 40
        dest = self.host.HERE / "export"
        dest.mkdir()
        (dest / "draft.py").write_text("draft")
        files = {
            "apps/assessment/vision_assessment/__main__.py": b"original",
            "common/vision_common/protocol.py": b"protocol",
        }
        write(self.folder / "pins.json", dict(main=base))
        with patch.object(candidate, "reference", return_value=files):
            pin = candidate.fixture(repo, base, dest, prepare=True)
            write(self.folder / "unit-parity/fixture.json", pin)
            self.assertEqual(candidate.fixture(repo, base, dest, prepare=True), pin)
            self.assertEqual(
                candidate.product_files(dest, self.folder),
                {"draft.py": wf.digest(b"draft")},
            )
            (dest / ".tmp/extra").write_text("unexpected")
            self.assertIn(".tmp/extra", candidate.product_files(dest, self.folder))
            file = dest / next(iter(pin))
            self.assertFalse(file.stat().st_mode & 0o222)
            file.chmod(0o600)
            with self.assertRaises(ValueError):
                candidate.product_files(dest, self.folder)
            file.write_bytes(b"draft")
            file.chmod(0o400)
            with self.assertRaises(ValueError):
                candidate.fixture(repo, base, dest, prepare=True)

    def test_parity_requires_fresh_independent_verdicts(self):
        cfg = {"engineer": "one", "qa": "two"}
        for selected in parity.METHODS:
            roles = {
                r: dict(agent=a, decision="pass", method=selected, run=uid(), task=uid())
                for r, a in cfg.items()
            }
            result = dict(roles=roles, method=selected)
            parity.verify_roles(cfg, result)
            for key in ("run", "task", "agent", "method", "decision"):
                old = roles["qa"][key]
                roles["qa"][key] = (
                    "different" if key in ("method", "decision") else roles["engineer"][key]
                )
                with self.assertRaises(ValueError):
                    parity.verify_roles(cfg, result)
                roles["qa"][key] = old

    def test_retained_answered_plan_does_not_authorize_another_question(self):
        start = dict(thread="session", question="stage")
        previous = {
            "Event": "HUMAN_TURN",
            "Session": "session",
            "Message Id": "m",
            "Open Questions": "plan",
        }
        history = [previous, {"Event": "QUESTION_ANSWERED", "Message Id": "m"}]
        turn = {"Session": "session", "Open Questions": "plan, stage"}
        self.assertTrue(wf.bound_question(history, turn, start))
        self.assertFalse(wf.bound_question(history[:1], turn, start))
        self.assertFalse(wf.bound_question(history, dict(turn, Session="wrong"), start))
        for invalid in (
            "stage, stage",
            "plan",
            "stage, unknown",
            "plan, stage, another",
        ):
            self.assertFalse(wf.bound_question(history, {**turn, "Open Questions": invalid}, start))

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = Path(tmp.name).resolve()
        self.host = SimpleNamespace(HERE=home, write=write, audit=Mock(), now=lambda: "now", vd=vd)
        self.cfg = dict(
            owner=uid(),
            parent=uid(),
            company=uid(),
            agent=uid(),
            chat=uid(),
            project=uid(),
            python="/offline/python",
        )
        self.task = dict(id=self.cfg["parent"], identifier="VP-99", projectId=self.cfg["project"])
        self.board = SimpleNamespace(user=self.cfg["owner"], call=self.api)
        self.rows = []
        self.documents = {}
        self.host.optional = lambda b, p: self.documents.get(p.split("/")[-1])
        self.host.report = self.report
        self.folder = home / self.cfg["parent"]
        self.scope = home / "aidlc/spaces/default/intents/test"
        self.thread = uid()
        self.scope.mkdir(parents=True)
        (self.scope.parent / "active-intent").write_text("test")
        unit = self.scope / "inception/units-generation/unit-of-work-dependency.md"
        unit.parent.mkdir(parents=True)
        unit.write_text(
            chr(96) * 3
            + "yaml\nunits:\n  - name: test-unit\n    kind: service\n    depends_on: []\n"
            + chr(96) * 3
        )
        req = self.scope / "inception/requirements-analysis/requirements.md"
        req.parent.mkdir()
        req.write_text("Test requirement")
        write(home / "decision-route.json", {})
        write(self.folder / "pins.json", {"main": "base"})
        self.log = []
        self.sequence = ["units-generation", *docs.EXTENDED]
        self.run = self.folder / "transitions" / uid()
        self.run.mkdir(parents=True)
        write(
            self.run / "owner.json",
            dict(interaction=self.run.name, target=dict(key="units-generation")),
        )
        self.fail = False

    def report(self, board, path, key, title, body, dest):
        rec = self.documents.setdefault(
            key, dict(id=uid(), latestRevisionId=uid(), body=body, key=key)
        )
        self.assertEqual(body, rec["body"])
        write(
            dest / "document.json",
            dict(
                document=rec["id"],
                revision=rec["latestRevisionId"],
                digest=wf.digest(body.strip().encode()),
            ),
        )
        return rec

    def api(self, path, method="GET", data=None):
        if path.endswith("/interactions"):
            if method == "POST":
                row = dict(
                    data,
                    id=uid(),
                    companyId=self.cfg["company"],
                    issueId=self.task["id"],
                    status="pending",
                    effectiveResolverPolicy="human_only",
                )
                self.rows.append(row)
                if self.fail:
                    self.fail = False
                    raise TimeoutError()
                return row
            return self.rows
        if "/documents/" in path:
            return self.documents[path.split("/")[-1]]
        raise AssertionError(path)

    def state(self, stage, flag="?"):
        idx = self.sequence.index(stage)
        flags = ["x" if i < idx else flag if i == idx else " " for i in range(len(self.sequence))]
        (self.scope / "aidlc-state.md").write_text(
            "\n".join(f"- [{f}] {k} — EXECUTE" for f, k in zip(flags, self.sequence))
        )
        out = wf.directory(self.scope, stage)
        out.mkdir(parents=True, exist_ok=True)
        for name in docs.STAGES[stage][1]:
            (out / name).write_text("# Test " + stage + " " + name)
        if stage in docs.BY_UNIT:
            write(out / "traceability.json", {})
        if stage == "delivery-planning":
            (self.scope / "verification").mkdir(exist_ok=True)
            (self.scope / "verification/phase-check-inception.md").write_text("Phase tested")
        return out

    def audit(self):
        audit = self.scope / "audit/log.md"
        audit.parent.mkdir(exist_ok=True)
        audit.write_text(
            "\n---\n".join("\n".join(f"**{k}**: {v}" for k, v in evt.items()) for evt in self.log)
        )

    def open(self, stage, kind="gate"):
        out = self.state(stage, "?" if kind == "gate" else "-")
        if kind == "plan-approval":
            write(
                self.folder / "pins.json",
                dict(
                    main="base",
                    entry="apps/assessment/vision_assessment/__main__.py",
                    openWork=[
                        dict(number=2, files=["README.md"]),
                        dict(number=4, files=["README.md", "tests/test_open.py"]),
                    ],
                ),
            )
            (out / "code-generation-plan.md").write_text(
                "# code-generation-plan.md\n\n## Ordered implementation steps\n"
                "- [ ] Step 1 — Implement in target `apps/assessment/vision_assessment/__main__.py`.\n"
                "- [ ] Step 2 — Write `tests/test_notice.py`.\n"
                "- [ ] Step 6 — Update the description in target `docs/recovery.md`.\n"
                "## References\nRead `README.md` and `tests/test_open.py`."
            )
        n = self.sequence.index(stage)
        q = uid()
        write(
            self.run / "start.json",
            dict(
                intent="test",
                stage=self.sequence[n - 1],
                target=stage,
                question="previous",
                thread=self.thread,
                events=len(self.log),
            ),
        )
        (self.run / "native.md").write_text("Choose an option for " + stage)
        self.log.append(dict(Event="STAGE_STARTED", Stage=stage))
        if kind == "gate" and stage not in ("delivery-planning", "build-and-test"):
            rel = ".aidlc-engine/reviews/" + stage + "/stage/review.json"
            record = dict(
                stage=stage,
                request_id=q,
                verdict="READY",
                reviewer="architect",
                body="Independent result",
                artifact_fingerprint="fp",
            )
            write(self.scope / rel, record)
            common = {
                "Stage": stage,
                "Request Id": q,
                "Reviewer": "architect",
                "Artifact Fingerprint": "fp",
            }
            self.log.extend(
                [
                    dict(common, Event="REVIEW_REQUESTED", **{"Review File": "review"}),
                    {
                        "Event": "SUBAGENT_COMPLETED",
                        "Agent Type": "architect",
                        "Agent ID": uid(),
                        "Review File Digest": "review=" + wf.digest(record["body"].encode()),
                    },
                    dict(
                        common,
                        Event="REVIEW_COMPLETED",
                        Verdict="READY",
                        **{
                            "Review Record": rel,
                            "Review Record Digest": "sha256:"
                            + wf.digest((self.scope / rel).read_bytes()),
                            "Review Verdict Dictated": "no",
                        },
                    ),
                ]
            )
        if kind == "verification-command":
            (self.scope / wf.COMMAND).write_text(candidate.command(self.cfg, self.task))
        if kind == "unit-checkpoint":
            self.log.append(dict(Event="CHECKPOINT_VERIFICATION_RECORDED"))
        self.log.append(
            {
                "Event": "STAGE_AWAITING_APPROVAL" if kind == "gate" else "QUESTION_ASKED",
                "Stage": stage,
                "Question Id": q,
                "Question Type": kind,
                "Question Chat": self.thread,
                "Next Stage": self.sequence[n + 1] if n + 1 < len(self.sequence) else "none",
                "Open Decisions": "0",
                "Sensor State": "test=passed",
            }
        )
        self.audit()
        return wf.snapshot(self.scope, self.run)

    def publish(self, state):
        return wf.publish(self.host, self.board, self.task, self.folder, self.run, state)

    def answer(self):
        row = self.rows[-1]
        status = "answered" if row["kind"] == "ask_user_questions" else "accepted"
        row.update(
            status=status,
            resolvedByUserId=self.board.user,
            resolvedAt="now",
            result=dict(outcome=status),
        )
        if status == "answered":
            row["result"]["answers"] = [
                dict(
                    questionId=row["payload"]["questions"][0]["id"],
                    optionIds=["reply"],
                    otherText="Keep the existing interface.",
                )
            ]
        return wf.read(self.folder / "checkpoint.json")

    def test_all_registered_stage_packets_and_owner_decisions(self):
        for stage in docs.EXTENDED:
            with self.subTest(stage=stage):
                state = self.open(stage)
                self.assertEqual(self.publish(state), "owner_review")
                saved = self.answer()
                self.assertEqual(wf.current(self.scope, self.folder, saved), state)
                answer = wf.resolve(self.board, self.cfg, saved)
                self.assertEqual(answer["stage"], stage)
                self.assertIn(docs.STAGES[stage][1][0], wf.present(state))
                self.run = self.folder / "transitions" / answer["interaction"]
                write(self.run / "owner.json", answer)
        self.assertEqual(len(self.rows), 8)

    def test_restore_completed_review_with_filled_answer_without_relaunch(self):
        stage = "contract-design"
        self.open(stage)
        questions = wf.directory(self.scope, stage) / (stage + "-questions.md")
        original = '## Q1. Format\n\n[Answer]: Use {"state": "AVAILABLE"} once.\n'
        questions.write_text(original)
        write(self.run / "next/key.json", dict(key=stage))
        before = wf.snapshot(self.scope, self.run)
        with patch.object(wf.stages, "launch") as launch:
            self.assertEqual(self.publish(before), "owner_review")
            self.assertEqual(self.publish(wf.snapshot(self.scope, self.run)), "owner_review")
            launch.assert_not_called()
        self.assertEqual(len(self.rows), 1)
        self.assertEqual(self.rows[0]["status"], "pending")
        self.assertEqual(self.rows[0]["payload"]["acceptLabel"], "Approve stage")
        self.assertIn(
            '**Answer** — Use {"state": "AVAILABLE"} once.',
            self.documents[stage]["body"],
        )
        self.assertIn(before["packet"]["review"]["body"], self.documents[stage]["body"])
        self.assertEqual(questions.read_text(), original)
        self.assertEqual(wf.read(self.run / "next/packet.json"), before["packet"])
        saved = wf.read(self.folder / "checkpoint.json")
        self.assertEqual(wf.current(self.scope, self.folder, saved), before)

    def test_recover_lost_response_then_dispatch_one_turn(self):
        state = self.open("contract-design")
        self.fail = True
        with self.assertRaises(TimeoutError):
            self.publish(state)
        self.assertEqual(self.publish(state), "owner_review")
        self.assertEqual(len(self.rows), 1)
        saved = self.answer()
        with patch.object(wf.stages, "launch") as op:
            result = wf.advance(
                self.host,
                self.board,
                self.cfg,
                self.task,
                self.folder,
                self.scope,
                saved,
                lambda: {"main": "base"},
            )
            self.assertEqual(result, "await_native_stage")
            op.assert_called_once()
            self.assertEqual(op.call_args.args[-1], "delivery-planning")

    def test_distinct_human_questions(self):
        for tag, kind in [
            ("answer-mode", "question"),
            ("verification-command", "command"),
            ("plan-approval", "implementation"),
            ("unit-checkpoint", "unit"),
        ]:
            state = self.open(wf.CODE, tag)
            self.publish(state)
            answer = wf.resolve(self.board, self.cfg, self.answer())
            self.assertEqual(answer["kind"], kind)
            self.run = self.folder / "transitions" / answer["interaction"]
            write(self.run / "owner.json", answer)

    def test_text_only_reply_continues_the_same_question_without_approval(self):
        state = self.open("delivery-planning", "stage-question")
        self.publish(state)
        saved = self.answer()
        answer = self.rows[-1]["result"]["answers"][0]
        text = "B. Defer selection. Require explicit command approval before verification."
        answer.update(optionIds=[], otherText=text)
        with patch.object(wf.stages, "launch") as launch:
            result = wf.advance(
                self.host,
                self.board,
                self.cfg,
                self.task,
                self.folder,
                self.scope,
                saved,
                lambda: {"main": "base"},
            )
        self.assertEqual(result, "await_native_stage")
        launch.assert_called_once()
        resumed, record, target = launch.call_args.args[-3:]
        self.assertEqual(resumed, state)
        self.assertEqual(target, "delivery-planning")
        self.assertEqual(record["interaction"], saved["interaction"])
        self.assertEqual(record["kind"], "question")
        self.assertEqual(record["answer"], "answered")
        self.assertEqual(record["reason"], text)
        self.assertFalse(record["implementation"])
        self.assertEqual(answer["optionIds"], [])
        self.assertEqual(len(self.rows), 1)

    def test_invalid_free_text_never_selects_an_option(self):
        self.publish(self.open("delivery-planning", "stage-question"))
        saved = self.answer()
        row = self.rows[-1]
        answer = row["result"]["answers"][0]
        for ids, text in (
            ([], None),
            ([], "  "),
            ([], "x" * 6001),
            ([], 1),
            (None, "B"),
            ("", "B"),
            (["missing"], "B"),
            (["reply", "reply"], "B"),
            (["reply"], ""),
        ):
            answer.update(optionIds=ids, otherText=text)
            with (
                self.subTest(ids=ids, size=len(str(text))),
                self.assertRaises(ValueError),
            ):
                wf.resolve(self.board, self.cfg, saved)
        answer.update(optionIds=[], otherText="B")
        row["resolvedByAgentId"] = uid()
        with self.assertRaises(ValueError):
            wf.resolve(self.board, self.cfg, saved)
        del row["resolvedByAgentId"]
        question = saved["card"]["payload"]["questions"][0]
        row["payload"]["questions"][0] = question
        for options in (
            [],
            [dict(id="reply")],
            [dict(id="x", freeText=True)],
            [dict(id="reply", freeText=True), dict(id="x", freeText=True)],
        ):
            question["options"] = options
            with self.subTest(options=options), self.assertRaises(ValueError):
                wf.resolve(self.board, self.cfg, saved)

    def autonomy_turn(self):
        question = dict(
            Event="DECISION_RECORDED",
            Stage="functional-design",
            Options="|Continue automatically: proceed|Review each checkpoint: ask|",
            **{"Question Id": "a", "Question Chat": self.thread},
        )
        turn = dict(
            Event="HUMAN_TURN",
            Session=self.thread,
            **{"Message Id": "m", "Open Questions": "a"},
        )
        mode = dict(Event="AUTONOMY_MODE_SET", Mode="autonomous", **{"Message Id": "m"})
        self.log = [question, turn, mode]
        self.audit()
        write(
            self.run / "start.json",
            dict(
                events=1,
                stage=question["Stage"],
                intent=self.scope.name,
                question="a",
                thread=self.thread,
            ),
        )
        write(self.run / "launch.json", dict(thread=self.thread))
        return dict(
            kind="question",
            reason="Continue automatically",
            answer="answered",
            interaction=self.run.name,
        )

    def test_autonomy_requires_bound_question_mode_and_message(self):
        owner = self.autonomy_turn()
        question, turn, mode = self.log
        self.assertEqual(wf.validate_turn(self.scope, self.run, owner), [turn, mode])
        for row, field in [
            (turn, {"Open Questions": "other"}),
            (mode, {"Message Id": "other"}),
            (mode, {"Mode": "gated"}),
            (question, {"Question Chat": uid()}),
            (owner, {"reason": "No"}),
            (owner, {"kind": "gate"}),
        ]:
            with patch.dict(row, field), self.assertRaises(ValueError):
                self.audit()
                wf.validate_turn(self.scope, self.run, owner)
        self.log.append(mode)
        self.audit()
        with self.assertRaises(ValueError):
            wf.validate_turn(self.scope, self.run, owner)
        self.log[-2:] = [dict(Event="AUTONOMY_MODE_SET", Mode="gated")]
        self.audit()
        wf.validate_turn(self.scope, self.run, dict(owner, reason="Review each checkpoint"))

    def test_retained_choice_only_closes_against_the_original_message(self):
        owner = self.autonomy_turn()
        write(self.run / "owner.json", owner)
        turn = {"Event": "HUMAN_TURN", "Message Id": "next", "Open Questions": "a"}
        closure = dict(
            Event="QUESTION_ANSWERED",
            Stage="functional-design",
            Details=owner["reason"],
        )
        session = self.run / wf.RESUME
        session.mkdir()
        path = session / "native.jsonl"

        def receipt(message):
            cmd = (
                "aidlc engine log answer --stage functional-design --details 'Continue automatically' --message "
                + message
            )
            result = dict(emitted="QUESTION_ANSWERED", stage="functional-design")
            return (
                json.dumps(
                    dict(
                        type="item.completed",
                        item=dict(
                            type="command_execution",
                            command=cmd,
                            exit_code=0,
                            aggregated_output=json.dumps(result),
                        ),
                    )
                )
                + "\n"
            )

        def valid():
            return wf.retained_choice(self.run, self.log, [turn, closure], turn)

        path.write_text(receipt("next"))
        self.assertFalse(valid())
        path.write_text(receipt("m") * 2)
        self.assertFalse(valid())
        path.write_text(receipt("m"))
        self.assertTrue(valid())
        with patch.dict(closure, Details="Approve plan"):
            self.assertFalse(valid())
        with patch.dict(turn, {"Open Questions": "a, other"}):
            self.assertFalse(valid())

    def test_refused_skip_needs_the_exact_unit_and_terminal_error(self):
        stage = "infrastructure-design"
        command = f"aidlc engine orchestrate report --stage {stage} --result skipped --reason 'No changes'"
        error = f'Cannot skip "{stage}" without naming its unit: the step in progress is "{stage}" for unit "test-unit".'
        item = dict(
            type="command_execution",
            status="completed",
            exit_code=0,
            command=command,
            aggregated_output=json.dumps(dict(kind="error", message=error)),
        )
        path = self.run / "native.jsonl"

        def append(record):
            with path.open("a") as out:
                print(json.dumps(dict(type="item.completed", item=record)), file=out)

        append(item)
        self.assertEqual(wf.refused_unit_report(self.run, "test-unit"), stage)
        self.assertIsNone(wf.refused_unit_report(self.run, "another"))
        for record in [
            dict(item, command=command + " --unit test-unit"),
            dict(item, aggregated_output='{"kind":"done"}'),
            dict(item, aggregated_output="unconfirmed"),
        ]:
            append(record)
            self.assertIsNone(wf.refused_unit_report(self.run, "test-unit"))

    def test_unit_resume_is_once_and_never_approves(self):
        owner = self.autonomy_turn()
        stage = "infrastructure-design"
        unit = "test-unit"
        self.state("functional-design", "-")
        with (self.scope / "aidlc-state.md").open("a") as out:
            print("\n- **Construction Autonomy Mode**: autonomous", file=out)
        evidence = wf.directory(self.scope, stage) / "stage-evidence.md"
        evidence.parent.mkdir(parents=True)
        evidence.write_text("No infrastructure changes")
        directive = self.scope / ".aidlc-engine/active-directive.json"
        write(directive, dict(kind="run-stage", stage=stage, unit=unit))
        with (
            patch.object(wf, "refused_unit_report", return_value=stage),
            patch.object(wf, "reviewed_units", return_value={"functional-design": "pin"}),
        ):

            def boundary():
                return wf.resume_boundary(self.scope, self.run, owner, self.log[1:])

            original = boundary()
            self.assertIn("--unit test-unit --result skipped", wf.resume_text(original, owner))
            self.assertNotIn(owner["reason"], wf.resume_text(original, owner))
            write(directive, dict(kind="run-stage", stage=stage, unit="different"))
            with self.assertRaises(ValueError):
                boundary()
            write(directive, dict(kind="run-stage", stage=stage, unit=unit))
            self.log.append(dict(Event="UNIT_SKIPPED", Stage=stage, Unit=unit))
            self.audit()
            with self.assertRaises(ValueError):
                boundary()
            skipped = self.log.pop()
            self.audit()
            write(self.run / wf.RESUME / "start.json", original)
            write(self.run / wf.RESUME / "owner.json", owner)
            with self.assertRaises(ValueError):
                boundary()
            self.log.extend([dict(Event="HUMAN_TURN", Session=self.thread), skipped])
            self.audit()
            wf.validate_turn(self.scope, self.run, owner)
            for extra in [
                skipped,
                dict(Event="GATE_APPROVED"),
                dict(Event="PLAN_APPROVAL_RECORDED"),
                dict(Event="UNIT_STARTED", Stage="functional-design"),
            ]:
                self.log.append(extra)
                self.audit()
                with self.assertRaises(ValueError):
                    wf.validate_turn(self.scope, self.run, owner)
                self.log.pop()
            self.log[0]["Stage"] = "different"
            self.audit()
            with self.assertRaises(ValueError):
                wf.validate_turn(self.scope, self.run, owner)

    def test_plan_pins_native_form_but_only_shows_bound_actions(self):
        state = self.open(wf.CODE, "plan-approval")
        questions = wf.directory(self.scope, wf.CODE) / "code-generation-questions.md"
        questions.write_text(
            "[Approval Fingerprint]: sha256:v3:test\n[Planned Source]: test\n[Answer]:"
        )
        state = wf.snapshot(self.scope, self.run)
        self.publish(state)
        saved = wf.read(self.folder / "checkpoint.json")
        body = self.documents[saved["target"]["key"]]["body"]
        for label in (
            "Approve plan",
            "Request changes",
            "code-generation-plan.md",
            "unit-test-instructions.md",
        ):
            self.assertIn(label, body)
        for hidden in (
            "[Approval Fingerprint]",
            "[Planned Source]",
            "[Answer]",
            "Choose an option",
        ):
            self.assertNotIn(hidden, body)
        self.assertIn("code-generation-questions.md", state["packet"]["artifacts"])
        questions.write_text("Another question")
        with self.assertRaises(ValueError):
            wf.current(self.scope, self.folder, saved)

    def test_conflicting_plan_only_allows_revision_before_approval(self):
        self.open(wf.CODE, "plan-approval")
        plan = wf.directory(self.scope, wf.CODE) / "code-generation-plan.md"
        plan.write_text(plan.read_text().replace("docs/recovery.md", "README.md"))
        state = wf.snapshot(self.scope, self.run)
        self.publish(state)
        self.publish(state)
        self.assertEqual(len(self.rows), 1)
        payload = self.rows[0]["payload"]
        self.assertNotIn("acceptLabel", payload)
        self.assertEqual(payload["submitLabel"], "Request changes")
        body = next(iter(self.documents.values()))["body"]
        for expected in ("README.md", "outside", "PR #2", "PR #4", "Request changes"):
            self.assertIn(expected, body)
        self.assertNotIn("Approve plan", body)
        saved = self.answer()
        answer = wf.resolve(self.board, self.cfg, saved)
        self.assertEqual((answer["kind"], answer["answer"]), ("implementation", "rejected"))
        pins = wf.read(self.folder / "pins.json")
        with (
            patch.object(wf.stages, "launch") as launch,
            patch.object(candidate, "prepare") as prepare,
        ):
            wf.advance(
                self.host,
                self.board,
                self.cfg,
                self.task,
                self.folder,
                self.scope,
                saved,
                lambda: pins,
            )
            prepare.assert_not_called()
            record = launch.call_args.args[-2]
            prompt = wf.prompt(self.task, record, state, wf.CODE)
            self.assertIn("Request Changes", prompt)
            self.assertIn("No product writes", prompt)
            self.assertIn("tests/test_open.py", prompt)
            self.assertIn("docs/*.md", prompt)
            self.assertFalse((self.folder / "signed").exists())

    def test_plan_and_diff_share_the_same_scope(self):
        state = self.open(wf.CODE, "plan-approval")
        plan = state["packet"]["artifacts"]["code-generation-plan.md"]
        pins = wf.read(self.folder / "pins.json")
        self.assertFalse(candidate.plan_conflicts(pins, self.task, plan))
        revised = plan.replace("docs/recovery.md", "changes/vp-99/candidate/docs/recovery.md")
        self.assertFalse(candidate.plan_conflicts(pins, self.task, revised))
        revised = revised.replace("## References", "Do not edit `README.md`.\n## References")
        self.assertFalse(candidate.plan_conflicts(pins, self.task, revised))
        self.assertTrue(candidate.plan_conflicts(pins, self.task, plan + "\n" + plan))
        for extra in (
            "README.md",
            "tests/test_open.py",
            "docs/../README.md",
            "tools/run.py",
            "changes/vp-98/candidate/docs/other.md",
            "/docs/other.md",
        ):
            text = plan.replace("## References", f"Also update `{extra}`.\n## References")
            self.assertTrue(candidate.plan_conflicts(pins, self.task, text), extra)
        bare = plan.replace("## References", "Update README.md.\n## References")
        self.assertTrue(candidate.plan_conflicts(pins, self.task, bare))
        self.assertTrue(candidate.plan_conflicts(pins, self.task, "No targets"))

    def test_legacy_approval_is_rechecked_before_preparing_candidate(self):
        self.open(wf.CODE, "plan-approval")
        plan = wf.directory(self.scope, wf.CODE) / "code-generation-plan.md"
        plan.write_text(plan.read_text().replace("docs/recovery.md", "README.md"))
        with patch.object(candidate, "plan_conflicts", return_value=[]):
            self.publish(wf.snapshot(self.scope, self.run))
        saved = self.answer()
        with (
            patch.object(candidate, "prepare") as prepare,
            self.assertRaisesRegex(ValueError, "README"),
        ):
            wf.advance(
                self.host,
                self.board,
                self.cfg,
                self.task,
                self.folder,
                self.scope,
                saved,
                lambda: wf.read(self.folder / "pins.json"),
            )
        prepare.assert_not_called()

    def test_revision_requires_a_new_acceptance_and_pristine_export(self):
        state = self.open(wf.CODE, "plan-approval")
        self.publish(state)
        first = wf.resolve(self.board, self.cfg, self.answer())
        home = self.folder / "signed"
        write(home / "plan.json", first)
        dest = candidate.work(self.scope, self.task)
        for path in (home / "candidate", dest):
            path.mkdir(parents=True)
            (path / "README.md").write_text("unchanged")
        revised = dict(first, interaction=uid(), target=dict(first["target"], revisionId=uid()))

        def prepare(record):
            candidate.prepare(self.host, self.cfg, self.task, self.scope, self.folder, record)

        with patch.object(
            candidate,
            "git",
            side_effect=lambda _, cmd, *args: "base" if cmd == "rev-parse" else "",
        ):
            with self.assertRaises(ValueError):
                prepare(dict(revised, kind="question", answer="answered"))
            prepare(revised)
            prepare(revised)
            self.assertEqual(wf.read(home / "plan.json"), first)
            self.assertEqual(wf.read(home / ("plan-" + revised["interaction"] + ".json")), revised)
            (dest / "README.md").write_text("modified")
            with self.assertRaises(ValueError):
                prepare(dict(revised, interaction=uid()))

    def test_follow_up_question_pins_form_and_reconciles_one_owner_choice(self):
        self.publish(self.open(wf.CODE, "plan-approval"))
        original = self.answer()
        approved = wf.resolve(self.board, self.cfg, original)
        self.run = self.folder / "transitions" / original["interaction"]
        write(self.run / "owner.json", approved)
        self.open(wf.CODE, "stage-question")
        self.log[-1].update(
            Decision="Change the documentation target?",
            Options="|Authorize a plan revision for docs/recovery.md.|Stop here.|Other (please specify)",
        )
        self.audit()
        (self.run / "native.md").write_text(
            "1. **Authorize a plan revision** for docs/recovery.md.\n2. Stop here."
        )
        form = wf.directory(self.scope, wf.CODE) / "code-generation-questions.md"
        form.write_text(
            "## Plan Approval\n[Approval Fingerprint]: sha256:v3:test\n"
            "[Planned Source]: previous\n[Answer]: A. Approve Plan\n"
            "## Pending\nA. Authorize\nB. Stop\n[Answer]:\nPreserve the previous scope."
        )
        state = wf.snapshot(self.scope, self.run)
        self.fail = True
        with self.assertRaises(TimeoutError):
            self.publish(state)
        self.publish(state)
        self.assertEqual(len(self.rows), 2)
        current = wf.read(self.folder / "checkpoint.json")
        self.assertEqual(wf.current(self.scope, self.folder, current), state)
        body = self.documents[current["target"]["key"]]["body"]
        for text in (
            "**A.**",
            "**B.**",
            "Preserve the previous scope.",
            original["target"]["key"],
        ):
            self.assertIn(text, body)
        for text in (
            "[Answer]",
            "Approve Plan",
            "[Planned Source]",
            "[Approval Fingerprint]",
        ):
            self.assertNotIn(text, body)
        payload = self.rows[-1]["payload"]
        self.assertEqual(payload["submitLabel"], "Submit answer")
        options = payload["questions"][0]["options"]
        self.assertEqual([o["id"] for o in options], ["choice-a", "choice-b", "reply"])
        self.assertEqual(options[0]["label"], "A. Authorize a plan revision")
        saved = self.answer()
        self.rows[-1]["result"]["answers"][0].update(optionIds=["choice-a"], otherText=None)
        record = wf.resolve(self.board, self.cfg, saved)
        self.assertEqual(record["reason"], options[0]["description"])
        self.assertEqual(record["answer"], "answered")
        prompt = wf.prompt(self.task, dict(record, implementation=True), state, wf.CODE)
        self.assertIn("new native Plan Approval", prompt)
        self.assertNotIn("permits isolated implementation", prompt)
        form.write_text(form.read_text() + " Changed.")
        with self.assertRaises(ValueError):
            wf.current(self.scope, self.folder, saved)

    def test_current_question_links_cannot_escape_validation(self):
        self.open(wf.CODE, "stage-question")
        form = wf.directory(self.scope, wf.CODE) / "code-generation-questions.md"
        form.write_text("## Pending\n[Answer]:\n[untrusted]: https://example.invalid")
        with self.assertRaisesRegex(ValueError, "Unsupported link"):
            self.publish(wf.snapshot(self.scope, self.run))
        self.assertFalse(self.rows)
        self.assertFalse(self.documents)

    def test_retained_free_answer_requires_matching_original_receipt(self):
        state = self.open(wf.CODE, "stage-question")
        self.publish(state)
        saved = self.answer()
        answer = wf.resolve(self.board, self.cfg, saved)
        previous = self.folder / "transitions" / answer["interaction"]
        write(
            previous / "start.json",
            dict(
                intent="test",
                stage=wf.CODE,
                events=len(self.log),
                thread=self.thread,
                question=state["question"],
            ),
        )
        write(previous / "launch.json", dict(thread=self.thread))
        write(previous / "exit.json", dict(code=0))
        write(previous / "owner.json", answer)
        source = dict(
            Event="HUMAN_TURN",
            Session=self.thread,
            **{"Message Id": "m", "Open Questions": state["question"]},
        )
        receipt = dict(Event="QUESTION_ANSWERED", Stage=wf.CODE, Details=answer["reason"])
        start = dict(thread=self.thread, question="new", intent="test")
        later = self.folder / "transitions" / uid()
        write(later / "start.json", start)
        turn = dict(Session=self.thread, **{"Open Questions": state["question"] + ", new"})
        history = [*self.log, dict(Event="SESSION_RESUMED"), source, receipt]
        self.assertTrue(wf.bound_question(history, turn, start, later))
        for invalid in [
            history[:-1],
            [*history, receipt],
            [*history[:-1], dict(receipt, Details="other")],
            [*history[:-1], dict(receipt, Stage="another")],
            [*history[:-1], dict(receipt, **{"Message Id": "another"})],
        ]:
            self.assertFalse(wf.bound_question(invalid, turn, start, later))
        write(previous / "exit.json", dict(code=1))
        self.assertFalse(wf.bound_question(history, turn, start, later))

    def test_unit_methods_restrict_selection_and_fail_on_missing_modules(self):
        root = self.host.HERE
        export = root / "changes/vp-99/candidate"
        tests = export / "tests"
        tests.mkdir(parents=True)
        (tests / "test_unrelated.py").write_text("raise Exception('no discovery')")
        test = tests / "test_focus.py"
        test.write_text(
            "import unittest,tempfile,pathlib\nclass Case(unittest.TestCase):\n"
            "    def test_temp(self):\n"
            "        root=pathlib.Path(__file__).parent.parent\n"
            "        self.assertTrue(pathlib.Path(tempfile.gettempdir()).is_relative_to(root))\n"
        )
        cfg = dict(self.cfg, python=sys.executable)
        for mode in method.ec.UNIT_METHODS:
            for name, expected in [("test_focus.py", 0), ("test_missing.py", 1)]:
                cmd = method.command(cfg, self.task, ["tests/" + name], mode)
                self.assertLessEqual(len(cmd), 1024)
                out = subprocess.run(shlex.split(cmd), cwd=root, capture_output=True, timeout=10)
                self.assertEqual(out.returncode, expected, out.stderr)
                self.assertEqual(list(export.iterdir()), [tests])
        for path in [
            "../test_other.py",
            "tests/test_bad;exit.py",
            "tests/*",
            "tools/check.py",
        ]:
            with self.assertRaises(ValueError):
                method.command(cfg, self.task, [path], "named-modules")

    def test_two_distinct_method_verdicts_and_immutable_inputs(self):
        state = self.open(wf.CODE, "plan-approval")
        packet = state["packet"]
        packet["artifacts"][method.TESTS] = "unittest explicit Unit-scoped command deferred"
        packet["artifacts"][method.PLAN] += "\nAC1.1.1"
        task = dict(self.task, description="Request")
        self.cfg.update(engineer=uid(), qa=uid())
        stories = self.scope / "inception/user-stories/stories.md"
        stories.parent.mkdir()
        stories.write_text("AC1.1.1")
        base = self.folder / "user-stories-one"
        write(
            base / "approved-files.json",
            {"inception/requirements-analysis/requirements.md": wf.digest(b"Test requirement")},
        )
        write(
            base / "gate-one/fingerprints.json",
            {"stories.md": wf.digest(stories.read_bytes())},
        )
        write(base / "gate-one/coverage.json", {"criteria": ["AC1.1.1"]})
        for path in (
            self.folder / "signed/candidate",
            candidate.work(self.scope, task),
        ):
            path.mkdir(parents=True)
            (path / "test").write_text("before")
        board = SimpleNamespace(user=self.cfg["owner"], call=Mock(return_value=[]))
        approval = dict(
            kind="implementation",
            answer="accepted",
            owner=board.user,
            interaction=uid(),
            target=dict(issueId=task["id"], revisionId=uid()),
        )
        verdicts = {
            role: dict(agent=self.cfg[role], run=uid(), method="named-modules", decision="pass")
            for role in ("engineer", "qa")
        }

        def vote(_board, _cfg, role, *args):
            return verdicts[role]

        with (
            patch.object(method.dispatch, "assign", return_value=({}, self.folder, "key")),
            patch.object(method.dispatch, "decision", side_effect=vote),
        ):
            decision = method.select(
                self.host,
                board,
                self.cfg,
                task,
                self.folder,
                self.scope,
                packet,
                approval,
            )
            self.assertEqual(method.pinned(self.cfg, task, self.folder, self.scope), decision)
            self.assertEqual(
                method.proposed(self.cfg, task, self.folder, self.scope),
                decision["command"],
            )
            self.assertNotIn("check.py", decision["command"])
            proposal = dict(
                question="proposal",
                thread=self.thread,
                packet=dict(packet, kind="command", command=decision["command"]),
            )
            self.log.append(
                {
                    "Event": "DECISION_RECORDED",
                    "Question Id": "proposal",
                    "Question Type": "verification-command",
                    "Question Chat": self.thread,
                    "Command SHA-256": wf.digest(decision["command"].encode()),
                }
            )
            self.audit()
            method.check_proposal(self.cfg, task, self.folder, self.scope, proposal)
            for name in (method.PLAN, method.TESTS):
                changed = dict(packet["artifacts"])
                changed[name] += " drift"
                with self.assertRaises(ValueError):
                    method.check_proposal(
                        self.cfg,
                        task,
                        self.folder,
                        self.scope,
                        dict(proposal, packet=dict(proposal["packet"], artifacts=changed)),
                    )
            self.log[-1]["Command SHA-256"] = "stale"
            self.audit()
            with self.assertRaises(ValueError):
                method.check_proposal(self.cfg, task, self.folder, self.scope, proposal)
            with self.assertRaises(ValueError):
                method.pinned(
                    dict(self.cfg, qa=self.cfg["engineer"]),
                    task,
                    self.folder,
                    self.scope,
                )
            verdicts["qa"]["method"] = "explicit-files"
            with self.assertRaises(ValueError):
                method.select(
                    self.host,
                    board,
                    self.cfg,
                    task,
                    self.folder,
                    self.scope,
                    packet,
                    approval,
                )
            stories.write_text("AC1.1.1 changed")
            with self.assertRaises(ValueError):
                method.pinned(self.cfg, task, self.folder, self.scope)

    def test_owner_binding(self):
        self.publish(self.open("contract-design"))
        saved = self.answer()
        self.rows[-1]["resolvedByAgentId"] = uid()
        with self.assertRaises(ValueError):
            wf.resolve(self.board, self.cfg, saved)
        del self.rows[-1]["resolvedByAgentId"]
        self.documents["contract-design"]["body"] = "Another document"
        with self.assertRaises(ValueError):
            wf.resolve(self.board, self.cfg, saved)

    def test_native_mismatch(self):
        self.publish(self.open("contract-design"))
        saved = self.answer()
        (wf.directory(self.scope, "contract-design") / "contract-summary.md").write_text("changed")
        with self.assertRaises(ValueError):
            wf.current(self.scope, self.folder, saved)
        self.log[-1]["Question Chat"] = uid()
        self.audit()
        with self.assertRaises(ValueError):
            wf.snapshot(self.scope, self.run)

    def test_reviewer_tamper(self):
        self.open("functional-design")
        self.log[-2]["Review Record Digest"] = "wrong"
        self.audit()
        with self.assertRaises(ValueError):
            wf.snapshot(self.scope, self.run)

    def test_approval_scope(self):
        state = self.open("contract-design")
        self.publish(state)
        approved = wf.resolve(self.board, self.cfg, self.answer())
        with self.assertRaises(ValueError):
            candidate.prepare(self.host, self.cfg, self.task, self.scope, self.folder, approved)
        with self.assertRaises(ValueError):
            finish.publication(self.host, self.task, self.folder, {}, approved, {})
        with self.assertRaises(ValueError):
            candidate.commit(self.host, self.folder, {}, self.task, approved)
        self.assertIn("No product writes", wf.prompt(self.task, approved, state, state["next"]))

    def test_stale_refs_and_conflicting_files(self):
        with self.assertRaises(ValueError):
            finish.confirm_refs(self.folder, {"main": "another"})
        files = [
            "apps/assessment/vision_assessment/core.py",
            "tests/test_notice.py",
            "docs/feature.md",
        ]
        pins = dict(entry=files[0], openWork=[])
        candidate.allowed(pins, files)
        for extra in (
            "../escape.py",
            "apps/perception/file.py",
            "tools/check.py",
            "tests/added.sh",
        ):
            with self.assertRaises(ValueError):
                candidate.allowed(pins, [*files, extra])
        pins["openWork"].append(dict(files=[files[1]]))
        with self.assertRaises(ValueError):
            candidate.allowed(pins, files)

    def test_measurement_thresholds(self):
        data = dict(
            latenciesNs=[1] * 1000,
            workload="a" * 64,
            parity="b" * 64,
            clock="monotonic_ns",
            resolutionNs=1,
            warmupNs=30 * 10**9,
            elapsedNs=120 * 10**9,
        )
        values = candidate.sample(data, 150 * 10**9)
        for key, bad in (
            ("warmupNs", 1),
            ("elapsedNs", 1),
            ("latenciesNs", [1] * 999),
            ("resolutionNs", 0),
        ):
            with self.assertRaises(ValueError):
                candidate.sample({**data, key: bad}, 150 * 10**9)
        rows = [
            dict(
                values,
                arm="base" if i % 4 in (0, 3) else "candidate",
                parity="hash",
                workload="same",
            )
            for i in range(40)
        ]
        self.assertEqual(candidate.comparison(rows)["status"], "pass")
        rows[1]["p95Ns"] += 1
        self.assertEqual(candidate.comparison(rows)["status"], "inconclusive")
        for r in rows:
            if r["arm"] == "candidate":
                r["p95Ns"] = 2
        self.assertEqual(candidate.comparison(rows)["status"], "regression")
        rows[-1]["parity"] = "changed"
        with self.assertRaises(ValueError):
            candidate.comparison(rows)
        with self.assertRaises(ValueError):
            candidate.comparison(rows[:-1])

    def test_signed_handoff_until_coordinator_reply(self):
        profile = profiles.load("vision-pilot")
        self.enterContext(
            patch.object(profiles, "REGISTRATION", self.folder.resolve() / "registration.json")
        )
        write(
            profiles.REGISTRATION,
            profiles.registration(profile, {k: k for k in profiles.BINDINGS}),
        )
        # The host actions are fakes. The cards, file receipts and flow use the production adapter.
        self.task.update(description="Project change v1 · Assessment", status="in_review")
        state = self.open(wf.BUILD)
        home = self.folder / "signed"
        home.mkdir()
        (home / "candidate").mkdir()
        candidate.work(self.scope, self.task).mkdir(parents=True)
        write(home / "plan.json", {})
        head = "a" * 40
        seal = dict(base="base", tree="b" * 40, patch="diff", names=["test"])
        links = {
            "report": docs.document_link(self.task, "report"),
            "log": docs.document_link(self.task, "log"),
        }
        for key in links:
            self.documents[key] = dict(key=key, latestRevisionId=uid(), body="evidence")
        proof = dict(head=head, links=links)
        pr = dict(headRefOid=head, number=5, url="https://github.com/example/example/pull/5")

        def verify(*args):
            write(home / "verified.json", proof)
            return proof

        def submit(*args):
            write(home / "published.json", pr)
            return pr

        def fresh():
            rows = (
                [dict(number=5, head=head, draft=True, base="base")]
                if (home / "published.json").exists()
                else []
            )
            return dict(main="base", openWork=rows, profile=profiles.identity(profile))

        write(self.folder / "pins.json", fresh())

        def process(saved):
            return wf.advance(
                self.host,
                self.board,
                self.cfg,
                self.task,
                self.folder,
                self.scope,
                saved,
                fresh,
            )

        with (
            patch.object(candidate, "freeze", return_value=seal),
            patch.object(candidate, "commit", return_value=head) as commit,
            patch.object(finish, "checks", side_effect=verify) as tests,
            patch.object(finish, "publication", side_effect=submit) as publish,
            patch.object(wf.stages, "launch") as launch,
        ):
            finish.signed_request(
                self.host,
                self.board,
                self.task,
                self.folder,
                self.scope,
                self.run,
                state,
            )
            commit.assert_not_called()
            self.assertEqual(self.rows[-1]["payload"]["acceptLabel"], "Authorize sign-off")
            self.assertEqual(process(self.answer()), "owner_review")
            commit.assert_called_once()
            tests.assert_called_once()
            publish.assert_not_called()
            self.assertEqual(self.rows[-1]["payload"]["acceptLabel"], "Open draft PR")
            self.assertEqual(process(self.answer()), "owner_review")
            publish.assert_called_once()
            launch.assert_not_called()
            self.assertEqual(self.rows[-1]["payload"]["acceptLabel"], "Approve stage")
            approved = self.answer()
            self.assertEqual(process(approved), "await_native_stage")
            launch.assert_called_once()
            self.assertEqual(launch.call_args.args[-1], "none")
            owner = launch.call_args.args[-2]
        run = self.folder / "transitions" / owner["interaction"]
        write(run / "owner.json", owner)
        write(
            run / "start.json",
            dict(
                stage=wf.BUILD,
                target="none",
                thread=self.thread,
                question=state["question"],
                events=len(self.log),
            ),
        )
        self.log.extend(
            [
                {
                    "Event": "HUMAN_TURN",
                    "Session": self.thread,
                    "Message Id": "m",
                    "Open Questions": state["question"],
                },
                {
                    "Event": "GATE_APPROVED",
                    "Stage": wf.BUILD,
                    "Message Id": "m",
                    "Person Reply": json.dumps(owner),
                },
                dict(Event="STAGE_COMPLETED", Stage=wf.BUILD),
                {"Event": "PHASE_VERIFIED", "Phase boundary": "construction → end"},
                dict(Event="WORKFLOW_COMPLETED"),
            ]
        )
        self.audit()
        with (self.scope / "aidlc-state.md").open("a") as out:
            out.write("\n- **Status**: Completed\n")
        file = self.scope / "aidlc-state.md"
        file.write_text(file.read_text().replace("[?]", "[x]"))
        self.host.transition = Mock()
        with patch.object(finish, "git", return_value=head):
            self.assertEqual(process(approved), "await_coordinator")
        self.host.transition.assert_called_once()
        self.task["status"] = "done"
        with patch.object(finish.completion, "delivery", side_effect=[None, dict(event=uid())]):
            self.assertEqual(
                finish.delivery(self.host, self.board, self.cfg, self.task, self.folder),
                "await_coordinator",
            )
            self.assertFalse((self.folder / "returned.json").exists())
            self.assertEqual(
                finish.delivery(self.host, self.board, self.cfg, self.task, self.folder),
                "returned",
            )
        self.log.append(self.log[-1])
        self.audit()
        with self.assertRaises(ValueError):
            process(approved)
        self.host.transition.assert_called_once()

    def test_pinned_contract_option_stays_advisory_until_selected(self):
        import vision_candidate as source

        self.open("contract-design", "stage-question")
        self.log[-1]["Decision"] = "Choose a recovery diagnostic format"
        self.audit()
        state = wf.snapshot(self.scope, self.run)
        pins = {
            "main": "base",
            "entry": "apps/assessment/entry.py",
            "openWork": [
                dict(
                    number=33,
                    head="a" * 40,
                    base="base",
                    draft=True,
                    files=["README.md", "apps/perception/file.py"],
                )
            ],
        }
        write(self.folder / "pins.json", pins)
        sample = (
            b"state=AVAILABLE reason=PUBLICATION_RECOVERED "
            + bytes([96])
            + b"Perception publication recovered"
            + bytes([96])
        )
        with patch.object(source, "cmd", return_value=sample) as api:
            state = wf.suggestions(self.host, {"source": "fake"}, self.folder, self.run, state)
            self.publish(state)
            api.assert_called_once()
        self.assertEqual(self.rows[-1]["status"], "pending")
        self.assertEqual(len(self.rows[-1]["payload"]["questions"][0]["options"]), 3)
        saved = self.answer()
        reply = self.rows[-1]["result"]["answers"][0]
        reply.update(optionIds=[], otherText="My own format.")
        self.assertEqual(wf.resolve(self.board, self.cfg, saved)["reason"], "My own format.")
        reply.update(optionIds=["use-format"], otherText=None)
        self.assertEqual(wf.current(self.scope, self.folder, saved), state)
        record = wf.resolve(self.board, self.cfg, saved)
        self.assertIn("Assessment publication recovered", record["reason"])
        self.assertEqual(record["answer"], "answered")
        self.assertEqual(record["kind"], "question")
        self.rows[-1]["result"]["answers"][0]["otherText"] = "replace the proposal"
        with self.assertRaises(ValueError):
            wf.resolve(self.board, self.cfg, saved)
        self.assertFalse(wf.recovery_options(pins, "no comparable format"))

    def test_qa_cannot_take_reviewer_assignment(self):
        import vision_execution as ec
        import project_change as change

        cfg = dict(
            self.cfg,
            lead=uid(),
            qa=uid(),
            reviewer=uid(),
            engineer=uid(),
            workspace=uid(),
            roleWorkspace=uid(),
        )
        project = dict(
            status="in_progress",
            id=cfg["project"],
            leadAgentId=cfg["lead"],
            companyId=cfg["company"],
            decisionOwnerUserId=cfg["owner"],
        )
        parent = dict(
            self.task,
            companyId=cfg["company"],
            originIssueId=cfg["chat"],
            createdByAgentId=cfg["agent"],
            assigneeAgentId=cfg["lead"],
            projectWorkspaceId=cfg["workspace"],
            status="in_review",
            description=change.MARKER + " · Assessment",
        )
        role = "reviewer"
        briefing = dict(assignment=parent["description"])
        key = change.fingerprint(briefing)
        task = dict(
            id=uid(),
            parentId=parent["id"],
            companyId=cfg["company"],
            projectId=cfg["project"],
            projectWorkspaceId=cfg["roleWorkspace"],
            status="in_progress",
            assigneeAgentId=cfg[role],
            title=ec.CANDIDATE_JOBS[role],
            description=ec.detail(role, parent, key),
        )
        ticket = dict(task=task["id"], parent=parent["id"], key=key, role=role, briefing=briefing)
        run = dict(
            status="running",
            companyId=cfg["company"],
            agentId=cfg[role],
            issueId=task["id"],
        )
        self.assertEqual(ec.candidate_context(cfg, project, parent, task, run, ticket), role)
        with self.assertRaises(ValueError):
            ec.candidate_context(cfg, project, parent, task, dict(run, agentId=cfg["qa"]), ticket)
