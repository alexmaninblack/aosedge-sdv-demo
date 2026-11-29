# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Post-run historical telemetry and scoped engine evidence; no live starts."""
import argparse
import json
from pathlib import Path
import shlex
import subprocess
import time

import remote_harness as h


def main(plan_path):
    plan=h.parse(Path(plan_path).read_bytes());root=Path(plan['records'])
    t,_=h.configuration(Path(plan['transport']));report=h.parse((root/'report.json').read_bytes())
    h.require(report['cleanupConfirmed'] is True,'PRIMARY_CLEANUP_REQUIRED')
    names={'feasibility':('render-static','render-motion'),
           'feasibility-recovery':('render-recovery-static','render-recovery-motion'),
           'feasibility-metal':('render-metal-static','render-metal-motion'),
           'scene-geometry':('render-scene-static','render-scene-motion','render-scene-restored-static')}[report['profile']]
    observations=[h.parse((root/(name+'-observer.json')).read_bytes()) for name in names]
    samples=[s for o in observations for s in o['samples']]
    start=min(s['wallUnixTime'] for s in samples)-1;end=max(s['wallUnixTime'] for s in samples)+1
    remote=Path(report['remoteRoot'])
    print(json.dumps(dict(stage='historical-metal',state='STARTED')),flush=True)
    code='ROOT='+repr(str(remote))+'\nSTART='+repr(start)+'\nEND='+repr(end)+'''
import json,subprocess,socket,time,re
from pathlib import Path
r=Path(ROOT);out=r/'metal-history';out.mkdir(mode=0o700)
assert all(socket.socket().connect_ex(('127.0.0.1',p))!=0 for p in (18080,18600,2000)),'RUNTIME_STILL_RUNNING'
p=subprocess.run(['/usr/bin/metalperftrace','collect','--start','@'+str(START),'--end','@'+str(END),
 '--prefix','M1-Render-Feasibility','--json',str(out)],capture_output=True,text=True,timeout=60)
assert p.returncode==0,'HISTORICAL_METAL_COLLECTION_FAILED'
(r/'metal-collection.json').write_text(p.stdout)
traces=list(out.glob('M1-Render-Feasibility*.atrc'));assert len(traces)==1,'EXACT_HISTORY_TRACE_REQUIRED'
with (r/'carla-metal-timeline.json').open('w') as f:
 p=subprocess.run(['/usr/bin/metalperftrace','overview','--json','--json-include-timeline',
  '--predicate',"processName == 'CarlaUnreal'",str(traces[0])],stdout=f,stderr=subprocess.PIPE,text=True,timeout=80)
assert p.returncode==0,'HISTORICAL_METAL_OVERVIEW_FAILED'
log=Path.home()/'Library/Containers/com.YourCompany.CarlaUnreal/Data/Library/Logs/CarlaUnreal/CarlaUnreal.log'
lines=log.read_text(errors='replace').splitlines()
gpu=[l for l in lines if 'LogRHI:' in l]
assert len(gpu)<5000,'NATIVE_GPU_LOG_LIMIT'
invalid=[l for l in gpu if re.search(r'(?:[2-9]\\d\\d\\.\\d+%|[1-9]\\d{4,}\\.\\d+ms)',l)]
(r/'native-gpu-hierarchy.json').write_text(json.dumps(dict(rows=gpu,
 timingValid=False if invalid else None,impossibleExamples=invalid[:10],
 use='Event names and draw/primitive counts only; invalid native Metal timer values are not performance evidence'),indent=2)+'\\n')
warnings=[l for l in lines if any(k in l for k in ('LogMetal:','LogMaterial:','LogShader','LogConsoleManager: Warning:'))]
(r/'renderer-diagnostics.json').write_text(json.dumps(dict(lines=warnings[-300:]),indent=2)+'\\n')
trace=r/'render-motion/profiling/T03c-geometry-budget-full.trace'
if trace.exists():
 toc=r/'partial-trace-toc.xml'
 with toc.open('w') as f:
  p=subprocess.run(['/usr/bin/xcrun','xctrace','export','--input',str(trace),'--toc'],stdout=f,stderr=subprocess.PIPE,text=True,timeout=50)
 (r/'partial-trace-status.json').write_text(json.dumps(dict(code=p.returncode,error=p.stderr[-2000:],tocBytes=toc.stat().st_size),indent=2)+'\\n')
files=['carla-metal-timeline.json','metal-collection.json','native-gpu-hierarchy.json','renderer-diagnostics.json']
if trace.exists():files += ['partial-trace-status.json','partial-trace-toc.xml']
print(json.dumps(dict(historyBytes=(r/'carla-metal-timeline.json').stat().st_size,
 nativeProfileRows=len(gpu),invalidNativeTimingRows=len(invalid),runtimeStopped=True,files=files)))
'''
    result=h.parse(h.remote(t,"/opt/homebrew/bin/python3.12 -I -B - <<'POST_PROFILE'\n"+code+'\nPOST_PROFILE',timeout=205))
    h.atomic(root/'collection-result.json',result)
    options=h.ssh_args(t)[1:-1];options.remove('-T');i=options.index('-b');options[i:i+2]=['-o','BindAddress='+options[i+1]]
    allowed={'carla-metal-timeline.json','metal-collection.json','native-gpu-hierarchy.json',
             'renderer-diagnostics.json','partial-trace-status.json','partial-trace-toc.xml'}
    h.require(set(result['files'])<=allowed,'COLLECTION_FILE_DENIED')
    for name in result['files']:
        subprocess.run(['/usr/bin/scp',*options,t['user']+'@'+t['host']+':'+str(remote/name),str(root/name)],
                       check=True,timeout=40,stdout=subprocess.DEVNULL)
    print(json.dumps(dict(stage='historical-metal',state='COMPLETE',facts=result)),flush=True)
    return 0


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--plan',required=True,type=Path);args=parser.parse_args()
    raise SystemExit(main(args.plan))
