#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""One stock-service collector-only A -> B -> A; no builds, wrappers or clock."""
import argparse
import importlib.util
import json
import math
import os
from pathlib import Path
import queue
import subprocess
import sys
import threading
import time
sys.path.insert(0,str(Path(__file__).parent))
import remote_harness as h
from vision_observer_aba import Trigger

WAIT_LIMIT=2100
PERIOD=5
PHASE_SECONDS=60


def next_tick(origin,now,period=PERIOD):
    """Skip missed slots, never catch up with a burst or drift after slow work."""
    return origin+(math.floor(max(0,now-origin)/period)+1)*period


def guest_read(native,root,expression,owned=False):
    from aosedge_demo_orchestrator.vm import access_path
    from aosedge_demo_orchestrator.guest_access import ssh_command
    item=json.loads((native/'.run/demo-current/journal.json').read_bytes())['vehicles']['test']
    h.require(item['localVmId']=='89273f16-4be0-4b22-b4cb-58d08533c8bc' and item['runtime']['state']=='RUNNING','COLLECTOR_SAME_ACTIVE_VM_REQUIRED')
    command=ssh_command(access_path(native,'test'),item['sshPort'],8)
    # Only fixed read-only expressions are constructed by this module.
    source=(root/'vision_stage_guest.py').read_text()+'\n'+(root/'vision_collector_guest.py').read_text()
    code=source+'\ntry:\n value='+expression+'\n print(json.dumps(dict(ok=True,value=value)))\nexcept Exception as error:\n s=str(error);print(json.dumps(dict(ok=False,code=s if s.isupper() and len(s)<150 else type(error).__name__)))\n'
    marker='COLLECTOR_FIXED_READ_ONLY'
    h.require(marker not in code,'COLLECTOR_CODE_DELIMITER')
    before=time.monotonic_ns();child=None
    try:
        child=subprocess.Popen(command,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True)
        if owned:h.atomic(root/'collector-ssh-owner.json',dict(pid=child.pid,parentPid=os.getpid(),ownedByCollector=True))
        stdout,_=child.communicate("python3 -I -B - <<'"+marker+"'\n"+code+'\n'+marker+'\n',timeout=55)
        h.require(child.returncode==0 and len(stdout)<8*1024**2,'COLLECTOR_GUEST_TRANSPORT_FAILED')
        value=json.loads(stdout);h.require(value['ok'],value.get('code','COLLECTOR_GUEST_FAILED'))
        result=value['value'];result.update(hostBeforeNs=before,hostAfterNs=time.monotonic_ns());return result
    finally:
        if child is not None:
            if child.poll() is None:child.terminate();child.wait(timeout=5)
            if owned:h.atomic(root/'collector-ssh-exit.json',dict(pid=child.pid,exited=child.poll() is not None,exitStatus=child.returncode))


def model_identity(value):
    models=value['processes']
    h.require(set(models)=={'perception','assessment'},'COLLECTOR_MODEL_ROLE_MISSING')
    identity={k:(v['pid'],v['cpuQuotaUs'],v['cpuPeriodUs']) for k,v in models.items()}
    h.require(identity['perception'][1:]==(280000,100000) and identity['assessment'][1:]==(10000,100000),'COLLECTOR_MODEL_QUOTA_CHANGED')
    return identity


def validate_sample(value,baseline):
    h.require(not value['events'],'COLLECTOR_UNEXPECTED_STAGE_EVENTS')
    h.require(value['selinuxEnforcing'] is True and value['freshScopedAvcDenials']==0,'COLLECTOR_FRESH_SECURITY_FINDING')
    h.require(model_identity(value)==model_identity(baseline),'COLLECTOR_MODEL_OWNER_CHANGED')
    h.require(all(v['ActiveState']=='active' and v['NRestarts']=='0' and int(v['MainPID'])==baseline['owners'][k]['pid'] for k,v in value['owners'].items()),'COLLECTOR_OEM_OWNER_CHANGED')


