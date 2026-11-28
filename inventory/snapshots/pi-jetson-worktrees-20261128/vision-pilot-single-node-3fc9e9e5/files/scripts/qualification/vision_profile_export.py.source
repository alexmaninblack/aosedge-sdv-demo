# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Post-run Xcode trace export. No running product or configuration changes."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
import subprocess
import xml.etree.ElementTree as ET



def union_seconds(intervals,limit):
    rows=sorted((max(0.,a),min(limit,b)) for a,b in intervals if b>a and b>0 and a<limit)
    total=0.;end=-1.
    for a,b in rows:
        if a>end:total+=b-a;end=b
        elif b>end:total+=b-end;end=b
    return max(0.,total)


class Decoder:
    def __init__(self):self.refs={}
    def node(self,e):
        if 'ref' in e.attrib:return self.refs.get(e.attrib['ref'],dict(tag=e.tag,unresolved=e.attrib['ref']))
        value=dict(tag=e.tag,value=(e.text or '').strip(),attributes=dict(e.attrib),children=[])
        if 'id' in e.attrib:self.refs[e.attrib['id']]=value
        value['children']=[self.node(c) for c in e]
        return value


def nodes(value):
    yield value
    for c in value.get('children',[]):yield from nodes(c)


def numeric(value):
    try:return float(value['value'])
    except (ValueError,KeyError):return None


def formatted(value):
    a=value.get('attributes',{})
    return a.get('fmt') or a.get('name') or value.get('value') or value.get('tag','unknown')


def process_identity(fields):
    ordered=[v for k,v in fields.items() if 'process' in k]+list(fields.values())
    for value in ordered:
        for n in nodes(value):
            if n['tag']=='process':
                label=formatted(n);pid=None
                for c in nodes(n):
                    if c['tag']=='pid' and numeric(c) is not None:pid=int(numeric(c))
                if pid is None:
                    match=re.search(r'\((\d+)\)',label)
                    if match:pid=int(match[1])
                return label,pid
    return 'unattributed',None


