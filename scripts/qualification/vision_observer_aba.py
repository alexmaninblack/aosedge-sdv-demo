# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""One threshold-triggered recording-only A -> B -> A diagnostic, not soak."""
import json
import math
from pathlib import Path
import subprocess
import time

import remote_harness as h

WAIT_LIMIT=2100
PHASE_SECONDS=60


class Trigger:
    def __init__(self):
        self.old=[];self.stale=[]

    def observe(self,view):
        state=view.get('state');age=view.get('captureAgeMs');frame=view.get('frame')
        h.require(state in ('AVAILABLE','UNAVAILABLE','WARMING','INCOMPATIBLE'),'ABA_API_STATE_INVALID')
        h.require(age is None or type(age) in (int,float) and math.isfinite(age) and 0<=age<=1000,'ABA_API_AGE_INVALID')
        if state=='AVAILABLE' and age is not None and age>=750 and type(frame) is int:
            self.stale=[]
            if frame not in self.old:self.old.append(frame)
            return 'THREE_DISTINCT_OLD_RESULTS' if len(self.old)>=3 else None
        self.old=[]
        camera=view.get('cameraFrame')
        if state=='UNAVAILABLE' and view.get('reason')=='RESULT_STALE' and type(camera) is int:
            if camera not in self.stale:self.stale.append(camera)
            return 'SUSTAINED_RESULT_STALE_CAMERA_ADVANCES' if len(self.stale)>=3 else None
        self.stale=[]
        return None


def acknowledged(events,generation,enabled):
    return {v['role'] for v in events if v.get('stage')=='PROBE' and v.get('generation')==generation
            and v.get('enabled') is enabled and v.get('role') in (0,1,2)}=={0,1,2}


class Phases:
    def __init__(self,began):
        self.began=began;self.phase='A_WAIT';self.since=began;self.trigger=None

    def due(self,now):
        if self.phase=='A_WAIT':return 'NO_TRIGGER' if now-self.began>=WAIT_LIMIT else None
        if now-self.since>=PHASE_SECONDS:return 'OFF' if self.phase=='B_RECORDING' else 'COMPLETE'
        return None

    def confirmed(self,generation,now):
        h.require((self.phase,generation) in (('A_WAIT',1),('B_RECORDING',2)),'ABA_PHASE_TRANSITION_INVALID')
        self.phase='B_RECORDING' if generation==1 else 'A_AFTER';self.since=now


