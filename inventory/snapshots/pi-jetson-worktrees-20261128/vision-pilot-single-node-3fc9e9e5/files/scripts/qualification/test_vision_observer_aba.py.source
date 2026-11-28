# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
import ast
import json
from pathlib import Path
import signal
import sys
import types
import unittest
from unittest.mock import patch

HERE=Path(__file__).parent
sys.path.insert(0,str(HERE))
import vision_observer_aba as aba
import vision_stage_gate_probe as gate
import vision_stage_gate_guest as guest_gate


class RecordingGate(unittest.TestCase):
    def setUp(self):
        self.written=[];self.handlers={}
        source=gate.compose((HERE/'vision_stage_probe.py').read_bytes()).decode()
        tree=ast.parse(source);tree.body.pop()  # Unit load only, never launch a service.
        self.namespace={'__name__':'fixture'}
        with patch.object(sys,'argv',['probe.py','camera']),patch.object(signal,'signal',side_effect=lambda n,f:self.handlers.setdefault(n,f)):
            exec(compile(tree,'<unit-gated-probe>','exec'),self.namespace)

    def call(self,stage='RAW',**values):
        with patch.object(self.namespace['os'],'write',side_effect=lambda fd,b:self.written.append(b)):
            self.namespace['emit'](stage,**values)

    def toggle(self,enabled):
        with patch.object(self.namespace['os'],'write') as write:
            self.handlers[signal.SIGUSR1 if enabled else signal.SIGUSR2](signal.SIGUSR1 if enabled else signal.SIGUSR2,None)
            write.assert_not_called()

    def decoded(self):return [json.loads(v[7:]) for v in self.written]

    def test_off_has_only_one_initial_ack_and_no_hot_path_writes(self):
        self.call('PROBE',frame=-1,role=0)
        for _ in range(100):self.call(frame=5,totalMs=10)
        self.assertEqual(len(self.written),1);self.assertEqual(self.namespace['COUNT'],0)
        self.assertEqual(self.decoded()[0]['enabled'],False)

    def test_aba_ack_generations_and_diagnostic_budget_not_reset(self):
        self.call('PROBE',frame=-1,role=0);self.toggle(True);self.call(frame=5,totalMs=10)
        self.toggle(False);self.call(frame=6,totalMs=11);self.call(frame=7,totalMs=12)
        rows=self.decoded()
        self.assertEqual([(v['generation'],v['enabled']) for v in rows if v['stage']=='PROBE'],[(0,False),(1,True),(2,False)])
        self.assertEqual([v['frame'] for v in rows if v['stage']=='RAW'],[5])
        self.assertEqual(self.namespace['COUNT'],1)

    def test_gate_never_adds_payload_or_exception_text(self):
        self.call('PROBE',frame=-1,role=0);self.toggle(True)
        self.call(secret='do-not-log');self.call('UNKNOWN',frame=5)
        self.assertNotIn('do-not-log',str(self.written))
        self.assertEqual(len(self.written),1)

    def test_disabled_hot_path_does_not_touch_files_clock_or_locks(self):
        self.call('PROBE',frame=-1,role=0)
        with patch.object(self.namespace['time'],'monotonic_ns',side_effect=AssertionError('clock called')),patch.object(self.namespace['os'],'write',side_effect=AssertionError('I/O called')):
            self.namespace['emit']('RAW',frame=1,totalMs=10)

    def test_wrappers_return_original_objects_and_original_errors_in_both_phases(self):
        result=object();failure=RuntimeError('unit sentinel')
        class Camera:
            def admit(self,metadata,payload):
                if payload==b'bad':raise failure
                return result
            def take_pair(self):return None
        fake=types.ModuleType('aos_camera_access.core');fake.CameraAccess=Camera
        with patch.dict(sys.modules,{'aos_camera_access.core':fake}):self.namespace['camera']()
        value=Camera()
        for enabled in (False,True,False):
            if enabled!=self.namespace['_gate_enabled']:self.toggle(enabled)
            with patch.object(self.namespace['os'],'write',side_effect=lambda fd,b:self.written.append(b)):
                self.assertIs(value.admit({'frame':5},b'ok'),result)
                self.assertIsNone(value.take_pair())
                with self.assertRaises(RuntimeError) as caught:value.admit({'frame':5},b'bad')
                self.assertIs(caught.exception,failure)

    def test_composition_preserves_original_functions_except_emit(self):
        source=(HERE/'vision_stage_probe.py').read_bytes();old=ast.parse(source)
        new=ast.parse(gate.compose(source))
        original={n.name:ast.dump(n,include_attributes=False) for n in old.body if isinstance(n,ast.FunctionDef) and n.name!='emit'}
        composed={n.name:ast.dump(n,include_attributes=False) for n in new.body if isinstance(n,ast.FunctionDef) and n.name in original}
        self.assertEqual(original,composed)

    def test_changed_entry_is_rejected(self):
        with self.assertRaises(ValueError):gate.compose(b'print(1)')


