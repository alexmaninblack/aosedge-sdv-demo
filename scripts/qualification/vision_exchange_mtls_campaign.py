#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Build one isolated executor, then run one bounded, non-VM M4 campaign."""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tarfile

import remote_harness as h
from vision_vm_campaign import configuration

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
GATEWAY=ROOT.parent/'vision-camera-gateway'
PLATFORM=ROOT.parent/'vision-camera-platform'
ARCHIVES=Path('/Volumes/SDV-Dev/sdv/build/vision-services/gateway-unit')
BOOST=Path('/Volumes/SDV-Dev/sdv/inputs/build-inputs/988daa40871bf8e2defc602c750fc2a899251c5a2daa229e3cbe39cdcec43b83/gateway-sdk/carla/include')
OPENSSL=Path('/opt/homebrew/opt/openssl@3')
NAME='vision-exchange-mtls-01'
LANES_NAME='vision-exchange-mtls-lanes-01'
GATEWAY_REV='998939f4d7d9ac1c4f6adc58d3be9857785ee7b5'
PLATFORM_REV='b4aaac446ff420a56c6111d23fb95719e20c804d'
REMOTE=HERE/'vision_exchange_mtls_remote.py'


def sha(data):return hashlib.sha256(data).hexdigest()


def git(path,*args):return subprocess.check_output(['/usr/bin/git',*args],cwd=path,text=True,timeout=10).rstrip('\n')


def payload(executable,lanes=False):
    files={'executor':executable,'worker.py':HERE/('vision_exchange_mtls_lanes_worker.py' if lanes else 'vision_exchange_mtls_worker.py')}
    for directory in ('camera-access/src/aos_camera_access','camera-access/src/aos_vision_exchange','camera-access/shared/vision_common'):
        files.update((str(p.relative_to(PLATFORM)),p) for p in (PLATFORM/directory).glob('*.py'))
    for name in ('test_vision_exchange.py','test_vision_exchange_server.py'):files['tests/'+name]=PLATFORM/'tests'/name
    if lanes:
        for name in ('vision_exchange_mtls_worker.py','vision_exchange_calibration_unit.py'):files['tests/'+name]=HERE/name
    data={k:p.read_bytes() for k,p in files.items()};pins={k:sha(raw) for k,raw in data.items()}
    data['manifest.json']=json.dumps(pins,sort_keys=True).encode()
    output=io.BytesIO()
    with tarfile.open(fileobj=output,mode='w:gz') as archive:
        for name,raw in data.items():
            member=tarfile.TarInfo(name);member.size=len(raw)
            archive.addfile(member,io.BytesIO(raw))
    return output.getvalue(),pins


def compile_only(scratch,lanes=False):
    out=scratch/'executor';source=HERE/'vision_exchange_mtls_fixture.cpp'
    inputs=[ARCHIVES/'libcarla-ego-runtime-viss.a',ARCHIVES/'libcarla-ego-runtime-core.a',
            OPENSSL/'lib/libssl.a',OPENSSL/'lib/libcrypto.a']
    old={p.name:sha(p.read_bytes()) for p in inputs}
    options=[];sources=[source];fixture={'driverSha256':sha(source.read_bytes())}
    if lanes:
        from vision_exchange_mtls_lanes_source import generate
        upstream=GATEWAY/'src/viss_server.cpp';original=upstream.read_bytes()
        h.require(original==subprocess.check_output(['/usr/bin/git','show',GATEWAY_REV+':src/viss_server.cpp'],cwd=GATEWAY,timeout=10),
                  'GATEWAY_SOURCE_PIN_CHANGED')
        generated=scratch/'viss_server_lanes.cpp';generated.write_bytes(generate(original.decode()).encode())
        options=['-DVISION_MTLS_LANES_FIXTURE=1','-I'+str(HERE)];sources.append(generated)
        fixture.update(gatewaySourceSha256=sha(original),testOnlyGatewaySourceSha256=sha(generated.read_bytes()),
                       testOnlyHooksSha256=sha((HERE/'vision_exchange_mtls_lanes_hooks.hpp').read_bytes()))
    command=['/usr/bin/c++','-std=c++20','-O1','-arch','arm64','-DBOOST_ERROR_CODE_HEADER_ONLY=1','-DBOOST_SYSTEM_NO_LIB=1',
             '-DCARLA_EGO_VISION_JPEG_APPLE=1','-I'+str(BOOST),'-I'+str(GATEWAY/'include'),'-I'+str(GATEWAY/'tests'),
             '-isystem',str(OPENSSL/'include'),*options,*(str(p) for p in sources),*(str(p) for p in inputs),
             '-framework','CoreFoundation','-framework','CoreGraphics','-framework','ImageIO','-o',str(out)]
    env=dict(os.environ,TMPDIR=str(scratch),CLANG_MODULE_CACHE_PATH=str(scratch/'clang-cache'))
    subprocess.run(command,env=env,cwd=scratch,check=True,timeout=90)
    h.require('Mach-O 64-bit executable arm64' in subprocess.check_output(['/usr/bin/file','-b',str(out)],text=True),'EXECUTOR_ARCH_INVALID')
    deps=subprocess.check_output(['/usr/bin/otool','-L',str(out)],text=True).splitlines()[1:]
    h.require(all(line.strip().startswith(('/usr/lib/','/System/Library/')) for line in deps),'EXECUTOR_NON_SYSTEM_DYNAMIC_DEPENDENCY')
    h.require(old=={p.name:sha(p.read_bytes()) for p in inputs},'INPUT_ARCHIVES_CHANGED')
    if lanes:h.require(original==upstream.read_bytes(),'GATEWAY_SOURCE_CHANGED')
    return out,old,fixture


