# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Measurement-only M1 observer. No product configuration, actuation or tuning."""
import json
import os
from pathlib import Path
import plistlib
import signal
import subprocess
import threading
import time


TRACE_PHASES={'P0-baseline','P1-visible-rgb','P3-visible-jpeg','D0-baseline','D1-visible-jpeg'}


def cpu_delta(before,after,elapsed):
    return max(0.,(after-before)*100/elapsed) if elapsed>0 and after>=before else None


def category(name,argv,own_pid,pid):
    low=name.lower()
    if pid==own_pid:return 'measurement'
    if 'carlaunreal' in low:return 'carla'
    if low in ('keyboardcontrol','carla-ego-runtime'):return 'driving-control/gateway'
    if 'qemu-system' in low:return 'controller-vm'
    if any(s in low for s in ('xctrace','dtservicehub','instruments','coresymbolication')):return 'profiler'
    if 'windowserver' in low:return 'window-server'
    if any(s in low for s in ('screensharing','ardagent')):return 'remote-desktop'
    if 'docker' in low or 'com.apple.virtualization' in low:return 'shared-docker/virtualization'
    if 'python' in low and 'AosEdge SDV Packages/' in argv:
        return 'presenter' if 'serve' in argv and 'ui' in argv else 'product-helper'
    return 'background'


def command(args,timeout=5):
    try:
        p=subprocess.run(args,capture_output=True,text=True,timeout=timeout)
        return dict(code=p.returncode,stdout=p.stdout[:16000],stderr=p.stderr[:1200])
    except subprocess.TimeoutExpired:return dict(code='TIMEOUT',stdout='',stderr='')


def vm_counters(text):
    import re
    size=re.search(r'page size of (\d+) bytes',text)
    counters={}
    for line in text.splitlines():
        pair=re.fullmatch(r'([^:]+):\s+(\d+)\.?',line.strip())
        if pair:counters[pair[1]]=int(pair[2])
    return dict(pageSize=int(size[1]) if size else None,counters=counters)


def accelerator_statistics(data):
    rows=[]
    def visit(node):
        if isinstance(node,dict):
            stats=node.get('PerformanceStatistics')
            if isinstance(stats,dict):
                selected={k:v for k,v in stats.items() if isinstance(v,(int,float)) and
                          any(word in k.lower() for word in ('utilization','memory','bytes'))}
                rows.append(selected)
            for v in node.values():visit(v)
        elif isinstance(node,list):
            for v in node:visit(v)
    visit(data)
    return rows


