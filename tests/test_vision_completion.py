# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Offline scenario for final approval, restart, closure and native chat delivery."""

import json
import sys
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/engineering"))
import vision_completion as final
import vision_decision_host as worker
import vision_delivery as vd

sys.path.pop(0)


def uid():
    return str(uuid4())


def write(path, data):
    path.write_text(json.dumps(data))
    path.chmod(0o600)


def block(event, **fields):
    keys = {"Event": event, **fields}
    return "\n".join(f"**{key.replace('_', ' ')}**: {v}" for key, v in keys.items()) + "\n"


def ts(second):
    return f"2026-01-01T10:00:{second:02d}Z"


class Completion(unittest.TestCase):
    def setUp(self):
        self.make_fixture()
        self.enterContext(patch.object(final.watch, "load_packet", return_value=self.packet))
        self.enterContext(
            patch.object(
                final, "checked_links", side_effect=lambda *a: (self.head, self.links.copy())
            )
        )
        self.enterContext(patch.object(final, "resume", side_effect=self.apply_answer))

    def make_fixture(self):
        """Create an isolated owner decision, native session and private worker root."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.host = SimpleNamespace(
            ROOT=root, HERE=root, write=write, now=lambda: ts(8), audit=lambda *_: None
        )
        self.scope = scope = root / "intent"
        (scope / "audit").mkdir(parents=True)
        (scope.parent / "active-intent").write_text(scope.name)
        self.audit = scope / "audit/session.md"
        self.thread = uid()
        self.audit.write_text(
            block(
                "STAGE_AWAITING_APPROVAL",
                Timestamp=ts(0),
                Stage=vd.STAGE,
                Next_Stage="none",
                Open_Decisions=0,
                Question_Type="gate",
                Question_Chat=self.thread,
                Question_Id="12345678",
            )
        )
        self.state = scope / "aidlc-state.md"
        self.state.write_text("- [?] build-and-test — EXECUTE\n")
        evidence = root / "evidence"
        evidence.mkdir()
        self.user = uid()
        self.cfg = cfg = {
            "label": "SDV-100",
            "parent": uid(),
            "project": uid(),
            "company": uid(),
            "owner": self.user,
            "agent": uid(),
            "lead": uid(),
            "chat": uid(),
            "scope": str(scope),
            "event": "test-event",
            "evidence": str(evidence),
            "watchNext": True,
            "relayRoot": str(evidence / "transfers"),
            "finalizeBuildAndTest": True,
        }
        self.path = final.ISSUES + cfg["parent"]
        self.task = {
            "id": cfg["parent"],
            "status": "in_review",
            "projectId": cfg["project"],
            "companyId": cfg["company"],
            "assigneeAgentId": cfg["lead"],
            "createdByAgentId": cfg["agent"],
            "originIssueId": cfg["chat"],
            "title": "Offline delivery",
            "description": "Scope",
            "identifier": cfg["label"],
        }
        cfg["parentHash"] = final.fingerprint([self.task["title"], self.task["description"]])
        self.packet = {"missing": [], "checkpoint": vd.STAGE}
        target = {
            "type": "issue_document",
            "issueId": cfg["parent"],
            "key": "report",
            "documentId": uid(),
            "revisionId": uid(),
        }
        self.owner = {
            "id": uid(),
            "title": "Review Build and Test",
            "kind": "request_confirmation",
            "issueId": cfg["parent"],
            "companyId": cfg["company"],
            "status": "accepted",
            "idempotencyKey": cfg["event"],
            "continuationPolicy": "none",
            "resolverPolicy": "human_only",
            "effectiveResolverPolicy": "human_only",
            "addresseeUserId": self.user,
            "resolvedByUserId": self.user,
            "resolvedAt": ts(1),
            "result": {"outcome": "accepted"},
            "payload": {
                "target": target,
                "acceptLabel": "Approve stage",
                "rejectLabel": "Request changes",
            },
        }
        self.doc = {
            "id": target["documentId"],
            "latestRevisionId": target["revisionId"],
            "body": "OK",
        }
        self.last = {
            "event": cfg["event"],
            "stage": vd.STAGE,
            "digest": vd.digest(b"OK"),
            "interaction": self.owner["id"],
            "target": target,
            "native": final.pin_question(scope),
            "packet": final.fingerprint(self.packet),
        }
        write(root / "decision-route.json", cfg)
        write(evidence / "delivered.json", self.last)
        self.directory = Path(cfg["relayRoot"]) / self.owner["id"] / "completion"
        self.comments = []
        self.head = "a" * 40
        self.links = {"Report": "/report", "Log": "/log"}
        self.api = {
            self.path: self.task,
            self.path + "/interactions": [self.owner],
            self.path + "/documents/report": self.doc,
            "/api/projects/" + cfg["project"]: {
                "id": cfg["project"],
                "companyId": cfg["company"],
                "decisionOwnerUserId": self.user,
                "leadAgentId": cfg["lead"],
            },
            final.ISSUES + cfg["chat"]: {
                "companyId": cfg["company"],
                "conversationUserId": self.user,
                "conversationAgentId": cfg["agent"],
            },
            final.ISSUES + cfg["chat"] + "/comments": self.comments,
        }
        self.calls = []
        self.failure = None

    def apply_answer(self, host, cfg, directory, pin, owner, head):
        self.calls.append("relay")
        if self.failure == "unknown":
            raise TimeoutError
        events = [
            block(
                "HUMAN_TURN",
                Timestamp=ts(2),
                Open_Questions=pin["question"],
                Session=pin["session"],
                Message_Id="1234",
            ),
            block(
                "GATE_APPROVED",
                Timestamp=ts(3),
                Stage=vd.STAGE,
                User_Input="Approve",
                Message_Id="1234",
                Person_Reply=" ".join(
                    [
                        owner["interaction"],
                        owner["target"]["revisionId"],
                        owner["time"],
                        head,
                        self.scope.name,
                    ]
                ),
            ),
            block("STAGE_COMPLETED", Timestamp=ts(4), Stage=vd.STAGE),
            block("PHASE_VERIFIED", Timestamp=ts(5), Phase_boundary="construction → end"),
            block("WORKFLOW_COMPLETED", Timestamp=ts(6)),
        ]
        self.audit.write_text("\n---\n".join([self.audit.read_text(), *events]))
        self.state.write_text(
            "- [x] build-and-test — EXECUTE\n- **Status**: Completed\n"
            "- **Next Action**: Workflow complete\n"
        )
        if self.failure == "relay":
            raise TimeoutError

    def call(self, path, method="GET", body=None, raw=False):
        if method != "GET":
            self.assertEqual((path, method, body["status"]), (self.path, "PATCH", "done"))
            self.calls.append("close")
            self.task.update(status="done", completedAt=ts(7))
            if self.failure == "close":
                raise TimeoutError
        return deepcopy(self.api[path])

    def respond(self):
        cfg = self.cfg
        answer = {
            "outcome": "approve",
            "interactionId": self.owner["id"],
            "target": self.last["target"],
        }
        update = {
            "id": cfg["parent"],
            "status": "done",
            "completedAt": ts(7),
            "recordedOutputDecisions": [answer],
        }
        ctx = {
            "issueId": cfg["chat"],
            "wakeReason": "chat_task_completed",
            "chatCompletionDeliveryIds": [uid()],
            "chatCompletionUpdates": [update],
        }
        self.run = {
            "id": uid(),
            "agentId": cfg["agent"],
            "companyId": cfg["company"],
            "status": "succeeded",
            "contextSnapshot": ctx,
        }
        self.api["/api/heartbeat-runs/" + self.run["id"]] = self.run
        links = [*self.links.values(), "/SDV/issues/SDV-100#interaction-" + self.owner["id"]]
        self.comments.append(
            {
                "id": uid(),
                "issueId": cfg["chat"],
                "authorAgentId": cfg["agent"],
                "createdAt": ts(9),
                "createdByRunId": self.run["id"],
                "body": "Completed. " + " ".join(f"[Open]({url})" for url in links),
            }
        )

    def poll(self):
        worker.tick(self.host, self)
        return vd.read(self.directory / "progress.json")["state"]

    def test_delivery_is_native_and_idempotent(self):
        self.assertEqual(self.poll(), "reconcile_relay")
        self.assertEqual(self.poll(), "reconcile_close")
        for _ in range(3):
            self.assertEqual(self.poll(), "waiting_for_chat")
        self.respond()
        for _ in range(3):
            self.assertEqual(self.poll(), "complete")
        self.assertEqual(self.calls, ["relay", "close"])

    def test_lost_native_response(self):
        self.failure = "relay"
        with self.assertRaises(TimeoutError):
            self.poll()
        self.poll()
        self.respond()
        self.assertEqual(self.poll(), "complete")
        self.assertEqual(self.calls, ["relay", "close"])

    def test_lost_close_response(self):
        self.poll()
        self.failure = "close"
        with self.assertRaises(TimeoutError):
            self.poll()
        self.assertEqual(self.poll(), "waiting_for_chat")
        self.respond()
        self.assertEqual(self.poll(), "complete")
        self.assertEqual(self.calls, ["relay", "close"])

    def test_unknown_native_outcome_is_not_replayed(self):
        self.failure = "unknown"
        with self.assertRaises(TimeoutError):
            self.poll()
        self.assertEqual(self.poll(), "hold_unknown_relay")
        self.assertEqual(self.calls, ["relay"])

    def test_external_approval_required(self):
        self.owner["status"] = "pending"
        self.assertEqual(self.poll(), "await_owner")
        self.owner.update(status="rejected", result={"outcome": "rejected"})
        with patch.object(final.watch, "observe", return_value=0) as observer:
            self.assertEqual(self.poll(), "request_revision")
            observer.assert_called_once()
        self.assertFalse(self.calls)

    def test_mismatch_refuses_mutation(self):
        for obj, change in (
            (self.owner, {"resolvedByUserId": uid()}),
            (self.doc, {"latestRevisionId": uid()}),
            (self.packet, {"extra": "changed"}),
            (self.task, {"blockedBy": [uid()]}),
            (self.task, {"status": "done"}),
        ):
            with (
                self.subTest(change=change),
                patch.dict(obj, change),
                self.assertRaises((ValueError, vd.Hold)),
            ):
                self.poll()
        self.audit.write_text(self.audit.read_text().replace(self.thread, uid()))
        with self.assertRaises(ValueError):
            self.poll()
        self.assertFalse(self.calls)

    def test_no_completion_from_unlinked_native_answer(self):
        self.poll()
        self.audit.write_text(
            self.audit.read_text().replace("Message Id**: 1234", "Message Id**: 4567", 1)
        )
        with self.assertRaises(ValueError):
            self.poll()
        self.assertEqual(self.calls, ["relay"])

    def test_bad_reply_never_resends(self):
        self.poll()
        self.poll()
        self.respond()
        ctx = self.run["contextSnapshot"]
        for obj, change in (
            (self.comments[0], {"body": "Done"}),
            (ctx, {"issueId": uid()}),
            (ctx, {"chatCompletionDeliveryIds": []}),
            (ctx["chatCompletionUpdates"][0]["recordedOutputDecisions"][0], {"outcome": "reject"}),
            (self.run, {"agentId": uid()}),
        ):
            with (
                self.subTest(change=change),
                patch.dict(obj, change),
                self.assertRaises((ValueError, vd.Hold)),
            ):
                self.poll()
        self.comments.append(deepcopy(self.comments[0]))
        with self.assertRaises(vd.Hold):
            self.poll()
        self.assertEqual(self.calls, ["relay", "close"])

    def test_parallel_poll_cannot_relay(self):
        self.directory.mkdir(parents=True)
        with (self.directory / "worker.lock").open("a") as another_worker:
            final.fcntl.flock(another_worker, final.fcntl.LOCK_EX)
            with self.assertRaises(BlockingIOError):
                self.poll()
        self.assertFalse(self.calls)
        self.poll()
        self.assertEqual(self.calls, ["relay"])

    def test_late_commit_acknowledgement_unblocks_delivery(self):
        self.poll()
        with patch.object(self, "call", wraps=self.call) as api:

            def unavailable(path, method="GET", body=None, raw=False):
                if method == "PATCH":
                    raise TimeoutError
                return type(self).call(self, path, method, body, raw)

            api.side_effect = unavailable
            with self.assertRaises(TimeoutError):
                self.poll()
        self.assertEqual(self.poll(), "hold_unknown_close")
        self.task.update(status="done", completedAt=ts(7))
        self.respond()
        self.assertEqual(self.poll(), "complete")
        self.assertEqual(self.calls, ["relay"])

    def test_historical_gate_cannot_start_work(self):
        del self.last["native"]
        write(self.host.ROOT / "evidence/delivered.json", self.last)
        with self.assertRaises(ValueError):
            self.poll()
        self.assertFalse(self.calls)

    def test_new_candidate_after_approval_blocks_close(self):
        self.poll()
        self.head = "b" * 40
        with self.assertRaises(ValueError):
            self.poll()
        self.assertEqual(self.calls, ["relay"])

    def test_recover_after_receipt_before_progress(self):
        self.poll()
        self.poll()
        self.respond()
        with (
            patch.object(final, "progress", side_effect=InterruptedError),
            self.assertRaises(InterruptedError),
        ):
            self.poll()
        self.assertEqual(self.poll(), "complete")
        self.assertEqual(self.calls, ["relay", "close"])

    def test_disabled_default_does_not_consume(self):
        self.cfg.pop("finalizeBuildAndTest")
        write(self.host.HERE / "decision-route.json", self.cfg)
        with patch.object(final.watch, "pending", return_value=None):
            self.assertEqual(worker.tick(self.host, self), 0)
        self.assertFalse(self.calls)
