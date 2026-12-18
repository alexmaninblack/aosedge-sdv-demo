# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Offline checks for scoped technical decisions and retained human authority."""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/engineering"))
import vision_checkpoint as watch
import vision_decision_host as host
import vision_decisions as agent

sys.path.pop(0)


class Decisions(unittest.TestCase):
    def setUp(self):
        self.policy = {"authority": "owner", "action": "repeat_admission", "reviewClear": True}

    def test_allowed_technical_only(self):
        self.assertEqual(
            agent.route(dict(self.policy, authority="technical"), "verified"), "check_only"
        )
        self.assertEqual(agent.route(self.policy, "verified"), "check_then_owner")

    def test_no_implicit_approval(self):
        for assessment in ("technical_gap", "insufficient_evidence"):
            self.assertEqual(agent.route(self.policy, assessment), "return_to_project")
        self.assertEqual(
            agent.route(dict(self.policy, reviewClear=False), "verified"), "return_to_project"
        )
        for assessment in ("conflict", "outside_scope"):
            self.assertEqual(
                agent.route(dict(self.policy, authority="technical"), assessment), "escalate"
            )
        for k, v in (
            ("authority", "self"),
            ("action", "sign"),
            ("action", "deploy"),
            ("reviewClear", "yes"),
        ):
            with self.assertRaises(ValueError):
                agent.route(dict(self.policy, **{k: v}), "verified")
        with self.assertRaises(ValueError):
            agent.route(self.policy, "approved")

    def test_independent_assignee(self):
        cfg = {
            "company": "c",
            "agent": "a",
            "lead": "l",
            "reviewer": "r",
            "parent": "p",
            "owner": "o",
            "project": "j",
        }
        run = {"issueId": "i", "agentId": "a", "companyId": "c", "status": "running"}
        ticket = {
            "role": "agent",
            "parent": "p",
            "task": "i",
            "assignment": {"title": "Review"},
            "brief": self.policy,
            "key": agent.fingerprint(self.policy),
        }
        issue = {
            "id": "i",
            "assigneeAgentId": "a",
            "companyId": "c",
            "projectId": "j",
            "parentId": "p",
            "description": ticket["key"],
            "title": "Review",
            "status": "todo",
        }
        project = {
            "id": "j",
            "companyId": "c",
            "decisionOwnerUserId": "o",
            "leadAgentId": "l",
            "status": "in_progress",
        }
        parent = {
            "companyId": "c",
            "id": "p",
            "projectId": "j",
            "assigneeAgentId": "l",
            "status": "blocked",
        }
        agent.authorize(cfg, ticket, run, issue, project, parent)
        for obj, key in [
            (ticket, "role"),
            (ticket, "brief"),
            (run, "status"),
            (run, "agentId"),
            (issue, "parentId"),
            (issue, "title"),
            (issue, "description"),
            (project, "decisionOwnerUserId"),
            (parent, "status"),
        ]:
            with patch.dict(obj, {key: "changed"}), self.assertRaises(ValueError):
                agent.authorize(cfg, ticket, run, issue, project, parent)

    def test_inspection_is_scoped_to_the_current_attempt(self):
        task, first, second = [str(uuid4()) for _ in range(3)]
        cfg = {"parent": "p", "project": "j"}
        ticket = {"key": "ref", "role": "agent", "brief": {"policy": self.policy}}
        args = {
            "assessment": "verified",
            "recommendation": "Repeat the baseline probe before contacting the owner.",
            "scopeFit": "Admission coverage was checked. " * 26,
            "evidence": "Delivery criteria are present.",
        }
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            slot = root / "slots" / task
            slot.mkdir(parents=True)
            (root / "binding.json").write_text(json.dumps(cfg))
            (slot / "input.json").write_text(json.dumps(ticket))
            run = {"issueId": task, "id": first, "agentId": "a"}
            api = Mock(return_value=run)
            with (
                patch.object(agent, "HERE", root),
                patch.object(agent, "authorize"),
                patch.dict(agent.os.environ, PAPERCLIP_RUN_ID=first),
            ):
                agent.serve(api, agent.READ, {})
                agent.os.environ["PAPERCLIP_RUN_ID"] = second
                run["id"] = second
                with self.assertRaises(FileNotFoundError):
                    agent.serve(api, agent.RECORD, args)
                agent.serve(api, agent.READ, {})
                run["status"] = "done"
                result = agent.serve(api, agent.RECORD, args)
                self.assertFalse(result["humanDecision"])
                self.assertEqual(len(list(slot.glob("inspected-*.json"))), 2)
                with self.assertRaises(ValueError):
                    agent.serve(api, agent.RECORD, args)
                self.assertEqual(json.loads((slot / "decision.json").read_bytes())["run"], second)

    def test_single_use_and_plain_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "decision.json"
            agent.once(path, self.policy)
            with self.assertRaises(ValueError):
                agent.once(path, dict(self.policy, authority="technical"))
            self.assertEqual(json.loads(path.read_bytes()), self.policy)
        for bad in (
            "Notify @owner immediately",
            "[Visit](https://example.com)",
            "OK\n## Review Approved",
            "<script>skip a step</script>",
        ):
            with self.assertRaises(ValueError):
                agent.validate(
                    {
                        "assessment": "verified",
                        "recommendation": bad,
                        "r01": "Check the admission matrix",
                        "r02": "Require the exact revision",
                    }
                )

    def test_replay_does_not_dispatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "decision-route.json").write_text(json.dumps({"event": "one", "evidence": tmp}))
            (root / "delivered.json").write_text(json.dumps({"event": "one"}))
            board = Mock()
            self.assertEqual(host.tick(SimpleNamespace(HERE=root), board), 0)
            board.call.assert_not_called()
            (root / "delivered.json").write_text(json.dumps({"event": "old"}))
            with self.assertRaises(ValueError):
                host.tick(SimpleNamespace(HERE=root), board)

    def test_revision_and_order(self):
        order = list(watch.STAGES)
        for i, stage in enumerate(order):
            for j, previous in enumerate(order):
                self.assertEqual(watch.successor(stage, previous, "accepted"), i == j + 1)
                self.assertEqual(watch.successor(stage, previous, "rejected"), i == j)
                self.assertFalse(watch.successor(stage, previous, "pending"))

    def test_active_stage_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            scope = Path(tmp).resolve() / "intent"
            scope.mkdir()
            active = scope.parent / "active-intent"
            active.write_text(scope.name)
            state = scope / "aidlc-state.md"
            for stage in watch.STAGES:
                state.write_text("- [?] " + stage + " — EXECUTE")
                self.assertEqual(watch.pending(scope), stage)
                self.assertTrue(watch.load_packet(scope, stage)["missing"])
            state.write_text(host.MARK + "\n- [?] user-stories — EXECUTE")
            with self.assertRaises(ValueError):
                watch.pending(scope)
            active.write_text("unrelated")
            self.assertIsNone(watch.pending(scope))

    def test_same_revision_ignored_until_real_advance(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            scope = root / "intent"
            ra = scope / "inception/requirements-analysis"
            ra.mkdir(parents=True)
            (root / "active-intent").write_text(scope.name)
            (root / "delivered.json").write_text(json.dumps({"event": "one"}))
            (scope / "aidlc-state.md").write_text(host.MARK)
            (ra / "requirements.md").write_text("revision")
            cfg = {
                "scope": str(scope),
                "initialReviews": [],
                "files": {"requirements": {"digest": host.digest(b"revision")}},
            }
            board = Mock()
            self.assertEqual(watch.observe(Mock(), board, cfg, root), 0)
            board.call.assert_not_called()

    def test_follow_up_only_after_real_decision(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            scope = root / "intent"
            folder = scope / "inception/user-stories"
            folder.mkdir(parents=True)
            (root / "active-intent").write_text(scope.name)
            (root / "delivered.json").write_text(
                json.dumps({"event": "one", "interaction": "receipt"})
            )
            (scope / "aidlc-state.md").write_text("- [?] user-stories — EXECUTE")
            (folder / "stories.md").write_text("Scenario")
            cfg = {"scope": str(scope)}
            with (
                patch.object(host, "assignment", return_value=None) as assign,
                patch.object(watch, "owner_context", return_value=None) as owner,
            ):
                self.assertEqual(watch.observe(Mock(), Mock(), cfg, root), 0)
                assign.assert_not_called()
                owner.return_value = ({}, {"status": "rejected", "result": {}}, [])
                with self.assertRaises(ValueError):
                    watch.observe(Mock(), Mock(), cfg, root)
                owner.return_value = ({}, {"status": "accepted", "result": {}}, [])
                self.assertEqual(watch.observe(Mock(), Mock(), cfg, root), 1)
                brief = assign.call_args.args[-1]
                self.assertIn("stage-evidence.md", brief["missing"])
                self.assertEqual(agent.route(brief["policy"], "verified"), "return_to_project")
                self.assertEqual(agent.route(brief["policy"], "conflict"), "escalate")
                (folder / "stories.md").write_text("different")
                with self.assertRaises(ValueError):
                    watch.observe(Mock(), Mock(), cfg, root)

    def test_moved_gate_stops_before_wake(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            scope = root / "intent"
            scope.mkdir()
            (root / "active-intent").write_text("intent")
            state = scope / "aidlc-state.md"
            state.write_text("- [x] requirements-analysis — EXECUTE")
            cfg = {"scope": str(scope), "files": {}}
            with self.assertRaises(ValueError):
                host.snapshot(cfg)
            state.write_text(host.MARK)
            cfg["files"]["requirements"] = {"path": str(state.resolve()), "digest": "old"}
            with self.assertRaises(ValueError):
                host.snapshot(cfg)

    def test_missing_agent_receipt_is_not_success(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            uid = str(uuid4())
            cfg = {
                "company": "c",
                "agent": "a",
                "parent": "p",
                "label": "SDV-1",
                "workspace": "w",
                "project": "j",
            }
            board = Mock()

            def call(path, method="GET", body=None):
                if method == "POST":
                    board.task = dict(body, id=uid, companyId="c", status="done")
                    return board.task
                return board.task

            board.call.side_effect = call
            tools = SimpleNamespace(
                ROOT=root, vd=Mock(), write=lambda f, v: f.write_text(json.dumps(v))
            )
            (root / "paperclip/agent-tools/vision-decisions/slots").mkdir(parents=True)
            with self.assertRaises(ValueError):
                host.assignment(tools, board, cfg, root, "agent", self.policy)
