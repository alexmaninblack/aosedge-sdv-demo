# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Bounded same-VM display diagnosis, not soak or functional acceptance."""
import json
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
    return labels.get(value.stdout.strip(),'AX_UNCONFIRMED')


def run(app,native,workspace,root):
    from aosedge_demo_orchestrator.environment import JOURNAL
    from vision_services_soak import owners,api
    from vision_services_review import native_display_proof
    from vision_native_controls import prove as controls
    from vision_presenter_page import prove as page
    source=json.loads((native/JOURNAL).read_bytes())['source'];runner=source['runnerCommand']
    assignment=runner[runner.index('--viss-assignment-socket')+1]
    initial=owners(app,native,workspace);pid=initial['drivingControl']
    began=time.monotonic();next_probe=began+30;rounds=0;samples=[];probes=[]
    def observe():
        rows=subprocess.check_output(['/bin/ps','-axo','pid=,ppid=,command='],text=True).splitlines()
        children=[]
        for row in rows:
            parts=row.strip().split(None,2)
            if len(parts)==3 and int(parts[1])==pid and 'native_vision_feed.py' in parts[2] and assignment in parts[2]:children.append(int(parts[0]))
        view=api()
        sample=dict(seconds=round(time.monotonic()-began,2),camera=camera(pid),feedPids=children,
            sourceState=view.get('source',{}).get('state'),analysisState=view.get('vision',{}).get('state'))
        samples.append(sample);h.atomic(root/'display-diagnostic-progress.json',sample)
    while time.monotonic()-began<210:
        h.require(owners(app,native,workspace)==initial,'VISION_DIAGNOSTIC_OWNER_CHANGED')
        h.require(not (root/'stop.request').exists(),'VISION_DIAGNOSTIC_OPERATOR_STOPPED')
        observe()
        if time.monotonic()>=next_probe and rounds<2:
            case=root/('display-probe-%02d'%rounds);case.mkdir(mode=0o700)
            page(workspace,case,expected_state=None);controls(pid,case)
            observe()
            try:proof=native_display_proof(app,native,case);probes.append(dict(round=rounds,proof=proof))
            except h.Error as error:probes.append(dict(round=rounds,code=str(error)))
            observe();rounds+=1;next_probe=began+110
        time.sleep(1)
    result=dict(outcome='DISPLAY_DIAGNOSTIC_COLLECTED_NOT_ACCEPTANCE',seconds=round(time.monotonic()-began,2),samples=samples,probes=probes,
        matchedUiSamples=sum(v['camera']=='MATCHED' for v in samples),missingFeedSamples=sum(not v['feedPids'] for v in samples),
        sameOwners=True,acceptanceClaimed=False,fullSecurityQualified=False)
    h.atomic(root/'display-diagnostic-result.json',result);return result
