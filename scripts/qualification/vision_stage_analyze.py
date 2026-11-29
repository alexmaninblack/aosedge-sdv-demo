#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Attribute closed numeric stage metadata without mixing clock domains."""
import argparse
from collections import defaultdict
import json
import math
from pathlib import Path
import statistics

def rows(path):
    if not path.is_file():return []
    output=[]
    for line in path.read_text().splitlines():
        try:output.append(json.loads(line))
        except ValueError:pass  # An active writer may have one incomplete tail.
    return output

def distribution(values):
    data=sorted(v for v in values if type(v) in (int,float) and math.isfinite(v))
    if not data:return dict(n=0)
    return dict(n=len(data),median=round(statistics.median(data),3),p95=round(data[min(len(data)-1,int(.95*len(data)))],3),maximum=round(data[-1],3))

def analyze(root):
    events=rows(root/'stage-events.jsonl');hosts=rows(root/'stage-host.jsonl');guests=rows(root/'stage-guest.jsonl');clocks=rows(root/'stage-clock.jsonl')
    if not hosts or not guests:return dict(state='WAITING_FOR_MEASUREMENTS',events=len(events),samples=len(hosts))
    origin=hosts[0]['beginNs']
    # Each guest timestamp is sampled during one bounded host request. Keep
    # the full interval; never reinterpret or subtract product capture age.
    anchor=min(clocks or guests,key=lambda v:v['hostAfterNs']-v['hostBeforeNs'])
    guest_stamp=anchor.get('guestNs',anchor.get('beginNs'))
    low=anchor['hostBeforeNs']-guest_stamp;high=anchor['hostAfterNs']-guest_stamp;offset=(low+high)/2
    uncertainty=(high-low)/2/1e6
    grouped=defaultdict(dict)
    for row in events:grouped[row['frame']][row['stage']]=row
    windows=[]
    last=max(v['seconds'] for v in hosts)
    for start in range(0,int(last)+1,300):
        stop=start+300;metrics=defaultdict(list);accepted=0
        for frame,stages in grouped.items():
            pair=stages.get('PAIR');raw=stages.get('RAW');cal=stages.get('CALIBRATION');latest=stages.get('LATEST');assess=stages.get('ASSESSMENT');post=stages.get('POST')
            stamp=pair or raw or stages.get('ADMIT')
            if stamp is None or not start<=(stamp['ns']+offset-origin)/1e9<stop:continue
            admit=stages.get('ADMIT');ingress=stages.get('INGRESS')
            if admit:metrics['camera_admission_validation_ms'].append(admit['durationNs']/1e6)
            if admit and ingress:metrics['ingress_complete_to_admission_begin_ms'].append((admit['beginNs']-ingress['ns'])/1e6)
            if pair:
                metrics['camera_retention_ms'].append((pair['beginNs']-pair['receivedNs'])/1e6)
                if 'olderReceivedNs' in pair:metrics['pair_arrival_interval_ms'].append((pair['receivedNs']-pair['olderReceivedNs'])/1e6)
                if cal:metrics['camera_pair_to_calibration_request_ms'].append((cal['beginNs']-pair['ns'])/1e6)
            if cal:metrics['calibration_request_ms'].append(cal['durationNs']/1e6)
            if raw:
                for key in ('total','decode','preprocess','autodrive','autosteer','autospeed'):
                    if key+'Ms' in raw:metrics['perception_'+key+'_ms'].append(raw[key+'Ms'])
                metrics['raw_publish_ms'].append(raw['durationNs']/1e6)
                if cal:
                    metrics['calibration_end_to_raw_publish_begin_ms'].append((raw['beginNs']-cal['ns'])/1e6)
                    if 'totalMs' in raw:metrics['perception_other_ipc_validation_ms'].append((raw['beginNs']-cal['ns'])/1e6-raw['totalMs'])
                if latest:metrics['raw_publish_to_assessment_read_ms'].append((latest['beginNs']-raw['ns'])/1e6)
            if assess:
                if 'totalMs' in assess:metrics['assessment_algorithm_total_ms'].append(assess['totalMs'])
                metrics['assessment_publish_total_ms'].append(assess['durationNs']/1e6)
                if latest:metrics['assessment_read_to_publish_begin_ms'].append((assess['beginNs']-latest['ns'])/1e6)
            if post:
                metrics['gateway_post_roundtrip_ms'].append(post['durationNs']/1e6)
                accepted+=bool(post.get('accepted'))
                if pair:metrics['guest_admission_to_gateway_ack_ms'].append((post['ns']-pair['receivedNs'])/1e6)
        selected=[v for v in hosts if start<=v['seconds']<stop]
        available=[v for v in selected if v.get('captureAgeMs') is not None]
        for h in available:
            stages=grouped.get(h.get('frame'),{});pair=stages.get('PAIR');post=stages.get('POST')
            if pair and post:
                # Midpoints are explicitly accompanied by clock and API RTT
                # uncertainty; same-clock stage differences above are exact.
                near=sorted(clocks,key=lambda g:abs((g['hostBeforeNs']+g['hostAfterNs'])/2-h['beginNs']))[:3] if clocks else [g for g in guests if abs(g['seconds']-h['seconds'])<=15] or [min(guests,key=lambda g:abs(g['seconds']-h['seconds']))]
                clock=min(near,key=lambda g:g['hostAfterNs']-g['hostBeforeNs'])
                local_offset=(clock['hostBeforeNs']+clock['hostAfterNs'])/2-clock.get('guestNs',clock.get('beginNs'))
                local_uncertainty=(clock['hostAfterNs']-clock['hostBeforeNs'])/2/1e6
                capture=(h['beginNs']+h['endNs'])/2-h['captureAgeMs']*1e6
                metrics['capture_to_guest_admission_estimate_ms'].append((pair['receivedNs']+local_offset-capture)/1e6)
                metrics['capture_to_gateway_ack_estimate_ms'].append((post['ns']+local_offset-capture)/1e6)
                metrics['api_result_hold_after_gateway_ack_estimate_ms'].append(((h['beginNs']+h['endNs'])/2-post['ns']-local_offset)/1e6)
                metrics['capture_alignment_half_interval_ms'].append(local_uncertainty+(h['endNs']-h['beginNs'])/2/1e6)
        metrics['api_result_age_ms']=[v['captureAgeMs'] for v in available]
        cpu={}
        selected_guests=[v for v in guests if start<=v['seconds']<stop]
        for role in ('perception','assessment'):
            process=[(v,v['processes'][role]) for v in selected_guests if role in v['processes']]
            if len(process)>1:
                (first,a),(last_sample,b)=process[0],process[-1]
                elapsed=(last_sample['beginNs']-first['beginNs'])/1e9
                before=a['cpuStat'];after=b['cpuStat'];periods=after.get('nr_periods',0)-before.get('nr_periods',0)
                cpu[role]=dict(quotaCores=b['cpuQuotaUs']/b['cpuPeriodUs'] if b['cpuQuotaUs']>=0 else None,
                    cpuSecondsPerWallSecond=round((after.get('usage_usec',0)-before.get('usage_usec',0))/1e6/elapsed,3),
                    throttledPeriods=after.get('nr_throttled',0)-before.get('nr_throttled',0),periods=periods,
                    throttledUsec=after.get('throttled_usec',0)-before.get('throttled_usec',0),
                    memoryBytesRange=[min(p['memoryBytes'] for _,p in process),max(p['memoryBytes'] for _,p in process)],
                    pidUnchanged=len({p['pid'] for _,p in process})==1,memoryEvents=b['memoryEvents'])
        windows.append(dict(fromSeconds=start,toSeconds=min(stop,max(v['seconds'] for v in hosts)),hostSamples=len(selected),
            matchedAgeSamples=len(available),acceptedPosts=accepted,metrics={k:distribution(v) for k,v in metrics.items()},cpu=cpu))
    first=(clocks or guests)[0];last_guest=(clocks or guests)[-1]
    measured=json.loads((root/'stage-measured.json').read_bytes()) if (root/'stage-measured.json').is_file() else {}
    return dict(state='MEASURED_NUMERIC_STAGES_NOT_ACCEPTANCE',hostSamples=len(hosts),stageEvents=len(events),
        actualSeconds=measured.get('actualSeconds',max(v['seconds'] for v in hosts)),apiSampleCoverageSeconds=max(v['seconds'] for v in hosts),
        availableHostSamples=sum(v.get('state')=='AVAILABLE' for v in hosts),clockAlignmentHalfIntervalMs=round(uncertainty,3),
        clockSamples=len(clocks),clockSource='PERSISTENT_READONLY_ROUNDTRIP' if clocks else 'PER_REQUEST_BOUND_ONLY',
        firstClockOffsetIntervalMs=[round((first['hostBeforeNs']-first.get('guestNs',first.get('beginNs')))/1e6,3),round((first['hostAfterNs']-first.get('guestNs',first.get('beginNs')))/1e6,3)],
        lastClockOffsetIntervalMs=[round((last_guest['hostBeforeNs']-last_guest.get('guestNs',last_guest.get('beginNs')))/1e6,3),round((last_guest['hostAfterNs']-last_guest.get('guestNs',last_guest.get('beginNs')))/1e6,3)],
        windows=windows,rootCauseAutomaticallyClaimed=False)

def main():
    p=argparse.ArgumentParser();p.add_argument('--root',type=Path,required=True);p.add_argument('--save',action='store_true');a=p.parse_args()
    result=analyze(a.root)
    if a.save:
        import remote_harness as h
        h.atomic(a.root/'analysis-summary.json',result)
        print(json.dumps(dict(saved=str(a.root/'analysis-summary.json'),actualSeconds=result['actualSeconds'],samples=result['hostSamples'])))
    else:print(json.dumps(result,indent=2))

if __name__=='__main__':main()
