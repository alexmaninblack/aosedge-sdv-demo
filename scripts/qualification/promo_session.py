# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""R-001 scenario owner; installation/build/signing are separate prerequisites.

Only --run-session enters this module. No target activity occurs during planning.
"""
import json
import os
from pathlib import Path
import re
import shlex
import time
from uuid import UUID, uuid4

import journey as j
import remote_harness as h
from promo_capture_campaign import CANDIDATE, capture_plan, media_parts, observed_mark


def configuration(path):
    path = h.unlinked(path)
    h.require(path.stat().st_uid == os.getuid() and path.stat().st_mode & 0o777 == 0o600
              and path.stat().st_size < 16384, 'PROMO_PRIVATE_PLAN_REQUIRED')
    value = h.parse(path.read_bytes())
    fields = {'schemaVersion','scenario','mode','config','journey','workspace','nativeBuild',
              'nativeRunId','records','session','retireTest'}
    media_fields={'dmg','remoteDmg','mediaRecords'}
    h.require(set(value) in (fields,fields|media_fields) and value['schemaVersion'] == 1
              and value['scenario'] == 'promo-capture' and value['mode'] == 'fresh', 'PROMO_SESSION_PLAN_INVALID')
    for name in ('config','journey','workspace','nativeBuild','records'):
        p = Path(value[name]); h.require(p.is_absolute() and str(p) == value[name] and '..' not in p.parts,
                                        'PROMO_SESSION_PATH_INVALID'); h.unlinked(p)
    h.require('/.local/remote-qualification/' in value['records'] and not Path(value['records']).exists(),
              'NEW_PROMO_RECORDS_REQUIRED')
    h.require(re.fullmatch('promo-[0-9]{8}-[0-9]{4}', value['session']) is not None, 'PROMO_SESSION_INVALID')
    h.require(re.fullmatch('native-ui-live-[0-9]{8}-[a-z0-9]+', value['nativeRunId']) is not None,
              'PROMO_NATIVE_RUN_ID_INVALID')
    if value['retireTest'] is not None:
        h.require(str(UUID(value['retireTest'])) == value['retireTest'], 'PROMO_RETIRE_TARGET_INVALID')
    return value


class Session:
    def __init__(self, plan, request, transport, config, journal):
        self.plan, self.request, self.transport, self.config = plan, request, transport, config
        self.root, self.journal = Path(plan['records']), journal
        self.runner = j.Runner(journal, j.Remote(transport,config))
        self.context = {}; self.native = None; self.recorder = None; self.screen = None
        self.clips = []; self.marks = []; self.active = None; self.touched = False
        self.retirement_completed = False; self.reconciliations = []; self.master_owned = False
        self.media=None;self.mount_owned=False
        self.master = Path('/Volumes/SDV-Dev/sdv/promo-capture')/plan['session']
        self.edits = Path.home()/'Claude/Projects/AosEdge promotion/video/capture/sessions'/plan['session']
        self.python = config['packageRoot']+'/demo-artifacts/aosedge-sdv-demo/host-runtime/python/bin/python3.12'

    def phase(self,name,visible):
        if not self.master_owned:
            h.require(not self.master.exists(),'PROMO_DELIVERY_ALREADY_EXISTS')
            self.master.mkdir(parents=True,mode=0o700)
            h.atomic(self.master/'delivery-owner.json',dict(session=self.plan['session'],records=str(self.root)))
            self.master_owned=True
        row=dict(phase=name,utc=h.utc(),visible=visible.replace('\u2014','-').replace('\u2013','-'))
        pending=self.master/'session-status.pending'
        with pending.open('x') as stream:stream.write(json.dumps(row,ensure_ascii=True)+'\n')
        pending.replace(self.master/'session-status.json')

    def step(self, identity, kind, args=None, timeout=360):
        self.phase(identity,'background: '+identity+'; '+('Presenter and simulator may be visible' if self.context.get('runId') else 'preparing the fresh Test'))
        spec=dict(id=identity,kind=kind,args=args or {},timeout=timeout)
        row = self.runner.run_step(spec,self.context)
        self.context = j.context_from(h.read_attempts(self.root))
        if row['outcome']!='PASS' and kind in ('presenter','presenter-start','shutdown') and row.get('prepared'):
            # Existing worker reconcile modes only read the journaled operation;
            # they never submit it again, including after a COMPLETED post-check failure.
            resolved=self.runner.run_step(spec,self.context,previous=row)
            if resolved['outcome']=='PASS':
                self.reconciliations.append(dict(step=identity,originalCode=row.get('code'),outcome='PASS',actionReplayed=False))
                h.atomic(self.root/'reconciliations.json',self.reconciliations)
            row=resolved;self.context=j.context_from(h.read_attempts(self.root))
        h.require(row['outcome'] == 'PASS', 'PROMO_'+identity.upper().replace('-','_')+'_UNCONFIRMED')
        return row.get('observations',{}).get('facts',{})

    def probe(self):
        from promo_capture_install import permission_probe, helper_root
        v = permission_probe(self.transport,helper_root(self.transport),'guard-'+uuid4().hex[:16])
        h.require(v.get('screenRecordingPermitted') is True,'SCREEN_RECORDING_PERMISSION_REQUIRED')
        try:h.atomic(self.root/('guard-preflight-'+uuid4().hex+'.json'),v)
        except OSError:v['guardEvidenceCode']='GUARD_PREFLIGHT_EVIDENCE_UNAVAILABLE'
        return v

    def preflight(self):
        from native_controls_campaign import preflight
        from promo_capture_install import reconcile_signature, helper_root
        h.require(self.config['manifestSha256'] == CANDIDATE['manifestSha256']
                  and self.config['image'] == '6.1.1-maninblack.42/main-qemuarm64'
                  and self.config.get('cloudDomain') == 'aoscloud.io' and self.config.get('cloudOwners')
                  and 'retainedTest' not in self.config, 'PROMO_EXACT_FRESH_PRODUCTION_SCOPE_REQUIRED')
        h.require(self.master_owned and (not self.edits.exists() or getattr(self,'continuing',False)),
                  'PROMO_DELIVERY_ALREADY_EXISTS')
        if getattr(self,'continuing',False):self.edit_folder()
        # Native build receipt must bind current qualification source, not merely
        # the same bundle ID. Do not compile/sign/install as a surprise here.
        from native_ui_live import BUNDLE, SIGNER
        build = Path(self.plan['nativeBuild']); r = h.parse((build/'build-receipt.json').read_bytes())
        rows = [v for v in r['apps'] if v['bundleId'] == BUNDLE]
        pins = [v for k,v in r['inputs'].items() if k.endswith('/native/NativeUIRunner.swift')]
        h.require(len(rows) == 1 and r['signatureIdentity'] == SIGNER
                  and pins == [h.digest(Path(__file__).parent/'native/NativeUIRunner.swift')]
                  and h.digest(build/rows[0]['app']/'Contents/MacOS'/rows[0]['executable']) == rows[0]['sha256'],
                  'CURRENT_SIGNED_NATIVE_RUNNER_REQUIRED')
        signature=reconcile_signature(self.transport,helper_root(self.transport),self.root)
        h.require(signature.get('signatureIdentity') is not None and 'code' not in signature,
                  signature.get('code','CAPTURE_SIGNATURE_NOT_VERIFIED'))
        from promo_capture_install import remote_python
        remote_python(self.transport,"import subprocess;names=subprocess.run(['/bin/ps','-axo','comm='],capture_output=True,text=True,check=True).stdout.splitlines();assert not any(n.endswith('/AosEdge Promo Capture.app/Contents/MacOS/PromoCapture') or n.endswith('/Native UI Runner.app/Contents/MacOS/NativeUIRunner') for n in names),'PROMO_OTHER_HELPER_ACTIVE'",15)
        self.screen = self.probe()
        result = preflight(self.transport,self.config,self.context.get('runId',self.plan['retireTest']),self.plan['nativeRunId'])
        h.require(result['outcome'] == 'PASS',result.get('code','PROMO_CLOUD_PREFLIGHT_BLOCKED'))
        self.layout=self.normal_layout()
        self.disk_guard()
        if 'dmg' in self.plan:
            import campaign,ui_pilot
            spec=campaign.media_input(Path(self.plan['dmg']),self.config,self.plan['remoteDmg'],self.transport['user'])
            h.require(spec['sha256']==CANDIDATE['dmgSha256'] and spec['bytes']==CANDIDATE['dmgBytes'],'PROMO_MEDIA_PIN_CHANGED')
            self.media=campaign.Media(self.transport,self.config,spec)
            verified=ui_pilot.verified_media(Path(self.plan['mediaRecords']),spec)
            h.require(verified is not None,'VERIFIED_MEDIA_REQUIRED')
            if self.media.file_identity()!=verified['observations']['remoteIdentity']:
                h.atomic(self.root/'media-consumer-reverification.json',self.media.transfer(reconcile=True))
            self.mount_owned=not self.media.attached()
            self.phase('media-mount','background: mounting the existing verified signed Setup input; nothing new on screen')
            h.atomic(self.root/'media-mount.json',self.media.mount())
        import ui_m1
        self.tools, pin = ui_m1.prepare(self.transport,Path(self.plan['workspace']),Path(__file__).resolve().parents[2],
                                      self.python,allow_downloads=False)
        h.atomic(self.root/'browser-tools.json',pin)
        return dict(candidate=CANDIDATE,screen=self.screen,compatibility=result['facts'],testPolicy='FRESH_FACTORY')

    def normal_layout(self):
        payload=dict(config=self.config,kind='observe',args={},phase='observe',requestId=str(uuid4()),expectedRun=self.context.get('runId',self.plan['retireTest']))
        program=j.WORKER.read_text()+'\nREQUEST='+repr(payload)+'''
answer=None
try:
 with contextlib.redirect_stdout(io.StringIO()),contextlib.redirect_stderr(io.StringIO()):
  w=Worker(REQUEST)
  with w.imports():
   w.binding(allow_empty=True)
   from aosedge_demo_orchestrator.host_runtime import selected
   from aosedge_demo_orchestrator.workspace import geometry
   r=subprocess.run([str(selected(w.state).entry('presenter')),'screen'],capture_output=True,text=True,check=True,timeout=5)
   v=json.loads(r.stdout);require(v.get('desktopState')=='UNLOCKED','TARGET_DESKTOP_NOT_UNLOCKED')
   answer=dict(browserBounds=geometry(v,combined=True)['browser'])
except Exception as e:answer=dict(code=fixed_code(str(e)) or 'PROMO_NORMAL_LAYOUT_UNAVAILABLE')
print(json.dumps(answer))
'''
        r=h.parse(h.remote(self.transport,shlex.quote(self.python)+" -I -B - <<'PROMO_LAYOUT_READ'\n"+program+'\nPROMO_LAYOUT_READ\n',timeout=25))
        h.require('code' not in r,r.get('code','PROMO_NORMAL_LAYOUT_UNAVAILABLE'));return r

    def disk_guard(self):
        from promo_capture_install import remote_python
        r = h.parse(remote_python(self.transport,"import json,shutil;from pathlib import Path;print(json.dumps(dict(free=shutil.disk_usage(Path.home()).free)))",15))
        h.require(r['free'] >= 60*1024**3,'PROMO_M1_60GIB_FREE_REQUIRED')
        return r

    def retire(self):
        """One dispatch to the normal lifecycle, exact current Test only."""
        if self.plan['retireTest'] is None:return dict(retired=False)
        h.require(not (self.root/'retirement.intent.json').exists(),'PROMO_RETIREMENT_ALREADY_ATTEMPTED_RECONCILE')
        self.probe()
        payload = dict(config=self.config,kind='observe',args={},phase='execute',requestId=str(uuid4()),expectedRun=self.plan['retireTest'])
        h.atomic(self.root/'retirement.intent.json',dict(test=self.plan['retireTest'],requestId=payload['requestId'],normalLifecycle=True))
        self.touched = True
        program = j.WORKER.read_text()+'\nREQUEST='+repr(payload)+'''
answer=None
try:
 with contextlib.redirect_stdout(io.StringIO()),contextlib.redirect_stderr(io.StringIO()):
  w=Worker(REQUEST)
  with w.imports():
   s=w.binding();require(s['vehicles']['test']['localVmId']==REQUEST['expectedRun'],'PROMO_RETIRE_IDENTITY_CHANGED')
   require(set(s.get('vehicles',{}))=={'test'},'PROMO_RETIRE_TEST_REQUIRED')
   # The handoff requires Presenter stopped. Check stopped owners again; do
   # not start it or require its HTTP idle endpoint merely to retire this Test.
   wait_for_exit(timeout=1)
   from aosedge_demo_orchestrator.models import OperationRequest
   raw=w.app.execute(OperationRequest('demo','retire')).to_dict()
   require(raw['state']=='COMPLETED','PROMO_RETIREMENT_UNCONFIRMED_NO_REPLAY')
   retired=REQUEST['expectedRun'];w.request['expectedRun']=None
   require(w.binding(allow_empty=True) is None,'PROMO_RETIREMENT_STILL_BOUND')
   answer=dict(outcome='PASS',retiredTest=retired,normalLifecycle=True,productionPreserved=True,expectedTest=None)
except Exception as e:answer=dict(outcome='UNCERTAIN',code=fixed_code(str(e)) or 'PROMO_RETIREMENT_UNCERTAIN_NO_REPLAY')
print(json.dumps(answer))
'''
        with j.Progress('retire-owned-Test'):
            value=h.parse(h.remote(self.transport,shlex.quote(self.python)+" -I -B - <<'PROMO_RETIRE'\n"+program+'\nPROMO_RETIRE\n',timeout=600))
        h.atomic(self.root/'retirement.result.json',value)
        h.require(value['outcome']=='PASS',value.get('code','PROMO_RETIREMENT_UNCERTAIN_NO_REPLAY'))
        self.retirement_completed=True
        return value

    def prepare(self):
        self.touched = True
        for identity,kind,args in [('vm-access','vm-access',{}),('subjects','setup',{'action':'cloud-subjects'}),
             ('presenter','presenter-start',{}),('create','presenter',{'action':'create','image':self.config['image']}),
             ('start','presenter',{'action':'start-vms'}),('simulator','presenter',{'action':'start-simulation'})]:
            self.probe(); self.step(identity,kind,args)
        h.require(self.context.get('runId') and self.context['runId']!=self.plan['retireTest'],'PROMO_FRESH_TEST_NOT_PROVEN')
        return dict(test=self.context['runId'],factory=42,servicesAssigned=False)

    def query(self,name,team=None,release=None):
        import ui_pilot
        if name not in ('connectivity','backlog','exercise-live'):
            return ui_pilot.read_query(self.transport,self.config,self.context['runId'],name,team,release)
        h.require(team is None and release is None,'PROMO_QUERY_FIELDS_INVALID')
        payload=dict(config=self.config,kind='observe',args={},phase='observe',requestId=str(uuid4()),expectedRun=self.context['runId'])
        program=j.WORKER.read_text()+'\nREQUEST='+repr(payload)+'\nQUERY='+repr(name)+'''
answer=None
try:
 with contextlib.redirect_stdout(io.StringIO()),contextlib.redirect_stderr(io.StringIO()):
  w=Worker(REQUEST)
  with w.imports():
   state=w.binding()
   if QUERY=='exercise-live':
    v=w.app.source_service.driver.ready(state);e=v.get('exercise') or {};owned=(state.get('source') or {}).get('exercise') or {}
    answer=dict(id=e.get('id'),kind=e.get('kind'),state=e.get('state'),fresh=v.get('fresh') is True,
      ownerMatches=e.get('id')==owned.get('id')==v.get('operationId'))
   elif QUERY=='connectivity':
    from aosedge_demo_orchestrator.models import OperationRequest,VehicleTarget
    raw=w.app.execute(OperationRequest('vehicle','connectivity-status',target=VehicleTarget.TEST)).to_dict()
    answer=dict(state=(raw.get('data') or {}).get('state'))
   else:
    local=w.local();native=backend_projection(w.backend('brake'))
    answer=dict(nativeProductIds=native['productIds'],queuedIds=local['teams']['brake']['queuedAssessmentIds'])
except Exception as e:answer=dict(code=fixed_code(str(e)) or 'PROMO_READ_UNAVAILABLE')
print(json.dumps(answer))
'''
        result=h.parse(h.remote(self.transport,shlex.quote(self.python)+" -I -B - <<'PROMO_READ'\n"+program+'\nPROMO_READ\n',timeout=65))
        h.require('code' not in result,result.get('code','PROMO_READ_UNAVAILABLE'));return result

    def capture(self,args):
        from promo_recorder import Recorder
        action=args.get('action');segment=args.get('segment')
        h.require(action in ('guard','calibration','start','mark','stop','phase'),'PROMO_CAPTURE_ACTION_INVALID')
        if action=='phase':
            event=args['event'];h.require(set(event)=={'phase','visible'} and all(isinstance(v,str) and len(v)<512 for v in event.values()),'PROMO_PHASE_INVALID')
            self.phase(event['phase'],event['visible']);return dict(recorded=True)
        if action=='guard':return self.recorder.guard() if self.active else self.probe()
        if action=='calibration':
            h.require(self.recorder is None,'PROMO_CALIBRATION_ALREADY_ATTEMPTED')
            self.capture(dict(action='start',segment='calibration'));time.sleep(15)
            done=self.capture(dict(action='stop',segment='calibration'))
            media=self.recorder.export('calibration',done['durationSeconds'],[dict(name='calibration',t=7.5)])
            h.require(media['width']==self.screen['width'] and media['height']==self.screen['height']
                      and media['fps']==30 and media['frames']==450,'PROMO_CALIBRATION_MEDIA_MISMATCH')
            self.clips[-1]['calibrationMedia']=media
            self.early_still(self.clips[-1])
            return dict(outcome='PASS',media=media,legibility='HUMAN_REVIEW_REQUIRED_AT_100_PERCENT_AND_2X')
        if action=='start':
            self.phase(segment,'starting '+segment+' capture; Presenter, Driving Control and CARLA in their usual layout')
            h.require(self.active is None and segment not in [r['segment'] for r in self.clips]
                      and segment in ['calibration']+[r['id'] for r in capture_plan(self.request)['segments']],'PROMO_SEGMENT_REPLAY_REFUSED')
            self.disk_guard();self.screen=self.probe();private=self.root/segment;private.mkdir(mode=0o700)
            self.recorder=Recorder(self.transport,getattr(self,'capture_session',self.plan['session'])+'-'+segment.lower(),private)
            self.active=dict(segment=segment,events=[],private=private)
            recording=self.recorder.start(self.screen,15 if segment=='calibration' else 1800)
            self.active['recording']=recording
            self.phase(segment,'recording '+segment+'; unchanged native display')
            # Recording is live; observation readiness and dialog facts are warn-only.
            return self.recorder.guard()
        h.require(self.active and self.active['segment']==segment,'PROMO_CAPTURE_SEGMENT_MISMATCH')
        if action=='mark':
            self.phase(segment+'-'+args['event']['mark'],'recording '+segment+'; observed '+args['event']['mark']+' in '+args['event']['seen_in'])
            self.recorder.guard()
            # Stamp the observed-effect receipt on M1's verified mach clock.
            # Node hrtime's arbitrary origin is retained only as diagnostics;
            # neither it nor the development host clock drives video offsets.
            stamp=self.recorder.remote('''
import json,time,datetime
assert time.get_clock_info('monotonic').implementation=='mach_absolute_time()','PROMO_CLOCK_IMPLEMENTATION_UNVERIFIED'
print(json.dumps(dict(monotonicSeconds=time.monotonic(),wall=datetime.datetime.now(datetime.timezone.utc).isoformat())))
''')
            event=dict(args['event'],observerMonotonicSeconds=args['event']['monotonicSeconds'],observerClock=args['event']['clock'],**stamp)
            event['clock']='CMClockGetHostTimeClock/mach_absolute_time'
            observed_mark(event,self.active['recording'],segment=segment,video_file=segment+'.mp4',trim_start=0,trim_end=1800)
            allowed=next(r['marks'] for r in self.request['segments'] if r['id']==segment)
            h.require(event['mark'] in allowed,'PROMO_UNDECLARED_EFFECT_MARK')
            self.active['events'].append(event);h.atomic(self.active['private']/'events.json',self.active['events']);return dict(recorded=True)
        if segment!='calibration':
            expected=set(next(r['marks'] for r in self.request['segments'] if r['id']==segment))
            if segment=='S6':expected.discard('OFFLINE_ADVICE_SHOWN')
            missing=sorted(expected-{e['mark'] for e in self.active['events']})
            h.require(not missing or (getattr(self,'allow_missed_shots',False) is True
                      and (args.get('event') or {}).get('endStateVerified') is True),'PROMO_REQUIRED_EFFECT_MARK_MISSING')
            if missing:
                self.active['missingMarks']=missing
                h.atomic(self.active['private']/'missed-marks.json',dict(segment=segment,marks=missing,endStateVerified=True))
        completion=self.recorder.finish(stop=segment!='calibration')
        self.active.update(completion=completion,recorder=self.recorder)
        clip=self.active;self.clips.append(clip);self.active=None
        if segment=='S0':self.early_still(clip)
        return completion

    def edit_folder(self):
        owner=dict(session=self.plan['session'],records=str(self.root))
        if not self.edits.exists():
            self.edits.mkdir(parents=True,mode=0o700);h.atomic(self.edits/'delivery-owner.json',owner)
        h.require(h.parse((self.edits/'delivery-owner.json').read_bytes())==owner,'PROMO_DELIVERY_OWNER_CHANGED')

    def render_clip(self,clip):
        if 'rendered' in clip:return clip['rendered']
        outputs=[];names=[];marks=[];segment=clip['segment']
        for part in media_parts(clip['completion']['durationSeconds'],segment):
            events=[e for e in clip['events'] if part['start']<=e['monotonicSeconds']-clip['recording']['firstFrameHostSeconds']<part['end']]
            stills=[]
            for i,e in enumerate(events):
                m=observed_mark(e,clip['recording'],segment=segment,video_file=part['name']+'.mp4',trim_start=part['start'],trim_end=part['end'])
                marks.append(m);stills.append(dict(name=part['name']+'-'+str(i+1)+'-'+e['mark'],t=m['t']))
            if segment=='calibration':stills=[dict(name='calibration',t=7.5)]
            media=clip.get('calibrationMedia') or clip.get('existingMedia',{}).get(part['name']) or clip['recorder'].export(part['name'],part['end']-part['start'],stills,start=part['start'])
            outputs.append(dict(segment=segment,file=part['name']+'.mp4',**media))
            names += [part['name']+'.mp4',part['name']+'-media.json']+[s['name']+'.png' for s in stills]
        clip['rendered']=(outputs,names,marks)
        return clip['rendered']

    def early_still(self,clip):
        self.edit_folder()
        _,names,_=self.render_clip(clip)
        png=next(n for n in names if n.endswith('.png'))
        identities=clip['recorder'].pull([png],self.edits/'early',existing=True)
        h.atomic(self.root/(clip['segment']+'-early-delivery.json'),dict(folder=str(self.edits/'early'),files=identities))
        print(json.dumps(dict(stage='early-delivery',segment=clip['segment'],file=str(self.edits/'early'/png))),flush=True)

    def film(self):
        import ui_m1,ui_pilot
        from native_ui_live import Live
        test=self.context['runId']
        ui_records=getattr(self,'ui_records',self.root)
        if ui_records!=self.root:ui_records.mkdir(mode=0o700)
        initial=ui_pilot.observe(self.transport,self.config,test,'running')
        if self.native is None:self.native=Live(self.transport,self.config,test,Path(self.plan['nativeBuild']),self.root,self.plan['nativeRunId'],scenario='promo-capture')
        filming_plan=capture_plan(self.request)
        if getattr(self,'retain_demo_on_failure',False) is True:filming_plan['retainDemoOnFailure']=True
        if getattr(self,'film_resume',None):filming_plan['resume']=self.film_resume
        if getattr(self,'allow_missed_shots',False) is True:filming_plan['allowMissedShots']=True
        code=ui_m1.execute(self.transport,self.tools,dict(test=test,browserTest=initial['browserRunId'],
            nativeRunner=True,windowBounds=dict(zip(('left','top','width','height'),self.layout['browserBounds'])),
            plan=filming_plan),ui_records,
            lambda label:ui_pilot.observe(self.transport,self.config,test,label),self.query,self.python,
            native=lambda gate:(self.capture(dict(action='guard')),self.native(gate))[1],capture=self.capture,script='promo_ui.mjs')
        h.require(code==0,'PROMO_UI_PAUSED_REVIEW_REQUIRED')
        return dict(segments=[v['segment'] for v in self.clips],recordingComplete=True,S7='REQUIRES_VISUAL_REVIEW')

    def cleanup(self):
        checks={};errors=[]
        for name,owner in (('recorderExited',self.recorder),('nativeRunnerExited',self.native)):
            if owner:
                try:checks[name]=owner.close()
                except Exception:checks[name]=False;errors.append(name)
        if self.touched:
            # Normal shutdown reconciles uncertain owners and restores a still-OFF
            # network as cleanup only. It never counts as S6's filmed ON press.
            self.context=j.context_from(h.read_attempts(self.root))
            if not self.context.get('runId') and self.plan['retireTest'] and not self.retirement_completed:
                self.context['runId']=self.plan['retireTest']
            try:self.step('promo-shutdown','shutdown',timeout=150);checks['demoStopped']=True
            except Exception:checks['demoStopped']=False;errors.append('demoStopped')
        h.atomic(self.root/'cleanup-checks.json',checks)
        h.require(not errors and all(checks.values()),'PROMO_CLEANUP_UNCONFIRMED')
        return dict(**checks,dataPreserved=True,finishExecuted=False,dockerEnginePreserved=True)

    def deliver(self):
        self.edit_folder()
        import shutil
        for name in ('promo-events.jsonl','promo-ui-report.json'):
            source=getattr(self,'ui_records',self.root)/name
            if source.is_file():shutil.copyfile(source,self.edits/name)
        outputs=[]
        for clip in self.clips:
            recorder=clip['recorder'];self.recorder=recorder;segment=clip['segment'];duration=clip['completion']['durationSeconds']
            rendered,names,marks=self.render_clip(clip);outputs.extend(rendered);self.marks.extend(marks)
            recorder.pull(names,self.edits,existing=True)
            recorder.pull(['master.mov','recording.json','complete.json','master-identity.json','guard-observations.jsonl'],self.master/segment)
            import shutil
            shutil.copyfile(self.master/segment/'guard-observations.jsonl',self.edits/(segment+'-guard-observations.jsonl'))
            hostLog=clip['private']/'guard-host-observations.jsonl'
            if hostLog.exists():shutil.copyfile(hostLog,self.edits/(segment+'-guard-host-observations.jsonl'))
        h.atomic(self.edits/'marks.json',self.marks)
        h.atomic(self.edits/'media.json',outputs)
        (self.edits/'report.md').write_text('# R-001 capture\n\nCandidate: '+CANDIDATE['version']+'\n\n'
            'Native resolution; 30 fps CFR H.264, fixed 24 Mbps, numbered parts at most 90 seconds; every file checked below 400 MB. '
            'S0-S7 marks use M1 host-clock observed effects and recorder first-frame PTS. '
            'S7 billboard review and calibration text legibility at 100% / 2× remain human review gates. '
            'Offline-advice absence, if observed, is recorded in promo-events.jsonl; do not claim offline advice in that case. '
            + ('Normal Stop-and-keep-data and owner/listener exit checks follow successful export for this continuation.\n'
             if getattr(self,'retain_demo_on_failure',False) is True else
             'Normal Stop-and-keep-data and independent owner/listener exit checks completed before export.\n'))
        from promo_recorder import append_guard_report
        for clip in self.clips:
            append_guard_report(self.edits/'report.md',self.edits/(clip['segment']+'-guard-observations.jsonl'),
                                clip['segment'],clip['recording'],clip['completion']['durationSeconds'])
            hostLog=self.edits/(clip['segment']+'-guard-host-observations.jsonl')
            if hostLog.exists():append_guard_report(self.edits/'report.md',hostLog,clip['segment'],
                                                    clip['recording'],clip['completion']['durationSeconds'])
        preflight=[h.parse(p.read_bytes()) for p in sorted(self.root.glob('guard-preflight-*.json'))]
        h.atomic(self.edits/'guard-preflight.json',preflight)
        append_guard_report(self.edits/'report.md',None,'preflight',rows=preflight)
        h.atomic(self.edits/'reconciliations.json',self.reconciliations)
        with (self.edits/'report.md').open('a') as stream:
            stream.write('\nRead-only reconciliations: '+json.dumps(self.reconciliations)+'\n')
            stream.write('\nMissed shots (end states verified; no fabricated marks): '+json.dumps([
                dict(segment=c['segment'],missingMarks=c['missingMarks']) for c in self.clips if c.get('missingMarks')])+'\n')
        return dict(masterFolder=str(self.master),editFolder=str(self.edits),files=len(outputs),marks=len(self.marks))

    def final_cleanup(self):
        h.require(self.recorder is None or self.recorder.close(),'PROMO_EXPORT_HELPER_EXIT_UNCONFIRMED')
        if self.mount_owned and self.media is not None:
            self.media.remote('/usr/bin/hdiutil detach '+shlex.quote(str(Path(self.config['setupApp']).parent))+' >/dev/null')
            h.require(not self.media.attached(),'PROMO_MEDIA_DETACH_UNCONFIRMED')
        return dict(exportHelperExited=True,ownedMediaDetached=True)

    def preserve_for_recovery(self):
        """Filming continuation: stop capture only; retain every demo owner."""
        try:capture_exited=self.recorder is None or self.recorder.close()
        except (OSError,ValueError):capture_exited=False
        h.atomic(self.root/'retained-filming-state.json',dict(
            test=self.context.get('runId'),utc=h.utc(),captureHelperExited=capture_exited,
            demoOwnersPreserved=True,nativeRunnerPreserved=True,mediaMountPreserved=True,
            activeSegment=self.active['segment'] if self.active else None,
            completedSegments=[c['segment'] for c in self.clips],
            captureRoot=self.recorder.root if self.recorder else None,
            captureOwner=self.recorder.owner if self.recorder else None))
        return dict(captureHelperExited=capture_exited,demoOwnersPreserved=True)


def execute(session):
    outcome='PASS';code=None;rows=[]
    # The filming continuation retains live owners through export and on any
    # harness failure. Ordinary qualification keeps its original cleanup order.
    phases=('preflight','retire','prepare','film','cleanup','deliver','final_cleanup')
    if getattr(session,'retain_demo_on_failure',False) is True:
        phases=('preflight','retire','prepare','film','deliver','cleanup','final_cleanup')
    for name in phases:
        retain=(outcome!='PASS' and getattr(session,'retain_demo_on_failure',False) is True)
        if retain and name in ('cleanup','final_cleanup'):continue
        completed_delivery=(name=='deliver' and bool(getattr(session,'clips',[]))
            and any(r['stage']=='cleanup' and r['outcome']=='PASS' for r in rows))
        if outcome!='PASS' and name not in ('cleanup','final_cleanup') and not completed_delivery:continue
        if isinstance(session,Session):session.phase(name,dict(preflight='background: checking the stopped M1 and Cloud scope',retire='background: reconcile old Test retirement if present',prepare='background: preparing fresh Factory Test',film='Presenter and simulator ready; preparing capture',cleanup='background: stopping owned demo and keeping data',deliver=('exporting footage; demo kept running' if getattr(session,'retain_demo_on_failure',False) is True else 'background: demo stopped; exporting and delivering footage'),final_cleanup='background: verifying export helper exit')[name])
        began=time.monotonic();h.atomic(session.root/(name+'.intent.json'),dict(stage=name,startedAt=h.utc()))
        print(json.dumps(dict(stage=name,state='STARTED')),flush=True)
        try:
            with j.Progress('promo-'+name):facts=getattr(session,name)()
            row=dict(stage=name,outcome='PASS',facts=facts)
        except (Exception,KeyboardInterrupt) as e:
            failure=str(e) if re.fullmatch('[A-Z][A-Z0-9_]{1,100}',str(e)) else 'PROMO_UNCERTAIN_REVIEW_REQUIRED'
            code=code or failure
            outcome='PAUSED';row=dict(stage=name,outcome='BLOCKED',code=failure,automaticResume=False)
        row['seconds']=round(time.monotonic()-began,3);rows.append(row);h.atomic(session.root/(name+'.result.json'),row)
        print(json.dumps({k:row[k] for k in ('stage','outcome','seconds')}),flush=True)
    retained=(outcome!='PASS' and getattr(session,'retain_demo_on_failure',False) is True)
    preservation=session.preserve_for_recovery() if retained else None
    report=dict(outcome=outcome,code=code,stages=rows,candidate=CANDIDATE,recordingSession='RUN',
                demoRetainedForRecovery=retained,preservation=preservation,
                cleanupConfirmed=all(any(r['stage']==n and r['outcome']=='PASS' for r in rows)
                                     for n in ('cleanup','final_cleanup')),automaticResume=False)
    h.atomic(session.root/'promo-report.json',report)
    if isinstance(session,Session):
        report['reconciliations']=session.reconciliations
        report['segments']=[dict(segment=s['id'],status=('partial' if any(c['segment']==s['id'] and c.get('missingMarks') for c in session.clips) else 'recorded') if any(c['segment']==s['id'] for c in session.clips)
            else 'partial' if session.active and session.active['segment']==s['id'] else 'not-recorded',
            reason=None if any(c['segment']==s['id'] for c in session.clips) else code)
            for s in capture_plan(session.request)['segments']]
        h.atomic(session.root/'promo-report.json',report)
        session.edit_folder()
        if not (session.edits/'report.md').exists():(session.edits/'report.md').write_text('# R-001 capture\n\nNo completed footage delivered.\n')
        with (session.edits/'report.md').open('a') as stream:stream.write('\nFinal session result: '+json.dumps(report)+'\n')
    if session.edits.exists():h.atomic(session.edits/'promo-report.json',report)
    if isinstance(session,Session):
        session.phase(outcome.lower(),('existing demo state preserved for recovery' if retained else 'demo stopped' if report['cleanupConfirmed'] else 'cleanup unconfirmed')+'; '+outcome.lower()+'; '+(code or 'all requested segments delivered'))
        if session.edits.exists():
            from promo_recorder import normalize_promotion_text
            normalize_promotion_text(session.edits)
    return 0 if outcome=='PASS' else 2
