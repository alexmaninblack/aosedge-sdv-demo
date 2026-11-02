# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Actual cold native/Cloud agreement, not a prior-success flag."""
import hashlib
import json
from pathlib import Path
import shlex
import subprocess
import time


def check(native,item,c,tooling,guest_command):
    from aosedge_demo_orchestrator.status import load_configuration
    from aosedge_demo_orchestrator.environment import JOURNAL
    from aosedge_demo_orchestrator.cloud_runtime import launch
    from aosedge_demo_orchestrator.cloud_connection import cloud_binding,selected_domain
    def require(ok,code):
        if not ok:raise ValueError(code)
    proof=c['recoveredRoot'];path=Path(proof['path'])
    require(hashlib.sha256(path.read_bytes()).hexdigest()==proof['sha256'],'RECOVERED_ROOT_RECEIPT_CHANGED')
    receipt=json.loads(path.read_bytes());require(receipt['outcome']=='PASS_SAME_VISION_ROOT6_CATALOG_RECOVERY'
        and receipt['rootfsCloudConfirmed'] and all(receipt['cleanup'].values()),'RECOVERED_ROOT_RECEIPT_NOT_PASSED')
    state=json.loads((native/JOURNAL).read_bytes());config=load_configuration(native);sdk,environment=launch(native,config['cloudPython'],'unit_cloud.py')
    request=dict(action='status',servicesPacket=True,cloudDomain=selected_domain(state),oemOwner=cloud_binding(state)['ownerId'],
        oemCredential=str(config['cloudProfiles']['oem-delivery']['credential']),
        permanentDelivery=dict(authorized=True,recoveryFirst=True,rootfsVersion='6.1.1-vision-camera.6',cameraVersion='0.1.2',perceptionVersion='0.1.1',assessmentVersion='0.1.1'),
        componentType='aos-vision-vm-1.0.0-main-qemuarm64-rootfs',version='6.1.1-vision-camera.6',
        vehicles=dict(test={k:item[k] for k in ('unitId','systemUid','unitSetId','nodeId')}))
    request['vehicles']['test']['nodeHardwareId']=item['cloud']['identity']['nodeHardwareId']
    deadline=time.monotonic()+60
    while True:
        p=subprocess.run([sdk[0],'-I','-B',str(Path(c['records'])/'vision_permanent_component_cloud.py'),str(tooling)],input=json.dumps(request),
            capture_output=True,text=True,env=environment,timeout=90)
        require(p.returncode==0 and len(p.stdout)<262144,'RECOVERED_ROOT_CLOUD_READ_FAILED');cloud=json.loads(p.stdout)
        require(cloud.get('ok') is True,'RECOVERED_ROOT_CLOUD_READ_REJECTED')
        unit=cloud['data']['unit']
        if unit['online_status']=='Online' and any((r.get('installed_component') or {}).get('version')=='6.1.1-vision-camera.6'
            and not r.get('pending_component') for r in unit['components'] or []):break
        require(time.monotonic()<deadline,'RECOVERED_ROOT_CLOUD_COLD_BOOT_DISAGREEMENT');time.sleep(2)
    code='''import json,pathlib,sqlite3,hashlib,subprocess
p=pathlib.Path('/var/aos/workdirs/sm/runtimes/rootfs');native=json.loads((p/'installed_instance.json').read_bytes())
assert native['version']=='6.1.1-vision-camera.6' and native['manifestDigest']=='sha256:57cf756b0006640927d12508d146d6f8cfb72270b0bebbf03dded70cdf53ddd4'
assert not any((p/n).exists() for n in ('pending_instance.json','do_update','do_apply','updated','failed'))
with sqlite3.connect('file:/var/aos/workdirs/cm/cm.db?mode=ro',uri=True) as db:
 rows=db.execute('SELECT version,state FROM imagemanager WHERE itemID=?',('40ed2e6e-2aee-45f5-af80-3ab6928771ff',)).fetchall()
assert any(row[0]=='6.1.1-vision-camera.6' for row in rows)
assert pathlib.Path('/sys/fs/selinux/enforce').read_text().strip()=='1'
camera=pathlib.Path('/var/aos/workdirs/sm/runtimes/systemd-slot-camera-access')
assert json.loads((camera/'state/installed.json').read_bytes())['Version']=='0.1.2' and not (camera/'state/transaction.json').exists()
assert hashlib.sha256((camera/'active/bin/camera-access').read_bytes()).hexdigest()==CAMERA_SHA
assert subprocess.check_output(['findmnt','--noheadings','--output','UUID','--target',str(camera)],text=True).strip()==CAMERA_STORE
health=dict(v.split('=',1) for v in subprocess.check_output(['systemctl','show','aos-camera-access','-p','ActiveState','-p','Result','-p','NRestarts'],text=True).splitlines())
assert health==dict(ActiveState='active',Result='success',NRestarts='0')
print(json.dumps(dict(nativeCommitted=True,cmCatalogPresent=True,enforcing=True,noPendingUpdate=True,camera012Committed=True,cameraBytesMatch=True,sameCameraStore=True)))
'''
    code=code.replace('CAMERA_SHA',repr(c['recoveredCamera']['payloadSha256'])).replace('CAMERA_STORE',repr(c['recoveredCamera']['storeUuid']))
    p=subprocess.run(guest_command,input='python3 -c '+shlex.quote(code)+'\n',capture_output=True,text=True,timeout=20)
    require(p.returncode==0,'RECOVERED_ROOT_NATIVE_COLD_BOOT_DISAGREEMENT')
    return dict(outcome='PASS_COLD_NATIVE_CM_AND_CLOUD_ROOT6_AGREEMENT',native=json.loads(p.stdout),cloudInstalledVersion='6.1.1-vision-camera.6')
