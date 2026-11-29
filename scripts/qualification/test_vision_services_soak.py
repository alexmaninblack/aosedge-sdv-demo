# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock,patch
import remote_harness as h
import vision_services_soak as s
import vision_native_controls as ui
import vision_services_review as review
import vision_soak_drive as drive_check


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

    def product_soak_clock_fixture(self, drive_effect, *, controlled_plan=None, controlled_proof=None,
                                   before_timer=False,binding_matches=1,snapshot_ready=True):
        from contextlib import ExitStack
        from aosedge_demo_orchestrator.environment import JOURNAL
        from vision_presenter_page import prove as page_proof
        now=[0.];closed=[];check=Mock();cursor=Mock();cursor.read.return_value=[]
        owners=dict(drivingControl=123,runnerCommand=124,simulatorCommand=125,presenter=126)
        def owner(*_):
            if closed:raise h.Error('VISION_LIVE_OWNER_LOST')
            return owners
        def api():
            if closed:return {'source':{'state':'NOT_RUNNING'},'vision':{'state':'UNAVAILABLE'}}
            return {'profile':'vision','source':{'state':'RUNNING'},'vision':{'state':'AVAILABLE','captureAgeMs':432.,'frame':1,'reason':'CURRENT'}}
        def drive_round(*args,**kwargs):
            drive_effect(now,args[-1])
            if kwargs.get('controlled_signal') is not None:
                case=args[-2]
                h.atomic(case/'controlled-signal-restored.json',dict(actor=27,originalColorRestored=True,cycleResumed=True))
                if before_timer:
                    self.assertEqual(case.name,'pre-soak-drive')
                    self.assertFalse((case.parent/'stability-soak/progress.json').exists())
                    h.atomic(case/'controlled-signal-snapshot.json',dict(ready=snapshot_ready,
                             observedWorldFrame=50,controllerFrame=49,waitMs=100.))
                    h.atomic(case/'controlled-signal-binding.json',dict(selectedActor=27,stopLineMatchCount=binding_matches))
                    h.atomic(case/'controlled-red-confirmed.json',dict(actor=27))
                    h.atomic(case/'controlled-green-intent.json',dict(actor=27))
                    now[0]+=42
                return controlled_proof
        with tempfile.TemporaryDirectory() as name,ExitStack() as stack:
            root=Path(name);journal=root/JOURNAL;journal.parent.mkdir(parents=True)
            journal.write_text(json.dumps(dict(source=dict(runDirectory='unused'))))
            stack.enter_context(patch.object(s,'time',SimpleNamespace(monotonic=lambda:now[0],sleep=lambda n:now.__setitem__(0,now[0]+n))))
            stack.enter_context(patch.object(s,'owners',side_effect=owner));stack.enter_context(patch.object(s,'api',side_effect=api))
            stack.enter_context(patch.object(s.subprocess,'check_output',return_value='100000'))
            stack.enter_context(patch.object(s.os,'kill',side_effect=lambda *args:closed.append((now[0],args))))
            stack.enter_context(patch(page_proof.__module__+'.prove'));stack.enter_context(patch.object(ui,'prove'))
            stack.enter_context(patch.object(review,'native_display_proof',return_value=dict(nativeWindowIdentityVerified=True)))
            drive=stack.enter_context(patch.object(drive_check,'native_soak_drive',side_effect=drive_round))
            stack.enter_context(patch('builtins.print'))
            try:
                result=s.run(None,root,None,root,10800,product_check=check,cursor=cursor,crash_before=set(),
                             first_controlled_signal=controlled_plan,controlled_before_timer=before_timer)
            except h.Error:
                if before_timer:
                    self.assertFalse((root/'stability-soak/progress.json').exists())
                    self.assertFalse(closed)
                raise
        return result,closed,drive,check

    def test_product_soak_uses_full_clock_then_one_owner_loss(self):
        def red_then_drive(now,check):
            for i in range(1,4):
                now[0]+=25
                check(None)
                check(dict(state='AVAILABLE',captureAgeMs=432.,frame=i))
        result,closed,drive,check=self.product_soak_clock_fixture(red_then_drive)
        self.assertEqual(closed,[(10800,(123,s.signal.SIGTERM))]);self.assertEqual(drive.call_count,5)
        self.assertEqual(result['availableAgeMs'],dict(p50=432.,p95=432.,max=432.))
        self.assertEqual(result['injectedDelayMs'],0);self.assertGreater(check.call_count,30)

    def test_product_soak_drive_cannot_hide_an_analysis_outage(self):
        def no_analysis(now,check):
            check(None)
            now[0]+=30
            check(dict(state='UNAVAILABLE',reason='RESULT_STALE'))
            now[0]+=30
            check(dict(state='AVAILABLE',captureAgeMs=10.,frame=101))
        with self.assertRaisesRegex(h.Error,'VISION_ANALYSIS_OUTAGE_DURING_SOAK'):
            self.product_soak_clock_fixture(no_analysis)

    def test_product_soak_drive_keeps_the_capture_age_bound(self):
        with self.assertRaisesRegex(h.Error,'PRODUCT_SOAK_CAPTURE_AGE_INVALID'):
            self.product_soak_clock_fixture(lambda _,check:check(dict(state='AVAILABLE',captureAgeMs=1001.,frame=100)))

    def test_controlled_red_green_runs_once_inside_the_same_soak_clock(self):
        plan=dict(actorHint=14);proof=dict(redStartArmed=True,controlledGreenSent=True,redWaitSeconds=5.6,
            controlledRedFrames=8,redStops=1,confirmedGreens=1,safeStopConfirmed=True,movingSamples=48,
            availableAnalysisSamples=25)
        result,closed,drive,_=self.product_soak_clock_fixture(lambda *_:None,controlled_plan=plan,controlled_proof=proof)
        self.assertEqual(closed,[(10800,(123,s.signal.SIGTERM))])
        self.assertEqual(drive.call_count,6)
        self.assertEqual(drive.call_args_list[0].kwargs,dict(require_red_start=True,controlled_signal=plan))
        self.assertTrue(all(not attempt.kwargs for attempt in drive.call_args_list[1:]))
        self.assertTrue(result['controlledSignalDrivePassed'])
        self.assertEqual(result['controlledSignalDrive']['availableAnalysisSamples'],25)
        with self.assertRaisesRegex(h.Error,'CONTROLLED_SIGNAL_PROOF_INCOMPLETE'):
            self.product_soak_clock_fixture(lambda *_:None,controlled_plan=plan,
                                            controlled_proof=dict(proof,availableAnalysisSamples=9))

    def test_pre_timer_signal_proof_does_not_count_toward_three_hours(self):
        plan=dict(road=2,lane=-2,approachRoad=675)
        proof=dict(redStartArmed=True,controlledGreenSent=True,redWaitSeconds=5.6,controlledRedFrames=8,
                   redStops=1,confirmedGreens=1,safeStopConfirmed=True,movingSamples=48,availableAnalysisSamples=25)
        result,closed,drive,_=self.product_soak_clock_fixture(lambda *_:None,controlled_plan=plan,
                                                            controlled_proof=proof,before_timer=True)
        self.assertEqual(closed,[(10842,(123,s.signal.SIGTERM))])
        self.assertEqual(result['actualSeconds'],10800)
        self.assertTrue(result['controlledSignalBeforeTimer'])
        self.assertEqual(result['driveRounds'],5)
        self.assertEqual(drive.call_count,6)
        with self.assertRaisesRegex(h.Error,'CONTROLLED_SIGNAL_IDENTITY_UNCONFIRMED'):
            self.product_soak_clock_fixture(lambda *_:None,controlled_plan=plan,controlled_proof=proof,
                                            before_timer=True,binding_matches=2)
        with self.assertRaisesRegex(h.Error,'CONTROLLED_SIGNAL_SNAPSHOT_UNCONFIRMED'):
            self.product_soak_clock_fixture(lambda *_:None,controlled_plan=plan,controlled_proof=proof,
                                            before_timer=True,snapshot_ready=False)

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