def collector_worker(root):
    c=json.loads((root/'context.json').read_bytes())
    sys.path.insert(0,str(Path(c['main']['packageRoot'])/'aosedge-sdv-demo/apps/demo-orchestrator/src'))
    native=Path.home()/'SDV-Vision-Camera-Image-Lab-Data'
    baseline=json.loads((root/'collector-stock-start.json').read_bytes())
    result=dict(outcome='NOT_COMPLETE',samples=0,cleanup={});cursor=None;audit=baseline['auditCursor'];origin=time.monotonic();due=origin
    try:
        with (root/'collector-guest.jsonl').open('x') as log:
            while not (root/'collector.stop').exists() and not (root/'stop.request').exists():
                h.require(time.monotonic()-origin<150,'COLLECTOR_LIFETIME_LIMIT')
                if time.monotonic()<due:time.sleep(min(.1,due-time.monotonic()));continue
                value=guest_read(native,root,'collector_sample('+repr(cursor)+','+repr(audit)+')',owned=True)
                cursor=value.pop('cursor');audit=value.pop('auditCursor');validate_sample(value,baseline)
                log.write(json.dumps(value)+'\n');log.flush();result['samples']+=1
                h.require(log.tell()<4*1024**2,'COLLECTOR_EVIDENCE_LIMIT')
                if result['samples']==1:h.atomic(root/'collector-ready.json',dict(hostNs=time.monotonic_ns(),pid=os.getpid(),firstSampleValidated=True))
                due=next_tick(origin,time.monotonic())
        result['outcome']='COLLECTOR_STOPPED'
    except Exception as error:
        value=str(error);result['code']=value if value.isupper() and len(value)<180 else type(error).__name__
    finally:
        if (root/'collector-ssh-owner.json').exists():
            owner=json.loads((root/'collector-ssh-owner.json').read_bytes());exited=json.loads((root/'collector-ssh-exit.json').read_bytes())
            result['cleanup']['ownedGuestSshExited']=owner['pid']==exited['pid'] and exited['exited']
        else:result['cleanup']['ownedGuestSshExited']=True
        h.atomic(root/'collector-worker-result.json',result)
    return 0 if result['outcome']=='COLLECTOR_STOPPED' and all(result['cleanup'].values()) else 1


class ApiSampler:
    """Independent fixed-deadline API sampling, never blocked by guest or AX."""
    def __init__(self,root,read,origin):
        self.root=root;self.read=read;self.origin=origin;self.stop=threading.Event();self.rows=queue.Queue(maxsize=512);self.error=None;self.count=0
        self.thread=threading.Thread(target=self.run,name='fixed-five-second-api',daemon=True)
    def run(self):
        due=self.origin
        try:
            with (self.root/'collector-api.jsonl').open('x') as log:
                while not self.stop.wait(max(0,due-time.monotonic())):
                    begin=time.monotonic_ns();view=self.read();end=time.monotonic_ns();v=view.get('vision') or {}
                    h.require(view.get('profile')=='vision' and view.get('source',{}).get('state')=='RUNNING','COLLECTOR_API_SOURCE_CHANGED')
                    # Validate without adjusting capture age or retaining arbitrary payload.
                    Trigger().observe(v)
                    reason=v.get('reason');h.require(reason is None or type(reason) is str and len(reason)<100 and reason.replace('_','').isupper(),'COLLECTOR_API_REASON_INVALID')
                    row=dict(beginNs=begin,endNs=end,scheduledNs=int(due*1e9),seconds=round(begin/1e9-self.origin,3),state=v.get('state'),reason=reason,
                        frame=v.get('frame'),cameraFrame=v.get('cameraFrame'),captureAgeMs=v.get('captureAgeMs'))
                    log.write(json.dumps(row)+'\n');log.flush();self.rows.put_nowait(row);self.count+=1
                    h.require(log.tell()<2*1024**2,'COLLECTOR_API_EVIDENCE_LIMIT')
                    due=next_tick(self.origin,time.monotonic())
        except Exception as error:
            value=str(error);self.error=value if value.isupper() and len(value)<180 else type(error).__name__
    def close(self):
        self.stop.set();self.thread.join(timeout=12);h.require(not self.thread.is_alive(),'COLLECTOR_API_SAMPLER_NOT_STOPPED')


