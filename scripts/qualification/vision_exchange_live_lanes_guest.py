# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Append to the pinned /run probe. Both arms use identical Exchange behavior."""
from contextlib import contextmanager
import copy

LANE_SECONDS = 27
LANE_WINDOWS = ((4, 10), (15, 21))


def lane_source(raw, kind):
    def replace(before, after):
        nonlocal raw
        assert raw.count(before) == 1, 'LANES_GUEST_ANCHOR_CHANGED'
        raw = raw.replace(before, after, 1)
    if kind == 'daemon':
        replace('''                    if request['operation']=='latest':  # Valid only on perception-read.
                        header,body=self.exchange.request(role,request,deadline=deadline)
                    else:''', '''                    measured=self.lane_calibration(role,request,deadline)
                    if measured is not None:header,body=measured
                    elif request['operation']=='latest':  # Valid only on perception-read.
                        header,body=self.exchange.request(role,request,deadline=deadline)
                    else:''')
    else:
        assert kind == 'transport'
        replace("+('Content-Type: application/json", "+('X-SDV-Vision-Lanes: '+str(self.lane_phase)+'\\r\\n' if getattr(self,'lane_phase',0) and method=='GET' else '')\n            +('Content-Type: application/json")
        replace('timeout(connection);connection.sendall(request);pending=bytearray()',
                "timeout(connection);connection.sendall(request);pending=bytearray()\n                if getattr(self,'lane_sent',None) is not None:self.lane_sent()")
    return raw


