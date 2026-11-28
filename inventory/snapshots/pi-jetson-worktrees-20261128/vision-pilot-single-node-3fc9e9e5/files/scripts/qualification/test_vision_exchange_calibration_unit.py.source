#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""One offline matrix: actual Python parser + modeled single Gateway slot."""
import argparse
from contextlib import ExitStack, nullcontext
import json
from pathlib import Path
import socket
import subprocess
import threading
import time
import types
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import test_vision_exchange_post_boundary as prior
from vision_exchange_calibration_unit import CalibrationSplit, acquire

original=prior.original
p=prior.p
transport=prior.transport
FACTS=[]


class Pause:
    def __init__(self,boundary):
        self.boundary=boundary;self.entered=threading.Event();self.cancel=threading.Event()
        self.begin=self.end=None

    def wait(self):
        self.begin=time.monotonic_ns();self.entered.set()
        original.require(not self.cancel.wait(.300),'UNIT_PAUSE_CANCELLED')
        self.end=time.monotonic_ns()

    @property
    def milliseconds(self):return (self.end-self.begin)/1e6


class SlotWire(prior.MemoryWire):
    """No TLS/socket; mirrors VissServer's single non-waiting admission rule."""
    def __init__(self,owner):
        super().__init__(owner.remote);self.owner=owner;self.admitted=False

    def __exit__(self,*args):
        super().__exit__(*args)
        if self.admitted:self.owner.slot.release()

    def sendall(self,raw):
        method,target,_=raw.split(b'\r\n',1)[0].decode('ascii').split(' ')
        self.admitted=self.owner.slot.acquire(blocking=False)
        self.owner.attempts.append((method,self.admitted))
        if not self.admitted:
            # RejectUpgrade(403) is deliberately not the typed Vision DTO.
            self.buffer=b'HTTP/1.1 403 Forbidden\r\nContent-Type: text/plain\r\nContent-Length: 6\r\nConnection: close\r\n\r\ndenied'
            return
        super().sendall(raw)
        if method=='GET' and self.owner.pause and self.owner.pause.boundary=='ON_WIRE':
            frame=int(parse_qs(urlsplit(target).query)['frame'][0])
            if frame==3:self.owner.pause.wait()


class SlotTransport(prior.OriginalTransportAdapter):
    def __init__(self,remote,age,*,gate=True):
        super().__init__(remote);self.age=age;self.gate=gate;self.wire_lock=threading.Lock();self.slot=threading.Lock()
        self.pause=None;self.attempts=[];self.post_deadlines=[]

    def client(self,deadline):
        def wrap(tcp,*,server_hostname):
            original.require(tcp.owner is self and server_hostname=='127.0.0.1','UNIT_TLS_NAME_CHANGED')
            wire=SlotWire(self);self.wires.append(wire);return wire
        g=transport.Gateway(types.SimpleNamespace(wrap_socket=wrap));g.deadline=deadline;return g

    def locked(self,deadline):return acquire(self.wire_lock,deadline) if self.gate else nullcontext()

    def context(self,source,epoch,frame,deadline):
        with self.locked(deadline):
            value=self.client(deadline).context(source,epoch,frame);received=self.age()
        if frame==3 and self.pause and self.pause.boundary=='AFTER_SLOT_RELEASE':
            original.require(not self.slot.locked(),'UNIT_EXPECTED_RELEASED_SLOT')
            self.pause.wait()
        p.require(time.monotonic()<deadline,'EXCHANGE_DEADLINE')
        return value,received

    def publish(self,value,deadline):
        with self.locked(deadline):
            self.post_deadlines.append(deadline)
            return self.client(deadline).publish(value)