def run(app,native,workspace,root):
    from aosedge_demo_orchestrator.environment import JOURNAL
    from vision_services_soak import owners,api,DisplayEvidenceCursor,clean_display
    from vision_stage_latency import guest
    from vision_display_diagnostic import camera,age_probe,feed_children,process_metrics
    from vision_services_review import native_display_proof
    from vision_presenter_page import prove as page
    from vision_native_controls import prove as controls
    import importlib.util

    source=json.loads((native/JOURNAL).read_bytes())['source'];initial=owners(app,native,workspace)
    assignment=source['runnerCommand'][source['runnerCommand'].index('--viss-assignment-socket')+1]
    assets=app.source_service.driver.assets();module_path=assets['runner'].parent/'native_vision_feed.py'
    spec=importlib.util.spec_from_file_location('aba_existing_display_reader',module_path)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    evidence=DisplayEvidenceCursor(native/source['runDirectory']/'events.jsonl')
    trigger=Trigger();began=time.monotonic();phases=Phases(began)
    initial_guest=None;initial_feed=None;cursor=None;rounds=0;count=0;all_gate_events=[];probe_results=[];phase_markers=[]
    pending=None;outcome='NOT_COMPLETE';trigger_metadata=None
    armed=guest(native,root,'arm');h.atomic(root/'aba-armed.json',armed)
    h.require(armed['enabled'] is False and armed['generation']==0,'ABA_INITIAL_RECORDING_NOT_OFF')

    def ui_probe(index):
        nonlocal rounds
        case=root/('display-probe-%02d'%index);case.mkdir(mode=0o700)
        value=dict(index=index,hostBeginNs=time.monotonic_ns(),outcome='NOT_COMPLETE',beforeCamera=camera(initial['drivingControl']))
        h.atomic(case/'intent.json',dict(attemptOnce=True,scheduledSeconds=(0,900,1800)[index],sameDiagnostic05Ui=True))
        h.atomic(case/'age-before.json',age_probe(module.read,Path(assignment),source['runId']))
        h.atomic(case/'camera-after-read-before-ui.json',dict(camera=camera(initial['drivingControl'])))
        try:
            page(workspace,case,expected_state=None);controls(initial['drivingControl'],case)
            proof=native_display_proof(app,native,case)
            value.update(outcome='UI_PROBE_CONFIRMED' if proof['nativeWindowIdentityVerified'] else 'UI_PROBE_FINDING',nativeFreshConfirmed=proof['nativeWindowIdentityVerified'])
        except h.Error as error:
            code=str(error);h.require(code.isupper() and len(code)<180,'ABA_UI_ERROR_UNBOUNDED')
            value.update(outcome='UI_PROBE_FINDING',code=code,nativeFreshConfirmed=False)
        value.update(afterCamera=camera(initial['drivingControl']),hostEndNs=time.monotonic_ns())
        h.atomic(case/'age-after.json',age_probe(module.read,Path(assignment),source['runId']))
        h.atomic(case/'result.json',value);probe_results.append(value);rounds+=1

    def send_gate(enabled,generation):
        nonlocal pending,all_gate_events
        intent=dict(enabled=enabled,expectedGeneration=generation,hostBeforeNs=time.monotonic_ns(),attemptOnce=True)
        h.atomic(root/('aba-gate-%02d-intent.json'%(generation+1)),intent)
        result=guest(native,root,'gate',data=dict(enabled=enabled,generation=generation))
        h.require(result['owners']==armed['owners'] and result['generation']==generation+1,'ABA_GATE_EFFECT_INVALID')
        pending=dict(generation=generation+1,enabled=enabled,deadline=time.monotonic()+12,sentAtNs=intent['hostBeforeNs'])
        all_gate_events=[];h.atomic(root/('aba-gate-%02d-sent.json'%(generation+1)),result)

    with (root/'stage-events.jsonl').open('x') as event_log,(root/'stage-host.jsonl').open('x') as host_log,(root/'stage-guest.jsonl').open('x') as guest_log:
        while True:
            h.require(not (root/'stop.request').exists(),'ABA_OPERATOR_STOPPED')
            h.require(owners(app,native,workspace)==initial,'ABA_SOURCE_OWNER_CHANGED')
            clean_display(evidence,root)
            cycle=time.monotonic();due=phases.due(cycle)
            if pending is None and due in ('NO_TRIGGER','COMPLETE'):
                outcome='INCONCLUSIVE_NO_TRIGGER' if due=='NO_TRIGGER' else 'ABA_MEASUREMENT_COMPLETED_NOT_ACCEPTANCE'
                break
            if pending is None and due=='OFF':send_gate(False,1)
            t0=time.monotonic_ns();view=api();t1=time.monotonic_ns();vision=view.get('vision') or {}
            trigger_code=trigger.observe(vision)
            rows=subprocess.check_output(['/bin/ps','-axo','pid=,ppid=,pcpu=,rss=,stat=,command='],text=True).splitlines()
            feed=feed_children(rows,initial['drivingControl'],assignment)
            ids=[v['pid'] for v in feed]
            h.require(len(ids)==1,'ABA_FEED_OWNER_MISSING_OR_AMBIGUOUS')
            if initial_feed is None:initial_feed=ids
            h.require(ids==initial_feed,'ABA_FEED_OWNER_CHANGED')
            sample=dict(seconds=round(cycle-began,3),beginNs=t0,endNs=t1,phase=phases.phase,
                        state=vision.get('state'),reason=vision.get('reason'),frame=vision.get('frame'),
                        cameraFrame=vision.get('cameraFrame'),captureAgeMs=vision.get('captureAgeMs'),
                        sourceState=view.get('source',{}).get('state'),ownerMetrics=process_metrics(rows,initial),feed=feed)
            host_log.write(json.dumps(sample)+'\n');host_log.flush();count+=1
            collected=guest(native,root,'collect',cursor);cursor=collected.pop('cursor');events=collected.pop('events')
            h.require(collected.get('freshScopedAvcDenials')==0 and collected.get('selinuxEnforcing') is True,'ABA_FRESH_SCOPED_SECURITY_FINDING')
            for row in events:event_log.write(json.dumps(row,separators=(',',':'))+'\n')
            event_log.flush();collected['seconds']=round(cycle-began,3);guest_log.write(json.dumps(collected)+'\n');guest_log.flush()
            identity=dict(oem={k:v['MainPID'] for k,v in collected['owners'].items()},
                          models={k:(v['pid'],v['cpuQuotaUs'],v['cpuPeriodUs']) for k,v in collected['processes'].items()})
            h.require(set(identity['models'])=={'perception','assessment'} and all(v['ActiveState']=='active' and v['NRestarts']=='0' for v in collected['owners'].values()),'ABA_GUEST_OWNER_UNHEALTHY')
            h.require(identity['models']['perception'][1:]==(280000,100000) and identity['models']['assessment'][1:]==(10000,100000),'ABA_BASELINE_CPU_QUOTA_CHANGED')
            if initial_guest is None:initial_guest=identity
            h.require(identity==initial_guest and identity['oem']=={k:str(v) for k,v in armed['owners'].items()},'ABA_GUEST_OWNER_OR_QUOTA_CHANGED')
            all_gate_events.extend(v for v in events if v['stage']=='PROBE');all_gate_events=all_gate_events[-30:]
            if pending is not None:
                if acknowledged(all_gate_events,pending['generation'],pending['enabled']):
                    confirmed=dict(pending,hostAckNs=time.monotonic_ns(),acks=all_gate_events)
                    confirmed.pop('deadline');phase_markers.append(confirmed)
                    h.atomic(root/('aba-gate-%02d-confirmed.json'%pending['generation']),confirmed)
                    phases.confirmed(pending['generation'],time.monotonic());pending=None
                else:h.require(time.monotonic()<pending['deadline'],'ABA_GATE_ACK_NOT_CONFIRMED')
            elif phases.phase=='A_WAIT':
                h.require(acknowledged(all_gate_events,0,False),'ABA_INITIAL_OFF_ACK_NOT_CONFIRMED')
                h.require(all(v['stage']=='PROBE' for v in events),'ABA_RECORDING_NOT_OFF')
                if trigger_code and sample['sourceState']=='RUNNING':
                    # One existing read, only at the stale trigger, confirms
                    # fresh raw camera availability without persisting pixels.
                    live=True;raw=None
                    if trigger_code=='SUSTAINED_RESULT_STALE_CAMERA_ADVANCES':
                        value=module.read(Path(assignment),source['runId'])
                        raw=dict(state=value['state'],captureAgeMs=value.get('captureAgeMs'))
                        live=raw['state'] in ('AVAILABLE','IMAGE_ONLY') and raw['captureAgeMs'] is not None and raw['captureAgeMs']<=1000
                    if live:
                        trigger_metadata=dict(code=trigger_code,seconds=sample['seconds'],hostNs=time.monotonic_ns(),raw=raw,ageMs=sample['captureAgeMs'])
                        h.atomic(root/'aba-trigger.json',trigger_metadata);send_gate(True,0)
                elif rounds<3 and cycle-began>=(0,900,1800)[rounds]:ui_probe(rounds)
            h.require(event_log.tell()<32*1024**2 and host_log.tell()<2*1024**2 and guest_log.tell()<4*1024**2,'ABA_EVIDENCE_LIMIT')
            h.atomic(root/'aba-progress.json',dict(state='OBSERVING',phase=phases.phase,seconds=round(time.monotonic()-began,2),
                      waitLimitSeconds=WAIT_LIMIT,phaseSeconds=PHASE_SECONDS,samples=count,analysisState=sample['state'],
                      captureAgeMs=sample['captureAgeMs'],uiProbesCompleted=rounds,triggered=trigger_metadata is not None,
                      transitionPending=pending is not None))
            time.sleep(5)  # Same diagnostic05 quiet sampling cadence in ALL phases.
    result=dict(outcome=outcome,acceptanceClaimed=False,actualSeconds=round(time.monotonic()-began,2),samples=count,
                trigger=trigger_metadata,phaseMarkers=phase_markers,uiProbes=probe_results,
                phasesRun=['A_WAIT']+(['B_RECORDING','A_AFTER'] if len(phase_markers)==2 else []),
                rootCauseAutomaticallyClaimed=False,productRebuilt=False,ageLimitChanged=False,permissionsChanged=False,
                ownersUnchanged=True,modelsRestarted=False,recordingOnlyIntervention=True)
    h.atomic(root/'aba-result.json',result)
    return result
