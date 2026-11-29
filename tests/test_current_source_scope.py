# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Current source retention, without builds, runtime or external access."""
import hashlib
import json
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


class CurrentSourceScopeTests(unittest.TestCase):
    def test_only_accepted_interface_contracts_remain_not_prototypes(self):
        paths = {p.name for p in (ROOT / 'docs/demo/mockups').rglob('*')
                 if p.is_file() and p.name != '.DS_Store'}
        self.assertEqual(paths, {'README.md', 'aosedge-demo-interaction-specification.md',
                                 'aosedge-demo-ui-traceability-register.md'})
        self.assertFalse((ROOT / 'tests/mockups').exists())
        for name in ('build-demo-interaction-mockup', 'build-mockup-2-10.cjs'):
            self.assertFalse((ROOT / 'scripts' / name).exists())

    def test_only_current_workspace_records_remain(self):
        self.assertFalse((ROOT/'workspace/checkpoints').exists())
        self.assertEqual({p.name for p in (ROOT/'workspace/releases').glob('*.json')},
                         {'build-plan.json','delivery.json'})

    def test_current_catalog_and_developer_pin_still_resolve(self):
        catalog = json.loads((ROOT / 'workspace/launcher-catalog.json').read_bytes())
        delivery = json.loads((ROOT / catalog['operatorDescriptor']).read_bytes())
        for field in ('productVersion', 'file', 'bytes', 'sha256', 'manifestSha256'):
            self.assertEqual(delivery[field], catalog['operator'][field])
        selection = json.loads((ROOT / 'workspace/current-developer-build.json').read_bytes())
        self.assertEqual(hashlib.sha256((ROOT / selection['path']).read_bytes()).hexdigest(),
                         selection['sha256'])

    def test_developer_plan_and_operator_delivery_keep_independent_versions(self):
        selector=json.loads((ROOT/'workspace/current-developer-build.json').read_bytes())
        plan=json.loads((ROOT/selector['path']).read_bytes())
        delivery=json.loads((ROOT/'workspace/releases/delivery.json').read_bytes())
        # The reviewed B producer plan can advance without relabeling A media.
        # Each selector retains its own immutable provenance and digest checks.
        self.assertEqual(plan['productVersion'], '1.2.0-rc.4-presenter.2')
        self.assertEqual(delivery['productVersion'], '1.2.0-rc.4')
        self.assertEqual(plan['producers']['application'], plan['producers']['media'])
        runtime=json.loads((ROOT/'workspace/inputs/runtime-inputs.lock.json').read_bytes())
        self.assertNotIn('application', runtime)
        self.assertNotIn('dmg', runtime['artifacts'])
        self.assertNotIn('applicationManifest', runtime['artifacts'])
        # These existing source-owned mechanisms must remain in current inputs.
        self.assertTrue((ROOT/'scripts/distribution/retained_update.py').is_file())
        source=(ROOT/'apps/demo-orchestrator/src/aosedge_demo_orchestrator/source_trust_guest.py').read_text()
        self.assertIn('def unchanged_restore(',source)
        self.assertIn('def pause_waiting_reconfiguration(',source)

    def test_closed_documentation_diaries_are_not_current_product_inputs(self):
        for name in ('docs/qualification/documentation-review-2026-10-15.md',
                     'apps/presenter-ui/tests/human/full-screen-review.md'):
            self.assertFalse((ROOT / name).exists(), name)
        for name in ('docs/development/release-reproduction-r1.md',
                     'docs/qualification/m1-live-journey-2026-10-03.md',
                     'docs/qualification/kit028-setup042-source-publication-2026-10-05.md',
                     'docs/planning/active/work-packets/advisory-readiness-and-demo-reset.md',
                     'docs/architecture/diagrams/aosedge-demo-hla-authoring-reference.drawio',
                     'docs/architecture/diagrams/aosedge-demo-hla-authoring-reference.png'):
            self.assertFalse((ROOT / name).exists(), name)
        self.assertTrue((ROOT / 'workspace/build-definition.json').is_file())
        self.assertTrue((ROOT / 'contracts/qm-advisory-profile/readiness-and-reset.md').is_file())


if __name__ == '__main__':
    unittest.main()