class Case:
    def __init__(self,fixtures,split,gate):
        self.f=fixtures;self.age=prior.split.ManualClock();self.remote=prior.RemoteContractModel(fixtures,self.age)
        self.transport=SlotTransport(self.remote,self.age,gate=gate)
        self.broker=CalibrationSplit(fixtures.uid(2),fixtures.uid(1),fixtures.uid(8),self.transport,age_clock=self.age,split=split)
        self.responses={};self.errors={};self.threads=[]

    def publish(self,role,value,deadline=None):
        return self.broker.request(role,dict(schemaVersion=1,operation='publish',exchangeEpoch=self.broker.live.epoch,
            payloadBytes=len(p.dumps(value))),value,deadline=deadline)

    def seed(self,n=2,sequence=1):
        raw=self.f.raw(n,sequence)
        original.require(self.publish('perception-publish',raw)[0]['state']=='ACCEPTED','UNIT_SEED_FAILED');return raw

    def assessment(self,raw,sequence=1):return prior.split.Harness.assessment(self,raw,sequence)

    @property
    def fixtures(self):return self.f

    def context(self,raw):
        return self.broker.request('context-read',dict(schemaVersion=1,operation='context',exchangeEpoch=self.broker.live.epoch,
            binding=raw['binding'],frame=raw['frames'][-1]))

    def capture_status(self):
        return self.broker.request('perception-publish',dict(schemaVersion=1,operation='status',binding=self.f.binding(),
            frames=[self.f.frame(3),self.f.frame(4)]))

    def start_hold(self,boundary):
        self.transport.pause=Pause(boundary);self.spawn('calibration',self.capture_status)
        original.require(self.transport.pause.entered.wait(1),'UNIT_GET_DID_NOT_ENTER')
        return self.transport.pause

    def spawn(self,name,fn):
        def run():
            try:self.responses[name]=fn()
            except Exception as error:self.errors[name]=error
        thread=threading.Thread(target=run,name='calibration-unit-'+name,daemon=True)
        self.threads.append(thread);thread.start();return thread

    def join(self):
        for thread in self.threads:thread.join(3)
        original.require(not any(t.is_alive() for t in self.threads),'UNIT_THREADS_REMAIN')

    def assessment_cycle(self,raw,deadline=None):
        start=time.monotonic_ns();context=self.context(raw);context_done=time.monotonic_ns()
        original.require(context[0]['state']=='CONTEXT' and context[1]['frame']==raw['frames'][-1],'UNIT_CONTEXT_MISMATCH')
        response=self.publish('assessment-publish',self.assessment(raw),deadline)
        return dict(start=start,contextDone=context_done,ack=time.monotonic_ns(),response=response[0]['state'])

    def cleanup(self):
        if self.transport.pause:self.transport.pause.cancel.set()
        self.join();self.broker.close()
        original.require(not any(lock.locked() for lock in (self.broker.serial,self.transport.wire_lock,self.transport.slot))
            and all(c.closed for c in self.transport.tcp+self.transport.wires),'UNIT_CLEANUP_FAILED')


def measurements(pause,cycle):
    return dict(holdMs=round(pause.milliseconds,3),contextMs=round((cycle['contextDone']-cycle['start'])/1e6,3),
        contextToPostAckMs=round((cycle['ack']-cycle['contextDone'])/1e6,3),contextThroughPostAckMs=round((cycle['ack']-cycle['start'])/1e6,3),
        ackBeforeHoldEnd=cycle['ack']<pause.end)


