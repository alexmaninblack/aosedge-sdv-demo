#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""One offline production-handler lock proof, never VM/live acceptance.

Execute the unmodified Server.serve / Exchange.request using memory transports.
Only the Gateway response, Linux peer metadata and lock timing observer are
fixture doubles. The lock observer delegates to the Server's original Lock.
No listeners, credentials, inference, subprocesses or network are used.
"""
import argparse
import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import socket
import struct
import subprocess
import sys
import threading
import time
import types
import unittest
from unittest.mock import patch

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
PLATFORM=ROOT.parent/'vision-camera-platform'
PLATFORM_PIN='b4aaac446ff420a56c6111d23fb95719e20c804d'
PRODUCTION_FILES=(
    'camera-access/src/aos_vision_exchange/daemon.py',
    'camera-access/src/aos_vision_exchange/core.py',
    'camera-access/src/aos_vision_exchange/transport.py',
    'camera-access/shared/vision_common/ipc.py',
    'camera-access/shared/vision_common/protocol.py',
    'tests/test_vision_exchange.py',
)
EVIDENCE=None


def require(ok,code):
    if not ok:raise AssertionError(code)


def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def load_product():
    for parent in ('camera-access/src','camera-access/shared'):
        sys.path.insert(0,str(PLATFORM/parent))
    from aos_vision_exchange.daemon import Server
    from aos_vision_exchange.core import Exchange
    from aos_vision_exchange import daemon
    from vision_common import protocol,ipc
    spec=importlib.util.spec_from_file_location('exchange_original_unit_fixtures',PLATFORM/'tests/test_vision_exchange.py')
    fixtures=importlib.util.module_from_spec(spec);spec.loader.exec_module(fixtures)
    return Server,Exchange,daemon,protocol,ipc,fixtures


class ObservedOriginalLock:
    """Timing-only delegate: no lock scope, timeout or ordering changes."""
    def __init__(self,original):
        self.original=original;self.waiter_attempt=threading.Event();self.trace={}
    def acquire(self,*args,**kwargs):
        role=threading.current_thread().name;row=dict(attemptNs=time.monotonic_ns())
        self.trace[role]=row
        if role=='unit-latest':self.waiter_attempt.set()
        accepted=self.original.acquire(*args,**kwargs)
        row.update(acquiredNs=time.monotonic_ns(),accepted=accepted);return accepted
    def release(self):
        self.trace[threading.current_thread().name]['releasedNs']=time.monotonic_ns()
        return self.original.release()


class MemoryConnection:
    def __init__(self,payload,peer_option):
        self.incoming=bytearray(payload);self.outgoing=bytearray();self.closed=False;self.peer_option=peer_option
    def __enter__(self):return self
    def __exit__(self,*args):self.closed=True
    def getsockopt(self,level,option,size):
        require((level,option,size)==(socket.SOL_SOCKET,self.peer_option,12),'UNIT_PEER_CALL_CHANGED')
        return struct.pack('3i',12345,20001,20001)  # Synthetic nonroot client, not server UID.
    def settimeout(self,value):require(0<value<=2,'UNIT_IPC_DEADLINE_CHANGED')
    def recv(self,size):
        value=bytes(self.incoming[:size]);del self.incoming[:size];return value
    def send(self,value):self.outgoing.extend(value);return len(value)


class OneRequestListener:
    def __init__(self,connection,stop):self.connection=connection;self.stop=stop;self.accepted=False
    def accept(self):
        if not self.accepted:self.accepted=True;return self.connection,None
        self.stop.set();raise socket.timeout()


def wire(value,p):
    raw=p.dumps(value,p.MAX_REQUEST);return struct.pack('!I',len(raw))+raw


def decode(raw,p):
    messages=[];position=0
    while position<len(raw):
        require(position+4<=len(raw),'UNIT_REPLY_TRUNCATED')
        size=struct.unpack('!I',raw[position:position+4])[0];position+=4
        require(0<size<=p.MAX_RESULT and position+size<=len(raw),'UNIT_REPLY_LENGTH')
        messages.append(p.loads(bytes(raw[position:position+size]),p.MAX_RESULT));position+=size
    return messages


class ControlledGateway:
    def __init__(self,fixture,observed_lock):
        self.fixture=fixture;self.lock=observed_lock;self.deadline=None;self.entered=threading.Event();self.abort=threading.Event()
        self.armed_frame=None;self.delay=0.;self.trace=None
    def context(self,source,epoch,frame):
        if frame==self.armed_frame:
            row=dict(enteredNs=time.monotonic_ns());self.trace=row;self.entered.set()
            require(self.lock.waiter_attempt.wait(1),'UNIT_READER_DID_NOT_ATTEMPT_LOCK')
            row['delayBeginNs']=time.monotonic_ns()
            require(not self.abort.wait(self.delay),'UNIT_GATEWAY_CANCELLED')
            row['delayEndNs']=time.monotonic_ns()
        value=self.fixture.context(source,epoch,frame)
        if frame==self.armed_frame:self.trace['returnedNs']=time.monotonic_ns()
        return value
    def publish(self,value):return True


class ExchangeLockProof(unittest.TestCase):
    def test_ready_perception_read_behind_context_0_300_0_ms(self):
        global EVIDENCE
        Server,Exchange,daemon,p,ipc,fixtures=load_product()
        fixture=fixtures.ExchangeTests();fixture.now=1.;fixture.known=True
        gateway=ControlledGateway(fixture,None)
        broker=Exchange(fixtures.uid(2),fixtures.uid(1),gateway.context,gateway.publish,epoch=fixtures.uid(8))
        raw=fixtures.raw();raw['producer']['serviceVersion']='0.1.1';p.perception(raw)
        header,_=broker.request('perception-publish',dict(schemaVersion=1,operation='publish',exchangeEpoch=broker.epoch,payloadBytes=len(p.dumps(raw))),raw)
        self.assertEqual(header['state'],'ACCEPTED')
        original_raw_at=broker.raw_at;original_raw=copy.deepcopy(broker.raw)
        server=Server(broker,gateway,uid=20002);original_lock=server.lock
        observed=ObservedOriginalLock(original_lock);server.lock=observed;gateway.lock=observed
        phases=[];threads=[];connections=[];errors=[]
        synthetic_peer_option=0x7FFFFF01
        fake_socket_api=types.SimpleNamespace(SOL_SOCKET=socket.SOL_SOCKET,SO_PEERCRED=synthetic_peer_option,timeout=socket.timeout)
        def forbidden(*args,**kwargs):raise AssertionError('UNIT_EXTERNAL_OPERATION_FORBIDDEN')
        def execute(listener,role):
            try:server.serve(listener,role)
            except BaseException as error:errors.append(type(error).__name__)
        try:
            with patch.object(daemon,'socket',fake_socket_api),patch.object(socket,'socket',side_effect=forbidden),patch.object(socket,'create_connection',side_effect=forbidden),patch.object(subprocess,'Popen',side_effect=forbidden):
                for index,(label,delay) in enumerate((('A_BEFORE',0.),('B_GATEWAY_300MS',.300),('A_AFTER',0.))):
                    server.stop.clear();observed.waiter_attempt.clear();observed.trace.clear();gateway.entered.clear();gateway.trace=None
                    gateway.armed_frame=100+index;gateway.delay=delay
                    context_request=dict(schemaVersion=1,operation='context',exchangeEpoch=broker.epoch,binding=fixtures.binding(),frame=fixtures.frame(gateway.armed_frame))
                    latest_request=dict(schemaVersion=1,operation='latest',exchangeEpoch=broker.epoch,afterEpoch=None,afterSequence=0)
                    context_connection=MemoryConnection(wire(context_request,p),synthetic_peer_option)
                    latest_connection=MemoryConnection(wire(latest_request,p),synthetic_peer_option);connections.extend((context_connection,latest_connection))
                    context_listener=OneRequestListener(context_connection,server.stop);latest_listener=OneRequestListener(latest_connection,server.stop)
                    context_thread=threading.Thread(target=execute,args=(context_listener,'context-read'),name='unit-context',daemon=True)
                    latest_thread=threading.Thread(target=execute,args=(latest_listener,'perception-read'),name='unit-latest',daemon=True)
                    threads.extend((context_thread,latest_thread));context_thread.start()
                    require(gateway.entered.wait(1),'UNIT_CONTEXT_NOT_ENTERED')
                    self.assertTrue(original_lock.locked());self.assertEqual(broker.raw,original_raw)
                    latest_thread.start()
                    context_thread.join(timeout=3);latest_thread.join(timeout=3)
                    require(not context_thread.is_alive() and not latest_thread.is_alive(),'UNIT_THREADS_NOT_STOPPED')
                    require(not errors,'UNIT_HANDLER_EXCEPTION')
                    context_reply=decode(context_connection.outgoing,p);latest_reply=decode(latest_connection.outgoing,p)
                    self.assertEqual(context_reply[0]['state'],'CONTEXT');self.assertEqual(len(context_reply),2)
                    self.assertEqual(latest_reply[0]['state'],'RESULT');self.assertEqual(len(latest_reply),2)
                    self.assertEqual(latest_reply[1],original_raw);self.assertEqual(broker.raw_at,original_raw_at)
                    self.assertEqual(broker.rejected,0);self.assertIsNone(gateway.deadline)
                    context_trace=observed.trace['unit-context'];latest_trace=observed.trace['unit-latest'];g=gateway.trace
                    self.assertLessEqual(context_trace['acquiredNs'],g['enteredNs'])
                    self.assertLessEqual(g['returnedNs'],context_trace['releasedNs'])
                    self.assertGreaterEqual(latest_trace['acquiredNs'],g['returnedNs'])
                    phases.append(dict(phase=label,configuredGatewayDelayMs=delay*1000,
                        actualInjectedDelayMs=(g['delayEndNs']-g['delayBeginNs'])/1e6,
                        gatewayCallMs=(g['returnedNs']-g['enteredNs'])/1e6,
                        contextLockHoldMs=(context_trace['releasedNs']-context_trace['acquiredNs'])/1e6,
                        readyResultLockWaitMs=(latest_trace['acquiredNs']-latest_trace['attemptNs'])/1e6,
                        readyResultReadMs=(latest_trace['releasedNs']-latest_trace['acquiredNs'])/1e6,
                        readyResultUnchanged=True,rawPublishTimestampUnchanged=True,requestRejectedCount=broker.rejected,
                        originalLockStillUsed=observed.original is original_lock,handlerThreadsExited=True,memoryConnectionsClosed=context_connection.closed and latest_connection.closed))
                    require(time.monotonic()-original_raw_at<1,'UNIT_READY_RESULT_EXPIRED_BY_OBSERVER')
                before,during,after=phases
                self.assertLess(before['readyResultLockWaitMs'],50)
                self.assertLess(after['readyResultLockWaitMs'],50)
                self.assertGreaterEqual(during['actualInjectedDelayMs'],300)
                self.assertLess(during['actualInjectedDelayMs'],600)
                self.assertGreaterEqual(during['readyResultLockWaitMs'],250)
                self.assertLess(abs(during['readyResultLockWaitMs']-during['actualInjectedDelayMs']),50)
                self.assertGreater(during['readyResultLockWaitMs']-max(before['readyResultLockWaitMs'],after['readyResultLockWaitMs']),200)
                EVIDENCE=dict(outcome='PASS_UNIT_GATEWAY_CONTEXT_SHARED_LOCK_BLOCKING',phases=phases,
                    productionHandlerAndCoreExecuted=True,originalNativeLockDelegated=True,liveAcceptanceClaimed=False,
                    diagnosis05RootCauseProven=False,networkDelayObservedInDiagnosis05=False,
                    syntheticGatewayAndPeerMetadata=True,rawAlreadyReadyBeforeContext=True,
                    limits=dict(resourceRequestDeadlineSeconds=2,rawRetentionSeconds=1,liveAgeDeadlineChanged=False,liveWriteDeadlineChanged=False),
                    notRun=['actual Gateway HTTP/TLS','real inference/models','Linux identity/DAC/SELinux qualification','VM/native UI/soak','product fix or rebuild'])
        finally:
            gateway.abort.set();server.stop.set();observed.waiter_attempt.set()
            for thread in threads:
                if thread.ident is not None:thread.join(timeout=3)
            require(not any(thread.is_alive() for thread in threads),'UNIT_CLEANUP_THREADS_REMAIN')
            require(not original_lock.locked(),'UNIT_CLEANUP_LOCK_REMAINS')
            require(all(connection.closed for connection in connections),'UNIT_CLEANUP_CONNECTION_REMAINS')
            broker.close()
            if EVIDENCE is not None:EVIDENCE['cleanup']=dict(allFixtureThreadsExited=True,allMemoryConnectionsClosed=True,originalLockReleased=True,fixtureDataCleared=broker.raw is None and not broker.contexts,realSocketsCreated=0,subprocessesCreated=0)


def atomic(path,value):
    pending=path.with_suffix('.pending')
    with pending.open('x') as stream:json.dump(value,stream,sort_keys=True,indent=2);stream.write('\n')
    pending.replace(path)


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--records',type=Path,required=True);args=parser.parse_args()
    target=args.records.resolve();require(ROOT in target.parents and target.parts[:3]==('/','Volumes','SDV-Dev'),'UNIT_EVIDENCE_SSD_REQUIRED')
    require(not target.exists(),'UNIT_CASE_EXISTS_RECONCILE');target.mkdir(mode=0o700)
    product_before={name:digest(PLATFORM/name) for name in PRODUCTION_FILES}
    revision=subprocess.check_output(['git','-C',str(PLATFORM),'rev-parse','HEAD'],text=True).strip()
    require(revision==PLATFORM_PIN,'UNIT_PLATFORM_SOURCE_PIN_CHANGED')
    for name,value in product_before.items():
        frozen=subprocess.check_output(['git','-C',str(PLATFORM),'show',revision+':'+name])
        require(hashlib.sha256(frozen).hexdigest()==value,'UNIT_PRODUCT_SOURCE_DIRTY')
    atomic(target/'intent.json',dict(action='one-offline-unit-scenario',phaseDelayMs=[0,300,0],attemptOnce=True,platformCommit=revision,sourceSha256=product_before,
        testSha256=digest(Path(__file__)),vmOperationsAuthorized=False,buildsAuthorized=False,productEditsAuthorized=False,usesRealCredentials=False,usesNetwork=False))
    result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(ExchangeLockProof))
    unchanged=all(digest(PLATFORM/name)==value for name,value in product_before.items())
    value=EVIDENCE or dict(outcome='UNIT_PROOF_NOT_COMPLETE',diagnosis05RootCauseProven=False)
    value.update(platformCommit=revision,productSourcesUnchanged=unchanged,testsRun=result.testsRun,failures=len(result.failures),errors=len(result.errors),
        productBuilt=False,vmStarted=False,vdPBrakeTireTouched=False,developmentMacUnitOnly=True)
    atomic(target/'result.json',value)
    print(json.dumps(value,sort_keys=True),flush=True)
    return 0 if result.wasSuccessful() and unchanged else 1


if __name__=='__main__':raise SystemExit(main())
