#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Normal same-store Camera .1.2 delivery; no reset, rootfs write or Main access."""
import argparse
import gzip
import io
import json
import re
from pathlib import Path
import shlex
import subprocess
import sys
import tarfile
import time
import traceback
from uuid import uuid4
import remote_harness as h


def worker(path):
    c=json.loads(path.read_bytes());records=path.parent;result=dict(outcome='NOT_COMPLETE',phases=[],cleanup={},cloudMutation=False)
    vm=app=native=None;attempted=confirmed=source_started=False;retained={};began=time.monotonic();projection=None;original_script=None;original_guest=None
    display=c.get('nativeDisplayPacket',False);h.require(type(display) is bool,'CAMERA_DISPLAY_PROFILE_INVALID');version='0.1.3' if display else '0.1.2'
    def phase(name,action):
        print(json.dumps(dict(stage=name,state='STARTED')),flush=True);start=time.monotonic();value=action()
        h.atomic(records/(name+'.json'),dict(seconds=round(time.monotonic()-start,2),facts=value));result['phases'].append(dict(stage=name,seconds=round(time.monotonic()-start,2)))
        print(json.dumps(dict(stage=name,state='COMPLETE')),flush=True);return value
    try:
        for name,pin in c['files'].items():h.require(h.digest(records/name)==pin,'CAMERA_UPDATE_INPUT_CHANGED')
        package=Path(c['main']['packageRoot']);bundle=Path(c['host']['bundle']);h.require(h.digest(package/'application-manifest.json')==c['main']['manifestSha256'],'CAMERA_BASE_CHANGED')
        sys.path.insert(0,str(package/'aosedge-sdv-demo/apps/demo-orchestrator/src'))
        import aosedge_demo_orchestrator
        from aosedge_demo_orchestrator import runtime_paths
        tooling=bundle/'Contents/Resources/tooling/aosedge-sdv-demo/apps/demo-orchestrator/src';aosedge_demo_orchestrator.__path__.insert(0,str(tooling/'aosedge_demo_orchestrator'))
        from aosedge_demo_orchestrator import vision_bootstrap as v
        from aosedge_demo_orchestrator.environment import EnvironmentService,JOURNAL
        from aosedge_demo_orchestrator.application import DemoOrchestrator
        from aosedge_demo_orchestrator.vm import VMService,access_path
        from aosedge_demo_orchestrator.guest_access import ssh_command
        from aosedge_demo_orchestrator.status import load_configuration
        from aosedge_demo_orchestrator.cloud_runtime import launch
        from aosedge_demo_orchestrator.cloud_connection import selected_domain,cloud_binding
        from aosedge_demo_orchestrator.workspace import WorkspaceService
        bootstrap=v.verify(bundle,c['main']['manifestSha256']);h.require(bootstrap.manifest_sha256==c['host']['manifestSha256'],'CAMERA_HOST_CHANGED')
        native=Path.home()/v.INSTANCE_NAME;state=json.loads((native/JOURNAL).read_bytes());item=state['vehicles']['test']
        h.require(item['unitId']=='af6d074a-6ce1-49ba-b613-0476e7b6d1b5' and item['localVmId']=='89273f16-4be0-4b22-b4cb-58d08533c8bc'
            and item['runtime']['state']==state['source']['state']=='STOPPED','SAME_IDLE_VISION_REQUIRED')
        retained={Path.home()/n:(Path.home()/n/JOURNAL).read_bytes() for n in v.RETAINED_INSTANCE_NAMES}
        with runtime_paths.installed_session(native):
            env=EnvironmentService(catalog=v.SignedVisionCatalog(bootstrap),vm_profile=v.VM_PROFILE);vm=VMService(env);app=DemoOrchestrator(environment_service=env,vm_service=vm)
            if c.get('replacementProof'):
                from aosedge_demo_orchestrator import vision_source_guest as projection
                original_script=projection.script;original_guest=app.source_service.driver.guest
                source=Path(projection.__file__).read_text();candidate=(records/'vision_source_replacement_candidate.py').read_text();proofs=[]
                def candidate_script(request,*,source_code,trust_code):
                    script=original_script(request,source_code=source_code,trust_code=trust_code)
                    h.require(script.count(repr(source))==1,'REPLACEMENT_PROOF_SIGNED_PROJECTION_CHANGED')
                    return script.replace(repr(source),repr(source+'\n'+candidate))
                def record_guest(*args,**kwargs):
                    value=original_guest(*args,**kwargs)
                    if value.get('resumedPendingReplacement'):
                        proofs.append({k:value[k] for k in ('noOp','smRestarted','resumedPendingReplacement','persistentEnrollmentUnchanged','transactionPreservedAtResume')})
                    return value
                projection.script=candidate_script;app.source_service.driver.guest=record_guest
            config=load_configuration(native);sdk,sdk_env=launch(native,config['cloudPython'],'unit_cloud.py')
            payload=records/('camera-access-'+version+'.tar.gz')
            request=dict(servicesPacket=True,cloudDomain=selected_domain(state),oemOwner=cloud_binding(state)['ownerId'],
                oemCredential=str(config['cloudProfiles']['oem-delivery']['credential']),
                permanentDelivery=dict(authorized=True,recoveryFirst=True,rootfsVersion='6.1.1-vision-camera.6',cameraVersion=version,perceptionVersion='0.1.1',assessmentVersion='0.1.1'),
                componentType='aos-vision-vm-1.0.0-main-qemuarm64-camera-access',version=version,payload=str(payload),payloadSha256=c['camera']['sha256'],payloadBytes=c['camera']['bytes'],
                vehicles=dict(test={k:item[k] for k in ('unitId','systemUid','unitSetId','nodeId')}))
            if display:
                h.require(env.catalog.vision_native_display,'CAMERA_NATIVE_DISPLAY_HOST_REQUIRED')
                request['nativeDisplayPacket']=True
                request['permanentDelivery']['nativeDisplayContractSha256']=h.digest(tooling.parents[2]/'contracts/vision-vm/native-display.v1.json')
            if c.get('reusePublished'):request['deploymentId']=c['deploymentId']
            request['vehicles']['test']['nodeHardwareId']=item['cloud']['identity']['nodeHardwareId']
            def component(action,**extra):
                done=subprocess.run([sdk[0],'-I','-B',str(records/'vision_permanent_component_cloud.py'),str(tooling)],input=json.dumps(dict(request,action=action,**extra)),capture_output=True,text=True,env=sdk_env,timeout=600)
                h.require(done.returncode==0 and len(done.stdout)<262144,'CAMERA_UPDATE_SDK_UNAVAILABLE');value=json.loads(done.stdout)
                h.require(value.get('ok') is True,value.get('reason','CAMERA_UPDATE_SDK_FAILED'));return value['data']
            def guest(baseline=False):
                code=(records/'vision_delivery_guest.py').read_text()+'''\ntry:
 print(json.dumps(dict(ok=True,data=snapshot(allow_pending=BASELINE))))
except Exception as error:
 import traceback
 value=str(error)
 print(json.dumps(dict(ok=False,code=value if value.isupper() and len(value)<180 else type(error).__name__,line=traceback.extract_tb(error.__traceback__)[-1].lineno)))
'''.replace('BASELINE',repr(baseline and bool(c.get('reconcileBaseline'))))
                done=subprocess.run(ssh_command(access_path(native,'test'),item['sshPort'],5),input='python3 -c '+shlex.quote(code)+'\n',capture_output=True,text=True,timeout=40)
                h.require(done.returncode==0,'CAMERA_NATIVE_STATUS_UNAVAILABLE');value=json.loads(done.stdout)
                if not value.get('ok'):h.atomic(records/'native-snapshot-error.json',value)
                h.require(value.get('ok'),value.get('code','CAMERA_NATIVE_SNAPSHOT_FAILED'));return value['data']
            catalog=phase('read-only-cloud-before-start',lambda:component('status')) if display else None
            phase('same-retained-vision-start',lambda:vm.execute('start','test',timeout=150))
            before=phase('native-camera-before-update',lambda:guest(baseline=True))
            h.require(before['rootfsVersion']=='VERSION="6.1.1-vision-camera.6"' and before['camera']['version'] in
                (('0.1.2',) if display else ('0.1.1','0.1.2') if c.get('reusePublished') else ('0.1.1',)) and before['enforcing'],'CAMERA_NATIVE_BASELINE_CHANGED')
            source_started=True;phase('normal-source-start',lambda:app.source_service.simulation('start',target='test'))
            phase('normal-source-enrollment',app.source_service.initialize_test)
            if c.get('replacementProof'):
                h.require(proofs and any(not p['noOp'] and p['persistentEnrollmentUnchanged'] and p['transactionPreservedAtResume'] for p in proofs),'REPLACEMENT_PROOF_NOT_EXECUTED')
                h.atomic(records/'transient-source-replacement-proof.json',dict(transient=True,signedBundleUnchanged=True,projection=proofs))
            def safe_stop():
                identity=str(uuid4())
                with env._writer(),app.source_service.driver.operation():
                    state=json.loads((native/JOURNAL).read_bytes());driver=app.source_service.driver;source=state['source']
                    driver.rpc(source,'safe_stop',identity);driver.wait(source,identity,'SAFE_STOP')
                    driver.rpc(source,'release',identity);frame=driver.ready(state)
                    h.require(frame.get('fresh') and not frame.get('held') and frame['frame'].get('activeMode')=='SAFE_STOP'
                        and frame['frame']['speedKmh']<=.5 and frame['frame']['brake']>=.99,'CAMERA_PHYSICAL_STOP_UNCONFIRMED')
                return dict(physicalSafeStop=True,held=False)
            phase('physical-safe-stop-for-native-update',safe_stop)
            catalog=phase('camera-publication-before',lambda:component('status'));request['componentTitle']=catalog['componentTitle']
            if c.get('reusePublished'):
                h.require(catalog['publication']['stage']=='READY' and len(catalog['versions'])==1 and catalog['versions'][0]['version']=='0.1.2','CAMERA_PUBLISHED_012_NOT_READY')
                published=catalog;result['uploadRepeated']=False
            else:
                h.require(catalog['publication']['stage']=='NOT_PUBLISHED' and not catalog['versions'],'CAMERA_PUBLICATION_EXISTS_RECONCILE')
                signed=phase('camera-oem-sign',lambda:component('sign',output=str(records/('camera-oem-'+version+'.tar.gz'))))
                h.atomic(records/'camera-upload-intent.json',dict(attemptStarted=True,version=version,payloadSha256=c['camera']['sha256'],bundleSha256=signed['sha256']))
                attempted=True;result['cloudMutation']=True
                uploaded=phase('camera-upload',lambda:component('upload',bundle=str(records/('camera-oem-'+version+'.tar.gz')),expectedSha256=signed['sha256']));request['deploymentId']=uploaded['deploymentId']
                end=time.monotonic()+180
                while True:
                    published=component('status');h.atomic(records/'camera-publication-latest.json',published)
                    if published['publication']['stage']=='READY':break
                    h.require(published['publication']['stage']=='PROCESSING' and time.monotonic()<end,'CAMERA_PUBLICATION_NOT_READY');time.sleep(2)
            if c.get('reusePublished'):
                h.require(any((row.get(k) or {}).get('version')=='0.1.2' for row in published['unit']['components'] or []
                    for k in ('installed_component','pending_component')),'CAMERA_AUTOMATIC_ASSIGNMENT_REQUIRED')
                phase('normal-camera-delivery',lambda:dict(origin='EXISTING_AUTOMATIC_TEST_DELIVERY',forcedSend=False,upload=False))
                attempted=True
            else:
                h.atomic(records/'camera-send-intent.json',dict(attemptStarted=True,versionId=published['publication']['versionId']))
                attempted=True;result['cloudMutation']=True
                phase('normal-camera-delivery',lambda:component('send'))
            end=time.monotonic()+150
            while True:
                after=guest();cloud=component('status');h.atomic(records/'camera-native-latest.json',after)
                if after['camera']['version']==version and any((r.get('installed_component') or {}).get('version')==version and not r.get('pending_component') for r in cloud['unit']['components'] or []):break
                h.require(time.monotonic()<end,'CAMERA_NATIVE_UPDATE_NOT_CONFIRMED');time.sleep(2)
            h.require(after['cameraPayloadSha256']==c['camera']['entrySha256'] and after['enforcing'],'CAMERA_NATIVE_BYTES_OR_POLICY_CHANGED')
            for key in ('machineId','rootfsVersion','cameraStoreUuid','provisioned','authorizedKeysPresent','rootHomeMount','sshHostKeyMounts'):
                h.require(after[key]==before[key],'CAMERA_RETAINED_DATA_CHANGED')
            confirmed=True;result.update(outcome='PASS_SAME_VISION_NATIVE_CAMERA_'+version.replace('.','')+'_UPDATE',sameVm=True,sameCameraStore=True,dataPreserved=True,
                rootfsVersion='6.1.1-vision-camera.6',cameraVersion=version,rootfsCloudInventory='RECONCILED_BEFORE_CAMERA_UPDATE' if c.get('reusePublished') else 'KNOWN_OMISSION_NOT_PASSED')
    except Exception as error:
        value=str(error);result.update(code=value if re.fullmatch(r'[A-Z][A-Z0-9_:-]{1,160}(?::test|:production)?',value) else type(error).__name__,failureLine=traceback.extract_tb(error.__traceback__)[-1].lineno)
    finally:
        if vm is not None:
            if attempted and not confirmed:result['cleanup']['activeUpdatePreservedForReconciliation']=True;result['cleanup']['sourceStopped']=False
            else:
                with runtime_paths.installed_session(native):
                    if source_started:app.source_service.simulation('stop',target='test');WorkspaceService(env,app.source_service.driver).execute('close')
                    result['cleanup']['visionStopped']=vm.execute('stop','test',timeout=150)['vehicles']['test']['state']=='COMPLETED'
                result['cleanup']['sourceStopped']=json.loads((native/JOURNAL).read_bytes())['source']['state']=='STOPPED'
            result['cleanup']['retainedJournalsUnchanged']=all((p/JOURNAL).read_bytes()==raw for p,raw in retained.items())
        if projection is not None:
            projection.script=original_script;app.source_service.driver.guest=original_guest
            result['cleanup']['transientProjectionRestored']=True
        result['seconds']=round(time.monotonic()-began,2)
        if 'code' in result or not result['cleanup'] or not all(result['cleanup'].values()):result['outcome']='NOT_COMPLETE'
        h.atomic(records/'result.json',result);print(json.dumps(result),flush=True)
    return 0 if result['outcome'].startswith('PASS_') else 1


