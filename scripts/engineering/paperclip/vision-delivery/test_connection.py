# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Offline integration tests. All issue, decision and upload writes stay in memory."""

import copy
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4

import host as h
import coordinator_delivery as m

def key():
    return str(uuid4())


class Scenario(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.enterContext(patch.object(h, "EVIDENCE", Path(temp.name)))
        self.enterContext(patch.object(h, "audit"))
        root = Path(temp.name).resolve()
        self.enterContext(patch.object(h, "ROOT", root))
        self.enterContext(patch.object(h, "REG", root / "registry"))
        h.REG.mkdir()
        (root / "workspaces" / "sample").mkdir(parents=True)
        binding = {name: key() for name in ("owner", "agent", "lead", "workspace", "company", "project")}
        req = dict(id="VP-RQ-07", title="Recovery", useCases=["VP-UC-03"],
                   design=["assessment-recovery"], testCase="VP-TC-07",
                   contract={"rules": ["Recover on fresh input."]})
        links = {name: "/" + name for name in ("useCases", "requirements", "design", "testCases")}
        self.info = dict(binding=binding, draft=dict(requirements=[req]),
                         summary=dict(links=links, observed=h.now()))
        (h.REG / "evidence.json").write_text(json.dumps(self.info))
        b = self.info["binding"]
        self.b = b
        self.user = b["owner"]
        self.task = None
        self.decision = None
        self.doc = None
        self.effects = []
        self.message = dict(id=key(), body=m.REPLAY, authorUserId=self.user, createdAt=h.now())
        self.chat = dict(id=key(), companyId=b["company"], conversationUserId=self.user,
                         conversationAgentId=b["agent"], assigneeAgentId=b["agent"], workMode="standard")
        self.run = dict(id=key(), agentId=b["agent"], issueId=self.chat["id"], status="running",
                        companyId=b["company"], contextSnapshot=dict(commentId=self.message["id"]))
        self.project = dict(id=b["project"], status="in_progress", leadAgentId=b["lead"],
                            decisionOwnerUserId=self.user, companyId=b["company"])
        self.ctx = SimpleNamespace(os=SimpleNamespace(environ=dict(PAPERCLIP_RUN_ID=self.run["id"])),
                                   api=self.api, authorize=self.auth)
        self.enterContext(patch.object(m, "__file__", str(h.REG / "coordinator_delivery.py")))
        self.enterContext(patch.object(h, "optional", lambda board, path: self.doc))
        self.enterContext(patch.object(h, "attach", lambda *args: "/api/attachments/" +
                          ("0" if "log" in args[2] else "1") * 36 + "/content"))
        self.git = self.enterContext(patch.object(h.vd, "verify_git"))
        self.tests = self.enterContext(patch.object(h, "run_replay", return_value=(
            {"source":61, "linux":11, "pullRequest":3, "sha":"a" * 40,
             "checkout":"sample"},
            {"finishedAt":h.now()}, b"log", b"receipt")))

    def auth(self, binding, run, issue, project):
        if not (run["issueId"] == issue["id"] and run["agentId"] == binding["agent"]
                and issue["conversationUserId"] == binding["owner"] and run["status"] == "running"):
            raise ValueError("Wrong identity")

    def start(self):
        return m.custom(self.ctx, {"params": {"name": m.NAMES[0]}})

    def api(self, path, body=None):
        return self.call("/api/" + path, "POST" if body else "GET", body)

    def call(self, path, method="GET", body=None):
        if method != "GET":
            self.effects.append(method)
        if path.startswith("/api/companies/"):
            if method == "POST":
                self.assertIsNone(self.task)
                self.task = dict(body, id=key(), identifier="SDV-TEST", companyId=self.b["company"],
                                 workMode="standard", createdByAgentId=self.b["agent"], createdAt=h.now(),
                                 originRunId=self.run["id"], originIssueId=self.chat["id"])
                return copy.deepcopy(self.task)
            return [copy.deepcopy(self.task)] if self.task else []
        if path == "/api/issues/" + self.chat["id"]:
            return self.chat
        if path == "/api/issues/" + self.chat["id"] + "/comments":
            return [self.message]
        if path == "/api/heartbeat-runs/" + self.run["id"]:
            return self.run
        if path == "/api/projects/" + self.project["id"]:
            return self.project
        if path == "/api/issues/" + self.task["id"]:
            if method == "PATCH":
                self.task.update(body)
            return copy.deepcopy(self.task)
        if "/documents/" in path:
            if method == "PUT":
                self.doc = dict(body, id=key(), latestRevisionId=key(), key=path.split("/")[-1])
            return self.doc
        if path.endswith("/interactions"):
            if method == "POST":
                self.assertIsNone(self.decision)
                self.decision = dict(body, id=key(), status="pending", effectiveResolverPolicy="human_only")
            return [self.decision] if self.decision else []
        self.fail(path)

    def wait_inbox(self):
        self.start()
        self.start()
        self.run["status"] = "succeeded"
        h.inspect_tasks(self, self.info)
        h.inspect_tasks(self, self.info)
        self.assertEqual(self.task["status"], "in_review")
        self.assertEqual(self.tests.call_count, 1)
        self.assertEqual(self.effects, ["POST", "PUT", "POST", "PATCH"])

    def answer(self, how="accepted", actor=None):
        self.decision.update(status=how, resolvedAt=h.now(), resolvedByUserId=actor or self.user,
                             result=dict(outcome=how))
        h.inspect_tasks(self, self.info)

    def test_owner_accepts_once(self):
        self.wait_inbox()
        self.answer()
        self.assertEqual(self.task["status"], "done")
        self.assertEqual(h.inspect_tasks(self, self.info), 0)
        self.assertEqual(self.effects.count("POST"), 2)
        result = m.status(self.api, self.task)
        self.assertIn("Run log", result)
        self.assertEqual(result["decision"], "accepted")
        self.assertEqual(self.git.call_count, 1)

    def test_reject(self):
        self.wait_inbox()
        self.answer("rejected")
        self.assertEqual(self.task["status"], "blocked")

    def test_different_owner(self):
        self.wait_inbox()
        self.answer(actor=key())
        self.assertEqual(self.task["status"], "blocked")

    def test_report_changed_after_request(self):
        self.wait_inbox()
        self.doc["latestRevisionId"] = key()
        self.answer()
        self.assertEqual(self.task["status"], "blocked")

    def test_no_intake_from_questions_or_quotes(self):
        for body in ["Should I " + m.REPLAY, "> " + m.REPLAY, "Approved",
                     m.REPLAY + "\nDeploy now.", m.REPLAY + " Please"]:
            self.message["body"] = body
            with self.assertRaises(ValueError):
                self.start()
        self.assertFalse(self.effects)

    def test_inactive_or_wrong_mode(self):
        for mode in ("plan", "ask"):
            self.chat["workMode"] = mode
            with self.assertRaises(ValueError):
                self.start()
        self.assertFalse(self.effects)

    def test_old_comment(self):
        self.run["contextSnapshot"]["commentId"] = key()
        with self.assertRaises(ValueError):
            self.start()
        self.assertFalse(self.effects)

    def test_brief_uses_matching_card_only(self):
        self.message["body"] = "Prepare a Vision Pilot change for VP-RQ-07: Explain recovery after a camera gap."
        self.start()
        h.inspect_tasks(self, self.info)
        self.assertEqual(self.task["status"], "done")
        self.assertIn("VP-RQ-07", self.doc["body"])
        self.assertIn("VP-TC-07", self.doc["body"])
        self.assertIsNone(self.decision)
        self.tests.assert_not_called()


if __name__ == "__main__":
    unittest.main()
