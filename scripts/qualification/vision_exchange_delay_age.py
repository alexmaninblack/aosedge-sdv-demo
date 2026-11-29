# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""One bounded clock channel and closed Gateway-age reads for the delay case."""
import json
import math
from pathlib import Path
import select
import shlex
import subprocess
import time

import remote_harness as h
from vision_exchange_live_probe import stats

WINDOW=60
BURST=range(8,20)
MAX_CLOCK_GAP_NS=2_000_000_000


class Clock:
    def __init__(self,command):self.command=command;self.child=None;self.rows=[]

    def open(self):
        program="import sys,time\nprint('READY',flush=True)\nfor i,line in enumerate(sys.stdin):\n if i>=20 or line!='CLOCK\\n':break\n print(time.monotonic_ns(),flush=True)\n"
        self.child=subprocess.Popen(self.command[:-2]+['python3 -I -B -u -c '+shlex.quote(program)],
            stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,bufsize=0)
        h.require(self.line()==b'READY','DELAY_CLOCK_NOT_READY')

    def line(self):
        h.require(select.select([self.child.stdout],[],[],3)[0],'DELAY_CLOCK_TIMEOUT')
        value=self.child.stdout.readline(32).strip();h.require(0<len(value)<32,'DELAY_CLOCK_RESPONSE_INVALID');return value

    def read(self):
        begin=time.monotonic_ns();self.child.stdin.write(b'CLOCK\n');self.child.stdin.flush();raw=self.line();end=time.monotonic_ns()
        h.require(raw.isdigit() and len(self.rows)<20,'DELAY_CLOCK_LIMIT')
        self.rows.append(dict(hostBeforeNs=begin,guestNs=int(raw),hostAfterNs=end))

    def close(self):
        if self.child is None:return True
        self.child.stdin.close()
        try:self.child.wait(timeout=5)
        except subprocess.TimeoutExpired:self.child.terminate();self.child.wait(timeout=5)
        self.child.stdout.close()
        return self.child.returncode==0


def project(stamp,pairs):
    if len(pairs)<2:return None
    # Intersect nearby causal offset intervals with a conservative allowance
    # for 1ms/s relative drift and 0.2ms fixed uncertainty. Empty intersection
    # or insufficient coverage means the phase age cannot be asserted.
    intervals=[];times=[]
    for pair in pairs:
        distance=abs(pair['guestNs']-stamp)
        if distance>MAX_CLOCK_GAP_NS:continue
        pad=distance//1000+200_000
        intervals.append((stamp+pair['hostBeforeNs']-pair['guestNs']-pad,stamp+pair['hostAfterNs']-pair['guestNs']+pad))
        times.append(pair['guestNs'])
    if len(intervals)<2 or not min(times)<=stamp<=max(times):return None
    left=max(v[0] for v in intervals);right=min(v[1] for v in intervals)
    return (left,right) if left<=right else None


def age_summary(rows):
    available=[r for r in rows if r['state']=='AVAILABLE' and r['ageMs'] is not None];distinct={}
    for row in available:distinct.setdefault(row['sequence'],row['ageMs'])
    return dict(samples=len(rows),available=len(available),distinctAvailable=len(distinct),
        resultStale=sum(r['reason']=='RESULT_STALE' for r in rows),availableAtLeast750Ms=sum(r['ageMs']>=750 for r in available),
        availableAge=stats([r['ageMs'] for r in available]),distinctAvailableAge=stats(list(distinct.values())),
        statusRead=stats([(r['endNs']-r['beginNs'])/1e6 for r in rows]),
        stateCounts={key:sum(r['state']==key for r in rows) for key in ('AVAILABLE','UNAVAILABLE','WARMING','INCOMPATIBLE')})


def correlate(stimulus,rows,pairs):
    if stimulus['state']!='COMPLETE':return dict(clockAligned=False,inside=None)
    left=project(stimulus['guestDelayBeginNs'],pairs);right=project(stimulus['guestDelayEndNs'],pairs)
    if left is None or right is None or left[1]>=right[0]:return dict(clockAligned=False,inside=None)
    inside=[r for r in rows if left[1]<=r['beginNs']<=r['endNs']<=right[0]]
    before=[r for r in rows if left[0]-2_000_000_000<=r['beginNs'] and r['endNs']<=left[0]]
    after=[r for r in rows if right[1]<=r['beginNs'] and r['endNs']<=right[1]+2_000_000_000]
    return dict(clockAligned=True,beginUncertaintyMs=round((left[1]-left[0])/1e6,3),endUncertaintyMs=round((right[1]-right[0])/1e6,3),
        strictlyInsideAgeMs=[r['ageMs'] for r in inside],inside=age_summary(inside),before2s=age_summary(before),after2s=age_summary(after))


def measure(app,native,arm,clock,root):
    from aosedge_demo_orchestrator import source_authentication as auth,vision_observation as observation
    driver=app.source_service.driver
    private=json.loads((native/'.run/demo-current/journal.json').read_bytes());generation=private['source']['assignmentGeneration'];selection=auth.selection(private)
    clock.read();anchor=time.monotonic_ns();rows=[];last=None
    slots=[(i+n/5,n==0) for i in range(WINDOW) for n in range(5 if i in BURST else 1)]
    for offset,regular in slots:
        target=anchor+round(offset*1e9)
        if last is not None:target=max(target,last+200_000_000)
        now=time.monotonic_ns()
        if now>anchor+round(offset*1e9)+140_000_000:continue
        time.sleep(max(0,(target-now)/1e9))
        h.require(not (root/'stop.request').exists(),'SHORT_OPERATOR_STOPPED')
        begin=time.monotonic_ns()
        with driver.operation(timeout=3):read=auth.observe(driver)
        end=time.monotonic_ns();last=begin
        h.require(read['state']=='SELECTED' and read['assignmentGeneration']==generation and read['selectedSource']==selection,'DELAY_SOURCE_SELECTION_CHANGED')
        row=observation.observation(read['vision']);age=row['captureAgeMs']
        h.require(age is None or type(age) in (int,float) and math.isfinite(age) and 0<=age<=1000,'DELAY_CAPTURE_AGE_INVALID')
        if end<anchor+WINDOW*1e9:
            rows.append(dict(beginNs=begin,endNs=end,regularSlot=regular,state=row['state'],reason=row['reason'],ageMs=age,
                sequence=row['sequence'],cameraFrame=row['cameraFrame']))
        if regular and offset in BURST:clock.read()
    time.sleep(max(0,(anchor+WINDOW*1e9-time.monotonic_ns())/1e9))
    h.require(len(rows)>=60 and len({v['cameraFrame'] for v in rows if v['cameraFrame'] is not None})>1,'DELAY_LIVE_SAMPLES_INSUFFICIENT')
    h.atomic(root/'host-age-samples.json',dict(rows=rows,clock=clock.rows,armed=arm['signalSentOnce'],maxSampleHz=5))
    return dict(actualSeconds=round((time.monotonic_ns()-anchor)/1e9,3),**age_summary(rows),
                regularCadence=age_summary([r for r in rows if r['regularSlot']]))
