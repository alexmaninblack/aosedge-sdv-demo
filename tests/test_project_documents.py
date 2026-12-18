# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Offline review navigation, revision replacement and recovery tests."""

from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

from test_project_stages import uid, write
import test_project_stages as fixtures

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/engineering"))
import project_documents as docs
import project_stages as stages
import vision_delivery as vd

sys.path.pop(0)


class ReviewDocuments(unittest.TestCase):
    def setUp(self):
        self.board = Mock()
        self.task = dict(id=uid(), identifier="CAR-21", companyId=uid())
        self.board.call.return_value = dict(
            key="domain-design", latestRevisionId=uid(), body="Design"
        )

    def render(self, body):
        return docs.render(
            self.board, self.task, docs.PLAN, body, "change", included=(docs.PLAN_FILE,)
        )

    def test_inline_uses_evidence_without_chat(self):
        source = "## Boundaries\nSee `../domain-design/components.md`.\n\n## Stories\nUS1.1"
        packet = dict(
            intent="change", proposal="See [plan](missing.md)", artifacts={docs.PLAN_FILE: source}
        )
        view = self.render(docs.full_plan(packet))
        self.assertIn("[Domain Design](/CAR/issues/CAR-21#document-domain-design)", view)
        self.assertTrue(view.endswith(source))
        self.assertNotIn("missing.md", view)
        self.assertEqual(packet["artifacts"][docs.PLAN_FILE], source)
        packet["artifacts"].clear()
        self.assertRaises(ValueError, docs.full_plan, packet)

    def test_native_answer_fields_preserve_content_and_code_examples(self):
        answer = 'Write {"state": "AVAILABLE", "reason": "PUBLICATION_RECOVERED"} once.'
        example = "`[Answer]: example`\n\n```md\n[Answer]: [example](missing.md)\n```"
        body = f"[Answer]: {answer}\n  [Answer]:\nContinuation\n[Answer]:\tB\n\n{example}"
        view = self.render(body)
        self.assertEqual(
            view, f"**Answer** — {answer}\n  **Answer**\nContinuation\n**Answer** — B\n\n{example}"
        )
        self.assertEqual(self.render(view), view)
        self.board.call.assert_not_called()

    def test_answer_links_still_resolve_to_verified_documents(self):
        view = self.render("[Answer]: [Design](../domain-design/components.md)")
        self.assertEqual(view, "**Answer** — [Design](/CAR/issues/CAR-21#document-domain-design)")
        self.board.call.assert_called_once_with(
            "/api/issues/" + self.task["id"] + "/documents/domain-design"
        )

    def test_answer_marker_does_not_hide_untrusted_links(self):
        for body in (
            "[Answer]: https://example.com",
            "[Answer]:\nfile:///private/example",
            "[Answer]: Read [this](unknown.md)",
            "[Answer]: ![image](art.png)",
            "[Answer]: Yes\n[ref]: missing.md",
            "[Answer 2]: missing.md",
            "[Answer]: [Other](/CAR/issues/CAR-22#document-domain-design)",
        ):
            with self.subTest(body=body), self.assertRaises(ValueError):
                self.render(body)
        self.board.call.assert_not_called()

    def test_relative_and_workspace_links_check_one_target(self):
        example = "`[example](missing.md)`\n\n```md\n[x](bad.md)\n```"
        text = (
            "[Design](../domain-design/components.md)\n"
            "[Decision](aidlc/spaces/default/intents/change/inception/domain-design/decisions.md)\n"
            "[Plan](./units-generation-questions.md)\n" + example
        )
        view = self.render(text)
        self.assertEqual(view.count("](/CAR/issues/CAR-21#document-domain-design)"), 2)
        self.assertIn("Plan (included in this document)", view)
        self.assertTrue(view.endswith(example))
        self.board.call.assert_called_once_with(
            "/api/issues/" + self.task["id"] + "/documents/domain-design"
        )

    def test_fail_closed_before_publishing(self):
        for link in (
            "../../secrets",
            "unknown.md",
            "../domain-design/missing.md",
            "../domain-design/components.md#missing",
            "aidlc/spaces/default/intents/other/inception/domain-design/components.md",
            "file:///tmp/owner",
            "https://example.com",
            "//other",
            "/ZZ/issues/CAR-21#document-domain-design",
            "/CAR/issues/CAR-22#document-domain-design",
            "/CAR/issues/CAR-21#document-units-generation-plan",
        ):
            with self.subTest(link=link):
                self.assertRaises(ValueError, self.render, "[Read](" + link + ")")
        for text in ("![image](local.png)", "[ref]: missing.md", "<a href='local'>", "a" * 95000):
            self.assertRaises(ValueError, self.render, text)
        self.board.call.assert_not_called()
        for change in (dict(key="wrong"), dict(body=""), dict(latestRevisionId=None)):
            with patch.dict(self.board.call.return_value, change):
                self.assertRaises(
                    ValueError, self.render, "[Design](../domain-design/components.md)"
                )

    def test_comment_must_belong_to_destination(self):
        token = uid()
        target = dict(id=uid(), companyId=self.task["companyId"], identifier="CAR-22")
        comment = dict(id=token, issueId=target["id"])
        self.board.call.side_effect = [target, comment, target, dict(comment, issueId=uid())]
        text = "[Review](/CAR/issues/CAR-22#comment-" + token + ")"
        self.assertEqual(self.render(text), text)
        self.assertRaises(ValueError, self.render, text)


