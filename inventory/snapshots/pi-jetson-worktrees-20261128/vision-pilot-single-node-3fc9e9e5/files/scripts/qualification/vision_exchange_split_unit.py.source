# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""UNIT-ONLY transaction prototype. Not installed or used by the product.

Original Exchange validates requests/DTOs. One operation lock serializes all
non-read transactions. A bounded ephemeral state copy lets Gateway I/O run
without the short state lock. Only a still-current, unexpired transaction may
commit. There is no additional worker, persistent queue, retry or authority.

This is deliberately not a production fix: it does not implement native peer
admission, real TLS, real Gateway admission/fencing or service shutdown.
"""
import copy
from dataclasses import dataclass
import threading
import time

from aos_vision_exchange.core import Exchange
from vision_common import protocol as p

STATE_FIELDS=('source','component','epoch','active','contexts','raw','interpreted','raw_at','interpreted_at',
              'marks','binding','replaced','rejected','native_display')


@dataclass(frozen=True)
class Scope:
    token: tuple
    deadline: float


class SplitExchangePrototype:
    def __init__(self,source,component,gateway,*,epoch,clock=time.monotonic,request_clock=time.monotonic):
        self.state_lock=threading.Lock();self.operation_lock=threading.Lock();self.gateway=gateway
        self.clock=clock;self.request_clock=request_clock;self.generation=0
        self.live=Exchange(source,component,None,None,clock=clock,epoch=epoch)
        self.transactions=0;self.maximum_transactions=0

    def _token(self):return (self.generation,self.live.source,self.live.component,self.live.epoch)

    def _acquire(self,lock,deadline):
        remaining=deadline-self.request_clock()
        p.require(remaining>0 and lock.acquire(timeout=remaining),'EXCHANGE_DEADLINE')

    def _check_locked(self,scope,publication=None):
        p.require(self.request_clock()<scope.deadline,'EXCHANGE_DEADLINE')
        p.require(self.live.active,'EXCHANGE_DETACHED')
        p.require(scope.token==self._token(),'UNIT_SOURCE_GENERATION_CHANGED')
        self.live.expire()
        if publication is not None:
            raw=self.live.raw
            p.require(raw is not None and raw['binding']==publication['binding'] and raw['frames']==publication['frames'],'ASSESSMENT_INPUT_UNAVAILABLE')
            expected=dict(raw['producer'],modelProfile=raw['modelProfile'],preprocessingProfile=raw['preprocessingProfile'])
            p.require(publication['input']==expected,'ASSESSMENT_INPUT_MISMATCH')

    def _fence(self,scope,publication=None):
        self._acquire(self.state_lock,scope.deadline)
        try:self._check_locked(scope,publication)
        finally:self.state_lock.release()

    def _snapshot_locked(self,scope):
        candidate=Exchange(self.live.source,self.live.component,None,None,clock=self.clock,epoch=self.live.epoch)
        p.require(set(self.live.__dict__)==set(STATE_FIELDS)|{'fetch','post','clock'},'UNIT_PRODUCTION_STATE_SHAPE_CHANGED')
        for name in STATE_FIELDS:setattr(candidate,name,copy.deepcopy(getattr(self.live,name)))
        def context(source,epoch,frame):
            self._fence(scope)
            value=self.gateway.context(source,epoch,frame,deadline=scope.deadline)
            self._fence(scope)
            return value
        def publish(value):
            self._fence(scope,value)
            accepted=self.gateway.publish(value,deadline=scope.deadline)
            # A late ack cannot enter a different Source or revive stale input.
            # It cannot undo a remote POST already accepted before this fence.
            self._fence(scope,value)
            return accepted
        candidate.fetch=context;candidate.post=publish
        return candidate

    def request(self,role,request,value=None,*,deadline=None):
        now=self.request_clock();end=now+2 if deadline is None else deadline
        p.require(now<end<=now+2,'EXCHANGE_DEADLINE')
        self._acquire(self.state_lock,end)
        try:
            scope=Scope(self._token(),end);self._check_locked(scope)
            operation=request.get('operation') if type(request) is dict else None
            # Original validation is still authoritative for role/schema/cursor.
            if operation=='latest' or operation=='status' and 'binding' not in request and 'frames' not in request:
                return self.live.request(role,request,value)
        finally:self.state_lock.release()
        self._acquire(self.operation_lock,end)
        try:
            self._acquire(self.state_lock,end)
            try:
                self._check_locked(scope);candidate=self._snapshot_locked(scope)
                self.transactions+=1;self.maximum_transactions=max(self.maximum_transactions,self.transactions)
            finally:self.state_lock.release()
            try:
                response=candidate.request(role,request,value)
                self._acquire(self.state_lock,end)
                try:
                    self._check_locked(scope,value if role=='assessment-publish' and operation=='publish' else None)
                    candidate.expire()  # Never restore state expired by a concurrent reader.
                    self.live=candidate
                finally:self.state_lock.release()
                return response
            finally:self.transactions-=1
        finally:self.operation_lock.release()

    def switch_source(self,source,component,epoch):
        # Synthetic lifecycle action in this prototype, not a new product API.
        with self.state_lock:
            self.live.close();self.generation+=1
            self.live=Exchange(source,component,None,None,clock=self.clock,epoch=epoch)

    def close(self):
        with self.state_lock:self.live.close();self.generation+=1
