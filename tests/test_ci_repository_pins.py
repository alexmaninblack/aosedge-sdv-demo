# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT

"""Prevent hosted boundary checks from silently drifting from workspace pins."""

import json
from pathlib import Path
import unittest

import yaml


ROOT = Path(__file__).resolve().parents[1]


class RepositoryCiPinsTests(unittest.TestCase):
    def test_dependency_checkouts_match_accepted_workspace_revisions(self):
        manifest = json.loads((ROOT / "workspace/repositories.json").read_text())
        expected = {item["directory"]: item["acceptedRevision"]
                    for item in manifest["repositories"]}
        workflow = yaml.safe_load((ROOT / ".github/workflows/repository-boundaries.yml").read_text())
        checkouts = [step["with"] for step in workflow["jobs"]["qualify"]["steps"]
                     if step.get("uses", "").startswith("actions/checkout@")]
        self.assertEqual({item["path"].split("/")[-1] for item in checkouts},
                         {"aosedge-sdv-demo", "carla-ego-runtime", "aos-vehicle-platform",
                          "brake-health-service", "tire-health-service",
                          "brake-health-cloud", "tire-health-cloud"})
        for item in checkouts:
            directory = item["path"].split("/")[-1]
            if directory == "aosedge-sdv-demo":
                continue
            with self.subTest(repository=directory):
                self.assertEqual(item["ref"], expected[directory])
        platform = next(item for item in checkouts if item["path"].endswith("/aos-vehicle-platform"))
        self.assertEqual(platform["fetch-depth"], 0)

    def test_current_documentation_selection_follows_frozen_closure_validation(self):
        workflow = yaml.safe_load((ROOT / ".github/workflows/repository-boundaries.yml").read_text())
        steps = workflow["jobs"]["qualify"]["steps"]
        names = [step.get("name") for step in steps]
        current = names.index("Select current Gateway source for documentation checks")
        self.assertLess(names.index("Validate resolved release definition"), current)
        self.assertLess(names.index("Resolve build-only profile without host dependencies"), current)
        self.assertLess(current, names.index("Qualify clean repository boundaries"))
        revision = "6ab289a80299725f1692d86d5f48c37f86bd9109"
        self.assertEqual(steps[current]["run"].splitlines(), [
            "git -C workspace/carla-ego-runtime fetch --no-tags --depth=1 origin " + revision,
            "git -C workspace/carla-ego-runtime checkout --detach " + revision,
        ])


if __name__ == "__main__":
    unittest.main()
