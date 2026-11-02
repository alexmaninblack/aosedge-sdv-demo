#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Sign/deliver the proven Source-only successor, then run retained API/UI."""
import argparse
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import time
sys.path.insert(0,str(Path(__file__).resolve().parent))
import remote_harness as h
from vision_vm_campaign import configuration


def main():
    p=argparse.ArgumentParser();p.add_argument('--config',type=Path,required=True);p.add_argument('--resume-after-remount',action='store_true');a=p.parse_args();c=configuration(a.config)
    root=Path(__file__).resolve().parents[2];build=Path('/Volumes/SDV-Dev/sdv/build/vision-bootstrap/0.6.5-services-source-reconnect')
    if a.resume_after_remount:
        failed=json.loads((build/'completion.json').read_bytes())
        h.require(failed.get('code')=='VISION_BOOTSTRAP_FACTORY_RECEIPT_IDENTITY_CHANGED' and not (build/'result.json').exists()
            and not (build/'AosEdge Vision Bootstrap 0.6.5.bundle').exists(),'SOURCE_RECONNECT_REMOUNT_FAILURE_NOT_RECONCILED')
    else:h.require(not build.exists(),'SOURCE_RECONNECT_BUILD_EXISTS_RECONCILE')
    proof=json.loads((Path(c['records'])/'vision-services-camera-recovery-03/result.json').read_bytes())
    h.require(proof['outcome']=='PASS_SAME_VISION_NATIVE_CAMERA_012_UPDATE' and all(proof['cleanup'].values()),'SOURCE_RECONNECT_TRANSIENT_PROOF_REQUIRED')
    if not a.resume_after_remount:build.mkdir(mode=0o700)
    began=time.monotonic();result=dict(outcome='NOT_COMPLETE',phases=[],carlaRebuilt=False,factoryRebuilt=False)
    def phase(name,action):
        print(json.dumps(dict(stage=name,state='STARTED')),flush=True);start=time.monotonic();value=action()
        result['phases'].append(dict(stage=name,seconds=round(time.monotonic()-start,2)))
        print(json.dumps(dict(stage=name,state='COMPLETE')),flush=True);return value
    try:
        def assemble():
            sys.path.insert(0,str(root/'scripts/distribution'))
            spec=importlib.util.spec_from_file_location('signed_vision_assembler',root/'scripts/distribution/vision_bootstrap.py')
            module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
            base=build.parent/'0.5.0';candidate=build.parents[1]/'vision-services/host-candidate-06'
            receipt=base/'factory.json'
            if a.resume_after_remount:
                record=json.loads(receipt.read_bytes());image=Path(record['path']);before=module.model.stamp(image)
                h.require(tuple(record['verifiedStamp'])[1:]==before[1:],'SOURCE_RECONNECT_FACTORY_CHANGED_BEYOND_REMOUNT')
                h.require(module.digest(image)==record['sha256'] and module.model.stamp(image)==before,'SOURCE_RECONNECT_FACTORY_BYTES_CHANGED')
                h.atomic(build/'factory-source-reconciliation.json',dict(originalReceiptSha256=h.digest(receipt),
                    onlyDeviceNumberChanged=True,completeContentVerified=True,bytes=record['bytes']))
                record=dict(record,verifiedStamp=list(before));receipt=build/'factory-verified.json';h.atomic(receipt,record)
            value=module.assemble(receipt,base/'AosEdge Vision Bootstrap 0.5.0.bundle/Contents/Resources/camera-access/payload.tar',
                c['main']['manifestSha256'],'64df0da36c845dc28d50a9e5a60d006acd222643','authorized-vision-owner',build/'AosEdge Vision Bootstrap 0.6.5.bundle',
                update_platform_revision='9d540803bbebef1d1270471d5c4e5233301b6547',services_candidate=candidate,services_proof=candidate,host_version='0.6.5')
            h.atomic(build/'result.json',value);return value
        signed=phase('sign-source-only-host-065',assemble);result['manifestSha256']=signed['manifestSha256']
        def run(script,extra):
            done=subprocess.run([sys.executable,'-B',str(root/'scripts/qualification'/script),'--config',str(a.config),*extra],timeout=1800)
            h.require(done.returncode==0,'SOURCE_RECONNECT_'+script.replace('.py','').upper()+'_FAILED')
        phase('deliver-verified-host-065',lambda:run('vision_services_host_delivery.py',['--source-reconnect-successor']))
        phase('fresh-retained-api-and-headed-ui',lambda:run('vision_recovered_campaign.py',['--after-source-reconnect']))
        result['outcome']='PASS_SIGNED_SOURCE_RECONNECT_HOST_AND_RETAINED_API_UI'
    except Exception as error:
        value=str(error);result['code']=value if value.isupper() and len(value)<180 else type(error).__name__
    result['seconds']=round(time.monotonic()-began,2);h.atomic(build/('completion-02.json' if a.resume_after_remount else 'completion.json'),result);print(json.dumps(result),flush=True)
    return 0 if result['outcome'].startswith('PASS_') else 1


if __name__=='__main__':raise SystemExit(main())
