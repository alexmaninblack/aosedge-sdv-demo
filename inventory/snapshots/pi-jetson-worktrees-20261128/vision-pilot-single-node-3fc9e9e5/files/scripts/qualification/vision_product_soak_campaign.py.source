# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""One pinned product-artifact soak or short signal drive on M4."""
import argparse
import ast
import hashlib
import json
from pathlib import Path
import subprocess
import sys

import remote_harness as h
from vision_vm_campaign import configuration
from vision_exchange_live_campaign import remote_py, HOST

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
CASE='vision-native-stability-soak-10'
SIGNAL_SOAK_CASE='vision-native-stability-soak-11'
BOUND_SIGNAL_SOAK_CASE='vision-native-stability-soak-12'
SNAPSHOT_SOAK_CASE='vision-native-stability-soak-13'
PRE_TIMER_SOAK_CASES=(BOUND_SIGNAL_SOAK_CASE,SNAPSHOT_SOAK_CASE)
CONTROLLED_SOAK_CASES=(SIGNAL_SOAK_CASE,*PRE_TIMER_SOAK_CASES)
KIND='RETAINED_VISION_PRODUCT_SOAK'
SHORT_CASE='vision-native-signal-drive-01'
SHORT_KIND='RETAINED_VISION_SHORT_SIGNAL_DRIVE'
RED_CASE='vision-native-red-start-drive-01'
RED_KIND='RETAINED_VISION_RED_START_DRIVE'
CONTROLLED_CASE='vision-native-controlled-signal-drive-01'
CONTROLLED_CASE_02='vision-native-controlled-signal-drive-02'
CONTROLLED_KIND='RETAINED_VISION_CONTROLLED_SIGNAL_DRIVE'
STATE='vision-stability-work-state-20261103.json'
ARTIFACTS=Path('/Volumes/SDV-Dev/sdv/build/vision-services/gateway-camera-source-01')
LAUNCHER=Path('/Volumes/SDV-Dev/sdv/build/vision-services/stage-profile-launcher-01/stage-launcher')

STATUS='''from pathlib import Path
import json,subprocess,shlex,sys,time
p=Path(sys.argv[1]);out={}
assert p.parent==Path.home()/'SDV-Qualification/vision-vm-m4' and p.name=='vision-native-stability-soak-10'
for name in ('worker-owner.json','result.json','vm-start-result.json','stability-soak/progress.json','stability-soak/result.json',
             'stability-soak/display-transport-finding.json','display-transport-finding.json',
             'pre-soak-drive/controlled-signal-snapshot.json','pre-soak-drive/controlled-signal-binding.json',
             'pre-soak-drive/summary.json'):
 f=p/name
 if f.is_file() and not f.is_symlink() and f.stat().st_size<32768:out[name]=json.loads(f.read_bytes())
if 'worker-owner.json' in out:
 pid=out['worker-owner.json']['pid'];q=subprocess.run(['/bin/ps','-p',str(pid),'-o','command='],capture_output=True,text=True,timeout=5)
 try:args=shlex.split(q.stdout.strip().split(' -c ',1)[0])
 except ValueError:args=[]
 out['workerAlive']=q.returncode==0 and str(p/'vision_services_review.py') in args and '--worker' in args
progress=p/'stability-soak/progress.json'
if progress.is_file():out['progressAgeSeconds']=round(time.time()-progress.stat().st_mtime,1)
f=p/'worker-progress.jsonl'
if f.is_file() and not f.is_symlink() and f.stat().st_size<262144:
 for line in reversed(f.read_text().splitlines()):
  try:row=json.loads(line)
  except ValueError:continue
  name=row.get('stage');state=row.get('state')
  if isinstance(name,str) and len(name)<100 and name.replace('-','').isalnum() and state in ('STARTED','COMPLETE'):
   out['stage']=dict(name=name,state=state);break
print(json.dumps(out))'''


def snapshot_prefix():
    return (HERE/'vision_exchange_mtls_remote.py').read_text().split('if __name__==',1)[0]


def retained_names():
    sys.path.insert(0,str(ROOT/'apps/demo-orchestrator/src'))
    from aosedge_demo_orchestrator.vision_bootstrap import RETAINED_INSTANCE_NAMES
    return json.dumps(RETAINED_INSTANCE_NAMES)


