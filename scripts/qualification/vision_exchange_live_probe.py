# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Fixed /run Exchange probe. No hot-path journal or network I/O is added."""
from bisect import bisect_right
from collections import deque
import hashlib
import json
import math
import os
from pathlib import Path
import signal
import sys
import threading
import time
import types

WINDOW_NS=60_000_000_000
LIMIT=5000
PREFIX='VXSHORT '
DELAY_NS=300_000_000
RENDEZVOUS_NS=600_000_000
STIMULUS_EARLIEST_NS=12_000_000_000
STIMULUS_LATEST_NS=17_000_000_000


def stats(values):
    values=sorted(values)
    if not values:return dict(n=0,p50Ms=None,p95Ms=None,maxMs=None)
    return dict(n=len(values),p50Ms=round(values[math.ceil(len(values)*.5)-1],4),
        p95Ms=round(values[math.ceil(len(values)*.95)-1],4),maxMs=round(values[-1],4))


def summarize(gateway,reads,begin,stop,overflow=False):
    end=min(stop,begin+WINDOW_NS)
    gw=sorted(row for row in gateway if begin<=row[0]<=row[1]<=end)
    latest=[row for row in reads if begin<=row[0]<=row[1]<=end]
    starts=[row[0] for row in gw];during=[];done_inside=[];lower_bound=[]
    for start,finish,wait,state in latest:
        n=bisect_right(starts,start)-1
        if n<0 or start>=gw[n][1]:continue
        during.append((start,finish,wait,state))
        if finish<gw[n][1] and state=='RESULT':
            done_inside.append(finish-start);lower_bound.append(gw[n][1]-finish)
    gateway_stats={}
    for kind in ('GET','POST'):
        rows=[v for v in gw if v[2]==kind]
        duration=[(v[1]-v[0])/1e6 for v in rows]
        gateway_stats[kind]=dict(stats(duration),http2xx=sum(200<=v[3]<300 for v in rows),
            http4xx=sum(400<=v[3]<500 for v in rows),http5xx=sum(500<=v[3]<600 for v in rows),
            transportErrors=sum(v[3]==0 for v in rows),atLeast100Ms=sum(v>=100 for v in duration),atLeast300Ms=sum(v>=300 for v in duration))
    return dict(recordedSeconds=round(max(0,end-begin)/1e9,4),overflow=overflow,gateway=gateway_stats,
        latest=stats([(e-s)/1e6 for s,e,_,_ in latest]),latestRawLockWait=stats([w/1e6 for _,_,w,_ in latest if w is not None]),
        latestStates={k:sum(v[3]==k for v in latest) for k in ('RESULT','UNCHANGED','UNAVAILABLE','ERROR')},
        latestStartedDuringGateway=len(during),latestRawLockWaitDuringGateway=stats([w/1e6 for _,_,w,_ in during if w is not None]),
        readyReadFinishedBeforeGateway=stats([v/1e6 for v in done_inside]),
        oldLockWaitLowerBoundForThoseReads=stats([v/1e6 for v in lower_bound]))


def emit(kind,**values):
    os.write(2,(PREFIX+json.dumps(dict(kind=kind,**values),sort_keys=True,separators=(',',':'))+'\n').encode())


class DelayOnce:
    """One read-only reply rendezvous, then hold one genuine authenticated GET."""
    def __init__(self):
        self.lock=threading.Lock();self.entered=threading.Event();self.state='NOT_ARMED'
        self.delay_begin=self.delay_end=self.status_hold_ns=None
        self.intent_ns=None

    def rendezvous(self,offset,deadline,unread,select_frame=None):
        if not unread or not STIMULUS_EARLIEST_NS<=offset<STIMULUS_LATEST_NS:return
        with self.lock:
            if self.state!='NOT_ARMED':return
            self.state='WAITING';self.intent_ns=time.monotonic_ns()
            if select_frame:select_frame(self.intent_ns)
        budget=min(RENDEZVOUS_NS/1e9,max(0,deadline-time.monotonic()-.03))
        self.entered.wait(budget)
        with self.lock:
            if self.state=='WAITING':self.state='RENDEZVOUS_EXPIRED'
            self.status_hold_ns=time.monotonic_ns()-self.intent_ns
        return True

    def after_get(self,status,deadline):
        with self.lock:
            if self.state!='WAITING':return
            if status!=200 or deadline-time.monotonic()<.35:
                self.state='GET_NOT_ELIGIBLE';self.entered.set();return
            self.state='HOLDING';self.delay_begin=time.monotonic_ns();self.entered.set()
        # Sleep only here, never under the short raw-slot lock. The original
        # operation lock and original absolute request deadline remain in force.
        time.sleep(DELAY_NS/1e9)
        with self.lock:
            self.delay_end=time.monotonic_ns();self.state='COMPLETE'
        return True

    def summary(self,replies):
        during=[]
        if self.delay_end is not None:
            during=[(begin,end,state) for begin,end,state in replies if self.delay_begin<=begin<=end<self.delay_end]
        return dict(state=self.state,requestedDelayMs=DELAY_NS/1e6,attempts=int(self.intent_ns is not None),
            statusRendezvousMs=None if self.status_hold_ns is None else round(self.status_hold_ns/1e6,3),
            guestDelayBeginNs=self.delay_begin,guestDelayEndNs=self.delay_end,
            actualDelayMs=None if self.delay_end is None else round((self.delay_end-self.delay_begin)/1e6,3),
            completedLatestInside=len(during),states={k:sum(row[2]==k for row in during) for k in ('RESULT','UNCHANGED','UNAVAILABLE')},
            latestInside=stats([(end-start)/1e6 for start,end,_ in during]),
            readyReadLeadBeforeRelease=stats([(self.delay_end-end)/1e6 for _,end,st in during if st=='RESULT']))