class Observer:
    def __init__(self,output,psutil):
        self.output=Path(output)/'profiling';self.output.mkdir(mode=0o700)
        self.psutil=psutil;self.rows=[];self.previous={};self.previous_threads={}
        self.thread=None;self.cancel=threading.Event();self.jobs=[];self.errors=[]
        self.phase=None;self.started=time.monotonic();self.last_at=None
        self.lock=threading.Lock();self.last_thermal=0.;self.thermal=None
        psutil.cpu_percent(percpu=True)
        self.host=dict(logicalCpus=psutil.cpu_count(),physicalCpus=psutil.cpu_count(logical=False),
                       memoryBytes=psutil.virtual_memory().total,
                       os=command(['/usr/bin/sw_vers','-productVersion']),
                       acPower=command(['/usr/bin/pmset','-g','batt']),
                       powerPolicy=command(['/usr/bin/pmset','-g','custom']),
                       gpuUtilizationMethod='Metal encoder intervals; IOKit counters are unvalidated',
                       powerFrequencyStatus='powermetrics requires root; no access or settings changed')

    def phase_start(self,name,start,warmup,seconds):
        if self.thread and self.thread.is_alive():
            raise ValueError('PROFILING_WINDOW_OVERLAPPED')
        self.phase=name;self.measure_begin=start+warmup;self.measure_end=self.measure_begin+seconds
        if name in TRACE_PHASES:
            self.thread=threading.Thread(target=self.capture,args=(name,self.measure_begin+8),daemon=True)
            self.thread.start()

    def sample(self,control):
        start=time.monotonic();now=start;elapsed=now-self.last_at if self.last_at else None
        self.last_at=now;processes=[];threads=[];next_previous={};carla_pid=None
        denied=0
        for p in self.psutil.process_iter(['pid','name','cpu_times','memory_info','create_time','num_threads']):
            try:
                a=p.info;cpu=a['cpu_times'];rss=a['memory_info'];identity=(p.pid,a['create_time'])
                if cpu is None or rss is None:continue
                total=cpu.user+cpu.system;next_previous[identity]=total
                percent=cpu_delta(self.previous[identity],total,elapsed) if elapsed and identity in self.previous else None
                name=a.get('name') or 'unknown';argv=''
                if 'python' in name.lower():
                    try:argv=' '.join(p.cmdline())
                    except self.psutil.Error:pass
                group=category(name,argv,os.getpid(),p.pid)
                if group=='carla':
                    carla_pid=p.pid
                    for t in p.threads():
                        tkey=(identity,t.id);value=t.user_time+t.system_time
                        old=self.previous_threads.get(tkey)
                        if elapsed and old is not None:
                            threads.append(dict(tid=t.id,cpuPercent=cpu_delta(old,value,elapsed)))
                        self.previous_threads[tkey]=value
                if group!='background' or percent is not None and percent>=.25:
                    processes.append(dict(pid=p.pid,name=name,category=group,cpuPercent=percent,
                                          rssBytes=rss.rss,threads=a['num_threads']))
            except (self.psutil.NoSuchProcess,self.psutil.AccessDenied,self.psutil.ZombieProcess):denied+=1
        self.previous=next_previous
        # No argv, environment, credentials, paths or arbitrary process memory retained.
        processes.sort(key=lambda r:r['cpuPercent'] or 0,reverse=True)
        vm=self.psutil.virtual_memory();swap=self.psutil.swap_memory()
        try:
            raw=subprocess.check_output(['/usr/sbin/ioreg','-r','-a','-c','IOAccelerator'],timeout=3)
            gpu=accelerator_statistics(plistlib.loads(raw))
        except (subprocess.SubprocessError,ValueError):gpu=[]
        counters=vm_counters(command(['/usr/bin/vm_stat'])['stdout'])
        if now-self.last_thermal>=10:
            self.thermal=command(['/usr/bin/pmset','-g','therm']);self.last_thermal=now
        with self.lock:
            instrumented=any(j['spawnMonotonic']<=now and (j.get('exitMonotonic') is None or now<=j['exitMonotonic'])
                             for j in self.jobs)
        self.rows.append(dict(at=now,wallUnixTime=time.time(),phase=self.phase,
            measurement=self.measure_begin<=now<=self.measure_end,instrumentProcessActive=instrumented,
            perCoreCpuPercent=self.psutil.cpu_percent(percpu=True),
            availableBytes=vm.available,wiredBytes=vm.wired,usedBytes=vm.used,swapBytes=swap.used,
            diskIo=self.psutil.disk_io_counters()._asdict(),vmCounters=counters,thermal=self.thermal,
            iokitUnvalidated=gpu,processes=processes[:40],carlaPid=carla_pid,
            carlaThreads=sorted(threads,key=lambda r:r['cpuPercent'] or 0,reverse=True)[:16],
            unreadableProcesses=denied,controller=control,observerSeconds=time.monotonic()-start))
        if len(self.rows)>1200:raise ValueError('PROFILE_RETENTION_LIMIT')

    def owned_process(self,args,log,job,limit):
        p=None
        with log.open('w') as stream:
            try:
                p=subprocess.Popen(args,stdout=stream,stderr=subprocess.STDOUT,start_new_session=True)
                job['pid']=p.pid;deadline=time.monotonic()+limit
                while p.poll() is None:
                    if self.cancel.wait(.1) or time.monotonic()>deadline:
                        job['interrupted']=True;os.killpg(p.pid,signal.SIGINT)
                        try:p.wait(timeout=8)
                        except subprocess.TimeoutExpired:
                            os.killpg(p.pid,signal.SIGTERM);p.wait(timeout=5)
                        break
                return p.returncode
            finally:
                if p is not None and p.poll() is None:
                    os.killpg(p.pid,signal.SIGTERM);p.wait(timeout=5)

    def capture(self,name,due):
        if self.cancel.wait(max(0,due-time.monotonic())):return
        job=dict(phase=name,kind='game-performance',spawnMonotonic=time.monotonic(),spawnUnixTime=time.time(),
                 trace=name+'.trace',recordSeconds=15)
        with self.lock:self.jobs.append(job)
        try:
            args=['/usr/bin/xcrun','xctrace','record','--template','Game Performance','--all-processes',
                  '--time-limit','15s','--output',str(self.output/job['trace'])]
            job['code']=self.owned_process(args,self.output/(name+'-trace.log'),job,60)
            job['exitMonotonic']=time.monotonic();job['exitUnixTime']=time.time()
            job['traceExists']=(self.output/job['trace']).exists()
            if job['code']!=0:self.errors.append(name+':TRACE_NOT_COMPLETE')
            # Native sample is an independent CPU-stack observation, not a debugger or code injection.
            pids=[p.pid for p in self.psutil.process_iter(['name']) if (p.info['name'] or '').lower()=='carlaunreal']
            if len(pids)==1 and not self.cancel.is_set() and time.monotonic()+20<self.measure_end:
                sample=dict(phase=name,kind='cpu-stack',spawnMonotonic=time.monotonic(),spawnUnixTime=time.time())
                with self.lock:self.jobs.append(sample)
                sample['code']=self.owned_process(['/usr/bin/sample',str(pids[0]),'3','5','-mayDie','-file',
                    str(self.output/(name+'-carla.sample'))],self.output/(name+'-sample.log'),sample,25)
                sample['exitMonotonic']=time.monotonic();sample['exitUnixTime']=time.time()
        except Exception as exc:
            self.errors.append(name+':'+type(exc).__name__)
            job['exitMonotonic']=time.monotonic();job['exitUnixTime']=time.time()

    def phase_end(self):
        # Recording duration excludes launch/save/symbolication. Keep this
        # post-measurement drain outside the next profile and its statistics.
        if self.thread:self.thread.join(30)
        if self.thread and self.thread.is_alive():raise ValueError('PROFILING_WINDOW_DID_NOT_FINISH')
        self.save()

    def save(self):
        (self.output/'observer.json').write_text(json.dumps(dict(host=self.host,samples=self.rows,
             jobs=self.jobs,errors=self.errors,wallSeconds=time.monotonic()-self.started),indent=2)+'\n')

    def close(self):
        self.cancel.set()
        if self.thread:self.thread.join(16)
        self.save()
        if self.thread and self.thread.is_alive():raise ValueError('PROFILE_HELPER_EXIT_UNCONFIRMED')
