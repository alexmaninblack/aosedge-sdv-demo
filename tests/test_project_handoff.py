# SPDX-FileCopyrightText: 2026 EPAM Systems, Inc.
# SPDX-License-Identifier: MIT
"""Offline coverage for the native-to-delegated boundary."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/engineering"))

import project_change as change
import project_delegated as delegated
import project_handoff as handoff
import project_scope
import project_transfer as transfer
import project_roles as roles
from vision_execution import digest

FILES = ["apps/assessment/vision_assessment/status.py", "tests/test_status.py", "docs/status.md"]
MESSAGE = (
    "Add an offline helper in "
    + ", ".join(FILES)
    + " for UC-01 RQ-01 TC-01. "
    + project_scope.ROUTES[1]
    + " Open one draft PR after DCO. Reply in English."
)
REQUEST = dict(
    text=MESSAGE,
    brief=dict(acceptance="Use " + " and ".join(FILES)),
    related=dict(
        component="Assessment", useCases=["UC-01"], requirements=["RQ-01"], testCases=["TC-01"]
    ),
)
PINS = dict(
    entry="apps/assessment/vision_assessment/__main__.py",
    existing=[],
    main="1" * 40,
    files={},
    openWork=[],
)
HEADER = "# SPDX-FileCopyrightText: 2026 maninblack\n# SPDX-License-Identifier: Apache-2.0\n"
ADDITION = dict(
    before="",
    after=HEADER + "def helper():\n    return 3\n",
    test=HEADER + "import unittest\n",
    document="# Status\n\nRQ-01",
)


class Admission(unittest.TestCase):
    def test_isolated_worker_uses_release_modules(self):
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            release = folder / "release/scripts/engineering"
            release.mkdir(parents=True)
            source = Path(handoff.__file__)
            for path in source.parent.glob("*.py"):
                target = release if path.stem in ("vision_delivery", "vision_qa") else folder
                (target / path.name).write_bytes(path.read_bytes())
            # Stop on entry to the host before acquiring a lock or opening a connection.
            (folder / "host.py").write_text(
                "def installed():\n    import vision_delivery, vision_qa\n    raise SystemExit(0)\n"
            )
            subprocess.run(
                [sys.executable, "-IB", "-u", folder / source.name, folder, folder],
                check=True,
                timeout=15,
                cwd=folder,
            )

    def test_client_request_id_is_optional(self):
        key = "356eb8b8-7477-4a14-8675-dc2453114ef8"
        other = "e0b48ae9-0529-44f4-bcb9-2b7116e426f2"
        for value in (None, "chat:123", ""):
            self.assertEqual(delegated.request_key(dict(id=key, clientRequestId=value)), key)
        self.assertEqual(delegated.request_key(dict(id=key, clientRequestId=other)), other)

    def test_explicit_intake(self):
        scope = transfer.proposal(PINS, MESSAGE, REQUEST)
        self.assertEqual(scope["operation"], "add-module")
        self.assertEqual(scope["files"], FILES)
        self.assertNotIn("draftAuthorized", scope)
        self.assertNotIn("signer", scope)
        for text in (
            MESSAGE.replace("Open one draft PR after DCO.", ""),
            MESSAGE.replace(project_scope.ROUTES[1], ""),
            MESSAGE + "?",
            MESSAGE + " Do not publish.",
            MESSAGE + " " + project_scope.ROUTES[0],
        ):
            with self.assertRaises(ValueError):
                handoff.admission(text)

    def test_registered_source_and_open_work(self):
        for pins in (
            dict(PINS, existing=[FILES[0]]),
            dict(PINS, existing=[FILES[1].upper()]),
            dict(PINS, openWork=[dict(number=9, files=[FILES[2]])]),
        ):
            with self.assertRaises(ValueError):
                transfer.proposal(pins, MESSAGE, REQUEST)
        with self.assertRaises(ValueError):
            transfer.proposal(PINS, MESSAGE, dict(REQUEST, brief=dict(acceptance="Another module")))
        for text in (
            MESSAGE.replace("TC-01", "TC-02"),
            MESSAGE.replace("status.py", "../status.py"),
            MESSAGE + " and docs/other.md",
            MESSAGE.replace("test_status", "test_wrong"),
        ):
            with self.assertRaises(ValueError):
                transfer.proposal(PINS, text, REQUEST)

    def test_addition_never_replaces(self):
        scope = transfer.proposal(PINS, MESSAGE, REQUEST)
        self.assertTrue(delegated.restricted(scope, None, ADDITION)[0].startswith(HEADER))
        for source, delta in (
            ("", ADDITION),
            ("old", ADDITION),
            (None, dict(ADDITION, before="x")),
            (None, dict(ADDITION, after="x=1")),
        ):
            with self.assertRaises(ValueError):
                delegated.restricted(scope, source, delta)
        with self.assertRaises(ValueError):
            delegated.restricted(dict(scope, operation="replace"), "", ADDITION)

    def test_three_files_and_control(self):
        with tempfile.TemporaryDirectory() as name:
            repo = Path(name).resolve()
            for item in FILES:
                (repo / item).parent.mkdir(parents=True, exist_ok=True)
            scope = transfer.proposal(PINS, MESSAGE, REQUEST)
            red = Mock(
                returncode=1, stdout=b"test_status AssertionError FAILED (failures=1)", stderr=b""
            )
            green = Mock(returncode=0, stdout=b"5 tests\nOK\n", stderr=b"")
            with patch.object(delegated.candidate, "execute", side_effect=[red, green]):
                report = delegated.trial({}, repo, scope, ADDITION)
            self.assertTrue(report["passed"])
            self.assertEqual(set(report["files"]), set(FILES))
            for item in FILES[1:]:
                (repo / item).unlink()
            with self.assertRaises(ValueError):
                delegated.trial({}, repo, scope, ADDITION)

    def test_enqueue_once_without_chat_or_authority(self):
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name).resolve()
            host = Mock(HERE=folder)
            host.write.side_effect = lambda path, value: path.write_text(json.dumps(value))
            host.vd.journal.side_effect = lambda parent, key, status: (
                parent / (key + ".json")
            ).touch()
            board = Mock(user="user")
            task = dict(id=folder.name, status="backlog")
            request = dict(REQUEST, message="m")
            for key, value in (
                ("pins", PINS),
                ("request", request),
                ("lead", dict(agent="lead", decision="pass")),
            ):
                host.write(folder / (key + ".json"), value)
            with (
                patch.dict(handoff.PROCESSES, {}),
                patch.object(handoff.subprocess, "Popen") as start,
            ):
                start.return_value.pid = 143
                start.return_value.poll.return_value = None
                for _ in range(2):
                    self.assertEqual(
                        handoff.enqueue(
                            host,
                            board,
                            dict(owner="user", lead="lead"),
                            task,
                            folder,
                            request,
                            PINS,
                        ),
                        "native_transfer",
                    )
                launch = folder / "native-intake/process.json"
                with self.assertRaises(ValueError):
                    handoff.observe_launch(task, folder, dict(request, message="other"))
                launch.unlink()
                with self.assertRaises(ValueError):
                    handoff.enqueue(
                        host, board, dict(owner="user", lead="lead"), task, folder, request, PINS
                    )
                start.assert_called_once()
            board.call.assert_not_called()
            self.assertFalse((folder / "delegated.json").exists())


class NativeLifetime(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.host = Mock()
        self.host.write.side_effect = lambda path, value: path.write_text(json.dumps(value))
        self.host.now.return_value = "2026-12-23T12:00:00+00:00"

    def test_slow_child_uses_the_same_process_and_records_one_exit(self):
        child = Mock(pid=73)
        child.wait.side_effect = [subprocess.TimeoutExpired("fixture", 1800), 0]
        handoff.supervise(self.host, self.folder, child)
        self.assertEqual(child.wait.call_count, 2)
        child.terminate.assert_not_called()
        self.assertEqual(handoff.read(self.folder / "native-wait.json")["pid"], 73)
        self.assertEqual(handoff.read(self.folder / "native-exit.json")["outcome"], "completed")

    def test_hard_limit_reaps_our_real_isolated_child(self):
        with subprocess.Popen(
            [sys.executable, "-IB", "-c", "import time; time.sleep(8)"],
            start_new_session=True,
        ) as child:
            with self.assertRaisesRegex(ValueError, "deadline"):
                handoff.supervise(self.host, self.folder, child, soft=0.05, grace=0.05)
            self.assertLess(child.returncode, 0)
            with self.assertRaises(ProcessLookupError):
                os.kill(child.pid, 0)
        self.assertEqual(handoff.read(self.folder / "native-exit.json")["outcome"], "expired")

    def test_nonzero_exit_is_never_an_answer(self):
        child = Mock(pid=73)
        child.wait.return_value = 1
        with self.assertRaisesRegex(ValueError, "native exit"):
            handoff.supervise(self.host, self.folder, child)
        self.assertFalse((self.folder / "native-wait.json").exists())
        self.assertEqual(handoff.read(self.folder / "native-exit.json")["outcome"], "failed")

    def test_failed_delay_receipt_also_reaps_the_child(self):
        child = Mock(pid=73)
        child.wait.side_effect = subprocess.TimeoutExpired("fixture", 1800)
        self.host.write.side_effect = OSError("no receipt")
        with patch.object(handoff, "stop_owned") as cleanup, self.assertRaises(OSError):
            handoff.supervise(self.host, self.folder, child)
        cleanup.assert_called_once_with(child)


class Native(unittest.TestCase):
    def test_exact_park_and_fail_closed(self):
        with tempfile.TemporaryDirectory() as name:
            scope = Path(name).resolve()
            phase = scope / "inception/requirements-analysis"
            phase.mkdir(parents=True)
            state = scope / "aidlc-state.md"
            state.write_text("- **Parked At Stage**: requirements-analysis\n")
            artifacts = {"requirements.md": "requirements", "traceability.json": "{}"}
            for file, text in artifacts.items():
                (phase / file).write_text(text)
            end = {"Event": "WORKFLOW_PARKED", "Stage": "requirements-analysis"}
            events = [{"Event": "STAGE_AWAITING_APPROVAL"}, end]
            record = dict(
                history=change.fingerprint(events),
                event=end,
                state=digest(state.read_bytes()),
                native={file: digest(text.encode()) for file, text in artifacts.items()},
            )
            with patch.object(handoff.stages, "events", return_value=events):
                handoff.parked(scope, record)
                for key in ("state", "history"):
                    with self.assertRaises(ValueError):
                        handoff.parked(scope, {**record, key: "bad"})
                (phase / "requirements.md").write_text("edited")
                with self.assertRaises(ValueError):
                    handoff.parked(scope, record)
            for extra in (
                {"Message Id": "synthetic"},
                {"Stage": "user-stories"},
                {"Event": "GATE_APPROVED"},
            ):
                bad = [events[0], dict(end, **extra)]
                with (
                    patch.object(handoff.stages, "events", return_value=bad),
                    self.assertRaises(ValueError),
                ):
                    handoff.parked(
                        scope, dict(record, event=bad[-1], history=change.fingerprint(bad))
                    )

    def test_no_replay_of_uncertain_park(self):
        with tempfile.TemporaryDirectory() as name:
            run = Mock(scope=Path(name), native=Path(name))
            before = dict(events=[{"Event": "STAGE_AWAITING_APPROVAL"}])
            (run.native / "before.json").write_text(json.dumps(before))
            run.host.ROOT = Path(name)
            run.host.vd.journal.side_effect = ValueError("pending")
            with (
                patch.object(transfer.workflow, "current", return_value=run.scope),
                patch.object(transfer.stages, "events", return_value=before["events"]),
                patch.object(transfer, "verify_native", return_value=before),
                patch.object(transfer.subprocess, "run") as call,
                self.assertRaises(ValueError),
            ):
                transfer.pause(run)
            call.assert_not_called()

    def test_technical_rework_remains_independent(self):
        def simulate(run, index, role, evidence, prior, *, verify):
            self.assertFalse(verify)
            return ("RETURN" if index == 6 else "PASS"), dict(session=str(index))

        with patch.object(roles, "advice", side_effect=simulate):
            result, proof = roles.design(Mock(), {})
        self.assertEqual(result["review"], "PASS")
        self.assertEqual(len(proof), 12)
        with (
            patch.object(roles, "advice", return_value=("PASS", dict(session="duplicate"))),
            self.assertRaises(ValueError),
        ):
            roles.design(Mock(), {})
