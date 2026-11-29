# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Bounded diagnostic subscenario for failed optional profiler captures.

Observes the primary campaign's named phases; never owns simulation, tick,
vehicle, VM, camera, control or product lifecycle. All profiler overhead windows
are retained separately and excluded from throughput qualification offline.
"""
import argparse
import json
from pathlib import Path
import shlex
import subprocess
import sys
import time

import remote_harness as h


def main(plan_path,reference_only=False):
    plan=h.parse(Path(plan_path).read_bytes());root=Path(plan['records'])
    t,_=h.configuration(Path(plan['transport']));remote=Path('/Users')/t['user']/'SDV-Qualification'/('vision-camera-'+root.name)
    targets=('T04-reference-repeat',) if reference_only else ('T03c-geometry-budget','T04-reference-repeat')
    jobs=h.parse((root/'external-profiler-jobs.json').read_bytes()) if (root/'external-profiler-jobs.json').exists() else []
    start=time.monotonic()
    for name in targets:
        while True:
            event=h.parse((root/'probe-last-event.json').read_bytes())
            if event.get('stage')==name and event.get('state')=='STARTED':break
            h.require(not (root/'report.json').exists(),'PRIMARY_FINISHED_BEFORE_DIAGNOSTIC')
            h.require(time.monotonic()-start<900,'DIAGNOSTIC_PHASE_DEADLINE')
            time.sleep(.25)
        # Normal primary warm-up is eight seconds. Do not label these
        # instrumented intervals as unprofiled performance observations.
        time.sleep(10)
        print(json.dumps(dict(stage='gpu-diagnostic',phase=name,state='STARTED')),flush=True)
        code='ROOT='+repr(str(remote/'render-motion/profiling'))+'\nPHASE='+repr(name)+'''
import json,os,signal,subprocess,time
import psutil
from pathlib import Path
root=Path(ROOT)
trace=root/(PHASE+'-full.trace');log=root/(PHASE+'-full-trace.log')
assert not trace.exists() and not log.exists(),'NEW_DIAGNOSTIC_REQUIRED'
job=dict(phase=PHASE,kind='game-performance',trace=trace.name,recordSeconds=8,
         spawnMonotonic=time.monotonic(),spawnUnixTime=time.time(),outsideMeasurement=False,
         reason='Optional primary trace rejected incomplete custom recording options; use unchanged native template')
p=None
try:
 with log.open('w') as stream:
  pids=[p.pid for p in psutil.process_iter(['name']) if p.info['name']=='CarlaUnreal']
  assert len(pids)==1,'EXACT_RENDERER_REQUIRED'
  job['targetPid']=pids[0];job['template']='Metal System Trace'
  p=subprocess.Popen(['/usr/bin/xcrun','xctrace','record','--template','Metal System Trace',
   '--attach',str(pids[0]),'--time-limit','8s','--window','20s','--output',str(trace)],
   stdout=stream,stderr=subprocess.STDOUT,start_new_session=True)
  job['pid']=p.pid
  try:job['code']=p.wait(timeout=180)
  except subprocess.TimeoutExpired:
   os.killpg(p.pid,signal.SIGINT);job['interrupted']=True
   try:job['code']=p.wait(timeout=8)
   except subprocess.TimeoutExpired:
    os.killpg(p.pid,signal.SIGTERM);job['code']=p.wait(timeout=5)
finally:
 if p is not None and p.poll() is None:
  os.killpg(p.pid,signal.SIGTERM);p.wait(timeout=5)
 job.update(exitMonotonic=time.monotonic(),exitUnixTime=time.time(),traceExists=trace.exists())
 (root/(PHASE+'-external-job.json')).write_text(json.dumps(job,indent=2)+'\\n')
print(json.dumps(job))
'''
        python='/Users/'+t['user']+'/SDV-Qualification/vision-camera-camera-03/tools/bin/python'
        value=h.parse(h.remote(t,shlex.quote(python)+" -I -B - <<'GPU_DIAGNOSTIC'\n"+code+'\nGPU_DIAGNOSTIC',timeout=205))
        jobs.append(value);h.atomic(root/'external-profiler-jobs.json',jobs)
        print(json.dumps(dict(stage='gpu-diagnostic',phase=name,state='COMPLETE',code=value.get('code'),
                             seconds=value['exitMonotonic']-value['spawnMonotonic'])),flush=True)
        h.require(value.get('code')==0,'NATIVE_GPU_DIAGNOSTIC_FAILED')
    return 0


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--plan',type=Path,required=True)
    parser.add_argument('--reference-only',action='store_true');args=parser.parse_args()
    raise SystemExit(main(args.plan,args.reference_only))
