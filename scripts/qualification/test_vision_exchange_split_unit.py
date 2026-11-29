#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""One isolated split-lock prototype matrix. No product edits or live work."""
import argparse
import copy
import hashlib
import json
from pathlib import Path
import socket
import subprocess
import sys
import threading
import time
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).parent))
import test_vision_exchange_lock as original
for parent in ('camera-access/src','camera-access/shared'):sys.path.insert(0,str(original.PLATFORM/parent))
from vision_exchange_split_unit import SplitExchangePrototype
from vision_common import protocol as p

FACTS=[]
CLEANUPS=[]


class ManualClock:
    def __init__(self,value=100.):self.value=value
    def __call__(self):return self.value
    def advance(self,seconds):self.value+=seconds


class GatewayFixture:
    """Memory Gateway. Each call receives its own immutable request deadline."""
    def __init__(self,fixtures):
        self.fixtures=fixtures;self.entered=threading.Event();self.release=threading.Event();self.abort=threading.Event()
        self.block_context=None;self.block_post=None;self.delay=None;self.trace=[];self.posts=[];self.accept_before_ack=False
    def arm(self,*,context=None,post=None,delay=None,accept_before_ack=False):
        self.block_context=context;self.block_post=post;self.delay=delay;self.accept_before_ack=accept_before_ack
        self.entered.clear();self.release.clear()
    def pause(self,row):
        row['beginNs']=time.monotonic_ns();self.entered.set()
        if self.delay is None:
            while not self.release.wait(.01):
                original.require(not self.abort.is_set(),'UNIT_RPC_CANCELLED')
                original.require((time.monotonic_ns()-row['beginNs'])/1e9<2,'UNIT_RELEASE_NOT_SIGNALED')
        else:original.require(not self.abort.wait(self.delay),'UNIT_RPC_CANCELLED')
        row['endNs']=time.monotonic_ns()
    def context(self,source,epoch,frame,*,deadline):
        row=dict(kind='CONTEXT',frame=frame,deadline=deadline);self.trace.append(row)
        if frame==self.block_context:self.pause(row)
        template=self.fixtures.ExchangeTests();template.known=True
        value=template.context(source,epoch,frame);value['binding'].update(sourceId=source,sourceEpoch=epoch)
        return value
    def publish(self,value,*,deadline):
        p.assessment(value)
        row=dict(kind='POST',sequence=value['producer']['sequence'],frame=value['frames'][-1]['frame'],deadline=deadline);self.trace.append(row)
        block=row['sequence']==self.block_post
        if block and self.accept_before_ack:self.posts.append(copy.deepcopy(value))
        if block:self.pause(row)
        if not (block and self.accept_before_ack):self.posts.append(copy.deepcopy(value))
        return True


