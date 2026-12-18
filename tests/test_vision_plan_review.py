# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Plan approval and DCO must be independently attributable."""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/engineering"))
import vision_plan_review as plan

sys.path.pop(0)


class NativePlan(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.TemporaryDirectory()
        self.addCleanup(self.home.cleanup)
        self.folder = Path(self.home.name)
        self.cfg = {"parent": "p", "owner": "owner"}
        self.packet = {"id": "plan-1"}
        questions = [
            {"id": k, "options": [{"id": v} for v in options]}
            for k, options in [
                ("plan", ["approve-plan", "request-changes", "edit-files"]),
                ("dco", ["confirm", "defer"]),
            ]
        ]
        self.record = {
            "interaction": "q",
            "document": "key",
            "revision": "rev",
            "digest": plan.digest(b"plan"),
            "questions": questions,
            "packet": plan.fingerprint(self.packet),
            "event": "event",
            "nativeId": "id",
        }
        self.q = {
            "id": "q",
            "addresseeUserId": "owner",
            "resolvedByUserId": "owner",
            "resolvedAt": "time",
            "status": "answered",
            "effectiveResolverPolicy": "human_only",
            "payload": {"questions": questions},
            "idempotencyKey": "event",
            "result": {
                "answers": [
                    {"questionId": "plan", "optionIds": ["approve-plan"]},
                    {"questionId": "dco", "optionIds": ["defer"]},
                ]
            },
        }
        (self.folder / "plan.json").write_text(json.dumps(self.record))
        self.board = Mock(user="owner")
        self.doc = {"latestRevisionId": "rev", "body": "plan"}
        self.board.call.side_effect = lambda path: (
            [self.q] if path.endswith("interactions") else self.doc
        )

    def result(self):
        return plan.outcome(self.board, self.cfg, self.folder, self.packet)

    def test_explicit_and_separate(self):
        self.assertFalse(self.result()["dco"])
        self.q["result"]["answers"][1]["optionIds"] = ["confirm"]
        self.assertTrue(self.result()["dco"])
        self.q["result"]["answers"][0]["optionIds"] = ["request-changes"]
        self.assertEqual(self.result()["plan"], "request-changes")

    def test_missing_or_changed_choice_stops(self):
        with patch.dict(self.q, status="pending"):
            self.assertIsNone(self.result())
        for field in (
            "resolvedByUserId",
            "addresseeUserId",
            "resolvedByAgentId",
            "effectiveResolverPolicy",
            "idempotencyKey",
        ):
            with patch.dict(self.q, {field: "other"}), self.assertRaises(ValueError):
                self.result()
        self.q["result"]["answers"].pop()
        with self.assertRaises(ValueError):
            self.result()

    def test_revision_and_original_files_both_bound(self):
        with patch.dict(self.doc, body="new"), self.assertRaises(ValueError):
            self.result()
        with patch.dict(self.packet, id="new"), self.assertRaises(ValueError):
            self.result()

    def test_owner_receipt_survives_repeat_inspection(self):
        scope = self.folder / "intents" / "example"
        scope.mkdir(parents=True)
        (scope.parent / "active-intent").write_text(scope.name)
        (scope / "aidlc-state.md").write_text("- [-] code-generation — EXECUTE\n")
        self.cfg.update(scope=str(scope), label="example")
        host = Mock()
        folder = self.folder / "plan"
        folder.mkdir()
        (folder / "plan.json").write_text(json.dumps(self.record))
        receipt = folder / "owner-answer.json"

        def inspect():
            return plan.tick(host, self.board, self.cfg, {}, self.folder)

        with patch.object(plan, "inputs", return_value=self.packet):
            with patch.dict(self.q, status="pending"):
                self.assertFalse(inspect())
                self.assertFalse(receipt.exists())
            self.assertFalse(inspect())
            self.assertEqual(json.loads(receipt.read_bytes()), self.result())
            self.board.reset_mock()
            self.assertFalse(inspect())
            self.board.call.assert_not_called()
        host.audit.assert_called_once_with("example", "received plan decision")

    def test_duplicate_or_ambiguous_choice_cannot_authorize(self):
        answers = self.q["result"]["answers"]
        for choices in ([], ["confirm", "defer"], ["approve-plan"]):
            with patch.dict(answers[1], optionIds=choices), self.assertRaises(ValueError):
                self.result()
        with patch.dict(answers[1], questionId="plan"), self.assertRaises(ValueError):
            self.result()

    def test_failed_or_unrelated_command_is_not_a_plan(self):
        output = {"ask_type": "plan-approval", "kind": "ask"}
        log = self.folder / "native.jsonl"
        evt = {
            "type": "item.completed",
            "item": {
                "exit_code": 1,
                "command": "aidlc engine orchestrate next",
                "aggregated_output": json.dumps(output),
            },
        }
        log.write_text(json.dumps(evt))
        self.assertIsNone(plan.question_from_session(self.folder))
        evt["item"]["exit_code"] = 0
        log.write_text("discarded tool diagnostic\n" + json.dumps(evt))
        self.assertEqual(plan.question_from_session(self.folder), output)
