# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""One short live A/B. Gateway and sampler both use Darwin MONOTONIC_RAW."""
import json
import math
from pathlib import Path
import subprocess
import time

import remote_harness as h
from vision_exchange_delay_age import age_summary

SECONDS=27
SLOT_NS=200_000_000


def clock():return time.clock_gettime_ns(time.CLOCK_MONOTONIC_RAW)


def runtime_owner(path,port=16443):
    table=subprocess.check_output(['/bin/ps','-axo','pid=,comm='],text=True,timeout=6).splitlines()
    pids={int(row.split(None,1)[0]) for row in table if len(row.split(None,1))==2 and row.split(None,1)[1]==str(path)}
    listeners=subprocess.run(['/usr/sbin/lsof','-nP','-iTCP:'+str(port),'-sTCP:LISTEN','-t'],capture_output=True,timeout=6)
    h.require(not listeners.stderr and listeners.returncode==0 and pids==set(map(int,listeners.stdout.splitlines())) and len(pids)==1,
              'LANES_RUNTIME_OWNER_NOT_PROVEN')
    return next(iter(pids))


def measure(app,native,root,*,seconds=SECONDS,include_result_frame=False):
    from aosedge_demo_orchestrator import source_authentication as auth,vision_observation as observation
    driver=app.source_service.driver
    journal=json.loads((native/'.run/demo-current/journal.json').read_bytes())
    generation=journal['source']['assignmentGeneration'];selection=auth.selection(journal)
    anchor=clock();rows=[];index=0;last=anchor-SLOT_NS
    while index<seconds*5:
        target=max(anchor+index*SLOT_NS,last+SLOT_NS)
        if target>=anchor+seconds*10**9:break
        time.sleep(max(0,(target-clock())/1e9))
        h.require(not (root/'stop.request').exists(),'SHORT_OPERATOR_STOPPED')
        begin=clock()
        with driver.operation(timeout=3):read=auth.observe(driver)
        end=clock();last=begin
        h.require(read['state']=='SELECTED' and read['assignmentGeneration']==generation and read['selectedSource']==selection,'LANES_SOURCE_SELECTION_CHANGED')
        value=observation.observation(read['vision']);age=value['captureAgeMs']
        h.require(age is None or type(age) in (float,int) and math.isfinite(age) and 0<=age<=1000,'LANES_AGE_INVALID')
        rows.append(dict(beginNs=begin,endNs=end,state=value['state'],reason=value['reason'],ageMs=age,
            sequence=value['sequence'],cameraFrame=value['cameraFrame']))
        if include_result_frame:rows[-1]['resultFrame']=value['frame']
        index=max(index+1,(end-anchor)//SLOT_NS+1)
    time.sleep(max(0,(anchor+seconds*10**9-clock())/1e9))
    h.atomic(root/'host-age-samples.json',dict(rows=rows,maxSampleHz=5,clock='darwin-monotonic-raw'))
    h.require(len(rows)>=70 and len({r['cameraFrame'] for r in rows if r['cameraFrame'] is not None})>1,'LANES_LIVE_SAMPLES_INSUFFICIENT')
    return dict(actualSeconds=round((clock()-anchor)/1e9,3),**age_summary(rows))


def trace(path):
    h.require(path.is_file() and not path.is_symlink() and path.stat().st_size<=8192,'LANES_TRACE_INVALID')
    rows=[json.loads(line) for line in path.read_bytes().splitlines()]
    h.require(len(rows)<=2 and all(set(r)=={'phase','getFrame','getBeginNs','getWriteNs','getReleaseNs','getWriteOk','overflow','posts','atGetWrite'}
        and type(r['posts']) is list and len(r['posts'])<=8 for r in rows),'LANES_TRACE_SCHEMA_INVALID')
    return rows


def publication_order(summary,samples):
    keys=[tuple(pair) for pair in summary['keyPairs']]
    h.require(not summary['overflow'] and summary['payloadVerified'] and summary['injectedDelayMs']==0
        and len(keys)==summary['postAcknowledged']==summary['localCommits'] and len(keys)>=20
        and summary['ordered'] and summary['ackCommitKeyMismatch']==0,'PRODUCT_ACK_OR_ORDER_NOT_PROVEN')
    h.require(all(len(key)==2 and all(type(n) is int and n>0 for n in key) for key in keys)
        and all(a[0]<b[0] and a[1]<b[1] for a,b in zip(keys,keys[1:])),'PRODUCT_COMMIT_KEYS_NOT_ORDERED')
    observed=[(r['sequence'],r['resultFrame']) for r in samples if r['sequence'] is not None]
    h.require(all(a==b or a[0]<b[0] and a[1]<b[1] for a,b in zip(observed,observed[1:])),'PRODUCT_API_PUBLICATION_REGRESSION')
    # At most a sample at either edge belongs to startup or final drain. In
    # the actual overlapping sequence range, every visible result must join.
    visible={k for k in observed if keys[0][0]<=k[0]<=keys[-1][0]}
    h.require(len(visible)>=20 and visible<=set(keys),'PRODUCT_API_ACK_JOIN_NOT_PROVEN')
    return dict(ordered=True,postAttempts=summary['postAttempts'],http202Current=summary['postAcknowledged'],
        localCommits=summary['localCommits'],distinctApiResultsJoined=len(visible),firstSequence=keys[0][0],lastSequence=keys[-1][0],
        postFailures=summary['postAttempts']-summary['postAcknowledged'],postRoundTrip=summary['postRoundTrip'],getRoundTrip=summary['getRoundTrip'],
        getHttp4xx=summary['getHttp4xx'],getTransportErrors=summary['getTransportErrors'],injectedDelayMs=0)


def reconcile(server,guest,samples):
    h.require(len(guest)==2 and [r['phase'] for r in server]==[1,2],'LANES_BOTH_STIMULI_NOT_OBSERVED')
    result=[]
    for row,client in zip(server,guest):
        phase=row['phase'];start=row['getBeginNs'];send=row['getWriteNs'];finish=row['getReleaseNs'];hold=(send-start)/1e6
        h.require(row['getWriteOk'] and not row['overflow'] and 300<=hold<=360 and send<=finish,'LANES_GET_HOLD_NOT_PROVEN')
        h.require(client['phase']==phase and client['tagged']==1 and client.get('getReturned') and client.get('targetFrame')
            and client['taggedFrame']==row['getFrame'] and client['targetFrame']!=row['getFrame'],'LANES_DIFFERENT_LIVE_FRAMES_NOT_PROVEN')
        posts=[p for p in row['posts'] if p['frame']==client['targetFrame'] and start<p['beginNs']<send]
        h.require(len(posts)==1 and len(client['clientPost'])==1,'LANES_EXACT_POST_OVERLAP_NOT_PROVEN')
        post=posts[0];sent=client['clientPost'][0];expected=403 if phase==1 else 202
        h.require(post['status']==expected and post['ackNs'] and post['beginNs']<=post['ackNs']<send,
                  'LANES_EXPECTED_POST_OUTCOME_NOT_PROVEN')
        h.require(client['sentNs']<sent['beginNs']<=sent['endNs']<client['wireDoneNs'] and
            (sent['http']==202 if phase==2 else sent['http'] is None),'LANES_GUEST_POST_OUTSIDE_GET_WINDOW')
        view=row['atGetWrite'];h.require(set(view)=={'available','stale','ageMs','frame','sequence'},'LANES_CAPTURE_AGE_MISSING')
        if phase==2:h.require(view['frame']==post['frame'] and view['sequence']==post['sequence'],'LANES_SPLIT_RESULT_NOT_VISIBLE')
        else:h.require(view['frame']!=post['frame'],'LANES_DENIED_POST_VISIBLE')
        inside=[s for s in samples if start<=s['beginNs']<=s['endNs']<=send]
        before=[s for s in samples if start-2_000_000_000<=s['beginNs'] and s['endNs']<start]
        after=[s for s in samples if finish<=s['beginNs']<=s['endNs']<=finish+2_000_000_000]
        result.append(dict(mode='SHARED' if phase==1 else 'SPLIT',holdMs=round(hold,3),
            postArrivalAfterGetMs=round((post['beginNs']-start)/1e6,3),postResponseAfterGetMs=round((post['ackNs']-start)/1e6,3),
            postStatus=expected,visibleAtGetWrite=view,inside=age_summary(inside),before2s=age_summary(before),after2s=age_summary(after),
            guestPostMs=round((sent['endNs']-sent['beginNs'])/1e6,3),attemptedFrame=post['frame']))
    a,b=[r['visibleAtGetWrite'] for r in result]
    gain=round(a['ageMs']-b['ageMs'],1) if a['available'] and b['available'] and a['ageMs'] is not None and b['ageMs'] is not None else None
    return dict(phases=result,sharedMinusSplitAtSameGetOffsetMs=gain,splitRestoredAvailability=bool(not a['available'] and b['available']),
                matchedEachPostToRealAssessment=True,oneWindowPerMode=True)
