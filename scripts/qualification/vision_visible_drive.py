#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Retained native Vision visual drive: real Autopilot button, then Safe Stop."""
import argparse
import json
import math
from pathlib import Path
import shlex
import subprocess
import sys
import time
import traceback
from uuid import uuid4
sys.path.insert(0,str(Path(__file__).resolve().parent))
import remote_harness as h


def press(pid,identifier):
    h.require(identifier in ('driving.autopilot','driving.safe-stop'),'VISION_DRIVE_ACTION_FORBIDDEN')
    code='''tell application "System Events"
set p to first application process whose unix id is PID
set ws to windows of p
if (count ws) is not 1 then error "DRIVING_WINDOW_NOT_UNIQUE"
set matches to {}
set es to entire contents of item 1 of ws
repeat with i from 1 to count of es
set e to item i of es
try
if value of attribute "AXIdentifier" of e is ACTION then set end of matches to contents of e
end try
end repeat
if (count matches) is not 1 then error "DRIVING_BUTTON_NOT_UNIQUE"
set b to item 1 of matches
if not enabled of b then error "DRIVING_BUTTON_DISABLED"
perform action "AXPress" of b
return "INPUT_DISPATCHED"
end tell'''.replace('PID',str(pid)).replace('ACTION',json.dumps(identifier))
    done=subprocess.run(['/usr/bin/osascript','-e',code],capture_output=True,text=True,timeout=15)
    h.require(done.returncode==0 and done.stdout.strip()=='INPUT_DISPATCHED','VISION_DRIVE_NATIVE_INPUT_FAILED')


