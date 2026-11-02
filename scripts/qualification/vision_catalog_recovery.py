#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Approved full-disk preservation, same-VM restore and immutable Rootfs delivery."""
import argparse
import ctypes
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import time
import traceback
sys.path.insert(0,str(Path(__file__).resolve().parent))
import remote_harness as h

VM='89273f16-4be0-4b22-b4cb-58d08533c8bc'


def isolated_command(command,identity):
    h.require(identity==VM and command[command.index('-uuid')+1]==VM,'RECOVERY_NETWORK_TARGET_CHANGED')
    result=list(command);index=result.index('-netdev')+1
    h.require(result[index].count('restrict=off')==1 and result[index].count('hostfwd=')==1
        and ',hostfwd=tcp:127.0.0.1:' in result[index] and result[index].endswith('-10.0.0.100:22'),'RECOVERY_NETWORK_PROFILE_CHANGED')
    result[index]=result[index].replace('restrict=off','restrict=on');return result


def swap(a,b):
    fn=ctypes.CDLL('/usr/lib/libSystem.B.dylib',use_errno=True).renameatx_np
    fn.argtypes=[ctypes.c_int,ctypes.c_char_p,ctypes.c_int,ctypes.c_char_p,ctypes.c_uint]
    if fn(-2,os.fsencode(a),-2,os.fsencode(b),2):raise OSError(ctypes.get_errno(),'RECOVERY_SWAP_FAILED')


