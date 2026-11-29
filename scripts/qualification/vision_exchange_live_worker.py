#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""One same-VM live measurement, with normal owners and an exact /run rollback."""
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
import remote_harness as h
from vision_services_soak import DisplayEvidenceCursor,clean_display
from vision_exchange_live_probe import stats

WINDOW=60
UNIT='af6d074a-6ce1-49ba-b613-0476e7b6d1b5'
VM='89273f16-4be0-4b22-b4cb-58d08533c8bc'
J=Path('.run/demo-current/journal.json')


def failcode(error):
    value=str(error)
    return value if re.fullmatch(r'[A-Z][A-Z0-9_:.=-]{1,130}',value) else type(error).__name__


def state(root):return json.loads((root/J).read_bytes())


def vacant(*args):
    p=subprocess.run(['/usr/sbin/lsof',*args],capture_output=True,timeout=6)
    return p.returncode==1 and not p.stdout and not p.stderr


def parking(native,driver=None,presenter=None):
    j=state(native);v=j['vehicles']['test'];source=j['source'];disk=native/v['overlay']
    commands={};comm={}
    for target,field in ((commands,'command'),(comm,'comm')):
        for row in subprocess.check_output(['/bin/ps','-axo','pid=,'+field+'='],text=True,timeout=5).splitlines():
            cols=row.strip().split(None,1)
            if len(cols)==2:target[int(cols[0])]=cols[1]
    def matches(command):
        if not command:return False
        suffix=shlex.join(command[1:]);return any(text.endswith(suffix) for text in commands.values())
    def feed(text):
        try:args=shlex.split(text.split(' -c ',1)[0]);return any(Path(v).name=='native_vision_feed.py' for v in args[1:])
        except ValueError:return False
    native_exe=source.get('runnerCommand') or [];native_exe=native_exe[native_exe.index('--keyboard-ui')+1] if '--keyboard-ui' in native_exe else None
    processes_absent=not any(matches(source.get(name)) for name in ('simulatorCommand','runnerCommand'))
    if driver is not None:processes_absent=processes_absent and not any(driver.live_process(source[name]) for name in ('simulatorCommand','runnerCommand'))
    return dict(sameVm=v['localVmId']==VM,sameUnit=v['unitId']==UNIT,vmStopped=v['runtime']['state']=='STOPPED',
        sourceStopped=source['state']=='STOPPED' and not source.get('operation') and not source.get('stopOperation'),
        diskPresent=disk.is_file() and not disk.is_symlink(),overlayHasNoOpenHandles=vacant('-t',str(disk)),
        ownedSourceAndCarlaAbsent=processes_absent,ownedNativeAbsent=native_exe not in comm.values(),
        ownedPresenterAbsent=not matches(presenter) and (driver is None or not presenter or not driver.live_process(presenter)),
        ownedQemuAbsent=not any(Path(vv).name=='qemu-system-aarch64' and (str(native) in commands.get(pid,'') or VM in commands.get(pid,'')) for pid,vv in comm.items()),
        ownedFeedAbsent=not any(str(native) in cmd and feed(cmd) for cmd in commands.values()),
        portsFree=all(vacant('-nP','-iTCP:'+str(port),'-sTCP:LISTEN','-t') for port in (2000,6443,16443,18000,18080,v['sshPort'])))


def guest(native,call):
    from aosedge_demo_orchestrator.vm import access_path
    from aosedge_demo_orchestrator.guest_access import ssh_command
    item=state(native)['vehicles']['test'];command=ssh_command(access_path(native,'test'),item['sshPort'],8)
    source='\n'.join((HERE/name).read_text() for name in ('vision_stage_guest.py','vision_collector_guest.py','vision_exchange_live_guest.py'))
    source+='\ntry:\n value='+call+'\n print(json.dumps(dict(ok=True,value=value)))\nexcept Exception as error:\n value=str(error);print(json.dumps(dict(ok=False,code=value if re.fullmatch("[A-Z][A-Z0-9_]{1,120}",value) else type(error).__name__)))\n'
    marker='EXCHANGE_SHORT_PRIVATE_CODE';h.require(marker not in source,'SHORT_GUEST_DELIMITER_CONFLICT')
    result=subprocess.run(command,input="python3 -I -B - <<'"+marker+"'\n"+source+'\n'+marker+'\n',capture_output=True,text=True,timeout=50)
    h.require(result.returncode==0 and len(result.stdout)<16000,'SHORT_GUEST_TRANSPORT_FAILED')
    row=json.loads(result.stdout);h.require(row['ok'],row.get('code','SHORT_GUEST_FAILED'));return row['value']


