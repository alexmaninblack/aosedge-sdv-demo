# SPDX-FileCopyrightText: 2026 EPAM Systems, Inc.
# SPDX-License-Identifier: MIT
"""Negative and consistency checks for the two-repository source gate."""

import copy
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "engineering"))
import verify_checkpoint as checkpoint  # noqa: E402


class CheckpointTests(unittest.TestCase):
    def setUp(self):
        self.profile = checkpoint.profiles.load("vision-pilot")

    def test_published_team_and_tool_map(self):
        checkpoint.check_team(self.profile)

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