def worker(path):
    c=json.loads(path.read_bytes());records=path.parent;began=time.monotonic()
    result=dict(outcome='NOT_COMPLETE',phases=[],cleanup={},cloudMutation=False);vm=native=None;retained={};active_update=False
    def phase(name,action):
        print(json.dumps(dict(stage=name,state='STARTED')),flush=True);start=time.monotonic();value=action()
        h.atomic(records/(name+'.json'),value);result['phases'].append(dict(stage=name,seconds=round(time.monotonic()-start,2)))
        print(json.dumps(dict(stage=name,state='COMPLETE')),flush=True);return value
    try:
        for name,pin in c['files'].items():h.require(h.digest(records/name)==pin,'RECOVERY_TOOL_CHANGED')
        package=Path(c['main']['packageRoot']);bundle=Path(c['host']['bundle']);h.require(h.digest(package/'application-manifest.json')==c['main']['manifestSha256'],'RECOVERY_BASE_CHANGED')
        sys.path.insert(0,str(package/'aosedge-sdv-demo/apps/demo-orchestrator/src'))
        import aosedge_demo_orchestrator
        from aosedge_demo_orchestrator import runtime_paths
        tooling=bundle/'Contents/Resources/tooling/aosedge-sdv-demo/apps/demo-orchestrator/src';aosedge_demo_orchestrator.__path__.insert(0,str(tooling/'aosedge_demo_orchestrator'))
        from aosedge_demo_orchestrator import vision_bootstrap as v
        from aosedge_demo_orchestrator.environment import EnvironmentService,JOURNAL
        from aosedge_demo_orchestrator.vm import VMService,access_path
        from aosedge_demo_orchestrator.guest_access import ssh_command
        from aosedge_demo_orchestrator.status import load_configuration
        from aosedge_demo_orchestrator.cloud_runtime import launch
        from aosedge_demo_orchestrator.cloud_connection import selected_domain,cloud_binding
        bootstrap=v.verify(bundle,c['main']['manifestSha256']);h.require(bootstrap.manifest_sha256==c['host']['manifestSha256'],'RECOVERY_HOST_CHANGED')
        native=Path.home()/v.INSTANCE_NAME;initial=json.loads((native/JOURNAL).read_bytes());item=initial['vehicles']['test']
        h.require(item['localVmId']==VM and item['unitId']=='af6d074a-6ce1-49ba-b613-0476e7b6d1b5'
            and initial['source']['state']=='STOPPED' and item['runtime']['state']==('RUNNING' if c.get('resumeSend') else 'STOPPED'),'RECOVERY_SAME_IDLE_VISION_REQUIRED')
        retained={Path.home()/n:(Path.home()/n/JOURNAL).read_bytes() for n in v.RETAINED_INSTANCE_NAMES}
        class OfflineVM(VMService):
            def _command(self,state,role):
                h.require(role=='test' and state.get('vmProfile')==v.VM_PROFILE,'RECOVERY_OFFLINE_SCOPE_CHANGED')
                return isolated_command(super()._command(state,role),state['vehicles'][role]['localVmId'])
            def _start(self,state,role,timeout,password):
                deadline=time.monotonic()+timeout
                while time.monotonic()<deadline:
                    p=subprocess.run(ssh_command(access_path(native,role),item['sshPort'],2),input="printf 'OFFLINE_SSH_READY\\n'\n",capture_output=True,text=True,timeout=6)
                    if p.returncode==0 and p.stdout.strip()=='OFFLINE_SSH_READY':return dict(state='COMPLETED',processState='RUNNING',offlineRecovery=True,sshReady=True,cloudReadinessNotClaimed=True)
                    time.sleep(.5)
                raise ValueError('RECOVERY_OFFLINE_SSH_TIMEOUT')
        with runtime_paths.installed_session(native):
            env=EnvironmentService(catalog=v.SignedVisionCatalog(bootstrap),vm_profile=v.VM_PROFILE);vm=VMService(env) if c.get('resumeSend') else OfflineVM(env)
            overlay=native/item['overlay'];checkpoint=Path(c['remoteRoot'])/'vision-services-recovery-01/checkpoint'
            binding=json.loads((checkpoint/'binding.json').read_bytes())
            h.require((checkpoint/'restore-verified.json').is_file() and all(item[k]==value for k,value in binding['identity'].items()),'RECOVERY_PROVEN_CHECKPOINT_CHANGED')
            def guest(action):
                code=(records/'vision_catalog_recovery_guest.py').read_text()+'''\ntry:
 print(json.dumps(dict(ok=True,data=ACTION())))
except Exception as error:
 import traceback
 value=str(error);print(json.dumps(dict(ok=False,code=value if value.isupper() and len(value)<180 else type(error).__name__,line=traceback.extract_tb(error.__traceback__)[-1].lineno)))
'''.replace('ACTION','migrate' if action=='migrate' else 'inspect')
                p=subprocess.run(ssh_command(access_path(native,'test'),item['sshPort'],5),input='python3 -c '+shlex.quote(code)+'\n',capture_output=True,text=True,timeout=330)
                h.require(p.returncode==0 and len(p.stdout)<65536,'RECOVERY_GUEST_UNAVAILABLE');value=json.loads(p.stdout)
                if not value['ok']:h.atomic(records/'guest-failure.json',value)
                h.require(value['ok'],value.get('code','RECOVERY_GUEST_FAILED'));return value['data']
            def preserve():
                private=records/'preserved-current';private.mkdir(mode=0o700)
                env._assert_unheld(overlay);info=env._info(overlay)
                portable=vm._portable();binary=portable.image_tool() if portable else env.qemu_img
                measure=json.loads(subprocess.check_output([binary,'measure','--output=json','-O','qcow2',str(overlay)],timeout=30))
                h.require(shutil.disk_usage(native).free>=measure['required']+8*1024**3,'RECOVERY_FULL_DISK_CAPACITY')
                full=private/'complete-current-disk.qcow2'
                subprocess.run([binary,'convert','-f','qcow2','-O','qcow2',str(overlay),str(full)],check=True,capture_output=True,timeout=300)
                full.chmod(0o400);standalone=env._info(full)
                h.require(not standalone.get('backing-filename') and standalone['virtual-size']==info['virtual-size'],'RECOVERY_FULL_BACKUP_NOT_INDEPENDENT')
                subprocess.run([binary,'compare','-q','-f','qcow2','-F','qcow2',str(overlay),str(full)],check=True,capture_output=True,timeout=180)
                shutil.copyfile(native/JOURNAL,private/'host-journal.private.json');(private/'host-journal.private.json').chmod(0o600)
                h.require(json.loads(env._command(['check','--output=json',str(full)])).get('check-errors',0)==0,'RECOVERY_FULL_BACKUP_CHECK_FAILED')
                return dict(completeDisk=str(full),independentBacking=True,logicalByteComparison=True,virtualBytes=info['virtual-size'],privateJournalSaved=True)
            if c.get('resumeSend'):
                previous=Path(c['remoteRoot'])/'vision-catalog-recovery-03';failure=json.loads((previous/'result.json').read_bytes())
                h.require(failure['code']=='CLOUD_HTTP_400' and failure['cloudMutation'] is True
                    and json.loads((previous/'native-cache-migration-before-cloud.json').read_bytes())['outcome']=='PASS_NATIVE_CACHE_MIGRATION_BEFORE_FOTA'
                    and vm._owned_pid(vm._command(initial,'test'),str(overlay)) is not None,'RECOVERY_REJECTED_SEND_NOT_RECONCILED')
                result['preservation']=failure['preservation'];phase('same-running-restored-guest-before-send',lambda:guest('inspect'))
            elif c.get('resumeRestored'):
                original=Path(c['remoteRoot'])/'vision-catalog-recovery-01';previous=Path(c['remoteRoot'])/c['resumePrior']
                failure=json.loads((previous/'result.json').read_bytes())
                expected=(failure['code']=='RECOVERY_CHECKPOINT_CATALOG_REQUIRED' if c['resumePrior'].endswith('-01') else
                    failure['code']=='Error' and json.loads((previous/'guest-failure.json').read_bytes())['code']=='CalledProcessError')
                h.require(expected and failure['cloudMutation'] is False and all(failure['cleanup'].values())
                    and json.loads((original/'restore-same-vm-proven-checkpoint.json').read_bytes())['originalOverlayPreserved'],
                    'RECOVERY_RESTORED_CONTINUATION_NOT_RECONCILED')
                result['preservation']=json.loads((original/'preserve-complete-current-disk.json').read_bytes())
                full=Path(result['preservation']['completeDisk']);h.require(full.is_file() and not full.is_symlink()
                    and not env._info(full).get('backing-filename'),'RECOVERY_PRESERVED_FULL_DISK_MISSING')
                result['previousFailurePreserved']=True
            else:
                result['preservation']=phase('preserve-complete-current-disk',preserve)
                phase('isolated-current-boot-proof',lambda:vm.execute('start','test',timeout=120))
                current=phase('preserved-current-native-snapshot',lambda:guest('inspect'))
                h.require(current['rootfsVersion']=='6.1.1-vision-camera.6' and current['cameraVersion']=='0.1.2','RECOVERY_CURRENT_STATE_CHANGED')
                phase('isolated-current-stop',lambda:vm.execute('stop','test',timeout=120))
            def restore():
                with env._writer():
                    env._assert_unheld(overlay);pending=overlay.with_name('vision-authorized-restore.pending')
                    h.require(not pending.exists(),'RECOVERY_PROMOTION_EXISTS')
                    subprocess.run(['/bin/cp','-c',str(checkpoint/'before-update.qcow2'),str(pending)],check=True,capture_output=True,timeout=60);pending.chmod(0o600)
                    h.require(env._info(pending)['backing-filename']==env._info(overlay)['backing-filename'],'RECOVERY_BACKING_CHANGED')
                    h.atomic(records/'restore-intent.json',dict(sameVm=VM,currentDiskPreserved=True,checkpoint=str(checkpoint/'before-update.qcow2')))
                    swap(overlay,pending);pending.rename(records/'preserved-current/original-overlay.qcow2')
                    return dict(sameVm=True,originalOverlayPreserved=True,atomicSwap=True,noRebase=True)
            if not c.get('resumeRestored') and not c.get('resumeSend'):phase('restore-same-vm-proven-checkpoint',restore)
            if not c.get('resumeSend'):
                phase('isolated-checkpoint-boot',lambda:vm.execute('start','test',timeout=120))
                phase('checkpoint-real-native-catalog',lambda:guest('inspect'))
                phase('native-cache-migration-before-cloud',lambda:guest('migrate'))
                phase('isolated-checkpoint-stop',lambda:vm.execute('stop','test',timeout=120))
            vm=VMService(env)
            if not c.get('resumeSend'):phase('normal-online-recovered-start',lambda:vm.execute('start','test',timeout=150))
            config=load_configuration(native);sdk,sdk_env=launch(native,config['cloudPython'],'unit_cloud.py')
            request=dict(servicesPacket=True,cloudDomain=selected_domain(initial),oemOwner=cloud_binding(initial)['ownerId'],oemCredential=str(config['cloudProfiles']['oem-delivery']['credential']),
                operationDirectory=str(records),permanentDelivery=dict(authorized=True,recoveryFirst=True,rootfsVersion='6.1.1-vision-camera.6',cameraVersion='0.1.2',perceptionVersion='0.1.1',assessmentVersion='0.1.1'),
                componentType='aos-vision-vm-1.0.0-main-qemuarm64-rootfs',version='6.1.1-vision-camera.6',deploymentId=c['rootDeployment'],readOnlySendReconciliation=True,
                vehicles=dict(test={k:item[k] for k in ('unitId','systemUid','unitSetId','nodeId')}))
            request['vehicles']['test']['nodeHardwareId']=item['cloud']['identity']['nodeHardwareId']
            def cloud(action='status'):
                p=subprocess.run([sdk[0],'-I','-B',str(records/'vision_permanent_component_cloud.py'),str(tooling)],input=json.dumps(dict(request,action=action)),capture_output=True,text=True,env=sdk_env,timeout=90)
                h.require(p.returncode==0 and len(p.stdout)<262144,'RECOVERY_SDK_UNAVAILABLE');value=json.loads(p.stdout)
                if not value.get('ok'):h.atomic(records/'cloud-failure.json',value)
                h.require(value.get('ok'),value.get('reason','RECOVERY_CLOUD_FAILED'));return value['data']
            end=time.monotonic()+75
            while True:
                before=cloud();h.atomic(records/'recovered-cloud-latest.json',before)
                if before['unit']['components'] and before['unit']['online_status']=='Online':break
                h.require(time.monotonic()<end,'RECOVERY_ROOT_CATALOG_NOT_REPORTED');time.sleep(2)
            request['componentTitle']=before['componentTitle']
            has6=any((row.get(k) or {}).get('version')=='6.1.1-vision-camera.6' for row in before['unit']['components'] for k in ('installed_component','pending_component'))
            if not has6:
                h.require(before.get('sameComponentSendRequests')==[],'RECOVERY_PREVIOUS_SEND_EFFECT_UNCERTAIN')
                h.require(c.get('automaticRedelivery') is True,'RECOVERY_AUTOMATIC_DELIVERY_REQUIRED')
                phase('stop-before-automatic-cohort-reentry',lambda:vm.execute('stop','test',timeout=150))
                end=time.monotonic()+45
                while True:
                    offline=cloud()
                    if offline['unit']['online_status']=='Offline':break
                    h.require(time.monotonic()<end,'RECOVERY_STOP_NOT_REPORTED');time.sleep(1)
                request['automaticRedelivery']=True
                result['cloudMutation']=True
                phase('same-offline-unit-automatic-group-reentry',lambda:cloud('automatic-redelivery'))
                active_update=True
                phase('normal-start-after-automatic-reentry',lambda:vm.execute('start','test',timeout=150))
            else:active_update=True
            end=time.monotonic()+420
            while time.monotonic()<end:
                try:native_state=guest('inspect');status=cloud()
                except (ValueError,subprocess.TimeoutExpired):time.sleep(2);continue
                h.atomic(records/'native-root-latest.json',native_state);h.atomic(records/'cloud-root-latest.json',status)
                if (native_state['rootfsVersion']=='6.1.1-vision-camera.6' and native_state['nativeRoot']['version']=='6.1.1-vision-camera.6'
                    and any(r['version']=='6.1.1-vision-camera.6' for r in native_state['rootCatalog'])
                    and any((row.get('installed_component') or {}).get('version')=='6.1.1-vision-camera.6' and not row.get('pending_component') for row in status['unit']['components'])):
                    active_update=False;break
                time.sleep(2)
            else:raise ValueError('RECOVERY_ROOT6_NATIVE_CLOUD_COMMIT_UNCONFIRMED')
            result.update(outcome='PASS_SAME_VISION_ROOT6_CATALOG_RECOVERY',sameVm=True,rootfsCloudConfirmed=True,rootfsRebuilt=False,uploadRepeated=False)
    except Exception as error:
        value=str(error);result.update(code=value if value.isupper() and len(value)<180 else type(error).__name__,failureLine=traceback.extract_tb(error.__traceback__)[-1].lineno)
    finally:
        if vm is not None:
            try:
                if active_update:result['cleanup']['activeUpdatePreservedForReconciliation']=True
                else:
                    with runtime_paths.installed_session(native):result['cleanup']['visionStopped']=vm.execute('stop','test',timeout=150)['vehicles']['test']['state']=='COMPLETED'
                result['cleanup']['retainedJournalsUnchanged']=all((p/JOURNAL).read_bytes()==raw for p,raw in retained.items())
            except Exception:result['cleanup']['visionStopped']=False
        result['seconds']=round(time.monotonic()-began,2)
        h.atomic(records/'result.json',result);print(json.dumps(result),flush=True)
    return 0 if result['outcome'].startswith('PASS_') else 1


