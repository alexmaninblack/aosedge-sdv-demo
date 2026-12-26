# SPDX-FileCopyrightText: 2026 EPAM Systems, Inc.
# SPDX-License-Identifier: MIT
"""Negative and consistency checks for the two-repository source gate."""

import copy
from datetime import datetime, timedelta, timezone
import fcntl
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "engineering"))
import install_project_change as installer  # noqa: E402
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
        with patch.object(sys, "path", list(sys.path)):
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

    def test_install_updates_configured_reader_only(self):
        self.assertEqual(installer.feed_helpers(self.root), {})
        folder = self.root / "workspaces/vision-specification-0.8.0/feed"
        folder.mkdir(parents=True)
        (folder / "index.json").write_text("{}")
        helpers = installer.feed_helpers(self.root)
        self.assertEqual(set(helpers), {folder / "monitor.py", folder / "refresh.py"})
        for path, data in helpers.items():
            self.assertEqual(data, (checkpoint.PC / "specification-feed" / path.name).read_bytes())

    def test_direct_host_recovers_after_reader_exit_and_retries_start_failure(self):
        host = self.helper("host", "vision-delivery")
        host.ROOT = self.root
        folder = self.root / "workspaces/vision-specification-0.8.0/feed"
        folder.mkdir(parents=True)
        with patch.object(host.subprocess, "run") as launch, patch.object(host, "audit") as audit:
            host.ensure_specification_feed()
            launch.assert_not_called()
            (folder / "monitor.py").touch()
            (folder / "projection.lock").write_text("123\n")
            launch.side_effect = subprocess.TimeoutExpired("monitor", 6)
            host.ensure_specification_feed()
            self.assertIn("TimeoutExpired", audit.call_args.args[1])
            launch.side_effect = None
            host.ensure_specification_feed()
            self.assertEqual(launch.call_count, 2)
            self.assertEqual(
                launch.call_args.args[0],
                [sys.executable, "-IB", str(folder / "monitor.py"), "start"],
            )
            with (folder / "projection.lock").open("a") as live:
                fcntl.flock(live, fcntl.LOCK_EX | fcntl.LOCK_NB)
                host.ensure_specification_feed()
                self.assertEqual(launch.call_count, 2)
            host.ensure_specification_feed()
            self.assertEqual(launch.call_count, 3)

    def test_delivery_loop_reconciles_every_healthy_poll_after_heartbeat(self):
        host = self.helper("host", "vision-delivery")
        (self.root / "log").mkdir()
        halt = Mock()
        halt.is_set.side_effect = lambda: halt.wait.call_count >= 3
        polls = []

        def verify_heartbeat():
            polls.append(json.loads((self.root / "log/status.json").read_bytes())["state"])

        with (
            patch.dict(sys.modules, {host.__name__: host}),
            patch.object(host.os, "umask"),
            patch.object(host.signal, "signal"),
            patch.object(host.threading, "Event", return_value=halt),
            patch.object(host, "installed", side_effect=[None, ValueError(), None]),
            patch.object(host.vd, "Board"),
            patch.object(host.vd, "read"),
            patch.object(host, "enrolled"),
            patch.object(host, "inspect_tasks", return_value=0),
            patch.object(host.vision_dispatch, "tick", return_value=0),
            patch.object(host.vision_decision_host, "tick", return_value=0),
            patch.object(host, "audit"),
            patch.object(host, "ensure_specification_feed", side_effect=verify_heartbeat),
        ):
            host.main()
        self.assertEqual(polls, ["ready", "ready"])

    def test_monitor_requires_a_recent_heartbeat_and_live_process(self):
        monitor = self.helper("monitor")
        with patch.object(monitor.os, "kill") as probe:
            self.assertIsNone(monitor.owner())
            self.heartbeat.write_text('{"pid":42}')
            os.utime(self.heartbeat, (1, 1))
            self.assertIsNone(monitor.owner())
            probe.assert_not_called()
            self.heartbeat.touch()
            self.assertEqual(monitor.owner(), 42)
            probe.assert_called_once_with(42, 0)
            probe.side_effect = ProcessLookupError
            self.assertIsNone(monitor.owner())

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

    def test_monitor_does_not_follow_another_host_generation(self):
        monitor = self.helper("monitor")
        monitor.LOCK = self.root / "projection.lock"
        with (
            patch.object(monitor.os, "umask"),
            patch.object(sys, "argv", ["monitor.py", "monitor"]),
            patch.object(monitor, "owner", side_effect=[10, 10, 10, 20]),
            patch.object(monitor.subprocess, "run") as run,
            patch.object(monitor.time, "sleep"),
        ):
            monitor.main()
            run.assert_called_once()

    def test_refresh_retries_without_duplicating_a_writer_or_exposing_diagnostics(self):
        refresh = self.helper("refresh")
        refresh.DIST = self.root
        feed = self.root / "delivery.json"
        feed.write_text("last verified feed")
        status = self.root / "status.json"
        with (
            patch.object(refresh.os, "umask"),
            patch.object(refresh, "ready", return_value=True),
            patch.object(refresh.subprocess, "run") as run,
        ):
            with (self.root / "writer.lock").open("a") as lease:
                fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
                refresh.main()
                run.assert_not_called()
            refresh.main()
            self.assertEqual(len(run.call_args.kwargs["pass_fds"]), 1)
            first = json.loads(status.read_bytes())
            run.side_effect = subprocess.CalledProcessError(1, ["private input"], stderr="private")
            with self.assertRaises(SystemExit):
                refresh.main()
            failure = json.loads(status.read_bytes())
            self.assertEqual(failure["result"]["status"], "rejected")
            self.assertNotIn("private", status.read_text())
            self.assertEqual(failure["lastSuccessAt"], first["lastSuccessAt"])
            self.assertEqual(feed.read_text(), "last verified feed")
            run.side_effect = None
            refresh.main()
            self.assertEqual(json.loads(status.read_bytes())["result"], first["result"])

    def test_repeat_result_preserves_change_time_and_repairs_corrupt_status(self):
        refresh = self.helper("refresh")
        state = dict(status="ready", sha256="a" * 64)
        refresh.record(state)
        target = self.root / "status.json"
        initial = json.loads(target.read_bytes())
        refresh.record(state)
        latest = json.loads(target.read_bytes())
        self.assertEqual(latest["changedAt"], initial["changedAt"])
        self.assertEqual(latest["lastSuccessAt"], latest["checkedAt"])
        target.write_text("{")
        refresh.record(state)
        self.assertEqual(json.loads(target.read_bytes())["result"], state)
