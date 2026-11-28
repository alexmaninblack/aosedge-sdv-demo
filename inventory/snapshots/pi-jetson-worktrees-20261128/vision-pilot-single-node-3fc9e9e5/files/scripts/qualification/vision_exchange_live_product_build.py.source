# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Build only the reviewed Gateway and unsigned Camera Access payload."""
import hashlib
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import zipfile

import remote_harness as h
from vision_exchange_live_lanes_source import compile_runtime, GATEWAY, BUILD

PLATFORM=GATEWAY.parent/'vision-camera-platform'
CAMERA_BASE=BUILD.parent/'camera-native-display-01'
ARTIFACTS=BUILD.parent/'gateway-camera-source-01'
CHANGED={'aos_vision_exchange/'+name+'.py' for name in ('core','daemon','transport')}
SOURCE_PREFIX='camera-access/src/'


def sha(data):return hashlib.sha256(data).hexdigest()


def camera_members(raw):
    with tarfile.open(fileobj=io.BytesIO(raw),mode='r:*') as archive:
        names=archive.getnames()
        h.require(len(names)==3 and set(names)=={'bin/camera-access','component.json','config/camera.json'}
            and all(member.isfile() and 0<member.size<=131072 for member in archive.getmembers()),'PRODUCT_CAMERA_TAR_INVENTORY')
        return {name:archive.extractfile(name).read() for name in names}


def zip_members(raw):
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        names=archive.namelist()
        h.require(len(names)==len(set(names)) and 1<len(names)<=32 and all(name.endswith('.py') for name in names),'PRODUCT_CAMERA_ZIP_INVENTORY')
        return {name:archive.read(name) for name in names}


def build(scratch,records):
    h.require(not ARTIFACTS.exists() and not ARTIFACTS.is_symlink(),'PRODUCT_BUILD_ALREADY_EXISTS')
    prior=records/'vision-gateway-local-slots-01'
    tests=json.loads((prior/'result.json').read_bytes());pin=json.loads((prior/'intent.json').read_bytes())['sourceSha256']
    h.require(tests['outcome']=='PASS_GATEWAY_SLOTS_AND_PUBLICATION_ORDER' and tests['scratchRemoved']
        and all(h.digest(GATEWAY/name)==value for name,value in pin.items()),'PRODUCT_GATEWAY_UNTESTED_SOURCE')
    # An exact reviewed working-tree delta, not an ambient build or release.
    for tree,expected in ((GATEWAY,{' M src/viss_server.cpp',' M tests/vision_exchange_test.cpp',' M tests/viss_access_test.cpp','?? src/vision_request_slots.hpp'}),
                          (PLATFORM,{' M '+SOURCE_PREFIX+name for name in CHANGED}|{'?? tests/test_vision_exchange_server.py'})):
        result=subprocess.check_output(['/usr/bin/git','status','--porcelain'],cwd=tree,text=True,timeout=5)
        h.require(set(result.splitlines())==expected,'PRODUCT_WORKTREE_SCOPE_CHANGED')
    output=scratch/'camera-access-0.1.3-diagnostic.tar'
    for pattern in ('test_vision*.py','test_camera_access.py'):
        subprocess.run([sys.executable,'-B','-m','unittest','discover','-s','tests','-p',pattern],cwd=PLATFORM,check=True,timeout=45)
    subprocess.run([sys.executable,'-B',str(PLATFORM/'tools/build_camera_access_payload.py'),'--version','0.1.3','--output',str(output)],
        cwd=scratch,check=True,timeout=30)
    baseline=json.loads((CAMERA_BASE/'artifact.json').read_bytes());old=camera_members((CAMERA_BASE/'payload.tar').read_bytes());new=camera_members(output.read_bytes())
    original=old.pop('bin/camera-access');projected=new.pop('bin/camera-access')
    h.require(sha(original)==baseline['entrySha256'] and old==new and baseline['version']=='0.1.3','PRODUCT_CAMERA_BASELINE_CHANGED')
    before=zip_members(original);after=zip_members(projected)
    h.require(before.keys()==after.keys() and {name for name in before if before[name]!=after[name]}==CHANGED
        and all(after[name]==(PLATFORM/(SOURCE_PREFIX+name)).read_bytes() for name in CHANGED),'PRODUCT_CAMERA_DELTA_NOT_EXACT')
    runtime,gateway=compile_runtime(scratch,product=True)
    payload=scratch/'camera-access';payload.write_bytes(projected)
    receipt=dict(gateway=gateway,cameraPayloadSha256=h.digest(output),cameraEntrySha256=sha(projected),
        stockCameraEntrySha256=sha(original),changedCameraModules=sorted(CHANGED),
        stockCameraMembers={name:sha(raw) for name,raw in before.items()},
        cameraVersion='0.1.3',unsignedDiagnosticOnly=True,builds=['Gateway','Camera Access'])
    ARTIFACTS.mkdir(mode=0o700)
    for path in (runtime,output,payload):
        dest=ARTIFACTS/path.name;shutil.copyfile(path,dest);dest.chmod(0o500 if path==runtime else 0o400)
        h.require(h.digest(dest)==h.digest(path),'PRODUCT_ARTIFACT_COPY_MISMATCH')
    h.atomic(ARTIFACTS/'result.json',receipt)
    return runtime,payload,receipt