def main():
    p=argparse.ArgumentParser();p.add_argument('--config',type=Path);p.add_argument('--worker',type=Path);p.add_argument('--resume-restored',action='store_true')
    p.add_argument('--resume-case',type=int,choices=(2,3),default=2);p.add_argument('--resume-send',action='store_true');p.add_argument('--rollout',action='store_true');p.add_argument('--rollout-case',type=int,choices=(5,6,7),default=5)
    p.add_argument('--automatic-redelivery',action='store_true');a=p.parse_args()
    if a.worker:return worker(a.worker)
    from vision_vm_campaign import configuration
    h.require(not a.rollout,'RECOVERY_CAMPAIGNS_FORBIDDEN')
    if a.automatic_redelivery:a.resume_send=True
    c=configuration(a.config);name='vision-catalog-recovery-08' if a.automatic_redelivery else ('vision-catalog-recovery-04' if a.resume_send else (('vision-catalog-recovery-%02d'%a.resume_case) if a.resume_restored else 'vision-catalog-recovery-01'));records=Path(c['records'])/name;remote=Path(c['remoteRoot'])/name
    h.require(not records.exists(),'RECOVERY_ATTEMPT_EXISTS_RECONCILE');records.mkdir(mode=0o700)
    here=Path(__file__).parent;files=[Path(__file__).resolve(),here/'vision_catalog_recovery_guest.py',here/'vision_permanent_component_cloud.py',here/'vision_automatic_delivery_cloud.py',here/'remote_harness.py',here.parent/'distribution/installation_inputs.py']
    context=dict(main=c['main'],remoteRoot=c['remoteRoot'],automaticRedelivery=a.automatic_redelivery,resumeSend=a.resume_send,resumeRestored=a.resume_restored,resumePrior='vision-catalog-recovery-%02d'%(a.resume_case-1),host=json.loads((Path(c['records'])/'vision-services-host-05/result.json').read_bytes()),
        rootDeployment=json.loads((Path(c['records'])/'permanent-rootfs-02/rootfs-upload.json').read_bytes())['facts']['deploymentId'],files={f.name:h.digest(f) for f in files})
    h.atomic(records/'context.json',context);h.remote(c['transport'],'umask 077\nmkdir '+shlex.quote(str(remote)),timeout=15)
    options=h.ssh_args(c['transport'])[1:-1];options.remove('-T');i=options.index('-b');options[i:i+2]=['-o','BindAddress='+options[i+1]]
    h.run(['/usr/bin/scp',*options,*map(str,files),str(records/'context.json'),c['transport']['user']+'@'+c['transport']['host']+':'+str(remote)+'/'],timeout=30)
    py=c['main']['packageRoot']+'/demo-artifacts/aosedge-sdv-demo/host-runtime/python/bin/python3.12'
    proc=subprocess.Popen(h.ssh_args(c['transport'])+[shlex.join([py,'-I','-B',str(remote/files[0].name),'--worker',str(remote/'context.json')])],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
    with (records/'progress.jsonl').open('x') as output:
        for line in proc.stdout:output.write(line);output.flush();print(line.strip(),flush=True)
    code=proc.wait(timeout=15);diagnostic=proc.stderr.read(8192)
    collect='import pathlib,json;p=pathlib.Path('+repr(str(remote))+');print(json.dumps({f.name:json.loads(f.read_bytes()) for f in p.glob("*.json") if f.name!="context.json" and f.stat().st_size<2097152}))'
    for name,value in json.loads(h.remote(c['transport'],shlex.join([py,'-I','-B','-c',collect]),timeout=20)).items():h.atomic(records/name,value)
    h.atomic(records/'transport.json',dict(exit=code,stderrPresent=bool(diagnostic)));return code


if __name__=='__main__':raise SystemExit(main())
