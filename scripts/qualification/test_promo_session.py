# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
import contextlib
import ast
import io
import json
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from build_scratch import directory
import promo_capture_campaign as promo
import promo_session
import promo_recorder
import ui_native_gate as gate
import ui_m1

WORKSPACE=Path(__file__).resolve().parents[2]


class PartitionTests(unittest.TestCase):
    def test_motion_budget_parts_cover_every_frame_once_and_keep_bitrate(self):
        for duration in (1,15,89.999,90,90.001,180,1800):
            parts=promo.media_parts(duration,'S6')
            self.assertEqual(parts[0]['start'],0)
            self.assertAlmostEqual(parts[-1]['end']*30,round(parts[-1]['end']*30))
            for a,b in zip(parts,parts[1:]):self.assertEqual(a['end'],b['start'])
            self.assertTrue(all(0<p['end']-p['start']<=90 for p in parts))
            self.assertLessEqual(max((p['end']-p['start'])*24000000/8 for p in parts),270000000)
            self.assertEqual(len({p['name'] for p in parts}),len(parts))

    def test_zero_nan_and_negative_durations_are_refused(self):
        for value in (0,-1,float('nan'),float('inf'),3601,True):
            with self.assertRaises(ValueError):promo.media_parts(value,'S1')

    def test_part_boundary_mark_is_in_next_part_at_zero(self):
        recording=dict(firstFramePTS=dict(value=1000,timescale=1),firstFrameHostSeconds=1000,
            firstCallbackHostSeconds=1000.01,clock='CMClockGetHostTimeClock/mach_absolute_time')
        event=dict(kind='observed-effect',clock=recording['clock'],monotonicSeconds=1090,
            wall='2026-10-27T10:00:00Z',mark='NET_ON',seen_in='Driving Control')
        self.assertEqual(promo.observed_mark(event,recording,segment='S6',video_file='S6-part02.mp4',trim_start=90,trim_end=180)['t'],0)
        with self.assertRaisesRegex(ValueError,'OUTSIDE_SEGMENT'):
            promo.observed_mark(event,recording,segment='S6',video_file='S6-part01.mp4',trim_start=0,trim_end=90)