def parse_table(path,schema,duration,carla_pids):
    decoder=Decoder();columns=[];count=0;invalid=0;intervals=[];by_process={};labels=Counter()
    threads=Counter();functions=Counter();cpu_weight=0.;example=[];states=Counter();channels=Counter()
    first_time=None;last_time=None;thread_states={};latencies=[];stack_categories=Counter();core_weights=Counter()
    hardware_rows=0;measurements=[];by_pass={};by_channel={}
    is_gpu=schema=='metal-gpu-intervals'
    for _,e in ET.iterparse(path,events=('end',)):
        if e.tag=='schema':
            columns=[dict(mnemonic=c.findtext('mnemonic') or c.findtext('name') or str(i),
                          name=c.findtext('name'),type=c.findtext('type') or c.findtext('engineering-type')) for i,c in enumerate(e.findall('col'))]
        elif e.tag=='row':
            values=[decoder.node(c) for c in e]
            fields={columns[i]['mnemonic'] if i<len(columns) else str(i):v for i,v in enumerate(values)}
            count+=1;label,pid=process_identity(fields)
            if len(example)<2:
                example.append({k:dict(type=v['tag'],value=v.get('value'),formatted=formatted(v)) for k,v in fields.items()})
            if is_gpu:
                state=formatted(fields['state']) if 'state' in fields else 'Active'
                states[state]+=1
                if state!='Active':e.clear();continue
                event=formatted(fields.get('event-label',{}))
                # This is the GPU track, not metal-application-intervals.
                # Named Vertex/Fragment/Compute encoders are real GPU spans
                # too; "GPU Execution" is only the unnamed subset.
                hardware=formatted(fields.get('channel-name',{})) in ('Vertex','Fragment','Compute')
                start=next((numeric(v) for k,v in fields.items() if k in ('start','start-time','begin','timestamp') or
                            ('start' in k and 'time' in k)),None)
                span=next((numeric(v) for k,v in fields.items() if 'duration' in k),None)
                if start is None:
                    start=next((numeric(v) for k,v in fields.items() if v['tag'] in ('start-time','time') and 'end' not in k),None)
                if start is None or span is None or start<0 or span<0 or start+span>duration*1e9*1.1:
                    if hardware:invalid+=1
                else:
                    row=(start/1e9,(start+span)/1e9)
                    # Physical execution spans, not application command-buffer
                    # lifetimes which may include queueing/CPU-to-GPU latency.
                    if hardware:
                        hardware_rows+=1;intervals.append(row)
                        first_time=row[0] if first_time is None else min(first_time,row[0])
                        last_time=row[1] if last_time is None else max(last_time,row[1])
                        key='carla' if pid in carla_pids else label
                        by_process.setdefault(key,[]).append(row)
                        channel=formatted(fields.get('channel-name',{}))
                        by_channel.setdefault(channel,[]).append(row)
                        if pid in carla_pids:
                            group=next((g for g,terms in (
                                ('Lumen',('Lumen','DiffuseIndirect','ScreenProbe','Radiosity')),
                                ('PrePass',('PrePass',)),('BasePass',('BasePass',)),
                                ('Volumetrics',('Volumetric','Fog')),
                                ('PostProcess',('Tonemap','FXAA','Temporal','PostProcess','Bloom','DOF')),
                                ('Copy/Blit',('BlitEncoder','Copy')))
                                if any(t in event for t in terms)),'Other')
                            by_pass.setdefault(group,[]).append(row)
                    for k,v in fields.items():
                        if any(s in k for s in ('label','encoder-type','command-buffer-label')):
                            labels[formatted(v)]+=1
                    if 'channel-name' in fields:channels[formatted(fields['channel-name'])]+=1
                    if pid in carla_pids and numeric(fields.get('start-latency',{})) is not None:
                        latencies.append(numeric(fields['start-latency'])/1e6)
            elif schema in ('time-profile','cpu-profile','cpu-sampling') and pid in carla_pids:
                weight=next((numeric(v) for k,v in fields.items() if 'weight' in k),None)
                if weight is None:weight=1.
                cpu_weight+=weight
                at=next((numeric(v) for k,v in fields.items() if k in ('time','sample-time')),None)
                if at is not None:
                    at/=1e9;first_time=at if first_time is None else min(first_time,at);last_time=at if last_time is None else max(last_time,at)
                for k,v in fields.items():
                    if k=='thread':threads[formatted(v)]+=weight
                    if k=='core':core_weights[formatted(v)]+=weight
                    if 'backtrace' in k or 'stack' in k:
                        frames=[n for n in nodes(v) if n['tag']=='frame']
                        if frames:functions[formatted(frames[0])]+=weight
                        symbols=' '.join(formatted(f) for f in frames)
                        group=next((g for g,terms in (
                            ('GPU/readback wait',('WaitUntilCompleted','waitUntilCompleted','WaitForGPU','ReadSurface','Readback')),
                            ('Metal presentation',('FMetalViewport::Present','RHIEndDrawingViewport')),
                            ('Lumen',('Lumen','DistanceField')),
                            ('Physics',('Chaos::','PhysX')),
                            ('Rendering/RHI',('RenderView','RenderDeferred','FMetal','FRHI')),
                            ('Task scheduling',('TaskGraph','FNamedTaskThread','FTaskBase')))
                            if any(t in symbols for t in terms)),'Other')
                        stack_categories[group]+=weight
            elif schema=='thread-state' and pid in carla_pids:
                span=next((numeric(v) for k,v in fields.items() if 'duration' in k),None)
                thread=next((formatted(v) for k,v in fields.items() if k=='thread'),'unknown')
                state=next((formatted(v) for k,v in fields.items() if k in ('state','thread-state')),'unknown')
                if span is not None:thread_states.setdefault(thread,Counter())[state]+=span/1e9
            elif schema in ('gpu-performance-device-state-intervals','device-thermal-state-intervals','metal-current-allocated-size'):
                if len(measurements)<5000:measurements.append({k:dict(value=numeric(v),formatted=formatted(v)) for k,v in fields.items()})
            e.clear()
    result=dict(schema=schema,rows=count,columns=columns,examples=example,
                observedTimeRangeSeconds=[first_time,last_time],measurements=measurements)
    if is_gpu:
        trusted=hardware_rows>0 and invalid==0
        representative=bool(first_time is not None and last_time-first_time>=duration*.8)
        ratio=union_seconds(intervals,duration)/duration*100 if trusted else None
        result.update(timingValid=trusted,invalidTimeRows=invalid,rawTimeUnit='nanoseconds',
                      busySeconds=union_seconds(intervals,duration) if trusted else None,
                      busyPercent=ratio if representative else None,representativeCoverage=representative,
                      logicalTraceUnionRatioDiagnosticOnly=ratio,
                      coveredSpanSeconds=(last_time-first_time) if first_time is not None else None,
                      coveredSpanBusyPercent=(100*union_seconds(intervals,duration)/(last_time-first_time)
                                              if trusted and last_time>first_time else None),
                      processBusySeconds={k:union_seconds(v,duration) for k,v in by_process.items()} if trusted else {},
                      channelUnionSeconds={k:union_seconds(v,duration) for k,v in by_channel.items()} if trusted else {},
                      carlaPassGroupUnionSeconds={k:union_seconds(v,duration) for k,v in by_pass.items()} if trusted else {},
                      stateRows=dict(states),hardwareExecutionRows=hardware_rows,
                      channels=dict(channels),carlaCpuToGpuLatencyMs=latencies,
                      labels=labels.most_common(30),intervals=intervals if len(intervals)<200000 else [],
                      warning='Union of Active Vertex/Fragment/Compute GPU-track intervals, not application lifetimes or ALU occupancy; short retained coverage is not a steady-state utilization measurement')
    else:
        result.update(carlaWeight=cpu_weight,carlaThreads=threads.most_common(20),carlaFirstFrames=functions.most_common(30),
                      carlaStackCategories=dict(stack_categories),carlaCoreWeights=dict(core_weights),
                      carlaThreadStates={k:dict(v) for k,v in thread_states.items()})
    return result