def worker(path,continuation=1):
    c=json.loads(path.read_bytes());root=path.parent;case=root/('visible-drive-%02d'%continuation)
    if continuation==2:
        previous=root/'visible-drive-01';proof=json.loads((previous/'result.json').read_bytes())
        h.require(proof.get('code')=='VISION_DRIVE_INITIAL_SAFE_STOP_REQUIRED' and not (previous/'autopilot-intent.json').exists(),
            'VISION_DRIVE_PREVIOUS_INPUT_NOT_RECONCILED')
    if continuation==3:
        proof=json.loads((root/'visible-drive-02/result.json').read_bytes())
        h.require(proof.get('code')=='VISION_DRIVE_NATIVE_INPUT_FAILED' and proof['cleanup'].get('motionHandedToOperator')
            and proof['cleanup'].get('retainedJournalsUnchanged'),'VISION_DRIVE_FAILED_BUTTON_ATTEMPT_NOT_RECONCILED')
    h.require(not case.exists(),'VISION_VISIBLE_DRIVE_ALREADY_ATTEMPTED');case.mkdir(mode=0o700)
    out=dict(outcome='NOT_COMPLETE',acceptanceClaimed=False,modelAccuracyQualified=False,visionControlsVehicle=False,
        cloudMutation=False,vmRestarted=False,mainChanged=False,cleanup={});app=native=None;source=None;attempted=False
    started=time.monotonic();samples=[]
    try:
        package=Path(c['main']['packageRoot']);bundle=Path(c['host']['bundle'])
        sys.path.insert(0,str(package/'aosedge-sdv-demo/apps/demo-orchestrator/src'))
        import aosedge_demo_orchestrator
        from aosedge_demo_orchestrator import runtime_paths
        aosedge_demo_orchestrator.__path__.insert(0,str(bundle/'Contents/Resources/tooling/aosedge-sdv-demo/apps/demo-orchestrator/src/aosedge_demo_orchestrator'))
        from aosedge_demo_orchestrator import vision_bootstrap as v
        from aosedge_demo_orchestrator.environment import EnvironmentService,JOURNAL
        from aosedge_demo_orchestrator.application import DemoOrchestrator
        from aosedge_demo_orchestrator.vm import VMService
        from aosedge_demo_orchestrator.workspace import WorkspaceService
        b=v.verify(bundle,c['main']['manifestSha256']);h.require(b.manifest_sha256==c['host']['manifestSha256'],'VISION_DRIVE_HOST_CHANGED')
        native=Path.home()/v.INSTANCE_NAME;state=json.loads((native/JOURNAL).read_bytes());source=state['source']
        h.require(state['vehicles']['test']['unitId']=='af6d074a-6ce1-49ba-b613-0476e7b6d1b5'
            and state['vehicles']['test']['localVmId']=='89273f16-4be0-4b22-b4cb-58d08533c8bc'
            and source['state']=='RUNNING' and not source.get('operation') and not source.get('stopOperation')
            and (root/'ready.json').is_file() and not (root/'result.json').exists(),'VISION_DRIVE_RETAINED_VISIBLE_OWNER_REQUIRED')
        retained={Path.home()/n:(Path.home()/n/JOURNAL).read_bytes() for n in v.RETAINED_INSTANCE_NAMES}
        with runtime_paths.installed_session(native):
            env=EnvironmentService(catalog=v.SignedVisionCatalog(b),vm_profile=v.VM_PROFILE);vm=VMService(env)
            app=DemoOrchestrator(environment_service=env,vm_service=vm)
            layout=WorkspaceService(env,app.source_service.driver).execute('status')
            h.require(not layout['problems'] and layout['zOrder']['state']=='VERIFIED','VISION_DRIVE_NATIVE_LAYOUT_REQUIRED')
            runner=source['runnerCommand'];exe=runner[runner.index('--keyboard-ui')+1];control=str(native/source['controlDirectory'])
            pids=[pid for pid,args in vm._processes() if args.startswith(exe+' ') and control in args]
            h.require(len(pids)==1,'VISION_DRIVE_NATIVE_OWNER_NOT_UNIQUE');pid=pids[0]
            def status():
                current=json.loads((native/JOURNAL).read_bytes());h.require(current['source']['runId']==source['runId'],'VISION_DRIVE_SOURCE_CHANGED')
                value=app.source_service.driver.rpc(source,'status',str(uuid4()))
                h.require(value.get('fresh') is True and not value.get('held'),'VISION_DRIVE_SOURCE_NOT_FRESH_OR_HELD')
                return value['frame']
            before=status();h.atomic(case/'before.json',dict(mode=before['activeMode'],speedKmh=before['speedKmh']))
            h.require(before['activeMode'] in ('SAFE_STOP','MANUAL') and abs(before['speedKmh'])<.5,'VISION_DRIVE_STATIONARY_OPERATOR_MODE_REQUIRED')
            h.atomic(case/'autopilot-intent.json',dict(action='driving.autopilot',pid=pid,sourceRun=source['runId'],attemptedOnce=True))
            attempted=True;press(pid,'driving.autopilot');deadline=time.monotonic()+30
            while True:
                frame=status()
                if frame['activeMode']=='AUTOPILOT' and frame['speedKmh']>1:break
                h.require(time.monotonic()<deadline,'VISION_DRIVE_PHYSICAL_MOTION_NOT_OBSERVED');time.sleep(.2)
            ready=dict(state='VISIBLE_VISION_DRIVING',mode=frame['activeMode'],speedKmh=round(frame['speedKmh'],1),
                durationSeconds=600,windowOwner='shared-native-presenter',visionControlsVehicle=False)
            h.atomic(case/'ready.json',ready);print(json.dumps(ready),flush=True)
            deadline=time.monotonic()+600;next_progress=0;seen=set();out['endedBy']='duration'
            while time.monotonic()<deadline:
                if (case/'stop.request').exists() or (root/'stop.request').exists():out['endedBy']='operator-request';break
                frame=status()
                if frame['activeMode']!='AUTOPILOT':out['endedBy']='operator-mode-change';break
                view=app.source_service.observe(guest=False,timeout=5).get('vision') or {}
                if view.get('reference'):seen.add(view['reference'])
                row=dict(seconds=round(time.monotonic()-started,2),speedKmh=round(frame['speedKmh'],1),state=view.get('state'),
                    analyzedFrame=view.get('frame'),cameraFrame=view.get('cameraFrame'),ageMs=view.get('captureAgeMs'),
                    pathValid=bool((view.get('path') or {}).get('valid')),leadValid=bool((view.get('lead') or {}).get('valid')),
                    leadPresent=(view.get('lead') or {}).get('present'),planValid=bool((view.get('plan') or {}).get('valid')),
                    perceptionVersion=view.get('perceptionVersion'),assessmentVersion=view.get('assessmentVersion'))
                samples.append(row)
                if time.monotonic()>=next_progress:
                    print(json.dumps(dict(stage='visible-driving',**row)),flush=True);h.atomic(case/'latest.json',row);next_progress=time.monotonic()+15
                time.sleep(1)
            out.update(outcome='VISIBLE_NATIVE_VISION_DRIVE_ENDED',samples=len(samples),uniqueSampledResults=len(seen),
                movingSamples=sum(row['speedKmh']>1 for row in samples),availableSamples=sum(row['state']=='AVAILABLE' for row in samples))
    except Exception as error:
        value=str(error);out.update(code=value if value.isupper() and len(value)<180 else type(error).__name__,
            errorFrames=[dict(file=Path(f.filename).name,line=f.lineno) for f in traceback.extract_tb(error.__traceback__)[-4:]])
    finally:
        if attempted and app is not None:
            with runtime_paths.installed_session(native):
                try:
                    current=app.source_service.driver.rpc(source,'status',str(uuid4()));frame=current.get('frame') or {}
                    # Respect a human taking Manual control; do not seize it back.
                    if frame.get('activeMode')=='AUTOPILOT':press(pid,'driving.safe-stop')
                    end=time.monotonic()+20
                    while True:
                        frame=app.source_service.driver.rpc(source,'status',str(uuid4())).get('frame') or {}
                        if frame.get('activeMode')=='MANUAL':out['cleanup']['motionHandedToOperator']=True;break
                        if frame.get('activeMode')=='SAFE_STOP' and abs(frame.get('speedKmh',math.inf))<.5:out['cleanup']['safeStopConfirmed']=True;break
                        h.require(time.monotonic()<end,'VISION_DRIVE_SAFE_STOP_NOT_CONFIRMED');time.sleep(.2)
                except Exception:
                    # Safety only; never use this channel to start motion.
                    try:app.source_service.driver.rpc(source,'safe_stop',str(uuid4()));out['cleanup']['fallbackSafeStopRequested']=True
                    except Exception:out['cleanup']['safeStopConfirmed']=False
            out['cleanup']['retainedJournalsUnchanged']=all((p/JOURNAL).read_bytes()==raw for p,raw in retained.items())
        h.atomic(case/'samples.json',samples);out['seconds']=round(time.monotonic()-started,2);out['reviewWindowsRetained']=not (root/'result.json').exists()
        h.atomic(case/'result.json',out);print(json.dumps(out),flush=True)
    return 0 if out['outcome']=='VISIBLE_NATIVE_VISION_DRIVE_ENDED' and all(out['cleanup'].values()) else 1