class Harness:
    def __init__(self,fixtures,*,age_clock=None,request_clock=None):
        self.fixtures=fixtures;self.age=age_clock or time.monotonic;self.rpc=request_clock or time.monotonic
        self.gateway=GatewayFixture(self.fixtures)
        self.prototype=SplitExchangePrototype(self.fixtures.uid(2),self.fixtures.uid(1),self.gateway,epoch=self.fixtures.uid(8),clock=self.age,request_clock=self.rpc)
        self.threads=[];self.errors={};self.responses={};self.forbidden_calls=0
    def raw(self,current=2,sequence=1):
        value=self.fixtures.raw(current,sequence);value['producer']['serviceVersion']='0.1.1'
        value['binding'].update(sourceId=self.prototype.live.source,componentEpoch=self.prototype.live.component)
        return value
    def publish(self,role,value):
        return self.prototype.request(role,dict(schemaVersion=1,operation='publish',exchangeEpoch=self.prototype.live.epoch,payloadBytes=len(p.dumps(value))),value)
    def seed(self,current=2,sequence=1):
        value=self.raw(current,sequence);response=self.publish('perception-publish',value)
        original.require(response[0]['state']=='ACCEPTED','UNIT_SEED_FAILED');return value
    def assessment(self,raw,sequence=1):
        return dict(schemaVersion=1,kind='assessment',binding=raw['binding'],frames=raw['frames'],
            producer=dict(epoch=self.fixtures.uid(5),sequence=sequence,serviceVersion='0.1.1'),
            input=dict(raw['producer'],modelProfile=p.MODEL_PROFILE,preprocessingProfile=p.PREPROCESSING_PROFILE),
            state='WARMING',reason='FIRST_INPUT',deltaSimulationNs=None,
            lead=dict(valid=False,present=None,distanceMetres=None,relativeSpeedMps=None,distanceStddevMetres=None),
            path=dict(valid=False,points=None,crossTrackMetres=None,yawRadians=None,curvaturePerMetre=None),
            plan=dict(valid=False,accelerationMps2=None,steeringRadians=None),timingsMs=dict(total=1.))
    def latest(self,**extra):
        return self.prototype.request('perception-read',dict(schemaVersion=1,operation='latest',exchangeEpoch=self.prototype.live.epoch,afterEpoch=None,afterSequence=0),**extra)
    def context(self,frame=100):
        binding=dict(self.fixtures.binding(),sourceId=self.prototype.live.source,componentEpoch=self.prototype.live.component)
        return self.prototype.request('context-read',dict(schemaVersion=1,operation='context',exchangeEpoch=self.prototype.live.epoch,binding=binding,frame=self.fixtures.frame(frame)))
    def spawn(self,name,call):
        def run():
            try:self.responses[name]=call()
            except BaseException as error:self.errors[name]=str(error) if isinstance(error,p.Invalid) else type(error).__name__
        thread=threading.Thread(target=run,name='split-unit-'+name,daemon=True);self.threads.append(thread);thread.start();return thread
    def entered(self):original.require(self.gateway.entered.wait(1),'UNIT_GATEWAY_NOT_ENTERED')
    def join(self):
        for thread in self.threads:thread.join(timeout=3)
        original.require(not any(v.is_alive() for v in self.threads),'UNIT_THREADS_REMAIN')
    def cleanup(self):
        self.gateway.abort.set();self.gateway.release.set();self.join();self.prototype.close()
        value=dict(threadsExited=not any(v.is_alive() for v in self.threads),stateLockReleased=not self.prototype.state_lock.locked(),
            operationLockReleased=not self.prototype.operation_lock.locked(),dataCleared=self.prototype.live.raw is None and not self.prototype.live.contexts,
            maximumInFlightTransactions=self.prototype.maximum_transactions,externalOperationAttempts=self.forbidden_calls)
        CLEANUPS.append(value);original.require(all(value[k] for k in ('threadsExited','stateLockReleased','operationLockReleased','dataCleared')),'UNIT_CLEANUP_FAILED')