def run(args,timeout=45):
    p=subprocess.run(args,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,timeout=timeout)
    if p.returncode:raise ValueError('TRACE_EXPORT_FAILED: '+p.stderr[-800:])


def export(root,external_jobs=None):
    from build_scratch import directory
    observer=json.loads((root/'observer.json').read_bytes())
    if external_jobs is not None:
        extra=json.loads(Path(external_jobs).read_bytes())
        if not isinstance(extra,list) or len(extra)>8:raise ValueError('EXTERNAL_JOB_LIMIT')
        for job in extra:
            if (job.get('kind')!='game-performance' or Path(job.get('trace','')).name!=job.get('trace')
                or not job.get('trace','').endswith('.trace')):raise ValueError('EXTERNAL_JOB_INVALID')
        observer=dict(observer,jobs=observer['jobs']+extra)
    pids={s['carlaPid'] for s in observer['samples'] if s.get('carlaPid')}
    results=[]
    for job in observer['jobs']:
        if job['kind']!='game-performance':continue
        trace=root/job['trace']
        row=dict(phase=job['phase'],recordCode=job.get('code'),trace=str(trace),tables=[])
        try:
            if job.get('code')!=0:raise ValueError('RECORDING_NOT_COMPLETE')
            with directory(root) as scratch:
                toc=scratch/'toc.xml'
                run(['/usr/bin/xcrun','xctrace','export','--input',str(trace),'--toc','--output',str(toc)])
                tree=ET.parse(toc);summary=tree.find('.//run/info/summary')
                row['summary']={k:summary.findtext(k) for k in ('start-date','end-date','duration','instruments-version','template-name')}
                names=sorted({t.get('schema') for t in tree.findall('.//run/data/table') if t.get('schema')})
                row['schemas']=names;duration=float(row['summary']['duration'])
                selected=[n for n in names if n in ('metal-gpu-intervals','metal-application-intervals','time-profile','cpu-profile','cpu-sampling','thread-state',
                           'gpu-performance-device-state-intervals','device-thermal-state-intervals','metal-current-allocated-size',
                           'gpu-counter-value','metal-gpu-counter-intervals','metal-gpu-counter-profile')]
                if not any('gpu' in n for n in selected):
                    selected+=[n for n in names if 'gpu' in n and ('interval' in n or 'execution' in n)][:3]
                for i,name in enumerate(selected):
                    target=scratch/(str(i)+'.xml')
                    xpath='/trace-toc/run[@number="1"]/data/table[@schema="'+name+'"]'
                    run(['/usr/bin/xcrun','xctrace','export','--input',str(trace),'--xpath',xpath,'--output',str(target)])
                    row['tables'].append(parse_table(target,name,duration,pids))
                row['settings']=[e.text for e in tree.findall('.//summary/intruments-recording-settings/instrument//value') if e.text]
            sample=root/(job['phase']+'-carla.sample')
            if sample.exists():
                lines=sample.read_text(errors='replace').splitlines()
                row['nativeSampleRelevantLines']=[l for l in lines if any(k in l for k in (
                    'RenderThread','RHIThread','GameThread','FMetal','WaitUntilCompleted','semaphore_wait',
                    '__psynch_cvwait','mach_msg','FGenericPlatformProcess','FEngineLoop','FRHICommand'))][:100]
                row['nativeSampleBytes']=sample.stat().st_size
        except Exception as error:row['error']=str(error)[:1000]
        results.append(row)
        (root/'export-summary.json').write_text(json.dumps(dict(carlaPids=sorted(pids),traces=results),indent=2)+'\n')
        print(json.dumps(dict(phase=row['phase'],schemas=row.get('schemas'),error=row.get('error'),
                             tables=[dict(schema=t['schema'],rows=t['rows'],busyPercent=t.get('busyPercent')) for t in row['tables']])),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--root',required=True,type=Path)
    parser.add_argument('--external-jobs',type=Path);args=parser.parse_args()
    export(args.root,args.external_jobs)