def owners(app,native):
    source=state(native)['source'];driver=app.source_service.driver
    found={k:driver.live_process(source[k]) for k in ('runnerCommand','simulatorCommand')}
    found['native']=driver.vision_ui_process(source)
    h.require(all(found.values()),'SHORT_SOURCE_OWNER_LOST');return found


def measured(app,native,display):
    first=owners(app,native);samples=[];started=time.monotonic();index=0
    while index<WINDOW:
        slot=started+index;time.sleep(max(0,slot-time.monotonic()))
        if time.monotonic()>=started+WINDOW:break
        h.require(not (HERE/'stop.request').exists(),'SHORT_OPERATOR_STOPPED')
        t0=time.monotonic();view=app.source_service.observe(guest=False,timeout=5);t1=time.monotonic()
        h.require(view.get('state')=='SELECTED_NOT_PROBED' and view.get('selectedVehicle')=='test' and not view.get('operation'),'SHORT_SOURCE_SELECTION_CHANGED')
        row=view['vision'];age=row['captureAgeMs']
        h.require(age is None or type(age) in (int,float) and math.isfinite(age) and 0<=age<=1000,'SHORT_API_AGE_INVALID')
        if t1<started+WINDOW:
            samples.append(dict(offsetMs=round((t0-started)*1000,2),readMs=round((t1-t0)*1000,3),state=row['state'],reason=row['reason'],
                ageMs=age,sequence=row['sequence'],cameraFrame=row['cameraFrame']))
        index=max(index+1,math.floor(t1-started)+1)
    time.sleep(max(0,started+WINDOW-time.monotonic()))
    actual=round(time.monotonic()-started,3)
    h.atomic(HERE/'host-age-samples.json',dict(requestedSeconds=WINDOW,actualSeconds=actual,rows=samples))
    clean_display(display,HERE)
    h.require(owners(app,native)==first,'SHORT_SOURCE_OWNER_RESTARTED')
    guest(native,'short_check()')
    available=[s for s in samples if s['state']=='AVAILABLE' and s['ageMs'] is not None]
    distinct={}
    for row in available:distinct.setdefault(row['sequence'],row['ageMs'])
    camera={row['cameraFrame'] for row in samples if row['cameraFrame'] is not None}
    h.require(len(samples)>=50 and len(camera)>1,'SHORT_LIVE_SAMPLES_INSUFFICIENT')
    return dict(actualSeconds=actual,samples=len(samples),available=len(available),distinctAvailable=len(distinct),
        advancingCamera=len(camera)>1,resultStale=sum(s['reason']=='RESULT_STALE' for s in samples),
        availableAtLeast750Ms=sum(s['ageMs']>=750 for s in available),availableAge=stats([s['ageMs'] for s in available]),
        distinctAvailableAge=stats(list(distinct.values())),statusRead=stats([s['readMs'] for s in samples]),
        stateCounts={key:sum(s['state']==key for s in samples) for key in ('AVAILABLE','UNAVAILABLE','WARMING','INCOMPATIBLE')})