def scenario(short_drive=False,red_start=False,controlled=False,controlled_attempt=1,soak_attempt=10):
    h.require(controlled_attempt == 1 or controlled and controlled_attempt == 2,'CONTROLLED_DRIVE_CASE_INVALID')
    h.require(soak_attempt == 10 or soak_attempt in (11,12,13) and not (short_drive or red_start or controlled),
              'PRODUCT_SOAK_CASE_INVALID')
    controlled_case=CONTROLLED_CASE_02 if controlled_attempt==2 else CONTROLLED_CASE
    soak_case={10:CASE,11:SIGNAL_SOAK_CASE,12:BOUND_SIGNAL_SOAK_CASE,13:SNAPSHOT_SOAK_CASE}[soak_attempt]
    return ((controlled_case,CONTROLLED_KIND) if controlled else (RED_CASE,RED_KIND) if red_start
            else (SHORT_CASE,SHORT_KIND) if short_drive else (soak_case,KIND))


def controlled_signal_plan(parent):
    previous=parent/'carla-soak10-drive-replay-02'
    check=json.loads((previous/'independent-check.json').read_bytes())
    trace=previous/'samples.jsonl'
    h.require(all(check['independent'].values()) and trace.stat().st_size<1048576
              and h.digest(trace)==check['verifiedFiles']['samples.jsonl']['sha256'],'CONTROLLED_SIGNAL_REFERENCE_UNVERIFIED')
    rows=[json.loads(line) for line in trace.read_bytes().splitlines()]
    reds=[r for r in rows if r['phase']=='REPEAT' and r['aligned'] and r['mode']=='AUTOPILOT' and r['atLight']
          and r['light']=='Red' and r['brake']>=.95 and r['speedKmh']<=.5]
    h.require(len(reds)>=100 and len({r['lightId'] for r in reds})==1
              and {(r['road'],r['lane']) for r in reds}=={(2,-2)}
              and any(r['phase']=='PREPARE' and r['road']==675 and r['lane']==-2 for r in rows),
              'CONTROLLED_SIGNAL_REFERENCE_LANE_UNCONFIRMED')
    x,y,z,yaw=reds[0]['pose']
    return dict(road=2,lane=-2,approachRoad=675,x=x,y=y,z=z,yaw=yaw)