def reuse_published(c,build,root,prior,reconcile_baseline=False,replacement_proof=False):
    h.require(prior is not None and prior.is_absolute() and prior.name=='result.json' and prior.parent.parent==Path(c['records'])
        and prior.parent.name.startswith('vision-catalog-recovery-') and not prior.is_symlink(),'CAMERA_RECOVERY_RECEIPT_SCOPE')
    proof=json.loads(prior.read_bytes())
    h.require(proof['outcome']=='PASS_SAME_VISION_ROOT6_CATALOG_RECOVERY' and proof['rootfsCloudConfirmed']
        and all(proof['cleanup'].values()),'CAMERA_ROOT_RECOVERY_REQUIRED')
    camera=json.loads((build/'artifact.json').read_bytes());payload=build/'camera-access-0.1.2.tar.gz'
    h.require(camera['version']=='0.1.2' and h.digest(payload)==camera['sha256'],'CAMERA_RETAINED_PAYLOAD_CHANGED')
    if reconcile_baseline:
        failed=json.loads((Path(c['records'])/'vision-services-camera-recovery-01/result.json').read_bytes())
        h.require(failed['code']=='CAMERA_NATIVE_STATUS_UNAVAILABLE' and failed['cloudMutation'] is False and all(failed['cleanup'].values()),'CAMERA_BASELINE_FAILURE_NOT_RECONCILED')
    if replacement_proof:
        baseline=Path(c['records'])/'vision-services-camera-recovery-02';failure=json.loads((baseline/'result.json').read_bytes());diagnosis=json.loads((baseline/'pending-enrollment-readonly-diagnosis.json').read_bytes())
        h.require(failure['cloudMutation'] is False and all(failure['cleanup'].values())
            and diagnosis['reason']=='VISION_SOURCE_FIRST_INSTALL_STATE_REQUIRED' and all(diagnosis['cleanup'].values())
            and diagnosis['transaction']['hasPrevious'] is True,'REPLACEMENT_DIAGNOSIS_REQUIRED')
        reconcile_baseline=True
    name='vision-services-camera-recovery-03' if replacement_proof else 'vision-services-camera-recovery-02' if reconcile_baseline else 'vision-services-camera-recovery-01';records=Path(c['records'])/name;remote=Path(c['remoteRoot'])/name
    h.require(not records.exists(),'CAMERA_REUSE_ATTEMPT_EXISTS_RECONCILE');records.mkdir(mode=0o700)
    here=Path(__file__).parent;files=[Path(__file__).resolve(),here/'vision_permanent_component_cloud.py',here/'vision_delivery_guest.py',
        here/'remote_harness.py',root/'scripts/distribution/installation_inputs.py',payload]
    if replacement_proof:files.append(here/'vision_source_replacement_candidate.py')
    deployment=json.loads((Path(c['records'])/'vision-services-camera-update-01/camera-upload.json').read_bytes())['facts']['deploymentId']
    context=dict(main=c['main'],reusePublished=True,replacementProof=replacement_proof,reconcileBaseline=reconcile_baseline,deploymentId=deployment,catalogRecoverySha256=h.digest(prior),camera=camera,
        host=json.loads((Path(c['records'])/'vision-services-host-05/result.json').read_bytes()),files={f.name:h.digest(f) for f in files})
    h.atomic(records/'context.json',context);h.remote(c['transport'],'umask 077\nmkdir '+shlex.quote(str(remote)),timeout=15)
    options=h.ssh_args(c['transport'])[1:-1];options.remove('-T');i=options.index('-b');options[i:i+2]=['-o','BindAddress='+options[i+1]]
    h.run(['/usr/bin/scp',*options,*map(str,files),str(records/'context.json'),c['transport']['user']+'@'+c['transport']['host']+':'+str(remote)+'/'],timeout=30)
    py=c['main']['packageRoot']+'/demo-artifacts/aosedge-sdv-demo/host-runtime/python/bin/python3.12'
    proc=subprocess.Popen(h.ssh_args(c['transport'])+[shlex.join([py,'-B',str(remote/files[0].name),'--worker',str(remote/'context.json')])],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
    with (records/'progress.jsonl').open('x') as stream:
        for line in proc.stdout:stream.write(line);stream.flush();print(line.strip(),flush=True)
    code=proc.wait(timeout=15);diagnostic=proc.stderr.read(8192)
    collect='import pathlib,json;p=pathlib.Path('+repr(str(remote))+');print(json.dumps({f.name:json.loads(f.read_bytes()) for f in p.glob("*.json") if f.name!="context.json" and f.stat().st_size<2097152}))'
    for name,value in json.loads(h.remote(c['transport'],shlex.join([py,'-I','-B','-c',collect]),timeout=20)).items():h.atomic(records/name,value)
    h.atomic(records/'transport.json',dict(exit=code,stderrPresent=bool(diagnostic)));return code


def worker_command(python,script,context):
    # Keep isolated Python while explicitly admitting only the pinned case's
    # helpers. -I intentionally omits a directly executed script directory.
    code='import sys,runpy;sys.path.insert(0,'+repr(str(script.parent))+');sys.argv=['+repr(str(script))+',"--worker",'+repr(str(context))+'];runpy.run_path('+repr(str(script))+',run_name="__main__")'
    return [python,'-I','-B','-c',code]


def resume_display_start(c):
    """Resume only the proven pre-entry import failure, never a Cloud mutation."""
    records=Path(c['records'])/'vision-native-display-camera-update-01';remote=Path(c['remoteRoot'])/records.name
    proof=json.loads((records/'launch-reconciliation.json').read_bytes());old=json.loads((records/'transport.json').read_bytes())
    h.require(proof==dict(outcome='WORKER_IMPORT_FAILURE_BEFORE_ENTRY_CONFIRMED',noMutationIntent=True,workerAndInputsUnchanged=True,visionAndSourceStopped=True)
        and old==dict(exit=1,stderrPresent=True) and not (records/'result.json').exists(),'CAMERA_START_NOT_RECONCILED')
    py=c['main']['packageRoot']+'/demo-artifacts/aosedge-sdv-demo/host-runtime/python/bin/python3.12'
    preflight='''import pathlib,json,hashlib
p=pathlib.Path(REMOTE);c=json.loads((p/'context.json').read_bytes())
assert c['nativeDisplayPacket'] is True and c['camera']['version']=='0.1.3'
assert not (p/'result.json').exists() and not any(p.glob('camera-*-intent.json')) and not (p/'read-only-cloud-before-start.json').exists()
assert all(not (p/name).is_symlink() and hashlib.sha256((p/name).read_bytes()).hexdigest()==pin for name,pin in c['files'].items())
s=json.loads((pathlib.Path.home()/'SDV-Vision-Camera-Image-Lab-Data/.run/demo-current/journal.json').read_bytes())
assert s['source']['state']==s['vehicles']['test']['runtime']['state']=='STOPPED'
assert s['vehicles']['test']['unitId']=='af6d074a-6ce1-49ba-b613-0476e7b6d1b5' and s['vehicles']['test']['localVmId']=='89273f16-4be0-4b22-b4cb-58d08533c8bc'
print('UNCHANGED_PRE_ENTRY_WORKER_READY')
'''.replace('REMOTE',repr(str(remote)))
    h.require(h.remote(c['transport'],shlex.join([py,'-I','-B','-c',preflight]),timeout=20).strip()=='UNCHANGED_PRE_ENTRY_WORKER_READY','CAMERA_START_PRECONDITION_CHANGED')
    h.atomic(records/'transport-before-resume.json',old)
    process=subprocess.Popen(h.ssh_args(c['transport'])+[shlex.join(worker_command(py,remote/'vision_services_camera_update.py',remote/'context.json'))],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
    with (records/'progress.jsonl').open('a') as stream:
        for line in process.stdout:h.require(stream.tell()<1048576,'CAMERA_PROGRESS_LIMIT');stream.write(line);stream.flush();print(line.strip(),flush=True)
    code=process.wait(timeout=15);diagnostic=process.stderr.read(8192)
    collect='import pathlib,json;p=pathlib.Path('+repr(str(remote))+');print(json.dumps({f.name:json.loads(f.read_bytes()) for f in p.glob("*.json") if f.name!="context.json" and f.stat().st_size<2097152}))'
    for name,value in json.loads(h.remote(c['transport'],shlex.join([py,'-I','-B','-c',collect]),timeout=20)).items():h.atomic(records/name,value)
    h.atomic(records/'transport.json',dict(exit=code,stderrPresent=bool(diagnostic)));return code


def native_display_update(c,root,prepare_only=False):
    """One exact successor; reconcile an existing attempt instead of retrying."""
    build=Path('/Volumes/SDV-Dev/sdv/build/vision-services/camera-native-display-01');platform=root.parent/'vision-camera-platform'
    revision=h.run(['git','-C',str(platform),'rev-parse','HEAD']).strip()
    h.require(not h.run(['git','-C',str(platform),'diff','HEAD','--name-only']),'COMMITTED_CAMERA_SOURCE_REQUIRED')
    payload=build/'camera-access-0.1.3.tar.gz'
    if build.exists():
        camera=json.loads((build/'artifact.json').read_bytes())
        h.require(camera['version']=='0.1.3' and camera['platformRevision']==revision and h.digest(payload)==camera['sha256'],'CAMERA_DISPLAY_ARTIFACT_CHANGED')
    else:
        build.mkdir(mode=0o700)
        subprocess.run([sys.executable,'-B',str(platform/'tools/build_camera_access_payload.py'),'--version','0.1.3','--output',str(build/'payload.tar')],check=True,capture_output=True)
        raw=(build/'payload.tar').read_bytes()
        with tarfile.open(fileobj=io.BytesIO(raw)) as archive:entry=archive.extractfile('bin/camera-access').read()
        import hashlib
        payload.write_bytes(gzip.compress(raw,mtime=0));payload.chmod(0o444)
        camera=dict(version='0.1.3',bytes=payload.stat().st_size,sha256=h.digest(payload),entrySha256=hashlib.sha256(entry).hexdigest(),platformRevision=revision)
        h.atomic(build/'artifact.json',camera)
    if prepare_only:print(json.dumps(dict(outcome='CAMERA_013_PREPARED_NOT_SIGNED_OR_PUBLISHED',artifact=str(build/'artifact.json'))));return 0
    host=json.loads((Path(c['records'])/'vision-services-host-09/result.json').read_bytes())
    h.require(host['outcome']=='PASS_SIGNED_VISION_HOST_DELIVERY' and host['retainedJournalsUnchanged'],'CAMERA_NATIVE_HOST_DELIVERY_REQUIRED')
    records=Path(c['records'])/'vision-native-display-camera-update-01';remote=Path(c['remoteRoot'])/records.name
    h.require(not records.exists(),'CAMERA_DISPLAY_ATTEMPT_EXISTS_RECONCILE');records.mkdir(mode=0o700)
    here=Path(__file__).resolve().parent
    files=[Path(__file__).resolve(),here/'vision_permanent_component_cloud.py',here/'vision_delivery_guest.py',here/'remote_harness.py',root/'scripts/distribution/installation_inputs.py',payload]
    context=dict(main=c['main'],host=host,nativeDisplayPacket=True,camera=camera,files={p.name:h.digest(p) for p in files})
    h.atomic(records/'context.json',context);h.remote(c['transport'],'umask 077\nmkdir '+shlex.quote(str(remote)),timeout=15)
    options=h.ssh_args(c['transport'])[1:-1];options.remove('-T');index=options.index('-b');options[index:index+2]=['-o','BindAddress='+options[index+1]]
    h.run(['/usr/bin/scp',*options,*map(str,files),str(records/'context.json'),c['transport']['user']+'@'+c['transport']['host']+':'+str(remote)+'/'],timeout=30)
    py=c['main']['packageRoot']+'/demo-artifacts/aosedge-sdv-demo/host-runtime/python/bin/python3.12'
    process=subprocess.Popen(h.ssh_args(c['transport'])+[shlex.join(worker_command(py,remote/files[0].name,remote/'context.json'))],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
    with (records/'progress.jsonl').open('x') as stream:
        for line in process.stdout:h.require(stream.tell()<1048576,'CAMERA_PROGRESS_LIMIT');stream.write(line);stream.flush();print(line.strip(),flush=True)
    code=process.wait(timeout=15);diagnostic=process.stderr.read(8192)
    collect='import pathlib,json;p=pathlib.Path('+repr(str(remote))+');print(json.dumps({f.name:json.loads(f.read_bytes()) for f in p.glob("*.json") if f.name!="context.json" and f.stat().st_size<2097152}))'
    for name,value in json.loads(h.remote(c['transport'],shlex.join([py,'-I','-B','-c',collect]),timeout=20)).items():h.atomic(records/name,value)
    h.atomic(records/'transport.json',dict(exit=code,stderrPresent=bool(diagnostic)));return code


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--config',type=Path);parser.add_argument('--worker',type=Path);parser.add_argument('--reuse-published',action='store_true');parser.add_argument('--recovery-receipt',type=Path);parser.add_argument('--reconcile-baseline',action='store_true');parser.add_argument('--replacement-proof',action='store_true');parser.add_argument('--native-display',action='store_true');parser.add_argument('--prepare-only',action='store_true');parser.add_argument('--resume-native-start',action='store_true');a=parser.parse_args()
    if a.worker:return worker(a.worker)
    from vision_vm_campaign import configuration
    c=configuration(a.config);root=Path(__file__).resolve().parents[2];build=Path('/Volumes/SDV-Dev/sdv/build/vision-services/camera-oem-01')
    if a.resume_native_start:
        h.require(a.native_display and not any((a.prepare_only,a.reuse_published,a.recovery_receipt,a.reconcile_baseline,a.replacement_proof)),'CAMERA_RESUME_PROFILE_REQUIRED')
        return resume_display_start(c)
    if a.native_display:
        h.require(not any((a.reuse_published,a.recovery_receipt,a.reconcile_baseline,a.replacement_proof)),'CAMERA_DISPLAY_PROFILE_AMBIGUOUS')
        return native_display_update(c,root,a.prepare_only)
    h.require(not a.prepare_only,'CAMERA_PREPARE_DISPLAY_PROFILE_REQUIRED')
    if a.reuse_published:return reuse_published(c,build,root,a.recovery_receipt,a.reconcile_baseline,a.replacement_proof)
    h.require(not build.exists(),'CAMERA_ARTIFACT_EXISTS_RECONCILE');build.mkdir(mode=0o700)
    platform=root.parent/'vision-camera-platform';revision=h.run(['git','-C',str(platform),'rev-parse','HEAD']).strip()
    h.require(revision=='9d540803bbebef1d1270471d5c4e5233301b6547' and not h.run(['git','-C',str(platform),'diff','HEAD','--name-only']),'FROZEN_CAMERA_SOURCE_REQUIRED')
    subprocess.run([sys.executable,'-B',str(platform/'tools/build_camera_access_payload.py'),'--version','0.1.2','--output',str(build/'payload.tar')],check=True,capture_output=True)
    raw=(build/'payload.tar').read_bytes()
    with tarfile.open(fileobj=io.BytesIO(raw)) as archive:entry=archive.extractfile('bin/camera-access').read()
    import hashlib
    payload=build/'camera-access-0.1.2.tar.gz';payload.write_bytes(gzip.compress(raw,mtime=0));payload.chmod(0o444)
    camera=dict(version='0.1.2',bytes=payload.stat().st_size,sha256=h.digest(payload),entrySha256=hashlib.sha256(entry).hexdigest(),platformRevision=revision)
    h.atomic(build/'artifact.json',camera)
    prior=json.loads((Path(c['records'])/'permanent-rootfs-close-01/result.json').read_bytes())
    h.require(prior['rootfsInstalled'] and prior['rootfsVersion']=='6.1.1-vision-camera.6' and all(prior['cleanup'].values()),'NATIVE_COMMITTED_IDLE_ROOTFS_REQUIRED')
    name='vision-services-camera-update-01';records=Path(c['records'])/name;remote=Path(c['remoteRoot'])/name
    h.require(not records.exists(),'CAMERA_UPDATE_EXISTS_RECONCILE');records.mkdir(mode=0o700)
    files=[Path(__file__).resolve(),Path(__file__).with_name('vision_permanent_component_cloud.py'),Path(__file__).with_name('vision_delivery_guest.py'),Path(__file__).with_name('remote_harness.py'),root/'scripts/distribution/installation_inputs.py',payload]
    context=dict(main=c['main'],host=json.loads((Path(c['records'])/'vision-services-host-04/result.json').read_bytes()),camera=camera,files={p.name:h.digest(p) for p in files})
    h.atomic(records/'context.json',context);h.remote(c['transport'],'umask 077\nmkdir '+shlex.quote(str(remote)),timeout=15)
    options=h.ssh_args(c['transport'])[1:-1];options.remove('-T');i=options.index('-b');options[i:i+2]=['-o','BindAddress='+options[i+1]]
    h.run(['/usr/bin/scp',*options,*map(str,files),str(records/'context.json'),c['transport']['user']+'@'+c['transport']['host']+':'+str(remote)+'/'],timeout=30)
    py=c['main']['packageRoot']+'/demo-artifacts/aosedge-sdv-demo/host-runtime/python/bin/python3.12'
    proc=subprocess.Popen(h.ssh_args(c['transport'])+[shlex.join([py,'-B',str(remote/files[0].name),'--worker',str(remote/'context.json')])],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
    with (records/'progress.jsonl').open('x') as stream:
        for line in proc.stdout:h.require(stream.tell()<1024**2,'PROGRESS_LIMIT');stream.write(line);stream.flush();print(line.strip(),flush=True)
    exit_code=proc.wait(timeout=15);diagnostic=proc.stderr.read(8192)
    code='import pathlib,json;p=pathlib.Path('+repr(str(remote))+');print(json.dumps({f.name:json.loads(f.read_bytes()) for f in p.glob("*.json") if f.name!="context.json" and f.stat().st_size<2097152}))'
    for name,value in json.loads(h.remote(c['transport'],shlex.join([py,'-I','-B','-c',code]),timeout=20)).items():h.atomic(records/name,value)
    h.atomic(records/'transport.json',dict(exit=exit_code,stderrPresent=bool(diagnostic)));return exit_code


if __name__=='__main__':raise SystemExit(main())