class ThresholdAndPhase(unittest.TestCase):
    def old(self,frame,age=800):return dict(state='AVAILABLE',captureAgeMs=age,frame=frame)
    def test_old_trigger_requires_three_distinct_results(self):
        t=aba.Trigger()
        self.assertIsNone(t.observe(self.old(1)))
        self.assertIsNone(t.observe(self.old(1)))
        self.assertIsNone(t.observe(self.old(2)))
        self.assertEqual(t.observe(self.old(3)),'THREE_DISTINCT_OLD_RESULTS')
    def test_fresh_result_resets_the_old_streak(self):
        t=aba.Trigger();t.observe(self.old(1));t.observe(self.old(2));t.observe(self.old(3,400))
        self.assertIsNone(t.observe(self.old(4)))
    def test_stale_trigger_requires_advancing_camera_and_exact_reason(self):
        t=aba.Trigger()
        def sample(frame,reason='RESULT_STALE'):return dict(state='UNAVAILABLE',reason=reason,cameraFrame=frame,captureAgeMs=None)
        for _ in range(3):self.assertIsNone(t.observe(sample(1)))
        self.assertIsNone(t.observe(sample(2)))
        self.assertEqual(t.observe(sample(3)),'SUSTAINED_RESULT_STALE_CAMERA_ADVANCES')
        t=aba.Trigger()
        for i in range(3):self.assertIsNone(t.observe(sample(i,'SOURCE_UNAVAILABLE')))
    def test_invalid_age_is_not_reinterpreted(self):
        with self.assertRaises(aba.h.Error):aba.Trigger().observe(self.old(1,1001))
    def test_no_trigger_is_inconclusive_at_35min_and_no_timer_reset(self):
        p=aba.Phases(10)
        self.assertIsNone(p.due(2109));self.assertEqual(p.due(2110),'NO_TRIGGER')
        p.confirmed(1,100)
        self.assertIsNone(p.due(159.9));self.assertEqual(p.due(160),'OFF')
        p.confirmed(2,170)
        self.assertEqual(p.due(230),'COMPLETE');self.assertEqual(p.began,10)
    def test_duplicate_or_out_of_order_transition_fails_closed(self):
        p=aba.Phases(0)
        with self.assertRaises(aba.h.Error):p.confirmed(2,1)
        p.confirmed(1,1)
        with self.assertRaises(aba.h.Error):p.confirmed(1,2)
    def test_ack_requires_all_three_exact_roles_generation_and_state(self):
        rows=[dict(stage='PROBE',generation=1,enabled=True,role=i) for i in range(3)]
        self.assertFalse(aba.acknowledged(rows[:2],1,True))
        self.assertTrue(aba.acknowledged(rows,1,True))
        self.assertFalse(aba.acknowledged(rows,2,False))


class GateOneShotControl(unittest.TestCase):
    def test_partial_signal_operation_cannot_be_replayed(self):
        owners=dict(camera=11,ingress=12,exchange=13)
        class PrivateState:
            def __init__(self):self.value=dict(owners=owners,generation=0,enabled=False,killOption='--kill-who=main',auditCursor='cursor')
            def __truediv__(self,name):return self
            def read_bytes(self):return json.dumps(self.value).encode()
            def write_text(self,source):self.value=json.loads(source)
        state=PrivateState();calls=[]
        def failed_call(args):calls.append(args);raise AssertionError('closed unit failure')
        with patch.multiple(guest_gate,ROOT=state,check=lambda:None,json=json,UNITS=dict(camera='c',ingress='i',exchange='e'),
                            properties=lambda unit:dict(MainPID=str(dict(c=11,i=12,e=13)[unit])),call=failed_call,create=True),patch.object(guest_gate,'gate_snapshot',return_value=owners):
            with self.assertRaises(AssertionError):guest_gate.switch_gate(True,0)
            self.assertEqual(state.value['attemptedGeneration'],1)
            with self.assertRaisesRegex(AssertionError,'GATE_PREVIOUS_OPERATION_UNRECONCILED'):guest_gate.switch_gate(True,0)
        self.assertEqual(len(calls),1)


if __name__=='__main__':unittest.main()