def start_collector(root):
    h.require(not (root/'collector-start-intent.json').exists(),'COLLECTOR_START_ALREADY_ATTEMPTED')
    h.atomic(root/'collector-start-intent.json',dict(attemptOnce=True,hostNs=time.monotonic_ns(),readOnly=True))
    with (root/'collector-worker.log').open('x') as log:
        child=subprocess.Popen([sys.executable,'-I','-B',str(root/'vision_collector_aba.py'),'--collector-worker',str(root)],
            stdin=subprocess.DEVNULL,stdout=log,stderr=log,start_new_session=True)
    h.atomic(root/'collector-owner.json',dict(pid=child.pid,parentPid=os.getpid(),ownedByScenario=True))
    return child


def stop_collector(root,child):
    # One stop intent. Cleanup may join an already requested stop, not relaunch it.
    if not (root/'collector-stop-intent.json').exists():
        h.atomic(root/'collector-stop-intent.json',dict(attemptOnce=True,hostNs=time.monotonic_ns()))
        (root/'collector.stop').touch(exist_ok=False)
    child.wait(timeout=65)
    value=json.loads((root/'collector-worker-result.json').read_bytes())
    h.require(child.returncode==0 and value['outcome']=='COLLECTOR_STOPPED' and value['cleanup']['ownedGuestSshExited'],'COLLECTOR_EXIT_NOT_CONFIRMED')
    h.atomic(root/'collector-exit-confirmed.json',dict(pid=child.pid,hostNs=time.monotonic_ns(),workerExited=True,ownedGuestSshExited=True))


