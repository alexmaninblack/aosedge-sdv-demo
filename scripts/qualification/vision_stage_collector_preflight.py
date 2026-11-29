#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""One retained-VM collector-only proof, no Source/CARLA/model changes."""
import json
import re
import subprocess
from pathlib import Path
import shlex
import sys
sys.path.insert(0,str(Path(__file__).parent))
from vision_vm_campaign import configuration
import remote_harness as h

def main():
    c=configuration(Path(sys.argv[1]));records=Path(c['records']);host=json.loads((records/'vision-services-host-16/result.json').read_bytes())
    py=c['main']['packageRoot']+'/demo-artifacts/aosedge-sdv-demo/host-runtime/python/bin/python3.12'
    code='''import json,sys,shlex,subprocess,time
from pathlib import Path
package=Path(PACKAGE);bundle=Path(BUNDLE);native=Path.home()/'SDV-Vision-Camera-Image-Lab-Data'
sys.path.insert(0,str(Path(RECORD).parent/'vision-stage-latency-02'))
sys.path.insert(0,str(package/'aosedge-sdv-demo/apps/demo-orchestrator/src'))
import aosedge_demo_orchestrator
from aosedge_demo_orchestrator import runtime_paths
aosedge_demo_orchestrator.__path__.insert(0,str(bundle/'Contents/Resources/tooling/aosedge-sdv-demo/apps/demo-orchestrator/src/aosedge_demo_orchestrator'))
from aosedge_demo_orchestrator import vision_bootstrap as v
from aosedge_demo_orchestrator.environment import EnvironmentService,JOURNAL
from aosedge_demo_orchestrator.vm import VMService,access_path
from aosedge_demo_orchestrator.guest_access import ssh_command
bootstrap=v.verify(bundle,BASEPIN);assert bootstrap.manifest_sha256==HOSTPIN
result=dict(outcome='NOT_COMPLETE',cleanup={});retained={Path.home()/n:(Path.home()/n/JOURNAL).read_bytes() for n in v.RETAINED_INSTANCE_NAMES};vm=None
with runtime_paths.installed_session(native):
 try:
  current=json.loads((native/JOURNAL).read_bytes());i=current['vehicles']['test']
  assert i['localVmId']=='89273f16-4be0-4b22-b4cb-58d08533c8bc' and i['runtime']['state']==current['source']['state']=='STOPPED'
  vm=VMService(EnvironmentService(catalog=v.SignedVisionCatalog(bootstrap),vm_profile=v.VM_PROFILE));vm.execute('start','test',timeout=150)
  i=json.loads((native/JOURNAL).read_bytes())['vehicles']['test'];command=ssh_command(access_path(native,'test'),i['sshPort'],8)
  script=GUEST
  r=subprocess.run(command,input="python3 -I -B - <<'STAGE_COLLECTOR'\\n"+script+"\\nSTAGE_COLLECTOR\\n",capture_output=True,text=True,timeout=30)
  assert r.returncode==0,'COLLECTOR_PREFLIGHT_SSH_FAILED';result.update(json.loads(r.stdout));result['outcome']='COLLECTOR_CAPABILITY_CAPTURED'
 except Exception as e:
  text=str(e);result['code']=text if text.isupper() else type(e).__name__
 finally:
  if vm is not None:result['cleanup']['vmStopped']=vm.execute('stop','test',timeout=150)['vehicles']['test']['state']=='COMPLETED'
  result['cleanup']['retainedJournalsUnchanged']=all((p/JOURNAL).read_bytes()==raw for p,raw in retained.items())
  target=Path(RECORD);assert not target.exists();target.write_text(json.dumps(result));target.chmod(0o600)
print(json.dumps(result))
'''
    guest='''import json,subprocess
def run(args):
 r=subprocess.run(args,capture_output=True,text=True,timeout=10)
 s=r.stderr.lower()
 return dict(exit=r.returncode,pcreUnavailable='pcre' in s or 'not compiled with' in s,unknownOption='unrecognized option' in s or 'unknown option' in s,permissionDenied='permission denied' in s,entries=sum(1 for l in r.stdout.splitlines() if l.startswith('{')),outputBytes=len(r.stdout),stderrBytes=len(r.stderr))
print(json.dumps(dict(filtered=run(['journalctl','-b','--no-pager','-o','json','--grep=^VSTAGE ','-u','aos-camera-access.service','-u','aos-camera-ingress.service','-u','aos-vision-exchange.service']),unfiltered=run(['journalctl','-b','--no-pager','-o','json','-n','10','-u','aos-camera-access.service']),journalVersion=run(['journalctl','--version']))))
'''
    for key,value in dict(PACKAGE=c['main']['packageRoot'],BUNDLE=host['bundle'],BASEPIN=c['main']['manifestSha256'],HOSTPIN=host['manifestSha256'],GUEST=guest,RECORD=c['remoteRoot']+'/vision-stage-collector-preflight.json').items():code=code.replace(key,repr(value))
    compile(code,'stage-collector-remote','exec')
    done=subprocess.run(h.ssh_args(c['transport'])+['/bin/sh -s'],input=shlex.join([py,'-I','-B','-c',code]),capture_output=True,text=True,timeout=240)
    if done.returncode:
        kinds=re.findall(r'^([A-Za-z]+Error):',done.stderr,re.M)
        lines=re.findall(r'File "[^"]+", line (\d+)',done.stderr)
        fixed=re.findall(r'^[A-Za-z]+Error: ([A-Z][A-Z_0-9]{1,140})$',done.stderr,re.M)
        value=dict(outcome='REMOTE_PREFLIGHT_ERROR',exitStatus=done.returncode,errorType=kinds[-1] if kinds else 'UNKNOWN',line=int(lines[-1]) if lines else None,code=fixed[-1] if fixed else 'UNCLASSIFIED')
        print(json.dumps(value));return
    value=json.loads(done.stdout)
    h.atomic(records/'vision-stage-collector-preflight.json',value);print(json.dumps(value),flush=True)

if __name__=='__main__':main()
