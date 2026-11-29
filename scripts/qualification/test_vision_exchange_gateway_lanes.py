#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Offline, in-memory proof of one admitted GET and one admitted POST.

The production Python transport/parser and Exchange validators run unchanged.
Gateway admission/response I/O are modeled; this is not a new product server.
"""
import argparse
from contextlib import ExitStack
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

import test_vision_exchange_calibration_unit as base
from vision_exchange_calibration_unit import acquire

original=base.original
p=base.p
FACTS=[]


class LaneWire(base.prior.MemoryWire):
    def __init__(self,owner,peer):
        super().__init__(owner.remote);self.owner=owner;self.peer=peer;self.slot=None

    def __exit__(self,*args):
        super().__exit__(*args)
        if self.slot is not None:self.slot.release()

    def sendall(self,raw):
        method,target,version=raw.split(b'\r\n',1)[0].decode('ascii').split(' ')
        path=urlsplit(target).path
        original.require(version=='HTTP/1.1' and (method,path) in (('GET','/vision/v1/context'),('POST','/vision/v1/results')),
                         'UNIT_CLOSED_ROUTE_CHANGED')
        slot=self.owner.slots[method]
        denied='PEER' if self.peer!='SELECTED' else 'BUSY' if not slot.acquire(blocking=False) else None
        if denied:
            self.owner.attempts.append(dict(method=method,denied=denied,http=403))
            self.buffer=b'HTTP/1.1 403 Forbidden\r\nContent-Type: text/plain\r\nContent-Length: 6\r\nConnection: close\r\n\r\ndenied'
            return
        self.slot=slot
        # Shared result state is still serialized; only the response lifetime
        # is independent. Simulate a pending async write, not a stalled event loop.
        with self.owner.state_lock:
            super().sendall(raw)
            status=int(self.buffer.split(b' ',2)[1]);row=dict(method=method,http=status,denied=None)
            if method=='POST':row['getActiveAtAdmission']=self.owner.slots['GET'].locked() and slot is not self.owner.slots['GET']
            self.owner.attempts.append(row)
        if method=='GET' and self.owner.pause and int(parse_qs(urlsplit(target).query)['frame'][0])==3:self.owner.pause.wait()
        if method=='POST' and self.owner.post_pause:
            pause=self.owner.post_pause;self.owner.post_pause=None;pause.wait()


class LaneTransport(base.prior.OriginalTransportAdapter):
    def __init__(self,remote,age,*,split=True):
        super().__init__(remote);self.age=age
        read_slot=threading.Lock();self.slots={'GET':read_slot,'POST':threading.Lock() if split else read_slot}
        self.gates={method:threading.Lock() for method in self.slots};self.state_lock=threading.Lock()
        self.pause=self.post_pause=None;self.attempts=[];self.post_deadlines=[];self.get_deadlines=[]

    def client(self,deadline,peer='SELECTED'):
        def wrap(tcp,*,server_hostname):
            original.require(tcp.owner is self and server_hostname=='127.0.0.1','UNIT_TLS_NAME_CHANGED')
            wire=LaneWire(self,peer);self.wires.append(wire);return wire
        g=base.transport.Gateway(types.SimpleNamespace(wrap_socket=wrap));g.deadline=deadline;return g

    def context(self,source,epoch,frame,deadline):
        with acquire(self.gates['GET'],deadline):
            self.get_deadlines.append(deadline)
            return self.client(deadline).context(source,epoch,frame),self.age()

    def publish(self,value,deadline):
        with acquire(self.gates['POST'],deadline):
            self.post_deadlines.append(deadline)
            return self.client(deadline).publish(value)


class LaneCase(base.Case):
    def __init__(self,fixtures,split):
        super().__init__(fixtures,True,True)
        self.transport=LaneTransport(self.remote,self.age,split=split);self.broker.gateway=self.transport
        self.post_holds=[]

    def warm_next(self):
        raw=self.f.raw(6,2)
        for frame in raw['frames']:
            header,_=self.broker.request('context-read',dict(schemaVersion=1,operation='context',exchangeEpoch=self.broker.live.epoch,
                binding=raw['binding'],frame=frame))
            original.require(header['state']=='CONTEXT','UNIT_WARM_CONTEXT_FAILED')
        return raw

    def commit_raw(self,raw):
        original.require(self.publish('perception-publish',raw)[0]['state']=='ACCEPTED','UNIT_RAW_COMMIT_FAILED')

    def arm_post(self):
        hold=base.Pause('POST_ACK_ON_WIRE');self.transport.post_pause=hold;self.post_holds.append(hold);return hold

    def posts(self):return [row for row in self.transport.attempts if row['method']=='POST']

    def sequences(self):return [row['producer']['sequence'] for row in self.remote.audit]

    def cleanup(self):
        if self.transport.pause:self.transport.pause.cancel.set()
        for hold in self.post_holds:hold.cancel.set()
        self.join();self.broker.close()
        locks=[self.broker.serial,self.transport.state_lock,*self.transport.gates.values(),*self.transport.slots.values()]
        original.require(not any(lock.locked() for lock in locks) and all(c.closed for c in self.transport.tcp+self.transport.wires),
                         'UNIT_LANES_CLEANUP_FAILED')


class Matrix(unittest.TestCase):
    def setUp(self):
        self.stack=ExitStack();self.addCleanup(self.stack.close);self.f=original.load_product()[-1]
        def forbidden(*args,**kwargs):raise AssertionError('UNIT_EXTERNAL_OPERATION_FORBIDDEN')
        for target,name in ((socket,'socket'),(socket,'create_connection'),(subprocess,'Popen')):
            self.stack.enter_context(patch.object(target,name,side_effect=forbidden))

    def case(self,split=True):
        c=LaneCase(self.f,split)
        self.stack.enter_context(patch.object(base.transport,'socket',types.SimpleNamespace(create_connection=c.transport.connect)))
        self.addCleanup(c.cleanup);return c

    def test_two_posts_confirm_while_get_slot_remains_active(self):
        c=self.case();raw=c.seed();second_raw=c.warm_next();hold=c.start_hold('ON_WIRE')
        self.assertTrue(c.transport.slots['GET'].locked())
        deadline=time.monotonic()+2;cycle=c.assessment_cycle(raw,deadline)
        self.assertEqual(cycle['response'],'ACCEPTED');self.assertTrue(c.transport.slots['GET'].locked())
        c.commit_raw(second_raw);second=c.assessment(second_raw,2)
        self.assertEqual(c.publish('assessment-publish',second)[0]['state'],'ACCEPTED');second_done=time.monotonic_ns()
        c.join();self.assertFalse(c.errors);m=base.measurements(hold,cycle)
        self.assertTrue(m['ackBeforeHoldEnd']);self.assertLess(second_done,hold.end)
        self.assertEqual(c.publish('assessment-publish',second)[0]['reason'],'IDEMPOTENT')
        with self.assertRaisesRegex(p.Invalid,'PRODUCER_REPLAY'):c.publish('assessment-publish',c.assessment(raw,1))
        self.assertEqual(c.sequences(),[1,2]);self.assertEqual(c.remote.post_attempts,2)
        self.assertTrue(all(row['http']==202 and row['getActiveAtAdmission'] for row in c.posts()))
        self.assertEqual(c.transport.post_deadlines[0],deadline)
        self.assertEqual(*c.transport.get_deadlines[-2:])  # both frames use one GET request budget
        FACTS.append(dict(case='TWO_CONFIRMED_POSTS_DURING_ACTIVE_GET',**m,secondAckBeforeGetRelease=True,
            secondAckFromFirstContextMs=round((second_done-cycle['start'])/1e6,3),http=[202,202],postOrder=c.sequences(),
            getSlotActiveAtBothAdmissions=True,originalDeadline=True,duplicateAndReplayNoWirePost=True))

    def test_stock_single_slot_control_rejects_same_post(self):
        c=self.case(split=False);raw=c.seed();c.start_hold('ON_WIRE')
        self.assertEqual(c.context(raw)[0]['state'],'CONTEXT')
        with self.assertRaisesRegex(p.Invalid,'GATEWAY_RESPONSE_INVALID'):c.publish('assessment-publish',c.assessment(raw))
        c.join();self.assertFalse(c.errors);self.assertEqual(c.posts(),[dict(method='POST',denied='BUSY',http=403)])
        self.assertIsNone(c.broker.live.interpreted);self.assertEqual(c.sequences(),[])
        FACTS.append(dict(case='STOCK_SHARED_SLOT_CONTROL',modeledHttp=403,postAdmitted=False))

    def test_each_lane_remains_bounded_and_checks_peer(self):
        c=self.case();raw=c.seed();c.start_hold('ON_WIRE');post_hold=c.arm_post();value=c.assessment(raw)
        c.spawn('post',lambda:c.publish('assessment-publish',value));self.assertTrue(post_hold.entered.wait(1))
        self.assertTrue(all(lock.locked() for lock in c.transport.slots.values()))
        for method,peer in (('GET','SELECTED'),('POST','SELECTED'),('GET','OTHER'),('POST','OTHER')):
            g=c.transport.client(time.monotonic()+2,peer)
            with self.assertRaisesRegex(p.Invalid,'GATEWAY_RESPONSE_INVALID'):
                if method=='GET':g.context(raw['binding']['sourceId'],raw['binding']['sourceEpoch'],raw['frames'][-1]['frame'])
                else:g.publish(value)
        c.join();self.assertFalse(c.errors);self.assertEqual(c.sequences(),[1]);self.assertEqual(c.remote.post_attempts,1)
        self.assertEqual([(row['method'],row['denied']) for row in c.transport.attempts if row['denied']],
                         [('GET','BUSY'),('POST','BUSY'),('GET','PEER'),('POST','PEER')])
        FACTS.append(dict(case='ONE_SLOT_PER_METHOD',sameMethodRejected=True,otherPeerRejectedBothMethods=True,maximumActiveSessions=2))

    def test_expired_post_waiting_for_post_slot_never_reaches_wire(self):
        c=self.case();raw=c.seed();next_raw=c.warm_next();hold=c.arm_post()
        c.spawn('post1',lambda:c.publish('assessment-publish',c.assessment(raw)));self.assertTrue(hold.entered.wait(1))
        end=time.monotonic()+.075
        with self.assertRaisesRegex(p.Invalid,'EXCHANGE_DEADLINE'):c.transport.publish(c.assessment(next_raw,99),end)
        rejected=time.monotonic_ns();self.assertEqual(len(c.transport.post_deadlines),1)
        next_started=threading.Event()
        def next_post():
            next_started.set();c.commit_raw(next_raw)
            return c.publish('assessment-publish',c.assessment(next_raw,2))
        waiting=c.spawn('post2',next_post);self.assertTrue(next_started.wait(1));self.assertTrue(waiting.is_alive())
        self.assertEqual(c.sequences(),[1]);self.assertEqual(c.remote.post_attempts,1)
        c.join();self.assertFalse(c.errors);self.assertLess(rejected,hold.end)
        self.assertEqual(c.responses['post2'][0]['state'],'ACCEPTED');self.assertEqual(c.sequences(),[1,2]);self.assertEqual(c.remote.post_attempts,2)
        FACTS.append(dict(case='POST_SLOT_WAIT_RESPECTS_ORIGINAL_DEADLINE',budgetMs=75,expiredPostWireAttempts=0,
            laterPublicationDidNotOvertake=True,acceptedSequences=c.sequences()))

    def test_late_ack_does_not_replay_an_already_admitted_post(self):
        c=self.case();raw=c.seed();next_raw=c.warm_next();c.start_hold('ON_WIRE');post_hold=c.arm_post()
        deadline=time.monotonic()+.075
        with self.assertRaisesRegex(p.Invalid,'GATEWAY_DEADLINE'):c.publish('assessment-publish',c.assessment(raw),deadline)
        self.assertIsNotNone(post_hold.end);self.assertEqual(c.sequences(),[1]);self.assertIsNone(c.broker.live.interpreted)
        c.commit_raw(next_raw);self.assertEqual(c.publish('assessment-publish',c.assessment(next_raw,2))[0]['state'],'ACCEPTED')
        c.join();self.assertFalse(c.errors);self.assertEqual(c.sequences(),[1,2]);self.assertEqual(c.remote.post_attempts,2)
        self.assertEqual(c.transport.post_deadlines[0],deadline)
        FACTS.append(dict(case='ACK_AFTER_DEADLINE_NOT_REPLAYED',firstRemoteAdmission=True,firstLocalCommit=False,
            originalDeadline=True,acceptedSequences=c.sequences(),postAttempts=2))

    def test_post_cannot_skip_its_own_missing_context(self):
        c=self.case();raw=c.seed();hold=c.start_hold('ON_WIRE')
        key=p.digest(dict(binding=raw['binding'],frame=raw['frames'][-1]))
        with c.broker.serial:del c.broker.live.contexts[key]
        cycle=c.assessment_cycle(raw);c.join();self.assertFalse(c.errors);m=base.measurements(hold,cycle)
        self.assertFalse(m['ackBeforeHoldEnd']);self.assertGreater(m['contextMs'],200)
        self.assertEqual(c.sequences(),[1]);self.assertEqual(c.posts()[0]['http'],202)
        FACTS.append(dict(case='OWN_CONTEXT_MISS_STILL_WAITS_FOR_GET_LANE',**m,authenticatedExactContextRequired=True))


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--records',type=Path,required=True);a=parser.parse_args();target=a.records.resolve()
    original.require(original.ROOT in target.parents and target.parts[:3]==('/','Volumes','SDV-Dev'),'UNIT_EVIDENCE_SSD_REQUIRED')
    original.require(not target.exists(),'UNIT_CASE_EXISTS_RECONCILE');target.mkdir(mode=0o700)
    paths=[*(original.PLATFORM/name for name in original.PRODUCTION_FILES),*(base.prior.GATEWAY/name for name in base.prior.CPP_FILES),
           Path(__file__).with_name('test_vision_exchange_calibration_unit.py'),Path(__file__).with_name('vision_exchange_calibration_unit.py')]
    pins={str(path):original.digest(path) for path in paths}
    original.atomic(target/'intent.json',dict(noVm=True,noBuild=True,noNetwork=True,noProductEdits=True,configuredHoldMs=300,
        gatewayAdmission='TEST_ONLY_ONE_GET_ONE_POST',productionPythonTransport=True,sourceHashes=pins))
    result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Matrix))
    unchanged=all(original.digest(path)==pins[str(path)] for path in paths)
    data=dict(outcome='PASS_OFFLINE_GATEWAY_METHOD_SLOTS' if result.wasSuccessful() and unchanged else 'NOT_COMPLETE',
        tests=result.testsRun,failures=len(result.failures),errors=len(result.errors),productSourcesUnchanged=unchanged,cases=FACTS)
    original.atomic(target/'result.json',data);print(json.dumps(data),flush=True)
    return 0 if data['outcome'].startswith('PASS_') else 1


if __name__=='__main__':raise SystemExit(main())
