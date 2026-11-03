# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock,patch
import remote_harness as h
import vision_services_soak as s
import vision_native_controls as ui


class VisionSoakTests(unittest.TestCase):
    def test_no_shortened_soak_can_pass(self):
        with self.assertRaisesRegex(h.Error,'THREE_HOURS'):s.run(None,None,None,None,1800)

    def test_native_control_inputs_cannot_mutate_vehicle_or_cloud(self):
        with patch.object(ui.subprocess,'run') as run:
            for action in ('start','autopilot','safe-stop','finish','connect'):
                with self.assertRaisesRegex(h.Error,'FORBIDDEN'):ui.action(123,action)
        run.assert_not_called()

    def test_read_only_ui_proof_checks_each_actual_value_without_retry(self):
        with tempfile.TemporaryDirectory() as name,patch.object(ui,'action',side_effect=['1','1','0','1','0','1']) as action:
            result=ui.prove(123,Path(name));self.assertFalse(result['vehicleControlWritten'])
        self.assertEqual(action.call_count,6)

    def test_wrong_native_effect_records_failure_instead_of_retry(self):
        with tempfile.TemporaryDirectory() as name,patch.object(ui,'action',return_value='0') as action:
            with self.assertRaisesRegex(h.Error,'UNCONFIRMED'):ui.prove(123,Path(name))
            self.assertTrue((Path(name)/'native-controls-error.json').is_file())
        action.assert_called_once_with(123,'telemetry')

    def test_review_cannot_pass_when_only_presenter_remains(self):
        from aosedge_demo_orchestrator.environment import JOURNAL
        with tempfile.TemporaryDirectory() as name:
            root=Path(name);path=root/JOURNAL;path.parent.mkdir(parents=True)
            path.write_text(json.dumps(dict(source=dict(runnerCommand=['runner'],simulatorCommand=['carla']))))
            driver=Mock();driver.live_process.return_value=55;driver.vision_ui_process.return_value=None
            app=Mock();app.source_service.driver=driver;workspace=Mock();workspace.configuration.return_value=dict(presenterCommand=['presenter'])
            with self.assertRaisesRegex(h.Error,'OWNER_LOST'):s.owners(app,root,workspace)


if __name__=='__main__':unittest.main()
