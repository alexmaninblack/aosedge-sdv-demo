#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Offline closed-metadata comparison; never starts any runtime."""
import argparse
import json
import math
from pathlib import Path
import remote_harness as h


def rows(path):
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()] if path.exists() else []


def distribution(values):
    a=sorted(v for v in values if type(v) in (int,float) and math.isfinite(v))
    if not a:return dict(n=0)
    return dict(n=len(a),minimum=round(a[0],3),median=round((a[len(a)//2]+a[(len(a)-1)//2])/2,3),p95=round(a[max(0,math.ceil(len(a)*.95)-1)],3),maximum=round(a[-1],3))


def window(samples,start,end,probes):
    selected=[v for v in samples if start<=v['beginNs'] and v['endNs']<=end]
    ages=[v['captureAgeMs'] for v in selected if v['state']=='AVAILABLE' and v.get('captureAgeMs') is not None]
    # These intervals include the core UI/AX operation. Extra age-after reads
    # can extend it; disclose this instead of treating a boundary as exact.
    overlap=any(v['hostBeginNs']<end and v['hostEndNs']>start for v in probes)
    return dict(startNs=start,endNs=end,seconds=round((end-start)/1e9,3),samples=len(selected),
        available=sum(v['state']=='AVAILABLE' for v in selected),stale=sum(v.get('reason')=='RESULT_STALE' for v in selected),
        oldAvailable=sum(v['state']=='AVAILABLE' and v.get('captureAgeMs') is not None and v['captureAgeMs']>=750 for v in selected),
        ageMs=distribution(ages),apiReadIntervalMs=distribution((v['endNs']-v['beginNs'])/1e6 for v in selected),
        coreUiOverlaps=overlap,ageAfterReadsMayExtendUiInterval=True,alignedUsingHostMonotonicOnly=True)


def analyze(root):
    result=json.loads((root/'collector-result.json').read_bytes());samples=rows(root/'collector-api.jsonl');markers=result['phaseMarkers'];probes=result['uiProbes']
    points={v['phase']:v['hostNs'] for v in markers};windows={}
    if 'A_BEFORE_END' in points:
        end=points['A_BEFORE_END'];windows['A_BEFORE_LAST60']=window(samples,end-60*10**9,end,probes)
    if 'B_COLLECTING' in points and 'B_END' in points:
        start=points['B_COLLECTING'];windows['B60_AFTER_READY']=window(samples,start,min(points['B_END'],start+60*10**9),probes)
    if 'A_AFTER' in points and 'A_AFTER_END' in points:
        start=points['A_AFTER'];windows['A_AFTER60_AFTER_EXIT']=window(samples,start,min(points['A_AFTER_END'],start+60*10**9),probes)
    if result['trigger'] is None:
        end=points.get('A_WAIT_END',samples[-1]['endNs'] if samples else 0);windows['A_WAIT_LAST60']=window(samples,end-60*10**9,end,probes)
    if samples:
        origin=samples[0]['scheduledNs'];end=max(v['endNs'] for v in samples)
        for index in range(7):
            start=origin+index*300*10**9
            if start<end:windows['A_WAIT_5MIN_%02d'%index]=window(samples,start,min(start+300*10**9,points.get('A_BEFORE_END',end)),probes) if start<points.get('A_BEFORE_END',end) else dict(notRun=True)
    intervals=[(b['beginNs']-a['beginNs'])/1e9 for a,b in zip(samples,samples[1:])]
    missed=sum(max(0,round((b['scheduledNs']-a['scheduledNs'])/(5*10**9))-1) for a,b in zip(samples,samples[1:]))
    wait_end=points.get('A_WAIT_END',points.get('A_BEFORE_END'))
    wait_origin=samples[0]['scheduledNs'] if samples else 0
    a_wait=window(samples,wait_origin,wait_end,probes) if wait_end is not None else None
    return dict(outcome=result['outcome'],acceptanceClaimed=False,actualSeconds=result['actualSeconds'],samples=len(samples),
        A_WAIT=a_wait,waitMarkerSeconds=round((wait_end-wait_origin)/1e9,6) if wait_end is not None else None,
        apiReadsCrossingWaitEnd=sum(v['beginNs']<=wait_end<v['endNs'] for v in samples) if wait_end is not None else 0,
        durationNote='actualSeconds includes sampler join and final read-only stock/audit checks; wait marker is the measurement boundary',
        allApi=window(samples,samples[0]['beginNs'],samples[-1]['endNs'],probes) if samples else dict(samples=0),windows=windows,
        apiBeginIntervalsSeconds=distribution(intervals),apiSchedulingLatenessMs=distribution((v['beginNs']-v['scheduledNs'])/1e6 for v in samples),missedApiSlots=missed,
        triggered=result['trigger'] is not None,B='MEASURED' if 'B60_AFTER_READY' in windows else 'NOT_RUN_NO_TRIGGER',
        A_AFTER='MEASURED' if 'A_AFTER60_AFTER_EXIT' in windows else 'NOT_RUN_NO_TRIGGER',
        limitations=['One session and sparse5s samples, about12 samples per60s window','UI overlap must be considered; core UI intervals do not cover every trailing raw read',
            'No guest collector/counters in A; no stage attribution or cross-clock subtraction','Host ps CPU percent is lifetime average, not an instantaneous scheduling measure',
            'Wrappers absent throughout; this experiment does not independently prove wrapper causality'],
        hypothesisAutomaticallyConfirmed=False,hypothesisAutomaticallyDisproved=False,rootCauseAutomaticallyClaimed=False,productFixApplied=False)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--root',type=Path,required=True);args=p.parse_args();value=analyze(args.root);h.atomic(args.root/'analysis-summary.json',value);print(json.dumps(value))
