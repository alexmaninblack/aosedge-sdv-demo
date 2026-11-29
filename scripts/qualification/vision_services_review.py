#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Explicit M4 human review, operator-closed workspace; no acceptance PASS."""
import argparse
import ast
import base64
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import threading
import time
import traceback
from uuid import uuid4
sys.path.insert(0,str(Path(__file__).resolve().parent))
import remote_harness as h


def reconcile_page_failure(previous_root,prior,records):
    """A new soak needs exact failure evidence and a live-proven reader fix."""
    evidence=json.loads((previous_root/'failure-diagnostic.json').read_bytes())
    failures=[v for k,v in evidence.items() if k.endswith('/native-page-error.json')]
    h.require(len(failures)==1,'REVIEW_VISIBLE_STATE_FAILURE_NOT_RECONCILED')
    view=failures[0]['details'];rows=view['text']['Demo Presenter — Platform']
    changed=prior['files']['vision_presenter_page.py']!=h.digest(Path(__file__).with_name('vision_presenter_page.py'))
    if 'UNAVAILABLE' in rows:
        h.require(changed,'REVIEW_VISIBLE_STATE_FAILURE_NOT_RECONCILED')
        return
    # The old reader held references to text children replaced by render().
    # Prove the corrected observer on the unchanged real M4 WKWebView before
    # restarting the entire duration; fixture results are not live acceptance.
    before=json.loads((records/'vision-presenter-ax-fixture-04/observation.json').read_bytes())['result']
    after=json.loads((records/'vision-presenter-ax-fixture-06/observation.json').read_bytes())['result']
    h.require('Analysis' in rows and 'RESULT STALE' in rows and changed
        and any(v['analysis'] is None for v in before['originalReader'])
        and after['completeStateReads']==len(after['reader'])==20
        and after['readerSha256']==h.digest(Path(__file__).with_name('vision_presenter_page.py'))
        and after['nativeStopped'] and after['serverStopped'] and after['allJournalsUnchanged']
        and after['syntheticOnly'] and not after['acceptanceClaimed'],
        'REVIEW_AX_REPLACEMENT_FAILURE_NOT_RECONCILED')


def reconcile_native_freshness_failure(prior,records):
    proof=json.loads((records/'vision-native-pacing-proof-01.json').read_bytes())
    diagnostic=json.loads((records/'vision-native-display-diagnostic-01/collected-results.json').read_bytes())
    stopped=json.loads((records/'vision-native-display-diagnostic-01/independent-stop.json').read_bytes())
    successor=json.loads((records/'vision-services-host-13/result.json').read_bytes())
    h.require(proof['outcome']=='PASS_REAL_PULL_READER_PACING_AND_DELAY_NEGATIVE'
        and proof['before']['fresh']<=3 and proof['after']['fresh']==proof['after']['received']==20
        and proof['delayed']['fresh']==0 and proof['maximumCaptureAgeMs']==1000
        and diagnostic['result.json']['outcome']=='DIAGNOSTIC_SESSION_ENDED'
        and all(diagnostic['result.json']['cleanup'].values())
        and all(v for k,v in stopped.items() if k!='portsFree') and all(stopped['portsFree'].values())
        and successor['signatureVerified'] and successor['retainedJournalsUnchanged']
        and successor['manifestSha256']!=prior['host']['manifestSha256'],
        'REVIEW_NATIVE_PACING_FAILURE_NOT_RECONCILED')


def extended_display_evidence(records):
    """Only extend observation after a clean, full-length non-reproduction.

    This does not reconcile the original defect or permit another soak. Reuse
    the same diagnostic-only product bytes to capture an intermittent exit.
    """
    previous=records/'vision-native-display-diagnostic-03'
    result=json.loads((previous/'result.json').read_bytes())
    observed=json.loads((previous/'collected-results.json').read_bytes())
    stopped=json.loads((previous/'independent-stop.json').read_bytes())
    prior=json.loads((previous/'context.json').read_bytes())
    host=json.loads((records/'vision-services-host-14/result.json').read_bytes())
    diagnostic=observed['display-diagnostic-result.json']
    h.require(result['outcome']=='DIAGNOSTIC_SESSION_ENDED' and not result['acceptanceClaimed']
        and all(result['cleanup'].values()) and diagnostic['seconds']>=1200
        and diagnostic['requiredObservationSeconds']==1200 and not diagnostic['feedLossObserved']
        and not diagnostic['acceptanceClaimed'] and not diagnostic['fullSecurityQualified']
        and diagnostic['sameOwners'] and len(diagnostic['probes'])==2
        and all(p.get('proof',{}).get('outcome')=='PASS_REAL_NATIVE_MATCHED_DISPLAY_READ_AND_AX'
            for p in diagnostic['probes'])
        and all(stopped.get(k) is True for k in ('sameUnit','sameVm','ownedCommandsAbsent',
            'ownedNativeAbsent','ownedQemuAbsent','diskPresent'))
        and stopped['sourceState']==stopped['vmState']=='STOPPED'
        and all(stopped['portsFree'].values())
        and host['manifestSha256']==prior['host']['manifestSha256']
        and host['signatureVerified'] and host['retainedJournalsUnchanged'],
        'REVIEW_EXTENDED_DISPLAY_DIAGNOSTIC_EVIDENCE_REQUIRED')


def reconcile_display_recovery(records,prior):
    fixture=json.loads((records/'vision-display-recovery-fixture-04/result.json').read_bytes())
    loss=json.loads((records/'vision-native-display-diagnostic-04/result.json').read_bytes())
    host=json.loads((records/'vision-services-host-15/result.json').read_bytes())
    h.require(fixture['outcome']=='PASS_NATIVE_RECOVERY_FIXTURE_NOT_LIVE_ACCEPTANCE' and not fixture['transientReparenting']
        and fixture['journalsUnchanged'] and fixture['nativeStopped'] and fixture['ownedFeedAbsent']
        and fixture['manualSemanticPress'] and not fixture['ownerOverlap']
        and not fixture['recovered']['geometryChanged'] and not fixture['recovered']['oldDuringRecovery']
        and loss['diagnostic']['feedLossObserved'] and all(loss['cleanup'].values())
        and any(v['code']=='VISION_FEED_FAILURE WRITE_DEADLINE errno=0' for v in loss['diagnostic']['exitEvents'])
        and host['signatureVerified'] and host['retainedJournalsUnchanged'] and host['sameVmAndUnit']
        and host['manifestSha256']!=prior['host']['manifestSha256'],'REVIEW_DISPLAY_RECOVERY_NOT_PROVEN')


def reconcile_linear_scan(records,prior):
    """Require actual-pipe A/B proof and a new signed reader, never a blind retry."""
    previous=records/'vision-native-stability-soak-08'
    failed=json.loads((previous/'result.json').read_bytes())
    finding=json.loads((previous/'stability-soak/display-transport-finding.json').read_bytes())
    stopped=json.loads((previous/'independent-stop.json').read_bytes())
    proof=json.loads((records/'vision-reader-pipe-scan-proof-01.json').read_bytes())
    host=json.loads((records/'vision-services-host-16/result.json').read_bytes())
    before,after=proof['results']
    h.require(failed['outcome']=='NOT_COMPLETE' and failed['code']=='VISION_UNEXPECTED_DISPLAY_RECOVERY'
        and all(failed['cleanup'].values()) and not finding['cleanStability']
        and any(v['code']=='VISION_FEED_FAILURE WRITE_DEADLINE errno=0' for v in finding['events'])
        and all(stopped.get(k) is True for k in ('sameUnit','sameVm','ownedCommandsAbsent',
            'ownedNativeAbsent','ownedQemuAbsent','ownedFeedAbsent','diskPresent'))
        and stopped['sourceState']==stopped['vmState']=='STOPPED' and all(stopped['portsFree'].values())
        and proof['kind']=='TRANSIENT_ACTUAL_PIPE_SYNTHETIC_INPUT_NOT_LIVE_ACCEPTANCE'
        and proof['unchangedWriteBudgetMs']==100 and proof['unchangedAgeMs']==1000 and not proof['vmStarted']
        and before['mode']=='accumulated' and before['ended'] and before['fresh']<20
        and 'VISION_FEED_FAILURE WRITE_DEADLINE errno=0' in before['codes']
        and after['mode']=='new-chunk' and not after['ended'] and after['fresh']==20
        and before['packetBytes']==after['packetBytes'] and 1398000<after['packetBytes']<=2097153
        and not any('FAILURE' in v or 'RECOVERY' in v for v in after['codes'])
        and host['signatureVerified'] and host['retainedJournalsUnchanged'] and host['sameVmAndUnit']
        and host['manifestSha256']!=prior['host']['manifestSha256'],'REVIEW_LINEAR_SCAN_NOT_PROVEN')


