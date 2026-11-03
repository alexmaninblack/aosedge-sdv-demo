# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Bounded same-VM display diagnosis, not soak or functional acceptance."""
import json
import re
from pathlib import Path
import subprocess
import time

import remote_harness as h


def camera(pid):
    code='''tell application "System Events"
set p to first application process whose unix id is PID
set ws to windows of p
if (count ws) is not 1 then error "VISION_WINDOW_NOT_UNIQUE"
set w to item 1 of ws
if value of attribute "AXIdentifier" of w is not "driving.vision.window" then error "VISION_WINDOW_ID_INVALID"
set es to entire contents of w
set observedItems to {}
repeat with e in es
try
if value of attribute "AXIdentifier" of e is "vision.camera" then set end of observedItems to value of attribute "AXDescription" of e as text
end try
end repeat
if (count observedItems) is not 1 then error "VISION_CAMERA_NOT_UNIQUE"
return item 1 of observedItems
end tell'''.replace('PID',str(pid))
    value=subprocess.run(['/usr/bin/osascript','-e',code],capture_output=True,text=True,timeout=8)
    labels={'Vision camera, original analyzed frame':'MATCHED','Vision camera image, no matched analysis':'IMAGE_ONLY','Vision camera unavailable or stale':'UNAVAILABLE'}
    return labels.get(value.stdout.strip(),'AX_UNCONFIRMED') if value.returncode==0 else 'AX_UNCONFIRMED'


def plan(case):
    h.require(case in (1,2,3,4),'VISION_DIAGNOSTIC_CASE_INVALID')
    if case==4:return (3600,[0,900,1800,2700],5)
    return (210,[30,110],1) if case==1 else (1200,[0,900],5)


def feed_children(rows,pid,assignment):
    found=[]
    for row in rows:
        parts=row.strip().split(None,5)
        if len(parts)==6 and int(parts[1])==pid and 'native_vision_feed.py' in parts[5] and ('--socket '+assignment+' ') in parts[5]+' ':
            found.append(dict(pid=int(parts[0]),cpuPercent=float(parts[2]),rssBytes=int(parts[3])*1024,state=parts[4]))
    return found


def fixed_exit_events(path):
    if not path.is_file():return []
    h.require(not path.is_symlink(),'VISION_DIAGNOSTIC_LOG_UNSAFE')
    with path.open('rb') as stream:
        stream.seek(max(0,path.stat().st_size-131072));lines=stream.read(131072).decode(errors='replace').splitlines()
    observed=[]
    pattern=r'VISION_FEED_(?:FAILURE (?:REQUEST|WRITE_DEADLINE|PIPE_CLOSED|STOP_DURING_WRITE|IO|INTERNAL) errno=[0-9]{1,4}|CHILD_EXIT status=-?[0-9]{1,3} reason=[12]|READER_(?:EOF|LIMIT|FRAMING))'
    for line in lines:
        try:value=json.loads(line)
        except ValueError:continue
        if isinstance(value,dict) and value.get('source')=='keyboard' and isinstance(value.get('message'),str) and re.fullmatch(pattern,value['message']):
            observed.append(dict(code=value['message']))
    return observed[-8:]


def run(app,native,workspace,root,case=1):
    from aosedge_demo_orchestrator.environment import JOURNAL
    from vision_services_soak import owners,api
    from vision_services_review import native_display_proof
    from vision_native_controls import prove as controls
    from vision_presenter_page import prove as page
    source=json.loads((native/JOURNAL).read_bytes())['source'];runner=source['runnerCommand']
    assignment=runner[runner.index('--viss-assignment-socket')+1]
    initial=owners(app,native,workspace);pid=initial['drivingControl']
    duration,offsets,period=plan(case)
    began=time.monotonic();rounds=0;samples=[];probes=[];lost_at=None
    def observe(with_camera=False):
        rows=subprocess.check_output(['/bin/ps','-axo','pid=,ppid=,pcpu=,rss=,stat=,command='],text=True).splitlines()
        children=feed_children(rows,pid,assignment)
        view=api()
        sample=dict(seconds=round(time.monotonic()-began,2),camera=camera(pid) if with_camera else 'NOT_PROBED',feedPids=[v['pid'] for v in children],feedProcesses=children,
            sourceState=view.get('source',{}).get('state'),analysisState=view.get('vision',{}).get('state'))
        samples.append(sample);h.atomic(root/'display-diagnostic-progress.json',sample)
        return sample
    while time.monotonic()-began<duration:
        h.require(owners(app,native,workspace)==initial,'VISION_DIAGNOSTIC_OWNER_CHANGED')
        h.require(not (root/'stop.request').exists(),'VISION_DIAGNOSTIC_OPERATOR_STOPPED')
        sample=observe(with_camera=case==1)
        if not sample['feedPids']:
            if lost_at is None:
                lost_at=time.monotonic();h.atomic(root/'display-feed-loss.json',observe(with_camera=True))
                h.atomic(root/'display-feed-exit-events.json',fixed_exit_events(native/source['runDirectory']/'events.jsonl'))
            if time.monotonic()-lost_at>=30:break
        if rounds<len(offsets) and time.monotonic()-began>=offsets[rounds]:
            probe=root/('display-probe-%02d'%rounds);probe.mkdir(mode=0o700)
            before=observe(with_camera=True)
            try:
                page(workspace,probe,expected_state=None);controls(pid,probe)
                proof=native_display_proof(app,native,probe);probes.append(dict(round=rounds,proof=proof))
            except h.Error as error:probes.append(dict(round=rounds,code=str(error)))
            after=observe(with_camera=True)
            h.atomic(probe/'feed-before-after.json',dict(before=before,after=after))
            rounds+=1
        time.sleep(period)
    result=dict(outcome='DISPLAY_DIAGNOSTIC_COLLECTED_NOT_ACCEPTANCE',seconds=round(time.monotonic()-began,2),samples=samples,probes=probes,
        matchedUiSamples=sum(v['camera']=='MATCHED' for v in samples),missingFeedSamples=sum(not v['feedPids'] for v in samples),
        requiredObservationSeconds=duration,probeOffsets=offsets,quietPhaseAxReads=case==1,feedLossObserved=lost_at is not None,
        exitEvents=fixed_exit_events(native/source['runDirectory']/'events.jsonl'),
        sameOwners=True,acceptanceClaimed=False,fullSecurityQualified=False)
    h.atomic(root/'display-diagnostic-result.json',result);return result
