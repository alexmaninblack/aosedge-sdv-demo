#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Launch exactly one detached M4 owner; status never starts an attempt."""
import argparse
import ast
import hashlib
import json
from pathlib import Path
import shlex
import subprocess
import sys
import time

import remote_harness as h
from vision_vm_campaign import configuration

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
PLATFORM=ROOT.parent/'vision-camera-platform'
NAME='vision-exchange-live-short-01'
DELAY_NAME='vision-exchange-live-delay-01'
PROFILE_NAME='vision-exchange-live-frame-profile-01'
PROFILE_RECONCILED='vision-exchange-live-frame-profile-02'
LANES_NAME='vision-exchange-live-lanes-01'
PRODUCT_NAME='vision-exchange-live-product-01'
HOST='7f1c4a06d097653ea2872460961d75fa0f6221c01b71e00c096c7f399d50def0'
PLATFORM_PIN='b4aaac446ff420a56c6111d23fb95719e20c804d'
WORKER='vision_exchange_live_worker.py'
MODULES=('camera-access/src/aos_vision_exchange/core.py','camera-access/src/aos_vision_exchange/daemon.py')
STOCK_EXTRA=('camera-access/src/aos_vision_exchange/transport.py','camera-access/src/aos_vision_exchange/visualization.py',
             'camera-access/shared/vision_common/ipc.py','camera-access/shared/vision_common/protocol.py')
RESULT_FILES=('result.json','guest-prepare.json','guest-arm.json','host-age-samples.json','guest-summary.json',
              'guest-restored.json','display-transport-finding.json','delay-age.json','gateway-lanes.json','lane-comparison.json','publication-order.json')


def sha(raw):return hashlib.sha256(raw).hexdigest()


def old(path):
    return subprocess.check_output(['/usr/bin/git','show',PLATFORM_PIN+':'+path],cwd=PLATFORM,timeout=10)


def remote_py(c,code,*args):
    py=c['main']['packageRoot']+'/demo-artifacts/aosedge-sdv-demo/host-runtime/python/bin/python3.12'
    return json.loads(h.remote(c['transport'],shlex.join([py,'-I','-B','-c',code,*map(str,args)])+'\n',timeout=25))


POLL='''from pathlib import Path
import json,subprocess,sys,shlex
p=Path(sys.argv[1]);owner=p/'worker-owner.json';out={}
for name in ('progress.json','worker-owner.json','result.json'):
 if (p/name).is_file():out[name]=json.loads((p/name).read_bytes())
if owner.is_file():
 pid=out['worker-owner.json']['pid'];proc=subprocess.run(['/bin/ps','-p',str(pid),'-o','command='],capture_output=True,text=True,timeout=5)
 try:args=shlex.split(proc.stdout.strip().split(' -c ',1)[0])
 except ValueError:args=[]
 out['workerAlive']=proc.returncode==0 and str(p/'vision_exchange_live_worker.py') in args
print(json.dumps(out))
'''


def poll(c,records,remote,wait):
    deadline=time.monotonic()+1200;last=None;misses=0
    while True:
        try:view=remote_py(c,POLL,remote);misses=0
        except (h.Error,ValueError,OSError):
            misses+=1
            if not wait or misses>5 or time.monotonic()>=deadline:raise
            print(json.dumps(dict(outcome='READ_ONLY_RECONCILIATION_NO_RELAUNCH')),flush=True);time.sleep(3);continue
        if 'worker-owner.json' in view and not (records/'worker-owner.json').exists():h.atomic(records/'worker-owner.json',view['worker-owner.json'])
        progress=view.get('progress.json')
        if progress is not None and progress!=last:
            print(json.dumps(progress),flush=True);last=progress
        if 'result.json' in view:
            if view.get('workerAlive') and wait:time.sleep(2);continue
            code='''from pathlib import Path
import json,sys
p=Path(sys.argv[1]);names=json.loads(sys.argv[2]);out={}
for name in names:
 f=p/name
 if f.is_file():
  assert not f.is_symlink() and f.stat().st_size<100000
  out[name]=json.loads(f.read_bytes())
print(json.dumps(out))'''
            collected=remote_py(c,code,remote,json.dumps(RESULT_FILES));h.require(collected['result.json']==view['result.json'],'SHORT_RESULT_CHANGED')
            for name,value in collected.items():h.atomic(records/name,value)
            if not view.get('workerAlive'):h.atomic(records/'worker-exit.json',dict(exactWorkerExited=True))
            print(json.dumps(collected['result.json'],sort_keys=True),flush=True)
            return 0 if collected['result.json']['outcome']=='LIVE_SHORT_MEASUREMENT_COMPLETE' else 1
        if not wait or not view.get('workerAlive') or time.monotonic()>=deadline:
            print(json.dumps(dict(outcome='MEASUREMENT_NOT_RECONCILED',workerAlive=view.get('workerAlive'),noRelaunch=True)),flush=True)
            return 2
        time.sleep(10)


