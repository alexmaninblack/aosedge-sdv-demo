# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Unit-only split of a captured Perception status GET from the mutation lock.

One original Exchange retains raw, interpreted, high-water and cache state.
Only the two exact frame-context rows of one read-only calibration request are
staged. All other operations, including Assessment publication, remain serial.
This is not a daemon replacement and does not change Gateway admission.
"""
from contextlib import contextmanager
import copy
import threading
import time

from aos_vision_exchange.core import Exchange
from vision_common import protocol as p


@contextmanager
def acquire(lock,deadline):
    left=deadline-time.monotonic()
    p.require(left>0 and lock.acquire(timeout=left),'EXCHANGE_DEADLINE')
    try:
        p.require(time.monotonic()<deadline,'EXCHANGE_DEADLINE')
        yield
    finally:lock.release()


class CalibrationSplit:
    def __init__(self,source,component,epoch,gateway,*,age_clock,split=True):
        self.serial=threading.Lock();self.local=threading.local();self.gateway=gateway;self.split=split
        self.live=Exchange(source,component,self.context,self.post,clock=age_clock,epoch=epoch)

    def context(self,source,epoch,frame):return self.gateway.context(source,epoch,frame,self.local.deadline)[0]
    def post(self,value):return self.gateway.publish(value,self.local.deadline)

    def request(self,role,request,value=None,*,deadline=None):
        now=time.monotonic();end=now+2 if deadline is None else deadline
        p.require(now<end<=now+2,'EXCHANGE_DEADLINE')
        if self.split and role=='perception-publish' and request.get('operation')=='status' and ('binding' in request or 'frames' in request):
            return self.calibration(request,end)
        if request.get('operation')=='latest':return self.live.request(role,request,value,deadline=end)
        with acquire(self.serial,end):
            self.local.deadline=end
            try:return self.live.request(role,request,value)
            finally:del self.local.deadline

    def calibration(self,request,deadline):
        p.fields(request,('schemaVersion','operation','binding','frames'))
        p.require(type(request['schemaVersion']) is int and request['schemaVersion']==1,'SCHEMA_INVALID')
        binding=request['binding'];frames=request['frames'];p.binding(binding);p.frames(frames)
        with acquire(self.serial,deadline):
            current=self.live;current.expire()
            p.require(current.active,'EXCHANGE_DETACHED')
            p.require(binding['sourceId']==current.source and binding['componentEpoch']==current.component,'NATIVE_SELECTION_MISMATCH')
            keys=[p.digest(dict(binding=binding,frame=f)) for f in frames]
            staged=Exchange(current.source,current.component,None,None,clock=current.clock,epoch=current.epoch)
            for key in keys:
                if key in current.contexts:staged.contexts[key]=copy.deepcopy(current.contexts[key])
        captured={}
        def fetch(source,epoch,frame):
            with acquire(self.serial,deadline):p.require(self.live is current and current.active,'EXCHANGE_DETACHED')
            result,stamp=self.gateway.context(source,epoch,frame,deadline)
            captured[frame]=stamp
            with acquire(self.serial,deadline):p.require(self.live is current and current.active,'EXCHANGE_DETACHED')
            return result
        staged.fetch=fetch
        reply=staged.request('perception-publish',request)
        with acquire(self.serial,deadline):
            p.require(self.live is current and current.active,'EXCHANGE_DETACHED')
            current.expire();now=current.clock();validated=[]
            for key,frame in zip(keys,frames):
                if key not in staged.contexts:continue  # Original explicit unavailable, no retry.
                row,stamp=staged.contexts[key];stamp=captured.get(frame['frame'],stamp)
                p.require(now-stamp<=1,'CONTEXT_CAPTURE_EXPIRED')
                if key in current.contexts:p.require(current.contexts[key][0]==row,'AUTHENTICATED_CAPTURE_MISMATCH')
                else:validated.append((key,row,stamp))
            for key,row,stamp in validated:current.contexts[key]=(row,stamp)
            while len(current.contexts)>128:current.contexts.popitem(last=False)
            return reply

    def close(self):
        with self.serial:self.live.close()
