#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Final offline POST-boundary matrix; real Python transport, memory peer.

Remote admission is an explicit contract model, NOT the C++ HTTP server or
real TLS. The existing C++ primitive test is optionally reused, never built.
"""
import argparse
import copy
import hashlib
import json
from pathlib import Path
import socket
import stat
import subprocess
import sys
import threading
import time
import types
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs,urlsplit

sys.path.insert(0,str(Path(__file__).parent))
import test_vision_exchange_lock as original
import test_vision_exchange_split_unit as split
from aos_vision_exchange import transport
from vision_common import protocol as p

FACTS=[];CLEANUPS=[]
GATEWAY=original.ROOT.parent/'vision-camera-gateway'
GATEWAY_PIN='998939f4d7d9ac1c4f6adc58d3be9857785ee7b5'
CPP_TEST=Path('/Volumes/SDV-Dev/sdv/build/vision-services/gateway-unit/vision-exchange-test')
CPP_FILES=('src/vision_exchange.cpp','src/vision_camera.cpp','src/viss_server.cpp','tests/vision_exchange_test.cpp',
    'include/carla_ego_runtime/vision_exchange.hpp','include/carla_ego_runtime/vision_camera.hpp')


class RemoteContractModel:
    """No network/auth authority. Model selected epoch, history and ack order."""
    def __init__(self,fixtures,clock):
        self.fixtures=fixtures;self.clock=clock;self.source=fixtures.uid(2);self.epoch=fixtures.uid(3)
        self.latest=None;self.mark=None;self.contexts={};self.audit=[];self.post_attempts=0
        self.entered=threading.Event();self.release=threading.Event();self.abort=threading.Event();self.finished=threading.Event()
        self.plan=None;self.truncated_ack=False;self.traces=[]
    def select(self,source,epoch):
        self.source=source;self.epoch=epoch;self.latest=None;self.mark=None;self.contexts.clear()
    def arm(self,boundary,delay=.3,*,truncate=False,hook=None):
        self.plan=dict(boundary=boundary,delay=delay,truncate=truncate,hook=hook)
        self.entered.clear();self.finished.clear();self.release.clear()
    def pause(self,plan):
        row=dict(beginNs=time.monotonic_ns());self.traces.append(row);self.entered.set()
        if plan['hook']:plan['hook']()
        if plan['delay'] is None:
            while not self.release.wait(.01):
                original.require(not self.abort.is_set(),'UNIT_CANCELLED')
                original.require(time.monotonic_ns()-row['beginNs']<2*10**9,'UNIT_RELEASE_NOT_SIGNALED')
        else:original.require(not self.abort.wait(plan['delay']),'UNIT_CANCELLED')
        row['endNs']=time.monotonic_ns();self.finished.set()
    def admit(self,value):
        p.assessment(value);b=value['binding'];current=value['frames'][-1];producer=value['producer']
        if (b['sourceId'],b['sourceEpoch'])!=(self.source,self.epoch):return False,'REQUEST_REJECTED'
        semantic=p.digest(value)
        if self.mark:
            old=self.mark
            if producer['epoch']==old['epoch']:
                if producer['sequence']==old['sequence']:return (semantic==old['digest'],'IDEMPOTENT' if semantic==old['digest'] else 'REQUEST_REJECTED')
                if producer['sequence']<old['sequence']:return False,'REQUEST_REJECTED'
            if current['frame']<=old['frame']:return False,'REQUEST_REJECTED'
        if any((f['frame'] not in self.contexts or self.clock()-self.contexts[f['frame']]>1) for f in value['frames']):return False,'REQUEST_REJECTED'
        self.latest=copy.deepcopy(value);self.audit.append(copy.deepcopy(value))
        self.mark=dict(epoch=producer['epoch'],sequence=producer['sequence'],frame=current['frame'],digest=semantic)
        return True,'CURRENT'
    def request(self,raw):
        header,body=raw.split(b'\r\n\r\n',1);lines=header.split(b'\r\n');method,target,version=lines[0].decode('ascii').split(' ')
        original.require(version=='HTTP/1.1','UNIT_HTTP_VERSION')
        fields=dict(line.split(b': ',1) for line in lines[1:]);original.require(fields[b'Host']==b'127.0.0.1:6443','UNIT_FIXED_HOST_CHANGED')
        self.truncated_ack=False
        if method=='GET':
            parsed=urlsplit(target);q=parse_qs(parsed.query)
            original.require(parsed.path=='/vision/v1/context' and set(q)=={'sourceId','sourceEpoch','frame'},'UNIT_CONTEXT_PATH')
            source,epoch,frame=q['sourceId'][0],q['sourceEpoch'][0],int(q['frame'][0])
            if (source,epoch)!=(self.source,self.epoch):return 404,dict(schemaVersion=1,state='UNAVAILABLE',reason='CONTEXT_UNAVAILABLE')
            self.contexts.setdefault(frame,self.clock())
            fixture=self.fixtures.ExchangeTests();fixture.known=True;value=fixture.context(source,epoch,frame)
            value['binding'].update(sourceId=source,sourceEpoch=epoch);return 200,value
        original.require(method=='POST' and target=='/vision/v1/results' and int(fields[b'Content-Length'])==len(body),'UNIT_POST_PATH_OR_LENGTH')
        value=p.loads(body,p.MAX_RESULT);self.post_attempts+=1;plan=self.plan;self.plan=None
        if plan and plan['boundary']=='BEFORE_ADMISSION':self.pause(plan)
        accepted,reason=self.admit(value)
        if plan and plan['boundary']=='AFTER_ADMISSION':self.pause(plan)
        if plan:self.truncated_ack=plan['truncate']
        return (202 if accepted else 400),dict(schemaVersion=1,state='ACCEPTED' if accepted else 'REJECTED',reason=reason)


class MemoryWire:
    def __init__(self,remote):self.remote=remote;self.closed=False;self.buffer=b'';self.offset=0
    def __enter__(self):return self
    def __exit__(self,*args):self.closed=True
    def settimeout(self,value):original.require(0<value<=2,'UNIT_REQUEST_BUDGET_CHANGED')
    def sendall(self,raw):
        status,value=self.remote.request(raw);body=p.dumps(value,p.MAX_REQUEST)
        header=('HTTP/1.1 '+str(status)+' UNIT\r\nContent-Type: application/json\r\nContent-Length: '+str(len(body))+'\r\nConnection: close\r\nCache-Control: no-store\r\n\r\n').encode('ascii')
        self.buffer=header+(body[:-1] if self.remote.truncated_ack else body)
    def recv(self,size):
        value=self.buffer[self.offset:self.offset+size];self.offset+=len(value);return value


class MemoryTcp:
    def __init__(self,owner):self.owner=owner;self.closed=False
    def __enter__(self):return self
    def __exit__(self,*args):self.closed=True
    def settimeout(self,value):original.require(0<value<=2,'UNIT_TCP_BUDGET_CHANGED')


class MemoryTls:
    def __init__(self,owner):self.owner=owner
    def wrap_socket(self,tcp,server_hostname):
        original.require(tcp.owner is self.owner and server_hostname=='127.0.0.1','UNIT_TLS_NAME_CHANGED')
        wire=MemoryWire(self.owner.remote);self.owner.wires.append(wire);return wire


class OriginalTransportAdapter:
    """Per-call original Gateway, no shared deadline or real TLS/socket."""
    def __init__(self,remote):
        self.remote=remote;self.abort=remote.abort;self.release=remote.release;self.entered=remote.entered
        self.tcp=[];self.wires=[];self.deadlines=[]
    def connect(self,address,timeout):
        original.require(address==('10.0.0.1',6443) and 0<timeout<=2,'UNIT_TCP_TARGET_CHANGED')
        tcp=MemoryTcp(self);self.tcp.append(tcp);return tcp
    def client(self,deadline):
        gateway=transport.Gateway(MemoryTls(self));gateway.deadline=deadline;self.deadlines.append(deadline);return gateway
    def context(self,source,epoch,frame,*,deadline):return self.client(deadline).context(source,epoch,frame)
    def publish(self,value,*,deadline):return self.client(deadline).publish(value)


class WireHarness(split.Harness):
    def __init__(self,fixtures,*,request_clock=None):
        super().__init__(fixtures,age_clock=split.ManualClock(),request_clock=request_clock)
        self.remote=RemoteContractModel(fixtures,self.age);self.gateway=OriginalTransportAdapter(self.remote);self.prototype.gateway=self.gateway
    def raw(self,current=2,sequence=1):
        value=super().raw(current,sequence);value['binding']['sourceEpoch']=self.remote.epoch;return value
    def change_source(self):
        self.remote.select(self.fixtures.uid(12),self.fixtures.uid(13))
        self.prototype.switch_source(self.fixtures.uid(12),self.fixtures.uid(11),self.fixtures.uid(18))
    def cleanup(self):
        super().cleanup()
        clean=dict(memoryTcpClosed=all(v.closed for v in self.gateway.tcp),memoryTlsClosed=all(v.closed for v in self.gateway.wires),
            threadsExited=not any(v.is_alive() for v in self.threads),stateLockReleased=not self.prototype.state_lock.locked(),operationLockReleased=not self.prototype.operation_lock.locked(),
            externalOperationAttempts=self.forbidden_calls)
        CLEANUPS.append(clean);original.require(all(clean[k] for k in ('memoryTcpClosed','memoryTlsClosed','threadsExited','stateLockReleased','operationLockReleased')),'UNIT_WIRE_CLEANUP_FAILED')


class PostBoundaryMatrix(unittest.TestCase):
    def setUp(self):
        self.fixtures=original.load_product()[-1];self.h=None
        def forbidden(*args,**kwargs):
            if self.h:self.h.forbidden_calls+=1
            raise AssertionError('UNIT_EXTERNAL_OPERATION_FORBIDDEN')
        self.guards=[patch.object(socket,'socket',side_effect=forbidden),patch.object(socket,'create_connection',side_effect=forbidden),patch.object(subprocess,'Popen',side_effect=forbidden)]
        for guard in self.guards:guard.start()
        self.wire_guards=[]
    def harness(self,**kwargs):
        self.h=WireHarness(self.fixtures,**kwargs)
        self.wire_guards=[patch.object(transport,'socket',types.SimpleNamespace(create_connection=self.h.gateway.connect)),
            patch.object(transport,'time',types.SimpleNamespace(monotonic=self.h.rpc))]
        for guard in self.wire_guards:guard.start()
        return self.h
    def tearDown(self):
        try:
            if self.h:self.h.cleanup()
        finally:
            for guard in reversed(self.wire_guards+self.guards):guard.stop()

    def test_01_normal_300ms_ack_does_not_block_ready_read(self):
        h=self.harness();raw=h.seed();a=h.assessment(raw);h.remote.arm('AFTER_ADMISSION')
        h.spawn('post',lambda:h.publish('assessment-publish',a));h.entered()
        begin=time.monotonic_ns();self.assertEqual(h.latest()[1],raw);duration=(time.monotonic_ns()-begin)/1e6
        self.assertFalse(h.remote.finished.is_set());self.assertLess(duration,50)
        h.join();self.assertFalse(h.errors);self.assertEqual(h.responses['post'][0]['state'],'ACCEPTED')
        self.assertEqual(len(h.remote.audit),1);self.assertIsNotNone(h.prototype.live.interpreted)
        row=h.remote.traces[0]
        FACTS.append(dict(case='ORIGINAL_HTTP_TRANSPORT_DELAYED_ACK',readyReadMs=duration,actualAckDelayMs=(row['endNs']-row['beginNs'])/1e6,
            originalGatewayParserAndValidationUsed=True,acceptedRemotePosts=1,localCommit=True))

    def test_02_source_change_before_remote_admission_rejects_old_post(self):
        h=self.harness();raw=h.seed();a=h.assessment(raw);h.remote.arm('BEFORE_ADMISSION')
        h.spawn('post',lambda:h.publish('assessment-publish',a));h.entered();self.assertFalse(h.remote.finished.is_set())
        h.change_source();h.join()
        self.assertEqual(h.errors.get('post'),'GATEWAY_RESULT_REJECTED');self.assertEqual(len(h.remote.audit),0)
        self.assertIsNone(h.prototype.live.interpreted);self.assertEqual(h.remote.post_attempts,1)
        FACTS.append(dict(case='SOURCE_CHANGED_BEFORE_REMOTE_ADMISSION',oldPostRejectedByContractModel=True,originalClientRejectedHttp400=True,remoteAccepts=0,postAttempts=1))

    def test_03_accepted_old_post_late_ack_cannot_enter_new_source(self):
        h=self.harness();raw=h.seed();a=h.assessment(raw);h.remote.arm('AFTER_ADMISSION')
        h.spawn('post',lambda:h.publish('assessment-publish',a));h.entered();self.assertEqual(len(h.remote.audit),1)
        h.change_source();self.assertIsNone(h.remote.latest);h.join()
        self.assertEqual(h.errors.get('post'),'UNIT_SOURCE_GENERATION_CHANGED');self.assertIsNone(h.prototype.live.interpreted)
        self.assertEqual(len(h.remote.audit),1);self.assertEqual(h.remote.post_attempts,1)
        newer=h.seed(4,2);h.publish('assessment-publish',h.assessment(newer,1))
        self.assertEqual(h.remote.latest['binding'],newer['binding']);self.assertEqual(len(h.remote.audit),2)
        FACTS.append(dict(case='SOURCE_CHANGED_AFTER_REMOTE_ACCEPT_BEFORE_ACK',oldAuditEntryRetained=True,oldEntryNotCurrentForNewSource=True,
            lateAckNotCommittedLocally=True,noRetry=True,newSourceUsable=True,remoteRollbackNotClaimed=True))

    def test_04_lost_ack_is_unknown_remote_outcome_not_safe_failure(self):
        h=self.harness();a=h.assessment(h.seed());h.remote.arm('AFTER_ADMISSION',delay=0,truncate=True)
        h.spawn('post',lambda:h.publish('assessment-publish',a));h.join()
        self.assertEqual(h.errors.get('post'),'GATEWAY_TRUNCATED');self.assertEqual(len(h.remote.audit),1)
        self.assertIsNone(h.prototype.live.interpreted);h.latest();self.assertEqual(h.remote.post_attempts,1)
        FACTS.append(dict(case='ACK_LOST_AFTER_REMOTE_ACCEPT',originalClientError='GATEWAY_TRUNCATED',remoteAccepted=1,localCommit=False,
            postAttempts=1,automaticRetry=False,outcomeMustRemainUnknownToCaller=True))

    def test_05_next_distinct_publication_after_lost_ack_preserves_order(self):
        h=self.harness();a=h.assessment(h.seed());h.remote.arm('AFTER_ADMISSION',delay=0,truncate=True)
        h.spawn('first',lambda:h.publish('assessment-publish',a));h.join();self.assertEqual(h.errors.get('first'),'GATEWAY_TRUNCATED')
        newer=h.seed(4,2);second=h.assessment(newer,2);h.publish('assessment-publish',second)
        self.assertEqual([v['producer']['sequence'] for v in h.remote.audit],[1,2])
        self.assertEqual(h.publish('assessment-publish',second)[0]['reason'],'IDEMPOTENT');self.assertEqual(h.remote.post_attempts,2)
        FACTS.append(dict(case='NEW_RESULT_NOT_RETRY_OF_UNKNOWN_POST',remoteAcceptedSequence=[1,2],postAttempts=2,oldPostNotReplayed=True,duplicateSecondNotSent=True))

    def test_06_deadline_after_remote_accept_does_not_undo_post(self):
        rpc=split.ManualClock();h=self.harness(request_clock=rpc);a=h.assessment(h.seed())
        h.remote.arm('AFTER_ADMISSION',delay=None,hook=lambda:rpc.advance(2.001))
        h.spawn('post',lambda:h.publish('assessment-publish',a));h.entered();h.remote.release.set();h.join()
        self.assertEqual(h.errors.get('post'),'GATEWAY_DEADLINE');self.assertEqual(len(h.remote.audit),1)
        self.assertIsNone(h.prototype.live.interpreted);self.assertEqual(h.remote.post_attempts,1)
        self.assertEqual(h.latest()[0]['state'],'RESULT')
        FACTS.append(dict(case='DEADLINE_AFTER_REMOTE_ACCEPT',originalClientError='GATEWAY_DEADLINE',remoteAccepted=1,localCommit=False,
            postAttempts=1,deadlineNotReset=True,independentReadStillWorks=True,outcomeMustRemainUnknownToCaller=True))

    def test_07_same_source_id_new_epoch_rejects_old_wire_post(self):
        h=self.harness();raw=h.seed();a=h.assessment(raw);h.remote.select(h.remote.source,h.fixtures.uid(33))
        with self.assertRaisesRegex(p.Invalid,'GATEWAY_RESULT_REJECTED'):h.gateway.publish(a,deadline=h.rpc()+2)
        self.assertEqual(len(h.remote.audit),0);self.assertEqual(h.remote.post_attempts,1)
        FACTS.append(dict(case='WIRE_SOURCE_EPOCH_FENCE',sameSourceIdNewEpoch=True,oldEpochRejectedByContractModel=True,originalClientRejectedResponse=True,remoteAccepted=0))


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--records',type=Path,required=True);args=parser.parse_args();target=args.records.resolve()
    original.require(original.ROOT in target.parents and target.parts[:3]==('/','Volumes','SDV-Dev'),'UNIT_EVIDENCE_SSD_REQUIRED')
    original.require(not target.exists(),'UNIT_CASE_EXISTS_RECONCILE');target.mkdir(mode=0o700)
    ppins={name:original.digest(original.PLATFORM/name) for name in original.PRODUCTION_FILES}
    gpins={name:original.digest(GATEWAY/name) for name in CPP_FILES}
    for root,pin,files in ((original.PLATFORM,original.PLATFORM_PIN,ppins),(GATEWAY,GATEWAY_PIN,gpins)):
        original.require(subprocess.check_output(['git','-C',str(root),'rev-parse','HEAD'],text=True).strip()==pin,'UNIT_SOURCE_PIN_CHANGED')
        for name,value in files.items():original.require(hashlib.sha256(subprocess.check_output(['git','-C',str(root),'show',pin+':'+name])).hexdigest()==value,'UNIT_PRODUCT_SOURCE_DIRTY')
    baseline={name:original.digest(Path(__file__).with_name(name)) for name in ('vision_exchange_split_unit.py','test_vision_exchange_split_unit.py')}
    info=CPP_TEST.lstat();original.require(stat.S_ISREG(info.st_mode) and info.st_mode&0o111 and not info.st_mode&0o022,'UNIT_EXISTING_CPP_BINARY_UNSAFE')
    binary_pin=original.digest(CPP_TEST)
    original.atomic(target/'intent.json',dict(action='one-final-offline-post-boundary-matrix',platformCommit=original.PLATFORM_PIN,gatewayCommit=GATEWAY_PIN,
        platformSources=ppins,gatewaySources=gpins,prototypePins=baseline,testSha256=original.digest(Path(__file__)),existingCppUnitSha256=binary_pin,
        configuredDelayMs=300,noBuild=True,noVm=True,noProductEdits=True,noCredentials=True,realNetwork=False,remoteAdmissionIsContractModel=True))
    result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(PostBoundaryMatrix))
    cpp=subprocess.run([str(CPP_TEST)],capture_output=True,text=True,timeout=8)
    expected='Vision exact physical context, native matched display, schema/replay/absence/expiry/detach units: PASS'
    cpp_ok=cpp.returncode==0 and cpp.stdout.strip()==expected and original.digest(CPP_TEST)==binary_pin
    unchanged=all(original.digest(original.PLATFORM/n)==v for n,v in ppins.items()) and all(original.digest(GATEWAY/n)==v for n,v in gpins.items()) and all(original.digest(Path(__file__).with_name(n))==v for n,v in baseline.items())
    success=result.wasSuccessful() and len(FACTS)==7 and unchanged and cpp_ok and len(CLEANUPS)==7 and all(v['externalOperationAttempts']==0 for v in CLEANUPS)
    value=dict(outcome='PASS_OFFLINE_POST_BOUNDARY_WITH_EXPLICIT_UNKNOWN_OUTCOME' if success else 'POST_BOUNDARY_NOT_COMPLETE',testsRun=result.testsRun,failures=len(result.failures),errors=len(result.errors),cases=FACTS,cleanup=CLEANUPS,
        existingCppPrimitiveUnit=dict(passed=cpp_ok,exitStatus=cpp.returncode,binarySha256=binary_pin,recompiled=False,scope='Existing expiry/detach/replay/physical-frame primitives,not new POST race coverage',exactRebuildProvenanceNotClaimed=True),
        productAndPriorPrototypeSourcesUnchanged=unchanged,productionPythonGatewayTransportExecuted=True,realGatewayHttpServerAndTlsNotExecuted=True,
        remoteAdmissionRaceCasesAreModelOnly=True,vmStarted=False,productBuilt=False,productFixApplied=False,vdPBrakeTireTouched=False,
        diagnostic05RootCauseProven=False,liveAcceptanceClaimed=False,remainingBoundaries=['Actual C++ HTTP/mTLS selection/admission race is not tested by the memory peer',
            'Lost/deadline ACK can mean remote commit;caller must not infer rollback or automatically replay','Prototype snapshot memory,production Server integration and service lifecycle/security remain unqualified',
            'A new source selection must clear/fence remote current view,not merely ignore local late ACK'])
    original.atomic(target/'result.json',value);print(json.dumps(value,sort_keys=True),flush=True);return 0 if success else 1


if __name__=='__main__':raise SystemExit(main())
