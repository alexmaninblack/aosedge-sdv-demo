# SPDX-FileCopyrightText: 2026 EPAM Systems, Inc.
# SPDX-License-Identifier: MIT
"""Use synthetic decisions only. No Paperclip company, product code or credentials."""

import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/engineering"))
import verify_roles as audit  # noqa: E402


def job(actor, role):
    return dict(
        agent=actor,
        role=role,
        run=str(uuid4()),
        task=str(uuid4()),
        comment="ref",
        identifier="P-1",
        decision="pass",
    )


def run_log(commit, count):
    log = f"Ran {count} tests in 0.1s\n\nOK\n"
    return dict(
        log=log,
        tests=count,
        passed=True,
        revision=commit,
        sha256=hashlib.sha256(log.encode()).hexdigest(),
    )


class RoleAuditTests(unittest.TestCase):
    def test_lead_can_arbitrate_only_as_a_distinct_assignment(self):
        seen = set()
        scope, arbitration = job("pm", "lead"), job("pm", "lead")
        audit.assignment(scope, "pm", seen, "lead")
        audit.assignment(arbitration, "pm", seen, "lead")
        with self.assertRaisesRegex(ValueError, "Reused assignment"):
            audit.assignment(dict(arbitration, task=str(uuid4())), "pm", seen, "lead")

    def test_declared_role_cannot_hide_implementer_identity(self):
        for role in ("qa", "reviewer"):
            with self.subTest(role=role), self.assertRaisesRegex(ValueError, "author"):
                audit.assignment(job("engineer", role), role, set(), role)

    def test_unresolved_verdict_cannot_pass(self):
        with self.assertRaisesRegex(ValueError, "role pass"):
            audit.assignment(dict(job("qa", "qa"), decision="revise"), "qa", set(), "qa")

    def test_qa_must_recheck_the_candidate(self):
        base, head = "1" * 40, "2" * 40
        tests = dict(
            base=run_log(base, 4),
            candidate=run_log(head, 6),
            qa=run_log(head, 6),
            regression=dict(passed=True),
        )
        audit.results(tests, base, head)
        for change in (
            dict(revision=base),
            dict(tests=8),
            dict(sha256="0" * 64),
            dict(passed=False),
            run_log(head, 5),
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                audit.results(dict(tests, qa=dict(tests["qa"], **change)), base, head)

    def test_owner_right_is_bound_to_one_tree_and_parent(self):
        decision = dict(kind="sign", answer="accepted", target=dict(issueId="one"), owner="board")
        proof = dict(
            decision=decision, owner="board", tree="tree", rightToSubmit=True, authorizeSignoff=True
        )
        signed = dict(kind="sign", answer="accepted", task="one", tree="tree", proof=proof)
        audit.authority(decision, signed, "one", "board", "tree")
        for parent, owner, tree in (
            ("other", "board", "tree"),
            ("one", "lead", "tree"),
            ("one", "board", "new"),
        ):
            with self.assertRaisesRegex(ValueError, "owner authority"):
                audit.authority(decision, signed, parent, owner, tree)
        with self.assertRaisesRegex(ValueError, "owner authority"):
            audit.authority(
                decision,
                dict(signed, proof=dict(proof, authorizeSignoff=False)),
                "one",
                "board",
                "tree",
            )

    def test_advisory_output_must_match_the_recorded_thread(self):
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name).resolve()
            binding = dict(
                role="design", stages=["example"], input="original", model="test", effort="high"
            )
            receipt = dict(
                binding, output=hashlib.sha256(b"PASS").hexdigest(), session=str(uuid4())
            )
            events = [
                dict(type="thread.started", thread_id=receipt["session"]),
                dict(item=dict(text="PASS")),
                dict(type="turn.completed"),
            ]
            for file, value in (
                ("binding", binding),
                ("receipt", receipt),
                ("launch", dict(state="started")),
            ):
                (folder / (file + ".json")).write_text(json.dumps(value))
            (folder / "events.jsonl").write_text("\n".join(map(json.dumps, events)))
            (folder / "advice.md").write_text("PASS")
            seen = set()
            self.assertEqual(audit.advice(folder, receipt, seen), "PASS")
            with self.assertRaisesRegex(ValueError, "Reused assignment"):
                audit.advice(folder, receipt, seen)
            (folder / "advice.md").write_text("RETURN")
            with self.assertRaisesRegex(ValueError, "specialist response"):
                audit.advice(folder, receipt, set())
