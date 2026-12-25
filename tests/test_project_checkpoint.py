# SPDX-FileCopyrightText: 2026 EPAM Systems, Inc.
# SPDX-License-Identifier: MIT
"""Negative and consistency checks for the two-repository source gate."""

import copy
from datetime import datetime, timedelta, timezone
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "engineering"))
import verify_checkpoint as checkpoint  # noqa: E402


class CheckpointTests(unittest.TestCase):
    def setUp(self):
        self.profile = checkpoint.profiles.load("vision-pilot")

    def test_published_team_and_tool_map(self):
        checkpoint.check_team(self.profile)

    def test_feed_helpers_are_required_even_if_module_count_matches(self):
        read = checkpoint.read

        def missing_feed(path):
            entries = read(path)
            if path.name == "module-map.json":
                key = "workspaces/vision-specification-0.8.0/feed/monitor.py"
                entries["extra.py"] = entries.pop(key)
            return entries

        with patch.object(checkpoint, "read", missing_feed):
            with self.assertRaisesRegex(ValueError, "Missing specification feed helper"):
                checkpoint.check_team(self.profile)

    def test_viewer_version_and_live_head_source_are_required(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            viewer = root / "tools/paperclip-specification"
            viewer.mkdir(parents=True)
            package = dict(name="@sdv-lab/vision-specification", version="0.8.0")
            (viewer / "package.json").write_text(json.dumps(package))
            for entry in ("view.jsx", "candidate.jsx", "sync-deliveries.mjs"):
                (viewer / entry).touch()
            with self.assertRaisesRegex(ValueError, "Different specification plugin"):
                checkpoint.check_viewer(root, "0.7.0")
            with self.assertRaisesRegex(ValueError, "pull-heads.mjs"):
                checkpoint.check_viewer(root, "0.8.0")
            (viewer / "pull-heads.mjs").touch()
            self.assertEqual(checkpoint.check_viewer(root, "0.8.0"), viewer)

    def test_omitted_module_cannot_hide_behind_the_expected_count(self):
        read = checkpoint.read

        def missing_tool(path):
            result = read(path)
            if path.name == "module-map.json":
                key = "paperclip/agent-tools/vision-feature/feature.py"
                result["unused.py"] = result.pop(key)
            return result

        with patch.object(checkpoint, "read", missing_tool):
            with self.assertRaisesRegex(ValueError, "Missing MCP tool"):
                checkpoint.check_team(self.profile)

    def test_unbound_responsibility_fails(self):
        profile = copy.deepcopy(self.profile)
        profile["roles"]["verificationEngineer"] = "engineer"
        with self.assertRaisesRegex(ValueError, "Role mismatch"):
            checkpoint.check_team(profile)

    def test_source_reference_stays_inside_engineering(self):
        with self.assertRaisesRegex(ValueError, "Invalid engineering input"):
            checkpoint.source("../../README.md")

    def test_untracked_files_disqualify_a_checkout(self):
        root = checkpoint.ROOT
        with patch.object(checkpoint, "git", side_effect=[str(root), "?? stray-file"]):
            with self.assertRaisesRegex(ValueError, "Dirty checkout"):
                checkpoint.clean(root)


class FeedTests(unittest.TestCase):
    """Exercise the host guards without starting a monitor or opening a real feed."""

    def setUp(self):
        private = tempfile.TemporaryDirectory()
        self.addCleanup(private.cleanup)
        self.root = Path(private.name)
        self.heartbeat = self.root / "heartbeat.json"

    def helper(self, name, folder="specification-feed"):
        location = checkpoint.PC / folder / (name + ".py")
        spec = importlib.util.spec_from_file_location(name, location)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        module.HERE = self.root
        module.HEARTBEAT = self.heartbeat
        return module

    def test_launcher_recovers_feed_before_existing_runner_lock(self):
        launcher = self.helper("start_host_runner", "workflow")
        launcher.ROOT = self.root
        worker = self.root / "deployment/vision-delivery/worker.py"
        monitor = self.root / "workspaces/vision-specification-0.8.0/feed/monitor.py"
        worker.parent.mkdir(parents=True)
        worker.touch()
        (self.root / "evidence").mkdir()
        with (
            patch.object(launcher.os, "umask"),
            patch.object(launcher.fcntl, "flock", side_effect=BlockingIOError),
            patch.object(launcher.subprocess, "Popen") as start,
            patch.object(launcher.subprocess, "run") as run,
            patch("builtins.print") as log,
        ):
            launcher.main()
            run.assert_called_once_with([sys.executable, "-B", str(worker), "start"], check=True)
            monitor.parent.mkdir(parents=True)
            monitor.touch()
            run.reset_mock()
            run.return_value.returncode = 1
            launcher.main()
            self.assertEqual(len(run.call_args_list), 2)
            self.assertEqual(run.call_args_list[0].args[0][2], str(worker))
            run.assert_called_with([sys.executable, "-IB", str(monitor), "start"])
            log.assert_any_call("Check the Vision specification monitor log.", file=sys.stderr)
            log.assert_called_with("The M5 workflow runner is already running.")
            start.assert_not_called()

    def test_monitor_requires_a_recent_heartbeat_and_live_process(self):
        monitor = self.helper("monitor")
        with patch.object(monitor.os, "kill") as probe:
            self.assertFalse(monitor.active())
            self.heartbeat.write_text('{"pid":42}')
            os.utime(self.heartbeat, (1, 1))
            self.assertFalse(monitor.active())
            probe.assert_not_called()
            self.heartbeat.touch()
            self.assertTrue(monitor.active())
            probe.assert_called_once_with(42, 0)
            probe.side_effect = ProcessLookupError
            self.assertFalse(monitor.active())

    def test_refresh_requires_ready_host_snapshot_and_archive(self):
        refresh = self.helper("refresh")
        refresh.DIST = self.root
        refresh.CHANGES = self.root / "changes"
        now = datetime.now(timezone.utc)

        def ready(state, age):
            stamp = (now - timedelta(seconds=age)).isoformat()
            self.heartbeat.write_text(json.dumps(dict(time=stamp, state=state)))
            return refresh.ready()

        self.assertFalse(ready("ready", 0))
        (self.root / "snapshot.json").touch()
        self.assertFalse(ready("ready", 0))
        refresh.CHANGES.mkdir()
        self.assertFalse(ready("stopped", 0))
        self.assertFalse(ready("ready", 120))
        self.assertFalse(ready("ready", -120))
        self.assertTrue(ready("ready", 0))

    def test_repeat_result_preserves_the_original_status_file(self):
        refresh = self.helper("refresh")
        state = dict(status="ready", sha256="a" * 64)
        refresh.record(state)
        target = self.root / "status.json"
        initial = target.read_bytes()
        with patch.object(Path, "replace") as replace:
            refresh.record(state)
            replace.assert_not_called()
        self.assertEqual(target.read_bytes(), initial)
        refresh.record(dict(status="rejected"))
        self.assertEqual(json.loads(target.read_bytes())["result"]["status"], "rejected")
