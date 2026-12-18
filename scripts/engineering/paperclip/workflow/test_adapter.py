# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Regression tests for the Vision workspace approval handoff."""

import unittest
from unittest.mock import patch

from workflow import adapter


class ProjectModelSettingsTest(unittest.TestCase):
    agent_id = "00000000-0000-4000-8000-000000000001"

    def test_reads_model_and_effort_from_the_project_agent(self):
        configuration = {"model": "gpt-6.2-sol", "effort": "high"}
        with patch.object(adapter, "request", return_value={"adapterConfig": configuration}) as request:
            settings = adapter.project_model_settings(self.agent_id)
        request.assert_called_once_with(f"/api/agents/{self.agent_id}")
        self.assertEqual(settings, {"model": "gpt-6.2-sol", "reasoningEffort": "high"})

    def test_blank_fields_use_documented_defaults(self):
        with patch.object(adapter, "request", return_value={"adapterConfig": {"effort": ""}}):
            settings = adapter.project_model_settings(self.agent_id)
        self.assertEqual(settings, {"model": "gpt-6.1-sol", "reasoningEffort": "medium"})


class VisionDelegationTest(unittest.TestCase):
    def test_standalone_command_copied_from_agent_chat(self):
        command = "`Please run the Vision Services protocol checks offline.`"
        self.assertIsNotNone(adapter.PROTOCOL_REQUEST.search(command))
        for text in ("Do not use " + command, "Example: " + command, command + " is an example",
                     ">" + command, "`" + command + "`", command + "\nDo not run."):
            with self.subTest(text=text):
                self.assertIsNone(adapter.PROTOCOL_REQUEST.search(text))

    def test_explicit_offline_request(self):
        self.assertIsNotNone(adapter.PROTOCOL_REQUEST.search("Please run the Vision Services protocol checks offline."))
        self.assertIsNotNone(adapter.PROTOCOL_REQUEST.search("Could you run the protocol suite offline?"))

    def test_question_and_negation_do_not_trigger_execution(self):
        for message in ("What test covers this behavior?", "Do not run the protocol checks offline.",
                        "Where can I run the Vision Services protocol checks offline?"):
            with self.subTest(message=message):
                self.assertIsNone(adapter.PROTOCOL_REQUEST.search(message))


class WorkspaceReviewTest(unittest.TestCase):
    def setUp(self):
        self.issue = {"id": "task", "identifier": "SDV-test", "projectId": "vision"}
        self.issue_path = "/api/issues/task"
        self.review = {
            "id": "review",
            "kind": "request_confirmation",
            "status": "accepted",
            "createdByAgentId": "runner",
            "idempotencyKey": f"{adapter.WORKSPACE_REVIEW}:task:tested",
            "resolverPolicy": "human_only",
            "addresseeUserId": "owner",
            "resolvedByUserId": "owner",
            "sourceRunId": "00000000-0000-4000-8000-000000000002",
            "result": {"outcome": "accepted"},
            "payload": {"target": {
                "type": "issue_document", "issueId": "task", "key": adapter.WORKSPACE_RESULT,
                "documentId": "document", "revisionId": "tested",
            }},
        }
        self.document = {
            "id": "document", "latestRevisionId": "tested",
            "body": "[Offline test log](/log) · [Run receipt](/receipt)",
        }
        self.receipt = {
            "issueId": "task", "sourceRevision": adapter.SERVICES_REVISION,
            "status": "passed", "exitCode": 0, "offlinePassed": 11,
        }
        self.responses = {
            self.issue_path + "/interactions": [self.review],
            self.issue_path + f"/documents/{adapter.WORKSPACE_RESULT}": self.document,
            self.issue_path + "/attachments": [
                {"originalFilename": "vision-services-00000000.txt", "contentPath": "/log"},
                {"originalFilename": "vision-services-00000000.json", "contentPath": "/receipt"},
            ],
            "/api/projects/vision": {"decisionOwnerUserId": "owner"},
            "/receipt": self.receipt,
        }
        self.updates = []

    def perform_request(self, path, method="GET", body=None):
        if method == "GET":
            return self.responses[path]
        self.assertEqual((path, method), (self.issue_path, "PATCH"))
        self.updates.append(body)

    def finish_review(self):
        with patch.object(adapter, "request", side_effect=self.perform_request):
            return adapter.finish_workspace_review(self.issue, "runner")

    def test_owner_approval_closes_with_exact_evidence(self):
        self.assertTrue(self.finish_review())
        update, = self.updates
        self.assertEqual(update["status"], "done")
        self.assertIn("revision=tested&interaction=review", update["comment"])
        self.assertIn("[Offline test log](/log)", update["comment"])

    def test_pending_decision_stays_in_review(self):
        self.review["status"] = "pending"
        self.issue["status"] = "in_review"
        self.assertTrue(self.finish_review())
        self.assertEqual(self.updates, [])

    def test_pending_decision_returns_an_early_wakeup_to_review(self):
        self.review["status"] = "pending"
        self.issue["status"] = "todo"
        self.assertTrue(self.finish_review())
        self.assertEqual(self.updates, [{"status": "in_review"}])

    def test_declined_decision_does_not_close(self):
        self.review["status"] = "rejected"
        self.assertFalse(self.finish_review())
        self.assertEqual(self.updates, [])

    def test_foreign_decision_cannot_close(self):
        self.review["resolvedByUserId"] = "another-user"
        with self.assertRaisesRegex(RuntimeError, "decision owner"):
            self.finish_review()
        self.assertEqual(self.updates, [])

    def test_stale_approval_cannot_close(self):
        self.document["latestRevisionId"] = "untested"
        with self.assertRaisesRegex(RuntimeError, "current verification revision"):
            self.finish_review()
        self.assertEqual(self.updates, [])

    def test_nonpassing_receipt_cannot_close(self):
        self.receipt["exitCode"] = 1
        with self.assertRaisesRegex(RuntimeError, "passing Vision Services receipt"):
            self.finish_review()
        self.assertEqual(self.updates, [])
