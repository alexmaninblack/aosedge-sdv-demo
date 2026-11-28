#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""One M1 Vision campaign entry; currently the early camera profile only."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import selectors
import subprocess
import sys
import time
from uuid import UUID
import urllib.request

import campaign
import journey as j
import remote_harness as h
from vision_camera import WHEELS

HERE=Path(__file__).resolve().parent


def fixed(error):
    value=str(error)
    return value if value.isupper() and value.replace('_','').isalnum() else type(error).__name__


def presenter_session(read):
    """Read the real session; preparing a made-up operation is not a read API."""
    value=read('''import json,urllib.request
from uuid import UUID
request=urllib.request.Request('http://127.0.0.1:18080/api/presenter/operations',headers={'Origin':'http://127.0.0.1:18080'})
with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request,timeout=5) as response:
 value=json.load(response)
assert not value.get('active') and not value.get('uncertain'),'PRESENTER_OPERATION_PENDING'
assert str(UUID(value['sessionId']))==value['sessionId'],'PRESENTER_SESSION_INVALID'
print(json.dumps(dict(sessionId=value['sessionId'])))
''')
    h.require(str(UUID(value['sessionId']))==value['sessionId'],'PRESENTER_SESSION_INVALID')
    return value['sessionId']


def native_name(label):
    value='native-ui-live-20261029-'+label.replace('-','')
    h.require(re.fullmatch(r'native-ui-live-\d{8}(?:-[a-z0-9]+)?',value),'CAMERA_NATIVE_NAME_INVALID')
    return value


def native_inputs(build,label):
    from native_ui_live import SIGNER,BUNDLE
    name=native_name(label)
    receipt=h.parse((build/'build-receipt.json').read_bytes())
    rows=[r for r in receipt['apps'] if r['bundleId']==BUNDLE]
    h.require(len(rows)==1 and receipt['signatureIdentity']==SIGNER,'CAMERA_NATIVE_BUILD_INVALID')
    row=rows[0]
    h.require(row['app']=='Native UI Runner.app' and row['executable']=='NativeUIRunner'
              and h.digest(build/row['app']/'Contents/MacOS'/row['executable'])==row['sha256'],
              'CAMERA_NATIVE_BUILD_CHANGED')
    return dict(runId=name,executableSha256=row['sha256'])


