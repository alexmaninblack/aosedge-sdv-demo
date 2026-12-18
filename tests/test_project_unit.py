# SPDX-FileCopyrightText: 2026 EPAM Systems, Inc.
# SPDX-License-Identifier: MIT
"""Exercise automatic Unit decisions without a device, live issue or agent."""

import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/engineering"))
import project_correction as fix
import project_method as method
import project_rework as rw
import project_unit as unit
import project_workflow as wf
import vision_execution as ec

sys.path.pop(0)


class Repair(unittest.TestCase):
    def setUp(self):
        self.prefix = "changes/vp-21/candidate/"
        self.files = {
            "apps/a/main.py": "def f(a):\n    return a-1\n",
            "tests/test_a.py": "class Test:\n    def test_a(self):\n        self.assertTrue(True)\n",
            "docs/topic.md": "Old wording\n",
        }
        self.rows = [
            dict(
                id=f"R-{index:02}",
                severity="Major",
                location=self.prefix + n + " > symbol",
                finding="AC1.2.3 is incomplete",
                required_action="Correct the reviewed line",
                status="Open",
            )
            for index, n in enumerate(self.files, 1)
        ]
        self.edits = [
            dict(
                path=file,
                old=old,
                new=old.replace("a-1", "a+1")
                .replace("Old", "New")
                .replace(
                    "self.assertTrue(True)",
                    "self.assertTrue(True)\n    def test_b(self):\n        self.assertEqual(1,1)",
                ),
            )
            for file, old in self.files.items()
        ]

    def classify(self, rows):
        return fix.classify(
            {"findings": rows},
            {"identifier": "VP-21"},
            "abc",
            "unit",
            self.files,
            "\n".join(self.prefix + n for n in self.files),
            ["AC1.2.3"],
        )

    def test_three_distinct_targets(self):
        self.assertEqual(self.classify(self.rows)["repair"], self.rows)
        result, extra = rw.amended(self.files, json.dumps(self.edits))
        self.assertEqual(extra, 1)
        self.assertEqual(result, {r["path"]: r["new"] for r in self.edits})
        self.assertNotEqual(rw.content_id(result), rw.content_id(self.files))

    @unittest.skipUnless(
        sys.platform == "darwin" and Path("/usr/bin/sandbox-exec").is_file(),
        "Requires the macOS delivery sandbox",
    )
    def test_fresh_preview_and_qa_on_a_real_three_file_repair(self):
        task = {"identifier": "VP-21"}
        app = "apps/assessment/module.py"
        test = "tests/test_a.py"
        doc = "docs/note.md"
        files = {
            app: "def f(a):\n    return a-1\n",
            doc: "Wrong direction.\n",
            test: "import unittest\nfrom module import f\nclass Test(unittest.TestCase):\n    def test_zero(self): self.assertEqual(f(0),1)\n",
        }
        rows = [
            dict(path=app, old="a-1", new="a+1"),
            dict(path=doc, old="Wrong direction.", new="Return the successor."),
            dict(
                path=test,
                old="f(0),1)",
                new="f(0),1)\n    def test_one(self): self.assertEqual(f(1),2)",
            ),
        ]
        changes, extra = rw.amended(files, json.dumps(rows))
        with tempfile.TemporaryDirectory() as root:
            path = Path(root).resolve()
            export = path / "source"
            for name, text in files.items():
                (export / name).parent.mkdir(parents=True, exist_ok=True)
                (export / name).write_text(text)
            command = method.command(dict(python=sys.executable), task, [test], "named-modules")

            def preview():
                return rw.isolated(export, task, command, changes, 1 + extra, path / "scratch")

            first, qa = preview(), preview()
            for r in (first, qa):
                self.assertTrue(r["passed"], r["log"])
                self.assertEqual(rw.count(r["log"]), 2)
                self.assertEqual(r["test"], rw.content_id(changes))
            self.assertEqual(first["tree"], qa["tree"])
            self.assertEqual(first["command"], qa["command"])
            self.assertTrue(all((export / n).read_text() == v for n, v in files.items()))
            self.assertFalse(list((path / "scratch").iterdir()))

    def test_mixed_evidence_and_code(self):
        evidence = dict(
            self.rows[0],
            id="R-04",
            severity="Minor",
            location="aidlc/spaces/default/intents/abc/construction/unit/code-generation/code-summary.md > Verification",
            required_action="Provide verification results",
        )
        groups = self.classify(self.rows + [evidence])
        self.assertEqual(groups["repair"], self.rows)
        self.assertEqual(groups["evidence"], [evidence])
        self.assertFalse(groups["conflict"])

    def test_conflicts_and_closed_items(self):
        for part in (
            dict(location="../root"),
            dict(required_action="Replace the approved command"),
            dict(severity="Critical"),
            dict(finding="AC1.3.4"),
            dict(status="Deferred"),
            dict(required_action="Change the requirements"),
        ):
            item = dict(self.rows[0], **part)
            self.assertEqual(self.classify([item])["conflict"], [item])
        self.assertFalse(any(self.classify([dict(self.rows[0], status="Closed")]).values()))
        with self.assertRaises(ValueError):
            self.classify(self.rows * 2)

    def test_out_of_scope_or_weaker_repair(self):
        for index, changes in (
            (0, dict(path="../x")),
            (0, dict(new="import os\n")),
            (0, dict(new="def f(a,b): return b")),
            (0, dict(new="def f(a): return open(a)")),
            (0, dict(old="missing")),
            (1, dict(new=self.edits[1]["old"].replace("assertTrue", "assertFalse"))),
        ):
            edits = list(self.edits)
            edits[index] = dict(edits[index], **changes)
            with self.assertRaises(ValueError):
                fix.edits(self.files, json.dumps(edits))
        with self.assertRaises(ValueError):
            fix.edits(self.files, json.dumps(self.edits[:1]))

    def test_distinct_work_items_per_proof_and_role(self):
        brief = dict(mode="evidence", proof=dict(id="aaaaaaaa-01"), findings=self.rows)
        names = {ec.review_job(brief, r) for r in rw.ROLES}
        self.assertEqual(len(names), 3)
        brief["proof"]["id"] = "bbbbbbbb-01"
        self.assertNotIn(ec.review_job(brief, "qa"), names)
        self.assertEqual(ec.review_job({}, "qa"), ec.RETURN_JOBS["qa"])


