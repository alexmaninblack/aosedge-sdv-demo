#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Temporary in-process numeric observers; installed code/authority is unchanged.

Only numeric frame counters and monotonic durations leave these observers.
No images, paths, credentials, binding/producer identities or error strings.
"""
import json
import math
import os
from pathlib import Path
import sys
import threading
import time

COUNT=0
LOCK=threading.Lock()

def emit(stage,**values):
    global COUNT
    # The observer has a hard bound and never changes a product result/error.
    try:
        assert stage in ('PROBE','PAIR','ADMIT','INGRESS','CONTEXT','POST','CALIBRATION','RAW','LATEST','ASSESSMENT')
        assert all(type(v) in (int,float,bool) and math.isfinite(v) and abs(v)<2**63 for v in values.values())
        with LOCK:
            if COUNT>=100000:return
            COUNT+=1
            line=json.dumps(dict(stage=stage,ns=time.monotonic_ns(),**values),separators=(',',':'))
            os.write(2,('VSTAGE '+line+'\n').encode())
    except (OSError,ValueError,AssertionError,TypeError):pass

def camera():
    from aos_camera_access.core import CameraAccess
    old_admit=CameraAccess.admit;old_pair=CameraAccess.take_pair
    def admit(self,metadata,payload):
        began=time.monotonic_ns()
        result=old_admit(self,metadata,payload)
        emit('ADMIT',frame=metadata['frame'],beginNs=began,durationNs=time.monotonic_ns()-began)
        return result
    def pair(self):
        began=time.monotonic_ns();result=old_pair(self)
        if result:
            emit('PAIR',frame=result[-1].info.frame,beginNs=began,
                 durationNs=time.monotonic_ns()-began,receivedNs=result[-1].received_ns,
                 olderReceivedNs=result[0].received_ns,bytes=sum(len(v.jpeg) for v in result))
        return result
    CameraAccess.admit=admit;CameraAccess.take_pair=pair

def ingress():
    from aos_camera_access.ingress import Multipart
    original=Multipart.frame
    def frame(self):
        began=time.monotonic_ns();result=original(self)
        emit('INGRESS',frame=result[0]['frame'],beginNs=began,durationNs=time.monotonic_ns()-began,bytes=len(result[1]))
        return result
    Multipart.frame=frame

def timings(value):
    source=value.get('timingsMs',{})
    return {k+'Ms':v for k,v in source.items() if k in ('decode','preprocess','total','autodrive','autosteer','autospeed') and type(v) in (int,float) and math.isfinite(v) and 0<=v<100000}

def exchange():
    from aos_vision_exchange.core import Exchange
    from aos_vision_exchange.transport import Gateway
    original=Exchange.request;context=Gateway.context;post=Gateway.publish
    def fetched(self,source,epoch,frame):
        began=time.monotonic_ns()
        try:
            result=context(self,source,epoch,frame)
            emit('CONTEXT',frame=frame,beginNs=began,durationNs=time.monotonic_ns()-began,available=result is not None)
            return result
        except Exception:
            emit('CONTEXT',frame=frame,beginNs=began,durationNs=time.monotonic_ns()-began,available=False);raise
    def published(self,value):
        assessment=value['assessment'] if value.get('kind')=='assessment-display' else value
        frame=assessment['frames'][-1]['frame'];began=time.monotonic_ns()
        try:
            result=post(self,value)
            emit('POST',frame=frame,beginNs=began,durationNs=time.monotonic_ns()-began,accepted=result is True)
            return result
        except Exception:
            emit('POST',frame=frame,beginNs=began,durationNs=time.monotonic_ns()-began,accepted=False);raise
    def requested(self,role,request,value=None):
        operation=request.get('operation');stage=None;frame=-1;extra={}
        if role=='perception-publish' and operation=='status' and 'frames' in request:
            stage='CALIBRATION';frame=request['frames'][-1]['frame']
        elif operation=='publish' and value is not None:
            stage='RAW' if role=='perception-publish' else 'ASSESSMENT';frame=value['frames'][-1]['frame'];extra=timings(value)
        began=time.monotonic_ns()
        try:
            result=original(self,role,request,value)
            if role=='perception-read' and operation=='latest' and result[1] is not None:
                emit('LATEST',frame=result[1]['frames'][-1]['frame'],beginNs=began,durationNs=time.monotonic_ns()-began)
            if stage:emit(stage,frame=frame,beginNs=began,durationNs=time.monotonic_ns()-began,accepted=result[0]['state'] in ('ACCEPTED','CALIBRATION'),**extra)
            return result
        except Exception:
            if stage:emit(stage,frame=frame,beginNs=began,durationNs=time.monotonic_ns()-began,accepted=False,**extra)
            raise
    Gateway.context=fetched;Gateway.publish=published;Exchange.request=requested

def main():
    role=sys.argv[1];assert role in ('camera','ingress','exchange') and len(sys.argv)==2
    expected={'camera':'camera_access_t','ingress':'camera_ingress_t','exchange':'vision_exchange_t'}
    assert Path('/proc/self/attr/current').read_text().strip().split(':')[2]==expected[role]
    root=Path('/var/aos/workdirs/sm/runtimes/systemd-slot-camera-access')
    slot=os.readlink(root/'active');assert slot in ('slots/a','slots/b')
    entry=root/slot/'bin/camera-access';assert entry.is_file() and not entry.is_symlink()
    # Import the exact installed sealed zip; never copy or modify its modules.
    sys.path.insert(0,str(entry))
    {'camera':camera,'ingress':ingress,'exchange':exchange}[role]()
    emit('PROBE',frame=-1,role={'camera':0,'ingress':1,'exchange':2}[role])
    sys.argv=[str(entry)]+(['--config',str(root/slot/'config/camera.json')] if role=='camera' else ['--'+role])
    from aos_camera_access.__main__ import main as original
    return original()

if __name__=='__main__':raise SystemExit(main())
