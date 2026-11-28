# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
import ast
import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch,MagicMock
sys.path.insert(0,str(Path(__file__).parent))
import vision_collector_aba as c
import vision_collector_analyze as analysis
SCRATCH=Path(__file__).resolve().parents[2]/'.tmp'


def temporary():return tempfile.TemporaryDirectory(dir=SCRATCH)


class FixedCadence(unittest.TestCase):
    def test_slow_work_does_not_add_five_second_pause(self):
        self.assertEqual(c.next_tick(100,102.4),105)
        self.assertEqual(c.next_tick(100,107.4),110)
    def test_missed_slots_are_skipped_not_replayed(self):
        self.assertEqual(c.next_tick(100,115),120)
        self.assertEqual(c.next_tick(100,130.8),135)
    def test_sampler_uses_absolute_slots_and_closed_projection(self):
        with temporary() as directory:
            root=Path(directory);read=MagicMock(return_value=dict(profile='vision',source=dict(state='RUNNING'),vision=dict(state='AVAILABLE',frame=1,captureAgeMs=400,secret='hidden')))
            sampler=c.ApiSampler(root,read,100)
            sampler.stop.wait=MagicMock(side_effect=[False,True])
            with patch.object(c.time,'monotonic',return_value=102.4),patch.object(c.time,'monotonic_ns',side_effect=[100000000000,102000000000]):sampler.run()
            self.assertIsNone(sampler.error);row=json.loads((root/'collector-api.jsonl').read_text())
            self.assertNotIn('secret',row);self.assertEqual(sampler.count,1)
            self.assertAlmostEqual(sampler.stop.wait.call_args_list[1].args[0],2.6)
    def test_access_failure_is_not_retried(self):
        with temporary() as directory:
            read=MagicMock(side_effect=OSError('private text'));sampler=c.ApiSampler(Path(directory),read,0)
            sampler.run();self.assertEqual(read.call_count,1);self.assertEqual(sampler.error,'OSError')
    def test_sampler_close_joins(self):
        with temporary() as directory:
            s=c.ApiSampler(Path(directory),lambda:None,0);s.thread.start();s.close();self.assertFalse(s.thread.is_alive())


class ClosedCollector(unittest.TestCase):
    def fixture(self):
        models={k:dict(pid=i,cpuQuotaUs=q,cpuPeriodUs=100000) for k,i,q in [('perception',10,280000),('assessment',11,10000)]}
        baseline=dict(processes=models,owners={k:dict(pid=i) for i,k in enumerate(('camera','ingress','exchange'),20)})
        value=dict(processes=models,events=[],selinuxEnforcing=True,freshScopedAvcDenials=0,
            owners={k:dict(MainPID=str(v['pid']),ActiveState='active',NRestarts='0') for k,v in baseline['owners'].items()})
        return value,baseline
    def test_exact_owner_and_quotas_pass(self):c.validate_sample(*self.fixture())
    def test_wrapper_events_fail_closed(self):
        value,base=self.fixture();value['events']=[dict(stage='PROBE')]
        with self.assertRaises(c.h.Error):c.validate_sample(value,base)
    def test_fresh_avc_fails_closed(self):
        value,base=self.fixture();value['freshScopedAvcDenials']=1
        with self.assertRaises(c.h.Error):c.validate_sample(value,base)
    def test_model_restart_rejected(self):
        value,base=self.fixture();value['processes']=json.loads(json.dumps(value['processes']));value['processes']['perception']['pid']+=1
        with self.assertRaises(c.h.Error):c.validate_sample(value,base)
    def test_changed_quota_rejected(self):
        value,base=self.fixture();value['processes']['perception']['cpuQuotaUs']=300000
        with self.assertRaises(c.h.Error):c.validate_sample(value,base)
    def test_duplicate_launch_has_no_second_process(self):
        with temporary() as directory:
            root=Path(directory);(root/'collector-start-intent.json').touch()
            with patch.object(c.subprocess,'Popen') as popen:
                with self.assertRaises(c.h.Error):c.start_collector(root)
                popen.assert_not_called()
    def test_stop_requires_worker_and_ssh_exit_before_return(self):
        with temporary() as directory:
            root=Path(directory);child=MagicMock(pid=23,returncode=0)
            (root/'collector-worker-result.json').write_text(json.dumps(dict(outcome='COLLECTOR_STOPPED',cleanup=dict(ownedGuestSshExited=True))))
            c.stop_collector(root,child);self.assertTrue((root/'collector-exit-confirmed.json').exists());child.wait.assert_called_once_with(timeout=65)
            c.stop_collector(root,child);self.assertTrue((root/'collector.stop').exists())
    def test_failed_stop_cannot_enter_after_phase(self):
        with temporary() as directory:
            root=Path(directory);child=MagicMock(pid=23,returncode=1)
            (root/'collector-worker-result.json').write_text(json.dumps(dict(outcome='NOT_COMPLETE',cleanup=dict(ownedGuestSshExited=True))))
            with self.assertRaises(c.h.Error):c.stop_collector(root,child)
            self.assertFalse((root/'collector-exit-confirmed.json').exists())
    def test_collector_ready_only_after_first_validated_sample_then_stop(self):
        value,base=self.fixture();base['auditCursor']='private-cursor';value.update(cursor='next',auditCursor='next-audit')
        with temporary() as directory:
            root=Path(directory)
            (root/'context.json').write_text(json.dumps(dict(main=dict(packageRoot='/unit/unused'))))
            (root/'collector-stock-start.json').write_text(json.dumps(base))
            def read(*args,**kwargs):
                self.assertFalse((root/'collector-ready.json').exists());(root/'collector.stop').touch();return value
            with patch.object(c,'guest_read',side_effect=read):self.assertEqual(c.collector_worker(root),0)
            self.assertTrue(json.loads((root/'collector-ready.json').read_text())['firstSampleValidated'])
            self.assertEqual(json.loads((root/'collector-worker-result.json').read_text())['samples'],1)
    def test_failed_first_sample_no_ready_and_no_retry(self):
        value,base=self.fixture();base['auditCursor']='private-cursor'
        with temporary() as directory:
            root=Path(directory)
            (root/'context.json').write_text(json.dumps(dict(main=dict(packageRoot='/unit/unused'))))
            (root/'collector-stock-start.json').write_text(json.dumps(base))
            with patch.object(c,'guest_read',side_effect=OSError('private failure')) as read:self.assertEqual(c.collector_worker(root),1)
            read.assert_called_once();self.assertFalse((root/'collector-ready.json').exists())
            self.assertEqual(json.loads((root/'collector-worker-result.json').read_text())['code'],'OSError')