def main():
    p=argparse.ArgumentParser();p.add_argument('--config',type=Path,required=True);p.add_argument('--status',action='store_true')
    mode=p.add_mutually_exclusive_group();mode.add_argument('--gateway-delay-300',action='store_true');mode.add_argument('--profile-delayed-frame',action='store_true')
    mode.add_argument('--method-slots',action='store_true')
    mode.add_argument('--unforced-product',action='store_true')
    p.add_argument('--frame-profile-attempt',type=int,choices=(1,2),default=1);a=p.parse_args()
    h.require(a.frame_profile_attempt==1 or a.profile_delayed_frame,'PROFILE_ATTEMPT_SCOPE_INVALID')
    delay=a.gateway_delay_300 or a.profile_delayed_frame
    profile_case=PROFILE_RECONCILED if a.frame_profile_attempt==2 else PROFILE_NAME
    c=configuration(a.config);parent=Path(c['records']);case=PRODUCT_NAME if a.unforced_product else LANES_NAME if a.method_slots else profile_case if a.profile_delayed_frame else DELAY_NAME if delay else NAME
    records=parent/case;remote=Path(c['remoteRoot'])/case
    if a.status:return poll(c,records,remote,False)
    state=json.loads((parent/'vision-stability-work-state-20261103.json').read_bytes())
    h.require(state['activeScenarioKind'].startswith('COMPLETED_') and state['temporaryHeartbeatRemoved'],'OTHER_SCENARIO_ACTIVE')
    h.require(not records.exists() and not records.is_symlink(),'SHORT_ATTEMPT_EXISTS_NO_RELAUNCH')
    if a.profile_delayed_frame and a.frame_profile_attempt==2:
        first=parent/PROFILE_NAME;failed=json.loads((first/'result.json').read_bytes());s=failed['guest']['summary']
        h.require(failed['code']=='FRAME_PROFILE_NOT_FULLY_JOINED' and s['stimulus']['states']['RESULT']>=1
            and 'rawCommitted' in s['frameProfile']['relativeToRawMs'] and 'latestFramed' not in s['frameProfile']['relativeToRawMs']
            and all(failed['cleanup'].values()) and all(failed['independentStop'].values())
            and json.loads((first/'worker-exit.json').read_bytes())['exactWorkerExited']
            and h.digest(HERE/'vision_exchange_live_probe.py')!=json.loads((first/'context.json').read_bytes())['files']['vision_exchange_live_probe.py'],
            'PROFILE_FRAME_JOIN_FAILURE_NOT_RECONCILED')
    if delay:
        prior=parent/(DELAY_NAME if a.profile_delayed_frame else NAME);old_live=json.loads((prior/'result.json').read_bytes())
        h.require(old_live['outcome']=='LIVE_SHORT_MEASUREMENT_COMPLETE' and all(old_live['cleanup'].values())
            and all(old_live['independentStop'].values()) and json.loads((prior/'worker-exit.json').read_bytes())['exactWorkerExited'],
            'DELAY_PREVIOUS_LIVE_STOP_NOT_VERIFIED')
    if a.method_slots:
        prior=parent/PROFILE_RECONCILED;old_live=json.loads((prior/'result.json').read_bytes())
        h.require(old_live['outcome']=='LIVE_SHORT_MEASUREMENT_COMPLETE' and all(old_live['cleanup'].values())
            and all(old_live['independentStop'].values()) and json.loads((prior/'worker-exit.json').read_bytes())['exactWorkerExited'],
            'LANES_PREVIOUS_LIVE_STOP_NOT_VERIFIED')
        qualified=json.loads((parent/'vision-exchange-mtls-lanes-01/result.json').read_bytes())
        h.require(qualified['outcome']=='PASS_ISOLATED_MTLS_GATEWAY_METHOD_SLOTS' and all(qualified['cleanup'].values()),'LANES_MTLS_PROOF_REQUIRED')
        executable=Path('/Volumes/SDV-Dev/sdv/build/vision-services/gateway-lanes-live-01/carla-ego-runtime')
        build=json.loads((executable.parent/'result.json').read_bytes())
        h.require(executable.is_file() and not executable.is_symlink() and h.digest(executable)==build['runtimeSha256']
                  and build['onlyVissServerRecompiled'] and build['existingCarlaObjectsReused'],'LANES_TEMPORARY_BINARY_PIN')
    if a.unforced_product:
        prior=parent/LANES_NAME;old_live=json.loads((prior/'result.json').read_bytes());independent=json.loads((prior/'independent-check.json').read_bytes())
        h.require(old_live['outcome']=='LIVE_SHORT_MEASUREMENT_COMPLETE' and all(old_live['cleanup'].values())
            and all(old_live['independentStop'].values()) and independent['exactWorkerExited'] and independent['retainedVisionParked'],
            'PRODUCT_PREVIOUS_LIVE_STOP_NOT_VERIFIED')
        sys.path.insert(0,str(ROOT/'apps/demo-orchestrator/src'))
        from aosedge_demo_orchestrator.vision_bootstrap import RETAINED_INSTANCE_NAMES
        snapshot=(HERE/'vision_exchange_mtls_remote.py').read_text().split("if __name__==",1)[0]+'''
RETAINED=tuple(json.loads(sys.argv[1]));snapshot()
p=Path(sys.argv[2]);assert p.parent==Path.home()/'SDV-Qualification/vision-vm-m4' and p.name=='vision-exchange-live-product-01'
assert not p.exists() and not p.is_symlink()
print(json.dumps({'sameRetainedVmStopped':True,'noRemoteAttempt':True}))'''
        h.require(all(remote_py(c,snapshot,json.dumps(RETAINED_INSTANCE_NAMES),remote).values()),'PRODUCT_REMOTE_PREFLIGHT_FAILED')
    host=json.loads((parent/'vision-services-host-16/result.json').read_bytes())
    h.require(host['manifestSha256']==HOST and host['signatureVerified'] and host['sameVmAndUnit'] and host['exactScopesVerified'],'SHORT_SIGNED_RECEIPT_REQUIRED')
    mtls=parent/'vision-exchange-mtls-01';qualified=json.loads((mtls/'result.json').read_bytes())
    h.require(qualified['outcome']=='PASS_ISOLATED_MTLS_POST_BOUNDARY' and all(qualified['cleanup'].values()),'SHORT_MTLS_FIXTURE_REQUIRED')
    tested=json.loads((mtls/'intent.json').read_bytes())['stagedFileSha256']
    patched=[(PLATFORM/name).read_bytes() for name in MODULES];pins=list(map(sha,patched))
    if not a.unforced_product:
        h.require(pins==[tested[name] for name in MODULES] and all(sha((PLATFORM/name).read_bytes())==tested[name] for name in STOCK_EXTRA),'SHORT_PATCH_NOT_MTLS_TESTED')
    stock={'/'.join(Path(name).parts[-2:]):sha(old(name)) for name in (*MODULES,*STOCK_EXTRA)}
    launcher=Path('/Volumes/SDV-Dev/sdv/build/vision-services/stage-profile-launcher-01/stage-launcher')
    receipt=json.loads(launcher.with_name('result.json').read_bytes())
    h.require(receipt['builderStopped'] and h.digest(launcher)==receipt['sha256'],'SHORT_LAUNCHER_PIN_CHANGED')
    sys.path.insert(0,str(ROOT/'scripts/distribution'));from build_scratch import directory
    with directory(ROOT) as scratch:
        probe=scratch/'probe.py'
        raw=(HERE/'vision_exchange_live_probe.py').read_bytes()
        if a.unforced_product:
            from vision_exchange_live_product_build import build as build_product
            print(json.dumps(dict(stage='BUILD_ONLY_GATEWAY_AND_CAMERA_ACCESS',state='RUNNING')),flush=True)
            executable,camera_payload,build=build_product(scratch,parent)
            raw=(HERE/'vision_exchange_live_product_probe.py').read_bytes()
            raw+=('\nif __name__=="__main__":raise SystemExit(main(%r))\n'%build['cameraEntrySha256']).encode()
            stock=build['stockCameraMembers'];pins=[sha((PLATFORM/("camera-access/src/"+name)).read_bytes()) for name in build['changedCameraModules']]
        elif a.method_slots:
            from vision_exchange_live_lanes_guest import lane_source
            runtime_patches=[patched[0],lane_source(patched[1].decode(),'daemon').encode(),
                lane_source((PLATFORM/STOCK_EXTRA[0]).read_text(),'transport').encode()]
            pins=list(map(sha,runtime_patches))
            raw+=b'\n'+(HERE/'vision_exchange_live_lanes_guest.py').read_bytes()
            raw+=('\nif __name__=="__main__":raise SystemExit(lanes_main(%r,%r,%r,%r))\n'%(*runtime_patches,pins)).encode()
        else:raw+=('\nif __name__=="__main__":raise SystemExit(main(%r,%r,%r,%r,%r))\n'%(*patched,pins,delay,a.profile_delayed_frame)).encode()
        ast.parse(raw);probe.write_bytes(raw)
        names=(WORKER,'vision_exchange_live_probe.py','vision_exchange_live_guest.py','vision_stage_guest.py','vision_collector_guest.py','vision_services_soak.py','remote_harness.py')
        if delay:names+=('vision_exchange_delay_age.py',)
        if a.method_slots or a.unforced_product:names+=('vision_exchange_delay_age.py','vision_exchange_live_lanes_measure.py')
        files=[*(HERE/n for n in names),HERE.parent/'distribution/installation_inputs.py',launcher,probe]
        if a.method_slots:files.append(executable)
        if a.unforced_product:files.extend((executable,camera_payload))
        context=dict(packageRoot=c['main']['packageRoot'],baseManifest=c['main']['manifestSha256'],bundle=host['bundle'],hostManifest=HOST,
                     stockModulePins=stock,patchPins=pins,delay300=delay,profileFrame=a.profile_delayed_frame,
                     methodSlots=a.method_slots,unforcedProduct=a.unforced_product,files={f.name:h.digest(f) for f in files})
        if a.unforced_product:context['stockCameraEntrySha256']=build['stockCameraEntrySha256']
        records.mkdir(mode=0o700);h.atomic(records/'context.json',context)
        if a.method_slots or a.unforced_product:h.atomic(records/'temporary-build.json',build)
        remote_py(c,'''import json,os,sys
from pathlib import Path
os.umask(0o077);p=Path(sys.argv[1]);assert p.parent==Path.home()/'SDV-Qualification/vision-vm-m4' and p.parent.is_dir() and p.name in ('vision-exchange-live-short-01','vision-exchange-live-delay-01','vision-exchange-live-frame-profile-01','vision-exchange-live-frame-profile-02','vision-exchange-live-lanes-01','vision-exchange-live-product-01')
p.mkdir(mode=0o700);print(json.dumps({'stagedDirectory':True}))''',remote)
        options=h.ssh_args(c['transport'])[1:-1];options.remove('-T');i=options.index('-b');options[i:i+2]=['-o','BindAddress='+options[i+1]]
        h.run(['/usr/bin/scp',*options,*map(str,files),str(records/'context.json'),c['transport']['user']+'@'+c['transport']['host']+':'+str(remote)+'/'],timeout=30)
        h.atomic(records/'launch-intent.json',dict(attemptOnce=True,seconds=30 if a.unforced_product else 27 if a.method_slots else 60,sameRetainedVm=True,noBuild=not(a.method_slots or a.unforced_product),
            gatewayResponseHoldMs=300 if delay or a.method_slots else 0,profileExactFrame=a.profile_delayed_frame or a.method_slots,
            assessmentStatusRendezvousMaximumMs=600 if delay or a.method_slots else 0,noSoak=True,
            temporaryExecutableOutsidePackage=a.method_slots or a.unforced_product,oneSharedThenOneSplit=a.method_slots,
            builtCameraPayloadInRunOnly=a.unforced_product,observeAcceptedOrder=a.unforced_product))
        code='''import hashlib,json,os,subprocess,sys
from pathlib import Path
p=Path(sys.argv[1]);os.umask(0o077);c=json.loads((p/'context.json').read_bytes());assert not (p/'worker-owner.json').exists()
assert all(not (p/n).is_symlink() and hashlib.sha256((p/n).read_bytes()).hexdigest()==pin for n,pin in c['files'].items())
with (p/'launch-attempted.json').open('x') as f:json.dump({'launchAttemptedOnce':True},f)
worker=subprocess.Popen([sys.executable,'-I','-B',str(p/'vision_exchange_live_worker.py')],stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True)
with (p/'worker-owner.json').open('x') as f:json.dump({'pid':worker.pid,'scenario':p.name},f)
print(json.dumps({'pid':worker.pid,'scenario':p.name}))'''
        try:owner=remote_py(c,code,remote);h.atomic(records/'worker-owner.json',owner);print(json.dumps(owner),flush=True)
        except (h.Error,ValueError,OSError):print(json.dumps(dict(outcome='RECONCILING_LAUNCH_NO_RETRY')),flush=True)
    return poll(c,records,remote,True)


if __name__=='__main__':raise SystemExit(main())
