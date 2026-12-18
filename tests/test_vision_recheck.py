# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Isolation and authenticity of standalone Vision rechecks."""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/engineering"))
import vision_recheck as flow
from vision_execution import digest

sys.path.pop(0)


class Recheck(unittest.TestCase):
    def setUp(self):
        def uid():
            return str(uuid4())

        self.user = uid()
        self.start = "2026-12-15T12:00:00Z"
        self.cfg = {
            "agent": uid(),
            "chat": uid(),
            "company": uid(),
            "project": uid(),
            "lead": uid(),
            "workspace": uid(),
            "owner": self.user,
        }
        c = self.cfg
        self.task = {
            "id": uid(),
            "title": "Repeat offline verification",
            "originIssueId": c["chat"],
            "originRunId": uid(),
            "assigneeAgentId": c["lead"],
            "createdByAgentId": c["agent"],
            "projectWorkspaceId": c["workspace"],
            "companyId": c["company"],
            "projectId": c["project"],
            "createdAt": "2026-12-15T12:00:02Z",
            "completedAt": "2026-12-15T12:00:09Z",
        }
        self.chat = {
            "id": c["chat"],
            "conversationUserId": self.user,
            "companyId": c["company"],
            "conversationAgentId": c["agent"],
            "assigneeAgentId": c["agent"],
            "workMode": "standard",
        }
        self.msg = {
            "id": uid(),
            "authorUserId": self.user,
            "body": "An enrolled request",
            "createdAt": "2026-12-15T12:00:01Z",
        }
        self.task["description"] = "Coordinator handoff / " + self.msg["id"]
        self.plan = {
            "title": self.task["title"],
            "after": self.start,
            "requestHash": digest(self.msg["body"].encode()),
        }
        self.run = {
            "id": self.task["originRunId"],
            "issueId": c["chat"],
            "agentId": c["agent"],
            "companyId": c["company"],
            "status": "succeeded",
            "contextSnapshot": {"commentId": self.msg["id"]},
        }
        chat = "/api/issues/" + c["chat"]
        self.api = {
            chat: self.chat,
            chat + "/comments": [self.msg],
            "/api/issues/" + self.task["id"]: self.task,
            "/api/heartbeat-runs/" + self.run["id"]: self.run,
        }
        self.event = uid()
        self.reply = {
            "id": uid(),
            "issueId": c["chat"],
            "authorAgentId": c["agent"],
            "createdByRunId": uid(),
            "createdAt": "2026-12-15T12:00:12Z",
            "body": "[Report](/doc) [Full log](/log)",
        }
        self.links = {"Report": "/doc", "Full log": "/log"}
        self.update = {
            "id": self.task["id"],
            "completedAt": self.task["completedAt"],
            "status": "done",
        }
        self.context = {
            "wakeReason": "chat_task_completed",
            "issueId": c["chat"],
            "chatCompletionUpdates": [self.update],
            "chatCompletionDeliveryIds": [self.event],
        }
        self.api["/api/heartbeat-runs/" + self.reply["createdByRunId"]] = dict(
            self.run, id=self.reply["createdByRunId"], contextSnapshot=self.context
        )
        self.api[chat + "/comments"].append(self.reply)

    def call(self, path):
        return self.api[path]

    def request(self):
        return flow.request(self, self.cfg, self.plan, [self.task])

    def receipt(self):
        return flow.receipt(self, self.cfg, self.task, self.links)

    def test_owner_and_origin(self):
        self.assertEqual(self.request(), self.task)

    def test_only_the_new_clone_can_confirm_the_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            scope = root / "aidlc/scope"
            (scope / "audit").mkdir(parents=True)
            (root / "aidlc/.aidlc-clone-id").write_text("0123456789ab\nabcdefghijkl\n")
            (scope / "audit/abcdefghijkl-previous.md").touch()
            with self.assertRaises(ValueError):
                flow.single.audit_for_clone(root, scope)
            actual = scope / "audit/abcdefghijkl-0123456789ab.md"
            actual.touch()
            self.assertEqual(flow.single.audit_for_clone(root, scope), actual)

    def test_unrelated_block_never_resumes(self):
        self.task.update(status="blocked", activeRecoveryAction={"kind": "operator_hold"})
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            (path / "open.json").touch()
            with self.assertRaises(ValueError):
                flow.schedule(None, self, self.task, path)
            self.assertFalse((path / "repair-review-path.json").exists())

    def test_monitor_created_with_status(self):
        self.task.update(status="backlog")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            with patch.object(flow, "save"), patch.object(self, "call") as call:
                self.assertTrue(flow.schedule(None, self, self.task, path))
                payload = call.call_args.args[2]
                self.assertEqual(payload["status"], "in_review")
                monitor = payload["executionPolicy"]["monitor"]
                self.assertEqual(monitor["externalRef"], self.task["id"])
                (path / "monitor.json").write_text(json.dumps(monitor))
                monitor["externalRef"] = "[redacted]"
                self.task.update(payload)
                self.assertFalse(flow.schedule(None, self, self.task, path))
                monitor["serviceName"] = "Other monitor"
                with self.assertRaises(ValueError):
                    flow.schedule(None, self, self.task, path)
                self.assertEqual(call.call_count, 1)

    def test_prior_owner_request(self):
        self.msg["createdAt"] = self.start
        with self.assertRaises(ValueError):
            self.request()

    def test_pending_origin(self):
        self.run["status"] = "running"
        self.assertIsNone(self.request())

    def test_wrong_owner(self):
        self.chat["conversationUserId"] = "other"
        with self.assertRaises(ValueError):
            self.request()

    def test_changed_request(self):
        self.msg["body"] += " plus edits"
        with self.assertRaises(ValueError):
            self.request()

    def test_automatic_return(self):
        self.assertEqual(self.receipt()["event"], self.event)

    def test_manual_return_does_not_count(self):
        self.context["wakeReason"] = "issue_commented"
        self.assertIsNone(self.receipt())

    def test_missing_link_does_not_count(self):
        self.reply["body"] = "[Report](/doc)"
        with self.assertRaises(ValueError):
            self.receipt()

    def test_no_new_decision_on_a_gated_stage(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for key, value in (("single", False), ("gate", True), ("next_stage", "deployment")):
                directive = {
                    "kind": "run-stage",
                    "stage": "build-and-test",
                    "single": True,
                    "gate": False,
                    "next_stage": None,
                }
                directive[key] = value
                target = folder / key
                target.mkdir()
                with (
                    patch.object(flow.single, "engine", return_value=directive),
                    self.assertRaises(ValueError),
                ):
                    flow.single.begin(None, folder, target, folder)
                self.assertFalse((target / "stage.json").exists())
