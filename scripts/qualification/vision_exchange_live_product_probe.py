# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Run the exact built zipapp under stock Exchange identity, observing only."""
import hashlib
import json
import math
import os
from pathlib import Path
import signal
import sys
import threading
import time

LIMIT=512
WINDOW_NS=36_000_000_000


def emit(kind,**values):
    os.write(2,('VXSHORT '+json.dumps(dict(kind=kind,**values),sort_keys=True,separators=(',',':'))+'\n').encode())


def stats(values):
    values=sorted(values)
    return dict(n=len(values),p50Ms=round(values[math.ceil(len(values)*.5)-1],3) if values else None,
        p95Ms=round(values[math.ceil(len(values)*.95)-1],3) if values else None,
        maxMs=round(values[-1],3) if values else None)


def key(value):
    current=value['frames'][-1];producer=value['producer']
    return producer['epoch'],producer['sequence'],current['frame'],current['simulationTimeNs']


def observe_summary(posts,gets,overflow):
    committed=[row['key'] for row in posts if row['committed']]
    epochs=len({row[0] for row in committed});order=all(a[1]<b[1] and a[2]<b[2] and a[3]<b[3] for a,b in zip(committed,committed[1:]))
    return dict(postAttempts=len(posts),postAcknowledged=sum(row['status']==202 and row['current'] for row in posts),
        localCommits=len(committed),ordered=epochs==1 and order,producerEpochCount=epochs,overflow=overflow,
        keyPairs=[[row[1],row[2]] for row in committed],postRoundTrip=stats([row['ms'] for row in posts]),
        postHttp4xx=sum(400<=row['status']<500 for row in posts),postTransportErrors=sum(row['status']==0 for row in posts),
        ackCommitKeyMismatch=sum(row['mismatch'] for row in posts),
        getRoundTrip=stats([row[0] for row in gets]),getHttp2xx=sum(200<=row[1]<300 for row in gets),
        getHttp4xx=sum(400<=row[1]<500 for row in gets),getTransportErrors=sum(row[1]==0 for row in gets))


def main(expected):
    assert sys.argv[1:]==['exchange'] and Path('/proc/self/attr/current').read_text().strip().split(':')[2]=='vision_exchange_t','PRODUCT_DOMAIN_REQUIRED'
    entry=Path('/run/aos-vision-stage-profile/camera-access')
    info=entry.lstat()
    assert entry.is_file() and not entry.is_symlink() and info.st_uid==0 and info.st_mode&0o777==0o444 and info.st_size<=131072,'PRODUCT_PAYLOAD_MODE'
    assert hashlib.sha256(entry.read_bytes()).hexdigest()==expected,'PRODUCT_PAYLOAD_PIN_INVALID'
    sys.path.insert(0,str(entry))
    from aos_camera_access import __main__ as camera
    from aos_vision_exchange import core,daemon,transport,feature_profile
    assert feature_profile.NATIVE_DISPLAY is True and all(module.__file__.startswith(str(entry)+'/')
        for module in (camera,core,daemon,transport,feature_profile)),'PRODUCT_PAYLOAD_IMPORT_ORIGIN'
    begin=None;posts=[];gets=[];overflow=False;local=threading.local()
    original_exchange=transport.Gateway.exchange;original_remember=core.Exchange.remember

    def arm(*_):
        nonlocal begin
        if begin is None:begin=time.monotonic_ns()

    def wire(self,method,path,value=None):
        nonlocal overflow
        if method=='POST':local.post=None
        start=time.monotonic_ns()
        if begin is None or not begin<=start<begin+WINDOW_NS:return original_exchange(self,method,path,value)
        status=0;current=False
        try:
            result=original_exchange(self,method,path,value);status=result[0]
            current=status==202 and type(result[1]) is dict and result[1].get('reason')=='CURRENT'
            return result
        finally:
            duration=(time.monotonic_ns()-start)/1e6
            if method=='GET':
                if len(gets)<LIMIT:gets.append((duration,status))
                else:overflow=True
            elif method=='POST':
                if len(posts)<LIMIT:
                    row=dict(key=key(value.get('assessment',value)),status=status,current=current,committed=False,mismatch=False,ms=duration)
                    posts.append(row);local.post=row
                else:overflow=True

    def remember(self,kind,value):
        result=original_remember(self,kind,value)
        if kind=='assessment':
            row=getattr(local,'post',None);local.post=None
            if row is not None:
                row['committed']=row['current'] and row['key']==key(value)
                row['mismatch']=not row['committed']
        return result

    transport.Gateway.exchange=wire;core.Exchange.remember=remember
    signal.signal(signal.SIGUSR1,arm);sys.argv=[str(entry),'--exchange']
    emit('READY',patchVerified=True)
    try:return camera.main()
    finally:
        if begin is not None:
            emit('SUMMARY',**observe_summary(posts,gets,overflow),payloadVerified=True,injectedDelayMs=0,
                 observedSeconds=round(min(WINDOW_NS,time.monotonic_ns()-begin)/1e9,3))