class ReplaceReview(unittest.TestCase):
    def setUp(self):
        fixtures.StageHandoff.setUp(self)
        self.host.vd = vd
        self.host.report = self.report
        self.board.call.side_effect = self.api
        self.packet = dict(
            intent=self.scope.name,
            proposal="See [plan](aidlc/invalid.md)",
            artifacts={docs.PLAN_FILE: "## Boundaries\n\nU1\n\n## Tests\n\nUS1.1"},
        )
        self.state = dict(stage="units-generation", question="plan-demo", packet=self.packet)
        self.doc = dict(key=docs.PLAN, id=uid(), latestRevisionId=uid(), body="Summary")
        target = dict(
            issueId=self.folder.name,
            type="issue_document",
            key=docs.PLAN,
            documentId=self.doc["id"],
            revisionId=self.doc["latestRevisionId"],
        )
        self.old = dict(
            self.answer,
            id=uid(),
            status="pending",
            payload=dict(target=target),
            idempotencyKey=stages.event_key(self.folder.name, self.state["question"]),
        )
        self.saved = dict(
            kind="plan",
            question=self.state["question"],
            interaction=self.old["id"],
            fromInteraction=self.answer["id"],
            target=target,
            packet=stages.change.fingerprint(self.packet),
            document=dict(digest=stages.digest(b"Summary")),
        )
        write(self.run / "owner.json", dict(interaction=self.answer["id"], target=self.target))
        write(self.run / "next/packet.json", self.packet)
        for directory in (self.run / "next", self.folder):
            write(directory / "checkpoint.json", self.saved)
        (self.scope.parent / "active-intent").write_text(self.scope.name)
        self.rows = [self.answer, self.old]
        self.writes = []
        self.interrupt = None
        for name in ("request", "outcome"):
            override = patch.object(stages, name, return_value=self.state)
            override.start()
            self.addCleanup(override.stop)

    def api(self, path, method="GET", payload=None):
        if method != "GET":
            self.writes.append(method)
        if path.endswith("/interactions"):
            if method == "POST":
                self.rows.append(
                    dict(
                        payload,
                        id=uid(),
                        companyId=self.cfg["company"],
                        issueId=self.folder.name,
                        status="pending",
                        effectiveResolverPolicy="human_only",
                    )
                )
                if self.interrupt == "POST":
                    raise TimeoutError
            return list(self.rows)
        self.assertTrue(path.endswith("/documents/" + docs.PLAN))
        if method == "PUT":
            self.assertEqual(self.doc["latestRevisionId"], payload["baseRevisionId"])
            self.doc.update(latestRevisionId=uid(), body=payload["body"])
            prior = self.old["payload"]["target"]
            # Paperclip replaces the displayed target, retaining staleTarget in the outcome.
            self.old.update(
                status="expired",
                result=dict(outcome="stale_target", staleTarget=prior),
                payload=dict(target=dict(prior, revisionId=self.doc["latestRevisionId"])),
            )
            if self.interrupt == "PUT":
                raise TimeoutError
        return self.doc

    def report(self, board, path, key, title, body, folder):
        self.assertEqual(self.doc["body"], body)
        write(
            folder / "document.json",
            dict(
                document=self.doc["id"],
                revision=self.doc["latestRevisionId"],
                digest=stages.digest(body.encode()),
            ),
        )
        return self.doc

    def refresh(self):
        return stages.refresh_plan(
            self.host, self.board, self.task, self.folder, self.scope, self.saved["interaction"]
        )

    def test_refresh_and_recover_pending(self):
        self.assertEqual(self.refresh(), "owner_review")
        self.assertEqual(self.refresh(), "owner_review")
        self.assertEqual(self.writes, ["PUT", "POST"])
        self.assertIn("## Tests", self.doc["body"])
        (pending,) = [i for i in self.rows if i["status"] == "pending"]
        cp = stages.read(self.folder / "checkpoint.json")
        self.assertEqual(cp["interaction"], pending["id"])
        self.assertEqual(cp["packet"], self.saved["packet"])
        self.assertEqual(cp["target"]["revisionId"], self.doc["latestRevisionId"])
        self.assertEqual(stages.read(self.run / "next/checkpoint.json"), self.saved)
        args = (self.board, self.cfg, "/api/issues/" + self.folder.name, cp, cp["document"])
        self.assertRaises(ValueError, stages.resolve, *args)
        pending.update(
            status="accepted",
            result=dict(outcome="accepted"),
            resolvedByUserId=self.board.user,
            resolvedAt="later",
        )
        self.assertEqual(stages.resolve(*args)["label"], "Approve plan")
        with patch.dict(self.old, status="accepted"):
            self.assertRaises(ValueError, stages.resolve, *args)
        self.rows.append(dict(pending, id=uid()))
        self.assertRaises(ValueError, stages.resolve, *args)

    def test_document_response_lost(self):
        self.interrupt = "PUT"
        self.assertRaises(TimeoutError, self.refresh)
        self.test_refresh_and_recover_pending()

    def test_inbox_response_lost(self):
        self.interrupt = "POST"
        self.assertRaises(TimeoutError, self.refresh)
        self.test_refresh_and_recover_pending()

    def test_never_replace_an_answer_or_drift(self):
        with patch.dict(self.old, status="accepted"):
            self.assertRaises(ValueError, self.refresh)
        with patch.dict(self.doc, body="Different"):
            self.assertRaises(ValueError, self.refresh)
        with patch.dict(self.packet, proposal="Another proposal"):
            self.assertRaises(ValueError, self.refresh)
        self.assertEqual(self.writes, [])
