# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""M1 render feasibility experiment, using only transient native console CVars.

The fixed loopback console RPC already exists in the pinned CARLA server.
This adapter exposes no arbitrary RPC, command, filesystem or vehicle control.
The selected source remains the only physics/tick/control owner.
"""
import csv
import json
from pathlib import Path
import socket
import struct
import time
import subprocess

from vision_camera import Probe, REFERENCE, require


CVARS = (
    'r.TemporalAA.HistoryScreenPercentage', 'r.AntiAliasingMethod',
    'r.Lumen.DiffuseIndirect.Allow', 'r.Lumen.Reflections.Allow',
    'r.Lumen.ScreenProbeGather.DownsampleFactor',
    'r.LumenScene.Radiosity.ProbeSpacing', 'r.Lumen.TraceMeshSDFs.Allow',
    'r.SkylightIntensityMultiplier', 'r.ScreenPercentage',
    'r.Streaming.MipBias', 'r.Streaming.PoolSize', 'r.MaxAnisotropy',
    'r.ViewDistanceScale', 'r.StaticMeshLODDistanceScale', 'r.SkeletalMeshLODBias',
    'r.MaterialQualityLevel', 'r.VolumetricCloud', 'r.VolumetricFog',
    'r.AmbientOcclusionLevels', 'r.SSS.Scale',
    'r.ProfileGPU.ShowUI', 'r.ProfileGPU.Screenshot',
)
OBSERVED = CVARS + ('t.MaxFPS', 'r.VSync', 'r.DynamicGlobalIlluminationMethod',
    'r.ReflectionMethod', 'sg.GlobalIlluminationQuality', 'sg.AntiAliasingQuality',
    'r.TemporalAA.Quality', 'r.RHICmdBypass', 'r.OneFrameThreadLag',
    'r.DistanceFieldAO', 'r.ShadowQuality', 'r.Streaming.PoolSize',
    'rhi.Metal.RuntimeDebugLevel','t.IdleWhenNotForeground')
TAA = {'r.TemporalAA.HistoryScreenPercentage': 100}
FXAA = dict(TAA, **{'r.AntiAliasingMethod': 1})
GI_OFF = {'r.Lumen.DiffuseIndirect.Allow': 0, 'r.Lumen.Reflections.Allow': 0}
LUMEN_LOW = {'r.Lumen.ScreenProbeGather.DownsampleFactor': 32,
             'r.LumenScene.Radiosity.ProbeSpacing': 8,
             'r.Lumen.TraceMeshSDFs.Allow': 0}
LIT_FAST = dict(FXAA, **GI_OFF, **{'r.SkylightIntensityMultiplier': 3})
MEMORY_BALANCED = dict(LIT_FAST,**{'r.Streaming.MipBias':1,'r.Streaming.PoolSize':1500,'r.MaxAnisotropy':2})
GEOMETRY_FAST = dict(MEMORY_BALANCED,**{'r.ViewDistanceScale':.5,
                    'r.StaticMeshLODDistanceScale':2,'r.SkeletalMeshLODBias':1})
MINIMUM_LIT = dict(GEOMETRY_FAST,**{'r.MaterialQualityLevel':0,'r.VolumetricCloud':0,
                  'r.VolumetricFog':0,'r.AmbientOcclusionLevels':0,'r.SSS.Scale':0})


def pack(value):
    """Small MessagePack subset for the exact existing native CARLA RPC."""
    if value is None: return b'\xc0'
    if type(value) is bool: return b'\xc3' if value else b'\xc2'
    if type(value) is int and 0 <= value < 128: return bytes([value])
    if isinstance(value, str):
        b = value.encode('ascii')
        require(len(b) < 1024, 'CONSOLE_REQUEST_LIMIT')
        return ((bytes([0xa0 + len(b)]) if len(b) < 32 else
                 b'\xd9' + bytes([len(b)]) if len(b) < 256 else
                 b'\xda' + struct.pack('>H', len(b))) + b)
    if isinstance(value, list) and len(value) < 16:
        return bytes([0x90 + len(value)]) + b''.join(pack(v) for v in value)
    raise ValueError('CONSOLE_REQUEST_TYPE')


def unpack(data, at=0, depth=0):
    require(depth < 16, 'CONSOLE_RESPONSE_DEPTH')
    if at >= len(data): raise EOFError
    code = data[at]; at += 1
    if code < 128: return code, at
    if code >= 224: return code-256, at
    if code in (0xc0, 0xc2, 0xc3): return {0xc0: None, 0xc2: False, 0xc3: True}[code], at
    if code in (0xcc, 0xcd, 0xce, 0xcf, 0xd0, 0xd1, 0xd2, 0xd3):
        fmt = {0xcc:'B',0xcd:'H',0xce:'I',0xcf:'Q',0xd0:'b',0xd1:'h',0xd2:'i',0xd3:'q'}[code]
        size = struct.calcsize(fmt)
        if at+size > len(data): raise EOFError
        return struct.unpack('>'+fmt, data[at:at+size])[0], at+size
    if 0xa0 <= code <= 0xbf: length = code-0xa0
    elif code in (0xd9, 0xda, 0xdb):
        size = {0xd9:1,0xda:2,0xdb:4}[code]
        if at+size > len(data): raise EOFError
        length = int.from_bytes(data[at:at+size], 'big'); at += size
    elif 0x90 <= code <= 0x9f:
        values=[]
        for _ in range(code-0x90):
            value, at = unpack(data, at, depth+1); values.append(value)
        return values, at
    else: raise ValueError('CONSOLE_RESPONSE_TYPE')
    require(length <= 16384, 'CONSOLE_RESPONSE_LIMIT')
    if at+length > len(data): raise EOFError
    return data[at:at+length].decode('utf-8'), at+length


def native_rpc(method, arguments):
    require(method in ('version', 'console_command'), 'CONSOLE_METHOD_DENIED')
    request = pack([0, 1, method, [[False], *arguments]])
    with socket.create_connection(('127.0.0.1', 2000), timeout=8) as stream:
        stream.sendall(request); data=b''
        while True:
            chunk=stream.recv(4096)
            require(bool(chunk), 'CONSOLE_RESPONSE_CLOSED'); data += chunk
            require(len(data) <= 32768, 'CONSOLE_RESPONSE_LIMIT')
            try: response, end = unpack(data)
            except EOFError: continue
            require(end == len(data) and len(response) == 4 and response[:3] == [1,1,None],
                    'CONSOLE_RPC_FAILED')
            return response[3]


class Console:
    def __init__(self, scratch):
        self.scratch=Path(scratch); self.original=None; self.changed=False; self.events=[]
        require(self.scratch.is_dir() and ' ' not in str(self.scratch), 'CONSOLE_SCRATCH_INVALID')
        self.version=native_rpc('version', [])

    def send(self, command):
        result=native_rpc('console_command', [command])
        require(result == [[1, True]], 'NATIVE_CONSOLE_REJECTED')

    def snapshot(self):
        target=self.scratch/'cvars.csv'
        if target.exists(): target.unlink()  # exact owned scratch output only
        self.send('DumpCVars -csv='+str(target))
        deadline=time.monotonic()+3
        while not target.is_file() and time.monotonic()<deadline:time.sleep(.05)
        require(target.is_file() and target.stat().st_size < 4*1024**2, 'CVAR_DUMP_MISSING')
        raw=target.read_bytes()
        encoding='utf-16' if raw.startswith((b'\xff\xfe',b'\xfe\xff')) else 'utf-8-sig'
        values={r['NAME'].lower():r for r in csv.DictReader(raw.decode(encoding).splitlines())}
        selected={name:values[name.lower()] for name in OBSERVED if name.lower() in values}
        require(set(CVARS) <= selected.keys(), 'REQUIRED_RENDER_CVAR_MISSING')
        return selected

    def begin(self):
        self.original=self.snapshot()
        return self.original

    def apply(self, changes):
        require(self.original is not None and set(changes) <= set(CVARS), 'RENDER_CHANGE_DENIED')
        # Always restore the complete baseline before each independent ablation.
        expected={name:self.original[name]['VALUE'] for name in CVARS}
        expected.update({name:str(value) for name,value in changes.items()})
        expected.update({'r.ProfileGPU.ShowUI':'0','r.ProfileGPU.Screenshot':'0'})
        self.changed=True
        for name,value in expected.items():
            require(all(c in '0123456789+-.eE' for c in value), 'CVAR_VALUE_NOT_NUMERIC')
            self.send(name+' '+value)
        actual=self.snapshot()
        require(all(float(actual[k]['VALUE']) == float(v) for k,v in expected.items()),
                'RENDER_SETTINGS_NOT_APPLIED')
        return actual

    def profile_gpu(self):
        self.send('ProfileGPU')

    def restore(self):
        if not self.changed: return True
        for name in CVARS: self.send(name+' '+self.original[name]['VALUE'])
        actual=self.snapshot()
        restored=all(float(actual[k]['VALUE'])==float(self.original[k]['VALUE']) for k in CVARS)
        require(restored, 'RENDER_RESTORATION_UNCONFIRMED')
        self.changed=False
        return restored


def definitions(profile):
    if profile.startswith('render-scene-'):
        from vision_scene import definitions as scene_definitions
        return scene_definitions(profile)
    def phase(name, changes=None, capture=True, width=1280, height=720, seconds=35):
        config=dict(REFERENCE,render=changes or {},width=width,height=height,seconds=seconds)
        return name,capture,capture,capture,config
    if profile=='render-recovery-static':
        return [phase('C0-reference-restored',seconds=45),
                phase('C1-geometry-budget',GEOMETRY_FAST,seconds=45),
                phase('C2-geometry-no-camera',GEOMETRY_FAST,capture=False,seconds=30)]
    if profile=='render-recovery-motion':
        return [phase('V0-reference-restored',seconds=60),
                phase('V1-geometry-budget',GEOMETRY_FAST,seconds=120),
                phase('V2-reference-restored-repeat',seconds=45)]
    if profile=='render-metal-static':
        return [phase('Z0-metal-validation-off-reference',seconds=45),
                phase('Z1-metal-validation-off-geometry',GEOMETRY_FAST,seconds=45)]
    if profile=='render-metal-motion':
        return [phase('W0-metal-validation-off-geometry',GEOMETRY_FAST,seconds=120)]
    if profile=='render-static':
        return [phase('R00-no-camera',capture=False),
                phase('R01-reference'), phase('R02-taa-history-100',TAA),
                phase('R03-fxaa',FXAA), phase('R04-no-lumen',GI_OFF),
                phase('R05-cheaper-lumen',dict(TAA,**LUMEN_LOW)),
                phase('R06-no-lumen-fxaa',dict(FXAA,**GI_OFF)),
                phase('R07-lit-fast',LIT_FAST),
                phase('R08-lit-fast-sky5',dict(LIT_FAST,**{'r.SkylightIntensityMultiplier':5})),
                phase('R09-lit-fast-view70',dict(LIT_FAST,**{'r.ScreenPercentage':70})),
                phase('R09b-texture-budget',MEMORY_BALANCED),
                phase('R10-diagnostic-floor',dict(LIT_FAST,**{'r.ScreenPercentage':50}),width=640,height=360),
                phase('R11-reference-repeat'),
                phase('R12-lit-fast-no-camera',LIT_FAST,capture=False)]
    require(profile=='render-motion','RENDER_PROFILE_INVALID')
    return [phase('T00-reference',seconds=60),
            phase('T01-cheaper-lumen',dict(TAA,**LUMEN_LOW),seconds=60),
            phase('T02-lit-fast',LIT_FAST,seconds=180),
            phase('T03-lit-fast-view70',dict(LIT_FAST,**{'r.ScreenPercentage':70}),seconds=60),
            phase('T03b-texture-budget',MEMORY_BALANCED,seconds=60),
            phase('T03c-geometry-budget',GEOMETRY_FAST,seconds=60),
            phase('T03d-diagnostic-minimum-lit',MINIMUM_LIT,seconds=60),
            phase('T04-reference-repeat',seconds=60),
            phase('T05-lit-fast-no-camera',LIT_FAST,capture=False,seconds=30)]


class RenderProbe(Probe):
    def __init__(self, *args, console, expected_metal_debug=None, **kwargs):
        super().__init__(*args, **dict(kwargs,profile='camera'))
        self.profile=kwargs['profile']; self.console=console
        self.definitions=definitions(self.profile)
        self.render_events=[]
        self.expected_metal_debug=expected_metal_debug

    def detailed_trace(self, name):
        """Separate diagnostic window, never included in reported throughput."""
        job=dict(phase=name,kind='game-performance',spawnMonotonic=time.monotonic(),
                 spawnUnixTime=time.time(),trace=name+'.trace',recordSeconds=8,
                 outsideMeasurement=True)
        self.observer.jobs.append(job)
        try:
            pids={s['carlaPid'] for s in self.observer.rows if s.get('carlaPid')}
            require(len(pids)==1,'EXACT_RENDERER_REQUIRED')
            job.update(template='Metal System Trace',targetPid=next(iter(pids)))
            args=['/usr/bin/xcrun','xctrace','record','--template','Metal System Trace',
                  '--attach',str(job['targetPid']),'--time-limit','8s','--window','8s',
                  '--output',str(self.observer.output/job['trace'])]
            job['code']=self.observer.owned_process(args,self.observer.output/(name+'-trace.log'),job,180)
        except Exception as error:job['error']=type(error).__name__
        finally:
            job['exitMonotonic']=time.monotonic();job['exitUnixTime']=time.time()
            job['traceExists']=(self.observer.output/job['trace']).exists()
            self.observer.save()

    def phase_run(self, definition, psutil):
        name,_,_,_,config=definition
        self.seconds=config['seconds']; self.warmup=8
        actual=self.console.apply(config['render'])
        self.render_events.append(dict(phase=name,at=time.time(),applied=actual))
        super().phase_run(definition,psutil)
        if name in ('R01-reference','R07-lit-fast','T00-reference','T02-lit-fast'):
            started=time.time()
            try:
                self.console.profile_gpu(); time.sleep(1.5)
                code='REQUESTED'
            except ValueError as error:code=str(error)
            self.render_events.append(dict(phase=name,gpuProfileRequested=started,
                                          status=code,afterMeasurement=True))
        if name in ('R01-reference','T00-reference','T02-lit-fast','V0-reference-restored','V1-geometry-budget') and self.observer:
            self.detailed_trace(name)

    def run(self):
        before=self.console.begin()
        startup_proof=None
        if self.expected_metal_debug is not None:
            # FMetalDevice::CreateDevice changes the referenced global before
            # constructing the device. FConsoleVariableRef::MainValue is a
            # separate copy: DumpCVars is not readback of that cached device.
            import psutil
            matches=[p for p in psutil.process_iter(['name','cmdline'])
                     if p.info['name']=='CarlaUnreal']
            require(len(matches)==1,'EXACT_RENDERER_REQUIRED')
            flag='-MetalRuntimeDebugLevel='+str(self.expected_metal_debug)
            require((matches[0].info['cmdline'] or []).count(flag)==1,
                    'METAL_STARTUP_FLAG_NOT_APPLIED')
            startup_proof=dict(flag=flag,pid=matches[0].pid,argvVerified=True,
                consoleMainValue=before['rhi.Metal.RuntimeDebugLevel']['VALUE'],
                cachedDeviceLevelDirectlyMeasured=False,
                interpretation='Pinned FMetalDevice::CreateDevice applies argv before device construction; console MainValue is not device readback')
        try: return super().run()
        finally:
            restored=self.console.restore()
            (self.output/'render-settings.json').write_text(json.dumps(dict(
                original=before,phases=self.render_events,restored=restored,
                persistentConfigurationChanged=False,serverVersion=self.console.version,
                startupMetalProof=startup_proof),indent=2)+'\n')
