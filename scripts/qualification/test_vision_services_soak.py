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
    def test_linear_scan_retry_needs_real_pipe_failure_proof_cleanup_and_new_host(self):
        with tempfile.TemporaryDirectory() as name:
            root=Path(name);old=root/'vision-native-stability-soak-08';(old/'stability-soak').mkdir(parents=True)
            (root/'vision-services-host-16').mkdir()
            h.atomic(old/'result.json',dict(outcome='NOT_COMPLETE',code='VISION_UNEXPECTED_DISPLAY_RECOVERY',cleanup=dict(stopped=True)))
            h.atomic(old/'stability-soak/display-transport-finding.json',dict(cleanStability=False,events=[dict(code='VISION_FEED_FAILURE WRITE_DEADLINE errno=0')]))
            stopped=dict.fromkeys(('sameUnit','sameVm','ownedCommandsAbsent','ownedNativeAbsent','ownedQemuAbsent','ownedFeedAbsent','diskPresent'),True)
            stopped.update(sourceState='STOPPED',vmState='STOPPED',portsFree={'2000':True})
            h.atomic(old/'independent-stop.json',stopped)
            before=dict(mode='accumulated',ended=True,fresh=2,packetBytes=1398799,codes=['VISION_FEED_FAILURE WRITE_DEADLINE errno=0'])
            after=dict(mode='new-chunk',ended=False,fresh=20,packetBytes=1398799,codes=[])
            proof=dict(kind='TRANSIENT_ACTUAL_PIPE_SYNTHETIC_INPUT_NOT_LIVE_ACCEPTANCE',unchangedWriteBudgetMs=100,unchangedAgeMs=1000,vmStarted=False,results=[before,after])
            path=root/'vision-reader-pipe-scan-proof-01.json';h.atomic(path,proof)
            host=root/'vision-services-host-16/result.json';successor=dict(signatureVerified=True,retainedJournalsUnchanged=True,sameVmAndUnit=True,manifestSha256='new')
            prior=dict(host=dict(manifestSha256='old'));h.atomic(host,successor)
            review.reconcile_linear_scan(root,prior)
            for bad in (dict(proof,unchangedWriteBudgetMs=200),dict(proof,results=[before,dict(after,fresh=19)]),dict(proof,results=[dict(before,codes=[]),after])):
                h.atomic(path,bad)
                with self.assertRaisesRegex(h.Error,'LINEAR_SCAN_NOT_PROVEN'):review.reconcile_linear_scan(root,prior)
            h.atomic(path,proof);h.atomic(host,dict(successor,manifestSha256='old'))
            with self.assertRaisesRegex(h.Error,'LINEAR_SCAN_NOT_PROVEN'):review.reconcile_linear_scan(root,prior)

    def test_clean_soak_projects_closed_metadata_and_never_hides_recovery(self):
        with tempfile.TemporaryDirectory() as name:
            root=Path(name);p=root/'events.jsonl'
            p.write_text(json.dumps(dict(source='keyboard',message='PRIVATE'))+'\n')
            cursor=s.DisplayEvidenceCursor(p);self.assertEqual(cursor.read(),[])
            with p.open('a') as out:
                out.write(json.dumps(dict(source='other',message='VISION_FEED_RECOVERY attempt=1'))+'\n')
            self.assertEqual(cursor.read(),[])
            with p.open('a') as out:
                out.write(json.dumps(dict(source='keyboard',message='VISION_FEED_RECOVERY attempt=1',privateKey='PRIVATE'))+'\n')
            with self.assertRaisesRegex(h.Error,'UNEXPECTED_DISPLAY_RECOVERY'):s.clean_display(cursor,root)
            finding=(root/'display-transport-finding.json').read_text()
            self.assertNotIn('PRIVATE',finding);self.assertIn('attempt=1',finding)
            self.assertEqual(cursor.read(),[])

    def test_display_evidence_rejects_replacement_and_symlink(self):
        with tempfile.TemporaryDirectory() as name:
            root=Path(name);p=root/'log';p.write_text('{}\n')
            cursor=s.DisplayEvidenceCursor(p);cursor.read()
            p.rename(root/'old');p.write_text('{}\n')
            with self.assertRaisesRegex(h.Error,'CHANGED'):cursor.read()
            link=root/'link';link.symlink_to(p)
            with self.assertRaisesRegex(h.Error,'UNSAFE'):s.DisplayEvidenceCursor(link).read()

    def test_new_soak_requires_unmodified_native_ui_proof_and_signed_recovery_host(self):
        with tempfile.TemporaryDirectory() as name:
            root=Path(name)
            for n in ('vision-display-recovery-fixture-04','vision-native-display-diagnostic-04','vision-services-host-15'):(root/n).mkdir()
            fixture=dict(outcome='PASS_NATIVE_RECOVERY_FIXTURE_NOT_LIVE_ACCEPTANCE',transientReparenting=False,journalsUnchanged=True,
                nativeStopped=True,ownedFeedAbsent=True,manualSemanticPress=True,ownerOverlap=False,recovered=dict(geometryChanged=False,oldDuringRecovery=False))
            path=root/'vision-display-recovery-fixture-04/result.json';h.atomic(path,fixture)
            h.atomic(root/'vision-native-display-diagnostic-04/result.json',dict(cleanup=dict(stopped=True),diagnostic=dict(feedLossObserved=True,
                exitEvents=[dict(code='VISION_FEED_FAILURE WRITE_DEADLINE errno=0')])))
            h.atomic(root/'vision-services-host-15/result.json',dict(signatureVerified=True,retainedJournalsUnchanged=True,sameVmAndUnit=True,manifestSha256='new'))
            review.reconcile_display_recovery(root,dict(host=dict(manifestSha256='old')))
            h.atomic(path,dict(fixture,transientReparenting=True))
            with self.assertRaisesRegex(h.Error,'RECOVERY_NOT_PROVEN'):review.reconcile_display_recovery(root,dict(host=dict(manifestSha256='old')))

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
