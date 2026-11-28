# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Fixed transient startup render profiles; installed files stay immutable."""
import csv
import json
from pathlib import Path
import shlex
import time

from vision_camera import Probe, REFERENCE, require
from vision_render import CVARS, OBSERVED, TAA, FXAA, GI_OFF, LUMEN_LOW, LIT_FAST, MEMORY_BALANCED


CASES=(('reference',{}),('taa100',TAA),('cheaper-lumen',dict(TAA,**LUMEN_LOW)),
       ('no-lumen',GI_OFF),('lit-fast',LIT_FAST),
       ('view70',dict(LIT_FAST,**{'r.ScreenPercentage':70})),
       ('texture-budget',MEMORY_BALANCED),('reference-repeat',{}))


def remote_class():
    import journey as j
    import remote_harness as h
    class Remote(j.Remote):
      """Normal owner with fixed argv additions, before journal persistence.

      The wrapper exists only in this short-lived qualification worker's
      memory. It changes no installed files or verification/ownership gates.
      """
      def __init__(self,*args,root,validation_off=False,plain=False):
        super().__init__(*args);self.root=Path(root);self.case='reference';self.stop_source=False
        self.validation_off=validation_off
        self.plain=plain

      def __call__(self,step,phase,context,request_id,prepared=None):
        if step['kind']!='restore' or step.get('args')!={'owner':'source'}:
            return super().__call__(step,phase,context,request_id,prepared)
        cases=dict(CASES);h.require(self.case in cases,'RENDER_CASE_DENIED')
        settings=dict(cases[self.case]);folder=self.root/'startup-settings'
        csv_path=folder/(self.case+'.csv');engine_log=folder/(self.case+'-engine.log')
        commands=['r.ProfileGPU.ShowUI 0','r.ProfileGPU.Screenshot 0']
        commands += [k+' '+str(v) for k,v in settings.items()]
        commands += ['DumpCVars -csv='+str(csv_path)]
        extra=['-ExecCmds='+','.join(commands),'-AbsLog='+str(engine_log),'-LogCmds=LogConsoleResponse Log']
        if self.validation_off:extra=['-MetalRuntimeDebugLevel=0']
        if self.plain:extra=[]
        payload=dict(config=self.config,kind='restore',args={'owner':'source'},phase=phase,
                     requestId=request_id,expectedRun=context.get('runId'),prepared=prepared or {})
        program=j.WORKER.read_text()+'''
_original_restore=Worker.restore
def render_restore(self):
    if STOP_SOURCE:
        self.binding(); self.idle()
        from aosedge_demo_orchestrator.models import OperationRequest,VehicleTarget
        source=self.app.source_service.observe()
        if self.request['phase']=='prepare':return result(dict(before=source['state']))
        if self.request['phase']=='reconcile':
            require(source['state']=='STOPPED','RENDER_SOURCE_STOP_UNCONFIRMED')
            return result(dict(stopped=True))
        require(source['state']!='STOPPED','RENDER_SOURCE_ALREADY_STOPPED')
        self.attempted=True
        raw=self.app.execute(OperationRequest('simulation','stop',target=VehicleTarget.TEST))
        require(raw.state.value=='COMPLETED','RENDER_SOURCE_STOP_UNCONFIRMED')
        require(self.app.source_service.observe()['state']=='STOPPED','RENDER_SOURCE_STOP_UNCONFIRMED')
        return result(dict(stopped=True))
    from aosedge_demo_orchestrator import host_runtime
    original=host_runtime.simulator_command
    def with_measurement_options(paths,screen):
        return original(paths,screen)+EXTRA
    host_runtime.simulator_command=with_measurement_options
    try:return _original_restore(self)
    finally:host_runtime.simulator_command=original
Worker.restore=render_restore
'''
        program+='STOP_SOURCE='+repr(self.stop_source)+'\nEXTRA='+repr(extra)+'\nmain('+repr(json.dumps(payload))+')\n'
        python=self.config['packageRoot']+'/demo-artifacts/aosedge-sdv-demo/host-runtime/python/bin/python3.12'
        command=shlex.quote(python)+" -I -B - <<'RENDER_OWNER'\n"+program+'\nRENDER_OWNER'
        with j.Progress(step['id']+':'+phase,emit=lambda row:print(row,flush=True)):
            value=h.parse(h.remote(self.transport,command,timeout=step.get('timeout',180)+20))
        h.require(value.get('outcome') in ('PASS','FAIL','BLOCKED','UNCERTAIN'),'RENDER_OWNER_RESPONSE_INVALID')
        return value
    return Remote


