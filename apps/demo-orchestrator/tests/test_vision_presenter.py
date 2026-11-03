# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock,patch
from urllib.request import Request,urlopen
from urllib.error import HTTPError
from aosedge_demo_orchestrator import vision_presenter as p,vision_observation as v,presenter


class VisionPresenterTests(unittest.TestCase):
    def test_read_only_refresh_generation_is_stable_and_has_no_native_authority(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);assets=p.assets(root/'view');epochs=[]
            with patch.object(presenter,'StudioCloudReader') as cloud:
                cloud.return_value.application.environment_service.root=root
                for _ in range(2):
                    server=presenter.make_server(assets,address=('127.0.0.1',0),reader=lambda:dict(profile='vision'),vision_only=True)
                    thread=threading.Thread(target=server.serve_forever);thread.start()
                    try:
                        base='http://127.0.0.1:'+str(server.server_port)
                        values=[json.load(urlopen(base+'/api/presenter/client-state')) for _ in range(2)]
                        self.assertEqual(values[0],values[1]);self.assertTrue(values[0]['canReload'])
                        self.assertEqual(set(values[0]),{'buildId','sessionId','canReload'})
                        self.assertRegex(values[0]['sessionId'],r'^ui_[0-9a-f]{32}$');epochs.append(values[0]['sessionId'])
                        with self.assertRaises(HTTPError) as error:urlopen(Request(base+'/api/presenter/operations',data=b'{}',method='POST'))
                        self.assertEqual(error.exception.code,405)
                        with self.assertRaises(HTTPError) as error:urlopen(Request(base+'/api/presenter/client-state',headers={'Host':'foreign.example'}))
                        self.assertEqual(error.exception.code,403)
                    finally:server.shutdown();thread.join();server.server_close()
                cloud.return_value.assert_not_called()
            self.assertNotEqual(epochs[0],epochs[1])
            self.assertFalse(presenter.client_state(assets,None)['canReload'])
            with self.assertRaisesRegex(ValueError,'GENERATION_INVALID'):presenter.client_state(assets,Mock(),readonly_epoch=epochs[0])
            with self.assertRaisesRegex(ValueError,'GENERATION_INVALID'):presenter.client_state(assets,None,readonly_epoch='untrusted')

    def test_review_serves_page_before_source_can_restore_native_windows(self):
        source=(Path(__file__).resolve().parents[3]/'scripts/qualification/vision_services_review.py').read_text()
        start=source.index("stage('visible-carla-and-driving-control-start'")
        self.assertLess(source.index('server=presenter.make_server('),start)
        self.assertLess(source.index("stage('presenter-page-ready-before-native-windows'"),start)

    def test_native_shell_uses_the_existing_presenter_hash_routes(self):
        self.assertIn('#native-(header|browser)',p.JS)
        self.assertIn('document.body.dataset.native=nativePart[1]',p.JS)
        self.assertIn('body[data-native="header"] main',p.CSS)
        self.assertIn('body[data-native="browser"] header{display:none}',p.CSS)
        self.assertNotIn('window.moveTo',p.JS)
        self.assertNotIn('window.resizeTo',p.JS)

    def test_manual_review_uses_shared_owner_not_a_parallel_browser_layout(self):
        source=(Path(__file__).resolve().parents[3]/'scripts/qualification/vision_services_review.py').read_text()
        self.assertIn("WorkspaceService(env,app.source_service.driver)",source)
        self.assertIn("workspace.execute('restore')",source)
        self.assertIn("workspace.execute('restore',recovery=True)",source)
        self.assertNotIn('vision_services_browser.cjs',source)
        self.assertNotIn('launchPersistentContext',source)

    def source(self):
        source=Mock();source.root=Path('/fixture/SDV-Vision-Camera-Image-Lab-Data');return source

    def state(self):return dict(vmProfile='aos-vision-main-qemuarm64-v1',source=dict(state='RUNNING'),vehicles=dict(test=dict(runtime=dict(state='RUNNING'))))

    def test_only_selected_vision_profile_and_closed_dto_cross_boundary(self):
        source=self.source();source.observe.return_value=dict(vision=v.unavailable(),unitId='PRIVATE',credential='PRIVATE')
        with patch.object(p,'read_json',return_value=self.state()):
            value=p.VisionReader(source,lambda:source)()
        self.assertEqual(set(value),{'profile','observedAt','vision','controller','source'})
        self.assertNotIn('PRIVATE',json.dumps(value));self.assertEqual(value['vision'],v.unavailable())
        with patch.object(p,'read_json',return_value=dict(self.state(),vmProfile='main')):
            with self.assertRaisesRegex(ValueError,'TARGET_REQUIRED'):p.VisionReader(source)

    def test_missing_invalid_or_stopped_observation_clears_not_caches(self):
        source=self.source()
        for observed in (dict(),dict(vision=dict(v.unavailable(),unitId='PRIVATE'))):
            source.observe.return_value=observed
            with patch.object(p,'read_json',return_value=self.state()):self.assertEqual(p.VisionReader(source,lambda:source)()['vision'],v.unavailable())
        source.observe.reset_mock();state=self.state();state['source']['state']='STOPPED'
        with patch.object(p,'read_json',return_value=state):self.assertEqual(p.VisionReader(source)()['vision'],v.unavailable())
        source.observe.assert_not_called()

    def test_each_http_read_gets_an_isolated_source_driver(self):
        prototype=self.source();first=Mock();second=Mock()
        first.observe.return_value=second.observe.return_value=dict(vision=v.unavailable())
        with patch('aosedge_demo_orchestrator.source.SourceService',side_effect=[first,second]) as factory,patch.object(p,'read_json',return_value=self.state()):
            reader=p.VisionReader(prototype);reader();reader()
        self.assertEqual(factory.call_count,2);first.observe.assert_called_once();second.observe.assert_called_once()

    def test_source_running_requires_live_readiness_not_only_a_running_journal(self):
        source=self.source()
        for observed in (dict(state='UNKNOWN',reason='SIMULATION_NOT_READY'),dict(state='SELECTED_NOT_PROBED',controller=dict(fresh=False))):
            source.observe.return_value=observed
            with patch.object(p,'read_json',return_value=self.state()):
                result=p.VisionReader(source,lambda:source)()
            self.assertEqual(result['source']['state'],'NOT_RUNNING');self.assertEqual(result['vision'],v.unavailable())
        source.observe.return_value=dict(state='SELECTED_NOT_PROBED',controller=dict(fresh=True),vision=v.unavailable())
        with patch.object(p,'read_json',return_value=self.state()):result=p.VisionReader(source,lambda:source)()
        self.assertEqual(result['source']['state'],'RUNNING')

    def test_vision_http_has_no_mutation_or_main_cloud_routes(self):
        with tempfile.TemporaryDirectory() as directory:
            assets=p.assets(Path(directory)/'view')
            with patch.object(presenter,'StudioCloudReader') as cloud:
                cloud.return_value.application.environment_service.root=Path(directory)
                server=presenter.make_server(assets,address=('127.0.0.1',0),reader=lambda:dict(profile='vision',vision=v.unavailable()),vision_only=True)
                thread=threading.Thread(target=server.serve_forever);thread.start()
                try:
                    url='http://127.0.0.1:'+str(server.server_port)
                    with urlopen(url+'/api/presenter/snapshot') as response:self.assertEqual(json.load(response)['vision'],v.unavailable())
                    for path,code in (('/api/presenter/platform',404),('/api/presenter/backend/brake',404),('/api/presenter/monitoring',404)):
                        with self.assertRaises(HTTPError) as error:urlopen(url+path)
                        self.assertEqual(error.exception.code,code)
                    with self.assertRaises(HTTPError) as error:urlopen(Request(url+'/api/presenter/operations',data=b'{}',method='POST'))
                    self.assertEqual(error.exception.code,405)
                    with urlopen(url+'/') as response:self.assertIn(b'NO VEHICLE CONTROL',response.read())
                finally:server.shutdown();thread.join();server.server_close()
            with self.assertRaisesRegex(ValueError,'READ_ONLY_REQUIRED'):presenter.make_server(assets,native=object(),vision_only=True)


if __name__=='__main__':unittest.main()