class InterventionBoundary(unittest.TestCase):
    def test_run_has_no_wrapper_preparation_clock_or_signals(self):
        source=Path(c.__file__).read_text();tree=ast.parse(source)
        calls=[ast.unparse(n.func) for n in ast.walk(tree) if isinstance(n,ast.Call)]
        self.assertNotIn('start_clock',calls);self.assertNotIn('guest',calls)
        self.assertNotIn('prepare',calls);self.assertNotIn('os.kill',calls)
        self.assertEqual(c.WAIT_LIMIT,2100);self.assertEqual(c.PHASE_SECONDS,60)
    def test_unchanged_trigger_needs_distinct_old_or_advancing_stale(self):
        trigger=c.Trigger()
        for _ in range(3):self.assertIsNone(trigger.observe(dict(state='AVAILABLE',frame=1,captureAgeMs=900)))
        self.assertIsNone(trigger.observe(dict(state='AVAILABLE',frame=2,captureAgeMs=900)))
        self.assertEqual(trigger.observe(dict(state='AVAILABLE',frame=3,captureAgeMs=900)),'THREE_DISTINCT_OLD_RESULTS')
    def test_guest_extension_is_read_only(self):
        source=Path(c.__file__).with_name('vision_collector_guest.py').read_text();tree=ast.parse(source)
        calls=[ast.unparse(n.func) for n in ast.walk(tree) if isinstance(n,ast.Call)]
        self.assertFalse(any(name.endswith(('.write_text','.write_bytes','.mkdir','.unlink')) for name in calls))
        for verb in ('daemon-reload',"'stop'","'start'",'SIGUSR'):self.assertNotIn(verb,source)


class OfflineComparison(unittest.TestCase):
    def test_api_reads_straddling_phase_boundary_are_excluded(self):
        samples=[dict(beginNs=a,endNs=b,state='AVAILABLE',captureAgeMs=900) for a,b in ((90,110),(110,120),(120,130))]
        value=analysis.window(samples,100,125,[])
        self.assertEqual(value['samples'],1);self.assertEqual(value['oldAvailable'],1)
    def test_empty_phase_has_no_invented_age(self):
        self.assertEqual(analysis.window([],0,60,[])['ageMs'],dict(n=0))
    def test_ui_overlap_is_reported_not_a_causal_verdict(self):
        value=analysis.window([],100,200,[dict(hostBeginNs=50,hostEndNs=150)])
        self.assertTrue(value['coreUiOverlaps']);self.assertTrue(value['ageAfterReadsMayExtendUiInterval'])


if __name__=='__main__':unittest.main()
