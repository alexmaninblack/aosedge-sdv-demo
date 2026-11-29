# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

HERE=Path(__file__).parent
sys.path.insert(0,str(HERE))
import vision_stage_probe as probe
import vision_stage_guest as guest
import vision_stage_analyze as analyze
import vision_stage_ui_probe as ui

class NumericProbe(unittest.TestCase):
    def test_closed_numeric_metadata(self):
        output=[]
        with patch.object(probe.os,'write',side_effect=lambda fd,b:output.append(b)):
            probe.emit('RAW',frame=5,totalMs=10)
            probe.emit('RAW',secret='not-allowed')
            probe.emit('UNRECOGNIZED',frame=5)
        self.assertEqual(len(output),1)
        value=json.loads(output[0].decode()[7:]);self.assertEqual(value['frame'],5)
        self.assertEqual(set(value),{'stage','ns','frame','totalMs'})
    def test_timings_no_payload_or_identity(self):
        self.assertEqual(probe.timings(dict(timingsMs=dict(total=20,decode=2,secret='hidden',autospeed=float('nan')),binding='hidden')),dict(totalMs=20,decodeMs=2))
    def test_only_transient_fixed_services(self):
        self.assertEqual(set(guest.UNITS),{'camera','ingress','exchange'})
        for role in guest.UNITS:
            self.assertTrue(str(guest.dropin(role)).startswith('/run/systemd/system/'))
            self.assertEqual(guest.text(role),'[Service]\nExecStart=\nExecStart=/run/aos-vision-stage-profile/exec/'+role+'\n')
    def test_budget_does_not_change_product(self):
        old=probe.COUNT;probe.COUNT=100000
        try:
            with patch.object(probe.os,'write') as write:probe.emit('RAW',frame=2)
            write.assert_not_called()
        finally:probe.COUNT=old
    def test_stock_command_ignores_only_volatile_process_fields(self):
        old='{ path=/usr/libexec/example ; argv[]=/usr/libexec/example ; ignore_errors=no ; start_time=[old] ; pid=1 ; code=exited ; status=0 }'
        new=old.replace('[old]','[new]').replace('pid=1','pid=2')
        with patch.object(guest,'call',return_value='ExecStart='+old+'\nMainPID=1\n'):a=guest.properties('example')
        with patch.object(guest,'call',return_value='ExecStart='+new+'\nMainPID=2\n'):b=guest.properties('example')
        self.assertEqual(a['ExecStart'],b['ExecStart']);self.assertNotEqual(a['MainPID'],b['MainPID'])
    def test_large_transient_code_is_streamed_not_an_exec_argument(self):
        source=(HERE/'vision_stage_latency.py').read_text()
        self.assertIn("python3 -I -B - <<",source)
        self.assertNotIn("input='python3 -I -B -c '",source)
    def test_collector_uses_bounded_json_without_optional_pcre(self):
        source=(HERE/'vision_stage_guest.py').read_text()
        self.assertNotIn('--grep',source)
        self.assertIn("'-n','10000'",source)
        self.assertIn("if not message.startswith('VSTAGE '):continue",source)
    def test_roles_resolve_only_fixed_entry_and_manifest(self):
        source=(HERE/'vision_stage_guest.py').read_text()
        self.assertIn("if b'/app/entry.py' not in args:continue",source)
        self.assertIn("proc/'root/app/service-manifest.json'",source)
    def test_stage_attribution_keeps_clock_uncertainty(self):
        base=10**9
        def event(stage,at,**v):return dict(stage=stage,frame=5,ns=int(at*base),**v)
        events=[event('PAIR',1.0201,beginNs=1020000000,receivedNs=1010000000),
            event('CALIBRATION',1.032,beginNs=1030000000,durationNs=2000000),
            event('RAW',1.135,beginNs=1132000000,durationNs=3000000,totalMs=100),
            event('LATEST',1.141,beginNs=1140000000,durationNs=1000000),
            event('ASSESSMENT',1.15,beginNs=1145000000,durationNs=5000000,totalMs=3),
            event('POST',1.15,beginNs=1146000000,durationNs=4000000,accepted=True)]
        hosts=[dict(seconds=0,beginNs=6000000000,endNs=6002000000,frame=None,captureAgeMs=None,state='UNAVAILABLE'),
               dict(seconds=.2,beginNs=6200000000,endNs=6204000000,frame=5,captureAgeMs=200,state='AVAILABLE')]
        guests=[dict(seconds=0,beginNs=1000000000,hostBeforeNs=6000000000,hostAfterNs=6002000000,processes={})]
        data={'stage-events.jsonl':events,'stage-host.jsonl':hosts,'stage-guest.jsonl':guests,'stage-clock.jsonl':[]}
        with patch.object(analyze,'rows',side_effect=lambda path:data[path.name]):result=analyze.analyze(Path('/unused'))
        metrics=result['windows'][0]['metrics']
        self.assertEqual(metrics['perception_total_ms']['median'],100)
        self.assertEqual(metrics['gateway_post_roundtrip_ms']['median'],4)
        self.assertEqual(metrics['guest_admission_to_gateway_ack_ms']['median'],140)
        self.assertEqual(metrics['capture_alignment_half_interval_ms']['median'],3)
        self.assertFalse(result['rootCauseAutomaticallyClaimed'])

