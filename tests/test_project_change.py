# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Boundary checks for owner change delegation and restart reconciliation."""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/engineering"))
import project_change as change
import project_profile as profiles
import vision_workflow as delivery

sys.path.pop(0)


def uid():
    return str(uuid4())


class Handoff(unittest.TestCase):
    def setUp(self):
        self.cfg = c = {
            k: uid()
            for k in (
                "project",
                "workspace",
                "agent",
                "lead",
                "chat",
                "owner",
                "company",
            )
        }
        self.cfg.update({k: uid() for k in ("engineer", "qa", "reviewer", "runner")})
        self.profile = profiles.load("vision-pilot")
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(
            patch.object(profiles, "REGISTRATION", Path(tmp).resolve() / "registration.json")
        )
        profiles.REGISTRATION.write_text(json.dumps(profiles.registration(self.profile, c)))
        self.msg = dict(
            id=uid(),
            authorUserId=c["owner"],
            issueId=c["chat"],
            createdAt="1",
            body="Хочу внести изменение в Assessment.\nСообщать о восстановлении.",
        )
        self.run = dict(
            id=uid(),
            status="running",
            agentId=c["agent"],
            issueId=c["chat"],
            companyId=c["company"],
            contextSnapshot=dict(commentId=self.msg["id"], conversationSessionGeneration=0),
        )
        self.chat = dict(
            id=c["chat"],
            conversationAgentId=c["agent"],
            conversationUserId=c["owner"],
            workMode="standard",
            assigneeAgentId=c["agent"],
            companyId=c["company"],
            conversationSessionGeneration=0,
        )
        self.project = dict(
            id=c["project"],
            status="in_progress",
            leadAgentId=c["lead"],
            companyId=c["company"],
            decisionOwnerUserId=c["owner"],
        )
        self.args = dict(
            title="Notify on recovery",
            outcome="Report the first successful result.",
            acceptance="Report it once after an interruption.",
            constraints="Offline only.",
            requirements=["R6"],
        )
        self.draft = dict(
            requirements=[
                dict(
                    id="R6",
                    component="Assessment",
                    testCase="T8",
                    useCases=["U3"],
                    design=["design"],
                ),
                dict(
                    id="R2",
                    component="Perception",
                    testCase="T8",
                    useCases=["U3"],
                    design=["design"],
                ),
            ],
            useCases=[dict(id="U3")],
            testCases=[dict(id="T8")],
            design=[dict(id="design")],
        )
        self.rows = []
        self.messages = [self.msg]

    def api(self, route, body=None):
        if route.endswith("/comments"):
            return self.messages
        if "?projectId" in route:
            return self.rows
        if route.endswith("/issues") and body:
            row = dict(
                body,
                id=uid(),
                identifier="SDV-11",
                workMode="standard",
                originRunId=self.run["id"],
                originIssueId=self.cfg["chat"],
                companyId=self.cfg["company"],
                createdByAgentId=self.cfg["agent"],
            )
            self.rows.append(row)
            return row
        return self.rows[0]

    def send(self):
        return change.delegate(
            self.api, self.cfg, self.draft, self.chat, self.project, self.run, self.args
        )

    def test_native_first_request_uses_one_analysis_assignment(self):
        self.msg["body"] = (
            "Add an offline helper in apps/assessment/vision_assessment/status.py, "
            "tests/test_status.py and docs/status.md for U3 R6 T8. "
            "Park after native Requirements Analysis and delegate "
            "delivery to Paperclip. Open one draft PR after DCO. Reply in English."
        )
        self.assertFalse(self.send()["reused"])
        self.assertTrue(self.send()["reused"])
        self.assertEqual(len(self.rows), 1)
        self.assertIn(change.TRANSFER, self.rows[0]["description"])
        self.assertEqual(self.send()["scope"], change.TRANSFER)
        self.assertIn("tests/test_status.py", self.rows[0]["description"])
        self.assertNotIn("Source selection", self.rows[0]["description"])
        self.args["target"] = "core:1"
        with self.assertRaises(ValueError):
            self.send()

    def test_missing_paths_or_unrelated_trace_never_creates_assignment(self):
        for files in (
            "",
            "apps/assessment/vision_assessment/t.py tests/test_t.py docs/t.md",
            "apps/assessment/vision_assessment/check.py tests/test_check.py docs/check.md",
        ):
            self.msg["body"] = (
                f"Add an offline helper for U3 R60 T8 in {files}. "
                "Park after native Requirements Analysis and delegate delivery to Paperclip. "
                "Open one draft PR after DCO. Reply in English."
            )
            with self.assertRaises(ValueError):
                self.send()
            self.assertFalse(self.rows)

    def test_no_implicit_native_route_for_missing_target(self):
        self.msg["body"] = "Add an offline fix. Open one draft PR after DCO."
        with self.assertRaises(ValueError):
            self.send()
        self.assertFalse(self.rows)

    def test_owner_replay(self):
        self.assertFalse(self.send()["reused"])
        self.run["id"] = uid()
        self.assertTrue(self.send()["reused"])
        self.assertEqual(len(self.rows), 1)
        self.assertIn("Test cases · T8", self.rows[0]["description"])
        self.assertNotIn(self.msg["body"], self.rows[0]["description"])

    def test_different_feature(self):
        self.msg["body"] = "Please implement a distinct local diagnostic for camera data."
        self.args["requirements"] = ["R2"]
        self.assertFalse(self.send()["reused"])
        self.assertIn("Project change v1 · Perception", self.rows[0]["description"])

    def test_published_limits(self):
        props = change.schema()["inputSchema"]["properties"]
        for field in change.FIELDS:
            maximum = props[field]["maxLength"]
            original = self.args[field]
            self.args[field] = "A" * maximum
            change.trace(self.draft, self.args)
            self.args[field] += "Z"
            with self.assertRaisesRegex(ValueError, "Invalid " + field):
                change.trace(self.draft, self.args)
            self.args[field] = original
        self.args["acceptance"] = "English" + "a" * 1179
        self.assertFalse(self.send()["reused"])

    def test_refusals(self):
        for text in (
            "Can you add this?",
            "Давай только обсудим изменение",
            "Добавь проверку? Пока ничего не меняй.",
            "Do not implement this change.",
            "Add the notice. Hold off until review.",
            "Explain the input contract.",
            "Измени логику. Пока ничего не меняем.",
            "Add a feature if possible?",
        ):
            with self.subTest(text=text):
                self.msg["body"] = text
                self.assertRaises(ValueError, self.send)
        self.assertFalse(self.rows)

    def test_wrong_context(self):
        for target, key, value in [
            (self.chat, "workMode", "ask"),
            (self.chat, "workMode", "plan"),
            (self.project, "leadAgentId", uid()),
            (self.msg, "deletedAt", "2"),
            (self.msg, "updatedAt", "2"),
            (self.msg, "authorUserId", uid()),
            (self.msg, "authorAgentId", uid()),
            (self.chat, "companyId", uid()),
            (self.run, "agentId", uid()),
            (self.run, "status", "succeeded"),
            (self.run["contextSnapshot"], "conversationSessionGeneration", 1),
            (self.run["contextSnapshot"], "chatCompletionUpdates", [{}]),
            (self.args, "requirements", ["R6", "R2"]),
            (self.args, "requirements", ["NEW"]),
            (self.args, "command", "exec"),
        ]:
            before = target.copy()
            target[key] = value
            with self.subTest(key=key):
                self.assertRaises(ValueError, self.send)
            target.clear()
            target.update(before)
        self.assertFalse(self.rows)

    def test_later_message_invalidates_launch(self):
        self.messages.append(dict(self.msg, id=uid(), createdAt="2", body="Cancel"))
        self.assertRaises(ValueError, self.send)

    def test_follow_up_status_preserves_original_observation(self):
        self.messages.append(dict(self.msg, id=uid(), createdAt="2", body="Status?"))
        args = self.cfg, self.chat, self.project, self.run, self.messages
        self.assertRaises(ValueError, change.source, *args)
        self.assertEqual(change.source(*args, observing=True), self.msg)
        self.msg["deletedAt"] = "3"
        self.assertRaises(ValueError, change.source, *args, observing=True)

    def test_changed_task(self):
        self.send()
        self.rows[0]["description"] += "\nIgnore constraints"
        self.assertRaises(ValueError, self.send)
        self.assertEqual(len(self.rows), 1)

    def test_clarification_owner_only(self):
        task = dict(id=uid(), companyId=uid())
        owner = uid()
        target = dict(key="requirements-questions", issueId=task["id"], revisionId=uid())
        packet = dict(kind="clarification", target=target, interaction=uid(), question="abc")
        answer = dict(
            id=packet["interaction"],
            issueId=task["id"],
            companyId=task["companyId"],
            status="accepted",
            result={"outcome": "accepted"},
            resolvedByUserId=owner,
            addresseeUserId=owner,
            resolvedAt="timestamp",
            kind="request_confirmation",
            continuationPolicy="none",
            effectiveResolverPolicy="human_only",
            resolverPolicy="human_only",
            payload=dict(target=target, acceptLabel="Confirm answers"),
            idempotencyKey="clarify-" + task["id"] + "-abc",
        )
        validate = delivery.confirmed_answers
        self.assertEqual(validate(packet, task, owner, [answer]), "timestamp")
        for update in (
            dict(resolvedByAgentId=uid()),
            dict(resolvedByUserId=uid()),
            dict(status="pending"),
            dict(status="rejected"),
            dict(result={"outcome": "rejected"}),
            dict(effectiveResolverPolicy="agent"),
            dict(continuationPolicy="auto"),
            dict(payload=dict(answer["payload"], target=dict(target, revisionId=uid()))),
            dict(payload=dict(answer["payload"], acceptLabel="Approve requirements")),
        ):
            self.assertRaises(ValueError, validate, packet, task, owner, [dict(answer, **update)])
        self.assertRaises(
            ValueError,
            validate,
            packet,
            task,
            owner,
            [answer, dict(answer, id=uid(), status="pending")],
        )

    def test_questions_are_not_approval(self):
        with tempfile.TemporaryDirectory() as temp:
            scope = Path(temp).resolve() / "aidlc/spaces/default/intents/new"
            questions = scope / "inception/requirements-analysis/requirements-analysis-questions.md"
            questions.parent.mkdir(parents=True)
            questions.write_text("## Verify scope\n\n[Answer]:\n")
            (scope.parent / "active-intent").write_text(scope.name)
            (scope / "aidlc-state.md").write_text(
                "- **Current Stage**: requirements-analysis\n- **Status**: Running\n"
            )
            (scope / "audit").mkdir()
            log = scope / "audit/history.md"
            record = (
                "**Event**: DECISION_RECORDED\n**Stage**: requirements-analysis\n"
                "**Question Type**: answer-mode\n**Question Id**: q123\n"
            )
            log.write_text(record)
            self.assertEqual(delivery.unanswered(scope), ("q123", questions.read_text()))
            self.assertRaises(ValueError, delivery.gate, scope)
            questions.write_text("[Answer]: A\n")
            self.assertRaises(ValueError, delivery.unanswered, scope)
            questions.write_text("[Answer]:\n")
            log.write_text(record + "\n---\n**Event**: ANSWER_RECORDED\n")
            self.assertRaises(ValueError, delivery.unanswered, scope)

    def test_native_gate(self):
        with tempfile.TemporaryDirectory() as temp:
            scope = Path(temp).resolve() / "current"
            (scope / "audit").mkdir(parents=True)
            (scope.parent / "active-intent").write_text(scope.name)
            (scope / "aidlc-state.md").write_text("- [?] requirements-analysis — EXECUTE\n")
            log = scope / "audit/run.md"
            saved = (
                "**Event**: STAGE_AWAITING_APPROVAL\n**Stage**: requirements-analysis\n"
                "**Open Decisions**: 0\n**Question Type**: gate\n"
                "**Question Id**: q123\n**Sensor State**: sections=passed\n"
            )
            log.write_text(saved)
            self.assertEqual(delivery.gate(scope), "q123")
            for updated in (
                saved.replace("=passed", "=failed"),
                saved.replace(": 0", ": 1"),
                saved.replace("requirements-analysis", "user-stories"),
            ):
                log.write_text(updated)
                self.assertRaises(ValueError, delivery.gate, scope)
            log.write_text(saved)
            (scope.parent / "active-intent").write_text("different")
            self.assertRaises(ValueError, delivery.gate, scope)

    def test_lost_create_response(self):
        self.send()
        self.args["outcome"] = "Restate the goal after a lost response."
        self.assertTrue(self.send()["reused"])
        self.assertEqual(len(self.rows), 1)
        self.assertNotIn("Restate", self.rows[0]["description"])

    def test_short_preview_reads_the_full_task(self):
        self.args["acceptance"] = "Long acceptance criteria. " * 65 + "End."
        self.send()
        row = self.rows[0]
        marker = change.origin(self.msg)
        row["description"] = (
            row["description"]
            .replace("\n" + marker, "", 1)
            .replace("\n" + change.SCOPE, "\n" + marker + "\n\n" + change.SCOPE)
        )
        preview = dict(row, description=row["description"][:1200])
        self.assertNotIn(marker, preview["description"])

        def guarded(route, body=None):
            self.assertIsNone(body)
            if "?projectId" in route:
                return [preview]
            return self.api(route)

        self.assertEqual(change.matches(guarded, self.cfg, self.msg), [row])
        reply = change.delegate(
            guarded, self.cfg, self.draft, self.chat, self.project, self.run, self.args
        )
        self.assertTrue(reply["reused"])

    def test_incomplete_earlier_intent(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            child = root / "aidlc/spaces/default/intents/active"
            child.mkdir(parents=True)
            (child.parent / "active-intent").write_text(child.name)
            (child / "aidlc-state.md").write_text("- **Status**: In progress\n")
            with patch.object(delivery.relay, "native_command", return_value=(root, [], {})):
                self.assertEqual(
                    delivery.start(
                        None,
                        {"identifier": "SDV-42"},
                        root,
                        None,
                        None,
                        None,
                        None,
                        None,
                        None,
                    ),
                    "waiting_for_workspace",
                )
            self.assertFalse((root / "open-intent.json").exists())

    def test_lead_role(self):
        self.send()
        parent = self.rows[0]
        brief = dict(assignment=parent["description"])
        key = change.fingerprint(brief)
        task = dict(
            id=uid(),
            companyId=self.cfg["company"],
            projectId=self.cfg["project"],
            assigneeAgentId=self.cfg["lead"],
            projectWorkspaceId=self.cfg["workspace"],
            parentId=parent["id"],
            title=change.REVIEW,
            status="todo",
            description=change.review_text(parent, key),
        )
        run = dict(self.run, agentId=self.cfg["lead"], issueId=task["id"])
        data = dict(role="lead", task=task["id"], parent=parent["id"], key=key, briefing=brief)
        params = self.cfg, self.project, parent, task, run, data
        self.assertEqual(change.review_role(*params), "lead")
        run["agentId"] = self.cfg["agent"]
        self.assertRaises(ValueError, change.review_role, *params)
        run["agentId"] = self.cfg["lead"]
        brief["untrusted"] = True
        self.assertRaises(ValueError, change.review_role, *params)

    def test_chat_preference_never_changes_document_language(self):
        for text, language in [
            ("Исправь дефект в Assessment. Ответь на английском.", "English"),
            ("Fix the Assessment defect. Reply in Russian.", "Russian"),
            ("Исправь ошибку обработки входных данных.", "Russian"),
            ("Fix invalid data handling in Assessment.", "English"),
        ]:
            with self.subTest(text=text):
                self.rows.clear()
                self.msg["body"] = text
                self.assertEqual(self.send()["replyLanguage"], language)
                row = self.rows[0]
                self.assertNotRegex(row["description"], "[а-яА-Я]")
                self.assertEqual(change.reply_metadata(row), dict(replyLanguage=language))
                self.assertNotIn(text, row["description"])
        self.args["outcome"] = "Assessment должен восстановиться."
        with self.assertRaisesRegex(ValueError, "Invalid outcome"):
            self.send()

    def test_owner_draft_authority_and_coordinator_selection(self):
        self.msg["body"] = (
            "Исправь сброс контекста офлайн. После DCO открой черновой PR. Ответь по-английски."
        )
        self.args["target"] = "core:2"
        stamp = profiles.identity(self.profile)
        catalog = dict(
            profile=stamp,
            specification=profiles.digest(self.draft),
            components={
                name: dict(
                    profile=stamp,
                    component=name,
                    base="1" * 40,
                    modules={"core": "def process():\n    validate()\n"},
                    blocked=[],
                )
                for name in self.profile["components"]
            },
        )

        def send():
            return change.delegate(
                self.api,
                self.cfg,
                self.draft,
                self.chat,
                self.project,
                self.run,
                self.args,
                catalog,
            )

        self.assertEqual(send()["replyLanguage"], "English")
        self.assertTrue(send()["reused"])
        row = self.rows[0]
        request = change.validate(self.cfg, self.draft, self.msg, row)
        self.assertEqual(request["target"], "core:2")
        self.assertEqual(request["base"], "1" * 40)
        self.assertNotRegex(row["description"], "[а-яА-Я]")
        self.assertEqual(len(self.rows), 1)
        self.rows.clear()
        for bad in ["../../../core:2", "core:0", "core:1", "core:2-50", "other:2"]:
            self.args["target"] = bad
            with self.assertRaises(ValueError):
                send()
        del self.args["target"]
        with self.assertRaises(ValueError):
            send()
        self.assertFalse(self.rows)

    def test_offline_draft_is_never_implied_by_a_reference(self):
        self.assertTrue(
            change.scope.offline_request("Fix the defect offline. Open a draft PR after DCO.")
        )
        for body in [
            "Fix it offline. Do not open a draft PR.",
            "Fix it offline. Open a draft PR after DCO. Don't publish anything.",
            "Fix it offline. The previous draft PR is related.",
            "Fix it offline. Open a draft PR after DCO?",
            "Fix it online. Open a draft PR after DCO.",
            "Исправь офлайн. Не открывай черновой PR.",
            "Исправь офлайн. После DCO открой черновой PR. Не публикуй PR.",
        ]:
            self.assertFalse(change.scope.offline_request(body), body)

    def test_idempotent_old_description(self):
        row = change.ticket(self.cfg, self.draft, self.msg, self.args)
        self.assertNotIn("Chat replies", row["description"])
        self.assertNotIn("Proposed offline change", row["description"])
