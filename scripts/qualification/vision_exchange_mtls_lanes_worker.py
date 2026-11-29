#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Actual mTLS, bounded fixture-only Gateway method slots; no native VM peers."""
from contextlib import ExitStack
import http.client
import json
from pathlib import Path
import socket
import sys
import threading
import time
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import urlencode

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE/'tests'))
import vision_exchange_mtls_worker as base
from vision_exchange_calibration_unit import CalibrationSplit,acquire

base.HERE=HERE
need=base.need
p=base.transport.p


class Transport:
    def __init__(self,case):
        self.case=case;self.get_gate=threading.Lock();self.post_gate=threading.Lock()
        self.post_attempts=[];self.get_attempts=[];self.connections=0

    def connect(self,address,timeout):
        self.connections+=1;return self.case.connect(address,timeout)

    def client(self,end):
        adapter=base.transport.Gateway(SimpleNamespace(wrap_socket=self.case.tls_connector));adapter.deadline=end;return adapter

    def context(self,source,epoch,frame,deadline):
        with acquire(self.get_gate,deadline):
            self.get_attempts.append((frame,deadline));value=self.client(deadline).context(source,epoch,frame)
            return value,time.monotonic()

    def publish(self,value,deadline):
        with acquire(self.post_gate,deadline):
            self.post_attempts.append(deadline);return self.client(deadline).publish(value)


