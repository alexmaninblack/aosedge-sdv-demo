#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Owned read-only clock sidecar for the active stage profile; no VM lifecycle.

One persistent SSH channel removes connection setup from timing uncertainty.
It starts no models and neither reads nor changes any application protocol.
"""
import argparse
import json
import os
from pathlib import Path
import select
import shlex
import subprocess
import sys
import time
sys.path.insert(0,str(Path(__file__).parent))
import remote_harness as h

def worker(root,package):
    sys.path.insert(0,str(package/'aosedge-sdv-demo/apps/demo-orchestrator/src'))
    from aosedge_demo_orchestrator.guest_access import ssh_command
    native=Path.home()/'SDV-Vision-Camera-Image-Lab-Data';journal=native/'.run/demo-current/journal.json'
    item=json.loads(journal.read_bytes())['vehicles']['test']
    h.require(item['localVmId']=='89273f16-4be0-4b22-b4cb-58d08533c8bc' and item['runtime']['state']=='RUNNING','STAGE_CLOCK_ACTIVE_SAME_VM_REQUIRED')
    h.require(not (root/'result.json').exists(),'STAGE_CLOCK_PROFILE_ENDED')
    program="import sys,time\nprint('READY',flush=True)\nfor i,line in enumerate(sys.stdin):\n if i>=600 or line!='CLOCK\\n':break\n print(time.monotonic_ns(),flush=True)\n"
    command=ssh_command(native/'.run/demo-current/test-access',item['sshPort'],8)[:-2]+['python3 -I -B -u -c '+shlex.quote(program)]
    child=None;result=dict(outcome='NOT_COMPLETE',samples=0,cleanup={});began=time.monotonic()
    def line(timeout):
        h.require(select.select([child.stdout],[],[],timeout)[0],'STAGE_CLOCK_RESPONSE_TIMEOUT')
        return child.stdout.readline().strip()
    try:
        child=subprocess.Popen(command,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True,bufsize=1)
        h.require(line(10)=='READY','STAGE_CLOCK_READY_NOT_CONFIRMED')
        with (root/'stage-clock.jsonl').open('x') as log:
            for _ in range(160):
                if (root/'result.json').exists() or (root/'stop.request').exists():break
                state=json.loads(journal.read_bytes())['vehicles']['test']['runtime']['state']
                if state!='RUNNING':break
                for _ in range(3):
                    before=time.monotonic_ns();child.stdin.write('CLOCK\n');child.stdin.flush();stamp=line(2);after=time.monotonic_ns()
                    h.require(stamp.isdigit() and len(stamp)<=20,'STAGE_CLOCK_REPLY_INVALID')
                    log.write(json.dumps(dict(hostBeforeNs=before,guestNs=int(stamp),hostAfterNs=after))+'\n');log.flush();result['samples']+=1
                    time.sleep(.1)
                for _ in range(20):
                    if (root/'result.json').exists() or (root/'stop.request').exists():break
                    time.sleep(1)
        result['outcome']='CLOCK_OBSERVATION_ENDED'
    except Exception as error:
        value=str(error);result['code']=value if value.isupper() else type(error).__name__
    finally:
        if child is not None:
            child.stdin.close()
            try:child.wait(timeout=5)
            except subprocess.TimeoutExpired:child.terminate();child.wait(timeout=5)
            result['cleanup']['ownedGuestSshExited']=child.poll() is not None
        result['seconds']=round(time.monotonic()-began,2);h.atomic(root/'stage-clock-result.json',result)
    return result

def main():
    p=argparse.ArgumentParser();p.add_argument('--config',type=Path);p.add_argument('--worker',type=Path);p.add_argument('--package',type=Path);a=p.parse_args()
    if a.worker:worker(a.worker,a.package);return
    from vision_vm_campaign import configuration
    c=configuration(a.config);remote=Path(c['remoteRoot'])/'vision-stage-latency-03';local=Path(c['records'])/remote.name
    py=c['main']['packageRoot']+'/demo-artifacts/aosedge-sdv-demo/host-runtime/python/bin/python3.12'
    options=h.ssh_args(c['transport'])[1:-1];options.remove('-T');i=options.index('-b');options[i:i+2]=['-o','BindAddress='+options[i+1]]
    h.run(['/usr/bin/scp',*options,str(Path(__file__)),c['transport']['user']+'@'+c['transport']['host']+':'+str(remote)+'/'],timeout=20)
    code='''from pathlib import Path
import json,os,subprocess
p=Path(ROOT);assert not (p/'stage-clock-owner.json').exists() and not (p/'result.json').exists()
with (p/'stage-clock-worker.log').open('x') as log:
 child=subprocess.Popen([PY,'-I','-B',str(p/'vision_stage_clock.py'),'--worker',str(p),'--package',PACKAGE],stdin=subprocess.DEVNULL,stdout=log,stderr=log,start_new_session=True)
 value=dict(pid=child.pid,readOnlyClockSidecar=True)
 (p/'stage-clock-owner.json').write_text(json.dumps(value));os.chmod(p/'stage-clock-owner.json',0o600)
print(json.dumps(value))
'''.replace('ROOT',repr(str(remote))).replace('PY',repr(py)).replace('PACKAGE',repr(c['main']['packageRoot']))
    value=json.loads(h.remote(c['transport'],shlex.join([py,'-I','-B','-c',code]),timeout=15));h.atomic(local/'stage-clock-owner.json',value);print(json.dumps(value))

if __name__=='__main__':main()
