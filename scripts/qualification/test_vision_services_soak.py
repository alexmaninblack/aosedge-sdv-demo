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
import vision_services_review as review


class VisionSoakTests(unittest.TestCase):
    def test_native_pacing_retry_requires_new_signed_host_and_delay_negative(self):
        with tempfile.TemporaryDirectory() as name:
            root=Path(name);(root/'vision-native-display-diagnostic-01').mkdir();(root/'vision-services-host-13').mkdir()
            proof=dict(outcome='PASS_REAL_PULL_READER_PACING_AND_DELAY_NEGATIVE',before=dict(fresh=1),after=dict(fresh=20,received=20),delayed=dict(fresh=0),maximumCaptureAgeMs=1000)
            h.atomic(root/'vision-native-pacing-proof-01.json',proof)
            h.atomic(root/'vision-native-display-diagnostic-01/collected-results.json',{'result.json':dict(outcome='DIAGNOSTIC_SESSION_ENDED',cleanup=dict(stopped=True))})
            h.atomic(root/'vision-native-display-diagnostic-01/independent-stop.json',dict(stopped=True,portsFree={'18080':True}))
            host=root/'vision-services-host-13/result.json';successor=dict(signatureVerified=True,retainedJournalsUnchanged=True,manifestSha256='new')
            prior=dict(host=dict(manifestSha256='old'));h.atomic(host,successor)
            review.reconcile_native_freshness_failure(prior,root)
            h.atomic(host,dict(successor,manifestSha256='old'))
            with self.assertRaisesRegex(h.Error,'PACING_FAILURE_NOT_RECONCILED'):review.reconcile_native_freshness_failure(prior,root)
            h.atomic(host,successor);proof['delayed']['fresh']=1;h.atomic(root/'vision-native-pacing-proof-01.json',proof)
            with self.assertRaisesRegex(h.Error,'PACING_FAILURE_NOT_RECONCILED'):review.reconcile_native_freshness_failure(prior,root)

    def test_new_soak_requires_matching_live_ax_reader_proof_and_cleanup(self):
        with tempfile.TemporaryDirectory() as name:
            root=Path(name);prior=root/'previous';prior.mkdir()
            h.atomic(prior/'failure-diagnostic.json',{'stability-soak/ui-01/native-page-error.json':dict(details=dict(text={'Demo Presenter — Platform':['Analysis','RESULT STALE']}))})
            for case in ('04','06'):(root/('vision-presenter-ax-fixture-'+case)).mkdir()
            h.atomic(root/'vision-presenter-ax-fixture-04/observation.json',dict(result=dict(originalReader=[dict(analysis=None)])))
            after=dict(completeStateReads=20,reader=[{}]*20,readerSha256='new',nativeStopped=True,serverStopped=True,allJournalsUnchanged=True,syntheticOnly=True,acceptanceClaimed=False)
            path=root/'vision-presenter-ax-fixture-06/observation.json'
            with patch.object(h,'digest',return_value='new'):
                h.atomic(path,dict(result=after));review.reconcile_page_failure(prior,dict(files={'vision_presenter_page.py':'old'}),root)
                for key,value in (('completeStateReads',19),('readerSha256','different'),('nativeStopped',False),('allJournalsUnchanged',False)):
                    h.atomic(path,dict(result=dict(after,**{key:value})))
                    with self.assertRaisesRegex(h.Error,'AX_REPLACEMENT_FAILURE_NOT_RECONCILED'):
                        review.reconcile_page_failure(prior,dict(files={'vision_presenter_page.py':'old'}),root)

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