class ScenarioTests(unittest.TestCase):
    def test_continuation_browser_uses_separate_evidence_without_reusing_old_profile(self):
        with directory(WORKSPACE) as root:
            s=promo_session.Session.__new__(promo_session.Session)
            s.root=root;s.ui_records=root/'continued-ui';s.transport={};s.config={}
            s.context={'runId':'same-test'};s.plan={'nativeBuild':str(root),'nativeRunId':'unused'}
            s.tools='/tools';s.python='/python';s.layout={'browserBounds':[0,39,900,1040]}
            s.request={};s.query=Mock();s.capture=Mock();s.clips=[];s.native=None
            s.retain_demo_on_failure=True
            with patch('ui_pilot.observe',return_value={'browserRunId':'same-browser-test'}),\
                 patch('native_ui_live.Live'),patch.object(ui_m1,'execute',return_value=0) as execute,\
                 patch.object(promo_session,'capture_plan',return_value={}):
                s.film()
                self.assertEqual(execute.call_args.args[3],s.ui_records)
                self.assertTrue(execute.call_args.args[2]['plan']['retainDemoOnFailure'])
                self.assertTrue(s.ui_records.is_dir())
                with self.assertRaises(FileExistsError):s.film()
                self.assertEqual(execute.call_count,1)

    def test_continuation_layout_reads_the_preserved_fresh_identity(self):
        s=promo_session.Session.__new__(promo_session.Session)
        s.config={};s.plan={'retireTest':None};s.context={'runId':'preserved-fresh-test'}
        s.transport={};s.python='/unit/python'
        def remote(transport,command,timeout):
            payload=ast.literal_eval(command.split('\nREQUEST=',1)[1].split('\n',1)[0])
            self.assertEqual(payload['expectedRun'],'preserved-fresh-test')
            self.assertEqual(payload['phase'],'observe')
            return json.dumps({'browserBounds':[0,39,900,1040]})
        with patch.object(promo_session.h,'remote',side_effect=remote):
            self.assertEqual(s.normal_layout()['browserBounds'],[0,39,900,1040])

    def test_final_cleanup_detaches_only_owned_media_after_helper_exit(self):
        s=promo_session.Session.__new__(promo_session.Session);s.recorder=Mock();s.recorder.close.return_value=True
        s.mount_owned=True;s.media=Mock();s.media.attached.return_value=False
        s.config={'setupApp':'/Volumes/Exact/AosEdge SDV Lab Setup.app'}
        self.assertTrue(s.final_cleanup()['ownedMediaDetached'])
        self.assertEqual(s.media.remote.call_args.args[0],'/usr/bin/hdiutil detach /Volumes/Exact >/dev/null')
        s.media.remote.reset_mock();s.mount_owned=False;s.final_cleanup();s.media.remote.assert_not_called()

    def test_phase_status_is_single_line_and_plain_hyphens(self):
        with directory(WORKSPACE) as root:
            s=promo_session.Session.__new__(promo_session.Session);s.root=root;s.plan={'session':'promo-20261027-1500'}
            s.master=root/'master';s.master_owned=False
            s.phase('create','background: creating Test\u2014nothing on screen')
            lines=(s.master/'session-status.json').read_text().splitlines()
            self.assertEqual(len(lines),1);self.assertEqual(json.loads(lines[0])['phase'],'create')
            self.assertNotIn('\u2014',json.loads(lines[0])['visible'])

    def test_completed_operation_postcheck_reconciles_same_intent_without_execute_replay(self):
        with directory(WORKSPACE) as root:
            s=promo_session.Session.__new__(promo_session.Session);s.root=root;s.phase=Mock();s.context={};s.reconciliations=[]
            previous=dict(outcome='UNCERTAIN',code='POSTCHECK_FAILED',prepared={'sessionId':'same'},requestId='same')
            success=dict(outcome='PASS',observations={'facts':{'runId':'fresh'}})
            s.runner=Mock();s.runner.run_step.side_effect=[previous,success]
            with patch.object(promo_session.j,'context_from',return_value={}):s.step('create','presenter',{'action':'create'})
            self.assertEqual(s.runner.run_step.call_count,2)
            self.assertIs(s.runner.run_step.call_args.kwargs['previous'],previous)
            self.assertFalse(s.reconciliations[0]['actionReplayed'])

    def test_shutdown_after_completed_retirement_does_not_restore_retired_identity(self):
        with directory(WORKSPACE) as root:
            s=promo_session.Session.__new__(promo_session.Session);s.root=root;s.recorder=None;s.native=None
            s.touched=True;s.retirement_completed=True;s.plan={'retireTest':'retired'};s.step=Mock()
            with patch.object(promo_session.h,'read_attempts',return_value=[]):self.assertTrue(s.cleanup()['dataPreserved'])
            self.assertNotIn('runId',s.context)
            s.step.assert_called_once_with('promo-shutdown','shutdown',timeout=150)

    def test_preflight_capture_permission_succeeds_without_accessibility_or_dialog_clear(self):
        with directory(WORKSPACE) as root:
            s=promo_session.Session.__new__(promo_session.Session);s.root=root;s.transport={}
            facts=dict(screenRecordingPermitted=True,dialogGuardReady=False,
                dialogGuardCode='DIALOG_GUARD_ACCESSIBILITY_REQUIRED',unsafeSurfaceVisible=True,unlocked=False)
            with patch('promo_capture_install.permission_probe',return_value=facts),patch('promo_capture_install.helper_root',return_value='/unit'):
                self.assertEqual(s.probe(),facts)
            self.assertEqual(len(list(root.glob('guard-preflight-*.json'))),1)

    def test_every_guard_observation_and_query_error_is_warn_only(self):
        with directory(WORKSPACE) as root:
            recorder=promo_recorder.Recorder.__new__(promo_recorder.Recorder);recorder.records=root
            for code in ['CLEAR','SYSTEM_DIALOG_VISIBLE','DIALOG_GUARD_ACCESSIBILITY_REQUIRED',
                         'DIALOG_GUARD_HEARTBEAT_STALE','DIALOG_GUARD_NOT_READY']:
                recorder.remote=Mock(return_value=dict(code=code,axErrors=[-25211,-25204],role='AXSheet'))
                result=recorder.guard();self.assertFalse(result['blocking']);self.assertEqual(result['code'],code)
                self.assertEqual(result['axErrors'],[-25211,-25204])
            recorder.remote=Mock(side_effect=ValueError('READ_FAILED'))
            self.assertFalse(recorder.guard()['blocking'])

    def test_guard_report_retains_dialog_and_error_with_exact_part_video_time(self):
        with directory(WORKSPACE) as root:
            report=root/'report.md';log=root/'guard.jsonl'
            row=dict(hostSeconds=1095,role='AXDialog',title='Allow',owner='System',bounds={'X':1},axErrors=[-25211],blocking=True)
            log.write_text(json.dumps(row)+'\n')
            promo_recorder.append_guard_report(report,log,'S1',dict(firstFrameHostSeconds=1000),120)
            value=json.loads(report.read_text().split('```jsonl\n')[1].split('\n```')[0])
            self.assertEqual(value['video_file'],'S1-part02.mp4');self.assertEqual(value['t'],5)
            self.assertEqual(value['title'],'Allow');self.assertEqual(value['axErrors'],[-25211]);self.assertFalse(value['blocking'])

    def test_retirement_works_with_presenter_stopped_and_dispatches_only_once(self):
        with directory(WORKSPACE) as root:
            test='01234567-89ab-cdef-0123-456789abcdef'
            owner=Mock();owner.request={'expectedRun':test}
            def binding(allow_empty=False):
                self.assertEqual(owner.request['expectedRun'],None if allow_empty else test)
                return None if allow_empty else {'vehicles':{'test':{'localVmId':test}}}
            owner.binding.side_effect=binding
            owner.imports.return_value=contextlib.nullcontext()
            owner.idle.side_effect=AssertionError('Presenter must stay stopped')
            owner.app.execute.return_value.to_dict.return_value={'state':'COMPLETED'}
            stopped=Mock(return_value={})
            def remote(transport,command,timeout):
                program=command.split("<<'PROMO_RETIRE'\n",1)[1].rsplit('\nPROMO_RETIRE\n',1)[0]
                ns=dict(contextlib=contextlib,io=io,json=json,Worker=lambda request:owner,
                        require=promo.h.require,fixed_code=lambda text:text,wait_for_exit=stopped)
                with contextlib.redirect_stdout(io.StringIO()) as output:exec(compile(program,'unit-retirement','exec'),ns)
                return output.getvalue()
            s=promo_session.Session.__new__(promo_session.Session)
            s.root=root;s.plan={'retireTest':test};s.config={};s.transport={};s.python='/private/unit-python';s.probe=Mock()
            with patch.object(promo_session.j,'WORKER',Mock(read_text=Mock(return_value=''))),patch.object(promo_session.h,'remote',side_effect=remote):
                self.assertEqual(s.retire()['outcome'],'PASS')
                with self.assertRaisesRegex(ValueError,'ALREADY_ATTEMPTED'):s.retire()
            stopped.assert_called_once_with(timeout=1);owner.idle.assert_not_called();owner.app.execute.assert_called_once()

    def test_observed_effect_uses_native_M1_clock_instead_of_node_origin(self):
        with directory(WORKSPACE) as root:
            s=promo_session.Session.__new__(promo_session.Session)
            s.recorder=Mock();s.phase=Mock();s.recorder.remote.return_value=dict(monotonicSeconds=1012.125,wall='2026-10-27T10:00:00Z')
            s.active=dict(segment='S1',events=[],private=root,recording=dict(firstFramePTS=dict(value=1000,timescale=1),
                firstFrameHostSeconds=1000,firstCallbackHostSeconds=1000.01,clock='CMClockGetHostTimeClock/mach_absolute_time'))
            s.request=dict(segments=[dict(id='S1',marks=['SAFE_STOP'])])
            s.capture(dict(action='mark',segment='S1',event=dict(kind='observed-effect',mark='SAFE_STOP',seen_in='Driving Control',
                clock='node.process.hrtime/diagnostic-only',monotonicSeconds=-500,wall='diagnostic only')))
            event=s.active['events'][0]
            self.assertEqual(event['monotonicSeconds'],1012.125);self.assertEqual(event['observerMonotonicSeconds'],-500)
            self.assertIn("implementation=='mach_absolute_time()'",s.recorder.remote.call_args.args[0])
            self.assertEqual(promo.observed_mark(event,s.active['recording'],segment='S1',video_file='S1.mp4',trim_start=0,trim_end=30)['t'],12.125)

    def test_missing_transition_mark_refuses_segment_completion(self):
        s=promo_session.Session.__new__(promo_session.Session);s.recorder=Mock()
        s.active=dict(segment='S1',events=[]);s.request=dict(segments=[dict(id='S1',marks=['VDP_V1_APPLYING'])])
        with self.assertRaisesRegex(ValueError,'REQUIRED_EFFECT_MARK_MISSING'):s.capture(dict(action='stop',segment='S1'))
        s.recorder.finish.assert_not_called()

    def test_authorized_missed_mark_requires_verified_end_and_is_saved_without_fabrication(self):
        with directory(WORKSPACE) as root:
            s=promo_session.Session.__new__(promo_session.Session);s.recorder=Mock();s.clips=[]
            s.allow_missed_shots=True;s.active=dict(segment='S2',events=[],private=root)
            s.request={'segments':[{'id':'S2','marks':['BRAKE_V1_RUNNING']}]}
            with self.assertRaisesRegex(ValueError,'REQUIRED_EFFECT_MARK_MISSING'):s.capture(dict(action='stop',segment='S2'))
            s.recorder.finish.return_value={'durationSeconds':10}
            s.capture(dict(action='stop',segment='S2',event={'endStateVerified':True}))
            self.assertEqual(s.clips[0]['missingMarks'],['BRAKE_V1_RUNNING'])
            self.assertEqual(s.clips[0]['events'],[])

    def test_calibration_media_is_verified_before_next_segment_and_never_replayed(self):
        with directory(WORKSPACE) as root:
            s=promo_session.Session.__new__(promo_session.Session);s.root=root;s.plan={'session':'promo-20261027-1200'}
            s.active=None;s.recorder=None;s.clips=[];s.transport={};s.phase=Mock()
            s.capture_session='promo-20261027-1200-take02'
            s.request=dict(alex_answers_2026_10_27={'s6_network_control':'S6 OFF then ON only'},
                segments=[dict(id=name,actions=[],marks=[],holds=[]) for name in promo.REQUIRED_SEGMENTS])
            s.disk_guard=Mock();s.probe=Mock(return_value=dict(width=3600,height=2338,displayId=1));s.early_still=Mock()
            recorder=Mock();recorder.finish.return_value=dict(durationSeconds=15)
            recorder.export.return_value=dict(width=3600,height=2338,fps=30,frames=450)
            with patch('promo_recorder.Recorder',return_value=recorder),patch.object(promo_session.time,'sleep'):
                result=s.capture(dict(action='calibration'))
                promo_recorder.Recorder.assert_called_once_with({},'promo-20261027-1200-take02-calibration',root/'calibration')
            self.assertEqual(result['outcome'],'PASS');self.assertEqual(len(s.clips),1)
            recorder.export.assert_called_once_with('calibration',15,[dict(name='calibration',t=7.5)])
            self.assertIn('calibrationMedia',s.clips[0])
            s.early_still.assert_called_once_with(s.clips[0])
            with self.assertRaisesRegex(ValueError,'CALIBRATION_ALREADY_ATTEMPTED'):s.capture(dict(action='calibration'))

    def test_early_still_reuses_export_at_final_delivery_without_render_replay(self):
        with directory(WORKSPACE) as root:
            s=promo_session.Session.__new__(promo_session.Session);s.root=root;s.plan={'session':'promo-20261027-1431'};s.edits=root/'edits'
            recorder=Mock();recorder.export.return_value={'fps':30};recorder.pull.return_value={'S0-1-S0_EMPTY_UNIT.png':{'bytes':1}}
            clip=dict(segment='S0',recorder=recorder,completion={'durationSeconds':8},events=[dict(kind='observed-effect',
                clock='CMClockGetHostTimeClock/mach_absolute_time',monotonicSeconds=1001,wall='2026-10-27T12:00:00Z',
                mark='S0_EMPTY_UNIT',seen_in='Presenter')],recording=dict(firstFramePTS={'value':1000,'timescale':1},
                firstFrameHostSeconds=1000,firstCallbackHostSeconds=1000.01,clock='CMClockGetHostTimeClock/mach_absolute_time'))
            with contextlib.redirect_stdout(io.StringIO()):s.early_still(clip)
            s.render_clip(clip);recorder.export.assert_called_once()
            self.assertEqual(recorder.pull.call_args.args[1],s.edits/'early')
            s.edit_folder()

    def test_warm_recovery_reuses_the_existing_verified_export_without_submitting_it_again(self):
        s=promo_session.Session.__new__(promo_session.Session);recorder=Mock()
        media={'fps':30,'cfrVerified':True,'codec':'H.264'}
        clip=dict(segment='S0',events=[],recording={},completion={'durationSeconds':8},
                  recorder=recorder,existingMedia={'S0':media})
        outputs,names,marks=s.render_clip(clip)
        recorder.export.assert_not_called();self.assertTrue(outputs[0]['cfrVerified'])
        self.assertEqual(names,['S0.mp4','S0-media.json']);self.assertEqual(marks,[])

    def test_film_failure_delivers_only_completed_clips_after_verified_cleanup(self):
        with directory(WORKSPACE) as root:
            fake=Mock();fake.root=root;fake.edits=root/'absent';fake.clips=[{'segment':'S0'}]
            for name in ('preflight','retire','prepare','cleanup','deliver','final_cleanup'):getattr(fake,name).return_value={}
            fake.film.side_effect=ValueError('TRANSITION_FAILED_NO_REPLAY')
            with contextlib.redirect_stdout(io.StringIO()):self.assertEqual(promo_session.execute(fake),2)
            fake.film.assert_called_once();fake.cleanup.assert_called_once();fake.deliver.assert_called_once()
            report=json.loads((root/'promo-report.json').read_text())
            self.assertEqual(report['code'],'TRANSITION_FAILED_NO_REPLAY');self.assertTrue(report['cleanupConfirmed'])

    def test_filming_continuation_failures_keep_demo_and_skip_all_teardown(self):
        for failure in ('preflight','prepare','film','deliver'):
            with self.subTest(failure=failure),directory(WORKSPACE) as root:
                fake=Mock();fake.root=root;fake.edits=root/'absent';fake.clips=[]
                fake.retain_demo_on_failure=True
                for name in ('preflight','retire','prepare','film','cleanup','deliver','final_cleanup'):
                    getattr(fake,name).return_value={}
                getattr(fake,failure).side_effect=ValueError('HARNESS_EVIDENCE_FAILED')
                fake.preserve_for_recovery.return_value={'demoOwnersPreserved':True}
                with contextlib.redirect_stdout(io.StringIO()):self.assertEqual(promo_session.execute(fake),2)
                fake.cleanup.assert_not_called()
                fake.final_cleanup.assert_not_called();fake.preserve_for_recovery.assert_called_once()
                self.assertTrue(json.loads((root/'promo-report.json').read_text())['demoRetainedForRecovery'])

    def test_successful_continuation_exports_before_normal_final_cleanup(self):
        with directory(WORKSPACE) as root:
            calls=[]
            class Fake:
                edits=root/'absent';retain_demo_on_failure=True
            fake=Fake();fake.root=root
            for name in ('preflight','retire','prepare','film','cleanup','deliver','final_cleanup'):
                def run(n=name):calls.append(n);return {}
                setattr(fake,name,run)
            with contextlib.redirect_stdout(io.StringIO()):self.assertEqual(promo_session.execute(fake),0)
            self.assertLess(calls.index('deliver'),calls.index('cleanup'))
            self.assertTrue(json.loads((root/'promo-report.json').read_text())['cleanupConfirmed'])

    def test_recovery_preservation_stops_capture_without_touching_demo_or_native_runner(self):
        with directory(WORKSPACE) as root:
            s=promo_session.Session.__new__(promo_session.Session);s.root=root
            s.context={'runId':'same-test'};s.active={'segment':'S1'};s.clips=[]
            s.recorder=Mock();s.recorder.root='/exact-capture';s.recorder.owner='owner';s.recorder.close.return_value=True
            s.native=Mock();s.step=Mock();s.media=Mock()
            self.assertTrue(s.preserve_for_recovery()['demoOwnersPreserved'])
            s.recorder.close.assert_called_once();s.native.close.assert_not_called();s.step.assert_not_called()
            s.media.remote.assert_not_called()

    def test_every_failure_stops_actions_and_always_attempts_cleanup(self):
        phases=['preflight','retire','prepare','film','cleanup','deliver','final_cleanup']
        for failure in phases:
            with self.subTest(failure=failure),directory(WORKSPACE) as root:
                calls=[]
                class Fake:
                    edits=root/'absent'
                fake=Fake();fake.root=root
                for name in phases:
                    def run(n=name):
                        calls.append(n)
                        if n==failure:raise ValueError('FIXED_PAUSE_CODE')
                        return {}
                    setattr(fake,name,run)
                with contextlib.redirect_stdout(io.StringIO()):self.assertEqual(promo_session.execute(fake),2)
                self.assertIn('cleanup',calls)
                self.assertIn('final_cleanup',calls)
                if failure not in ('deliver','final_cleanup'):self.assertNotIn('deliver',calls)
                if failure in ('preflight','retire','prepare'):self.assertNotIn('film',calls)
                report=json.loads((root/'promo-report.json').read_text())
                self.assertFalse(report['automaticResume'])

    def test_cleanup_attempts_normal_shutdown_even_if_capture_helper_close_fails(self):
        with directory(WORKSPACE) as root:
            s=promo_session.Session.__new__(promo_session.Session)
            s.root=root;s.recorder=Mock();s.recorder.close.side_effect=ValueError('FIXED_ERROR')
            s.native=Mock();s.native.close.return_value=True;s.touched=True;s.step=Mock();s.plan={'retireTest':None}
            with patch.object(promo_session.h,'read_attempts',return_value=[]):
                with self.assertRaisesRegex(ValueError,'CLEANUP_UNCONFIRMED'):s.cleanup()
            s.native.close.assert_called_once();s.step.assert_called_once_with('promo-shutdown','shutdown',timeout=150)

    def test_dry_run_never_connects_creates_records_or_instantiates_live_owner(self):
        request=dict(request='R-001',version='v2.2',alex_answers_2026_10_27={
            's6_network_control':'Only S6 External network OFF then ON'},
            segments=[dict(id=s,actions=[],marks=[],holds=[]) for s in promo.REQUIRED_SEGMENTS])
        with directory(WORKSPACE) as root:
            path=root/'request.json';path.write_text(json.dumps(request))
            with (patch.object(promo.h,'remote') as remote,patch.object(promo_session,'Session') as owner,
                  contextlib.redirect_stdout(io.StringIO()) as out):
                self.assertEqual(promo.main(['--request',str(path),'--dry-run']),0)
            remote.assert_not_called();owner.assert_not_called()
            self.assertEqual([v.name for v in root.iterdir() if v.name=='request.json'],['request.json'])
            plan=json.loads(out.getvalue())
            self.assertFalse(plan['liveActionsStarted']);self.assertEqual(plan['recordingSession'],'NOT_RUN')
            self.assertEqual(plan['plan']['authorizationScope']['coordinateInput'],['S6 External network OFF','S6 External network ON'])


class ScopeTests(unittest.TestCase):
    def test_coordinate_input_is_limited_to_two_s6_stages_and_promotional_scenario(self):
        network={s for s,a in gate.LIVE_STAGES.items() if a=='External network'}
        self.assertEqual(network,{'promo-s6-off','promo-s6-on'})
        for scenario,stages in gate.SCENARIO_STAGES.items():
            if scenario!='promo-capture':self.assertFalse(network & stages.keys())
        base=dict(schemaVersion=1,stage='promo-s6-off',action='External network',
            test='01234567-89ab-cdef-0123-456789abcdef',sessionId='01234567-89ab-cdef-0123-456789abcdef',state='WAITING_FOR_UI_CLICK')
        gate.validate(base,base['stage'],base['action'])
        for s in ('promo-s4-off','moving-sota-autopilot','native-controls-safe-stop'):
            with self.assertRaises(ValueError):gate.validate(dict(base,stage=s),s,'External network')

    def test_capture_broker_rejects_input_and_unknown_fields(self):
        for args in ({'action':'guard','x':10},{'action':'start','duration':100}):
            with self.assertRaises(ValueError):ui_m1.read_request(dict(uiRead=True,id=1,kind='capture',args=args),0)

if __name__=='__main__':unittest.main()