def lanes_main(core_source, daemon_source, transport_source, pins):
    assert sys.argv[1:]==['exchange'] and Path('/proc/self/attr/current').read_text().strip().split(':')[2]=='vision_exchange_t','PROBE_DOMAIN_REQUIRED'
    root=Path('/var/aos/workdirs/sm/runtimes/systemd-slot-camera-access');slot=os.readlink(root/'active')
    assert slot in ('slots/a','slots/b'),'PROBE_SLOT_INVALID'
    entry=root/slot/'bin/camera-access';assert entry.is_file() and not entry.is_symlink(),'PROBE_SEALED_PAYLOAD_REQUIRED'
    assert [hashlib.sha256(v).hexdigest() for v in (core_source,daemon_source,transport_source)]==pins,'LANES_PATCH_PIN_INVALID'
    sys.path.insert(0,str(entry));install('core',core_source);install('transport',transport_source);install('daemon',daemon_source)
    from aos_vision_exchange.core import Exchange
    from aos_vision_exchange.daemon import Server
    from aos_vision_exchange.transport import Gateway
    from aos_camera_access.__main__ import main as original
    from vision_common import ipc,protocol as p

    begin=None;active=None;published=None;consumed=None
    phases=[dict(phase=i+1,attempted=False,claimed=False,tagged=0,clientPost=[],event=threading.Event()) for i in range(2)]
    state=threading.Lock();get_gate=threading.Lock();local=threading.local()
    get=Gateway.exchange;request=Exchange.request;serve=Server.serve;send=ipc.send

    def arm(*_):
        nonlocal begin
        if begin is None:begin=time.monotonic_ns()

    def position():return -1 if begin is None else (time.monotonic_ns()-begin)/1e9

    @contextmanager
    def timed(lock,end):
        left=end-time.monotonic();p.require(left>0 and lock.acquire(timeout=left),'EXCHANGE_DEADLINE')
        try:
            p.require(time.monotonic()<end,'EXCHANGE_DEADLINE');yield
        finally:lock.release()

    def instrumented(self,method,path,value=None):
        if method=='GET':
            end=self.deadline;p.require(end is not None,'LANES_GET_BUDGET_MISSING')
            with timed(get_gate,end):return get(self,method,path,value)
        selected=None
        with state:
            if active and active.get('target') and FrameTrace.raw_key_from_assessment(value.get('assessment',value))==active['target']:
                selected=active
                if len(selected['clientPost'])<4:selected['clientPost'].append(dict(beginNs=time.monotonic_ns(),endNs=None,http=None))
                else:selected=None
        status=None
        try:
            reply=get(self,method,path,value);status=reply[0];return reply
        finally:
            if selected:
                selected['clientPost'][-1].update(endNs=time.monotonic_ns(),http=status)

    def ready(self,role,header,value=None,*,deadline=None):
        nonlocal published,consumed
        result=request(self,role,header,value,deadline=deadline)
        if role=='perception-publish' and header['operation']=='publish' and result[0]['reason']=='CURRENT':
            with state:published=(FrameTrace.raw_key(value),time.monotonic_ns())
        if role=='perception-read' and header['operation']=='latest' and result[0]['state']=='RESULT':
            raw=result[1];key=FrameTrace.raw_key(raw)
            with state:
                consumed=key
                if active and active['event'].is_set() and active.get('wireDoneNs') is None and 'target' not in active:
                    active.update(target=key,targetFrame=raw['frames'][-1]['frame'],latestNs=time.monotonic_ns())
        return result

    def serving(self,listener,role):
        local.role=role
        return serve(self,listener,role)

    def sending(connection,value,deadline,maximum=ipc.MAX_RESULT):
        nonlocal active
        row=None
        if getattr(local,'role',None)=='assessment-publish' and value.get('state')=='STATUS' and value.get('reason')=='READY':
            pos=position()
            with state:
                for phase,(first,last) in zip(phases,LANE_WINDOWS):
                    if first<=pos<last and not phase['attempted'] and published and published[0]!=consumed and time.monotonic_ns()-published[1]<500_000_000:
                        if active is None or active.get('finished'):row=active=phase;row.update(attempted=True,waitNs=time.monotonic_ns());break
            if row is not None:
                row['event'].wait(min(.6,max(0,deadline-time.monotonic()-.04)))
                with state:
                    row['rendezvous']=row['event'].is_set()
                    if not row['rendezvous']:row['finished']=True
                # Ensure the already-sent authenticated GET gets a short head start.
                if row['rendezvous']:time.sleep(min(.02,max(0,deadline-time.monotonic()-.02)))
        return send(connection,value,deadline,maximum)

    def calibration(self,role,header,deadline):
        if role!='perception-publish' or header.get('operation')!='status' or not ('binding' in header and 'frames' in header):return None
        with state:
            row=active
            if row is None or row['claimed'] or row.get('finished'):return None
        p.fields(header,('schemaVersion','operation','binding','frames'))
        p.require(type(header['schemaVersion']) is int and header['schemaVersion']==1,'SCHEMA_INVALID')
        binding=header['binding'];frames=header['frames'];p.binding(binding);p.frames(frames)
        with timed(self.lock,deadline):
            exchange=self.exchange;exchange.expire()
            p.require(exchange.active,'EXCHANGE_DETACHED')
            p.require(binding['sourceId']==exchange.source and binding['componentEpoch']==exchange.component,'NATIVE_SELECTION_MISMATCH')
            keys=[p.digest(dict(binding=binding,frame=f)) for f in frames]
            if exchange.raw is None or frames[-1]['frame']<=exchange.raw['frames'][-1]['frame'] or all(key in exchange.contexts for key in keys):return None
            staged=Exchange(exchange.source,exchange.component,None,None,clock=exchange.clock,epoch=exchange.epoch)
            for key in keys:
                if key in exchange.contexts:staged.contexts[key]=copy.deepcopy(exchange.contexts[key])
        with state:
            if row.get('finished'):return None
            row['claimed']=True
        captured={}

        def fetch(source,epoch,frame):
            with timed(self.lock,deadline):p.require(self.exchange is exchange and exchange.active,'EXCHANGE_DETACHED')
            peer=Gateway(self.gateway.tls);peer.deadline=deadline
            if row['tagged']==0:
                row['tagged']=1;row['taggedFrame']=frame;peer.lane_phase=row['phase']
                def sent():
                    with state:row['sentNs']=time.monotonic_ns();row['event'].set()
                peer.lane_sent=sent
            value=peer.context(source,epoch,frame);stamp=exchange.clock()
            if getattr(peer,'lane_phase',0):
                with state:row['wireDoneNs']=time.monotonic_ns();row['getReturned']=value is not None
            captured[frame]=stamp
            with timed(self.lock,deadline):p.require(self.exchange is exchange and exchange.active,'EXCHANGE_DETACHED')
            return value

        try:
            staged.fetch=fetch;reply=staged.request('perception-publish',header)
            with timed(self.lock,deadline):
                p.require(self.exchange is exchange and exchange.active,'EXCHANGE_DETACHED')
                exchange.expire();now=exchange.clock();pending=[]
                for key,frame in zip(keys,frames):
                    if key not in staged.contexts:continue
                    value,stamp=staged.contexts[key];stamp=captured.get(frame['frame'],stamp)
                    p.require(now-stamp<=1,'CONTEXT_CAPTURE_EXPIRED')
                    if key in exchange.contexts:p.require(exchange.contexts[key][0]==value,'AUTHENTICATED_CAPTURE_MISMATCH')
                    else:pending.append((key,value,stamp))
                for key,value,stamp in pending:exchange.contexts[key]=(value,stamp)
                while len(exchange.contexts)>128:exchange.contexts.popitem(last=False)
            return reply
        finally:
            with state:row['finished']=True

    def assessment_key(value):
        return producer_key(value['input']),capture_key(value['binding'],value['frames'][-1])

    FrameTrace.raw_key_from_assessment=staticmethod(assessment_key)
    Server.lane_calibration=calibration;Server.serve=serving;Gateway.exchange=instrumented;Exchange.request=ready;ipc.send=sending
    signal.signal(signal.SIGUSR1,arm);sys.argv=[str(entry),'--exchange']
    emit('READY',patchVerified=True)
    try:return original()
    finally:
        if begin is not None:
            rows=[{k:v for k,v in row.items() if k not in ('event','target')} for row in phases]
            emit('SUMMARY',lanePhases=rows,recordedSeconds=round((time.monotonic_ns()-begin)/1e9,3))