def freshness_diagnostic_evidence(records):
    """Localize a different boundary on unchanged bytes, not another soak."""
    old=records/'vision-native-stability-soak-09'
    result=json.loads((old/'result.json').read_bytes())
    prior=json.loads((old/'context.json').read_bytes())
    stopped=json.loads((old/'independent-stop.json').read_bytes())
    ui=json.loads((old/'stability-soak/ui-02/native-display-proof.json').read_bytes())
    ax=json.loads((old/'stability-soak/ui-02/native-ax-diagnostic.json').read_bytes())
    host=json.loads((records/'vision-services-host-16/result.json').read_bytes())
    h.require(result['outcome']=='NOT_COMPLETE' and result['code']=='VISION_SOAK_FRESH_NATIVE_IMAGE_NOT_CONFIRMED'
        and all(result['cleanup'].values()) and not result['acceptanceClaimed']
        and ui['uniqueMatchedFrames']==8 and not ui['nativeWindowIdentityVerified']
        and all(700<=v['ageMs']<=1000 for v in ui['samples'])
        and ax['exit']==0 and ax['stdout'].strip()=='WAITING_FOR_FRESH_NATIVE_CAMERA'
        and all(stopped.get(k) is True for k in ('sameUnit','sameVm','ownedCommandsAbsent',
            'ownedNativeAbsent','ownedQemuAbsent','ownedFeedAbsent','diskPresent'))
        and stopped['sourceState']==stopped['vmState']=='STOPPED' and all(stopped['portsFree'].values())
        and host['signatureVerified'] and host['retainedJournalsUnchanged'] and host['sameVmAndUnit']
        and host['manifestSha256']==prior['host']['manifestSha256'],
        'REVIEW_FRESHNESS_DIAGNOSTIC_EVIDENCE_REQUIRED')


def native_display_proof(app,native,records):
    """Read real native frames, then independently inspect the actual AX view."""
    from aosedge_demo_orchestrator.environment import JOURNAL
    state=json.loads((native/JOURNAL).read_bytes());source=state['source'];runner=source['runnerCommand']
    assignment=Path(runner[runner.index('--viss-assignment-socket')+1]);assets=app.source_service.driver.assets()
    module_path=assets['runner'].parent/'native_vision_feed.py'
    spec=importlib.util.spec_from_file_location('verified_native_display_read',module_path);module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    samples=[];seen=set();deadline=time.monotonic()+30
    while time.monotonic()<deadline and len(seen)<8:
        try:value=module.read(assignment,source['runId'])
        except (OSError,ValueError):time.sleep(.23);continue
        if value['state']=='AVAILABLE':
            image=value['image'];raw=base64.b64decode(image['base64'],validate=True)
            h.require(hashlib.sha256(raw).hexdigest()==image['sha256']==value['frame']['sha256']
                and (image['width'],image['height'])==(1280,720) and 0<len(raw)<=1048576
                and value['serviceVersions']==dict(perception='0.1.1',assessment='0.1.1'),'REVIEW_NATIVE_FRAME_ASSOCIATION_INVALID')
            visual=value['visualization'];h.require(len(visual['path'])<=64 and len(visual['detections'])<=128,'REVIEW_NATIVE_OVERLAY_BOUND_INVALID')
            seen.add(value['frame']['frame']);samples.append(dict(frame=value['frame']['frame'],ageMs=round(value['captureAgeMs'],1),
                pathPoints=len(visual['path']),detections=len(visual['detections'])))
        time.sleep(.2)
    h.require(len(seen)>=8,'REVIEW_FRESH_NATIVE_DISPLAY_NOT_CONFIRMED')
    h.atomic(records/'native-display-samples.json',dict(uniqueMatchedFrames=len(seen),samples=samples,pixelsPersisted=False))
    executable=runner[runner.index('--keyboard-ui')+1];control=str(native/source['controlDirectory'])
    pids=[pid for pid,args in app.source_service.driver.vm._processes() if args.startswith(executable+' ') and control in args]
    h.require(len(pids)==1,'REVIEW_NATIVE_WINDOW_OWNER_NOT_UNIQUE')
    script='''tell application "System Events"
set p to first application process whose unix id is PID
set ws to windows of p
if (count ws) is not 1 then error "VISION_WINDOW_NOT_UNIQUE"
set w to item 1 of ws
if value of attribute "AXIdentifier" of w is not "driving.vision.window" then error "VISION_WINDOW_ID_INVALID"
set es to entire contents of w
set found to 0
set freshCamera to false
repeat with e in es
set identity to ""
try
set identity to value of attribute "AXIdentifier" of e
end try
if identity is in {"vision.camera", "vision.tabs", "vision.layer.path", "vision.layer.objects"} then set found to found + 1
if identity is in {"driving.scene.brake", "driving.scene.tire"} then error "HEALTH_SCENE_PRESENT"
if identity is "vision.camera" then
try
set freshCamera to (value of attribute "AXDescription" of e is "Vision camera, original analyzed frame")
end try
end if
end repeat
if found is not 4 then error "VISION_NATIVE_CONTROLS_MISSING"
if not freshCamera then return "WAITING_FOR_FRESH_NATIVE_CAMERA"
return "NATIVE_VISION_AX_VERIFIED"
end tell'''.replace('PID',str(pids[0]))
    deadline=time.monotonic()+8
    while True:
        done=subprocess.run(['/usr/bin/osascript','-e',script],capture_output=True,text=True,timeout=15)
        if done.stdout.strip()!='WAITING_FOR_FRESH_NATIVE_CAMERA' or time.monotonic()>=deadline:break
        time.sleep(.15)
    verified=done.returncode==0 and done.stdout.strip()=='NATIVE_VISION_AX_VERIFIED'
    h.atomic(records/'native-ax-diagnostic.json',dict(exit=done.returncode,stdout=done.stdout[:256],diagnostic=done.stderr[:1800]))
    result=dict(outcome='PASS_REAL_NATIVE_MATCHED_DISPLAY_READ_AND_AX' if verified else 'MATCHED_FRAMES_UI_VERIFICATION_INCOMPLETE',uniqueMatchedFrames=len(seen),samples=samples,
        nativeWindowIdentityVerified=verified,exactNativeOwner=True,healthPackageChanged=False,modelAccuracyQualified=False,fullE2EQualified=False)
    h.atomic(records/'native-display-proof.json',result);return result


