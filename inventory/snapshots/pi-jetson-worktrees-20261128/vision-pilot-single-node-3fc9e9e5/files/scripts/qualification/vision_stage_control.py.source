#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Read-only compact observation/collection of an already owned M4 profile."""
import argparse
import json
from pathlib import Path
import shlex
import sys
sys.path.insert(0,str(Path(__file__).parent))
from vision_vm_campaign import configuration
import remote_harness as h

def main():
    p=argparse.ArgumentParser();p.add_argument('--config',type=Path,required=True);p.add_argument('--attempt',type=int,choices=(1,2,3,4));p.add_argument('--observer-aba',action='store_true');p.add_argument('--collector-aba',action='store_true');p.add_argument('--collect',action='store_true');p.add_argument('--snapshot',action='store_true');p.add_argument('--host-metrics',action='store_true');p.add_argument('--independent-stop',action='store_true');a=p.parse_args()
    h.require(sum((a.observer_aba,a.collector_aba,a.attempt is not None))==1,'STAGE_CONTROL_EXACT_SCENARIO_REQUIRED')
    c=configuration(a.config);name='vision-collector-aba-01' if a.collector_aba else 'vision-observer-aba-01' if a.observer_aba else 'vision-stage-latency-%02d'%a.attempt
    remote=Path(c['remoteRoot'])/name;local=Path(c['records'])/name
    py=c['main']['packageRoot']+'/demo-artifacts/aosedge-sdv-demo/host-runtime/python/bin/python3.12'
    code='''from pathlib import Path
import json,os,subprocess,shlex,socket,re,time
p=Path(REMOTE);out={}
for name in ('worker-owner.json','result.json','stage-prepare.json','stage-restore.json','stage-progress.json','stage-measured.json','stage-clock-owner.json','stage-clock-result.json','stage-ui-progress.json','stage-ui-result.json','aba-progress.json','aba-trigger.json','aba-armed.json','aba-result.json','aba-gate-01-confirmed.json','aba-gate-02-confirmed.json','collector-progress.json','collector-trigger.json','collector-owner.json','collector-ready.json','collector-result.json','collector-worker-result.json','collector-exit-confirmed.json','collector-owned-cleanup.json','collector-stock-final.json','collector-phase-markers.json'):
 if (p/name).is_file():out[name]=json.loads((p/name).read_bytes())
if 'worker-owner.json' in out:
 owner=out['worker-owner.json'];status=subprocess.run(['/bin/ps','-p',str(owner['pid']),'-o','command='],capture_output=True,text=True,timeout=5)
 command=status.stdout.strip().split(' -c ',1)[0]
 out['workerAlive']=status.returncode==0 and str(p/'vision_services_review.py') in command and '--worker' in command
for name in ('collector-progress.json','aba-progress.json','stage-progress.json'):
 if (p/name).is_file():out['progressAgeSeconds']=round(time.time()-(p/name).stat().st_mtime,2);break
f=p/'worker-progress.jsonl'
if f.is_file():
 rows=f.read_text().splitlines()
 if rows:out['lastStage']=json.loads(rows[-1])
if METRICS:
 vm=subprocess.check_output(['/usr/bin/vm_stat'],text=True)
 counters={}
 for row in vm.splitlines():
  if ':' in row:
   key,value=row.split(':',1);value=value.strip().rstrip('.')
   if value.isdigit():counters[key]=int(value)
 swap=subprocess.check_output(['/usr/sbin/sysctl','-n','vm.swapusage'],text=True)
 used=re.search(r'used = ([0-9.]+)M',swap)
 thermal=subprocess.run(['/usr/bin/pmset','-g','therm'],capture_output=True,text=True,timeout=5)
 limits={key:int(value) for key,value in re.findall(r'(CPU_Speed_Limit|CPU_Scheduler_Limit|CPU_Available_CPUs)\\s*=\\s*([0-9]+)',thermal.stdout)}
 out['hostResources']=dict(hostNs=time.monotonic_ns(),swapUsedMiB=float(used.group(1)) if used else None,vmCounters=counters,loadAverage=list(os.getloadavg()),thermalLimits=limits)
if INDEPENDENT:
 n=Path.home()/'SDV-Vision-Camera-Image-Lab-Data';j=json.loads((n/'.run/demo-current/journal.json').read_bytes());s=j['source'];v=j['vehicles']['test']
 rows=subprocess.check_output(['/bin/ps','-axo','pid=,command='],text=True).splitlines()
 commands={int(r.strip().split(None,1)[0]):r.strip().split(None,1)[1] for r in rows if len(r.strip().split(None,1))==2}
 comm={int(r.strip().split(None,1)[0]):r.strip().split(None,1)[1] for r in subprocess.check_output(['/bin/ps','-axo','pid=,comm='],text=True).splitlines() if len(r.strip().split(None,1))==2}
 owned=[s.get('runnerCommand'),s.get('simulatorCommand'),j.get('workspace',{}).get('presenterCommand')]
 def matches(command):
  if not command:return False
  wanted=shlex.join(command[1:]);return any(text.endswith(wanted) for text in commands.values())
 native=s.get('runnerCommand') or [];exe=native[native.index('--keyboard-ui')+1] if '--keyboard-ui' in native else None
 native_live=any(Path(value).name==Path(exe).name and value==exe for value in comm.values()) if exe else False
 qemu=any(Path(value).name=='qemu-system-aarch64' and (str(n) in commands.get(pid,'') or v['localVmId'] in commands.get(pid,'')) for pid,value in comm.items())
 feed=any(any(Path(arg).name=='native_vision_feed.py' for arg in shlex.split(text.split(' -c ',1)[0])[1:]) and str(n) in text for text in commands.values())
 free={}
 for port in (2000,16443,18080):
  r=subprocess.run(['/usr/sbin/lsof','-nP','-iTCP:'+str(port),'-sTCP:LISTEN','-t'],capture_output=True,text=True);free[str(port)]=r.returncode==1 and not r.stdout.strip()
 disk=n/v['overlay']
 out['independentStop']=dict(sameUnit=v['unitId']=='af6d074a-6ce1-49ba-b613-0476e7b6d1b5',sameVm=v['localVmId']=='89273f16-4be0-4b22-b4cb-58d08533c8bc',sourceState=s['state'],vmState=v['runtime']['state'],ownedCommandsAbsent=not any(matches(v) for v in owned),ownedNativeAbsent=not native_live,ownedQemuAbsent=not qemu,ownedFeedAbsent=not feed,diskPresent=disk.is_file(),diskBytes=disk.stat().st_size if disk.is_file() else 0,portsFree=free)
 owner=json.loads((p/'worker-owner.json').read_bytes());clock=json.loads((p/'stage-clock-owner.json').read_bytes()) if (p/'stage-clock-owner.json').is_file() else None
 worker_live=str(p/'vision_services_review.py') in commands.get(owner['pid'],'').split(' -c ',1)[0]
 clock_live=clock is not None and str(p/'vision_stage_clock.py') in commands.get(clock['pid'],'').split(' -c ',1)[0]
 awake_live=any(Path(value).name=='caffeinate' and commands.get(pid,'').endswith('-w '+str(owner['pid'])) for pid,value in comm.items())
 instance_live=any(str(n) in value.split(' -c ',1)[0] for value in commands.values())
 r=subprocess.run(['/usr/sbin/lsof','-nP','-iTCP:'+str(v['sshPort']),'-sTCP:LISTEN','-t'],capture_output=True,text=True)
 port_free=r.returncode==1 and not r.stdout.strip()
 r=subprocess.run(['/usr/sbin/lsof','-t',str(disk)],capture_output=True,text=True)
 out['independentStop'].update(ownedWorkerAbsent=not worker_live,ownedClockAbsent=not clock_live,ownedAwakeAbsent=not awake_live,
    exactInstanceProcessesAbsent=not instance_live,guestSshPortFree=port_free,overlayHasNoOpenHandles=r.returncode==1 and not r.stdout.strip())
 if (p/'context.json').is_file() and json.loads((p/'context.json').read_bytes()).get('collectorAba'):
  collector=json.loads((p/'collector-owner.json').read_bytes()) if (p/'collector-owner.json').exists() else None
  ssh=json.loads((p/'collector-ssh-owner.json').read_bytes()) if (p/'collector-ssh-owner.json').exists() else None
  child_live=collector is not None and str(p/'vision_collector_aba.py') in commands.get(collector['pid'],'').split(' -c ',1)[0]
  ssh_live=ssh is not None and Path(comm.get(ssh['pid'],'')).name=='ssh'
  unrelated_clock=any(str(p/'vision_stage_clock.py') in cmd.split(' -c ',1)[0] for cmd in commands.values())
  out['independentStop'].update(ownedCollectorAbsent=not child_live,ownedCollectorSshAbsent=not ssh_live,noCaseClock=not unrelated_clock)
print(json.dumps(out))
'''.replace('REMOTE',repr(str(remote))).replace('INDEPENDENT',repr(a.independent_stop)).replace('METRICS',repr(a.host_metrics))
    result=json.loads(h.remote(c['transport'],shlex.join([py,'-I','-B','-c',code]),timeout=25))
    for key,value in result.items():
        if key.endswith('.json'):h.atomic(local/key,value)
    if 'independentStop' in result:h.atomic(local/'independent-stop.json',result['independentStop'])
    if 'hostResources' in result:
        resource=local/('host-resources-'+str(result['hostResources']['hostNs'])+'.json');h.atomic(resource,result['hostResources'])
    if a.collect or a.snapshot:
        h.require(a.snapshot or 'result.json' in result,'STAGE_RESULT_REQUIRED_BEFORE_FINAL_COLLECTION')
        names=['stage-events.jsonl','stage-host.jsonl','stage-guest.jsonl','stage-clock.jsonl','stage-clock-result.json','stage-restored.json','stage-prepare.json','stage-restore.json','stage-ui-progress.json','stage-ui-result.json']
        for index in range(3):
            names.extend('stage-ui-probe-%02d/'%index+name for name in ('intent.json','result.json','native-display-samples.json','native-display-proof.json','native-ax-diagnostic.json'))
        if a.observer_aba:
            names.extend(('aba-progress.json','aba-trigger.json','aba-armed.json','aba-result.json'))
            names.extend('aba-gate-%02d-%s.json'%(i,s) for i in (1,2) for s in ('intent','sent','confirmed'))
            names.extend('display-probe-%02d/'%i+name for i in range(3) for name in ('intent.json','result.json','age-before.json','age-after.json','camera-after-read-before-ui.json','native-display-samples.json','native-display-proof.json','native-ax-diagnostic.json'))
        if a.collector_aba:
            names.extend('collector-'+name for name in ('api.jsonl','host.jsonl','guest.jsonl','progress.json','trigger.json','phase-markers.json','result.json','owner.json','ready.json','worker-result.json','ssh-owner.json','ssh-exit.json','exit-confirmed.json','owned-cleanup.json','stock-preflight.json','stock-start.json','stock-final.json','start-intent.json','stop-intent.json'))
            names.extend('display-probe-%02d/'%i+name for i in range(3) for name in ('intent.json','result.json','age-before.json','age-after.json','camera-after-read-before-ui.json','native-display-samples.json','native-display-proof.json','native-ax-diagnostic.json'))
        options=h.ssh_args(c['transport'])[1:-1];options.remove('-T');i=options.index('-b');options[i:i+2]=['-o','BindAddress='+options[i+1]]
        existing=json.loads(h.remote(c['transport'],shlex.join([py,'-I','-B','-c','from pathlib import Path;import json;p=Path('+repr(str(remote))+');print(json.dumps([n for n in '+repr(names)+' if (p/n).is_file()]))']),timeout=15))
        for name in existing:
            (local/name).parent.mkdir(mode=0o700,parents=True,exist_ok=True)
            h.run(['/usr/bin/scp',*options,c['transport']['user']+'@'+c['transport']['host']+':'+str(remote/name),str(local/name)],timeout=30)
        result['collectedFiles']=existing
        if a.snapshot:result['activeSnapshotNotFinalResult']=True
    print(json.dumps(result),flush=True)

if __name__=='__main__':main()