class Matrix(unittest.TestCase):
    def setUp(self):
        self.stack=ExitStack();self.addCleanup(self.stack.close)
        self.f=original.load_product()[-1]
        def forbidden(*args,**kwargs):raise AssertionError('UNIT_EXTERNAL_OPERATION_FORBIDDEN')
        for target,name in ((socket,'socket'),(socket,'create_connection'),(subprocess,'Popen')):
            self.stack.enter_context(patch.object(target,name,side_effect=forbidden))

    def case(self,split=True,gate=True):
        case=Case(self.f,split,gate)
        self.stack.enter_context(patch.object(transport,'socket',types.SimpleNamespace(create_connection=case.transport.connect)))
        self.addCleanup(case.cleanup);return case

    def test_stock_serial_wait_after_slot_was_released(self):
        c=self.case(split=False);raw=c.seed();hold=c.start_hold('AFTER_SLOT_RELEASE')
        self.assertFalse(c.transport.slot.locked())
        cycle=c.assessment_cycle(raw);c.join();self.assertFalse(c.errors)
        m=measurements(hold,cycle);self.assertFalse(m['ackBeforeHoldEnd']);self.assertGreater(m['contextMs'],200)
        self.assertEqual(cycle['response'],'ACCEPTED');FACTS.append(dict(case='SHARED_LOCK_AFTER_SLOT_RELEASE',**m))

    def test_split_finishes_context_and_ordered_posts_before_unrelated_get_returns(self):
        c=self.case();raw=c.seed();hold=c.start_hold('AFTER_SLOT_RELEASE')
        cycle=c.assessment_cycle(raw);self.assertEqual(cycle['response'],'ACCEPTED')
        next_raw=c.seed(6,2);second=c.assessment(next_raw,2)
        self.assertEqual(c.publish('assessment-publish',second)[0]['state'],'ACCEPTED');second_done=time.monotonic_ns()
        self.assertEqual(c.publish('assessment-publish',second)[0]['reason'],'IDEMPOTENT')
        with self.assertRaisesRegex(p.Invalid,'PRODUCER_REPLAY'):c.publish('assessment-publish',c.assessment(raw,1))
        c.join();self.assertFalse(c.errors);m=measurements(hold,cycle)
        self.assertTrue(m['ackBeforeHoldEnd']);self.assertLess(second_done,hold.end)
        order=[r['producer']['sequence'] for r in c.remote.audit];self.assertEqual(order,[1,2]);self.assertEqual(c.remote.post_attempts,2)
        self.assertEqual(c.broker.live.interpreted,second);self.assertEqual(c.broker.live.raw,next_raw)
        FACTS.append(dict(case='DETACH_READ_ONLY_GET_AFTER_SLOT_RELEASE',**m,secondPostAckBeforeHoldEnd=True,remoteSequences=order,
                          noDuplicateOrReplayPost=True))

    def test_true_inflight_get_moves_wait_to_wire_with_stock_single_slot(self):
        c=self.case();raw=c.seed();hold=c.start_hold('ON_WIRE');self.assertTrue(c.transport.slot.locked())
        deadline=time.monotonic()+1.5;cycle=c.assessment_cycle(raw,deadline);c.join();self.assertFalse(c.errors)
        m=measurements(hold,cycle);self.assertFalse(m['ackBeforeHoldEnd']);self.assertLess(m['contextMs'],50)
        self.assertGreater(m['contextToPostAckMs'],200);self.assertEqual(cycle['response'],'ACCEPTED')
        self.assertEqual(c.transport.post_deadlines,[deadline]);self.assertEqual(c.remote.post_attempts,1)
        FACTS.append(dict(case='SINGLE_SLOT_GENUINELY_BUSY',**m,originalPostDeadlinePreserved=True))

    def test_removing_wire_gate_does_not_buy_acceptance(self):
        c=self.case(gate=False);raw=c.seed();hold=c.start_hold('ON_WIRE')
        self.assertEqual(c.context(raw)[0]['state'],'CONTEXT')
        with self.assertRaisesRegex(p.Invalid,'GATEWAY_RESPONSE_INVALID'):c.publish('assessment-publish',c.assessment(raw))
        denied_before_release=time.monotonic_ns();c.join();self.assertFalse(c.errors)
        self.assertLess(denied_before_release,hold.end)
        self.assertEqual([a for a in c.transport.attempts if a[0]=='POST'],[('POST',False)])
        self.assertEqual(c.remote.post_attempts,0);self.assertIsNone(c.broker.live.interpreted)
        FACTS.append(dict(case='UNGUARDED_POST_WHILE_GATEWAY_BUSY',modeledHttpStatus=403,admissions=0,noRetry=True,noLocalCommit=True))

    def test_wait_never_extends_original_post_deadline(self):
        c=self.case();raw=c.seed();hold=c.start_hold('ON_WIRE');deadline=time.monotonic()+.075
        with self.assertRaisesRegex(p.Invalid,'EXCHANGE_DEADLINE'):c.publish('assessment-publish',c.assessment(raw),deadline)
        expired=time.monotonic_ns();c.join();self.assertLess(expired,hold.end);self.assertFalse(c.errors)
        self.assertEqual(c.transport.post_deadlines,[]);self.assertEqual(c.remote.post_attempts,0)
        FACTS.append(dict(case='POST_DEADLINE_BEFORE_WIRE_ADMISSION',remainingBudgetMs=75,postAttempts=0,noBudgetReset=True))

    def test_late_calibration_does_not_refresh_expired_rows(self):
        c=self.case();c.seed();c.start_hold('AFTER_SLOT_RELEASE');c.age.advance(1.001);c.join()
        self.assertRegex(str(c.errors['calibration']),'CONTEXT_CAPTURE_EXPIRED');self.assertFalse(c.broker.live.contexts)
        self.assertIsNone(c.broker.live.raw)
        FACTS.append(dict(case='EXPIRED_WIRE_CONTEXT_NOT_REVIVED',ageSeconds=1.001,lateRowsNotMerged=True))

    def test_detach_discards_late_get_and_starts_no_second_fetch(self):
        c=self.case();c.seed();c.start_hold('AFTER_SLOT_RELEASE');attempts=len(c.transport.attempts)
        c.broker.close();c.join()
        self.assertRegex(str(c.errors['calibration']),'EXCHANGE_DETACHED');self.assertFalse(c.broker.live.contexts)
        self.assertEqual(len(c.transport.attempts),attempts)
        FACTS.append(dict(case='DETACHED_SOURCE_DISCARDS_LATE_GET',lateRowsNotMerged=True,noNextGet=True))


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--records',type=Path,required=True);a=parser.parse_args();target=a.records.resolve()
    original.require(original.ROOT in target.parents and target.parts[:3]==('/','Volumes','SDV-Dev'),'UNIT_EVIDENCE_SSD_REQUIRED')
    original.require(not target.exists(),'UNIT_CASE_EXISTS_RECONCILE');target.mkdir(mode=0o700)
    paths=[*(original.PLATFORM/name for name in original.PRODUCTION_FILES),*(prior.GATEWAY/name for name in prior.CPP_FILES)]
    pins={str(path):original.digest(path) for path in paths}
    original.atomic(target/'intent.json',dict(noVm=True,noBuild=True,noNetwork=True,noProductEdits=True,delayMs=300,
        sourceHashes=pins,gatewayAdmission='STOCK_SINGLE_SLOT_CONTRACT_MODEL',actualPythonTransport=True))
    result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Matrix))
    unchanged=all(original.digest(path)==pins[str(path)] for path in paths)
    data=dict(outcome='PASS_OFFLINE_CALIBRATION_POST_BOUNDARY' if result.wasSuccessful() and unchanged else 'NOT_COMPLETE',
        tests=result.testsRun,failures=len(result.failures),errors=len(result.errors),productSourcesUnchanged=unchanged,cases=FACTS)
    original.atomic(target/'result.json',data);print(json.dumps(data),flush=True)
    return 0 if data['outcome'].startswith('PASS_') else 1


if __name__=='__main__':raise SystemExit(main())