def native_visible_drive(app,native,records):
    """Bounded real native buttons and physical verification; retain workspace."""
    from aosedge_demo_orchestrator.environment import JOURNAL
    from vision_visible_drive import press
    source=json.loads((native/JOURNAL).read_bytes())['source'];runner=source['runnerCommand'];exe=runner[runner.index('--keyboard-ui')+1]
    control=str(native/source['controlDirectory']);driver=app.source_service.driver
    pids=[pid for pid,args in driver.vm._processes() if args.startswith(exe+' ') and control in args]
    h.require(len(pids)==1,'REVIEW_DRIVE_NATIVE_OWNER_REQUIRED');pid=pids[0];attempted=False;samples=[]
    def status():
        current=json.loads((native/JOURNAL).read_bytes())['source'];h.require(current['runId']==source['runId'],'REVIEW_DRIVE_SOURCE_CHANGED')
        result=driver.rpc(source,'status',str(uuid4()));h.require(result.get('fresh') and not result.get('held'),'REVIEW_DRIVE_FRESH_RELEASED_SOURCE_REQUIRED');return result['frame']
    try:
        frame=status();h.require(frame['activeMode'] in ('SAFE_STOP','MANUAL') and abs(frame['speedKmh'])<.5,'REVIEW_DRIVE_INITIAL_STOP_REQUIRED')
        h.atomic(records/'visible-motion-intent.json',dict(action='driving.autopilot',attemptOnce=True,seconds=30,shadowOnly=True))
        attempted=True;press(pid,'driving.autopilot');deadline=time.monotonic()+15
        while True:
            frame=status()
            if frame['activeMode']=='AUTOPILOT' and frame['speedKmh']>1:break
            h.require(time.monotonic()<deadline,'REVIEW_DRIVE_ACTUAL_MOTION_NOT_CONFIRMED');time.sleep(.2)
        print(json.dumps(dict(state='VISIBLE_NATIVE_VISION_DRIVE',seconds=30,windowOwner='shared-native-presenter')),flush=True)
        deadline=time.monotonic()+30
        while time.monotonic()<deadline:
            frame=status();h.require(frame['activeMode']=='AUTOPILOT','REVIEW_DRIVE_MODE_CHANGED')
            view=app.source_service.observe(guest=False,timeout=5).get('vision') or {}
            samples.append(dict(speedKmh=round(frame['speedKmh'],1),analysisState=view.get('state'),frame=view.get('frame')));time.sleep(.5)
    finally:
        if attempted:
            press(pid,'driving.safe-stop');deadline=time.monotonic()+20
            while True:
                frame=status()
                if frame['activeMode']=='SAFE_STOP' and abs(frame['speedKmh'])<=.5 and frame['brake']>=.99:break
                h.require(time.monotonic()<deadline,'REVIEW_DRIVE_PHYSICAL_SAFE_STOP_NOT_CONFIRMED');time.sleep(.2)
    result=dict(outcome='PASS_NATIVE_AUTOPILOT_AND_PHYSICAL_SAFE_STOP',shadowOnly=True,windowsRetained=True,
        samples=samples,movingSamples=sum(s['speedKmh']>1 for s in samples),availableAnalysisSamples=sum(s['analysisState']=='AVAILABLE' for s in samples))
    h.require(result['movingSamples']>=10 and result['availableAnalysisSamples']>=10,'REVIEW_DRIVE_FRESH_MOVING_ANALYSIS_NOT_CONFIRMED')
    h.atomic(records/'visible-drive-proof.json',result);return result


