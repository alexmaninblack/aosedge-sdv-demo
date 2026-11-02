#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Read the retained Vision audit after a failed UI gate; no policy writes."""
import argparse
import json
from pathlib import Path
import shlex
import subprocess
import sys
import traceback
sys.path.insert(0,str(Path(__file__).resolve().parent))
import remote_harness as h


def worker(path):
    c=json.loads(path.read_bytes());out=dict(outcome='NOT_COMPLETE',cleanup={});vm=native=None;retained={}
    try:
        for name,pin in c['files'].items():h.require(h.digest(path.parent/name)==pin,'AUDIT_TOOL_CHANGED')
        package=Path(c['main']['packageRoot']);bundle=Path(c['host']['bundle'])
        sys.path.insert(0,str(package/'aosedge-sdv-demo/apps/demo-orchestrator/src'))
        import aosedge_demo_orchestrator
        from aosedge_demo_orchestrator import runtime_paths
        aosedge_demo_orchestrator.__path__.insert(0,str(bundle/'Contents/Resources/tooling/aosedge-sdv-demo/apps/demo-orchestrator/src/aosedge_demo_orchestrator'))
        from aosedge_demo_orchestrator import vision_bootstrap as v
        from aosedge_demo_orchestrator.environment import EnvironmentService,JOURNAL
        from aosedge_demo_orchestrator.vm import VMService,access_path
        from aosedge_demo_orchestrator.guest_access import ssh_command
        native=Path.home()/v.INSTANCE_NAME;s=json.loads((native/JOURNAL).read_bytes());i=s['vehicles']['test']
        h.require(i['unitId']=='af6d074a-6ce1-49ba-b613-0476e7b6d1b5' and i['runtime']['state']==s['source']['state']=='STOPPED','AUDIT_IDLE_SAME_VISION_REQUIRED')
        retained={Path.home()/n:(Path.home()/n/JOURNAL).read_bytes() for n in v.RETAINED_INSTANCE_NAMES}
        b=v.verify(bundle,c['main']['manifestSha256']);h.require(b.manifest_sha256==c['host']['manifestSha256'],'AUDIT_SIGNED_HOST_CHANGED')
        boundary=(Path(c['remoteRoot'])/'vision-services-recovered-api-ui-01/native-functional-security-after-characterization.json').stat().st_mtime-1
        with runtime_paths.installed_session(native):
            env=EnvironmentService(catalog=v.SignedVisionCatalog(b),vm_profile=v.VM_PROFILE);vm=VMService(env)
            print(json.dumps(dict(stage='read-only-audit-native-start')),flush=True)
            vm.execute('start','test',timeout=150)
            probe=r'''import json,pathlib,re
p=pathlib.Path('/var/log/audit/audit.log');size=p.stat().st_size
with p.open('rb') as f:
 f.seek(max(0,size-2097152));raw=f.read(2097153)
assert len(raw)<=2097152
rows=[]
for line in raw.decode(errors='replace').splitlines():
 m=re.search(r'audit\((\d+(?:\.\d+)?):',line)
 if 'avc:' in line and m and float(m[1])>=BOUNDARY_TIME and any(t in line for t in ('vision_exchange','camera_ingress_t','container_engine_t','comm="aos_sm_app"','comm="aos_cm_app"','vision-services/sm-images')):
  assert not re.search('PRIVATE KEY|Bearer |password|eyJ[A-Za-z0-9_-]{20}',line,re.I)
  rows.append(line[:1800])
print(json.dumps(dict(auditBytes=size,scopedAvcsAfterPreviousUi=rows,boundary=BOUNDARY_TIME)))
'''.replace('BOUNDARY_TIME',repr(boundary))
            done=subprocess.run(ssh_command(access_path(native,'test'),i['sshPort'],5),input='python3 -c '+shlex.quote(probe)+'\n',capture_output=True,text=True,timeout=30)
            h.require(done.returncode==0,'AUDIT_GUEST_READ_FAILED');out.update(json.loads(done.stdout));out['outcome']='PASS_READ_ONLY_UI_AUDIT_DIAGNOSIS'
    except Exception as error:
        value=str(error);out.update(code=value if value.isupper() and len(value)<180 else type(error).__name__,failureLine=traceback.extract_tb(error.__traceback__)[-1].lineno)
    finally:
        if vm is not None:
            with runtime_paths.installed_session(native):out['cleanup']['visionStopped']=vm.execute('stop','test',timeout=150)['vehicles']['test']['state']=='COMPLETED'
            out['cleanup']['retainedJournalsUnchanged']=all((p/JOURNAL).read_bytes()==raw for p,raw in retained.items())
        h.atomic(path.parent/'result.json',out);print(json.dumps(out),flush=True)
    return 0 if out['outcome'].startswith('PASS_') and all(out['cleanup'].values()) else 1


def main():
    p=argparse.ArgumentParser();p.add_argument('--config',type=Path);p.add_argument('--worker',type=Path);a=p.parse_args()
    if a.worker:return worker(a.worker)
    from vision_vm_campaign import configuration
    c=configuration(a.config);records=Path(c['records'])/'vision-ui-audit-01';remote=Path(c['remoteRoot'])/records.name
    h.require(not records.exists(),'AUDIT_CASE_EXISTS_RECONCILE');records.mkdir(mode=0o700)
    here=Path(__file__).parent;files=[Path(__file__),here/'remote_harness.py',here.parent/'distribution/installation_inputs.py']
    context=dict(main=c['main'],remoteRoot=c['remoteRoot'],host=json.loads((Path(c['records'])/'vision-services-host-06/result.json').read_bytes()),files={f.name:h.digest(f) for f in files})
    h.atomic(records/'context.json',context);h.remote(c['transport'],'umask 077\nmkdir '+shlex.quote(str(remote)),timeout=15)
    options=h.ssh_args(c['transport'])[1:-1];options.remove('-T');i=options.index('-b');options[i:i+2]=['-o','BindAddress='+options[i+1]]
    h.run(['/usr/bin/scp',*options,*map(str,files),str(records/'context.json'),c['transport']['user']+'@'+c['transport']['host']+':'+str(remote)+'/'],timeout=30)
    py=c['main']['packageRoot']+'/demo-artifacts/aosedge-sdv-demo/host-runtime/python/bin/python3.12'
    proc=subprocess.Popen(h.ssh_args(c['transport'])+[shlex.join([py,'-I','-B',str(remote/Path(__file__).name),'--worker',str(remote/'context.json')])],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
    for line in proc.stdout:print(line.strip(),flush=True)
    code=proc.wait(timeout=15)
    result=json.loads(h.remote(c['transport'],shlex.join([py,'-I','-B','-c','import pathlib;print(pathlib.Path('+repr(str(remote/'result.json'))+').read_text())']),timeout=20))
    h.atomic(records/'result.json',result);return code


if __name__=='__main__':raise SystemExit(main())