def run(app,native,workspace,root):
    from vision_services_soak import owners,api,DisplayEvidenceCursor,clean_display
    from vision_display_diagnostic import camera,age_probe,process_metrics
    from vision_services_review import native_display_proof
    from vision_presenter_page import prove as page
    from vision_native_controls import prove as controls
    source=json.loads((native/'.run/demo-current/journal.json').read_bytes())['source'];initial=owners(app,native,workspace)
    assignment=source['runnerCommand'][source['runnerCommand'].index('--viss-assignment-socket')+1]
    path=app.source_service.driver.assets()['runner'].parent/'native_vision_feed.py'
    spec=importlib.util.spec_from_file_location('collector_existing_reader',path);module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    baseline=guest_read(native,root,'stock_snapshot()');h.atomic(root/'collector-stock-start.json',baseline);model_identity(baseline)
    h.require(all(v['active']=='active' and v['restarts']==0 and v['pid']>1 for v in baseline['owners'].values()),'COLLECTOR_STOCK_OWNERS_UNHEALTHY')
    pre=json.loads((root/'collector-stock-preflight.json').read_bytes())
    h.require(baseline['stockSignature']==pre['stockSignature'],'COLLECTOR_STOCK_CHANGED_DURING_STARTUP')
    h.require(not (root/'stage-clock-owner.json').exists() and not (root/'collector-owner.json').exists(),'COLLECTOR_A_BASELINE_CONTAMINATED')
    evidence=DisplayEvidenceCursor(native/source['runDirectory']/'events.jsonl');clean_display(evidence,root)
    crashes=Path.home()/'Library/Logs/DiagnosticReports';crash_baseline={p.name for p in crashes.glob('VisionDrivingControl-*.ips')}
    began=time.monotonic();sampler=ApiSampler(root,api,began);trigger=Trigger();child=None;phase='A_WAIT';phase_since=began
    markers=[];probes=[];triggered=None;feed_pid=None;startup_deadline=None;outcome='NOT_COMPLETE'
    sampler.thread.start()
    try:
        with (root/'collector-host.jsonl').open('x') as log:
            while True:
                h.require(not (root/'stop.request').exists(),'COLLECTOR_OPERATOR_STOPPED')
                h.require(sampler.error is None,sampler.error or 'COLLECTOR_API_ERROR')
                now=time.monotonic()
                if phase=='A_WAIT' and now-began>=WAIT_LIMIT:outcome='INCONCLUSIVE_NO_TRIGGER';break
                if phase=='B_STARTING':
                    h.require(child.poll() is None,'COLLECTOR_DIED_BEFORE_READY')
                    if (root/'collector-ready.json').exists():
                        ready=json.loads((root/'collector-ready.json').read_bytes());phase='B_COLLECTING';phase_since=time.monotonic()
                        markers.append(dict(phase=phase,hostNs=time.monotonic_ns(),readyHostNs=ready['hostNs']));h.atomic(root/'collector-phase-markers.json',markers)
                    else:h.require(now<startup_deadline,'COLLECTOR_READY_TIMEOUT')
                elif phase=='B_COLLECTING':
                    h.require(child.poll() is None,'COLLECTOR_UNEXPECTED_EXIT')
                    if now-phase_since>=PHASE_SECONDS:
                        markers.append(dict(phase='B_END',hostNs=time.monotonic_ns()));stop_collector(root,child)
                        phase='A_AFTER';phase_since=time.monotonic();markers.append(dict(phase=phase,hostNs=time.monotonic_ns()));h.atomic(root/'collector-phase-markers.json',markers)
                elif phase=='A_AFTER' and now-phase_since>=PHASE_SECONDS:outcome='COLLECTOR_ABA_MEASUREMENT_COMPLETED_NOT_ACCEPTANCE';break
                try:sample=sampler.rows.get(timeout=.1)
                except queue.Empty:continue
                h.require(owners(app,native,workspace)==initial,'COLLECTOR_SOURCE_OWNER_CHANGED');clean_display(evidence,root)
                h.require(not ({p.name for p in crashes.glob('VisionDrivingControl-*.ips')}-crash_baseline),'COLLECTOR_NEW_NATIVE_CRASH')
                rows=subprocess.check_output(['/bin/ps','-axo','pid=,ppid=,pcpu=,rss=,stat=,command='],text=True).splitlines()
                # Resolve the actual script argument before -c, never command-text grep.
                import shlex
                feed=[]
                for row in rows:
                    parts=row.strip().split(None,5)
                    if len(parts)!=6 or int(parts[1])!=initial['drivingControl']:continue
                    args=shlex.split(parts[5].split(' -c ',1)[0])
                    if any(Path(a).name=='native_vision_feed.py' for a in args[1:]) and '--socket' in args and args[args.index('--socket')+1]==assignment:feed.append(int(parts[0]))
                h.require(len(feed)==1,'COLLECTOR_FEED_MISSING_OR_AMBIGUOUS')
                if feed_pid is None:feed_pid=feed[0]
                h.require(feed==[feed_pid],'COLLECTOR_FEED_OWNER_CHANGED')
                log.write(json.dumps(dict(hostNs=time.monotonic_ns(),phase=phase,apiBeginNs=sample['beginNs'],feedPid=feed_pid,ownerMetrics=process_metrics(rows,initial)))+'\n');log.flush()
                if phase=='A_WAIT':
                    code=trigger.observe(sample)
                    if code:
                        raw=None
                        if code=='SUSTAINED_RESULT_STALE_CAMERA_ADVANCES':
                            value=module.read(Path(assignment),source['runId']);raw=dict(state=value['state'],captureAgeMs=value.get('captureAgeMs'))
                            h.require(raw['state'] in ('AVAILABLE','IMAGE_ONLY') and type(raw['captureAgeMs']) in (int,float) and 0<=raw['captureAgeMs']<=1000,'COLLECTOR_TRIGGER_RAW_NOT_FRESH')
                        triggered=dict(code=code,hostNs=time.monotonic_ns(),sampleNs=sample['beginNs'],raw=raw,ageMs=sample['captureAgeMs']);h.atomic(root/'collector-trigger.json',triggered)
                        markers.append(dict(phase='A_BEFORE_END',hostNs=triggered['hostNs']));child=start_collector(root);phase='B_STARTING';startup_deadline=time.monotonic()+65
                    elif len(probes)<3 and time.monotonic()-began>=(0,900,1800)[len(probes)]:
                        index=len(probes);case=root/('display-probe-%02d'%index);case.mkdir(mode=0o700)
                        h.atomic(case/'intent.json',dict(attemptOnce=True,scheduledSeconds=(0,900,1800)[index],sameDiagnostic05Ui=True))
                        value=dict(index=index,hostBeginNs=time.monotonic_ns(),beforeCamera=camera(initial['drivingControl']))
                        h.atomic(case/'age-before.json',age_probe(module.read,Path(assignment),source['runId']))
                        h.atomic(case/'camera-after-read-before-ui.json',dict(camera=camera(initial['drivingControl'])))
                        try:
                            page(workspace,case,expected_state=None);controls(initial['drivingControl'],case);proof=native_display_proof(app,native,case)
                            value.update(outcome='UI_PROBE_CONFIRMED' if proof['nativeWindowIdentityVerified'] else 'UI_PROBE_FINDING',nativeFreshConfirmed=proof['nativeWindowIdentityVerified'])
                        except h.Error as error:
                            code=str(error);h.require(code.isupper() and len(code)<180,'COLLECTOR_UI_ERROR_UNBOUNDED');value.update(outcome='UI_PROBE_FINDING',code=code,nativeFreshConfirmed=False)
                        value.update(hostEndNs=time.monotonic_ns(),afterCamera=camera(initial['drivingControl']))
                        h.atomic(case/'age-after.json',age_probe(module.read,Path(assignment),source['runId']));h.atomic(case/'result.json',value);probes.append(value)
                h.atomic(root/'collector-progress.json',dict(phase=phase,seconds=round(time.monotonic()-began,2),waitLimitSeconds=WAIT_LIMIT,phaseSeconds=PHASE_SECONDS,samples=sampler.count,
                    analysisState=sample['state'],captureAgeMs=sample['captureAgeMs'],triggered=triggered is not None,uiProbesCompleted=len(probes),wrappersInstalled=False,clockStarted=False))
        markers.append(dict(phase='A_WAIT_END' if child is None else 'A_AFTER_END',hostNs=time.monotonic_ns()));h.atomic(root/'collector-phase-markers.json',markers)
    finally:
        try:
            sampler.close()
        finally:
            try:
                if child is not None and not (root/'collector-exit-confirmed.json').exists():stop_collector(root,child)
            finally:
                worker_result=root/'collector-worker-result.json'
                h.atomic(root/'collector-owned-cleanup.json',dict(apiSamplerStopped=not sampler.thread.is_alive(),collectorStopped=child is None or child.poll() is not None,
                    guestSshExited=child is None or worker_result.exists() and json.loads(worker_result.read_bytes())['cleanup']['ownedGuestSshExited']))
    after=guest_read(native,root,'stock_snapshot()');audit=guest_read(native,root,'audit_since('+repr(pre['auditCursor'])+')');after.pop('auditCursor')
    h.require(after['stockSignature']==baseline['stockSignature'] and after['owners']==baseline['owners'] and model_identity(after)==model_identity(baseline),'COLLECTOR_STOCK_OWNER_OR_POLICY_CHANGED')
    h.require(audit['freshScopedAvcDenials']==0 and audit['selinuxEnforcing'],'COLLECTOR_FRESH_SECURITY_FINDING')
    h.atomic(root/'collector-stock-final.json',dict(stockUnchanged=True,ownersUnchanged=True,modelsUnchanged=True,wrappersAbsent=True,policyAndSlotUnchanged=True,freshScopedAvcDenials=0))
    result=dict(outcome=outcome,acceptanceClaimed=False,actualSeconds=round(time.monotonic()-began,2),samples=sampler.count,trigger=triggered,phaseMarkers=markers,uiProbes=probes,
        phasesRun=['A_WAIT']+(['B_COLLECTING','A_AFTER'] if child is not None else []),wrappersInstalled=False,clockStarted=False,productRebuilt=False,ownersUnchanged=True,modelsRestarted=False)
    h.atomic(root/'collector-result.json',result);return result


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--collector-worker',type=Path,required=True);args=parser.parse_args();raise SystemExit(collector_worker(args.collector_worker))