def main():
    p=argparse.ArgumentParser();p.add_argument('--config',type=Path);p.add_argument('--worker',type=Path);p.add_argument('--continuation',type=int,choices=(1,2,3),default=1);a=p.parse_args()
    if a.worker:return worker(a.worker,a.continuation)
    from vision_vm_campaign import configuration
    c=configuration(a.config);remote=Path(c['remoteRoot'])/'vision-human-visual-review-01';source=Path(__file__)
    options=h.ssh_args(c['transport'])[1:-1];options.remove('-T');i=options.index('-b');options[i:i+2]=['-o','BindAddress='+options[i+1]]
    h.run(['/usr/bin/scp',*options,str(source),c['transport']['user']+'@'+c['transport']['host']+':'+str(remote)+'/'],timeout=20)
    py=c['main']['packageRoot']+'/demo-artifacts/aosedge-sdv-demo/host-runtime/python/bin/python3.12'
    proc=subprocess.Popen(h.ssh_args(c['transport'])+[shlex.join([py,'-I','-B',str(remote/source.name),'--worker',str(remote/'context.json'),'--continuation',str(a.continuation)])],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
    for line in proc.stdout:print(line.strip(),flush=True)
    return proc.wait(timeout=20)


if __name__=='__main__':raise SystemExit(main())