def progress_frames(pending,chunk):
    """Drain every complete line, including multiple events from one read."""
    lines=(pending+chunk).split(b'\n')
    pending=lines.pop()
    h.require(len(pending)<16384 and all(len(line)<16384 for line in lines),'CAMERA_PROGRESS_LIMIT')
    rows=[]
    for line in lines:
        try:value=json.loads(line)
        except (json.JSONDecodeError,UnicodeDecodeError):continue
        if isinstance(value,dict):rows.append(value)
    return pending,rows


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--profile',choices=['camera','optimize','profiling','feasibility','feasibility-recovery','feasibility-metal','startup-feasibility','scene-geometry'],required=True)
    parser.add_argument('--plan',type=Path,required=True)
    args=parser.parse_args()
    plan=h.parse(h.unlinked(args.plan).read_bytes())
    t,_=h.configuration(Path(plan['transport']))
    c=j.configuration(Path(plan['journey']),t['user'])
    if 'retainedTest' in plan:
        h.require(str(UUID(plan['retainedTest']))==plan['retainedTest'],'CAMERA_TEST_PIN_INVALID')
        c=dict(c,retainedTest=plan['retainedTest'])
    h.require(bool(c.get('retainedTest')),'RETAINED_TEST_REQUIRED')
    root=h.unlinked(Path(plan['records']))
    h.require('/.local/remote-qualification/' in str(root) and not root.exists(),'NEW_CAMERA_RECORDS_REQUIRED')
    root.mkdir(mode=0o700,parents=True)
    c=dict(c,records=str(root/'actions'))
    remote=Path('/Users')/t['user']/'SDV-Qualification'/('vision-camera-'+root.name)
    resume=plan.get('resumeFrom')
    if resume:
        previous=h.unlinked(Path(resume))
        old=h.parse((previous/'report.json').read_bytes())
        handoff=h.parse((previous/'handoff.json').read_bytes())
        h.require(old['outcome']=='NOT_COMPLETE' and old['cleanupConfirmed'] is False
                  and handoff['retainedTest']==c['retainedTest']
                  and handoff['candidate']==c['manifestSha256']
                  and handoff['camera']=='NOT_RUN','CAMERA_RESUME_SCOPE_CHANGED')
        remote=Path(old['remoteRoot'])
        h.require(remote.parent==Path('/Users')/t['user']/'SDV-Qualification'
                  and remote.name=='vision-camera-'+previous.name,'CAMERA_RESUME_ROOT_CHANGED')
    tools=Path(plan.get('probeToolsFrom',str(remote)))
    h.require(tools.parent==Path('/Users')/t['user']/'SDV-Qualification'
              and tools.name.startswith('vision-camera-'),'CAMERA_TOOLS_ROOT_INVALID')
    tools_python=tools/'tools/bin/python'
    lease=os.open(root.parent/'vision-camera.lock',os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600)
    fcntl.flock(lease,fcntl.LOCK_EX|fcntl.LOCK_NB)
    steps=[];started=time.monotonic();prepared=False;closed=False;failure=None;camera=None;media=None
    mounted_here=False;native=None
    context=dict(runId=c['retainedTest'])
    def stage(name,action):
        begin=time.monotonic();h.atomic(root/(name+'.intent.json'),dict(stage=name,at=h.utc()))
        print(json.dumps(dict(stage=name,state='STARTED')),flush=True)
        value=action()
        row=dict(stage=name,state='COMPLETE',seconds=round(time.monotonic()-begin,3),facts=value)
        steps.append(row);h.atomic(root/(name+'.result.json'),row)
        print(json.dumps({k:row[k] for k in ('stage','state','seconds')}),flush=True)
        return value
    def remote_python(code,timeout=30):
        return h.parse(h.remote(t,'/opt/homebrew/bin/python3.12 -I -B - <<\'CAMERA_PREFLIGHT\'\n'+code+'\nCAMERA_PREFLIGHT',timeout=timeout))
    def scp_options():
        options=h.ssh_args(t)[1:-1];options.remove('-T');i=options.index('-b')
        options[i:i+2]=['-o','BindAddress='+options[i+1]]
        return options
    try:
        stage('native-inputs',lambda:native_inputs(Path(plan['nativeBuild']),root.name))
        def preflight():
            value=remote_python('EXPECTED_MODEL='+repr(t['model'])+'\nREMOTE='+repr(str(remote))+'\nRESUME='+repr(bool(resume))+'''\nimport json,os,pathlib,subprocess,socket,platform
from pathlib import Path
root=Path.home()
state=subprocess.run(['/usr/sbin/ioreg','-n','Root','-d1'],capture_output=True,text=True,timeout=5).stdout
assert '"CGSSessionScreenIsLocked"=Yes' not in state,'TARGET_DESKTOP_LOCKED'
assert '"kCGSSessionOnConsoleKey"=Yes' in state,'TARGET_DESKTOP_UNAVAILABLE'
assert platform.machine()=='arm64','TARGET_ARCHITECTURE_CHANGED'
model=subprocess.check_output(['/usr/sbin/sysctl','-n','hw.model'],text=True).strip()
assert model==EXPECTED_MODEL,'TARGET_MODEL_CHANGED'
free=__import__('shutil').disk_usage(root).free
assert free>5*1024**3,'PROBE_CAPACITY_INSUFFICIENT'
for port in (18080,18600,2000):
 with socket.socket() as s:
  s.settimeout(.2)
  assert (s.connect_ex(('127.0.0.1',port))==0)==RESUME,'RUNTIME_OWNER_STATE_CHANGED'
assert Path(REMOTE).exists()==RESUME,'REMOTE_CAMERA_RECORDS_CHANGED'
network=subprocess.run(['/usr/bin/curl','--max-time','5','-s','-o','/dev/null','-w','%{http_code}','https://aoscloud.io'],capture_output=True,text=True)
assert network.returncode==0 and network.stdout in ('200','301','302'),'M1_INTERNET_REQUIRED'
print(json.dumps(dict(arch='arm64',model=model,freeBytes=free,desktop='UNLOCKED',owners='RETAINED' if RESUME else 'ABSENT',internet='AVAILABLE')))
''')
            return value
        stage('preflight',preflight)
        if args.profile in ('startup-feasibility','feasibility-metal','scene-geometry'):
            from vision_render_startup import remote_class,CASES
            worker=remote_class()(t,c,root=remote,validation_off=args.profile=='feasibility-metal',plain=args.profile=='scene-geometry')
        else:worker=j.Remote(t,c)
        def read_binding():
            value=worker(dict(id='retained-test',kind='observe',args=dict(query='retained-test'),timeout=25),
                         'observe',context,str(__import__('uuid').uuid4()))
            h.require(value['outcome']=='PASS',value['code']);return value['facts']
        stage('retained-binding',read_binding)
        def prepare_tools():
            q=shlex.quote
            if resume or tools!=remote:
                if not resume:
                    h.remote(t,'set -eu\numask 077\nmkdir '+q(str(remote))+'\nmkdir '+q(str(remote/'evidence')),timeout=10)
                value=h.parse(h.remote(t,q(str(tools_python))+" -I -B -c "+q(
                    'import importlib.metadata as m,json; print(json.dumps({p:m.version(p) for p in ("Pillow","psutil","pygame")}))'),timeout=10))
                h.require(value=={'Pillow':'13.0.0','psutil':'7.2.2','pygame':'2.6.1'},'RETAINED_PROBE_TOOLS_CHANGED')
                return dict(isolatedTools=True,reused=True,installedRuntimeChanged=False,dependencies=value)
            cache=root.parent/'probe-inputs';cache.mkdir(mode=0o700,exist_ok=True)
            for name,url,sha,size in WHEELS:
                path=cache/name
                if path.exists():
                    h.require(path.stat().st_size==size and h.digest(path)==sha,'PROBE_WHEEL_CACHE_CHANGED')
                else:
                    print(json.dumps(dict(stage='probe-tools',artifact=name,bytes=size,state='ACQUIRING')),flush=True)
                    with urllib.request.urlopen(url+name,timeout=25) as response:
                        data=response.read(size+1)
                    h.require(len(data)==size and hashlib.sha256(data).hexdigest()==sha,'PROBE_WHEEL_CHANGED')
                    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
                    with os.fdopen(fd,'wb') as stream:stream.write(data)
            h.remote(t,'set -eu\numask 077\nmkdir '+q(str(remote))+'\nmkdir '+q(str(remote/'evidence'))+'\n'+
                     'mkdir '+q(str(remote/'wheels'))+'\n'+
                     '/opt/homebrew/bin/python3.12 -m venv '+q(str(remote/'tools'))+'\n',timeout=30)
            subprocess.run(['/usr/bin/scp',*scp_options(),*[str(cache/w[0]) for w in WHEELS],
                            t['user']+'@'+t['host']+':'+str(remote/'wheels')+'/'],check=True,timeout=45,stdout=subprocess.DEVNULL)
            verify='import hashlib,pathlib\nr=pathlib.Path('+repr(str(remote/'wheels'))+')\n'
            for name,_,sha,size in WHEELS:
                verify+='p=r/'+repr(name)+'; assert p.stat().st_size=='+str(size)+' and hashlib.sha256(p.read_bytes()).hexdigest()=='+repr(sha)+',"PROBE_WHEEL_TRANSFER_CHANGED"\n'
            remote_python(verify+'print("{}")')
            h.remote(t,
                     q(str(remote/'tools/bin/python'))+' -I -m pip --isolated install --disable-pip-version-check '+
                     '--only-binary=:all: --no-deps --no-cache-dir --no-index --find-links '+
                     q(str(remote/'wheels'))+' Pillow==13.0.0 psutil==7.2.2 pygame==2.6.1 >/dev/null\n',timeout=30)
            return dict(isolatedTools=True,installedRuntimeChanged=False,dependencies={'Pillow':'13.0.0','psutil':'7.2.2','pygame':'2.6.1'})
        stage('probe-tools',prepare_tools)
        if args.profile=='startup-feasibility':
            stage('startup-settings-directory',lambda:dict(created=h.remote(t,
                'mkdir '+shlex.quote(str(remote/'startup-settings')),timeout=10)==''))
        # Bind only existing verified media; mount/signature checks do not reinstall it.
        media=campaign.Media(t,c,campaign.media_input(Path(plan['dmg']),c,plan['remoteDmg'],t['user']))
        mounted_here=not media.attached()
        stage('media',media.mount)
        with h.Journal(root/'actions',j.identity(c,t)) as journal:
            runner=j.Runner(journal,worker,emit=lambda row:print(row,flush=True))
            def step(name,kind,args=None,timeout=180):
                row=runner.run_step(dict(id=name,kind=kind,args=args or {},timeout=timeout),context)
                h.require(row['outcome']=='PASS',row['code'])
                return dict(code=row['code'],seconds=row['durationSeconds'])
            prepared=True
            if resume:
                def guest_time():
                    request=dict(config=c,args={},kind='observe',phase='observe',
                                 requestId=str(__import__('uuid').uuid4()),expectedRun=c['retainedTest'])
                    program=j.WORKER.read_text()+'\nREQUEST='+repr(request)+'''
w=Worker(REQUEST)
with w.imports():
 state=w.binding(); w.idle()
 from aosedge_demo_orchestrator.models import OperationRequest,VehicleTarget
 raw=w.app.execute(OperationRequest('vm','sync-time',target=VehicleTarget.TEST)).to_dict()
 data=raw.get('data') or {}
 print(json.dumps(dict(state=raw['state'],readiness=data.get('state'),skewBoundSeconds=data.get('skewBoundSeconds'))))
'''
                    python=c['packageRoot']+'/demo-artifacts/aosedge-sdv-demo/host-runtime/python/bin/python3.12'
                    value=h.parse(h.remote(t,shlex.quote(python)+" -I -B - <<'CAMERA_NATIVE_TIME'\n"+program+'\nCAMERA_NATIVE_TIME',timeout=35))
                    h.require(value['state']=='COMPLETED' and value['readiness']=='READY','NATIVE_TIME_SYNC_UNCONFIRMED')
                    return value
                stage('guest-time',guest_time)
            else:
                stage('presenter',lambda:step('presenter','presenter-start',timeout=90))
                stage('controller',lambda:step('controller','presenter',dict(action='start-demo'),timeout=360))
                stage('simulation',lambda:step('simulation',
                    'restore' if args.profile in ('startup-feasibility','feasibility-metal','scene-geometry') else 'presenter',
                    dict(owner='source') if args.profile in ('startup-feasibility','feasibility-metal','scene-geometry') else dict(action='start-simulation'),timeout=360))
            stage('connect',lambda:step('connect','presenter',dict(action='connect-test'),timeout=360))
            stage('road-position',lambda:step('road-position','control',dict(action='return-to-road'),timeout=90))
        def autopilot():
            nonlocal native
            from native_ui_live import Live
            session=presenter_session(remote_python)
            native=Live(t,c,c['retainedTest'],Path(plan['nativeBuild']),root,
                        native_name(root.name+('-'+worker.case if args.profile=='startup-feasibility' else '')),scenario='moving-sota')
            return native(dict(schemaVersion=1,stage='moving-sota-autopilot',action='Autopilot',
                               test=c['retainedTest'],sessionId=session,state='WAITING_FOR_UI_CLICK'))
        if args.profile=='camera':stage('autopilot',autopilot)
        def upload(profile):
            options=h.ssh_args(t)[1:-1];options.remove('-T');i=options.index('-b');options[i:i+2]=['-o','BindAddress='+options[i+1]]
            files=[HERE/'vision_camera.py',HERE/'vision_camera_worker.py',HERE/'vision_profile.py']
            if args.profile in ('feasibility','feasibility-recovery','feasibility-metal','startup-feasibility','scene-geometry'):
                files += [HERE/'vision_render.py',HERE/'vision_render_startup.py',HERE.parent/'distribution/build_scratch.py']
            if args.profile=='scene-geometry':files += [HERE/'vision_scene.py']
            subprocess.run(['/usr/bin/scp',*options,*map(str,files),t['user']+'@'+t['host']+':'+str(remote)+'/'],
                           check=True,timeout=20,stdout=subprocess.DEVNULL)
            evidence=remote/('evidence' if profile=='camera' else profile)
            if profile!='camera':
                h.remote(t,'mkdir '+shlex.quote(str(evidence)),timeout=10)
            data=dict(packageRoot=c['packageRoot'],instanceRoot=c['instanceRoot'],manifestSha256=c['manifestSha256'],
                      retainedTest=c['retainedTest'],output=str(evidence),profile=profile)
            if args.profile=='startup-feasibility':
                data.update(profile='startup-'+profile.rsplit('-',1)[-1],renderCase=worker.case,
                            startupCsv=str(remote/'startup-settings'/(worker.case+'.csv')))
            if args.profile=='feasibility-metal':data['expectedMetalDebugLevel']=0
            if profile=='render-scene-restored-static':
                old=h.parse((root/'render-scene-static-scene-settings.json').read_bytes())
                data.update(sceneRestoreCounts=old['baselineCounts'],scenePreviousPid=old['carlaPid'])
            # A private context has paths and exact Test identity, never credentials.
            h.atomic(root/'context.json',data)
            subprocess.run(['/usr/bin/scp',*options,str(root/'context.json'),
                            t['user']+'@'+t['host']+':'+str(remote/'context.json')],check=True,timeout=20,stdout=subprocess.DEVNULL)
            return dict(remoteRoot=str(remote),sourceSha256={p.name:h.digest(p) for p in files})
        def camera_run(profile):
            nonlocal camera
            command=(shlex.quote(str(tools_python))+' -I -B -c '+shlex.quote(
                'import sys;sys.path.insert(0,'+repr(str(remote))+');import vision_camera_worker;vision_camera_worker.main()')+
                ' --context '+shlex.quote(str(remote/'context.json')))
            camera=subprocess.Popen(h.ssh_args(t)+[command],stdout=subprocess.PIPE,stderr=subprocess.PIPE,bufsize=0)
            deadline=time.monotonic()+(900 if args.profile in ('feasibility','feasibility-recovery','feasibility-metal','startup-feasibility') else 600)
            pending=b'';stderr_bytes=0
            with selectors.DefaultSelector() as ready:
                ready.register(camera.stdout,selectors.EVENT_READ,'stdout')
                ready.register(camera.stderr,selectors.EVENT_READ,'stderr')
                while ready.get_map():
                    h.require(time.monotonic()<deadline,'CAMERA_TOTAL_DEADLINE')
                    for key,_ in ready.select(timeout=1):
                        chunk=os.read(key.fileobj.fileno(),8192)
                        if not chunk:
                            ready.unregister(key.fileobj);continue
                        if key.data=='stderr':
                            stderr_bytes+=len(chunk)
                            h.require(stderr_bytes<131072,'CAMERA_DIAGNOSTIC_LIMIT')
                        else:
                            pending,rows=progress_frames(pending,chunk)
                            for row in rows:
                                h.atomic(root/'probe-last-event.json',row)
                                print(json.dumps(row),flush=True)
            camera.wait(timeout=10)
            h.require(camera.returncode==0,'CAMERA_PROBE_NOT_COMPLETE')
            evidence=remote/('evidence' if profile=='camera' else profile)
            return dict(remoteReport=str(evidence/'camera-report.json'),stderrBytes=stderr_bytes)
        def collect(profile):
            evidence=remote/('evidence' if profile=='camera' else profile)
            report=remote_python('import json;print(open('+repr(str(evidence/'camera-report.json'))+').read())')
            h.require(report['outcome']=='PASS' and report['ownSensorsRemoved'],'CAMERA_CLEANUP_NOT_CONFIRMED')
            name='camera-report.json' if profile=='camera' else profile+'-report.json'
            h.atomic(root/name,report)
            options=h.ssh_args(t)[1:-1];options.remove('-T');i=options.index('-b');options[i:i+2]=['-o','BindAddress='+options[i+1]]
            for row in report['samples'].values():
                name=row['file'];h.require(Path(name).name==name and name.endswith(('.png','.jpg')),'CAMERA_SAMPLE_NAME_INVALID')
                subprocess.run(['/usr/bin/scp',*options,t['user']+'@'+t['host']+':'+str(evidence/name),str(root/name)],
                               check=True,timeout=20,stdout=subprocess.DEVNULL)
            if args.profile in ('feasibility','feasibility-recovery','feasibility-metal','startup-feasibility','scene-geometry'):
                for source,name in ((evidence/'profiling/observer.json',profile+'-observer.json'),
                                    (evidence/'render-settings.json',profile+'-render-settings.json')):
                    subprocess.run(['/usr/bin/scp',*options,t['user']+'@'+t['host']+':'+str(source),str(root/name)],
                                   check=True,timeout=25,stdout=subprocess.DEVNULL)
            if args.profile=='scene-geometry':
                subprocess.run(['/usr/bin/scp',*options,t['user']+'@'+t['host']+':'+str(evidence/'scene-settings.json'),
                    str(root/(profile+'-scene-settings.json'))],check=True,timeout=25,stdout=subprocess.DEVNULL)
            return dict(phases=len(report['phases']),ownSensorsRemoved=True)
        profiles=(['render-scene-static','render-scene-motion'] if args.profile=='scene-geometry' else
                  ['render-metal-static','render-metal-motion'] if args.profile=='feasibility-metal' else
                  ['render-recovery-static','render-recovery-motion'] if args.profile=='feasibility-recovery' else
                  ['render-static','render-motion'] if args.profile=='feasibility' else
                  ['camera'] if args.profile=='camera' else ['profile-static','profile-motion'] if args.profile=='profiling'
                  else ['optimize-static','optimize-motion'])
        if args.profile=='startup-feasibility':
            profiles=[]
            for index,(case,_) in enumerate(CASES):
                if index:
                    if native is not None:native.close();native=None
                    worker.stop_source=True
                    with h.Journal(root/'actions',j.identity(c,t)) as journal:
                        runner=j.Runner(journal,worker,emit=lambda row:print(row,flush=True))
                        stage(case+'-stop-source',lambda:step(case+'-stop-source','restore',dict(owner='source'),timeout=90))
                        worker.case=case;worker.stop_source=False
                        stage(case+'-start-source',lambda:step(case+'-start-source','restore',dict(owner='source'),timeout=360))
                        stage(case+'-connect',lambda:step(case+'-connect','presenter',dict(action='connect-test'),timeout=360))
                        stage(case+'-road-position',lambda:step(case+'-road-position','control',dict(action='return-to-road'),timeout=90))
                label='startup-'+case+'-static'
                stage(label+'-upload',lambda:upload(label))
                stage(label+'-measurement',lambda:camera_run(label))
                stage(label+'-collect',lambda:collect(label))
                if case in ('reference','cheaper-lumen','lit-fast','view70','texture-budget','reference-repeat'):
                    stage(case+'-autopilot',autopilot)
                    label='startup-'+case+'-motion'
                    stage(label+'-upload',lambda:upload(label))
                    stage(label+'-measurement',lambda:camera_run(label))
                    stage(label+'-collect',lambda:collect(label))
        for profile in profiles:
            if profile in ('optimize-motion','profile-motion','render-motion','render-recovery-motion','render-metal-motion','render-scene-motion'):stage('autopilot',autopilot)
            stage(profile+'-upload',lambda:upload(profile))
            stage(profile+'-measurement',lambda:camera_run(profile))
            stage(profile+'-collect',lambda:collect(profile))
        if args.profile=='scene-geometry':
            if native is not None:native.close();native=None
            with h.Journal(root/'actions',j.identity(c,t)) as journal:
                runner=j.Runner(journal,worker,emit=lambda row:print(row,flush=True))
                worker.stop_source=True
                stage('fresh-scene-stop',lambda:step('fresh-scene-stop','restore',dict(owner='source'),timeout=90))
                worker.stop_source=False
                stage('fresh-scene-start',lambda:step('fresh-scene-start','restore',dict(owner='source'),timeout=360))
                stage('fresh-scene-connect',lambda:step('fresh-scene-connect','presenter',dict(action='connect-test'),timeout=360))
                stage('fresh-scene-road',lambda:step('fresh-scene-road','control',dict(action='return-to-road'),timeout=90))
            profile='render-scene-restored-static'
            stage(profile+'-upload',lambda:upload(profile))
            stage(profile+'-measurement',lambda:camera_run(profile))
            stage(profile+'-collect',lambda:collect(profile))
    except BaseException as error:
        failure=fixed(error);print(json.dumps(dict(stage='campaign',state='FAILED',code=failure)),flush=True)
    finally:
        try:
            if camera is not None and camera.poll() is None:
                # SSH termination is not a substitute for sensor cleanup; the
                # remote SIGHUP handler finishes its camera finally block.
                camera.terminate();camera.wait(timeout=15)
            if native is not None:native.close()
            if prepared:
                with h.Journal(root/'actions',j.identity(c,t)) as journal:
                    row=j.Runner(journal,j.Remote(t,c),emit=lambda x:print(x,flush=True)).run_step(
                        dict(id='shutdown',kind='shutdown',timeout=120),context)
                    h.require(row['outcome']=='PASS','NORMAL_SHUTDOWN_NOT_CONFIRMED')
            if media is not None and mounted_here and media.attached():
                h.remote(t,'/usr/bin/hdiutil detach '+shlex.quote(str(Path(c['setupApp']).parent))+' >/dev/null',timeout=60)
            closed=True
        except BaseException as error:
            h.atomic(root/'cleanup-error.json',dict(code=fixed(error)))
        h.atomic(root/'report.json',dict(outcome='PASS' if failure is None and closed else 'NOT_COMPLETE',
            code=failure,elapsedSeconds=time.monotonic()-started,steps=steps,cleanupConfirmed=closed,
            testPreserved=True,carlaRebuilt=False,factoryRebuilt=False,
            profile=args.profile,remoteRoot=str(remote)))
        os.close(lease)
    return 0 if failure is None and closed else 1


if __name__=='__main__':raise SystemExit(main())
