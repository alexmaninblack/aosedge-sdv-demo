# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Three-hour retained-Vision API/native-UI stability, then owner-loss negative."""
import json
import math
from pathlib import Path
import os
import signal
import re
import subprocess
import stat
import time
from urllib.request import urlopen
import remote_harness as h


def owners(app,native,workspace):
    from aosedge_demo_orchestrator.environment import JOURNAL
    state=json.loads((native/JOURNAL).read_bytes());source=state['source'];driver=app.source_service.driver
    found={key:driver.live_process(source[key]) for key in ('runnerCommand','simulatorCommand')}
    found['drivingControl']=driver.vision_ui_process(source)
    found['presenter']=driver.live_process(workspace.configuration()['presenterCommand'])
    h.require(all(found.values()),'VISION_LIVE_OWNER_LOST')
    desktop=subprocess.check_output(['/usr/sbin/ioreg','-n','Root','-d1'],text=True,timeout=5)
    h.require(not re.search('CGSSessionScreenIsLocked[^\r\n]{0,16}Yes',desktop),'VISION_SOAK_DESKTOP_LOCKED')
    return found


def api():
    with urlopen('http://127.0.0.1:18080/api/presenter/snapshot',timeout=8) as response:return json.load(response)


class DisplayEvidenceCursor:
    """Stream the exact owned log; project closed transport metadata only."""
    def __init__(self,path):self.path=path;self.offset=0;self.pending=b'';self.identity=None
    def read(self):
        info=self.path.lstat()
        h.require(stat.S_ISREG(info.st_mode) and info.st_uid==os.getuid() and not self.path.is_symlink(),'VISION_DISPLAY_LOG_UNSAFE')
        identity=(info.st_dev,info.st_ino)
        h.require(self.identity in (None,identity) and self.offset<=info.st_size and info.st_size-self.offset<=4*1024**2,'VISION_DISPLAY_LOG_CHANGED_OR_OVERRUN')
        self.identity=identity;found=[]
        pattern=r'VISION_FEED_(?:RECOVERY attempt=[123]|FAILURE (?:REQUEST|WRITE_DEADLINE|PIPE_CLOSED|STOP_DURING_WRITE|IO|INTERNAL) errno=[0-9]{1,4}|CHILD_EXIT status=-?[0-9]{1,3} reason=[12]|READER_(?:EOF|LIMIT|FRAMING)|TRANSFER phase=(?:CHECK|WAIT|WRITE) sent=[0-9]{1,10} total=[0-9]{1,10} writes=[0-9]{1,10} waitUs=[0-9]{1,10} writeUs=[0-9]{1,10} elapsedUs=[0-9]{1,10}|READ bytes=[0-9]{1,10} chunks=[0-9]{1,10} waitUs=[0-9]{1,10} scanUs=[0-9]{1,10} elapsedUs=[0-9]{1,10})'
        with self.path.open('rb') as stream:
            opened=os.fstat(stream.fileno())
            h.require((opened.st_dev,opened.st_ino)==identity,'VISION_DISPLAY_LOG_REPLACED')
            stream.seek(self.offset)
            remaining=info.st_size-self.offset
            while remaining>0:
                data=stream.read(min(65536,remaining))
                if not data:break
                remaining-=len(data)
                rows=(self.pending+data).split(b'\n');self.pending=rows.pop()
                h.require(len(self.pending)<=65536,'VISION_DISPLAY_LOG_LINE_LIMIT')
                for row in rows:
                    h.require(len(row)<=65536,'VISION_DISPLAY_LOG_LINE_LIMIT')
                    try:value=json.loads(row)
                    except (ValueError,UnicodeError):continue
                    if isinstance(value,dict) and value.get('source')=='keyboard' and isinstance(value.get('message'),str) and re.fullmatch(pattern,value['message']):
                        found.append(dict(code=value['message']));found=found[-12:]
            self.offset=stream.tell()
        return found


def clean_display(cursor,root):
    events=cursor.read()
    if events:
        h.atomic(root/'display-transport-finding.json',dict(cleanStability=False,events=events,acceptanceClaimed=False))
        raise h.Error('VISION_UNEXPECTED_DISPLAY_RECOVERY' if any(v['code'].startswith('VISION_FEED_RECOVERY ') for v in events) else 'VISION_DISPLAY_TRANSPORT_FAILURE')