def producer_key(value):return value['epoch'],value['sequence']


def capture_key(binding,frame):
    # Used only for an exact in-memory join; never exported.
    return tuple(binding[k] for k in ('componentEpoch','sourceId','sourceEpoch','cameraId','calibrationId'))+tuple(
        frame[k] for k in ('frame','simulationTimeNs','sensorSimulationTimeNs','sha256'))


class FrameTrace:
    """One joined raw result, context and interpreted POST, without hot-path I/O."""
    def __init__(self):
        self.target=None;self.marks={};self.assessment_ms=None;self.http=None;self.recent=deque(maxlen=8)
        self.status_candidate=None

    def mark(self,name,stamp=None):self.marks.setdefault(name,time.monotonic_ns() if stamp is None else stamp)

    def remember(self,value,stamp):
        self.recent.append((self.raw_key(value),stamp))

    def arm(self,candidate,stamp):
        self.status_candidate=candidate;self.mark('statusReady',stamp)

    def choose_delivered(self,value,stamp,delay):
        # Perception can publish a newer result during the status rendezvous.
        # Join the exact latest DTO that is actually returned during the hold.
        if self.target is not None or delay.delay_begin is None or stamp<delay.delay_begin or (
                delay.delay_end is not None and stamp>=delay.delay_end):return False
        key=self.raw_key(value)
        for published,committed in reversed(tuple(self.recent)):
            if published==key:
                self.target=key;self.mark('rawCommitted',committed);self.mark('latestFramed',stamp);return True
        return False

    @staticmethod
    def raw_key(value):return producer_key(value['producer']),capture_key(value['binding'],value['frames'][-1])

    def context(self,value):
        try:return self.target is not None and self.target[1]==capture_key(value['binding'],value['frame'])
        except (KeyError,TypeError):return False

    def raw(self,value):
        return self.target==self.raw_key(value)

    def assessment(self,value):
        try:return self.target==(producer_key(value['input']),capture_key(value['binding'],value['frames'][-1]))
        except (KeyError,TypeError,IndexError):return False

    def summary(self,delay):
        names=('rawCommitted','statusReady','statusWireDone','latestFramed','latestWireDone','contextFramed',
               'contextLockTry','contextLockAcquired','contextWireDone','assessmentFramed','assessmentLockTry',
               'assessmentLockAcquired','postStart','postEnd','assessmentWireDone')
        m=dict(self.marks);base=m.get('rawCommitted')
        if delay.delay_begin is not None:m['gatewayHoldBegin']=delay.delay_begin
        if delay.delay_end is not None:m['gatewayHoldEnd']=delay.delay_end
        def delta(a,b):return round((m[b]-m[a])/1e6,4) if a in m and b in m and m[a]<=m[b] else None
        covered=None
        if {'contextLockTry','contextLockAcquired','gatewayHoldBegin','gatewayHoldEnd'}<=set(m):
            covered=round(max(0,min(m['contextLockAcquired'],m['gatewayHoldEnd'])-max(m['contextLockTry'],m['gatewayHoldBegin']))/1e6,4)
        return dict(exactFrameJoined=self.target is not None and all(k in m for k in names),
            statusCandidateWasDifferent=None if self.target is None else self.status_candidate!=self.target,
            injectedGetHeldContextLock=covered is not None and covered>=250 and m['contextLockAcquired']>=m['gatewayHoldEnd'],
            relativeToRawMs={} if base is None else {k:round((v-base)/1e6,4) for k,v in m.items()},
            stagesMs=dict(statusHold=delta('statusReady','statusWireDone'),latestRead=delta('latestFramed','latestWireDone'),
                latestToContext=delta('latestWireDone','contextFramed'),contextLockWait=delta('contextLockTry','contextLockAcquired'),
                contextWaitCoveredByInjectedGet=covered,contextAfterLock=delta('contextLockAcquired','contextWireDone'),
                contextToAssessmentPublish=delta('contextWireDone','assessmentFramed'),assessmentReportedCompute=self.assessment_ms,
                assessmentPublishLockWait=delta('assessmentLockTry','assessmentLockAcquired'),
                gatewayPost=delta('postStart','postEnd'),latestToPostAck=delta('latestWireDone','postEnd'),
                rawToPostAck=delta('rawCommitted','postEnd')),
            assessmentPostHttpStatus=self.http)


