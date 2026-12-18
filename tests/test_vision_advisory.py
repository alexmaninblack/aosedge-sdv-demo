# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Contract tests for the owner-scoped coordinator briefing."""

import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/engineering"))
import vision_advisory as view  # noqa: E402

sys.path.pop(0)


class AdvisoryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        run, chat, project, issue = (str(uuid4()) for _ in range(4))
        self.enterContext(patch.dict(os.environ, PAPERCLIP_RUN_ID=run))
        self.result = {"body": "Measured result", "key": "impact-analysis",
                       "latestRevisionId": "reviewed"}
        self.task = {"projectId": project, "companyId": "company", "id": issue,
                     "identifier": "SDV-17"}
        self.rows = {
            "heartbeat-runs/" + run: {"issueId": chat},
            "issues/" + chat: {"id": chat},
            "projects/" + project: {"id": project, "companyId": "company"},
            "issues/SDV-17": self.task,
            "issues/" + issue + "/documents/delivery-plan": {
                "body": "Next proof", "latestRevisionId": "current", "key": "delivery-plan"},
            "issues/" + issue + "/documents/impact-analysis": self.result,
        }
        self.calls = []
        self.ready = True
        self.ctx = SimpleNamespace(api=self.api, authorize=self.authorize,
                                   trace=lambda d, k: {"requirement": {"contract": "test"}},
                                   dispatch=lambda m: {"tools": [{"name": "original"}]})
        view.install(self.ctx, self.root)
        draft = dict(useCases=[dict(id="uc", title="Recovery")],
                     design=[dict(id="ds", title="Time", links=[])],
                     testCases=[dict(id="tc", title="Boundary", links=[])],
                     reviewStatus="Draft", requirements=[
                         dict(id=k, title=k, component="Assessment", design=["ds"],
                              useCases=["uc"], testCase="tc") for k in ("VP-RQ-06", "VP-RQ-07")
                     ])
        raw = json.dumps(dict(binding={"project": project}, draft=draft)).encode()
        (self.root / "evidence.json").write_bytes(raw)
        manifest = dict(catalogSha256=view.digest(raw), chat=chat, task="SDV-17",
                        requirement="VP-RQ-07", spec="spec", verifiedAt="recorded",
                        repository="vision", snapshot={}, revision="reviewed",
                        reportSha256=view.digest(self.result["body"].encode()))
        (self.root / "advisory.json").write_text(json.dumps(manifest))

    def api(self, path):
        self.calls.append(path)
        return self.rows[path]

    def authorize(self, *args):
        if not self.ready:
            raise ValueError("private reason")

    def query(self, name=view.IMPACT, **kwargs):
        return self.ctx.dispatch({"method": "tools/call",
                                  "params": {"name": name, "arguments": kwargs}})

    def decode(self, *args, **kwargs):
        return json.loads(self.query(*args, **kwargs)["content"][0]["text"])

    def test_existing_tools_survive(self):
        rows = self.ctx.dispatch({"method": "tools/list"})["tools"]
        self.assertEqual(["original", view.PLAN, view.IMPACT], [t["name"] for t in rows])

    def test_coordinator_can_discover_without_id(self):
        self.assertEqual(self.decode()["catalog"]["VP-RQ-07"]["test"]["id"], "tc")

    def test_selected_case_and_neighbor(self):
        data = self.decode(requirement="VP-RQ-07")
        self.assertEqual(data["comparison"]["body"], self.result["body"])
        self.assertEqual(data["sharedDesignCandidates"], ["VP-RQ-06"])
        self.assertNotIn("Measured result", str(self.decode(requirement="VP-RQ-06")))

    def test_current_plan(self):
        self.assertEqual(self.decode(view.PLAN)["revision"], "current")

    def test_no_arbitrary_query(self):
        self.assertTrue(self.query(path="../private")["isError"])
        self.assertTrue(self.query(requirement="VP-RQ-07/../x")["isError"])
        self.assertEqual(self.calls, [])

    def test_wrong_owner(self):
        self.ready = False
        result = self.query(view.PLAN)
        self.assertTrue(result["isError"])
        self.assertNotIn("private reason", str(result))
        self.assertNotIn("issues/SDV-17", self.calls)

    def test_cross_project(self):
        self.task["projectId"] = "elsewhere"
        self.assertTrue(self.query(view.PLAN)["isError"])

    def test_stale_data(self):
        self.result["body"] = "Edited result"
        self.assertTrue(self.query(requirement="VP-RQ-07")["isError"])
        self.result["body"] = "Measured result"
        self.result["latestRevisionId"] = "new"
        self.assertTrue(self.query(requirement="VP-RQ-07")["isError"])
        with (self.root / "evidence.json").open("a") as out:
            out.write("\n")
        self.assertTrue(self.query()["isError"])


if __name__ == "__main__":
    unittest.main()