def drive_monitor(app,native,workspace,root,display_evidence,before,initial,*,last_available,strict):
    from vision_soak_drive import fresh_analysis
    crashes=Path.home()/'Library/Logs/DiagnosticReports'
    next_check=0
    def check(vision):
        nonlocal last_available,next_check
        now=time.monotonic()
        h.require(not (root/'stop.request').exists(),'VISION_SOAK_OPERATOR_STOPPED')
        h.require(now-last_available<60,'VISION_ANALYSIS_OUTAGE_DURING_SOAK')
        if vision is not None and vision.get('state')=='AVAILABLE':
            fresh=fresh_analysis(vision)
            if strict:h.require(fresh,'PRODUCT_SOAK_CAPTURE_AGE_INVALID')
            if fresh:last_available=now
        clean_display(display_evidence,root)
        if now>=next_check:
            h.require(owners(app,native,workspace)==initial,'VISION_OWNER_RESTART_DURING_SOAK')
            h.require(not ({p.name for p in crashes.glob('VisionDrivingControl-*.ips')}-before),'VISION_NEW_NATIVE_CRASH_REPORT')
            next_check=now+5
        return last_available
    return check


def controlled_drive_proof(app,native,case,check,plan,*,verify_binding=False):
    from vision_soak_drive import SCENE_SNAPSHOT_SECONDS,native_soak_drive
    proof=native_soak_drive(app,native,case,check,require_red_start=True,controlled_signal=plan)
    restore=json.loads((case/'controlled-signal-restored.json').read_bytes())
    h.require(proof['redStartArmed'] and proof['controlledGreenSent'] and proof['redWaitSeconds']>=5
              and proof['controlledRedFrames']>=3 and proof['redStops']>0
              and proof['redStops']==proof['confirmedGreens'] and proof['safeStopConfirmed']
              and proof['availableAnalysisSamples']>=10 and proof['movingSamples']>=10
              and restore['originalColorRestored'] and restore['cycleResumed'],
              'VISION_SOAK_CONTROLLED_SIGNAL_PROOF_INCOMPLETE')
    if verify_binding:
        snapshot=json.loads((case/'controlled-signal-snapshot.json').read_bytes())
        h.require(snapshot['ready'] is True and snapshot['observedWorldFrame']>=snapshot['controllerFrame']
                  and 0<=snapshot['waitMs']<=1000*SCENE_SNAPSHOT_SECONDS,
                  'VISION_SOAK_CONTROLLED_SIGNAL_SNAPSHOT_UNCONFIRMED')
        binding=json.loads((case/'controlled-signal-binding.json').read_bytes())
        red=json.loads((case/'controlled-red-confirmed.json').read_bytes())
        green=json.loads((case/'controlled-green-intent.json').read_bytes())
        actor=binding['selectedActor']
        h.require(binding['stopLineMatchCount']==1 and type(actor) is int and actor>0
                  and red['actor']==green['actor']==restore['actor']==actor,
                  'VISION_SOAK_CONTROLLED_SIGNAL_IDENTITY_UNCONFIRMED')
    return {key:proof[key] for key in ('redWaitSeconds','controlledRedFrames','confirmedGreens',
                                       'movingSamples','availableAnalysisSamples','safeStopConfirmed')}