class VerifyUnit(unittest.TestCase):
    def setUp(self):
        self.proof = dict(
            unit="camera",
            id="new",
            command_sha256="hash",
            fingerprint="same",
            command_label="exact",
        )
        self.status = dict(
            unit="camera",
            kind="unit",
            enabled=True,
            ready=True,
            verified=True,
            command_authorized=True,
            approved=False,
            verification_command="exact",
            verification=self.proof,
            fingerprint="same",
            human_required=False,
            errors=[],
        )
        self.info = dict(proof=self.proof, events=0, history=wf.fingerprint([]), unit="camera")
        self.gate = {
            "Event": "GATE_APPROVED",
            "Unit": "camera",
            "Gate Scope": "unit-end",
            "Stage": wf.CODE,
            "Verification Id": "new",
            "Fingerprint": "same",
            "Verification Command SHA-256": "hash",
            "Autonomous": "true",
        }

    def test_missing_policy_or_stale_check_blocks_approval(self):
        self.assertTrue(unit.eligible(self.status, self.proof))
        for key in self.status:
            self.assertFalse(
                unit.eligible({k: v for k, v in self.status.items() if k != key}, self.proof), key
            )
        for override in (
            dict(kind="skeleton"),
            dict(human_required=True),
            dict(approved=True),
            dict(ready=False),
            dict(verification=dict(self.proof, id="old")),
            dict(review_not_finished=True),
            dict(check_not_passed=True),
            dict(rereview="needed"),
            dict(errors=["stale"]),
            dict(rechecked={"verdict": "NOT-READY"}),
            dict(earlier_reply="no"),
        ):
            self.assertFalse(unit.eligible(dict(self.status, **override), self.proof))

    def test_exact_native_receipt_recovery(self):
        self.assertEqual(unit.receipt([self.gate], self.info), self.gate)
        for delta in [
            {"User Input": "Approve"},
            {"Message Id": "owner"},
            {"Verification Id": "old"},
            {"Verification Command SHA-256": "other"},
            {"Autonomous": "false"},
            {"Unit": "other"},
            {"Gate Scope": "stage"},
            {"Check": "not passed"},
            {"Fingerprint": "changed"},
        ]:
            with self.assertRaises(ValueError):
                unit.receipt([{**self.gate, **delta}], self.info)
        with self.assertRaises(ValueError):
            unit.receipt([self.gate, self.gate], self.info)

    def test_unchanged_export_binds_files_beyond_the_ten_shown(self):
        prefix = "changes/vp-21/candidate/"
        base = {f"lib/{i:02}.py": rw.digest(str(i).encode()) for i in range(12)}
        names = sorted(base)
        current = dict(base, delta="new")
        fingerprint = rw.digest(
            "\n".join("\0" + prefix + n + "\t100644 " + base[n] for n in names).encode()
        )
        event = dict(
            Event="CHANGE_ACCEPTED",
            Stage=wf.CODE,
            Checkpoint="review-receipt",
            Recorded="(outside the units)",
            Current="sha256:" + fingerprint,
            Changed=", ".join(prefix + n for n in names[:10]),
        )

        def verify(row=event, files=current, claims=None):
            return unit.reconcile_export(
                row, prefix, files, {"delta"} if claims is None else claims, base
            )

        self.assertEqual(verify()["names"], names)
        for item in (
            dict(event, Changed="other"),
            dict(event, Current="stale"),
            dict(event, Unit="camera"),
            dict(event, Recorded="(stage start unavailable)"),
        ):
            with self.assertRaises(ValueError):
                verify(row=item)
        with self.assertRaises(ValueError):
            verify(files={**current, names[-1]: "tampered"})
        with self.assertRaises(ValueError):
            verify(claims={"delta", names[-1]})

    def test_build_failure_is_a_separate_unanswered_decision(self):
        state = dict(question="why", packet=dict(kind="question", questionText="How to proceed?"))
        row = {
            "Stage": wf.BUILD,
            "Question Id": "why",
            "Question Type": "stage-question",
            "Options": "Accept failure,Abort",
        }
        note = dict(names=["a", "b"], reviewed=["edit", "test"])
        view = unit.build_decision(state, row, "/test", note)
        self.assertEqual([o["description"] for o in view["choices"]], ["Accept failure", "Abort"])
        self.assertIn("2 files outside", view["correctionReport"])
        self.assertNotIn("choices", state)
        self.assertIs(unit.build_decision(state, dict(row, Options="Other"), "/test", note), state)

    def test_existing_owner_reply_and_other_pending_questions_win(self):
        board = Mock()
        task = dict(id="x")
        with tempfile.TemporaryDirectory() as tmp, patch.object(wf, "validate_card"):
            for status in ("accepted", "rejected", "answered", "cancelled", "expired"):
                board.call.return_value = [dict(id="x", status=status)]
                with self.assertRaises(ValueError):
                    unit.guard(board, task, Path(tmp), dict(interaction="x", card={}), True)
            board.call.return_value = [
                dict(id="x", status="pending"),
                dict(id="z", status="pending"),
            ]
            with self.assertRaises(ValueError):
                unit.guard(board, task, Path(tmp), dict(interaction="x", card={}), True)
            self.assertTrue(all(len(c.args) == 1 for c in board.call.call_args_list))

    def test_evidence_has_no_execution_path(self):
        proof = dict(self.proof, stderr_tail="Ran 2 tests in 0.1s\n\nOK\n", stderr_sha256="digest")
        info = dict(tree="tree", tests=2, proof=proof)
        with (
            patch.object(rw, "proof", return_value=proof),
            patch.object(fix.candidate, "work"),
            patch.object(fix.candidate, "manifest"),
            patch.object(wf, "fingerprint", return_value="tree"),
            patch.object(rw, "isolated") as run,
        ):
            self.assertTrue(fix.evidence_result(info, None, {}, "exact")["passed"])
            with self.assertRaises(ValueError):
                fix.evidence_result(dict(info, tree="other"), None, {}, "exact")
            run.assert_not_called()