class SplitLockMatrix(unittest.TestCase):
    def setUp(self):
        self.fixtures=original.load_product()[-1]  # Pure imports before socket/subprocess guards.
        self.harnesses=[]
        def forbidden(*args,**kwargs):
            for h in self.harnesses:h.forbidden_calls+=1
            raise AssertionError('UNIT_EXTERNAL_OPERATION_FORBIDDEN')
        self.guards=[patch.object(socket,'socket',side_effect=forbidden),patch.object(socket,'create_connection',side_effect=forbidden),patch.object(subprocess,'Popen',side_effect=forbidden)]
        for guard in self.guards:guard.start()
    def tearDown(self):
        try:
            for h in self.harnesses:h.cleanup()
        finally:
            for guard in reversed(self.guards):guard.stop()
    def harness(self,**kwargs):
        h=Harness(self.fixtures,**kwargs);self.harnesses.append(h);return h

    def test_01_ready_read_does_not_wait_for_300ms_context(self):
        h=self.harness();raw=h.seed();published=h.prototype.live.raw_at
        h.gateway.arm(context=100,delay=.3);h.spawn('context',h.context);h.entered()
        self.assertTrue(h.prototype.state_lock.acquire(blocking=False));h.prototype.state_lock.release()
        begin=time.monotonic_ns();response=h.latest();end=time.monotonic_ns()
        self.assertEqual(response[0]['state'],'RESULT');self.assertEqual(response[1],raw)
        self.assertTrue(h.threads[0].is_alive());self.assertLess((end-begin)/1e6,50)
        h.join();self.assertFalse(h.errors);self.assertEqual(h.responses['context'][0]['state'],'CONTEXT')
        self.assertEqual(h.prototype.live.raw_at,published)
        row=next(v for v in h.gateway.trace if v.get('frame')==100)
        self.assertGreaterEqual((row['endNs']-row['beginNs'])/1e6,300)
        FACTS.append(dict(case='READY_READ_DURING_GATEWAY_300MS',readyReadMs=(end-begin)/1e6,
            actualGatewayDelayMs=(row['endNs']-row['beginNs'])/1e6,completedBeforeGatewayReply=True,rawAndPublishTimestampUnchanged=True))

    def test_02_stale_raw_and_idempotent_duplicate_not_revived(self):
        clock=ManualClock();h=self.harness(age_clock=clock);raw=h.seed();stamp=h.prototype.live.raw_at
        clock.advance(1.001);self.assertEqual(h.latest()[0]['state'],'UNAVAILABLE')
        self.assertEqual(h.publish('perception-publish',raw)[0]['reason'],'IDEMPOTENT')
        self.assertEqual(h.latest()[0]['state'],'UNAVAILABLE');self.assertEqual(h.prototype.live.raw_at,stamp)
        FACTS.append(dict(case='STALE_AND_DUPLICATE_FAIL_CLOSED',ageSeconds=1.001,rawNotRevived=True,timestampNotRefreshed=True))

    def test_03_expiry_during_context_not_undone_by_snapshot_commit(self):
        clock=ManualClock();h=self.harness(age_clock=clock);h.seed();stamp=h.prototype.live.raw_at
        h.gateway.arm(context=100);h.spawn('context',h.context);h.entered();clock.advance(1.001)
        self.assertEqual(h.latest()[0]['state'],'UNAVAILABLE')
        h.gateway.release.set();h.join();self.assertFalse(h.errors)
        self.assertEqual(h.latest()[0]['state'],'UNAVAILABLE');self.assertIsNone(h.prototype.live.raw)
        self.assertEqual(h.prototype.live.raw_at,stamp)
        FACTS.append(dict(case='EXPIRY_DURING_IO',lateSnapshotDidNotRestoreExpiredRaw=True))

    def test_04_source_change_discards_late_context(self):
        h=self.harness();h.seed();h.gateway.arm(context=100);h.spawn('context',h.context);h.entered()
        h.prototype.switch_source(h.fixtures.uid(12),h.fixtures.uid(11),h.fixtures.uid(18))
        h.gateway.release.set();h.join()
        self.assertEqual(h.errors.get('context'),'UNIT_SOURCE_GENERATION_CHANGED')
        self.assertIsNone(h.prototype.live.raw);self.assertFalse(h.prototype.live.contexts)
        raw=h.seed();self.assertEqual(h.latest()[1],raw)
        FACTS.append(dict(case='SOURCE_CHANGE_DURING_CONTEXT',oldReplyDiscarded=True,newSourceCacheNotPolluted=True,newSourceUsable=True))

    def test_05_source_a_b_a_does_not_accept_old_generation(self):
        h=self.harness();h.seed();before=(h.prototype.live.source,h.prototype.live.component,h.prototype.live.epoch)
        h.gateway.arm(context=100);h.spawn('context',h.context);h.entered()
        h.prototype.switch_source(h.fixtures.uid(12),h.fixtures.uid(11),h.fixtures.uid(18));h.prototype.switch_source(*before)
        h.gateway.release.set();h.join()
        self.assertEqual(h.errors.get('context'),'UNIT_SOURCE_GENERATION_CHANGED');self.assertFalse(h.prototype.live.contexts)
        FACTS.append(dict(case='SOURCE_A_B_A_GENERATION_FENCE',oldReplyDiscardedDespiteMatchingIdentityStrings=True))

    def test_06_close_discards_late_context(self):
        h=self.harness();h.seed();h.gateway.arm(context=100);h.spawn('context',h.context);h.entered()
        h.prototype.close();h.gateway.release.set();h.join()
        self.assertEqual(h.errors.get('context'),'EXCHANGE_DETACHED');self.assertFalse(h.prototype.live.contexts)
        with self.assertRaisesRegex(p.Invalid,'EXCHANGE_DETACHED'):h.latest()
        FACTS.append(dict(case='CLOSE_DURING_CONTEXT',lateReplyDiscarded=True,closedStateNotRevived=True))

    def test_07_publications_ordered_while_reads_remain_available(self):
        h=self.harness();first=h.seed();a1=h.assessment(first,1);second=h.raw(4,2);a2=h.assessment(second,2)
        h.gateway.arm(post=1,delay=.3);h.spawn('first',lambda:h.publish('assessment-publish',a1));h.entered()
        def next_result():
            h.publish('perception-publish',second);return h.publish('assessment-publish',a2)
        h.spawn('second',next_result)
        self.assertEqual(h.latest()[1],first);self.assertTrue(h.threads[0].is_alive())
        h.join();self.assertFalse(h.errors)
        self.assertEqual([v['producer']['sequence'] for v in h.gateway.posts],[1,2])
        self.assertEqual(h.prototype.maximum_transactions,1)
        self.assertEqual(h.publish('assessment-publish',a2)[0]['reason'],'IDEMPOTENT')
        self.assertEqual(len(h.gateway.posts),2)
        with self.assertRaisesRegex(p.Invalid,'PRODUCER_REPLAY'):h.publish('assessment-publish',a1)
        FACTS.append(dict(case='PUBLICATION_ORDER_AND_IDEMPOTENCY',acceptedPostSequences=[1,2],maximumInFlightTransactions=1,
            readyReadCompletedDuringFirstPost=True,duplicatePostNotSent=True,olderSequenceRejected=True))

    def test_08_deadline_per_request_and_late_context_rejected(self):
        rpc=ManualClock();h=self.harness(request_clock=rpc);raw=h.seed()
        h.gateway.arm(context=100);h.spawn('context',h.context);h.entered()
        context_deadline=next(v['deadline'] for v in h.gateway.trace if v.get('frame')==100)
        rpc.advance(2.001);self.assertEqual(h.latest()[1],raw)  # A new read has its own remaining budget.
        self.assertEqual(next(v['deadline'] for v in h.gateway.trace if v.get('frame')==100),context_deadline)
        h.gateway.release.set();h.join();self.assertEqual(h.errors.get('context'),'EXCHANGE_DEADLINE')
        self.assertNotIn(100,[v[0]['frame']['frame'] for v in h.prototype.live.contexts.values()])
        FACTS.append(dict(case='REQUEST_LOCAL_DEADLINES',lateReplyRejected=True,independentReadBudgetPreserved=True,noSharedGatewayDeadline=True))

    def test_09_late_post_ack_after_source_change_not_committed_or_retried(self):
        h=self.harness();raw=h.seed();value=h.assessment(raw)
        h.gateway.arm(post=1,accept_before_ack=True);h.spawn('post',lambda:h.publish('assessment-publish',value));h.entered()
        self.assertEqual(len(h.gateway.posts),1)
        h.prototype.switch_source(h.fixtures.uid(12),h.fixtures.uid(11),h.fixtures.uid(18));h.gateway.release.set();h.join()
        self.assertEqual(h.errors.get('post'),'UNIT_SOURCE_GENERATION_CHANGED')
        self.assertIsNone(h.prototype.live.interpreted);self.assertFalse(h.prototype.live.marks)
        self.assertEqual(len(h.gateway.posts),1)
        FACTS.append(dict(case='SOURCE_CHANGE_AFTER_REMOTE_POST_ACCEPT_BEFORE_ACK',lateAckNotCommittedToNewSource=True,postNotRetried=True,
            previouslyAcceptedRemotePostStillExists=True,remoteSideEffectRollbackNotClaimed=True))

    def test_10_post_ack_cannot_revive_expired_input(self):
        clock=ManualClock();h=self.harness(age_clock=clock);raw=h.seed();value=h.assessment(raw)
        h.gateway.arm(post=1,accept_before_ack=True);h.spawn('post',lambda:h.publish('assessment-publish',value));h.entered()
        clock.advance(1.001);self.assertEqual(h.latest()[0]['state'],'UNAVAILABLE')
        h.gateway.release.set();h.join();self.assertEqual(h.errors.get('post'),'ASSESSMENT_INPUT_UNAVAILABLE')
        self.assertIsNone(h.prototype.live.interpreted);self.assertIsNone(h.prototype.live.raw)
        FACTS.append(dict(case='INPUT_EXPIRED_DURING_POST',lateAckNotCommittedLocally=True,expiredInputNotRevived=True,remoteAdmissionNotQualified=True))

    def test_11_original_role_and_source_validation_preserved(self):
        h=self.harness();raw=h.seed()
        with self.assertRaisesRegex(p.Invalid,'RESOURCE_OPERATION_DENIED'):
            h.prototype.request('context-read',dict(schemaVersion=1,operation='latest',exchangeEpoch=h.prototype.live.epoch,afterEpoch=None,afterSequence=0))
        raw=h.raw(4,2);raw['binding']['sourceId']=h.fixtures.uid(77)
        with self.assertRaisesRegex(p.Invalid,'NATIVE_SELECTION_MISMATCH'):h.publish('perception-publish',raw)
        FACTS.append(dict(case='ORIGINAL_VALIDATORS',wrongRoleRejected=True,wrongSourceRejected=True))


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--records',type=Path,required=True);args=parser.parse_args();target=args.records.resolve()
    original.require(original.ROOT in target.parents and target.parts[:3]==('/','Volumes','SDV-Dev'),'UNIT_EVIDENCE_SSD_REQUIRED')
    original.require(not target.exists(),'UNIT_CASE_EXISTS_RECONCILE');target.mkdir(mode=0o700)
    pins={name:original.digest(original.PLATFORM/name) for name in original.PRODUCTION_FILES}
    revision=subprocess.check_output(['git','-C',str(original.PLATFORM),'rev-parse','HEAD'],text=True).strip()
    original.require(revision==original.PLATFORM_PIN,'UNIT_PLATFORM_SOURCE_PIN_CHANGED')
    for name,value in pins.items():
        frozen=subprocess.check_output(['git','-C',str(original.PLATFORM),'show',revision+':'+name])
        original.require(hashlib.sha256(frozen).hexdigest()==value,'UNIT_PRODUCT_SOURCE_DIRTY')
    original.atomic(target/'intent.json',dict(action='one-isolated-unit-prototype-matrix',platformCommit=revision,sourceSha256=pins,
        prototypeSha256=original.digest(Path(__file__).with_name('vision_exchange_split_unit.py')),testSha256=original.digest(Path(__file__)),
        configuredGatewayDelayMs=300,productEditsAuthorized=False,vmOperationsAuthorized=False,buildsAuthorized=False,usesRealCredentials=False,usesNetwork=False))
    result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(SplitLockMatrix))
    unchanged=all(original.digest(original.PLATFORM/name)==value for name,value in pins.items())
    success=result.wasSuccessful() and unchanged and len(FACTS)==11 and all(v['externalOperationAttempts']==0 for v in CLEANUPS)
    value=dict(outcome='PASS_ISOLATED_SPLIT_LOCK_UNIT_PROTOTYPE' if success else 'UNIT_PROTOTYPE_NOT_COMPLETE',testsRun=result.testsRun,failures=len(result.failures),errors=len(result.errors),
        cases=FACTS,cleanup=CLEANUPS,platformCommit=revision,productSourcesUnchanged=unchanged,prototypeOnly=True,productionFixApplied=False,
        productionServerHandlerChangedOrExercised=False,originalExchangeCoreAndValidatorsExercised=True,vmStarted=False,productBuilt=False,vdPBrakeTireTouched=False,
        liveAcceptanceClaimed=False,diagnostic05RootCauseProven=False,realGatewayHttpTlsAdmissionNotQualified=True,
        limitations=['Unit router/prototype is not the deployed Server.serve','Gateway and lifecycle actions are memory fixtures, not native peer/TLS security proof',
            'Age/deadline negative tests inject fixture clocks, never system clocks','Serialized transactions retain operation-level waiting; only read-only ready results bypass it',
            'A POST already accepted remotely cannot be undone by discarding its late acknowledgment','Snapshot allocation/copy overhead and production memory/security/lifecycle integration are not qualified'])
    original.atomic(target/'result.json',value);print(json.dumps(value,sort_keys=True),flush=True);return 0 if success else 1


if __name__=='__main__':raise SystemExit(main())