def run(app,native,workspace,root,seconds,*,product_check=None,cursor=None,crash_before=None,
        first_controlled_signal=None,controlled_before_timer=False):
    from vision_presenter_page import prove as page_proof
    from vision_native_controls import prove as native_proof
    from vision_services_review import native_display_proof
    from vision_soak_drive import fresh_analysis,native_soak_drive
    h.require(seconds==10800,'VISION_SOAK_MUST_LAST_THREE_HOURS')
    h.require(first_controlled_signal is None or product_check is not None,'VISION_SOAK_CONTROLLED_DRIVE_PRODUCT_REQUIRED')
    h.require(not controlled_before_timer or first_controlled_signal is not None,'VISION_SOAK_PRE_TIMER_SIGNAL_REQUIRED')
    root=root/'stability-soak';root.mkdir(mode=0o700)
    from aosedge_demo_orchestrator.environment import JOURNAL
    source=json.loads((native/JOURNAL).read_bytes())['source']
    display_evidence=cursor if cursor is not None else DisplayEvidenceCursor(native/source['runDirectory']/'events.jsonl')
    clean_display(display_evidence,root)
    initial=owners(app,native,workspace)
    crashes=Path.home()/'Library/Logs/DiagnosticReports'
    before=crash_before if crash_before is not None else {p.name for p in crashes.glob('VisionDrivingControl-*.ips')}
    controlled_drive=None
    if controlled_before_timer:
        start=api()
        h.require(start.get('profile')=='vision' and start.get('source',{}).get('state')=='RUNNING'
                  and fresh_analysis(start.get('vision') or {}),'VISION_SOAK_PRE_TIMER_FRESH_ANALYSIS_REQUIRED')
        case=root.parent/'pre-soak-drive';case.mkdir(mode=0o700)
        check_drive=drive_monitor(app,native,workspace,root.parent,display_evidence,before,initial,
            last_available=time.monotonic(),strict=True)
        controlled_drive=controlled_drive_proof(app,native,case,check_drive,first_controlled_signal,verify_binding=True)
        check_drive(None);product_check();clean_display(display_evidence,root)
        h.require(owners(app,native,workspace)==initial,'VISION_OWNER_CHANGED_BEFORE_SOAK')
        h.atomic(case/'summary.json',controlled_drive)
    began=time.monotonic();deadline=began+seconds;next_ui=began
    next_drive=began if first_controlled_signal is not None and not controlled_before_timer else began+1800
    next_progress=began;last_available=began;minimum_rss=maximum_rss=None;api_samples=available=0;ui_rounds=drive_rounds=0
    ages=[];stale=0;next_product_check=began+300

    def progress():
        value=dict(state='SOAK_RUNNING',elapsedSeconds=round(time.monotonic()-began,1),requiredSeconds=seconds,
                   apiSamples=api_samples,availableSamples=available,uiRounds=ui_rounds,driveRounds=drive_rounds,
                   nativeMaxRssBytes=maximum_rss,ownerPidsUnchanged=True)
        if first_controlled_signal is not None:value['controlledSignalDrivePassed']=controlled_drive is not None
        h.atomic(root/'progress.json',value)
        return value

    with (root/'samples.jsonl').open('x') as log:
        while True:
            now=time.monotonic();elapsed=now-began
            h.require(not (root.parent/'stop.request').exists(),'VISION_SOAK_OPERATOR_STOPPED')
            h.require(owners(app,native,workspace)==initial,'VISION_OWNER_RESTART_DURING_SOAK')
            clean_display(display_evidence,root)
            view=api();h.require(view.get('profile')=='vision' and view.get('source',{}).get('state')=='RUNNING','VISION_API_SOURCE_NOT_RUNNING')
            vision=view.get('vision') or {};api_samples+=1
            if vision.get('state')=='AVAILABLE':available+=1;last_available=now
            if product_check is not None:
                age=vision.get('captureAgeMs')
                if vision.get('state')=='AVAILABLE':
                    h.require(type(age) in (int,float) and math.isfinite(age) and 0<=age<=1000,'PRODUCT_SOAK_CAPTURE_AGE_INVALID');ages.append(age)
                stale+=int(vision.get('reason')=='RESULT_STALE')
                if now>=next_product_check:
                    product_check();next_product_check=now+300
            h.require(now-last_available<60,'VISION_ANALYSIS_OUTAGE_DURING_SOAK')
            h.require(not ({p.name for p in crashes.glob('VisionDrivingControl-*.ips')}-before),'VISION_NEW_NATIVE_CRASH_REPORT')
            rss=int(subprocess.check_output(['/bin/ps','-p',str(initial['drivingControl']),'-o','rss='],text=True).strip())*1024
            minimum_rss=rss if minimum_rss is None else min(minimum_rss,rss);maximum_rss=rss if maximum_rss is None else max(maximum_rss,rss)
            h.require(rss<768*1024**2 and maximum_rss-minimum_rss<256*1024**2,'VISION_NATIVE_MEMORY_GROWTH')
            sample=dict(elapsedSeconds=round(elapsed,1),analysisState=vision.get('state'),sourceState=view['source']['state'],nativeRssBytes=rss)
            if product_check is not None:sample.update(captureAgeMs=age,resultStale=vision.get('reason')=='RESULT_STALE')
            h.require(log.tell()<1048576,'VISION_SOAK_EVIDENCE_LIMIT');log.write(json.dumps(sample)+'\n');log.flush()
            if first_controlled_signal is not None and api_samples==1:progress()
            if now>=next_ui:
                case=root/('ui-%02d'%ui_rounds);case.mkdir(mode=0o700)
                # Structure/navigation must also work while a truthful
                # UNAVAILABLE/WARMING result is being displayed. Keep model
                # availability/fresh-frame gates separate and unchanged.
                page_proof(workspace,case,expected_state=None);native_proof(initial['drivingControl'],case)
                h.require(native_display_proof(app,native,case)['nativeWindowIdentityVerified'],'VISION_SOAK_FRESH_NATIVE_IMAGE_NOT_CONFIRMED')
                ui_rounds+=1;next_ui=now+900
            if now>=next_drive and now<deadline:
                case=root/('drive-%02d'%drive_rounds);case.mkdir(mode=0o700)
                # The same availability clock stays live even during a red hold.
                check_drive=drive_monitor(app,native,workspace,root.parent,display_evidence,before,initial,
                    last_available=last_available,strict=product_check is not None)
                if first_controlled_signal is not None and controlled_drive is None:
                    controlled_drive=controlled_drive_proof(app,native,case,check_drive,first_controlled_signal)
                else:native_soak_drive(app,native,case,check_drive)
                last_available=check_drive(None)
                drive_rounds+=1;next_drive=now+1800
            update=progress()
            if now>=next_progress:print(json.dumps(update),flush=True);next_progress=now+60
            if time.monotonic()>=deadline:break
            time.sleep(min(5,max(0,deadline-time.monotonic())))
    duration=time.monotonic()-began
    h.require(duration>=seconds and api_samples>=1800 and available>=100 and ui_rounds>=12 and drive_rounds>=5,'VISION_SOAK_COVERAGE_INCOMPLETE')
    h.require(first_controlled_signal is None or controlled_drive is not None,'VISION_SOAK_CONTROLLED_SIGNAL_PROOF_INCOMPLETE')
    if product_check is not None:
        product_check();clean_display(display_evidence,root)
        h.require(not ({p.name for p in crashes.glob('VisionDrivingControl-*.ips')}-before),'VISION_NEW_NATIVE_CRASH_REPORT')
    # This follows the normal shared SIGTERM -> finish() -> Safe Stop/close
    # path. It is deliberately after, not inside, the uninterrupted soak.
    h.atomic(root/'owner-loss-intent.json',dict(action='normal-native-close',targetPid=initial['drivingControl'],attemptOnce=True))
    h.require(owners(app,native,workspace)==initial,'VISION_OWNER_CHANGED_BEFORE_NEGATIVE')
    os.kill(initial['drivingControl'],signal.SIGTERM)
    until=time.monotonic()+30
    while True:
        snapshot=api()
        if snapshot.get('source',{}).get('state')=='NOT_RUNNING' and snapshot.get('vision',{}).get('state')=='UNAVAILABLE':break
        h.require(time.monotonic()<until,'VISION_OWNER_LOSS_NOT_PROJECTED');time.sleep(.3)
    detected=False
    try:owners(app,native,workspace)
    except h.Error as error:detected=str(error)=='VISION_LIVE_OWNER_LOST'
    h.require(detected,'VISION_REVIEW_OWNER_LOSS_NOT_DETECTED')
    if product_check is not None:
        h.require(not ({p.name for p in crashes.glob('VisionDrivingControl-*.ips')}-before),'VISION_NEW_NATIVE_CRASH_REPORT')
    result=dict(outcome='PASS_RETAINED_VISION_THREE_HOUR_API_UI_SOAK_AND_OWNER_LOSS',actualSeconds=round(duration,2),requiredSeconds=seconds,
        apiSamples=api_samples,availableSamples=available,uiRounds=ui_rounds,driveRounds=drive_rounds,
        nativeMinRssBytes=minimum_rss,nativeMaxRssBytes=maximum_rss,ownerPidsUnchangedDuringSoak=True,newNativeCrashes=0,
        nativeLossProjectedAsNotRunning=True,oldResultsCleared=True,reviewOwnerLossDetected=True,automaticRestart=False,
        displayAutomaticRecoveryAttempts=0,cleanDisplayTransport=True,mainHealthChanged=False,fullSecurityQualified=False)
    if controlled_drive is not None:result.update(controlledSignalDrivePassed=True,controlledSignalDrive=controlled_drive,
                                                   controlledSignalBeforeTimer=controlled_before_timer)
    if product_check is not None:
        values=sorted(ages);result.update(artifactReuse=True,injectedDelayMs=0,staleApiSamples=stale,
            availableAgeMs=dict(p50=values[math.ceil(.5*len(values))-1],p95=values[math.ceil(.95*len(values))-1],max=values[-1]))
    h.atomic(root/'result.json',result);return result
