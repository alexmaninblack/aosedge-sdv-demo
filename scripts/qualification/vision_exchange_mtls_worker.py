#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""One M4 fixture: real loopback Gateway mTLS, synthetic capture and local IPC peer."""
from contextlib import ExitStack
import json
import os
from pathlib import Path
import select
import socket
import ssl
import subprocess
import sys
import threading
import time
from types import SimpleNamespace
from unittest.mock import patch

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE/'tests'))
from test_vision_exchange import raw, uid
from test_vision_exchange_server import MemoryConnection, assessment, latest, publish
from aos_vision_exchange import core, daemon, transport


def need(condition, code):
    if not condition:raise ValueError(code)


def check_gone(port):
    result=subprocess.run(['/usr/sbin/lsof','-nP','-iTCP:'+str(port),'-sTCP:LISTEN','-t'],capture_output=True,timeout=5)
    return result.returncode==1 and not result.stdout and not result.stderr


class Gate:
    def __init__(self,where):
        self.where=where;self.entered=threading.Event();self.release=threading.Event()
        self.begin=self.end=None

    def pause(self, deadline):
        self.begin=time.monotonic();self.entered.set()
        left=deadline-time.monotonic()
        need(left>0 and self.release.wait(left),'GATE_RELEASE_DEADLINE')
        remaining=.300-(time.monotonic()-self.begin)
        if remaining>0:time.sleep(remaining)
        self.end=time.monotonic()
        need(self.end<deadline,'GATE_EXCEEDED_REQUEST_DEADLINE')

    def elapsed(self):
        need(self.end is not None and self.end-self.begin>=.300,'GATE_DELAY_TOO_SHORT')
        return round((self.end-self.begin)*1000,2)


