# SPDX-FileCopyrightText: 2026 EPAM Systems, Inc.
# SPDX-License-Identifier: MIT
"""Offline owner escalation and crash recovery for a non-passing performance gate."""

import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/engineering"))
import project_exception as ex
import project_performance as perf

sys.path.pop(0)


class OwnerDecision(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name).resolve() / str(uuid4())
        self.root = ex.folder_for(self.folder)
        self.root.mkdir(parents=True)
        self.cfg = {"company": "c", "owner": "owner", "agent": "coord"}
        self.task = {"id": self.folder.name, "identifier": "SDV-123"}
        self.agent = dict(
            route="escalate",
            identifier="SDV-124",
            comment=str(uuid4()),
            answers=dict(
                assessment="outside_scope",
                scopeFit="Consider three options.",
                evidence="Insufficient evidence.",
                recommendation="Explore a broader Assessment design. Keep the limits in place.",
            ),
        )
        self.proof = dict(signed="a" * 40, baseline="b" * 40, result=dict(status="inconclusive"))
        self.state, _, _ = ex.proposal(self.task, self.proof, dict(report="report"), self.agent)
        self.endpoint = "/api/issues/" + self.folder.name
        target = dict(issueId=self.folder.name, key="evidence", documentId="d", revisionId="r")
        self.doc = dict(id="d", latestRevisionId="r", body="decision")
        self.saved = dict(
            kind="workflow",
            stage=ex.wf.BUILD,
            action="question",
            target=target,
            document=dict(document="d", revision="r", digest=perf.digest(b"decision")),
            question=self.state["question"],
            card=ex.card(self.task, self.state, target, "owner", "/review"),
        )
        self.host = Mock()
        self.host.write.side_effect = lambda p, d: p.write_text(json.dumps(d))
        self.rows = []
        self.board = Mock(user="owner")
        self.board.call.side_effect = self.api
        self.lost = False
        self.posts = 0

    def api(self, path, method="GET", data=None):
        if path == self.endpoint + "/documents/evidence":
            return self.doc
        self.assertEqual(path, self.endpoint + "/interactions")
        if method == "POST":
            self.posts += 1
            self.rows.append(
                dict(
                    copy.deepcopy(data),
                    status="pending",
                    id=str(uuid4()),
                    issueId=self.task["id"],
                    companyId="c",
                    createdByUserId="owner",
                    effectiveResolverPolicy="human_only",
                )
            )
            if self.lost:
                raise TimeoutError
        return self.rows

    def send(self):
        return ex.publish(self.host, self.board, self.cfg, self.task, self.root, self.saved)

    def test_one_human_card_preserves_all_options_without_preselecting(self):
        self.assertEqual(self.send(), "owner_review")
        (row,) = self.rows
        (question,) = row["payload"]["questions"]
        self.assertEqual(row["resolverPolicy"], "human_only")
        self.assertEqual(row["continuationPolicy"], "none")
        self.assertIn(self.agent["answers"]["recommendation"], question["prompt"])
        self.assertEqual(
            [o["id"] for o in question["options"]], ["defer", "design", "criteria", "reply"]
        )
        self.assertIn("recommended", question["options"][1]["label"])
        self.assertTrue(ex.idle(self.folder, self.rows, self.cfg, "owner_review"))
        self.assertFalse((self.root / "owner.json").exists())
        self.assertFalse((self.folder / "checkpoint.json").exists())

    def test_lost_response_and_repeated_poll_do_not_duplicate(self):
        self.lost = True
        with self.assertRaises(TimeoutError):
            self.send()
        self.assertEqual(
            ex.pending_event(self.folder, self.rows, self.cfg), self.saved["card"]["idempotencyKey"]
        )
        for _ in range(2):
            self.assertEqual(self.send(), "owner_review")
        self.assertEqual(self.posts, 1)
        self.rows[0]["payload"]["questions"][0]["prompt"] = "Changed"
        with self.assertRaises(ValueError):
            self.send()

    def test_unrelated_interaction_is_not_consumed_or_overwritten(self):
        self.rows.append(dict(status="pending", idempotencyKey="other"))
        with self.assertRaises(ValueError):
            self.send()
        self.assertEqual(self.posts, 0)

    def test_record_owner_direction_only_on_exact_document(self):
        self.send()
        row = self.rows[0]
        row.update(
            status="answered",
            resolvedByUserId="other",
            resolvedAt="now",
            result=dict(
                answers=[
                    dict(questionId=row["payload"]["questions"][0]["id"], optionIds=["criteria"])
                ]
            ),
        )
        self.assertFalse(ex.idle(self.folder, self.rows, self.cfg, "owner_review"))
        with self.assertRaises(ValueError):
            self.send()
        row["resolvedByUserId"] = "owner"
        self.doc["latestRevisionId"] = "other"
        with self.assertRaises(ValueError):
            self.send()
        self.doc["latestRevisionId"] = "r"
        self.assertEqual(self.send(), "performance_direction_recorded")
        answer = ex.read(self.root / "owner.json")
        self.assertEqual((answer["answer"], answer["kind"]), ("answered", "question"))
        self.assertEqual(self.posts, 1)

    def test_stopped_investigation_routes_once_after_reconciliation_only(self):
        root = self.root.parent
        team = root / "handoff"
        team.mkdir()
        done = dict(
            disposition=dict(route="return_to_project"),
            result=dict(supportsProposal=False),
            report="r",
        )
        (root / "complete.json").write_text(json.dumps(done))
        self.assertIsNone(ex.basis(self.folder))
        hand = dict(
            findings=dict(lead=dict(decision="investigate")),
            report="r",
            source=ex.wf.fingerprint(done),
        )
        (team / "received.json").write_text(json.dumps(hand))
        self.assertIsNone(ex.basis(self.folder))
        audit = dict(source=ex.wf.fingerprint(hand), result="inconclusive")
        (team / "reconciled.json").write_text(json.dumps(audit))
        self.assertTrue(perf.settled(self.folder))
        self.assertFalse(ex.idle(self.folder, [], self.cfg, perf.DONE))
        self.assertEqual(ex.basis(self.folder)["audit"], audit)
        request = dict(proof=self.proof, local=None)
        (root.parent / "request.json").write_text(json.dumps(request))
        (root.parent / "complete.json").write_text(
            json.dumps(dict(head=self.proof["signed"], status="inconclusive", action="repair"))
        )
        with (
            patch.object(perf, "guard"),
            patch.object(perf, "evidence", return_value=self.proof),
            patch.object(ex, "advance", return_value="owner_review") as route,
            patch.object(perf, "collect", side_effect=AssertionError),
        ):
            self.proof["result"] = dict(status="inconclusive")
            (root.parent / "request.json").write_text(json.dumps(request))
            self.assertEqual(
                perf.advance(self.host, self.board, self.cfg, self.task, self.folder, None, {}),
                "owner_review",
            )
            route.assert_called_once()
        done["result"]["supportsProposal"] = True
        (root / "complete.json").write_text(json.dumps(done))
        with self.assertRaises(ValueError):
            ex.basis(self.folder)

    def test_coordinator_recommendation_is_never_an_owner_answer(self):
        self.agent["route"] = "return_to_project"
        with self.assertRaises(ValueError):
            ex.proposal(self.task, self.proof, dict(report="r"), self.agent)
