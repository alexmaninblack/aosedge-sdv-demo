# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock,patch
from aosedge_demo_orchestrator.source import SourceDriver
from aosedge_demo_orchestrator.environment import EnvironmentError


class VisionUiHealthTests(unittest.TestCase):
    def driver(self):
        vm=SimpleNamespace(root=Path('/owned'),progress=lambda _:None,
            environment=SimpleNamespace(catalog=SimpleNamespace(vision_native_display=True)),_processes=Mock())
        return SourceDriver(vm)

    def source(self):return dict(state='RUNNING',simulatorCommand=['/sim'],runnerCommand=['/python','/runner','--keyboard-ui','/signed/DrivingControlVision.app/Contents/MacOS/VisionDrivingControl'],controlDirectory='.run/control')

    def test_exact_executable_and_owned_control_path_required(self):
        d=self.driver();s=self.source();e=s['runnerCommand'][-1]
        d.vm._processes.return_value=[(3,e+' /another/control'),(4,'/another/VisionDrivingControl /owned/.run/control')]
        self.assertIsNone(d.vision_ui_process(s))
        d.vm._processes.return_value.append((5,e+' bridge /owned/.run/control'))
        self.assertEqual(d.vision_ui_process(s),5)
        d.vm._processes.return_value.append((6,e+' bridge /owned/.run/control'))
        with self.assertRaisesRegex(EnvironmentError,'OWNER_AMBIGUOUS'):d.vision_ui_process(s)

    def test_missing_native_child_fails_before_controller_rpc(self):
        d=self.driver();d.live_process=Mock(return_value=1);d.vision_ui_process=Mock(return_value=None);d.rpc=Mock()
        with self.assertRaisesRegex(EnvironmentError,'SIMULATION_NOT_READY'):
            d.ready(dict(vmProfile='aos-vision-main-qemuarm64-v1',source=self.source()))
        d.rpc.assert_not_called()

    def test_health_and_non_native_vision_keep_existing_readiness_contract(self):
        for profile,native in (('aos-main-qemuarm64-v1',True),('aos-vision-main-qemuarm64-v1',False)):
            d=self.driver();d.vm.environment.catalog.vision_native_display=native
            d.live_process=Mock(return_value=1);d.vision_ui_process=Mock(side_effect=AssertionError('unexpected Vision check'))
            d.rpc=Mock(return_value=dict(fresh=True))
            with patch('aosedge_demo_orchestrator.source.socket.create_connection'):
                self.assertTrue(d.ready(dict(vmProfile=profile,source=self.source()))['fresh'])
            d.vision_ui_process.assert_not_called()


if __name__=='__main__':unittest.main()