class UiProbeContract(unittest.TestCase):
    def setUp(self):
        self.writes=[];self.calls=[];self.ticks=0
        self.atomic=patch.object(ui.h,'atomic',side_effect=lambda path,value:self.writes.append((path,value)))
        self.mkdir=patch.object(Path,'mkdir');self.atomic.start();self.mkdir.start()
        self.addCleanup(self.atomic.stop);self.addCleanup(self.mkdir.stop)
    def clock(self):self.ticks+=1;return self.ticks/1000
    def probes(self,display=None,page=None):
        return ui.Probes(Path('/unused'),page or (lambda p:self.calls.append('page')),
            lambda p:self.calls.append('controls'),display or (lambda p:self.calls.append('display') or dict(nativeWindowIdentityVerified=True)),
            lambda:dict(vision=dict(state='AVAILABLE',captureAgeMs=400)),self.clock)
    def test_exact_original_order_once(self):
        p=self.probes();v=p.run(0)
        self.assertEqual(self.calls,['page','controls','display']);self.assertEqual(v['outcome'],'NATIVE_UI_PROBE_CONFIRMED')
        self.assertEqual([phase['name'] for phase in v['phases']],['presenter','native-controls','matched-display'])
        with self.assertRaises(ui.h.Error):p.run(0)
        self.assertEqual(self.calls.count('display'),1)
    def test_schedule_has_no_timer_reset_or_catchup_retry(self):
        p=self.probes();self.assertTrue(p.due(0));p.results.append({})
        self.assertFalse(p.due(899));self.assertTrue(p.due(900));p.results.append({})
        self.assertFalse(p.due(1799));self.assertTrue(p.due(1800));p.results.append({})
        self.assertFalse(p.due(3600));self.assertEqual(ui.OFFSETS,(0,900,1800))
    def test_freshness_finding_is_preserved_not_retried_or_passed(self):
        display=lambda p:self.calls.append('display') or dict(nativeWindowIdentityVerified=False)
        p=self.probes(display=display);v=p.run(0)
        self.assertEqual(v['outcome'],'UI_PROBE_FINDING');self.assertFalse(v['nativeFreshConfirmed'])
        self.assertEqual(v['code'],'STAGE_UI_FRESH_NATIVE_IMAGE_NOT_CONFIRMED')
        self.assertEqual(self.calls.count('display'),1);self.assertEqual(len(p.results),1)
    def test_failed_page_does_not_invent_later_ui_coverage(self):
        def fail(path):raise ui.h.Error('PRESENTER_VISIBLE_CONTENT_NOT_CONFIRMED')
        p=self.probes(page=fail);v=p.run(0)
        self.assertEqual(v['outcome'],'UI_PROBE_FINDING');self.assertEqual(len(v['phases']),1)
        self.assertFalse(v['nativeFreshConfirmed']);self.assertEqual(self.calls,[])
    def test_unexpected_environment_error_propagates_to_owned_cleanup(self):
        def fail(path):raise OSError('private error must not be recorded')
        p=self.probes(page=fail)
        with self.assertRaises(OSError):p.run(0)
        self.assertEqual(p.results,[])
        self.assertNotIn('private error',str(self.writes))
    def test_only_closed_api_fields_survive(self):
        self.assertEqual(ui.snapshot(dict(vision=dict(state='AVAILABLE',captureAgeMs=500,privateKey='not-recorded',image='not-recorded'))),
            dict(analysisState='AVAILABLE',captureAgeMs=500))
        with self.assertRaises(ui.h.Error):ui.snapshot(dict(vision=dict(state='AVAILABLE',captureAgeMs=1001)))

if __name__=='__main__':unittest.main()