def prepare(c,records,remote,*,short_drive=False,red_start=False,controlled=False,controlled_attempt=1,soak_attempt=10):
    case,kind=scenario(short_drive,red_start,controlled,controlled_attempt,soak_attempt)
    red_start=red_start or controlled
    short_drive=short_drive or red_start
    h.require(records.name==remote.name==case,'PRODUCT_SOAK_CASE_MISMATCH')
    state_path=records.parent/STATE;state=json.loads(state_path.read_bytes())
    h.require(state['activeScenarioKind'].startswith('COMPLETED_') and state['temporaryHeartbeatRemoved'],'PRODUCT_SOAK_OTHER_SCENARIO_ACTIVE')
    h.require(not records.exists() and not records.is_symlink(),'PRODUCT_SOAK_CASE_EXISTS_NO_RELAUNCH')
    signal_soak=case in CONTROLLED_SOAK_CASES
    pre_timer=case in PRE_TIMER_SOAK_CASES
    previous_signal_case=(BOUND_SIGNAL_SOAK_CASE if case==SNAPSHOT_SOAK_CASE
                          else SIGNAL_SOAK_CASE if pre_timer else CONTROLLED_CASE_02)
    scene=controlled_signal_plan(records.parent) if controlled or signal_soak else None
    short=records.parent/'vision-exchange-live-product-01'
    before=json.loads((short/'result.json').read_bytes());verify=json.loads((short/'independent-check.json').read_bytes())
    h.require(before['outcome']=='LIVE_SHORT_MEASUREMENT_COMPLETE' and before['injectedDelayMs']==0
        and before['publicationOrder']['ordered'] and all(before['cleanup'].values()) and all(before['independentStop'].values())
        and verify['exactWorkerExited'] and verify['retainedVisionParked'],'PRODUCT_SOAK_SHORT_PROOF_REQUIRED')
    build=json.loads((ARTIFACTS/'result.json').read_bytes());short_ctx=json.loads((short/'context.json').read_bytes())
    h.require(build==json.loads((short/'temporary-build.json').read_bytes()) and not build['gateway']['diagnosticDelayOrHeaders']
        and build['builds']==['Gateway','Camera Access'],'PRODUCT_SOAK_ARTIFACT_RECEIPT_CHANGED')
    for name,digest in (('camera-access',build['cameraEntrySha256']),('carla-ego-runtime',build['gateway']['runtimeSha256'])):
        path=ARTIFACTS/name
        h.require(path.is_file() and not path.is_symlink() and h.digest(path)==digest==short_ctx['files'][name],'PRODUCT_SOAK_BYTES_NOT_SHORT_TESTED')
    host=json.loads((records.parent/'vision-services-host-16/result.json').read_bytes())
    h.require(host['manifestSha256']==HOST and host['signatureVerified'] and host['sameVmAndUnit'],'PRODUCT_SOAK_SIGNED_HOST_REQUIRED')
    pin=json.loads(LAUNCHER.with_name('result.json').read_bytes())
    h.require(pin['builderStopped'] and h.digest(LAUNCHER)==pin['sha256'],'PRODUCT_SOAK_LAUNCHER_CHANGED')
    preflight=snapshot_prefix()+'''
RETAINED=tuple(json.loads(sys.argv[1]));_,disk,_=snapshot()
p=Path(sys.argv[2]);assert p.parent==Path.home()/'SDV-Qualification/vision-vm-m4' and p.name=='vision-native-stability-soak-10'
assert not p.exists() and not p.is_symlink()
assert platform.machine()=='arm64' and subprocess.check_output(['/usr/sbin/sysctl','-n','hw.model'],text=True).strip()=='Mac16,8'
print(json.dumps(dict(parked=True,noRemoteAttempt=True,diskIdentity=list(disk[:2]))))'''
    ready=remote_py(c,preflight.replace(CASE,case),retained_names(),remote)
    h.require(ready['parked'] and ready['noRemoteAttempt'],'PRODUCT_SOAK_PREFLIGHT_NOT_READY')
    if signal_soak:
        prior=records.parent/CONTROLLED_CASE_02
        verdict=json.loads((prior/'final-verdict.json').read_bytes())
        pinned=json.loads((prior/'context.json').read_bytes())
        signal=json.loads((prior/'short-signal-drive/controlled-signal-restored.json').read_bytes())
        # An old receipt records the previous episode's actor number, not part
        # of the geometry. Pre-timer cases prove the checker in the same live
        # episode before its timer, rather than claiming the old checker's PASS.
        pinned_geometry={key:value for key,value in pinned['controlledSignal'].items() if key!='actorHint'}
        unchanged=('vision_visible_drive.py','vision_native_controls.py') if pre_timer else (
            'vision_soak_drive.py','vision_visible_drive.py','vision_native_controls.py')
        h.require(state['activeScenario']==previous_signal_case
                  and verdict['passed'] and all(verdict['independent'].values())
                  and signal['cycleResumed'] and signal['originalColorRestored']
                  and pinned['main']==c['main'] and pinned['host']==host and pinned_geometry==scene
                  and ready['diskIdentity']==json.loads((prior/'preflight.json').read_bytes())['diskIdentity']
                  and all(pinned['files'][name]==h.digest(HERE/name) for name in unchanged)
                  and pinned['files']['camera-access']==build['cameraEntrySha256']
                  and pinned['files']['carla-ego-runtime']==build['gateway']['runtimeSha256'],
                  'SIGNAL_SOAK_SHORT_DRIVE_PROOF_CHANGED')
        if pre_timer:
            failed=records.parent/previous_signal_case
            result=json.loads((failed/'result.json').read_bytes())
            phases=json.loads((failed/'phase-evidence.json').read_bytes())
            stopped=json.loads((failed/'independent-stop.json').read_bytes())
            h.require(result['outcome']=='NOT_COMPLETE' and result['code']=='CONTROLLED_SIGNAL_LANE_NOT_CONFIRMED'
                      and all(result['cleanup'].values()) and all(stopped.values())
                      and all(phases.get(key) is False for key in ('autopilotIntentPresent','redIntentPresent','greenIntentPresent'))
                      and pinned['files']['vision_soak_drive.py']!=h.digest(HERE/'vision_soak_drive.py'),
                      'SIGNAL_SOAK_PREVIOUS_BINDING_FAILURE_NOT_RECONCILED')
            if case==SNAPSHOT_SOAK_CASE:
                failed_context=json.loads((failed/'context.json').read_bytes())
                binding=json.loads((failed/'pre-soak-drive/controlled-signal-binding.json').read_bytes())
                h.require(phases.get('timerProgressPresent') is False and binding['trafficLightCount']==0
                          and binding['stopLineMatchCount']==0 and failed_context['soakControlledSignal']==scene
                          and failed_context['main']==c['main'] and failed_context['host']==host
                          and failed_context['files']['vision_soak_drive.py']!=h.digest(HERE/'vision_soak_drive.py')
                          and all(failed_context['files'][name]==pinned['files'][name] for name in
                                  ('camera-access','carla-ego-runtime'))
                          and ready['diskIdentity']==json.loads((failed/'preflight.json').read_bytes())['diskIdentity'],
                          'SIGNAL_SOAK_EMPTY_SNAPSHOT_FAILURE_NOT_RECONCILED')
    if controlled_attempt==2:
        prior=records.parent/'vision-vm-readiness-01'
        readiness=json.loads((prior/'result.json').read_bytes())
        stopped=json.loads((prior/'independent-stop.json').read_bytes())
        disk=json.loads((records.parent/CONTROLLED_CASE/'preflight.json').read_bytes())['diskIdentity']
        h.require(readiness['outcome']=='READY' and readiness['cleanup']['sameVmUnitDiskAndSource']
                  and stopped['workerExited'] and stopped['parkedSameDisk'] and ready['diskIdentity']==disk,
                  'CONTROLLED_DRIVE_PRIOR_READINESS_NOT_VERIFIED')
    sys.path.insert(0,str(ROOT/'scripts/distribution'));from build_scratch import directory
    with directory(ROOT) as scratch:
        probe=scratch/'probe.py'
        text=(HERE/'vision_product_soak_entry.py').read_text()+('\nif __name__=="__main__":raise SystemExit(main(%r))\n'%build['cameraEntrySha256'])
        ast.parse(text);probe.write_text(text)
        names=('vision_services_review.py','remote_harness.py','vision_presenter_page.py','vision_services_soak.py','vision_soak_drive.py','vision_native_controls.py',
            'vision_visible_drive.py','vision_product_soak_runtime.py','vision_exchange_live_worker.py','vision_exchange_live_probe.py',
            'vision_exchange_live_lanes_measure.py','vision_exchange_delay_age.py','vision_stage_guest.py','vision_collector_guest.py','vision_exchange_live_guest.py')
        files=[*(HERE/name for name in names),HERE.parent/'distribution/installation_inputs.py',LAUNCHER,probe,ARTIFACTS/'camera-access',ARTIFACTS/'carla-ego-runtime']
        context=dict(main=c['main'],host=host,nativeDisplayPacket=True,
            injectedDelayMs=0,stockModulePins=build['stockCameraMembers'],stockCameraEntrySha256=build['stockCameraEntrySha256'],
            files={f.name:h.digest(f) for f in files})
        if short_drive:context.update(productShortDrive=True,requireRedStart=red_start)
        else:context.update(pageRecoveryProof=True,stabilitySoakSeconds=10800,productSoak=True)
        if scene:context['soakControlledSignal' if signal_soak else 'controlledSignal']=scene
        if pre_timer:context['controlledSignalBeforeTimer']=True
        records.mkdir(mode=0o700);h.atomic(records/'context.json',context);h.atomic(records/'preflight.json',ready)
        h.remote(c['transport'],'umask 077\nmkdir '+__import__('shlex').quote(str(remote))+'\n',timeout=20)
        options=h.ssh_args(c['transport'])[1:-1];options.remove('-T');i=options.index('-b');options[i:i+2]=['-o','BindAddress='+options[i+1]]
        h.run(['/usr/bin/scp',*options,*map(str,files),str(records/'context.json'),c['transport']['user']+'@'+c['transport']['host']+':'+str(remote)+'/'],timeout=40)
        h.atomic(records/'worker-launch-intent.json',dict(attemptOnce=True,requiredSoakSeconds=0 if short_drive else 10800,artifactReuse=True,injectedDelayMs=0,
            runtimeSha256=build['gateway']['runtimeSha256'],cameraSha256=build['cameraEntrySha256'],noBuild=True,noPublish=True,sameRetainedVm=True))
        active=dict(state,previousActiveScenario=state['activeScenario'],activeScenario=case,activeScenarioKind=kind)
        if not short_drive:active.update(temporaryHeartbeatRemoved=False,activeSoakRequiredSeconds=10800,activeSoakInjectedDelayMs=0)
        h.atomic(state_path,active)
        start='''from pathlib import Path
import hashlib,json,os,subprocess,sys
os.umask(0o077);p=Path(sys.argv[1]);c=json.loads((p/'context.json').read_bytes())
assert p.parent==Path.home()/'SDV-Qualification/vision-vm-m4' and p.name=='vision-native-stability-soak-10'
controlled_cases=('vision-native-controlled-signal-drive-01','vision-native-controlled-signal-drive-02')
short_cases=('vision-native-signal-drive-01','vision-native-red-start-drive-01',*controlled_cases)
pre_timer_cases=('vision-native-stability-soak-12','vision-native-stability-soak-13')
signal_soak_cases=('vision-native-stability-soak-11',*pre_timer_cases)
assert bool(c.get('controlledSignalBeforeTimer'))==(p.name in pre_timer_cases)
assert c['injectedDelayMs']==0 and (
 p.name in short_cases
 and c.get('productShortDrive') is True and c.get('requireRedStart') is (p.name!='vision-native-signal-drive-01')
 and bool(c.get('controlledSignal'))==(p.name in controlled_cases)
 and 'stabilitySoakSeconds' not in c and not c.get('productSoak') and not c.get('soakControlledSignal')
 or p.name not in short_cases
 and c.get('productSoak') is True and c.get('stabilitySoakSeconds')==10800 and not c.get('requireRedStart') and not c.get('controlledSignal')
 and bool(c.get('soakControlledSignal'))==(p.name in signal_soak_cases))
assert all(not (p/n).is_symlink() and hashlib.sha256((p/n).read_bytes()).hexdigest()==pin for n,pin in c['files'].items())
with (p/'launch-attempted.json').open('x') as f:json.dump({'launchAttemptedOnce':True},f)
with (p/'worker-progress.jsonl').open('x') as log:
 worker=subprocess.Popen([sys.executable,'-I','-B',str(p/'vision_services_review.py'),'--worker',str(p/'context.json')],
  stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.DEVNULL,start_new_session=True)
 value=dict(pid=worker.pid,scenario=p.name,requiredSoakSeconds=c.get('stabilitySoakSeconds',0))
 with (p/'worker-owner.json').open('x') as f:json.dump(value,f)
print(json.dumps(value))'''
        try:owner=remote_py(c,start.replace(CASE,case),remote)
        except (h.Error,ValueError,OSError):
            # Never send the launch again. Only the exact M4 owner can prove it.
            owner=remote_py(c,STATUS.replace(CASE,case),remote).get('worker-owner.json')
        h.require(owner and owner['scenario']==case,'PRODUCT_SOAK_LAUNCH_NOT_RECONCILED')
        h.atomic(records/'worker-owner.json',owner)
        print(json.dumps(owner,sort_keys=True),flush=True)


