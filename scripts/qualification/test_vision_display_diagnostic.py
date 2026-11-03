# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
import subprocess
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import copy

import vision_display_diagnostic as d
from vision_services_review import extended_display_evidence,freshness_diagnostic_evidence


class DisplayDiagnosticTests(unittest.TestCase):
    def test_time_dependent_diagnostic_matches_soak_probe_offsets_without_quiet_ax_reads(self):
        self.assertEqual(d.plan(2),(1200,[0,900],5))
        self.assertEqual(d.plan(1),(210,[30,110],1))
        self.assertEqual(d.plan(3),(1200,[0,900],5))
        self.assertEqual(d.plan(4),(3600,[0,900,1800,2700],5))
        self.assertEqual(d.plan(5),(2100,[0,900,1800],5))
        with self.assertRaisesRegex(ValueError,'CASE_INVALID'):d.plan(6)

    def test_age_probe_projects_only_existing_age_elapsed_and_state_without_pixels_or_age_subtraction(self):
        from unittest.mock import Mock
        read=Mock(return_value=dict(state='AVAILABLE',captureAgeMs=930,sourceId='PRIVATE',image={'base64':'PRIVATE'}))
        ticks=iter([0,.02,1,1.03,2,2.04,3,3.05])
        value=d.age_probe(read,Path('/owned/s'),'PRIVATE',clock=lambda:next(ticks))
        self.assertEqual(read.call_count,4)
        self.assertEqual(value['samples'],[dict(state='AVAILABLE',captureAgeMs=930,readMs=n) for n in (20,30,40,50)])
        self.assertFalse(value['clockOrAgeAdjusted']);self.assertFalse(value['pixelsPersisted'])
        self.assertNotIn('PRIVATE',json.dumps(value))
        read=Mock(side_effect=OSError('PRIVATE'))
        value=d.age_probe(read,Path('/owned/s'),'PRIVATE')
        self.assertEqual(read.call_count,1);self.assertEqual(value['samples'][0]['state'],'READ_FAILED')
        self.assertNotIn('PRIVATE',json.dumps(value))

    def test_owner_counters_drop_unrelated_processes_and_all_command_arguments(self):
        rows=['4 123 1.5 100 S python PRIVATE','5 99 2.0 200 S python SECRET']
        value=d.process_metrics(rows,dict(drivingControl=4))
        self.assertEqual(value,dict(drivingControl=dict(cpuPercent=1.5,rssBytes=102400)))
        self.assertNotIn('PRIVATE',json.dumps(value));self.assertNotIn('SECRET',json.dumps(value))

    def test_freshness_diagnostic_requires_same_signed_host_and_independently_stopped_failure(self):
        with tempfile.TemporaryDirectory() as name:
            root=Path(name);old=root/'vision-native-stability-soak-09';(old/'stability-soak/ui-02').mkdir(parents=True)
            host=root/'vision-services-host-16';host.mkdir()
            values={
                'result.json':dict(outcome='NOT_COMPLETE',code='VISION_SOAK_FRESH_NATIVE_IMAGE_NOT_CONFIRMED',cleanup=dict(stopped=True),acceptanceClaimed=False),
                'context.json':dict(host=dict(manifestSha256='same')),
                'independent-stop.json':dict(sameUnit=True,sameVm=True,ownedCommandsAbsent=True,ownedNativeAbsent=True,ownedQemuAbsent=True,ownedFeedAbsent=True,diskPresent=True,sourceState='STOPPED',vmState='STOPPED',portsFree={'18080':True}),
                'stability-soak/ui-02/native-display-proof.json':dict(uniqueMatchedFrames=8,nativeWindowIdentityVerified=False,samples=[dict(ageMs=900)]*8),
                'stability-soak/ui-02/native-ax-diagnostic.json':dict(exit=0,stdout='WAITING_FOR_FRESH_NATIVE_CAMERA\n')}
            for path,value in values.items():(old/path).write_text(json.dumps(value))
            receipt=dict(manifestSha256='same',signatureVerified=True,retainedJournalsUnchanged=True,sameVmAndUnit=True)
            path=host/'result.json';path.write_text(json.dumps(receipt));freshness_diagnostic_evidence(root)
            path.write_text(json.dumps(dict(receipt,manifestSha256='changed')))
            with self.assertRaisesRegex(ValueError,'FRESHNESS_DIAGNOSTIC_EVIDENCE_REQUIRED'):freshness_diagnostic_evidence(root)

    def test_longer_diagnostic_requires_clean_full_non_reproduction_and_unchanged_signed_host(self):
        fixture={'result.json':dict(outcome='DIAGNOSTIC_SESSION_ENDED',acceptanceClaimed=False,cleanup=dict(stopped=True)),
            'collected-results.json':{'display-diagnostic-result.json':dict(seconds=1201,requiredObservationSeconds=1200,
                feedLossObserved=False,acceptanceClaimed=False,fullSecurityQualified=False,sameOwners=True,
                probes=[dict(proof=dict(outcome='PASS_REAL_NATIVE_MATCHED_DISPLAY_READ_AND_AX')) for _ in range(2)])},
            'independent-stop.json':dict(sameUnit=True,sameVm=True,ownedCommandsAbsent=True,ownedNativeAbsent=True,
                ownedQemuAbsent=True,diskPresent=True,sourceState='STOPPED',vmState='STOPPED',portsFree={'18080':True}),
            'context.json':dict(host=dict(manifestSha256='same-host'))}
        host=dict(manifestSha256='same-host',signatureVerified=True,retainedJournalsUnchanged=True)
        for fault in (None,'short','cleanup','host','acceptance','probe'):
            values=copy.deepcopy(fixture);receipt=dict(host)
            if fault=='short':values['collected-results.json']['display-diagnostic-result.json']['seconds']=1199
            if fault=='cleanup':values['independent-stop.json']['ownedNativeAbsent']=False
            if fault=='host':receipt['manifestSha256']='changed-host'
            if fault=='acceptance':values['result.json']['acceptanceClaimed']=True
            if fault=='probe':values['collected-results.json']['display-diagnostic-result.json']['probes'][1]={'code':'FAILED'}
            with tempfile.TemporaryDirectory() as name:
                root=Path(name);previous=root/'vision-native-display-diagnostic-03';previous.mkdir()
                delivery=root/'vision-services-host-14';delivery.mkdir()
                for filename,value in values.items():(previous/filename).write_text(json.dumps(value))
                (delivery/'result.json').write_text(json.dumps(receipt))
                if fault:
                    with self.assertRaisesRegex(ValueError,'EXTENDED_DISPLAY_DIAGNOSTIC_EVIDENCE_REQUIRED'):extended_display_evidence(root)
                else:extended_display_evidence(root)

    def test_exit_evidence_projects_only_closed_diagnostics_from_existing_keyboard_log(self):
        with tempfile.TemporaryDirectory() as name:
            p=Path(name)/'events.jsonl'
            rows=[dict(source='keyboard',message='VISION_FEED_FAILURE WRITE_DEADLINE errno=0',privateKey='PRIVATE'),
                dict(source='keyboard',message='VISION_FEED_CHILD_EXIT status=1 reason=1'),
                dict(source='other',message='VISION_FEED_READER_EOF'),
                dict(source='keyboard',message='VISION_FEED_PRIVATE PRIVATE'),dict(source='keyboard',message='PRIVATE')]
            p.write_text('\n'.join(map(json.dumps,rows)))
            observed=d.fixed_exit_events(p)
        self.assertEqual(observed,[dict(code='VISION_FEED_FAILURE WRITE_DEADLINE errno=0'),dict(code='VISION_FEED_CHILD_EXIT status=1 reason=1')])
        self.assertNotIn('PRIVATE',str(observed))

    def test_feed_process_observation_requires_exact_native_parent_and_socket(self):
        rows=['4 123 1.5 100 S python native_vision_feed.py --socket /owned/s',
            '5 999 2.0 200 S python native_vision_feed.py --socket /owned/s',
            '6 123 2.0 200 S python native_vision_feed.py --socket /other/s',
            '8 123 2.0 200 S python native_vision_feed.py --socket /owned/s-other',
            '7 123 2.0 200 S python other.py --socket /owned/s']
        self.assertEqual(d.feed_children(rows,123,'/owned/s'),[dict(pid=4,cpuPercent=1.5,rssBytes=102400,state='S')])

    def test_camera_observation_is_closed_and_read_only(self):
        with patch.object(d.subprocess,'run',return_value=subprocess.CompletedProcess([],0,'Vision camera, original analyzed frame\n','')) as read:
            self.assertEqual(d.camera(123),'MATCHED')
        script=read.call_args.args[0][-1]
        self.assertIn('"driving.vision.window"',script);self.assertIn('"vision.camera"',script)
        self.assertNotIn('AXPress',script);self.assertNotIn('perform action',script)

    def test_unknown_or_missing_native_label_is_not_a_fresh_frame(self):
        for text in ('','some frame','Vision camera unavailable or stale'):
            with patch.object(d.subprocess,'run',return_value=subprocess.CompletedProcess([],0,text,'')):
                self.assertNotEqual(d.camera(123),'MATCHED')
        with patch.object(d.subprocess,'run',return_value=subprocess.CompletedProcess([],1,'Vision camera, original analyzed frame','')):
            self.assertEqual(d.camera(123),'AX_UNCONFIRMED')


if __name__=='__main__':unittest.main()