class Case:
    def __init__(self):
        self.rows={};self.step='GATEWAY_START';self.tls=[];self.selected=0;self.server=None
        self.threads=[];self.errors=[];self.connections=[];self.gate=None;self.posts=[]
        self.port=None;self.pki=None;self.child=None;self.serial=None

    def receive(self):
        need(select.select([self.child.stdout],[],[],7)[0],'FIXTURE_REPLY_TIMEOUT')
        line=self.child.stdout.readline(8193)
        need(0<len(line)<=8192,'FIXTURE_REPLY_LIMIT')
        row=json.loads(line)
        need(isinstance(row,dict) and not row.get('fixtureError'),'FIXTURE_COMMAND_FAILED')
        return row

    def command(self,name):
        self.child.stdin.write(name.encode('ascii')+b'\n');self.child.stdin.flush()
        return self.receive()

    def launch(self):
        self.child=subprocess.Popen([str(HERE/'executor')],cwd=HERE,env=dict(os.environ,TMPDIR=str(HERE)),
            stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,bufsize=0)
        ready=self.receive()
        need(ready.get('ready') is True and type(ready.get('port')) is int and 0<ready['port']<65536,'GATEWAY_NOT_READY')
        self.port=ready['port'];self.pki=Path(ready['pki'])
        need(self.pki.parent==HERE and self.pki.is_dir() and self.pki.stat().st_mode&0o777==0o700,'PKI_DIRECTORY_INVALID')
        for i in range(2):
            ctx=ssl.create_default_context(ssl.Purpose.SERVER_AUTH,cafile=str(self.pki/'ca.pem'))
            ctx.minimum_version=ssl.TLSVersion.TLSv1_2
            ctx.load_cert_chain(str(self.pki/f'selected{i}.pem'),str(self.pki/f'selected{i}-key.pem'))
            self.tls.append(ctx)

    def switch(self,index):
        row=self.command('select'+str(index))
        need(row['selected']==index and row['epochChanged'] and row['cleared'],'SOURCE_SWITCH_NOT_CONFIRMED')
        self.selected=index
        self.rows.setdefault('generations',[]).append(row['generation'])
        need(self.rows['generations']==list(range(1,row['generation']+1,2)),'SOURCE_GENERATION_INVALID')

    def tls_connector(self,tcp,*,server_hostname):
        need(server_hostname=='127.0.0.1','PRODUCTION_TLS_HOST_CHANGED')
        # Test CA uses DNS localhost. Verify the real peer; never disable verification.
        stream=self.tls[self.selected].wrap_socket(tcp,server_hostname='localhost')
        need(stream.version() in ('TLSv1.2','TLSv1.3'),'TLS_VERSION_INVALID')
        return stream

    def connect(self,address,timeout):
        need(address==('10.0.0.1',6443) and 0<timeout<=2,'FIXED_GATEWAY_CONTRACT_CHANGED')
        return socket.create_connection(('127.0.0.1',self.port),timeout)

    def pair(self,seq):
        pair=self.command('pair');value=raw(seq=seq)
        value['binding'].update({k:pair[k] for k in ('sourceId','sourceEpoch','calibrationId')})
        value['frames']=pair['frames'];return value

    def setup_exchange(self,source,epoch):
        case=self
        class Gateway(transport.Gateway):
            def exchange(self,method,path,value=None):
                gate=case.gate if method=='POST' else None
                if gate is not None and gate.where=='before':gate.pause(self.deadline)
                status,body=super().exchange(method,path,value)
                if method=='POST':
                    seq=value['assessment']['producer']['sequence']
                    case.posts.append((case.selected,seq,status,body.get('reason')))
                if gate is not None and gate.where=='after':gate.pause(self.deadline)
                return status,body
        adapter=Gateway(SimpleNamespace(wrap_socket=self.tls_connector))
        self.exchange=core.Exchange(source,uid(1),adapter.context,adapter.publish,epoch=epoch,native_display=True)
        self.server=daemon.Server(self.exchange,adapter,uid=20002)
        self.serial=self.server.lock

    def start(self,role,request,*values):
        server=self.server
        c=MemoryConnection((request,*values));self.connections.append(c);items=iter([c])
        def accept():
            value=next(items,None)
            if value is not None:return value,None
            server.stop.wait(.01);raise socket.timeout()
        def serve():
            try:server.serve(SimpleNamespace(accept=accept),role)
            except Exception as e:self.errors.append(type(e).__name__)
        worker=threading.Thread(target=serve,daemon=True);self.threads.append(worker);worker.start()
        return c

    def answer(self,connection):
        need(connection.done.wait(2) and not self.errors,'EXCHANGE_HANDLER_TIMEOUT')
        return connection.reply()

    def submit(self,role,value,*,wait=True):
        c=self.start(role,dict(publish(value),exchangeEpoch=self.exchange.epoch),value)
        if wait:return self.answer(c)[0]
        return c

    def expect_latest(self,value):
        start=time.monotonic();c=self.start('perception-read',latest(exchangeEpoch=self.exchange.epoch))
        reply=self.answer(c);ms=(time.monotonic()-start)*1000
        if value is None:need(reply[0]['state']=='UNAVAILABLE' and len(reply)==1,'EMPTY_EXCHANGE_RESULT_EXPECTED')
        else:need(reply[0]['state']=='RESULT' and len(reply)==2 and reply[1]==value,'EXPECTED_RAW_RESULT_MISSING')
        if self.gate is not None:
            need(self.gate.entered.is_set() and self.gate.end is None and ms<300,'READY_READ_WAITED_FOR_GATEWAY')
            self.rows.setdefault('readyReadMs',[]).append(round(ms,3))

    def arm(self,where,value):
        self.gate=Gate(where);c=self.submit('assessment-publish',value,wait=False)
        need(self.gate.entered.wait(1),'POST_DID_NOT_REACH_GATE')
        return c

    def release(self,connection,expected):
        self.gate.release.set();reply=self.answer(connection)
        need(reply and reply[0]['state']==expected,'POST_OUTCOME_UNEXPECTED')
        self.rows.setdefault('injectedHoldMs',[]).append(self.gate.elapsed());self.gate=None

    def close_exchange(self):
        if self.gate:self.gate.release.set()
        if self.server is not None:
            self.server.stop.set()
            for worker in self.threads:worker.join(3)
            need(not any(worker.is_alive() for worker in self.threads),'EXCHANGE_THREADS_REMAIN')
            need(not self.errors and all(c.done.is_set() for c in self.connections),'EXCHANGE_FIXTURE_NOT_CLEAN')
            with self.serial:self.exchange.close()
            need(self.exchange.raw is None and self.exchange.interpreted is None,'OLD_EXCHANGE_NOT_CLEARED')
            self.server=None;self.threads=[];self.connections=[]

    def run(self):
        self.launch()
        self.step='BEFORE_ADMISSION';self.switch(0);a=self.pair(1);self.setup_exchange(a['binding']['sourceId'],uid(8))
        need(self.submit('perception-publish',a)['state']=='ACCEPTED','INITIAL_RAW_NOT_ACCEPTED')
        before=self.arm('before',assessment(a,1));self.expect_latest(a)
        need(not self.posts,'POST_ALREADY_SENT')
        self.switch(1)
        # Deliberately send the old body using the newly selected fixture peer:
        # the request reaches DTO admission, instead of failing the TLS role gate.
        self.release(before,'REJECTED')
        need(self.posts==[(1,1,400,'REQUEST_REJECTED')] and self.command('status')['sequence'] is None
             and self.exchange.interpreted is None,'OLD_EPOCH_WAS_ADMITTED')
        self.rows['oldEpochHttp']=400;self.close_exchange()

        self.step='AFTER_ADMISSION';b=self.pair(1);self.setup_exchange(b['binding']['sourceId'],uid(9))
        need(self.submit('perception-publish',b)['state']=='ACCEPTED','SECOND_RAW_NOT_ACCEPTED')
        after=self.arm('after',assessment(b,1));self.expect_latest(b)
        admitted=self.command('status')
        need(self.posts[-1]==(1,1,202,'CURRENT') and admitted['sequence']==1 and admitted['displayPresent'],'REAL_ADMISSION_NOT_OBSERVED')
        self.switch(0);cleared=self.command('status')
        need(cleared['sequence'] is None and not cleared['displayPresent'],'GATEWAY_VIEW_NOT_CLEARED')
        self.release(after,'ACCEPTED');self.close_exchange()
        self.rows.update(admittedBeforeSwitchHttp=202,oldExchangeAckAccepted=True,oldExchangeDrained=True,
                         gatewayViewClearedBeforeAckRelease=True)

        self.step='PUBLICATION_ORDER';c=self.pair(1);self.setup_exchange(c['binding']['sourceId'],uid(10));self.expect_latest(None)
        need(self.submit('perception-publish',c)['state']=='ACCEPTED','THIRD_RAW_NOT_ACCEPTED')
        first=self.arm('after',assessment(c,1));self.expect_latest(c)
        d=self.pair(2);queued=threading.Event()
        def acquire(*args,**kwargs):queued.set();return self.serial.acquire(*args,**kwargs)
        self.server.lock=SimpleNamespace(acquire=acquire,release=self.serial.release)
        writer=self.submit('perception-publish',d,wait=False)
        need(queued.wait(.4) and not writer.done.is_set() and self.command('status')['sequence']==1,'WRITER_NOT_SERIALIZED')
        self.release(first,'ACCEPTED')
        need(self.answer(writer)[0]['state']=='ACCEPTED','SECOND_ORDERED_RAW_NOT_ACCEPTED')
        second=assessment(d,2)
        need(self.submit('assessment-publish',second)['state']=='ACCEPTED' and self.command('status')['sequence']==2,'SECOND_POST_NOT_ACCEPTED')
        need(self.submit('assessment-publish',second)['reason']=='IDEMPOTENT','REPEAT_NOT_IDEMPOTENT')
        need(self.submit('assessment-publish',assessment(c,1))['state']=='REJECTED','REPLAY_NOT_REJECTED')
        need(self.posts==[(1,1,400,'REQUEST_REJECTED'),(1,1,202,'CURRENT'),(0,1,202,'CURRENT'),(0,2,202,'CURRENT')],
             'NETWORK_POST_ORDER_CHANGED')
        self.rows.update(orderedSequences=[1,2],postAttempts=len(self.posts),idempotentNoPost=True,replayNoPost=True,
                         newExchangeInitiallyEmpty=True)

    def cleanup(self):
        cleanup={}
        try:self.close_exchange();cleanup['exchangeThreadsJoined']=True
        except Exception:cleanup['exchangeThreadsJoined']=False
        if self.child is not None:
            clean=False
            try:
                clean=self.command('stop')=={'stopped':True} and self.child.wait(timeout=5)==0
            except Exception:
                if self.child.poll() is None:self.child.terminate()
                try:self.child.wait(timeout=3)
                except subprocess.TimeoutExpired:self.child.kill();self.child.wait(timeout=3)
            finally:
                self.child.stdin.close();self.child.stdout.close()
                cleanup.update(gatewayExited=self.child.poll() is not None,gatewayNormalStop=clean,
                    loopbackPortReleased=self.port is not None and check_gone(self.port),
                    temporaryPkiRemoved=self.pki is not None and not self.pki.exists())
        return cleanup


def main():
    case=Case();result={'outcome':'NOT_COMPLETE'}
    with ExitStack() as scope:
        scope.enter_context(patch.object(daemon,'socket',SimpleNamespace(SOL_SOCKET=socket.SOL_SOCKET,SO_PEERCRED=1,timeout=socket.timeout)))
        scope.enter_context(patch.object(transport,'socket',SimpleNamespace(create_connection=case.connect)))
        try:case.run();result['outcome']='PASS_ISOLATED_MTLS_POST_BOUNDARY'
        except Exception as error:
            detail=str(error);result.update(step=case.step,code=detail if detail.isupper() and detail.replace('_','').isalnum() and len(detail)<80 else type(error).__name__)
        finally:result['cleanup']=case.cleanup()
    result.update(case.rows)
    if not all(result['cleanup'].values()):result['outcome']='NOT_COMPLETE'
    print(json.dumps(result,sort_keys=True),flush=True)


if __name__=='__main__':main()