class Case(base.Case):
    def __init__(self):
        super().__init__();self.broker=None;self.adapter=Transport(self);self.done={};self.target_threads=[];self.thread_errors={}

    def start_task(self,name,fn):
        def action():
            try:self.done[name]=(fn(),time.monotonic_ns())
            except Exception as error:self.thread_errors[name]=type(error).__name__
        t=threading.Thread(target=action,daemon=True);self.target_threads.append(t);t.start();return t

    def join_task(self,thread,name):
        thread.join(3);need(not thread.is_alive() and name in self.done and name not in self.thread_errors,'LANES_ASYNC_REQUEST_FAILED')
        return self.done[name]

    def submit_dto(self,role,value,deadline=None):
        header=dict(base.publish(value),exchangeEpoch=self.broker.live.epoch)
        return self.broker.request(role,header,value,deadline=deadline)[0]

    def read_context(self,raw,frame=None):
        return self.broker.request('context-read',dict(schemaVersion=1,operation='context',exchangeEpoch=self.broker.live.epoch,
            binding=raw['binding'],frame=frame or raw['frames'][-1]))

    def http(self,method,target,peer=0,body=None):
        # Negative assertions read the literal HTTP status; credentials are
        # ephemeral fixture-only identities from the same selected-Unit PKI.
        end=time.monotonic()+2
        with socket.create_connection(('127.0.0.1',self.port),timeout=2) as tcp:
            with self.tls[peer].wrap_socket(tcp,server_hostname='localhost') as wire:
                payload=b'' if body is None else p.dumps(body)
                request=(method+' '+target+' HTTP/1.1\r\nHost: 127.0.0.1:6443\r\nConnection: close\r\n'+
                    ('Content-Type: application/json\r\nContent-Length: '+str(len(payload))+'\r\n' if payload else '')+'\r\n').encode()+payload
                wire.settimeout(max(.001,end-time.monotonic()));wire.sendall(request)
                wire.settimeout(max(.001,end-time.monotonic()))
                response=http.client.HTTPResponse(wire);response.begin();status=response.status
                response.close();return status

    @staticmethod
    def query(raw):
        b=raw['binding'];return '/vision/v1/context?'+urlencode(dict(sourceId=b['sourceId'],sourceEpoch=b['sourceEpoch'],frame=raw['frames'][0]['frame']))

    def run(self):
        self.launch();self.switch(0)
        self.step='PRIME_EXACT_CAPTURES'
        first=self.pair(1);second=self.pair(2);unrelated=self.pair(3)
        need([r['frames'][0]['frame'] for r in (first,second,unrelated)]==[1,3,5],'LANES_FIXTURE_FRAME_ORDER_CHANGED')
        self.broker=CalibrationSplit(first['binding']['sourceId'],base.uid(1),base.uid(8),self.adapter,age_clock=time.monotonic)
        need(self.submit_dto('perception-publish',first)['state']=='ACCEPTED','LANES_FIRST_RAW_NOT_ACCEPTED')
        for frame in second['frames']:
            header,context=self.read_context(second,frame)
            need(header['state']=='CONTEXT' and context['frame']==frame,'LANES_SECOND_CONTEXT_NOT_PRIMED')
        a=base.assessment(first,1);b=base.assessment(second,2)
        self.step='REAL_GET_PENDING'
        get=self.start_task('get',lambda:self.broker.request('perception-publish',dict(schemaVersion=1,operation='status',
            binding=unrelated['binding'],frames=unrelated['frames'])))
        started=self.command('awaitget');need(started['getBegin'] and not started['getWriteBegin'] and not started['getRelease'],'LANES_GET_NOT_PENDING')

        self.step='REAL_POST_WITH_INDEPENDENT_SLOT'
        before=time.monotonic_ns();context,_=self.read_context(first);need(context['state']=='CONTEXT','LANES_FIRST_CONTEXT_NOT_AVAILABLE')
        deadline1=time.monotonic()+2
        first_post=self.start_task('post1',lambda:self.submit_dto('assessment-publish',a,deadline1))
        active=self.command('awaitpost')
        need(active['postAdmitted'][0] and not active['postWritten'][0] and not active['getWriteBegin'],'LANES_POST_NOT_CONCURRENT')
        need(self.command('status')['sequence']==1,'LANES_FIRST_REMOTE_COMMIT_NOT_VISIBLE')
        need(self.http('POST','/vision/v1/results',body=b)==403,'LANES_SECOND_POST_NOT_DENIED_WHILE_OCCUPIED')
        need(self.http('GET',self.query(first))==403,'LANES_SECOND_GET_NOT_DENIED_WHILE_OCCUPIED')
        need(self.http('POST','/vision/v1/results',peer=1,body=b)==403,'LANES_UNSELECTED_POST_NOT_DENIED')
        original_attempts=len(self.adapter.post_attempts);remaining=.035;expiry=time.monotonic()+remaining
        try:self.adapter.publish(b,expiry)
        except p.Invalid as error:need(str(error)=='EXCHANGE_DEADLINE','LANES_POST_DEADLINE_CHANGED')
        else:raise ValueError('LANES_EXPIRED_POST_SENT')
        need(len(self.adapter.post_attempts)==original_attempts,'LANES_EXPIRED_POST_ATTEMPTED')
        still=self.command('trace')
        need(not still['postWritten'][0] and not still['getWriteBegin'],'LANES_DEADLINE_WINDOW_MISSED')
        result1,ack1=self.join_task(first_post,'post1');need(result1['state']=='ACCEPTED','LANES_FIRST_POST_UNCONFIRMED')
        need(not self.command('trace')['getWriteBegin'],'LANES_FIRST_ACK_AFTER_GET_WRITE')
        need(self.submit_dto('perception-publish',second)['state']=='ACCEPTED','LANES_SECOND_RAW_NOT_ACCEPTED')
        deadline2=time.monotonic()+2
        result2=self.submit_dto('assessment-publish',b,deadline2);ack2=time.monotonic_ns()
        need(result2['state']=='ACCEPTED' and self.command('status')['sequence']==2,'LANES_SECOND_POST_UNCONFIRMED')
        need(not self.command('trace')['getWriteBegin'],'LANES_SECOND_ACK_AFTER_GET_WRITE')
        get_response,_=self.join_task(get,'get');need(get_response[0]['state']=='CALIBRATION','LANES_GET_RESULT_NOT_RETURNED')
        trace=self.command('trace');g0=trace['getBegin'];gw=trace['getWriteBegin'];gr=trace['getRelease']
        p1,p2=trace['postAdmitted'];a1,a2=trace['postWritten']
        need(g0<p1<a1<p2<a2<gw<=gr and 300<=(gw-g0)/1e6<=350,'LANES_SERVER_ORDER_INVALID')
        need(self.adapter.post_attempts==[deadline1,deadline2] and len(self.adapter.get_attempts)>=2
             and self.adapter.get_attempts[-2][1]==self.adapter.get_attempts[-1][1],'LANES_REQUEST_BUDGET_CHANGED')
        # No late/lower or duplicate publication may advance the current state.
        need(self.submit_dto('assessment-publish',b)['reason']=='IDEMPOTENT' and self.adapter.post_attempts==[deadline1,deadline2],
             'LANES_DUPLICATE_REACHED_WIRE')
        need(self.http('POST','/vision/v1/results',body=a)==400 and self.command('status')['sequence']==2,'LANES_REPLAY_ADVANCED_STATE')
        self.rows.update(getHoldMs=round((gw-g0)/1e6,3),getReleasedMs=round((gr-g0)/1e6,3),
            serverPostAdmittedAfterGetStartMs=[round((v-g0)/1e6,3) for v in (p1,p2)],
            serverPostAckWrittenAfterGetStartMs=[round((v-g0)/1e6,3) for v in (a1,a2)],
            clientAckFromFirstContextMs=[round((v-before)/1e6,3) for v in (ack1,ack2)],
            firstAckHoldMs=round((a1-p1)/1e6,3),acceptedSequences=[1,2],confirmedBothBeforeGetWrite=True,
            sameMethodGetAndPostDenied403=True,unselectedPostDenied403=True,expiredPostBudgetMs=35,
            expiredPostDidNotReachWire=True,originalTwoSecondBudgets=True,duplicateNoPost=True,replayDenied400=True)

    def cleanup(self):
        for thread in self.target_threads:thread.join(3)
        clean=super().cleanup()
        clean['requestsJoined']=not any(thread.is_alive() for thread in self.target_threads)
        clean['clientGatesReleased']=not self.adapter.get_gate.locked() and not self.adapter.post_gate.locked()
        if self.broker is not None and clean['requestsJoined']:self.broker.close()
        return clean


def main():
    case=Case();result={'outcome':'NOT_COMPLETE'}
    with ExitStack() as scope:
        scope.enter_context(patch.object(base.transport,'socket',SimpleNamespace(create_connection=case.adapter.connect)))
        try:case.run();result['outcome']='PASS_ISOLATED_MTLS_GATEWAY_METHOD_SLOTS'
        except Exception as error:
            detail=str(error);result.update(step=case.step,code=detail if detail.isupper() and detail.replace('_','').isalnum() and len(detail)<85 else type(error).__name__)
        finally:result['cleanup']=case.cleanup()
    result.update(case.rows)
    if not all(result['cleanup'].values()):result['outcome']='NOT_COMPLETE'
    print(json.dumps(result,sort_keys=True),flush=True)


if __name__=='__main__':main()
