# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Offline dispatch, replay and document checks for the project worker."""

import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/engineering"))
import vision_workflow as delivery
import project_stages as stages

sys.path.pop(0)


def uid():
    return str(uuid4())


def write(file, data):
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(json.dumps(data))


class StageHandoff(unittest.TestCase):
    def setUp(self):
        # The worker imports stage handlers lazily, even when this suite runs alone.
        tools = str(Path(delivery.__file__).parent)
        self.enterContext(patch.object(sys, "path", [tools, *sys.path]))
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = self.home = Path(tmp.name).resolve()
        self.host = SimpleNamespace(
            ROOT=home,
            HERE=home,
            write=write,
            now=lambda: "now",
            audit=Mock(),
            vd=SimpleNamespace(journal=Mock(), Hold=RuntimeError),
        )
        self.board = Mock(user=uid())
        cfg = self.cfg = dict(
            owner=self.board.user,
            parent=uid(),
            chat=uid(),
            project=uid(),
            company=uid(),
            agent=uid(),
            lead=uid(),
        )
        self.task = dict(
            id=cfg["parent"],
            identifier="EX-13",
            status="in_review",
            originIssueId=cfg["chat"],
            createdByAgentId=cfg["agent"],
            assigneeAgentId=cfg["lead"],
            description=delivery.change.MARKER + " · Assessment",
        )
        self.target = dict(
            issueId=cfg["parent"], key="domain-design", documentId=uid(), revisionId=uid()
        )
        self.saved = dict(question="abcd", interaction=uid(), target=self.target, packet="pin")
        self.answer = dict(
            id=self.saved["interaction"],
            companyId=cfg["company"],
            issueId=cfg["parent"],
            status="accepted",
            kind="request_confirmation",
            continuationPolicy="none",
            addresseeUserId=cfg["owner"],
            resolvedByUserId=cfg["owner"],
            resolvedAt="now",
            effectiveResolverPolicy="human_only",
            resolverPolicy="human_only",
            result=dict(outcome="accepted"),
            idempotencyKey="change-" + cfg["parent"] + "-abcd",
            payload=dict(
                target=self.target, acceptLabel="Approve stage", rejectLabel="Request changes"
            ),
        )
        self.pin = dict(
            document=self.target["documentId"],
            revision=self.target["revisionId"],
            digest=stages.digest(b"text"),
        )
        self.folder = home / "evidence/coordinator/changes" / cfg["parent"]
        write(self.folder / "intent.json", {})
        write(self.folder / "checkpoint.json", self.saved)
        write(home / "execution.json", cfg)
        write(home / "decision-route.json", {})
        write(home / "paperclip/agent-tools/sdv-coordinator/evidence.json", dict(draft={}))
        self.run = self.folder / "transitions" / self.answer["id"]
        self.scope = home / "aidlc/spaces/default/intents/intent"
        self.scope.mkdir(parents=True)
        self.thread = uid()

    def api(self, path):
        if "?projectId=" in path:
            return [self.task]
        if path.endswith("/interactions"):
            return [self.answer]
        if "/documents/" in path:
            return dict(id=self.pin["document"], latestRevisionId=self.pin["revision"], body="text")
        if path.endswith(self.cfg["parent"]):
            return self.task
        return {}

    def test_worker_accepts_formal_and_ignores_pending(self):
        self.board.call.side_effect = self.api
        with patch.object(stages, "advance", return_value="await_native_stage") as call:
            self.answer["status"] = "pending"
            self.assertEqual(delivery.tick(self.host, self.board), 0)
            call.assert_not_called()
            self.answer["status"] = "accepted"
            self.assertEqual(delivery.tick(self.host, self.board), 1)
            call.assert_called_once()
            self.assertEqual(call.call_args.args[-1], self.saved)

    def test_preflight_hold_notice_does_not_claim_a_transition(self):
        self.board.call.side_effect = self.api
        self.host.report = Mock()
        self.saved.update(kind="workflow", stage="delivery-planning", action="question")
        self.answer["status"] = "answered"
        write(self.folder / "checkpoint.json", self.saved)
        with patch.object(stages, "advance", side_effect=ValueError("Invalid answer")) as call:
            self.assertEqual(delivery.tick(self.host, self.board), 0)
            self.assertEqual(delivery.tick(self.host, self.board), 0)
            call.assert_called_once()
        self.host.report.assert_called_once()
        self.assertTrue((self.folder / "hold.json").is_file())
        self.assertTrue(self.host.report.call_args.args[-1].is_dir())
        self.assertFalse(self.run.exists())

    def test_owner_revision_and_label(self):
        self.board.call.side_effect = self.api

        def read():
            return stages.resolve(self.board, self.cfg, "/issues/id", self.saved, self.pin)

        self.assertEqual(read()["answer"], "accepted")
        with patch.dict(self.answer, resolvedByUserId=uid()):
            self.assertRaises(ValueError, read)
        with patch.dict(self.pin, revision=uid()):
            self.assertRaises(ValueError, read)
        with patch.dict(self.answer["payload"], acceptLabel="Approve plan"):
            self.assertRaises(ValueError, read)

    def test_plan_is_separate(self):
        self.saved["kind"] = "plan"
        self.target["key"] = stages.PLAN
        self.answer["payload"]["acceptLabel"] = "Approve plan"
        self.board.call.side_effect = self.api
        result = stages.resolve(self.board, self.cfg, "/issues/id", self.saved, self.pin)
        self.assertEqual(result["label"], "Approve plan")
        self.assertEqual(result["stage"], stages.PLAN)

    def test_state_uses_native_plan_not_pilot_order(self):
        path = self.scope / "aidlc-state.md"
        path.write_text(
            "- [x] user-stories — EXECUTE\n- [?] domain-design — EXECUTE\n"
            "- [ ] refined-mockups — SKIP\n- [ ] units-generation — EXECUTE\n"
        )
        self.assertEqual(stages.plan(self.scope), ("?", "domain-design", "units-generation"))
        path.write_text(path.read_text().replace("[x]", "[?]"))
        self.assertRaises(ValueError, stages.plan, self.scope)

    def test_claim_prevents_blind_retry(self):
        self.run.mkdir(parents=True)
        self.assertRaises(ValueError, stages.finished, self.host, self.run)

    def test_recover_detached_turn(self):
        write(self.run / "launch.json", dict(pid=1234, thread=self.thread))
        (self.run / "native.md").write_text("Summary")
        log = self.run / "native.jsonl"
        log.write_text(json.dumps(dict(type="thread.started", thread_id=self.thread)) + "\n")
        with patch.object(stages.os, "kill", side_effect=ProcessLookupError):
            self.assertRaises(ValueError, stages.finished, self.host, self.run)
            log.write_text(log.read_text() + json.dumps(dict(type="turn.completed")) + "\n")
            self.assertTrue(stages.finished(self.host, self.run))

    def test_mixed_legacy_diagnostics_cannot_replace_completion(self):
        write(self.run / "launch.json", dict(pid=1234, thread=self.thread))
        write(self.run / "exit.json", dict(code=0))
        (self.run / "native.md").write_text("Summary")
        log = self.run / "native.jsonl"
        stream = json.dumps(dict(type="thread.started", thread_id=self.thread)) + "\n"
        stream += 'stderr\n"NFR4.1"\nnull\n42\n[]\n{}\n{"type":3}\n"turn.completed"\n'
        log.write_text(stream)
        with self.assertRaises(ValueError):
            stages.finished(self.host, self.run)
        stream += '{"type":"turn.completed"}\n'
        log.write_text(stream)
        self.assertTrue(stages.finished(self.host, self.run))
        for invalid in (stream.replace(self.thread, uid()), stream + '{"type":"turn.failed"}\n'):
            log.write_text(invalid)
            with self.assertRaises(ValueError):
                stages.finished(self.host, self.run)

    def test_native_session_and_scoped_approval(self):
        state = dict(
            question="abcd", stage="domain-design", thread=self.thread, packet=dict(intent="intent")
        )
        record = dict(
            stage="domain-design",
            answer="accepted",
            interaction=uid(),
            label="Approve stage",
            target=self.target,
            time="now",
        )
        with (
            patch.object(
                stages.relay,
                "native_command",
                return_value=(self.home, ["codex", "exec", "-"], {}),
            ),
            patch.object(
                stages.subprocess, "Popen", return_value=SimpleNamespace(pid=1234)
            ) as popen,
        ):
            args = (
                self.host,
                {},
                self.scope,
                self.run,
                self.task,
                state,
                record,
                "units-generation",
            )
            (self.scope / "audit").mkdir()
            (self.scope / "audit/log.md").write_text("")
            self.run.parent.mkdir()
            stages.launch(*args)
            self.assertEqual(popen.call_args.args[0][-3:], ["resume", self.thread, "-"])
            self.assertEqual(popen.call_args.kwargs["cwd"], self.home)
            self.assertNotEqual(popen.call_args.kwargs["stderr"], stages.subprocess.STDOUT)
            body = (self.run / "input.txt").read_text()
            self.assertIn("only to Units Generation", body)
            self.assertNotIn("SDV-37", body)
            self.assertRaises(ValueError, stages.launch, *args)
            popen.assert_called_once()
            stages.RUNNING.pop(self.run)

    def test_plan_and_duplicate_gate(self):
        write(
            self.run / "start.json",
            dict(
                events=0,
                stage="domain-design",
                target="units-generation",
                thread=self.thread,
                question="abcd",
                intent=self.scope.name,
            ),
        )
        write(self.run / "owner.json", dict(stage="domain-design", answer="accepted"))
        (self.run / "native.md").write_text("One service. Approve Plan / Revise Plan")
        stage = self.scope / "inception/units-generation"
        stage.mkdir(parents=True)
        (stage / stages.PLAN_FILE).write_text("## Unit boundaries\n\nOne service.")
        (self.scope / "aidlc-state.md").write_text(
            "- [x] domain-design — EXECUTE\n- [-] units-generation — EXECUTE\n- [ ] contract-design — EXECUTE\n"
        )
        log = self.scope / "audit/log.md"
        log.parent.mkdir()
        log.write_text(f"""**Event**: HUMAN_TURN
**Session**: {self.thread}
**Message Id**: human
**Open Questions**: abcd
---
**Event**: GATE_APPROVED
**Stage**: domain-design
**Message Id**: human
---
**Event**: STAGE_COMPLETED
**Stage**: domain-design
---
**Event**: STAGE_STARTED
**Stage**: units-generation
""")
        outcome = stages.outcome(self.scope, self.run)
        self.assertEqual(stages.present(outcome)[0], stages.PLAN)
        log.write_text(log.read_text() + "\n---\n" + log.read_text())
        self.assertRaises(ValueError, stages.outcome, self.scope, self.run)

    def test_inbox_reconciliation_is_idempotent(self):
        write(
            self.run / "owner.json", dict(interaction=self.saved["interaction"], target=self.target)
        )
        doc = dict(id=uid(), latestRevisionId=uid(), key=stages.PLAN, body="Full plan")
        posted = []

        def report(board, path, key, title, body, directory):
            write(
                directory / "document.json",
                dict(
                    document=doc["id"],
                    revision=doc["latestRevisionId"],
                    digest=stages.digest(body.encode()),
                ),
            )
            return doc

        def call(path, method="GET", payload=None):
            if path.endswith("/interactions"):
                if method == "POST":
                    posted.append(
                        dict(
                            payload,
                            id=uid(),
                            status="pending",
                            effectiveResolverPolicy="human_only",
                        )
                    )
                return list(posted)
            if path.endswith("/documents/units-generation-plan"):
                return doc
            self.fail(path)

        self.board.call.side_effect = call
        self.host.report = report
        state = dict(
            question="plan-hash",
            packet=dict(
                proposal="Approve Plan or Revise Plan",
                intent="sample",
                artifacts={stages.PLAN_FILE: "Full plan"},
            ),
        )
        for _ in range(2):
            stages.publish(self.host, self.board, self.task, self.folder, self.run, state)
        self.assertEqual(len(posted), 1)
        self.assertEqual(posted[0]["resolverPolicy"], "human_only")
        self.assertIn(
            "/EX/issues/EX-13#document-units-generation-plan",
            posted[0]["payload"]["detailsMarkdown"],
        )
        saved = stages.read(self.folder / "checkpoint.json")
        self.assertEqual(saved["kind"], "plan")
        self.assertEqual(saved["target"]["revisionId"], doc["latestRevisionId"])
        self.assertEqual(saved["interaction"], posted[0]["id"])

    def test_no_decision_for_unexpected_question(self):
        self.run.mkdir(parents=True)
        (self.scope / "aidlc-state.md").write_text(
            "- [-] units-generation — EXECUTE\n- [ ] contract-design — EXECUTE\n"
        )
        (self.run / "native.md").write_text("Which contract is correct?")
        self.assertRaises(ValueError, stages.proposal, self.scope, self.run, self.thread)

    def test_rejection_does_not_authorize_successor(self):
        state = dict(
            question="abcd", stage="domain-design", thread=self.thread, packet=dict(intent="intent")
        )
        record = dict(
            stage="domain-design",
            answer="rejected",
            reason="Fix scope",
            interaction=uid(),
            label="Request changes",
            target=self.target,
            time="now",
        )
        text = stages.prompt(self.task, record, state, "domain-design")
        self.assertTrue(text.startswith("Request changes"))
        self.assertIn("Do not advance", text)
        self.assertIn("Fix scope", text)

    def test_do_not_consume_resolution_from_another_gate(self):
        self.board.call.side_effect = self.api
        with patch.dict(self.answer, idempotencyKey="change-wrong"):
            self.assertRaises(
                ValueError, stages.resolve, self.board, self.cfg, "/issues/id", self.saved, self.pin
            )

    def test_domain_to_units_and_return_after_worker_restart(self):
        """One synthetic owner action and three worker polls with no real services."""
        scope = self.home / "aidlc/spaces/default/intents/synthetic"
        scope.mkdir(parents=True)
        (scope.parent / "active-intent").write_text(scope.name)
        write(self.home / "decision-route.json", dict(scope=str(scope)))
        self.task.update(companyId=self.cfg["company"], projectId=self.cfg["project"])
        project = dict(
            id=self.cfg["project"],
            leadAgentId=self.cfg["lead"],
            decisionOwnerUserId=self.board.user,
            companyId=self.cfg["company"],
        )
        original = dict(related=dict(component="Assessment"))
        inputs = self.home / "inputs/ex-13"
        inputs.mkdir(parents=True)
        (inputs / "coordinator.md").write_text(self.task["description"])
        pins = dict(main="example", files={})
        write(self.folder / "request.json", original)
        write(self.folder / "pins.json", pins)
        write(self.folder / "document.json", self.pin)
        write(
            self.folder / "intent.json",
            dict(intent=scope.name, task=self.task["identifier"], source="example"),
        )
        audit = scope / "audit/fixture.md"
        audit.parent.mkdir()
        audit.write_text("")
        review_root = ".aidlc-engine/reviews"

        def gate(stage, next_stage, slug):
            path = f"{review_root}/{stage}/stage/reviewer/1.json"
            write(
                scope / path,
                dict(
                    stage=stage,
                    request_id=slug,
                    body="Reviewed",
                    verdict="READY",
                    recorded_at="now",
                ),
            )
            directory = scope / "inception" / stage
            directory.mkdir(parents=True)
            for name in (*stages.STAGES[stage][1], "traceability.json", "stage-evidence.md"):
                (directory / name).write_text("Example " + name)
            with audit.open("a") as out:
                out.write(f"""---
**Event**: REVIEW_COMPLETED
**Stage**: {stage}
**Request Id**: {slug}
**Review Record**: {path}
**Review Record Digest**: sha256:{stages.digest((scope / path).read_bytes())}
**Verdict**: READY
---
**Event**: STAGE_AWAITING_APPROVAL
**Stage**: {stage}
**Next Stage**: {next_stage}
**Question Type**: gate
**Question Id**: {slug}
**Question Chat**: {self.thread}
**Open Decisions**: 0
**Sensor State**: test=passed
""")

        state = scope / "aidlc-state.md"
        state.write_text(
            "- [?] domain-design — EXECUTE\n- [ ] units-generation — EXECUTE\n- [ ] contract-design — EXECUTE\n"
        )
        gate("domain-design", "units-generation", "abcd")
        self.saved["packet"] = stages.change.fingerprint(stages.gate(scope)["packet"])
        write(self.folder / "checkpoint.json", self.saved)
        replies = [self.answer]
        docs = {}

        def api(path, method="GET", payload=None):
            if path.endswith("/interactions"):
                if method == "POST":
                    replies.append(
                        dict(
                            payload,
                            id=uid(),
                            status="pending",
                            effectiveResolverPolicy="human_only",
                        )
                    )
                return replies
            if path.startswith("/api/projects/"):
                return project
            if path.endswith("/documents/units-generation"):
                return docs["units-generation"]
            return self.api(path)

        def report(board, path, key, title, body, folder):
            doc = docs[key] = dict(id=uid(), latestRevisionId=uid(), key=key, body=body)
            write(
                folder / "document.json",
                dict(
                    document=doc["id"],
                    revision=doc["latestRevisionId"],
                    digest=stages.digest(body.strip().encode()),
                ),
            )
            return doc

        self.board.call.side_effect = api
        self.host.report = report
        with (
            patch.object(delivery, "verified", return_value=original),
            patch.object(delivery, "sources", return_value=(pins, {})),
            patch.object(
                stages.relay, "native_command", return_value=(self.home, ["codex", "exec", "-"], {})
            ),
            patch.object(
                stages.subprocess, "Popen", return_value=SimpleNamespace(pid=4321)
            ) as proc,
        ):
            self.assertEqual(delivery.tick(self.host, self.board), 1)
            stages.RUNNING.pop(self.run)
            with audit.open("a") as out:
                out.write(f"""---
**Event**: HUMAN_TURN
**Session**: {self.thread}
**Message Id**: owner
**Open Questions**: abcd
---
**Event**: GATE_APPROVED
**Stage**: domain-design
**Message Id**: owner
---
**Event**: STAGE_COMPLETED
**Stage**: domain-design
---
**Event**: STAGE_STARTED
**Stage**: units-generation
""")
            gate("units-generation", "contract-design", "efgh")
            state.write_text(
                "- [x] domain-design — EXECUTE\n- [?] units-generation — EXECUTE\n- [ ] contract-design — EXECUTE\n"
            )
            (self.run / "native.md").write_text("Done with the documents.")
            (self.run / "native.jsonl").write_text(
                json.dumps(dict(type="thread.started", thread_id=self.thread))
                + "\n"
                + json.dumps(dict(type="turn.completed"))
                + "\n"
            )
            with patch.object(stages.os, "kill", side_effect=ProcessLookupError):
                self.assertEqual(delivery.tick(self.host, self.board), 0)
                self.assertEqual(delivery.tick(self.host, self.board), 0)
            proc.assert_called_once()
            self.assertEqual(len(replies), 2)
            self.assertEqual(replies[-1]["status"], "pending")
            self.assertEqual(replies[-1]["payload"]["target"]["key"], "units-generation")
            self.assertFalse((self.folder / "hold.json").exists())
