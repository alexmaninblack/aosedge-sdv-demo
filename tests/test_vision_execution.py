# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Tests for delegated work. All authorities, messages and candidate files are fixtures."""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/engineering"))
import vision_candidate as vc
import vision_delivery as vd
import vision_dispatch as worker
import vision_execution as ec

sys.path.pop(0)


def uid():
    return str(uuid4())


def write(path, data):
    path.write_text(json.dumps(data))


class ExecutionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.cfg = c = {
            name: uid()
            for name in (
                "agent",
                "lead",
                "engineer",
                "qa",
                "reviewer",
                "owner",
                "chat",
                "workspace",
                "roleWorkspace",
                "company",
                "project",
            )
        }
        self.msg = {
            "id": uid(),
            "authorUserId": c["owner"],
            "createdAt": "1",
            "body": "Add the missing regression tests for camera gap recovery.",
        }
        self.run = {
            "id": uid(),
            "agentId": c["agent"],
            "issueId": c["chat"],
            "status": "running",
            "companyId": c["company"],
            "contextSnapshot": {"commentId": self.msg["id"]},
        }
        self.chat = {
            "id": c["chat"],
            "workMode": "standard",
            "conversationUserId": c["owner"],
            "conversationAgentId": c["agent"],
        }
        self.project = {
            "id": c["project"],
            "leadAgentId": c["lead"],
            "companyId": c["company"],
            "decisionOwnerUserId": c["owner"],
            "status": "in_progress",
        }
        self.tasks = []
        self.parent = dict(
            ec.parent_body(c, self.msg),
            id=uid(),
            createdByAgentId=c["agent"],
            originIssueId=c["chat"],
            companyId=c["company"],
            identifier="VP-1",
            originRunId=self.run["id"],
        )
        self.context = SimpleNamespace(activate=False, api=self.api, authorize=lambda *_: None)

    def test_scoped_feature_assignment_never_reuses_test_only_authority(self):
        cfg = self.cfg
        parent = dict(self.parent, status="in_review", assigneeAgentId=cfg["lead"])
        scope = {
            "parent": parent["id"],
            "revision": uid(),
            "request": ec.digest(parent["description"].encode()),
        }
        for role in ec.FEATURE_JOBS:
            briefing = {"approvedPlan": scope["revision"]}
            key = worker.fingerprint(briefing)
            task = {
                "id": uid(),
                "assigneeAgentId": cfg[role],
                "parentId": parent["id"],
                "projectId": cfg["project"],
                "projectWorkspaceId": cfg["roleWorkspace"],
                "status": "todo",
                "companyId": cfg["company"],
                "title": ec.FEATURE_JOBS[role],
                "description": ec.feature_detail(role, parent, key),
            }
            run = dict(self.run, agentId=cfg[role], issueId=task["id"])
            ticket = {
                "task": task["id"],
                "parent": parent["id"],
                "role": role,
                "key": key,
                "briefing": briefing,
            }
            args = (cfg, self.project, parent, task, run, ticket, scope)
            self.assertEqual(ec.feature_context(*args), role)
            self.assertTrue(task["description"].startswith("Vision regression delivery v1 · "))
            for source, field in (
                (scope, "revision"),
                (parent, "description"),
                (run, "agentId"),
                (task, "parentId"),
                (task, "projectWorkspaceId"),
                (run, "status"),
                (ticket, "key"),
                (parent, "status"),
            ):
                with patch.dict(source, {field: uid()}), self.assertRaises(ValueError):
                    ec.feature_context(*args)
            with self.assertRaises(ValueError):
                ec.task_context(cfg, self.project, parent, task, run)

    def test_revision_keeps_unblock_owner_with_the_acting_specialist(self):
        for role in ec.FEATURE_JOBS:
            with self.subTest(role=role):
                verdict = {
                    "agent": self.cfg[role],
                    "role": role,
                    "key": uid(),
                    "decision": "revise",
                    "reason": "A boundary case needs correction.",
                }
                payload = ec.decision_payload(verdict)
                self.assertEqual(payload["status"], "blocked")
                owner = payload["unblockDescriptor"]["owner"]
                self.assertEqual(owner, {"agentId": self.cfg[role]})
                self.assertNotEqual(owner["agentId"], self.cfg["lead"])
                self.assertEqual(payload["comment"], ec.decision_text(verdict))
                accepted = ec.decision_payload(dict(verdict, decision="pass"))
                self.assertEqual(accepted["status"], "done")
                self.assertNotIn("unblockDescriptor", accepted)

    def test_review_requires_all_pages_in_the_assigned_run(self):
        dispatch = {"agent": uid(), "role": "reviewer", "run": uid(), "key": uid()}
        parts = ["patch", "checks"]
        write(self.root / "inspected.json", dispatch)
        for bad in (True, 0, 3, -1, "1"):
            with self.assertRaises(ValueError):
                ec.review_page(self.root, dispatch, parts, bad)
        self.assertEqual(ec.review_page(self.root, dispatch, parts, 2)["content"], "checks")
        with self.assertRaises(FileNotFoundError):
            ec.verify_review_pages(self.root, dispatch, parts)
        ec.review_page(self.root, dispatch, parts, 1)
        ec.verify_review_pages(self.root, dispatch, parts)
        with patch.dict(dispatch, run=uid()), self.assertRaises(FileNotFoundError):
            ec.verify_review_pages(self.root, dispatch, parts)
        with patch.dict(dispatch, role="engineer"), self.assertRaises(ValueError):
            ec.review_page(self.root, dispatch, parts, 1)

    def api(self, path, body=None):
        if path.endswith("/comments"):
            return [self.msg]
        if path.endswith("/issues"):
            self.assertEqual(
                body["idempotencyKey"], ec.parent_body(self.cfg, self.msg)["idempotencyKey"]
            )
            self.tasks.append(self.parent)
            return self.parent
        if "?projectId=" in path:
            return self.tasks
        self.assertEqual(path, "issues/" + self.parent["id"])
        return self.parent

    def request(self, name=ec.START, **args):
        return ec.coordinator(self.context, self.cfg, self.run, self.chat, self.project, name, args)

    def test_analysis_is_not_execution(self):
        for text in [
            "What is missing from regression coverage?",
            "Add the missing tests?",
            "Do not add missing recovery tests.",
            "Add VP-TC-07 tests and deploy.",
            "Add the missing recovery tests if possible.",
            "Add CarPlay tests.",
            "Add tests for VP-TC-04.",
            "Run the VP-TC-07 tests.",
            "Add missing tests and change the threshold.",
            "Add missing tests and push.",
            "Не добавляй недостающие тесты.",
            '"Add missing tests."',
        ]:
            with self.subTest(text=text), self.assertRaises(ValueError):
                ec.request_scope(text, "VP-TC-07")

    def test_followup_requires_context(self):
        text = "Please add those seven missing tests."
        with self.assertRaises(ValueError):
            ec.request_scope(text, "A different topic")
        ec.request_scope(text, "See VP-TC-07")
        ec.request_scope("Добавь недостающие тесты восстановления после обрыва камеры.", "")

    def test_plan_and_ask_cannot_start(self):
        for mode in ("plan", "ask"):
            self.chat["workMode"] = mode
            with self.assertRaises(ValueError):
                self.request()
        self.assertFalse(self.tasks)

    def test_no_agent_or_stale_owner_request(self):
        for rows in (
            [dict(self.msg, authorAgentId=uid())],
            [dict(self.msg, authorUserId=uid())],
            [self.msg, dict(self.msg, id=uid(), createdAt="2")],
        ):
            with self.assertRaises(ValueError):
                ec.source_message(rows, self.cfg, self.msg["id"])

    def test_no_caller_selected_code(self):
        with self.assertRaises(ValueError):
            self.request(path="runtime.py")

    def test_repeated_delivery_discovers_existing_task(self):
        self.assertIn("No scoped", self.request(ec.STATUS)["status"])
        first = self.request()
        self.assertEqual(first, self.request())
        self.assertEqual(1, len(self.tasks))
        self.assertEqual(first["url"], "/SDV/issues/VP-1")

    def test_source_pins(self):
        c = self.cfg
        c.update(impactRevision=uid(), impactHash=ec.digest(b"contract"))
        entries = {
            "/api/heartbeat-runs/" + self.run["id"]: self.run,
            worker.ISSUES + c["chat"]: self.chat,
            worker.ISSUES + c["chat"] + "/comments": [self.msg],
            worker.IMPACT: {"body": "contract", "latestRevisionId": c["impactRevision"]},
        }
        board = SimpleNamespace(user=c["owner"], call=entries.__getitem__)
        self.assertEqual(worker.authorize(board, c, self.parent, self.project)[0], self.msg)
        entries[worker.IMPACT]["latestRevisionId"] = uid()
        with self.assertRaises(ValueError):
            worker.authorize(board, c, self.parent, self.project)

    def test_changed_role_or_workspace(self):
        c = self.cfg
        for role in ec.ROLES:
            run = dict(self.run, issueId=uid(), agentId=c[role])
            task = {
                "id": run["issueId"],
                "parentId": self.parent["id"],
                "companyId": c["company"],
                "projectId": c["project"],
                "projectWorkspaceId": ec.workspace(c, role),
                "title": ec.JOBS[role],
                "status": "todo",
                "assigneeAgentId": c[role],
            }
            self.assertEqual(ec.task_context(c, self.project, self.parent, task, run), role)
            for key in ["projectWorkspaceId", "assigneeAgentId", "parentId", "projectId"]:
                with self.assertRaises(ValueError):
                    ec.task_context(c, self.project, self.parent, dict(task, **{key: uid()}), run)

    def test_once_only(self):
        data = {"run": uid(), "agent": uid()}
        path = self.root / "request.json"
        ec.publish(path, data)
        ec.publish(path, data)
        with self.assertRaises(ValueError):
            ec.publish(path, dict(data, run=uid()))
        self.assertEqual(ec.read(path), data)

    def test_read_only_inspection_can_be_repeated_before_any_effect(self):
        first = {"task": uid(), "agent": uid(), "key": "original", "run": uid()}
        second = dict(first, run=uid())
        ec.inspect_slot(self.root, first)
        with self.assertRaises(ValueError):
            ec.inspect_slot(self.root, dict(second, key="different"))
        ec.inspect_slot(self.root, second)
        self.assertEqual(ec.read(self.root / "inspected.json"), second)
        self.assertEqual(ec.read(self.root / ("inspection-" + first["run"] + ".json")), first)
        for marker in ["decision.json", "request.json", "result.json"]:
            path = self.root / marker
            write(path, second)
            with self.assertRaises(ValueError):
                ec.inspect_slot(self.root, dict(second, run=uid()))
            path.unlink()

    def test_only_a_retired_read_only_inspection_can_be_replaced(self):
        parent = self.parent
        role = "lead"
        host = SimpleNamespace(ROOT=self.root, vd=vd, write=write, audit=lambda *_: None)
        slots = self.root / "paperclip/agent-tools/vision-execution/slots"
        slots.mkdir(parents=True)
        rows = []
        brief = {"request": "Test only"}

        def call(path, method="GET", body=None):
            if method == "POST":
                rows.append(dict(body, companyId=self.cfg["company"], id=uid(), identifier="VP-2"))
                return rows[-1]
            (row,) = [r for r in rows if path.endswith(r["id"])]
            if method == "PATCH":
                row.update(body)
            return row

        def assign():
            return worker.assign(
                host, SimpleNamespace(call=call), self.cfg, parent, role, self.root, brief, rows
            )

        item, slot, key = assign()
        item["status"] = "cancelled"
        self.assertEqual(assign()[0]["id"], item["id"])
        write(self.root / "retired-inspection.json", {"task": item["id"], "key": key})
        write(slot / "decision.json", {"decision": "revise"})
        with self.assertRaises(ValueError):
            assign()
        (slot / "decision.json").unlink()
        self.assertNotEqual(assign()[0]["id"], item["id"])
        self.assertEqual(assign()[0]["id"], rows[-1]["id"])
        self.assertEqual(len(rows), 2)

    def test_decision_requires_matching_comment_and_successful_run(self):
        uid_task = uid()
        req = {
            "task": uid_task,
            "run": uid(),
            "role": "reviewer",
            "agent": self.cfg["reviewer"],
            "key": "pin",
        }
        d = dict(req, decision="pass", reason="The scope and evidence agree.")
        write(self.root / "decision.json", d)
        write(self.root / "inspected.json", req)
        child = {"id": uid_task, "identifier": "VP-2", "status": "done"}
        run = {
            "issueId": uid_task,
            "agentId": req["agent"],
            "companyId": self.cfg["company"],
            "status": "running",
        }
        comments = []
        board = SimpleNamespace(call=lambda p: comments if p.endswith("comments") else run)

        def verdict():
            return worker.decision(board, self.cfg, "reviewer", child, self.root, "pin", self.root)

        self.assertIsNone(verdict())
        run["status"] = "succeeded"
        comments.append(
            {
                "id": uid(),
                "authorAgentId": req["agent"],
                "body": ec.decision_text(d),
                "createdByRunId": uid(),
            }
        )
        with self.assertRaises(ValueError):
            verdict()
        comments[0]["createdByRunId"] = req["run"]
        self.assertEqual(verdict()["decision"], "pass")
        comments[0]["deletedAt"] = "today"
        with self.assertRaises(ValueError):
            verdict()

    def test_reconcile_lost_create_before_wake(self):
        host = SimpleNamespace(ROOT=self.root, vd=vd, write=write, audit=lambda *_: None)
        (self.root / "paperclip/agent-tools/vision-execution/slots").mkdir(parents=True)
        rows = []
        wakes = []

        def call(path, method="GET", body=None):
            if method == "POST":
                rows.append(dict(body, companyId=self.cfg["company"], id=uid(), identifier="VP-2"))
                raise TimeoutError
            if method == "PATCH":
                wakes.append(path)
                rows[0].update(body)
            return rows[0]

        def assign():
            return worker.assign(
                host,
                SimpleNamespace(call=call),
                self.cfg,
                self.parent,
                "qa",
                self.root,
                {"trace": "recovery"},
                rows,
            )

        with self.assertRaises(TimeoutError):
            assign()
        assign()
        assign()
        self.assertEqual((len(rows), len(wakes)), (1, 1))
        rows[0]["assigneeAgentId"] = uid()
        with self.assertRaises(ValueError):
            assign()

    def test_candidate_receipt_rejects_modified_log_patch_and_tree(self):
        row = {"suite": "target", "sha256": ec.digest(b"ok")}
        c = {"patchSha256": ec.digest(b"diff")}
        record = {"passed": True, "candidate": c, "logSha256": ec.digest(b"log"), "checks": [row]}
        files = {"run.log": b"log", "coverage.patch": b"diff", "target.txt": b"ok"}
        with patch.object(vc, "identify", return_value=c):
            for name, data in files.items():
                (self.root / name).write_bytes(data)
            vc.prove({}, self.root, c, record)
            for name, data in files.items():
                (self.root / name).write_bytes(b"edited")
                with self.assertRaises(ValueError):
                    vc.prove({}, self.root, c, record)
                (self.root / name).write_bytes(data)
            with self.assertRaises(ValueError):
                vc.prove({}, self.root, dict(c, tree=uid()), record)


if __name__ == "__main__":
    unittest.main()
