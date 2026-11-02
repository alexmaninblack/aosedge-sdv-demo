#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""One non-retrying continuation: restored Rootfs gate, Camera proof, API/UI."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import time
sys.path.insert(0,str(Path(__file__).resolve().parent))
import remote_harness as h
from vision_vm_campaign import configuration


def main():
    p=argparse.ArgumentParser();p.add_argument('--config',type=Path,required=True);p.add_argument('--after-camera-reconciliation',action='store_true');p.add_argument('--after-source-reconnect',action='store_true');a=p.parse_args();c=configuration(a.config)
    base=Path(c['records']);root=base/'vision-catalog-recovery-08/result.json';records=base/('vision-recovered-full-run-03' if a.after_source_reconnect else 'vision-recovered-full-run-02' if a.after_camera_reconciliation else 'vision-recovered-full-run-01')
    h.require(not records.exists() and root.parent.is_dir(),'RECOVERED_CAMPAIGN_EXISTS_OR_ROOT_NOT_RUNNING');records.mkdir(mode=0o700)
    here=Path(__file__).parent;files=[here/n for n in ('vision_services_camera_update.py','vision_services_acceptance.py',
        'vision_services_live.py','vision_recovered_root_gate.py','vision_permanent_component_cloud.py','vision_services_visual.py','vision_services_browser.cjs')]
    pins={str(f):h.digest(f) for f in files};h.atomic(records/'inputs.json',dict(rootReceipt=str(root),sourcePins=pins,automaticRetry=False))
    start=time.monotonic();result=dict(outcome='NOT_COMPLETE',phases=[],cleanupOwnedByChildScenarios=True)
    try:
        deadline=time.monotonic()+600;next_progress=0
        while not root.is_file():
            h.require(time.monotonic()<deadline,'RECOVERED_ROOT_RECEIPT_TIMEOUT')
            if time.monotonic()>=next_progress:
                print(json.dumps(dict(stage='waiting-for-automatic-root6-commit',state='WAITING')),flush=True);next_progress=time.monotonic()+30
            time.sleep(1)
        proof=json.loads(root.read_bytes());h.require(proof['outcome']=='PASS_SAME_VISION_ROOT6_CATALOG_RECOVERY'
            and proof['rootfsCloudConfirmed'] and all(proof['cleanup'].values()),'RECOVERED_ROOT_NOT_PASSED')
        h.atomic(records/'root-gate.json',dict(sha256=h.digest(root),outcome=proof['outcome']))
        steps=[('camera-existing-012-proof','vision_services_camera_update.py',['--reuse-published']),
               ('fresh-full-api-and-headed-ui','vision_services_acceptance.py',['--post-recovery'])]
        if a.after_source_reconnect:
            camera=base/'vision-services-camera-recovery-03/result.json';proof=json.loads(camera.read_bytes())
            h.require(proof['outcome']=='PASS_SAME_VISION_NATIVE_CAMERA_012_UPDATE' and all(proof['cleanup'].values()),'SOURCE_RECONNECT_PROOF_REQUIRED')
            host=base/'vision-services-host-06/result.json';h.require(host.is_file(),'SIGNED_SOURCE_RECONNECT_HOST_REQUIRED')
            h.atomic(records/'camera-gate.json',dict(sha256=h.digest(camera),outcome=proof['outcome']))
            steps=[('fresh-full-api-and-headed-ui','vision_services_acceptance.py',['--post-recovery','--camera-receipt',str(camera),'--host-receipt',str(host)])]
        elif a.after_camera_reconciliation:
            prior=json.loads((base/'vision-recovered-full-run-01/result.json').read_bytes())
            h.require(prior.get('code')=='RECOVERED_CAMPAIGN_CHILD_FAILED','RECOVERED_CAMERA_FAILURE_REQUIRED')
            camera=base/'vision-services-camera-recovery-02/result.json';deadline=time.monotonic()+600;next_progress=0
            while not camera.is_file():
                h.require(time.monotonic()<deadline,'RECOVERED_CAMERA_RECEIPT_TIMEOUT')
                if time.monotonic()>=next_progress:
                    print(json.dumps(dict(stage='waiting-for-camera-baseline-reconciliation',state='WAITING')),flush=True);next_progress=time.monotonic()+30
                time.sleep(1)
            proof=json.loads(camera.read_bytes());h.require(proof['outcome']=='PASS_SAME_VISION_NATIVE_CAMERA_012_UPDATE'
                and all(proof['cleanup'].values()),'RECOVERED_CAMERA_NOT_PASSED')
            h.atomic(records/'camera-gate.json',dict(sha256=h.digest(camera),outcome=proof['outcome']))
            steps=[('fresh-full-api-and-headed-ui','vision_services_acceptance.py',['--post-recovery','--camera-receipt',str(camera)])]
        for name,script,extra in steps:
            h.require(all(h.digest(Path(f))==pin for f,pin in pins.items()),'RECOVERED_CAMPAIGN_SOURCE_CHANGED')
            print(json.dumps(dict(stage=name,state='STARTED')),flush=True);began=time.monotonic()
            done=subprocess.run([sys.executable,'-B',str(here/script),'--config',str(a.config),'--recovery-receipt',str(root),*extra],timeout=1200)
            result['phases'].append(dict(stage=name,seconds=round(time.monotonic()-began,2),exit=done.returncode))
            h.require(done.returncode==0,'RECOVERED_CAMPAIGN_CHILD_FAILED')
        final=base/'vision-services-recovered-api-ui-01/result.json';value=json.loads(final.read_bytes())
        h.require(value['outcome']=='PASS_PERMANENT_VISION_API_AND_HEADED_BROWSER_UI' and all(value['cleanup'].values()),'RECOVERED_FINAL_GATE_FAILED')
        result.update(outcome='PASS_SAME_VISION_RECOVERY_API_HEADED_UI',acceptanceReceiptSha256=h.digest(final),
            rootfsCloudConfirmed=True,mainChanged=False,campaignsChanged=False,permissionsChanged=False,approvalChanged=False,
            carlaRebuilt=False,factoryRebuilt=False)
    except Exception as error:
        value=str(error);result['code']=value if value.isupper() and len(value)<180 else type(error).__name__
    result['seconds']=round(time.monotonic()-start,2);h.atomic(records/'result.json',result);print(json.dumps(result),flush=True)
    return 0 if result['outcome'].startswith('PASS_') else 1


if __name__=='__main__':raise SystemExit(main())