def read_startup(path,case):
    require(case in dict(CASES),'RENDER_CASE_DENIED')
    require(Path(path).is_file() and Path(path).stat().st_size<4*1024**2,'STARTUP_CVAR_DUMP_MISSING')
    raw=Path(path).read_bytes()
    encoding='utf-16' if raw.startswith((b'\xff\xfe',b'\xfe\xff')) else 'utf-8-sig'
    values={r['NAME'].lower():r for r in csv.DictReader(raw.decode(encoding).splitlines())}
    chosen={name:values[name.lower()] for name in OBSERVED if name.lower() in values}
    require(set(CVARS)<=chosen.keys(),'STARTUP_RENDER_CVAR_MISSING')
    require(all(float(chosen[k]['VALUE'])==float(v) for k,v in dict(CASES)[case].items()),
            'STARTUP_RENDER_VALUES_NOT_APPLIED')
    return chosen


class StartupProbe(Probe):
    def __init__(self,*args,case,startup_csv,**kwargs):
        requested=kwargs['profile']
        super().__init__(*args,**dict(kwargs,profile='camera'))
        self.profile=requested;self.case=case;self.values=read_startup(startup_csv,case)
        self.warmup=10
        config=dict(REFERENCE)
        self.definitions=([(case+'-S0-no-camera',False,False,False,config),
                           (case+'-S1-camera',True,True,True,config)]
                          if requested=='startup-static' else
                          [(case+'-M1-camera',True,True,True,config)])
        self.seconds=35 if requested=='startup-static' else 180 if case=='lit-fast' else 60

    def phase_run(self,definition,psutil):
        super().phase_run(definition,psutil)
        if self.profile!='startup-motion' or self.case not in ('reference','lit-fast'):return
        from build_scratch import directory
        name=definition[0]
        job=dict(phase=name,kind='game-performance',spawnMonotonic=time.monotonic(),
                 spawnUnixTime=time.time(),trace=name+'.trace',recordSeconds=8,
                 outsideMeasurement=True)
        self.observer.jobs.append(job)
        try:
            with directory(self.output) as scratch:
                options=scratch/'recording-options.json'
                options.write_text(json.dumps({'Time Profiler':dict(recordWaitingThreads=True,
                                    contextSwitchSampling=True,highFrequencySampling=False)}))
                args=['/usr/bin/xcrun','xctrace','record','--template','Game Performance',
                      '--all-processes','--time-limit','8s','--window','1m',
                      '--recording-options',str(options),'--output',str(self.observer.output/job['trace'])]
                job['code']=self.observer.owned_process(args,self.observer.output/(name+'-trace.log'),job,65)
        except Exception as error:job['error']=type(error).__name__
        finally:
            job['exitMonotonic']=time.monotonic();job['exitUnixTime']=time.time()
            job['traceExists']=(self.observer.output/job['trace']).exists()
            self.observer.save()

    def run(self):
        (self.output/'render-settings.json').write_text(json.dumps(dict(case=self.case,
            applied=self.values,mechanism='native startup ExecCmds, normal source lifecycle',
            installedFilesChanged=False,persistentRenderSettingsChanged=False),indent=2)+'\n')
        return super().run()