def collect(c,records,remote,view,*,short_drive=False,red_start=False,controlled=False,controlled_attempt=1,soak_attempt=10):
    case,kind=scenario(short_drive,red_start,controlled,controlled_attempt,soak_attempt)
    red_start=red_start or controlled
    short_drive=short_drive or red_start
    h.require(records.name==remote.name==case,'PRODUCT_SOAK_CASE_MISMATCH')
    h.require('result.json' in view and view.get('workerAlive') is False,'PRODUCT_SOAK_FINAL_OWNER_NOT_EXITED')
    names=['result.json','worker-owner.json','vm-start-result.json','guest-prepare.json','guest-audit.json','guest-restored.json','owned-stop.json',
        'page-recovery-proof.json','visible-drive-proof.json','native-display-proof.json','display-transport-finding.json',
        'stability-soak/progress.json','stability-soak/result.json','stability-soak/display-transport-finding.json',
        'stability-soak/owner-loss-intent.json','stability-soak/samples.jsonl']
    for i in range(13):
        names.extend(f'stability-soak/ui-{i:02d}/{n}' for n in ('native-display-proof.json','native-display-samples.json','native-page-proof.json'))
    names.extend(f'stability-soak/drive-{i:02d}/visible-drive-proof.json' for i in range(6))
    if short_drive:names.extend(('short-signal-drive/visible-motion-intent.json','short-signal-drive/visible-drive-proof.json'))
    if red_start:names.extend('short-signal-drive/'+name for name in ('red-position-intent.json','red-position-proof.json','red-start-armed.json'))
    if controlled:names.extend('short-signal-drive/'+name for name in ('controlled-signal-snapshot.json','controlled-signal-binding.json',
        'controlled-red-intent.json','controlled-red-confirmed.json','controlled-green-intent.json','controlled-signal-restored.json'))
    if case==SIGNAL_SOAK_CASE:
        names.extend('stability-soak/drive-00/'+name for name in ('controlled-signal-snapshot.json','controlled-signal-binding.json',
            'red-position-proof.json','red-start-armed.json',
            'controlled-red-confirmed.json','controlled-green-intent.json','controlled-signal-restored.json'))
    if case in PRE_TIMER_SOAK_CASES:
        names.extend('pre-soak-drive/'+name for name in ('summary.json','visible-drive-proof.json','controlled-signal-snapshot.json','controlled-signal-binding.json',
            'red-position-proof.json','red-start-armed.json','controlled-red-confirmed.json','controlled-green-intent.json',
            'controlled-signal-restored.json'))
    code=snapshot_prefix()+'''
RETAINED=tuple(json.loads(sys.argv[1]));p=Path(sys.argv[2]);out={};proof={}
assert p.parent==Path.home()/'SDV-Qualification/vision-vm-m4' and p.name=='vision-native-stability-soak-10'
try:
 _,disk,_=snapshot();proof.update(retainedVisionParked=True,sameDisk=list(disk[:2])==json.loads(sys.argv[3]))
except Exception:proof.update(retainedVisionParked=False,sameDisk=False)
owner=json.loads((p/'worker-owner.json').read_bytes());q=subprocess.run(['/bin/ps','-p',str(owner['pid']),'-o','pid='],capture_output=True,timeout=5)
proof['exactWorkerExited']=q.returncode==1 and not q.stdout
comm=subprocess.check_output(['/bin/ps','-axo','comm='],text=True,timeout=5).splitlines()
prefix=str(p.parent.parent/'.tmp')+'/vs'
proof['temporaryInputsAbsent']=not any(x.startswith(prefix) and x.endswith('/carla-ego-runtime') for x in comm) and not any((p/n).exists() for n in ('carla-ego-runtime','camera-access'))
for name in json.loads(sys.argv[4]):
 f=p/name
 if f.is_file() and not f.is_symlink() and f.stat().st_size<1048576:
  raw=f.read_bytes();out[name]=raw.decode() if name.endswith('.jsonl') else json.loads(raw)
print(json.dumps(dict(files=out,independent=proof)))'''
    base=json.loads((records/'preflight.json').read_bytes())
    result=remote_py(c,code.replace(CASE,case),retained_names(),remote,json.dumps(base['diskIdentity']),json.dumps(names))
    files=result['files'];h.require(files['result.json']==view['result.json'],'PRODUCT_SOAK_FINAL_RESULT_CHANGED')
    for name,value in files.items():
        target=records/name;target.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
        if name.endswith('.jsonl'):
            # Preserve only the numeric/state samples emitted by this scenario.
            if not target.exists():
                with target.open('x') as stream:stream.write(value)
        else:h.atomic(target,value)
    proof=result['independent'];h.atomic(records/'independent-stop.json',proof)
    final=files['result.json'];expected='PASS_RETAINED_VISION_SHORT_SIGNAL_DRIVE' if short_drive else 'PASS_RETAINED_VISION_API_UI_STABILITY'
    clean=all(final['cleanup'].values()) and all(proof.values());passed=final['outcome']==expected and clean
    if controlled and passed:
        drive=final['shortDrive'];restore=files['short-signal-drive/controlled-signal-restored.json']
        passed=drive['controlledGreenSent'] and drive['controlledRedFrames']>=3 and drive['redWaitSeconds']>=5 and (
            restore['originalColorRestored'] and restore['cycleResumed'])
    if case in CONTROLLED_SOAK_CASES and passed:
        soak=files.get('stability-soak/result.json') or {}
        passed=(soak==final.get('stability') and soak.get('actualSeconds',0)>=10800 and soak.get('controlledSignalDrivePassed') is True
                and soak.get('reviewOwnerLossDetected') is True and soak.get('oldResultsCleared') is True
                and soak.get('displayAutomaticRecoveryAttempts')==0 and soak.get('newNativeCrashes')==0)
        if case in PRE_TIMER_SOAK_CASES:
            binding=files.get('pre-soak-drive/controlled-signal-binding.json') or {}
            passed=passed and binding.get('stopLineMatchCount')==1 and soak.get('controlledSignalBeforeTimer') is True
        if case==SNAPSHOT_SOAK_CASE:
            snapshot=files.get('pre-soak-drive/controlled-signal-snapshot.json') or {}
            passed=passed and snapshot.get('ready') is True
    h.atomic(records/'final-verdict.json',dict(passed=passed,outcome=final['outcome'] if all(proof.values()) else 'NOT_COMPLETE',
        fullSecurityQualified=False,independent=proof))
    if (short_drive or case in CONTROLLED_SOAK_CASES) and clean:
        state_path=records.parent/STATE;state=json.loads(state_path.read_bytes())
        h.require(state['activeScenario']==case and state['activeScenarioKind']==kind,'SHORT_DRIVE_ACTIVE_STATE_CHANGED')
        summary=(dict(shortSignalDriveOutcome=final['outcome'],shortSignalDriveCode=final.get('code')) if short_drive
                 else dict(productSoakOutcome=final['outcome'],productSoakCode=final.get('code')))
        if state['activeScenarioKind']==kind:
            h.atomic(state_path,dict(state,activeScenarioKind='COMPLETED_'+kind+('_PASS' if passed else '_NOT_COMPLETE'),
                vmAndDataRetained=True,**summary))
    return passed


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--config',type=Path,required=True)
    variant=parser.add_mutually_exclusive_group();variant.add_argument('--short-drive',action='store_true');variant.add_argument('--red-start-drive',action='store_true');variant.add_argument('--controlled-signal-drive',action='store_true')
    parser.add_argument('--controlled-attempt',type=int,choices=(1,2),default=1,
                        help='select a distinct authorized controlled-signal scenario; never replays a case')
    parser.add_argument('--soak-attempt',type=int,choices=(10,11,12,13),default=10,
                        help='case 13 requires a current snapshot and the controlled drive before starting the full clock')
    mode=parser.add_mutually_exclusive_group(required=True);mode.add_argument('--launch',action='store_true');mode.add_argument('--status',action='store_true');mode.add_argument('--collect',action='store_true')
    args=parser.parse_args()
    variants=dict(short_drive=args.short_drive,red_start=args.red_start_drive,
                  controlled=args.controlled_signal_drive,controlled_attempt=args.controlled_attempt,soak_attempt=args.soak_attempt)
    c=configuration(args.config);case,_=scenario(**variants)
    records=Path(c['records'])/case;remote=Path(c['remoteRoot'])/case
    if args.launch:prepare(c,records,remote,**variants);return 0
    view=remote_py(c,STATUS.replace(CASE,case),remote)
    if records.is_dir():h.atomic(records/'last-status.json',view)
    if args.collect:view['verifiedPass']=collect(c,records,remote,view,**variants)
    print(json.dumps(view,sort_keys=True),flush=True)
    return 0 if not args.collect or view['verifiedPass'] else 1


if __name__=='__main__':raise SystemExit(main())