def main():
    ap=argparse.ArgumentParser();ap.add_argument('--config',type=Path,required=True);ap.add_argument('--method-slots',action='store_true');args=ap.parse_args()
    name=LANES_NAME if args.method_slots else NAME
    c=configuration(args.config);records=Path(c['records'])/name;remote=Path(c['remoteRoot'])/name
    py=c['main']['packageRoot']+'/demo-artifacts/aosedge-sdv-demo/host-runtime/python/bin/python3.12'
    state=json.loads((records.parent/'vision-stability-work-state-20261103.json').read_bytes())
    h.require(state['activeScenarioKind'].startswith('COMPLETED_') and state['temporaryHeartbeatRemoved'],'OTHER_MONITOR_OR_SCENARIO_ACTIVE')
    h.require(not records.exists() and not records.is_symlink(),'LOCAL_CASE_ALREADY_EXISTS')
    h.require(git(GATEWAY,'rev-parse','HEAD')==GATEWAY_REV and not git(GATEWAY,'status','--porcelain'),'GATEWAY_PIN_CHANGED')
    h.require(git(PLATFORM,'rev-parse','HEAD')==PLATFORM_REV and set(git(PLATFORM,'status','--porcelain').splitlines())=={
        ' M camera-access/src/aos_vision_exchange/core.py',' M camera-access/src/aos_vision_exchange/daemon.py','?? tests/test_vision_exchange_server.py'},'PLATFORM_SCOPE_CHANGED')
    sys.path.insert(0,str(ROOT/'apps/demo-orchestrator/src'))
    from aosedge_demo_orchestrator.vision_bootstrap import RETAINED_INSTANCE_NAMES
    bootstrap=[py,'-I','-B','-c',REMOTE.read_text()]
    remote_scope=[str(remote),json.dumps(RETAINED_INSTANCE_NAMES)]
    preflight=json.loads(h.remote(c['transport'],shlex.join([*bootstrap,'preflight',*remote_scope]),timeout=25))
    h.require(preflight=={'ready':True},'REMOTE_PREFLIGHT_FAILED')
    sys.path.insert(0,str(ROOT/'scripts/distribution'));from build_scratch import directory
    with directory(ROOT) as scratch:
        out,libs,fixture=compile_only(scratch,args.method_slots);archive,pins=payload(out,args.method_slots)
        records.mkdir(mode=0o700)
        h.atomic(records/'intent.json',dict(scenario=name,onlyExecutorBuilt=True,archiveSha256=sha(archive),
            gatewaySourceReference=GATEWAY_REV,gatewayArchiveRevisionNotAttested=True,existingArchiveSha256=libs,
            testFixture=fixture,methodSlots=args.method_slots,testOnlyFirstPostAckHoldMs=120 if args.method_slots else None,
            stagedFileSha256=pins,delayMs=300,realMtlsLoopback=True,syntheticCaptures=True,syntheticLocalPeer=True,
            exclusions=['Vision VM start','product build/deployment','soak','retained instance mutation']))
        launch=shlex.join([*bootstrap,'run',*remote_scope,sha(archive)])
        try:
            run=subprocess.run(h.ssh_args(c['transport'])+[launch],input=archive,capture_output=True,timeout=90)
            h.require(run.returncode==0 and len(run.stdout)<8192,'REMOTE_RESULT_UNCERTAIN')
            result=json.loads(run.stdout)
        except (h.Error,ValueError,subprocess.TimeoutExpired,OSError):
            # Reconcile by read only; never resend the archive/launch.
            result=json.loads(h.remote(c['transport'],shlex.join([*bootstrap,'status',*remote_scope]),timeout=20))
        h.atomic(records/'result.json',result)
        if args.method_slots and result.get('executorSha256')==pins['executor']:
            checked=json.loads(h.remote(c['transport'],shlex.join([*bootstrap,'verify',*remote_scope,sha(archive)]),timeout=25))
            h.atomic(records/'independent-check.json',checked)
            h.require(checked==dict(exactOwnerExited=True,retainedVisionStopped=True,archiveMatches=True,
                                    resultSha256=sha((json.dumps(result,sort_keys=True)+'\n').encode())), 'INDEPENDENT_FIXTURE_CHECK_FAILED')
        print(json.dumps(result,sort_keys=True),flush=True)
    expected='PASS_ISOLATED_MTLS_GATEWAY_METHOD_SLOTS' if args.method_slots else 'PASS_ISOLATED_MTLS_POST_BOUNDARY'
    return 0 if result.get('outcome')==expected else 1


if __name__=='__main__':raise SystemExit(main())