def worker(path):
    c=json.loads(path.read_bytes());root=path.parent;began=time.monotonic()
    out=dict(outcome='NOT_COMPLETE',acceptanceClaimed=False,securityGate='OPEN_PREVIOUS_UI_AVC',cleanup={})
    vm=native=app=server=thread=awake=workspace=None;retained={};source_attempted=False;profile_attempted=False;profile_clock=None
    short_drive=c.get('productShortDrive') is True
    red_start=c.get('requireRedStart') is True
    controlled_signal=c.get('controlledSignal')
    soak_controlled_signal=c.get('soakControlledSignal')
    controlled_before_timer=c.get('controlledSignalBeforeTimer') is True
    product=c.get('productSoak') is True or short_drive;projection=display_cursor=crash_before=presenter_command=None
    def stage(name,call):
        print(json.dumps(dict(stage=name,state='STARTED')),flush=True)
        start=time.monotonic();value=call()
        print(json.dumps(dict(stage=name,state='COMPLETE',seconds=round(time.monotonic()-start,2))),flush=True)
        return value
    try:
        h.require(subprocess.check_output(['/usr/sbin/sysctl','-n','hw.model'],text=True).strip()=='Mac16,8','REVIEW_M4_REQUIRED')
        desktop=subprocess.check_output(['/usr/sbin/ioreg','-n','Root','-d1'],text=True)
        h.require(not re.search('CGSSessionScreenIsLocked[^\r\n]{0,16}Yes',desktop),'REVIEW_M4_DESKTOP_LOCKED')
        for name,pin in c['files'].items():h.require(h.digest(root/name)==pin,'REVIEW_TOOL_CHANGED')
        package=Path(c['main']['packageRoot']);bundle=Path(c['host']['bundle'])
        subprocess.run(['/usr/bin/codesign','--verify','--deep','--strict','-R','=identifier "org.aosedge.sdvlab.vision.bootstrap" and anchor apple generic and certificate leaf[subject.OU] = "3NF57VKB3V"',str(bundle)],check=True,capture_output=True,timeout=120)
        sys.path.insert(0,str(package/'aosedge-sdv-demo/apps/demo-orchestrator/src'))
        import aosedge_demo_orchestrator
        from aosedge_demo_orchestrator import runtime_paths
        aosedge_demo_orchestrator.__path__.insert(0,str(bundle/'Contents/Resources/tooling/aosedge-sdv-demo/apps/demo-orchestrator/src/aosedge_demo_orchestrator'))
        from aosedge_demo_orchestrator import vision_bootstrap as v,presenter,vision_presenter
        from aosedge_demo_orchestrator.environment import EnvironmentService,JOURNAL
        from aosedge_demo_orchestrator.vm import VMService
        from aosedge_demo_orchestrator.application import DemoOrchestrator
        from aosedge_demo_orchestrator.workspace import WorkspaceService
        h.require(hasattr(vision_presenter,'NATIVE_CSS'),'REVIEW_NATIVE_PRESENTER_HOST_UPDATE_REQUIRED')
        bootstrap=v.verify(bundle,c['main']['manifestSha256'])
        h.require(bootstrap.manifest_sha256==c['host']['manifestSha256'],'REVIEW_SIGNED_HOST_CHANGED')
        if c.get('nativeDisplayPacket'):
            h.require(v.SignedVisionCatalog(bootstrap).vision_native_display,'REVIEW_NATIVE_DISPLAY_PROFILE_REQUIRED')
        native=Path.home()/v.INSTANCE_NAME;s=json.loads((native/JOURNAL).read_bytes());i=s['vehicles']['test']
        h.require(i['unitId']=='af6d074a-6ce1-49ba-b613-0476e7b6d1b5' and i['localVmId']=='89273f16-4be0-4b22-b4cb-58d08533c8bc'
            and i['runtime']['state']==s['source']['state']=='STOPPED' and not s['source'].get('operation'),'REVIEW_IDLE_SAME_VISION_REQUIRED')
        retained={Path.home()/n:(Path.home()/n/JOURNAL).read_bytes() for n in v.RETAINED_INSTANCE_NAMES}
        catalog=v.SignedVisionCatalog(bootstrap)
        if product:
            from vision_product_soak_runtime import Projection
            from vision_services_soak import DisplayEvidenceCursor,clean_display
            h.require((not controlled_signal or short_drive and red_start) and (not soak_controlled_signal or not short_drive)
                and (not controlled_before_timer or soak_controlled_signal)
                and c.get('nativeDisplayPacket') and c.get('injectedDelayMs')==0 and (
                short_drive and not c.get('productSoak') and not c.get('stabilitySoakSeconds') and not c.get('pageRecoveryProof')
                or not short_drive and not red_start and c.get('stabilitySoakSeconds')==10800 and c.get('pageRecoveryProof')),'PRODUCT_SOAK_PROFILE_INVALID')
            projection=Projection(root,c,native);catalog=stage('use-existing-pinned-gateway-and-camera-builds',lambda:projection.catalog(v,bootstrap))
            crash_before={p.name for p in (Path.home()/'Library/Logs/DiagnosticReports').glob('VisionDrivingControl-*.ips')}
            out.update(artifactReuse=True,injectedDelayMs=0)
        awake=subprocess.Popen(['/usr/bin/caffeinate','-d','-i','-w',str(os.getpid())],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        with runtime_paths.installed_session(native):
            env=EnvironmentService(catalog=catalog,vm_profile=v.VM_PROFILE);vm=VMService(env)
            app=DemoOrchestrator(environment_service=env,vm_service=vm)
            # Source start restores the saved native workspace itself. Serve
            # the page first, not after simulator/model readiness.
            server=presenter.make_server(vision_presenter.assets(root/'assets'),address=('127.0.0.1',18080),
                reader=vision_presenter.VisionReader(app.source_service),vision_only=True)
            thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            import urllib.request
            def page_ready():
                with urllib.request.urlopen('http://127.0.0.1:18080/',timeout=3) as response:
                    h.require(response.status==200 and b'Vision Pilot' in response.read(65536),'REVIEW_PAGE_NOT_READY')
                with urllib.request.urlopen('http://127.0.0.1:18080/api/presenter/client-state',timeout=3) as response:
                    client=json.load(response);h.require(client.get('canReload') is True and isinstance(client.get('sessionId'),str),'REVIEW_PAGE_RECOVERY_NOT_READY')
                return dict(pageServed=True,readOnlyRecoveryReady=True)
            stage('presenter-page-ready-before-native-windows',page_ready)
            from vision_presenter_page import prove as page_proof,inspect as page_inspect,contains as page_contains,PLATFORM
            workspace=WorkspaceService(env,app.source_service.driver)
            stage('presenter-only-native-window-start',lambda:workspace.execute('restore'))
            stage('presenter-only-visible-document-before-vm',lambda:page_proof(workspace,root,'cold-native-page',expected_state='UNAVAILABLE'))
            started=stage('same-vision-vm-start',lambda:vm.execute('start','test',timeout=150))
            if product:
                boot=started['vehicles']['test']
                if controlled_signal or soak_controlled_signal:
                    reason=boot.get('reason')
                    state=boot.get('state')
                    h.atomic(root/'vm-start-result.json',dict(
                        state=state if state in ('COMPLETED','PARTIAL','BLOCKED') else 'UNKNOWN',
                        reason=reason if reason is None or isinstance(reason,str) and re.fullmatch(
                            r'[A-Z][A-Z0-9_]{1,119}(?::test)?',reason) else 'REDACTED_NON_CLOSED_REASON',
                        durationSeconds=boot.get('durationSeconds'),
                        **{key:boot[key] if type(boot.get(key)) is bool else None
                           for key in ('guestReady','guestDnsReady')}))
                h.require(boot['state']=='COMPLETED','PRODUCT_SOAK_VM_START_NOT_CONFIRMED')
                stage('project-exact-built-camera-exchange-run-only',projection.prepare)
            if c.get('collectorAba'):
                from vision_collector_aba import guest_read
                stock=stage('read-only-stock-no-wrapper-preflight-before-carla',lambda:guest_read(native,root,'stock_snapshot()'))
                h.atomic(root/'collector-stock-preflight.json',stock)
            if c.get('stageProfile'):
                from vision_stage_latency import guest
                profile_attempted=True
                stage('temporary-same-identity-stage-observers',lambda:guest(native,root,'prepare'))
                projected=stage('numeric-collector-proof-before-carla',lambda:guest(native,root,'collect'))
                h.require(any(v['stage']=='PROBE' and v['role']==0 for v in projected['events']),'STAGE_CAMERA_OBSERVER_NOT_RECORDED')
                h.atomic(root/'stage-collector-proof.json',dict(cameraObserverRead=True,policyChanged=False,
                    processesFound=sorted(projected['processes']),clockIntervalMs=round((projected['hostAfterNs']-projected['hostBeforeNs'])/1e6,3)))
                if c.get('observerAba'):
                    h.require(any(v['stage']=='PROBE' and v.get('role')==0 and v.get('enabled') is False and v.get('generation')==0 for v in projected['events']),'ABA_CAMERA_INITIAL_OFF_NOT_PROVEN')
                    stage('recording-gate-capability-before-carla',lambda:guest(native,root,'capability'))
            source_attempted=True
            stage('visible-carla-and-driving-control-start',lambda:app.source_service.simulation('start',target='test'))
            if product:
                presenter_command=workspace.configuration()['presenterCommand']
                source=json.loads((native/JOURNAL).read_bytes())['source']
                display_cursor=DisplayEvidenceCursor(native/source['runDirectory']/'events.jsonl');clean_display(display_cursor,root)
            stage('existing-source-connect',app.source_service.initialize_test)
            stage('native-camera-and-model-input-start',lambda:app.source_service.camera_ingress('start'))
            until=time.monotonic()+90
            while True:
                if product:
                    h.require(not (root/'stop.request').exists(),'VISION_SOAK_OPERATOR_STOPPED');clean_display(display_cursor,root)
                view=app.source_service.observe(guest=False,timeout=5).get('vision') or {}
                if view.get('state')=='AVAILABLE' and view.get('reference'):break
                h.require(time.monotonic()<until,'REVIEW_NATIVE_RESULT_NOT_AVAILABLE');time.sleep(.2)
            workspace=WorkspaceService(env,app.source_service.driver)
            layout=stage('shared-native-presenter-workspace-restore',lambda:workspace.execute('restore'))
            # Reuse the normal bounded recovery when Dock registration changes
            # the usable display. Never reimplement geometry or move windows here.
            for _ in range(3):
                if not layout.get('retryPending'):break
                layout=workspace.execute('restore',recovery=True)
            h.atomic(root/'workspace.json',layout)
            h.require(layout['state']=='PLACED_AWAITING_VISUAL_REVIEW' and not layout['problems']
                and layout['zOrder']['state']=='VERIFIED','REVIEW_SHARED_PRESENTER_WORKSPACE_INCOMPLETE')
            stage('native-presenter-visible-page-and-tabs',lambda:page_proof(workspace,root))
            if c.get('pageRecoveryProof'):
                before=(native/JOURNAL).read_bytes();source=json.loads(before)['source']
                owners={key:app.source_service.driver.live_process(source[key]) for key in ('runnerCommand','simulatorCommand')}
                h.require(all(owners.values()),'REVIEW_PAGE_RECOVERY_SOURCE_OWNERS_REQUIRED')
                page_ready()
                with urllib.request.urlopen('http://127.0.0.1:18080/api/presenter/client-state',timeout=3) as response:old_client=json.load(response)
                # Exercise the original first-load failure, not a parallel
                # browser. Only the normal Presenter and read-only server stop.
                stage('page-recovery-presenter-close',lambda:workspace.execute('close'))
                server.shutdown();thread.join(timeout=5);server.server_close()
                h.require(not thread.is_alive(),'REVIEW_PAGE_SERVER_STOP_UNCONFIRMED')
                stage('page-recovery-native-window-before-server',lambda:workspace.execute('restore'))
                pid=workspace.configuration()['placement']['hostPid'];blank=page_inspect(pid)
                h.require(not page_contains(blank,PLATFORM,('Overview',)),'REVIEW_PAGE_FAILURE_NOT_EXERCISED')
                h.atomic(root/'page-initial-load-failure.json',dict(emptyNativeDocument=True,serverWasUnavailable=True,sourceRestarted=False))
                server=presenter.make_server(root/'assets',address=('127.0.0.1',18080),reader=vision_presenter.VisionReader(app.source_service),vision_only=True)
                thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
                stage('page-recovery-read-only-server-ready',page_ready)
                with urllib.request.urlopen('http://127.0.0.1:18080/api/presenter/client-state',timeout=3) as response:new_client=json.load(response)
                h.require(old_client['sessionId']!=new_client['sessionId'],'REVIEW_UI_GENERATION_NOT_ADVANCED')
                restored=stage('page-recovery-native-content-and-tabs',lambda:page_proof(workspace,root,'recovered-native-page'))
                h.require((native/JOURNAL).read_bytes()==before and all(app.source_service.driver.live_process(source[key])==pid for key,pid in owners.items()),
                    'REVIEW_PAGE_RECOVERY_CHANGED_LIVE_SOURCE')
                h.atomic(root/'page-recovery-proof.json',dict(outcome='PASS_NATIVE_FIRST_LOAD_FAILURE_AND_READ_ONLY_RECOVERY',
                    nativeContentAndTabsVerified=True,sourceJournalUnchanged=True,carlaAndControlPidsUnchanged=True,vmRecreated=False,modelsRedeployed=False))
            if c.get('nativeDisplayPacket'):
                proof=stage('real-matched-native-camera-and-window-proof',lambda:native_display_proof(app,native,root))
                if product:h.require(proof['nativeWindowIdentityVerified'],'PRODUCT_SOAK_STARTUP_NATIVE_IMAGE_NOT_CONFIRMED')
                if proof['nativeWindowIdentityVerified']:
                    # Keep the initial ego position for the controlled first drive.
                    if not red_start and not soak_controlled_signal:
                        stage('visible-native-autopilot-and-safe-stop',lambda:native_visible_drive(app,native,root))
                else:print(json.dumps(dict(state='HUMAN_REVIEW_RETAINED_UI_AUTOMATION_INCOMPLETE',acceptanceClaimed=False)),flush=True)
            ready=dict(state='READY_FOR_HUMAN_VISUAL_REVIEW',headed=True,tabs=['Overview','Perception','Assessment'],
                nativeResultsAvailable=True,cameraIngressRunning=True,carlaStarted=True,acceptanceClaimed=False,
                securityGate='OPEN_PREVIOUS_UI_AVC',holdSeconds=None,ownerPid=os.getpid(),windowOwner='shared-native-presenter')
            h.atomic(root/'ready.json',ready);print(json.dumps(ready),flush=True)
            from vision_services_soak import owners
            if short_drive:
                from vision_services_soak import drive_monitor
                from vision_soak_drive import fresh_analysis,native_soak_drive
                clean_display(display_cursor,root)
                stage('product-runtime-and-guest-owner-proof-before-short-drive',projection.check)
                initial=owners(app,native,workspace)
                view=app.source_service.observe(guest=False,timeout=5).get('vision') or {}
                h.require(fresh_analysis(view),'SHORT_DRIVE_INITIAL_FRESH_ANALYSIS_REQUIRED')
                check=drive_monitor(app,native,workspace,root,display_cursor,crash_before,initial,
                    last_available=time.monotonic(),strict=True)
                case=root/'short-signal-drive';case.mkdir(mode=0o700)
                proof=stage('one-bounded-signal-aware-vision-drive',lambda:native_soak_drive(app,native,case,check,
                    require_red_start=red_start,controlled_signal=controlled_signal))
                check(None);projection.check()
                out['shortDrive']={k:proof[k] for k in ('movingSamples','availableAnalysisSamples','redStops','confirmedGreens',
                    'safeStopConfirmed','redWaitSeconds','redStartArmed','controlledGreenSent','controlledRedFrames')}
                if red_start:h.require(proof['redStartArmed'] and proof['redStops']>0,'SHORT_DRIVE_RED_START_REQUIRED')
                out['outcome']=('PASS_RETAINED_VISION_SHORT_SIGNAL_DRIVE' if proof['redStops'] and
                    proof['confirmedGreens']==proof['redStops'] else 'SHORT_SIGNAL_DRIVE_INCONCLUSIVE_NO_RED')
            elif c.get('collectorAba'):
                from vision_collector_aba import run as collector_aba
                out['collectorAba']=stage('stock-services-collector-only-a-b-a',lambda:collector_aba(app,native,workspace,root))
                out['outcome']='COLLECTOR_ABA_SESSION_ENDED'
            elif c.get('observerAba'):
                from vision_observer_aba import run as aba
                from vision_stage_latency import start_clock
                profile_clock=start_clock(root,package)
                out['observerAba']=stage('threshold-triggered-observer-a-b-a',lambda:aba(app,native,workspace,root))
                out['outcome']='OBSERVER_ABA_SESSION_ENDED'
            elif c.get('stageProfile'):
                from vision_stage_latency import run as profile,start_clock
                if c.get('stageUiProbes'):profile_clock=start_clock(root,package)
                out['profile']=stage('bounded-stage-latency-profile',lambda:profile(app,native,workspace,root,ui_probes=c.get('stageUiProbes',False)))
                out['outcome']='STAGE_PROFILE_SESSION_ENDED'
            elif c.get('stabilitySoakSeconds'):
                from vision_services_soak import run as soak
                if product:
                    clean_display(display_cursor,root)
                    stage('product-runtime-and-guest-owner-proof-before-timer',projection.check)
                out['stability']=stage('three-hour-api-native-ui-soak',lambda:soak(app,native,workspace,root,c['stabilitySoakSeconds'],
                    product_check=projection.check if product else None,cursor=display_cursor,crash_before=crash_before,
                    first_controlled_signal=soak_controlled_signal,controlled_before_timer=controlled_before_timer))
                out['outcome']='PASS_RETAINED_VISION_API_UI_STABILITY'
            elif c.get('displayDiagnostic'):
                from vision_display_diagnostic import run as diagnose
                out['diagnostic']=stage('bounded-native-display-diagnostic',lambda:diagnose(app,native,workspace,root,c.get('displayDiagnosticCase',1)))
                out['outcome']='DIAGNOSTIC_SESSION_ENDED'
            else:
                while not (root/'stop.request').exists():
                    owners(app,native,workspace);time.sleep(2)
                out['outcome']='VISUAL_REVIEW_SESSION_ENDED';out['endedBy']='operator'
    except Exception as error:
        value=str(error);out.update(code=value if value.isupper() and len(value)<180 else type(error).__name__,
            failureLine=traceback.extract_tb(error.__traceback__)[-1].lineno)
    finally:
        if server is not None:
            server.shutdown();thread.join(timeout=5);server.server_close();out['cleanup']['presenterStopped']=not thread.is_alive()
        if vm is not None:
            with runtime_paths.installed_session(native):
                try:
                    if workspace is not None:
                        workspace.execute('close')
                        out['cleanup']['nativePresenterStopped']=not app.source_service.driver.live_process(workspace.configuration()['presenterCommand'])
                except Exception:out['cleanup']['nativePresenterStopped']=False
                try:
                    if source_attempted:app.source_service.simulation('stop',target='test')
                    out['cleanup']['sourceStopped']=json.loads((native/JOURNAL).read_bytes())['source']['state']=='STOPPED'
                except Exception:out['cleanup']['sourceStopped']=False
                if profile_attempted:
                    try:
                        from vision_stage_latency import guest
                        restored=guest(native,root,'restore');h.atomic(root/'stage-restored.json',restored)
                        out['cleanup']['stageProfileRestored']=all(restored.values())
                    except Exception as error:
                        value=str(error);out['cleanup']['stageProfileRestored']=False
                        out['profileRestoreCode']=value if value.isupper() else type(error).__name__
                if product and projection is not None:
                    try:out['cleanup']['productGuestRestored']=projection.restore()
                    except Exception:out['cleanup']['productGuestRestored']=False
                try:out['cleanup']['visionStopped']=vm.execute('stop','test',timeout=150)['vehicles']['test']['state']=='COMPLETED'
                except Exception:out['cleanup']['visionStopped']=False
            out['cleanup']['retainedJournalsUnchanged']=all((p/JOURNAL).read_bytes()==raw for p,raw in retained.items())
        if profile_clock is not None:
            try:
                profile_clock.wait(timeout=30)
                clock=json.loads((root/'stage-clock-result.json').read_bytes())
                out['cleanup']['profileClockStopped']=profile_clock.poll() is not None and clock['cleanup']['ownedGuestSshExited'] is True
            except Exception:out['cleanup']['profileClockStopped']=False
        if c.get('collectorAba'):
            owned=root/'collector-owned-cleanup.json'
            out['cleanup']['collectorAndApiStopped']=all(json.loads(owned.read_bytes()).values()) if owned.exists() else not (root/'collector-owner.json').exists()
        if awake is not None:awake.terminate();awake.wait(timeout=5);out['cleanup']['awakeHelperStopped']=True
        if product and projection is not None:
            try:out['cleanup']['temporaryInputsRemovedAndSignedRuntimeUnchanged']=projection.remove()
            except Exception:out['cleanup']['temporaryInputsRemovedAndSignedRuntimeUnchanged']=False
            try:out['cleanup']['independentOwnedStop']=projection.stop_check(app.source_service.driver if app is not None else None,presenter_command)
            except Exception:out['cleanup']['independentOwnedStop']=False
        if product and ('code' in out or not all(out['cleanup'].values())):out['outcome']='NOT_COMPLETE'
        out['seconds']=round(time.monotonic()-began,2);h.atomic(root/'result.json',out);print(json.dumps(out),flush=True)
    return 0 if out['outcome'] in ('VISUAL_REVIEW_SESSION_ENDED','PASS_RETAINED_VISION_API_UI_STABILITY','PASS_RETAINED_VISION_SHORT_SIGNAL_DRIVE','DIAGNOSTIC_SESSION_ENDED','STAGE_PROFILE_SESSION_ENDED','OBSERVER_ABA_SESSION_ENDED','COLLECTOR_ABA_SESSION_ENDED') and all(out['cleanup'].values()) else 1


def main():
    p=argparse.ArgumentParser();p.add_argument('--config',type=Path);p.add_argument('--worker',type=Path);p.add_argument('--stop',action='store_true');p.add_argument('--native-display',action='store_true');p.add_argument('--display-diagnostic',action='store_true');p.add_argument('--observer-aba',action='store_true');p.add_argument('--collector-aba',action='store_true');p.add_argument('--stage-profile',action='store_true');p.add_argument('--stage-attempt',type=int,choices=(1,2,3,4),default=1);p.add_argument('--stability-soak',action='store_true');p.add_argument('--stability-attempt',type=int,choices=(1,2,3,4,5,6,7,8,9),default=1);p.add_argument('--case-number',type=int,choices=(1,2,3,4,5),default=1);a=p.parse_args()
    if a.worker:return worker(a.worker)
    from vision_vm_campaign import configuration
    if a.stability_soak or a.display_diagnostic or a.stage_profile or a.observer_aba or a.collector_aba:a.native_display=True
    h.require(sum((a.stability_soak,a.display_diagnostic,a.stage_profile,a.observer_aba,a.collector_aba))<=1,'REVIEW_DIAGNOSTIC_IS_NOT_A_SOAK')
    c=configuration(a.config);records=Path(c['records'])/('vision-collector-aba-01' if a.collector_aba else 'vision-observer-aba-01' if a.observer_aba else ('vision-stage-latency-%02d'%a.stage_attempt) if a.stage_profile else ('vision-native-display-diagnostic-%02d'%a.case_number) if a.display_diagnostic else ('vision-native-stability-soak-%02d'%a.stability_attempt) if a.stability_soak else ('vision-native-driving-review-%02d'%a.case_number) if a.native_display else 'vision-human-visual-review-01');remote=Path(c['remoteRoot'])/records.name
    py=c['main']['packageRoot']+'/demo-artifacts/aosedge-sdv-demo/host-runtime/python/bin/python3.12'
    original_ui_pins=None
    if a.stop:
        code='from pathlib import Path;p=Path('+repr(str(remote))+');assert (p/"ready.json").is_file() and not (p/"result.json").exists();(p/"stop.request").touch(exist_ok=False)'
        print(h.remote(c['transport'],shlex.join([py,'-I','-B','-c',code]),timeout=15));return 0
    if a.collector_aba:
        plan=json.loads((Path(c['records'])/'vision-collector-aba-plan-20261104.json').read_bytes())
        h.require(plan['scenario']==records.name and plan['trigger']['maximumWaitSeconds']==2100 and plan['notAnAcceptanceRun'],'COLLECTOR_AUTHORIZED_PLAN_REQUIRED')
        previous=Path(c['records'])/'vision-observer-aba-01'
        prior=json.loads((previous/'result.json').read_bytes());stopped=json.loads((previous/'independent-stop.json').read_bytes())
        h.require(prior['outcome']=='OBSERVER_ABA_SESSION_ENDED' and all(prior['cleanup'].values())
            and stopped['sourceState']==stopped['vmState']=='STOPPED' and all(stopped['portsFree'].values())
            and all(stopped.get(k) is True for k in ('sameVm','sameUnit','diskPresent','ownedWorkerAbsent','ownedClockAbsent','overlayHasNoOpenHandles')),'COLLECTOR_PREVIOUS_EXPERIMENT_NOT_RECONCILED')
        frozen=json.loads((previous/'context.json').read_bytes())
        h.require(all(frozen['files'][name]==h.digest(Path(__file__).with_name(name)) for name in ('vision_stage_guest.py','vision_presenter_page.py','vision_native_controls.py','vision_display_diagnostic.py')),'COLLECTOR_BASE_READERS_CHANGED')
        original_ui_pins=frozen['comparisonOriginalUiRoutines'];source=Path(__file__).read_text();tree=ast.parse(source)
        current={node.name:hashlib.sha256(ast.get_source_segment(source,node).encode()).hexdigest() for node in tree.body if isinstance(node,ast.FunctionDef) and node.name in ('native_display_proof','native_visible_drive')}
        h.require(current==original_ui_pins and len(current)==2,'COLLECTOR_ORIGINAL_UI_ROUTINES_CHANGED')
    elif a.observer_aba:
        baseline=Path(c['records'])/'vision-stage-latency-04'
        prior=json.loads((baseline/'result.json').read_bytes());stopped=json.loads((baseline/'independent-stop.json').read_bytes())
        frozen=json.loads((baseline/'context.json').read_bytes())
        h.require(prior['outcome']=='STAGE_PROFILE_SESSION_ENDED' and prior['profile']['actualSeconds']>=2100
            and all(prior['cleanup'].values()) and prior['profile']['uiProbes']['findings']==0
            and stopped['sourceState']==stopped['vmState']=='STOPPED' and all(stopped['portsFree'].values())
            and all(stopped.get(k) is True for k in ('sameVm','sameUnit','diskPresent','ownedWorkerAbsent','ownedClockAbsent','overlayHasNoOpenHandles')),
            'ABA_PREVIOUS_COMPARISON_NOT_RECONCILED')
        h.require(all(frozen['files'][name]==h.digest(Path(__file__).with_name(name)) for name in ('vision_stage_probe.py','vision_stage_guest.py','vision_presenter_page.py','vision_native_controls.py')),'ABA_BASE_OBSERVERS_CHANGED')
        old=json.loads((Path(c['records'])/'vision-native-display-diagnostic-05/context.json').read_bytes())
        h.require(old['files']['vision_display_diagnostic.py']==h.digest(Path(__file__).with_name('vision_display_diagnostic.py')),'ABA_FAILURE_PROBES_CHANGED')
        original_ui_pins=frozen['comparisonOriginalUiRoutines']
        source=Path(__file__).read_text();tree=ast.parse(source)
        current={node.name:hashlib.sha256(ast.get_source_segment(source,node).encode()).hexdigest() for node in tree.body if isinstance(node,ast.FunctionDef) and node.name in ('native_display_proof','native_visible_drive')}
        h.require(current==original_ui_pins and len(current)==2,'ABA_ORIGINAL_UI_ROUTINES_CHANGED')
    elif a.stage_profile:
        previous=json.loads((Path(c['records'])/'vision-native-display-diagnostic-05/result.json').read_bytes())
        h.require(previous['outcome']=='DIAGNOSTIC_SESSION_ENDED' and all(previous['cleanup'].values()),'REVIEW_STAGE_PROFILE_BASELINE_NOT_STOPPED')
        if a.stage_attempt==2:
            previous_root=Path(c['records'])/'vision-stage-latency-01'
            failed=json.loads((previous_root/'result.json').read_bytes());old=json.loads((previous_root/'context.json').read_bytes())
            h.require(failed['code']=='STAGE_GUEST_TRANSPORT_FAILED' and all(failed['cleanup'].values())
                and old['files']['vision_stage_latency.py']!=h.digest(Path(__file__).with_name('vision_stage_latency.py')),
                'REVIEW_STAGE_TRANSPORT_FAILURE_NOT_RECONCILED')
        if a.stage_attempt==3:
            prior=json.loads((Path(c['records'])/'vision-stage-latency-02/result.json').read_bytes())
            capability=json.loads((Path(c['records'])/'vision-stage-collector-preflight.json').read_bytes())
            h.require(prior['code']=='STAGE_GUEST_COMMAND_FAILED' and all(prior['cleanup'].values())
                and capability['filtered']['pcreUnavailable'] and capability['unfiltered']['exit']==0
                and all(capability['cleanup'].values()),'REVIEW_COLLECTOR_CAPABILITY_NOT_PROVEN')
        if a.stage_attempt==4:
            baseline=Path(c['records'])/'vision-stage-latency-03'
            prior=json.loads((baseline/'result.json').read_bytes());frozen=json.loads((baseline/'context.json').read_bytes())
            stopped=json.loads((baseline/'independent-stop.json').read_bytes());workers=json.loads((baseline/'independent-worker-stop.json').read_bytes())
            h.require(prior['outcome']=='STAGE_PROFILE_SESSION_ENDED' and prior['profile']['actualSeconds']>=2100
                and all(prior['cleanup'].values()) and all(workers.values()) and stopped['sourceState']==stopped['vmState']=='STOPPED'
                and all(stopped['portsFree'].values()) and all(stopped.get(k) is True for k in ('sameVm','sameUnit','diskPresent','ownedCommandsAbsent','ownedNativeAbsent','ownedQemuAbsent','ownedFeedAbsent')),
                'REVIEW_STAGE_BASELINE_NOT_RECONCILED')
            here=Path(__file__).parent
            h.require(all(frozen['files'][name]==h.digest(here/name) for name in ('vision_stage_guest.py','vision_stage_probe.py','vision_presenter_page.py','vision_native_controls.py')),
                'REVIEW_STAGE_COMPARISON_OBSERVERS_CHANGED')
            code='''from pathlib import Path
import ast,hashlib,json
p=Path(BASELINE);raw=(p/'vision_services_review.py').read_bytes();expected=json.loads((p/'context.json').read_bytes())['files']['vision_services_review.py']
assert hashlib.sha256(raw).hexdigest()==expected
source=raw.decode();tree=ast.parse(source)
print(json.dumps({node.name:hashlib.sha256(ast.get_source_segment(source,node).encode()).hexdigest() for node in tree.body if isinstance(node,ast.FunctionDef) and node.name in ('native_display_proof','native_visible_drive')}))
'''.replace('BASELINE',repr(str(Path(c['remoteRoot'])/'vision-stage-latency-03')))
            original_ui_pins=json.loads(h.remote(c['transport'],shlex.join([py,'-I','-B','-c',code]),timeout=15))
            source=Path(__file__).read_text();tree=ast.parse(source)
            current={node.name:hashlib.sha256(ast.get_source_segment(source,node).encode()).hexdigest() for node in tree.body if isinstance(node,ast.FunctionDef) and node.name in ('native_display_proof','native_visible_drive')}
            h.require(current==original_ui_pins and len(current)==2,'REVIEW_ORIGINAL_UI_ROUTINES_CHANGED')
    elif a.display_diagnostic:
        h.require(a.case_number in (1,2,3,4,5),'REVIEW_DISPLAY_DIAGNOSTIC_CASE_INVALID')
        if a.case_number==5:freshness_diagnostic_evidence(Path(c['records']))
        else:
            failed=json.loads((Path(c['records'])/('vision-native-stability-soak-06' if a.case_number==1 else 'vision-native-stability-soak-07')/'result.json').read_bytes())
            h.require(failed['outcome']=='NOT_COMPLETE' and failed['code']=='VISION_SOAK_FRESH_NATIVE_IMAGE_NOT_CONFIRMED'
                and all(failed['cleanup'].values()),'REVIEW_DISPLAY_FAILURE_NOT_RECONCILED')
        if 2<=a.case_number<=4:
            previous=json.loads((Path(c['records'])/('vision-native-display-diagnostic-%02d'%(a.case_number-1))/'result.json').read_bytes())
            h.require(previous['outcome']=='DIAGNOSTIC_SESSION_ENDED' and all(previous['cleanup'].values()),'REVIEW_PREVIOUS_DIAGNOSTIC_NOT_STOPPED')
        if 3<=a.case_number<=4:
            old=json.loads((Path(c['records'])/'vision-native-display-diagnostic-02/collected-results.json').read_bytes())
            h.require(old['display-diagnostic-result.json']['feedLossObserved'] and old['display-diagnostic-result.json']['missingFeedSamples']>0,
                'REVIEW_FEED_LIFETIME_EVIDENCE_REQUIRED')
        if a.case_number==4:
            extended_display_evidence(Path(c['records']))
    elif a.stability_soak:
        previous=json.loads((Path(c['records'])/'vision-native-driving-review-05/result.json').read_bytes())
        h.require(all(previous['cleanup'].values()) and previous['outcome']=='VISUAL_REVIEW_SESSION_ENDED','REVIEW_PREVIOUS_SESSION_NOT_STOPPED')
        if a.stability_attempt>1:
            previous_root=Path(c['records'])/('vision-native-stability-soak-%02d'%(a.stability_attempt-1))
            failed=json.loads((previous_root/'result.json').read_bytes());prior=json.loads((previous_root/'context.json').read_bytes())
            h.require(failed['outcome']=='NOT_COMPLETE' and all(failed['cleanup'].values()),'REVIEW_HARNESS_FAILURE_NOT_RECONCILED')
            if a.stability_attempt==9:
                reconcile_linear_scan(Path(c['records']),prior)
            elif a.stability_attempt==8:
                reconcile_display_recovery(Path(c['records']),prior)
            elif failed.get('code')=='VISION_NATIVE_MEMORY_GROWTH':
                proof=json.loads((Path(c['records'])/'vision-native-pool-proof-02.json').read_bytes())
                before=json.loads(proof['before']['stdout']);after=json.loads(proof['after']['stdout'])
                successor=json.loads((Path(c['records'])/'vision-services-host-12/result.json').read_bytes())
                h.require(proof['before']['exit']==proof['after']['exit']==0 and before['growthBytes']>128*1024**2
                    and after['growthBytes']<32*1024**2 and after['received']>=150
                    and successor['signatureVerified'] and successor['retainedJournalsUnchanged']
                    and successor['manifestSha256']!=prior['host']['manifestSha256'],'REVIEW_MEMORY_FAILURE_NOT_FIXED')
            elif failed.get('code')=='PRESENTER_VISIBLE_CONTENT_NOT_CONFIRMED':
                reconcile_page_failure(previous_root,prior,Path(c['records']))
            elif failed.get('code')=='VISION_SOAK_FRESH_NATIVE_IMAGE_NOT_CONFIRMED':
                reconcile_native_freshness_failure(prior,Path(c['records']))
            elif failed.get('code')=='HOST_RUNTIME_UNDECLARED_FILE':
                restored=json.loads((Path(c['records'])/'host-runtime-bytecode-restore-01.json').read_bytes())
                h.require(restored['outcome']=='PASS_OWNED_BYTECODE_REMOVED_AND_STOCK_RUNTIME_REVERIFIED'
                    and restored['removedFiles']==3 and restored['allDeclaredPythonFilesReverified']
                    and restored['vmAndHealthJournalsUnchanged'],'REVIEW_RUNTIME_NOT_RESTORED')
            else:
                h.require(failed.get('code') in ('VISION_NATIVE_DISPLAY_INPUT_FAILED','VISION_NATIVE_DISPLAY_EFFECT_UNCONFIRMED')
                    and prior['files']['vision_native_controls.py']!=h.digest(Path(__file__).with_name('vision_native_controls.py')),
                    'REVIEW_HARNESS_FAILURE_NOT_RECONCILED')
    elif a.case_number>1:
        previous=json.loads((records.parent/('vision-native-driving-review-%02d'%(a.case_number-1))/'result.json').read_bytes())
        h.require(a.native_display and all(previous['cleanup'].values()) and (
            previous['outcome']=='NOT_COMPLETE' and previous.get('code') in ('REVIEW_NATIVE_AX_NOT_CONFIRMED','PRESENTER_NATIVE_AX_READ_FAILED','PRESENTER_NATIVE_TAB_INPUT_FAILED','PRESENTER_VISIBLE_CONTENT_NOT_CONFIRMED')
            or a.case_number==3 and previous['outcome']=='VISUAL_REVIEW_SESSION_ENDED' and previous['endedBy']=='operator'),
            'REVIEW_PREVIOUS_FAILURE_NOT_RECONCILED')
    h.require(not records.exists(),'REVIEW_CASE_EXISTS_RECONCILE');records.mkdir(mode=0o700)
    here=Path(__file__).parent;files=[Path(__file__),here/'remote_harness.py',here.parent/'distribution/installation_inputs.py']
    files.append(here/'vision_presenter_page.py')
    files.extend([here/'vision_services_soak.py',here/'vision_native_controls.py'])
    if a.stability_soak:files.append(here/'vision_soak_drive.py')
    if a.display_diagnostic:files.append(here/'vision_display_diagnostic.py')
    if a.collector_aba:
        files.extend(here/name for name in ('vision_stage_guest.py','vision_collector_guest.py','vision_collector_aba.py','vision_observer_aba.py','vision_display_diagnostic.py'))
        files.append(Path(c['records'])/'vision-collector-aba-plan-20261104.json')
    if a.stage_profile or a.observer_aba:
        files.extend(here/name for name in ('vision_stage_latency.py','vision_stage_guest.py','vision_stage_probe.py'))
        if a.stage_attempt==4 or a.observer_aba:files.extend(here/name for name in ('vision_stage_ui_probe.py','vision_stage_clock.py'))
        if a.observer_aba:files.extend(here/name for name in ('vision_stage_gate_probe.py','vision_stage_gate_guest.py','vision_observer_aba.py','vision_display_diagnostic.py'))
        launcher=Path('/Volumes/SDV-Dev/sdv/build/vision-services/stage-profile-launcher-01/stage-launcher')
        receipt=json.loads(launcher.with_name('result.json').read_bytes())
        h.require(receipt['outcome']=='PASS_TARGETED_PROFILE_LAUNCHER' and receipt['builderStopped'] and h.digest(launcher)==receipt['sha256'],'REVIEW_STAGE_LAUNCHER_NOT_QUALIFIED')
        files.append(launcher)
    if a.native_display:files.append(here/'vision_visible_drive.py')
    context=dict(main=c['main'],host=json.loads((Path(c['records'])/('vision-services-host-16' if a.stage_profile or a.stability_soak and a.stability_attempt==9 or a.display_diagnostic and a.case_number==5 else 'vision-services-host-15' if a.stability_soak and a.stability_attempt==8 else 'vision-services-host-14' if a.display_diagnostic and a.case_number>=3 else 'vision-services-host-13' if a.display_diagnostic and a.case_number==2 or a.stability_soak and a.stability_attempt>=7 else 'vision-services-host-12' if a.display_diagnostic or a.stability_soak and a.stability_attempt>=4 else 'vision-services-host-11' if a.stability_soak else 'vision-services-host-10' if a.native_display else 'vision-services-host-06')/'result.json').read_bytes()),
        files={f.name:h.digest(f) for f in files})
    if a.native_display:
        receipt=Path(c['records'])/'vision-native-display-camera-update-01/result.json';camera=json.loads(receipt.read_bytes())
        h.require(camera['outcome']=='PASS_SAME_VISION_NATIVE_CAMERA_013_UPDATE' and camera['dataPreserved']
            and all(camera['cleanup'].values()),'REVIEW_NATIVE_CAMERA_DELIVERY_REQUIRED')
        context.update(nativeDisplayPacket=True,cameraDeliveryReceiptSha256=h.digest(receipt),pageRecoveryProof=a.case_number>=3 or a.stability_soak or a.display_diagnostic)
    if a.stability_soak:context['stabilitySoakSeconds']=10800
    if a.display_diagnostic:context.update(displayDiagnostic=True,displayDiagnosticCase=a.case_number)
    if a.stage_profile or a.observer_aba:context.update(stageProfile=True)
    if a.observer_aba:
        context.update(observerAba=True,pageRecoveryProof=True,recordingPhases=['OFF','ON_60_SECONDS','OFF_60_SECONDS'],waitLimitSeconds=2100,productFixAuthorized=False,comparisonOriginalUiRoutines=original_ui_pins)
        context['host']=json.loads((Path(c['records'])/'vision-services-host-16/result.json').read_bytes())
    if a.collector_aba:
        context.update(collectorAba=True,pageRecoveryProof=True,waitLimitSeconds=2100,phaseSeconds=60,productFixAuthorized=False,
            wrappersAuthorized=False,clockAuthorized=False,apiAbsoluteCadenceSeconds=5,comparisonOriginalUiRoutines=original_ui_pins)
        context['host']=json.loads((Path(c['records'])/'vision-services-host-16/result.json').read_bytes())
    if a.stage_profile and a.stage_attempt==4:context.update(stageUiProbes=True,stageUiProbeOffsetsSeconds=[0,900,1800],comparisonBaseline='vision-stage-latency-03',comparisonOriginalUiRoutines=original_ui_pins)
    h.atomic(records/'context.json',context);h.remote(c['transport'],'umask 077\nmkdir '+shlex.quote(str(remote)),timeout=15)
    options=h.ssh_args(c['transport'])[1:-1];options.remove('-T');i=options.index('-b');options[i:i+2]=['-o','BindAddress='+options[i+1]]
    h.run(['/usr/bin/scp',*options,*map(str,files),str(records/'context.json'),c['transport']['user']+'@'+c['transport']['host']+':'+str(remote)+'/'],timeout=30)
    if a.stability_soak or a.display_diagnostic or a.stage_profile or a.observer_aba or a.collector_aba:
        # The M4 owns the entire scenario and output. A disconnected observer
        # cannot break the run's stdout or remove its cleanup owner.
        h.atomic(records/'worker-launch-intent.json',dict(action='launch-owned-m4-worker-once',attemptOnce=True,requiredSoakSeconds=context.get('stabilitySoakSeconds',0)))
        code='''from pathlib import Path
import json,subprocess,os
p=Path(REMOTE)
with (p/'worker-progress.jsonl').open('x') as log,(p/'worker-error.log').open('x') as error:
 os.chmod(p/'worker-progress.jsonl',0o600);os.chmod(p/'worker-error.log',0o600)
 worker=subprocess.Popen([PY,'-I','-B',str(p/'vision_services_review.py'),'--worker',str(p/'context.json')],stdin=subprocess.DEVNULL,stdout=log,stderr=error,start_new_session=True,close_fds=True)
 value=dict(pid=worker.pid,scenario=p.name,requiredSoakSeconds=SECONDS)
 with (p/'worker-owner.json').open('x') as target:json.dump(value,target)
print(json.dumps(value))
'''.replace('REMOTE',repr(str(remote))).replace('PY',repr(py)).replace('SECONDS',str(context.get('stabilitySoakSeconds',0)))
        owner=json.loads(h.remote(c['transport'],shlex.join([py,'-I','-B','-c',code]),timeout=15));h.atomic(records/'worker-owner.json',owner)
        last=None
        poll='''from pathlib import Path
import json
p=Path(REMOTE);out={}
if (p/'result.json').is_file():out['result']=json.loads((p/'result.json').read_bytes())
f=p/'worker-progress.jsonl'
if f.is_file():
 with f.open('rb') as stream:
  stream.seek(max(0,f.stat().st_size-8192));rows=stream.read(8192).decode(errors='replace').splitlines()
 if rows:
  try:out['progress']=json.loads(rows[-1])
  except ValueError:pass
print(json.dumps(out))
'''.replace('REMOTE',repr(str(remote)))
        with (records/'progress.jsonl').open('x') as log:
            while True:
                snapshot=json.loads(h.remote(c['transport'],shlex.join([py,'-I','-B','-c',poll]),timeout=15))
                progress=snapshot.get('progress')
                if progress is not None and progress!=last:
                    log.write(json.dumps(progress)+'\n');log.flush();print(json.dumps(progress),flush=True);last=progress
                if 'result' in snapshot:
                    result=snapshot['result'];h.atomic(records/'result.json',result)
                    return 0 if result['outcome'] in ('PASS_RETAINED_VISION_API_UI_STABILITY','DIAGNOSTIC_SESSION_ENDED','STAGE_PROFILE_SESSION_ENDED','OBSERVER_ABA_SESSION_ENDED','COLLECTOR_ABA_SESSION_ENDED') and all(result['cleanup'].values()) else 1
                time.sleep(15)
    proc=subprocess.Popen(h.ssh_args(c['transport'])+[shlex.join([py,'-I','-B',str(remote/Path(__file__).name),'--worker',str(remote/'context.json')])],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
    with (records/'progress.jsonl').open('x') as log:
        for line in proc.stdout:h.require(log.tell()<1048576,'REVIEW_PROGRESS_LIMIT');log.write(line);log.flush();print(line.strip(),flush=True)
    code=proc.wait(timeout=20)
    result=json.loads(h.remote(c['transport'],shlex.join([py,'-I','-B','-c','from pathlib import Path;print(Path('+repr(str(remote/'result.json'))+').read_text())']),timeout=20))
    h.atomic(records/'result.json',result);return code


if __name__=='__main__':raise SystemExit(main())