def run():
    c=json.loads((HERE/'context.json').read_bytes());lanes=c.get('methodSlots') is True;product=c.get('unforcedProduct') is True
    private_runtime=lanes or product
    result=dict(outcome='NOT_COMPLETE',acceptanceClaimed=False,
        noBuild=not private_runtime,noSoak=True,securityGate='OPEN_PREVIOUS_UI_AVC',cleanup={})
    native=Path.home()/'SDV-Vision-Camera-Image-Lab-Data';initial=state(native);disk=native/initial['vehicles']['test']['overlay']
    stamp=disk.stat();retained={};vm=app=awake=presenter_server=presenter_thread=workspace=clock=None
    vm_attempted=source_attempted=projection_attempted=armed=False;presenter_command=None
    temporary=runtime=lane_trace=stock_runtime=stock_runtime_pin=candidate_camera=None
    def phase(name,fn):
        h.atomic(HERE/'progress.json',dict(stage=name,state='RUNNING'));result['lastPhase']=name
        return fn()
    def check_attempt(name,fn):
        try:result['cleanup'][name]=bool(fn())
        except Exception as error:result['cleanup'][name]=False;result.setdefault('cleanupErrors',{})[name]=failcode(error)
    try:
        h.require(subprocess.check_output(['/usr/sbin/sysctl','-n','hw.model'],text=True,timeout=5).strip()=='Mac16,8','SHORT_M4_REQUIRED')
        h.require(not re.search('CGSSessionScreenIsLocked[^\r\n]{0,16}Yes',subprocess.check_output(['/usr/sbin/ioreg','-n','Root','-d1'],text=True,timeout=5)),'SHORT_M4_DESKTOP_LOCKED')
        h.require(all(h.digest(HERE/name)==pin for name,pin in c['files'].items()),'SHORT_INPUT_PIN_CHANGED')
        package=Path(c['packageRoot']);bundle=Path(c['bundle'])
        phase('VERIFY_SIGNED_HOST',lambda:subprocess.run(['/usr/bin/codesign','--verify','--deep','--strict','-R','=identifier "org.aosedge.sdvlab.vision.bootstrap" and anchor apple generic and certificate leaf[subject.OU] = "3NF57VKB3V"',str(bundle)],check=True,capture_output=True,timeout=120))
        sys.path.insert(0,str(package/'aosedge-sdv-demo/apps/demo-orchestrator/src'))
        import aosedge_demo_orchestrator
        from aosedge_demo_orchestrator import runtime_paths
        aosedge_demo_orchestrator.__path__.insert(0,str(bundle/'Contents/Resources/tooling/aosedge-sdv-demo/apps/demo-orchestrator/src/aosedge_demo_orchestrator'))
        from aosedge_demo_orchestrator import vision_bootstrap as v,presenter,vision_presenter
        from aosedge_demo_orchestrator.environment import EnvironmentService
        from aosedge_demo_orchestrator.vm import VMService
        from aosedge_demo_orchestrator.application import DemoOrchestrator
        from aosedge_demo_orchestrator.workspace import WorkspaceService
        bootstrap=v.verify(bundle,c['baseManifest']);catalog=v.SignedVisionCatalog(bootstrap)
        h.require(bootstrap.manifest_sha256==c['hostManifest'] and catalog.vision_native_display,'SHORT_SIGNED_HOST_MISMATCH')
        h.require(all(parking(native).values()) and not initial.get('currentVehicle'),'SHORT_IDLE_VISION_REQUIRED')
        retained={Path.home()/name:(Path.home()/name/J).read_bytes() for name in v.RETAINED_INSTANCE_NAMES}
        if private_runtime:
            expected_case='vision-exchange-live-product-01' if product else 'vision-exchange-live-lanes-01'
            h.require(HERE.name==expected_case and os.environ.get('SDV_VISION_LANES_TRACE') is None,'LANES_RUNTIME_SCOPE_INVALID')
            stock_runtime=catalog.source_assets()['runtime'];stock_runtime_pin=h.digest(stock_runtime)
            base=HERE.parent.parent/'.tmp';info=base.stat()
            h.require(base.is_dir() and not base.is_symlink() and info.st_uid==os.getuid() and info.st_mode&0o777==0o700,'LANES_SCRATCH_UNSAFE')
            staged=HERE/'carla-ego-runtime'
            h.require(staged.is_file() and not staged.is_symlink() and h.digest(staged)==c['files'][staged.name], 'LANES_STAGED_RUNTIME_INVALID')
            temporary=Path(tempfile.mkdtemp(prefix='vp' if product else 'vl',dir=base))
            runtime=temporary/staged.name;staged.rename(runtime);runtime.chmod(0o500)
            h.require(stock_runtime_pin!=h.digest(runtime),'LANES_STOCK_RUNTIME_USED')
            signed=subprocess.run(['/usr/bin/codesign','--verify','--strict',str(runtime)],capture_output=True,timeout=10)
            h.require(signed.returncode==0,'LANES_EXECUTABLE_SIGNATURE_INVALID')
            if lanes:
                lane_trace=temporary/'lane-trace.jsonl';lane_trace.touch(mode=0o600,exist_ok=False)
                os.environ['SDV_VISION_LANES_TRACE']=str(lane_trace)
            if product:
                source=HERE/'camera-access';candidate_camera=temporary/source.name
                h.require(source.is_file() and not source.is_symlink() and h.digest(source)==c['files'][source.name],'PRODUCT_CAMERA_COPY_INVALID')
                source.rename(candidate_camera);candidate_camera.chmod(0o400)
                result.update(builds=['Gateway','Camera Access'],injectedDelayMs=0)
            class PrivateRuntimeCatalog(v.SignedVisionCatalog):
                def source_assets(self):
                    assets=super().source_assets()
                    h.require(assets['runtime']==stock_runtime,'LANES_SIGNED_SELECTION_CHANGED')
                    return dict(assets,runtime=runtime)
            catalog=PrivateRuntimeCatalog(bootstrap)
            result['temporaryRuntimeOnly']=True
        awake=subprocess.Popen(['/usr/bin/caffeinate','-d','-i','-w',str(os.getpid())],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        with runtime_paths.installed_session(native):
            env=EnvironmentService(catalog=catalog,vm_profile=v.VM_PROFILE);vm=VMService(env)
            app=DemoOrchestrator(environment_service=env,vm_service=vm);workspace=WorkspaceService(env,app.source_service.driver)
            vm_attempted=True
            started=phase('START_RETAINED_VM',lambda:vm.execute('start','test',timeout=150))
            h.require(started['vehicles']['test']['state']=='COMPLETED','SHORT_VM_START_NOT_CONFIRMED')
            projection_attempted=True
            expression='short_prepare(bytes.fromhex(%r),%r,bytes.fromhex(%r),%r,%r)'%((HERE/'stage-launcher').read_bytes().hex(),c['files']['stage-launcher'],
                (HERE/'probe.py').read_bytes().hex(),c['files']['probe.py'],c['stockModulePins'])
            if product:
                expression=expression.replace('short_prepare(','short_prepare_product(',1)[:-1]+',bytes.fromhex(%r),%r,%r)'%(
                    candidate_camera.read_bytes().hex(),c['files']['camera-access'],c['stockCameraEntrySha256'])
            prep=phase('PROJECT_EXCHANGE_ONLY',lambda:guest(native,expression));h.atomic(HERE/'guest-prepare.json',prep)
            h.require(all(prep.values()),'SHORT_PROJECTION_UNCONFIRMED')
            presenter_server=presenter.make_server(vision_presenter.assets(HERE/'assets'),address=('127.0.0.1',18080),
                reader=vision_presenter.VisionReader(app.source_service),vision_only=True)
            presenter_thread=threading.Thread(target=presenter_server.serve_forever,daemon=True);presenter_thread.start()
            source_attempted=True
            phase('START_EXISTING_SIGNED_SOURCE',lambda:app.source_service.simulation('start',target='test'))
            if private_runtime:
                from vision_exchange_live_lanes_measure import runtime_owner
                live_runtime_pid=runtime_owner(runtime);result['temporaryRuntimeOwned']=True
            presenter_command=workspace.configuration()['presenterCommand']
            phase('ATTACH_RETAINED_TEST',app.source_service.initialize_test)
            phase('START_LIVE_CAMERA_AND_EXCHANGE',lambda:app.source_service.camera_ingress('start'))
            h.atomic(HERE/'progress.json',dict(stage='WAIT_FIRST_AVAILABLE',state='RUNNING'))
            display=DisplayEvidenceCursor(native/state(native)['source']['runDirectory']/'events.jsonl')
            deadline=time.monotonic()+90
            while True:
                if (HERE/'stop.request').exists():raise h.Error('SHORT_OPERATOR_STOPPED')
                view=app.source_service.observe(guest=False,timeout=5).get('vision') or {}
                if view.get('state')=='AVAILABLE' and view.get('captureAgeMs') is not None:break
                h.require(time.monotonic()<deadline,'SHORT_INITIAL_RESULT_NOT_AVAILABLE');time.sleep(1)
            clean_display(display,HERE)
            if c.get('delay300') and not lanes:
                from aosedge_demo_orchestrator.vm import access_path
                from aosedge_demo_orchestrator.guest_access import ssh_command
                from vision_exchange_delay_age import Clock
                item=state(native)['vehicles']['test'];clock=Clock(ssh_command(access_path(native,'test'),item['sshPort'],8))
                phase('OPEN_BOUNDED_CLOCK_CHANNEL',clock.open)
            t0=time.monotonic_ns();arm=phase('ARM_NUMERIC_WINDOW',lambda:guest(native,'short_arm()'));t1=time.monotonic_ns()
            armed=arm['signalSentOnce'];h.atomic(HERE/'guest-arm.json',dict(arm,hostCommandIntervalMs=round((t1-t0)/1e6,3)))
            if product:
                from vision_exchange_live_lanes_measure import measure
                first=owners(app,native)
                result['host']=phase('LIVE_30S_PRODUCT_NO_DELAY',lambda:measure(app,native,HERE,seconds=30,include_result_frame=True))
                clean_display(display,HERE)
                h.require(owners(app,native)==first and runtime_owner(runtime)==live_runtime_pid,'PRODUCT_LIVE_OWNER_RESTARTED')
                guest(native,'short_check()')
            elif lanes:
                from vision_exchange_live_lanes_measure import measure,trace
                first=owners(app,native)
                result['host']=phase('LIVE_27S_SHARED_AND_SPLIT_300MS',lambda:measure(app,native,HERE))
                clean_display(display,HERE)
                h.require(owners(app,native)==first and runtime_owner(runtime)==live_runtime_pid,'LANES_LIVE_OWNER_RESTARTED')
                guest(native,'short_check()')
                evidence=trace(lane_trace);h.atomic(HERE/'gateway-lanes.json',evidence)
            elif c.get('delay300'):
                from vision_exchange_delay_age import measure
                first=owners(app,native)
                result['host']=phase('LIVE_MEASUREMENT_ONE_300MS_DELAY',lambda:measure(app,native,arm,clock,HERE))
                clean_display(display,HERE)
                h.require(owners(app,native)==first,'SHORT_SOURCE_OWNER_RESTARTED')
                guest(native,'short_check()')
            else:result['host']=phase('LIVE_MEASUREMENT_60_SECONDS',lambda:measured(app,native,display))
    except Exception as error:
        result.update(code=failcode(error),failureLine=traceback.extract_tb(error.__traceback__)[-1].lineno)
    finally:
        h.atomic(HERE/'progress.json',dict(stage='NORMAL_STOP_AND_STOCK_RESTORE',state='RUNNING'))
        if clock is not None:check_attempt('clockSshExited',clock.close)
        if presenter_server is not None:
            def stop_server():
                presenter_server.shutdown();presenter_thread.join(5);presenter_server.server_close();return not presenter_thread.is_alive()
            check_attempt('presenterServerStopped',stop_server)
        if vm_attempted:
            with runtime_paths.installed_session(native):
                if source_attempted:
                    def stop_workspace():
                        workspace.execute('close')
                        cmd=presenter_command or workspace.configuration()['presenterCommand']
                        return not app.source_service.driver.live_process(cmd)
                    check_attempt('presenterClosed',stop_workspace)
                    check_attempt('sourceStopped',lambda:app.source_service.simulation('stop',target='test')['state']=='STOPPED')
                if armed:
                    try:
                        observed=guest(native,'short_collect()');h.atomic(HERE/'guest-summary.json',observed)
                        result['guest']=observed
                        s=observed['summary']
                        h.require(observed['scopedAvcDenials']==0 and observed['selinuxEnforcing'],'SHORT_NEW_SCOPED_AVC')
                        if product:
                            from vision_exchange_live_lanes_measure import publication_order
                            if result.get('host'):
                                capture=json.loads((HERE/'host-age-samples.json').read_bytes())
                                result['publicationOrder']=publication_order(s,capture['rows'])
                                h.atomic(HERE/'publication-order.json',result['publicationOrder'])
                        elif lanes:
                            from vision_exchange_live_lanes_measure import reconcile,trace
                            evidence=trace(lane_trace)
                            h.atomic(HERE/'gateway-lanes.json',evidence)
                            if result.get('host'):
                                capture=json.loads((HERE/'host-age-samples.json').read_bytes())
                                result['comparison']=reconcile(evidence,s['lanePhases'],capture['rows'])
                                h.atomic(HERE/'lane-comparison.json',result['comparison'])
                        else:
                            h.require(s['recordedSeconds']==WINDOW and not s['overflow'] and s['gateway']['GET']['n']>0
                                and s['gateway']['POST']['http2xx']>0 and s['latestStates']['RESULT']>0,'SHORT_GUEST_WINDOW_INCOMPLETE')
                        if c.get('delay300') and not lanes:
                            from vision_exchange_delay_age import correlate
                            capture=json.loads((HERE/'host-age-samples.json').read_bytes());stimulus=s['stimulus']
                            correlated=correlate(stimulus,capture['rows'],capture['clock']);result['delayAge']=correlated
                            h.atomic(HERE/'delay-age.json',correlated)
                            h.require(stimulus['state']=='COMPLETE' and stimulus['attempts']==1
                                and 300<=stimulus['actualDelayMs']<=350,'DELAY_EXACT_STIMULUS_NOT_CONFIRMED')
                            h.require(stimulus['states']['RESULT']>=1,'DELAY_READY_LATEST_DID_NOT_COMPLETE_IN_WINDOW')
                            h.require(correlated['clockAligned'] and correlated['inside']['samples']>=1,'DELAY_AGE_NOT_SAMPLED_IN_WINDOW')
                            if c.get('profileFrame'):
                                traced=s['frameProfile']
                                h.require(traced['exactFrameJoined'],'FRAME_PROFILE_NOT_FULLY_JOINED')
                    except Exception as error:result.setdefault('code',failcode(error))
                if projection_attempted:
                    def restore():
                        row=guest(native,'short_restore_product()' if product else 'short_restore()');h.atomic(HERE/'guest-restored.json',row);return all(row.values())
                    check_attempt('stockExchangeRestored',restore)
                check_attempt('visionStopped',lambda:vm.execute('stop','test',timeout=150)['vehicles']['test']['state']=='COMPLETED')
        if awake is not None:
            def stop_awake():awake.terminate();awake.wait(timeout=5);return awake.poll() is not None
            check_attempt('awakeExited',stop_awake)
        if retained:check_attempt('retainedJournalsByteEqual',lambda:all((p/J).read_bytes()==raw for p,raw in retained.items()))
        if private_runtime and temporary is not None:
            def remove_runtime():
                os.environ.pop('SDV_VISION_LANES_TRACE',None)
                comm=subprocess.check_output(['/bin/ps','-axo','comm='],text=True,timeout=5).splitlines()
                h.require(temporary.parent==HERE.parent.parent/'.tmp' and temporary.name.startswith('vp' if product else 'vl')
                    and not temporary.is_symlink() and runtime not in map(Path,comm)
                    and vacant('-t','+D',str(temporary)),'LANES_TEMPORARY_FILES_IN_USE')
                shutil.rmtree(temporary);return not temporary.exists() and not (HERE/'carla-ego-runtime').exists() and (not product or not (HERE/'camera-access').exists())
            check_attempt('temporaryRuntimeRemoved',remove_runtime)
            check_attempt('signedRuntimeUnchanged',lambda:h.digest(stock_runtime)==stock_runtime_pin)
        try:
            after=parking(native,app.source_service.driver if app is not None else None,presenter_command);now=disk.stat()
            after['sameDiskInodeAndDevice']=(stamp.st_ino,stamp.st_dev)==(now.st_ino,now.st_dev)
            result['independentStop']=after;result['cleanup']['independentStop']=all(after.values())
        except Exception as error:result['cleanup']['independentStop']=False;result.setdefault('cleanupErrors',{})['independentStop']=failcode(error)
        if not result.get('code') and result.get('host') and result.get('guest') and all(result['cleanup'].values()) and (
            not lanes or result.get('comparison')) and (not product or result.get('publicationOrder')):
            result['outcome']='LIVE_SHORT_MEASUREMENT_COMPLETE'
        h.atomic(HERE/'result.json',result)


if __name__=='__main__':run()
