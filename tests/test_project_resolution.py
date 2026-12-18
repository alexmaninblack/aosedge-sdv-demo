# SPDX-FileCopyrightText: 2026 EPAM Systems, Inc.
# SPDX-License-Identifier: MIT
"""An engineering experiment is not an NFR2 decision."""

import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/engineering"))
import project_resolution as r
import project_guard_trial as trial

sys.path.pop(0)


class Diagnostic(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()

    def test_strict_bound_and_complete_order(self):
        rows = [dict(arm=trial.sequence(i), gapNs=100) for i in range(40)]
        self.assertEqual([row["arm"] for row in rows[:4]], ["control", "guard", "guard", "control"])
        self.assertFalse(trial.calculate(rows)["supportsProposal"])
        for row in rows:
            if row["arm"] == "guard":
                row["gapNs"] -= 1
        self.assertTrue(trial.calculate(rows)["supportsProposal"])
        self.assertNotIn("status", trial.calculate(rows))
        with self.assertRaises(ValueError):
            trial.calculate(rows[:-1])
        rows.reverse()
        rows[0], rows[1] = rows[1], rows[0]
        with self.assertRaises(ValueError):
            trial.calculate(rows)

    def test_reserved_run_survives_lost_launch_response(self):
        host = Mock()
        with (
            patch.object(r.subprocess, "run"),
            patch.object(r.subprocess, "Popen", side_effect=OSError) as start,
        ):
            with self.assertRaises(OSError):
                r.launch(host, self.home, {})
            with self.assertRaises(OSError):
                r.launch(host, self.home, {})
            start.assert_called_once()
            (self.home / "started").write_text("123")
            with patch.object(r.os, "kill") as exists:
                self.assertFalse(r.launch(host, self.home, {}))
                exists.assert_called_with(123, 0)
            with self.assertRaises(ValueError):
                r.launch(host, self.home, {"changed": True})
            (self.home / "outcome.json").write_text('{"failure":"ValueError"}')
            with self.assertRaises(ValueError):
                r.launch(host, self.home, {})
            start.assert_called_once()

    def test_isolated_loader_precheck_cannot_start_the_job(self):
        release = self.home / "release/scripts/engineering"
        release.mkdir(parents=True)
        (release / "isolated_dependency.py").write_text("value=42\n")
        script = self.home / "trial.py"
        script.write_text(
            "import sys,isolated_dependency\nfrom pathlib import Path\n"
            "assert isolated_dependency.value == 42 and sys.flags.isolated\n"
            "if __name__ == '__main__': (Path(sys.argv[1])/'ran').touch()\n"
        )
        with patch.object(trial, "__file__", str(script)):
            r.subprocess.run(r.isolated_command(self.home, inspect_only=True), check=True)
            self.assertFalse((self.home / "ran").exists())
            r.subprocess.run(r.isolated_command(self.home), check=True)
            self.assertTrue((self.home / "ran").is_file())

    def test_guard_copy_is_exact_and_rejects_drift(self):
        src = self.home / "src"
        entry = src / trial.ENTRY
        entry.parent.mkdir(parents=True)
        text = "if not self.pending or state!='AVAILABLE':return False\n" + trial.OLD
        entry.write_text(text)
        files = trial.prepare(self.home, src)
        self.assertEqual(entry.read_text(), text)
        self.assertNotEqual(files["guard"], files["control"])
        (self.home / "guard" / trial.ENTRY).write_text(text)
        with self.assertRaises(ValueError):
            trial.prepare(self.home, src)

    def test_new_consent_or_text_never_grants_a_trial(self):
        (self.home / "enrollment.json").write_text("{}")
        for route in ("escalate", "return_to_project"):
            with self.assertRaises(ValueError):
                r.manifest(
                    {},
                    self.home,
                    self.home,
                    dict(route=route, answers=dict(assessment="technical_gap")),
                    {},
                )

    def test_audit_raw_observations_and_reject_tampering(self):
        job = dict(parity="a" * 64, workload="b" * 64)
        (self.home / "trial.json").write_text(json.dumps(job))
        rows = []
        for i in range(40):
            raw = json.dumps(
                dict(
                    job,
                    clock="monotonic_ns",
                    resolutionNs=1,
                    warmupNs=30000000000,
                    elapsedNs=120000000000,
                    latenciesNs=[100] * 1000,
                )
            ).encode()
            row = trial.observation(job, i, raw, 151000000000)
            (self.home / f"sample-{i:02}.json").write_bytes(raw)
            (self.home / f"metric-{i:02}.json").write_text(json.dumps(row))
            rows.append(row)
        outcome = dict(rows=rows, result=trial.calculate(rows))
        (self.home / "outcome.json").write_text(json.dumps(outcome))
        self.assertEqual(trial.audit(self.home, job), outcome)
        (self.home / "sample-23.json").write_bytes(raw + b" ")
        with self.assertRaises(ValueError):
            trial.audit(self.home, job)

    def test_missing_coordinator_decision_never_runs(self):
        with patch.object(r, "coordinate", return_value=None), patch.object(r, "launch") as launch:
            self.assertEqual(
                r.advance(None, None, {}, {}, self.home, {"proof": {}}),
                "await_performance_coordinator",
            )
            launch.assert_not_called()

    def test_only_complete_and_supported_evidence_reaches_a_proposal(self):
        for upper, reviewer, expected in (
            (-1, "repair", True),
            (-1, "unverified", False),
            (0, "repair", False),
        ):
            with self.subTest(upper=upper, reviewer=reviewer):
                folder = self.home / (str(upper) + reviewer)
                target = r.perf.home_for(folder) / "resolution"
                (target / "analysis").mkdir(parents=True)
                (target / "enrollment.json").write_text("{}")
                (target / "plan.json").write_text("{}")
                data = dict(
                    rows=[], result=dict(upperNs=upper, meanNs=upper, supportsProposal=upper < 0)
                )
                (target / "analysis/qa-result.json").write_text(json.dumps(dict(summary=data)))
                decision = dict(
                    identifier="SDV-11",
                    comment="abc",
                    answers=dict(recommendation="Check the stop rule."),
                )
                record = dict(
                    route="escalate",
                    identifier="SDV-12",
                    comment="def",
                    answers=dict(recommendation="Keep NFR2 open."),
                )
                host = Mock()
                host.write.side_effect = lambda file, data: file.write_text(json.dumps(data))
                approvals = [
                    dict(decision=vote, identifier=f"SDV-{i + 1}", comment="test")
                    for i, vote in enumerate(("investigate", "investigate", "repair", reviewer))
                ]
                with (
                    patch.object(r, "coordinate", return_value=decision),
                    patch.object(r, "manifest", return_value={}),
                    patch.object(r, "assignment", side_effect=approvals) as assign,
                    patch.object(r, "ready"),
                    patch.object(r, "launch", return_value=True) as launch,
                    patch.object(trial, "audit", return_value=data),
                    patch.object(r, "disposition", return_value=record) as final,
                    patch.object(r, "report", return_value=dict(report="read")) as report,
                ):
                    for _ in range(2):
                        self.assertEqual(
                            r.advance(
                                host, None, {}, {}, folder, dict(proof=dict(signed="a" * 40))
                            ),
                            r.perf.DONE,
                        )
                    self.assertEqual(
                        [x.args[-2] for x in assign.call_args_list],
                        ["engineer", "qa", "qa", "reviewer"],
                    )
                    launch.assert_called_once()
                    final.assert_called_once()
                    report.assert_called_once()
                    outcome = json.loads((target / "complete.json").read_bytes())["result"]
                    self.assertEqual(outcome["supportsProposal"], expected)
                    self.assertNotIn("status", outcome)

    def test_return_needs_its_own_receipt_for_the_exact_disposition(self):
        target = r.perf.home_for(self.home) / "resolution"
        (target / "handoff").mkdir(parents=True)
        record = dict(disposition=dict(route="return_to_project", run="first"))
        (target / "complete.json").write_text(json.dumps(record))
        self.assertFalse(r.perf.settled(self.home))
        receipt = target / "handoff/received.json"
        data = dict(
            source=r.wf.fingerprint(record), findings=dict(lead=dict(decision="investigate"))
        )
        receipt.write_text(json.dumps(data))
        self.assertFalse(r.perf.settled(self.home))
        (receipt.parent / "reconciled.json").write_text(
            json.dumps(dict(source=r.wf.fingerprint(data)))
        )
        self.assertTrue(r.perf.settled(self.home))
        record["disposition"]["run"] = "second"
        (target / "complete.json").write_text(json.dumps(record))
        self.assertFalse(r.perf.settled(self.home))