def install(module,source):
    from importlib import import_module
    package=import_module('aos_vision_exchange');name=package.__name__+'.'+module
    assert name not in sys.modules,'PROBE_MODULE_ALREADY_IMPORTED'
    value=types.ModuleType(name);value.__package__=package.__name__;value.__file__=__file__
    sys.modules[name]=value;setattr(package,module,value)
    exec(compile(source,'<retained-exchange-'+module+'>','exec'),value.__dict__)


def main(core_source,daemon_source,pins,delay_300=False,profile_frame=False):
    assert sys.argv[1:]==['exchange'] and Path('/proc/self/attr/current').read_text().strip().split(':')[2]=='vision_exchange_t','PROBE_DOMAIN_REQUIRED'
    root=Path('/var/aos/workdirs/sm/runtimes/systemd-slot-camera-access');slot=os.readlink(root/'active')
    assert slot in ('slots/a','slots/b'),'PROBE_SLOT_INVALID'
    entry=root/slot/'bin/camera-access';assert entry.is_file() and not entry.is_symlink(),'PROBE_SEALED_PAYLOAD_REQUIRED'
    assert [hashlib.sha256(v).hexdigest() for v in (core_source,daemon_source)]==pins,'PROBE_PATCH_PIN_INVALID'
    sys.path.insert(0,str(entry));install('core',core_source);install('daemon',daemon_source)
    from aos_vision_exchange.core import Exchange
    from aos_vision_exchange.daemon import Server
    from aos_vision_exchange.transport import Gateway
    from aos_camera_access.__main__ import main as original
    from vision_common import ipc,protocol as p
    began=None;reads=[];gateway=[];overflow=False;local=threading.local()
    get=Gateway.exchange;request=Exchange.request;init=Exchange.__init__
    serve=Server.serve;server_init=Server.__init__;send=ipc.send;receive=ipc.receive
    delay=DelayOnce() if delay_300 else None;trace=FrameTrace() if profile_frame else None
    replies=[];published=consumed=None

    def arm(*_):
        nonlocal began
        if began is None:began=time.monotonic_ns()

    def in_window():
        if began is None:return None
        start=time.monotonic_ns()
        return start if start-began<WINDOW_NS else None

    def add(target,row):
        nonlocal overflow
        if len(target)<LIMIT:target.append(row)
        else:overflow=True

    class ObservedLock:
        def __init__(self,lock):self.lock=lock
        def __enter__(self):return self.lock.__enter__()
        def __exit__(self,*exc):return self.lock.__exit__(*exc)
        def release(self):return self.lock.release()
        def acquire(self,*args,**kwargs):
            if not getattr(local,'watch',False):return self.lock.acquire(*args,**kwargs)
            start=time.monotonic_ns()
            try:return self.lock.acquire(*args,**kwargs)
            finally:local.wait=time.monotonic_ns()-start

    def initialized(self,*args,**kwargs):
        init(self,*args,**kwargs);self.raw_lock=ObservedLock(self.raw_lock)

    class SerialLock:
        def __init__(self,lock):self.lock=lock
        def __enter__(self):return self.lock.__enter__()
        def __exit__(self,*exc):return self.lock.__exit__(*exc)
        def release(self):return self.lock.release()
        def acquire(self,*args,**kwargs):
            stage=getattr(local,'trace_stage',None)
            if stage not in ('context','assessment'):return self.lock.acquire(*args,**kwargs)
            trace.mark(stage+'LockTry')
            acquired=self.lock.acquire(*args,**kwargs)
            if acquired:trace.mark(stage+'LockAcquired')
            return acquired

    def server_initialized(self,*args,**kwargs):
        server_init(self,*args,**kwargs);self.lock=SerialLock(self.lock)

    def exchanged(self,method,path,value=None):
        start=in_window()
        if start is None:return get(self,method,path,value)
        status=0
        traced_post=trace and method=='POST' and getattr(local,'trace_stage',None)=='assessment' and trace.assessment(value.get('assessment',value))
        if traced_post:trace.mark('postStart',start)
        try:
            reply=get(self,method,path,value);status=reply[0]
            if delay and method=='GET' and getattr(local,'role',None)=='perception-publish' and path.startswith('/vision/v1/context?'):
                if delay.after_get(status,self.deadline):p.require(self.deadline>time.monotonic(),'GATEWAY_DEADLINE')
            return reply
        finally:
            stop=time.monotonic_ns();add(gateway,(start,stop,method,status))
            if traced_post:trace.mark('postEnd',stop);trace.http=status

    def requested(self,role,header,value=None,*,deadline=None):
        nonlocal published,consumed
        start=in_window() if role=='perception-read' and header.get('operation')=='latest' else None
        if start is None:
            reply=request(self,role,header,value,deadline=deadline)
            if delay and role=='perception-publish' and header.get('operation')=='publish' and reply[0]['reason']=='CURRENT':
                published=producer_key(value['producer'])
                if trace:trace.remember(value,time.monotonic_ns())
            if delay and role=='perception-read' and header.get('operation')=='latest' and reply[0]['state']=='RESULT':consumed=producer_key(reply[1]['producer'])
            return reply
        local.watch=True;local.wait=None;state='ERROR'
        try:
            reply=request(self,role,header,value,deadline=deadline);state=reply[0]['state']
            if delay:
                if state=='RESULT':
                    consumed=producer_key(reply[1]['producer'])
                    if trace:trace.choose_delivered(reply[1],start,delay)
                local.latest_reply=(start,state)
            return reply
        finally:
            local.watch=False;add(reads,(start,time.monotonic_ns(),local.wait,state))

    def serving(self,listener,role):
        local.role=role
        return serve(self,listener,role)

    def receiving(connection,deadline,maximum=ipc.MAX_RESULT):
        value=receive(connection,deadline,maximum)
        role=getattr(local,'role',None)
        if type(value) is not dict:
            local.trace_stage=None;return value
        if role=='context-read':
            local.trace_stage=None
            if value.get('operation')=='context' and trace.context(value):
                local.trace_stage='context';trace.mark('contextFramed')
        elif role=='assessment-publish':
            local.trace_stage=None
            if value.get('kind')=='assessment' and trace.assessment(value):
                local.trace_stage='assessment';trace.mark('assessmentFramed')
                timings=value.get('timingsMs');timing=timings.get('total') if type(timings) is dict else None
                if type(timing) in (int,float) and math.isfinite(timing) and 0<=timing<=60000:trace.assessment_ms=round(timing,4)
        return value

    def sending(connection,value,deadline,maximum=ipc.MAX_RESULT):
        role=getattr(local,'role',None)
        held=False
        if began is not None and role=='assessment-publish' and value.get('state')=='STATUS' and value.get('reason')=='READY':
            # The original handler releases its serial lock before ipc.send.
            current=trace.recent[-1][0] if trace and trace.recent else None
            unread=current[0]!=consumed if current is not None else not trace and published is not None and published!=consumed
            held=delay.rendezvous(time.monotonic_ns()-began,deadline,unread,(lambda stamp:trace.arm(current,stamp)) if trace else None)
        send(connection,value,deadline,maximum)
        if trace:
            if held:trace.mark('statusWireDone')
            if role=='context-read' and getattr(local,'trace_stage',None)=='context' and value.get('kind')=='context' and trace.context(value):
                trace.mark('contextWireDone')
            if role=='assessment-publish' and getattr(local,'trace_stage',None)=='assessment' and value.get('state') in ('ACCEPTED','REJECTED'):
                trace.mark('assessmentWireDone')
        pending=getattr(local,'latest_reply',None) if role=='perception-read' else None
        if pending and (pending[1]=='RESULT' and value.get('kind')=='perception' or
                        pending[1]!='RESULT' and value.get('state')==pending[1]):
            add(replies,(pending[0],time.monotonic_ns(),pending[1]));local.latest_reply=None
            if trace and pending[1]=='RESULT' and trace.raw(value):trace.mark('latestWireDone')

    Exchange.__init__=initialized;Exchange.request=requested;Gateway.exchange=exchanged
    if delay:Server.serve=serving;ipc.send=sending
    if trace:Server.__init__=server_initialized;ipc.receive=receiving
    signal.signal(signal.SIGUSR1,arm);sys.argv=[str(entry),'--exchange']
    emit('READY',patchVerified=True)
    try:return original()
    finally:
        if began is not None:
            summary=summarize(gateway,reads,began,time.monotonic_ns(),overflow)
            if delay:summary['stimulus']=delay.summary(replies)
            if trace:summary['frameProfile']=trace.summary(delay)
            emit('SUMMARY',**summary)
