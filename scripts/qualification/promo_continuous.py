#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Authorized R-001 live continuation: one recorder, normal journey operations."""
import argparse,hashlib,json,os,shlex,subprocess,sys,time
from pathlib import Path
from uuid import uuid4
import journey as j,remote_harness as h,promo_session as ps,ui_m1,ui_pilot,native_ui_live as n
from promo_recorder import Recorder,append_guard_report,normalize_promotion_text
from promo_capture_campaign import request_input,media_parts
from promo_capture_install import reconcile_signature,helper_root,permission_probe,remote_python

def main():
 os.umask(0o077);parser=argparse.ArgumentParser();parser.add_argument('--plan',type=Path,required=True);parser.add_argument('--request',type=Path,required=True);parser.add_argument('--native-run-id',required=True);args=parser.parse_args()
 plan=h.parse(args.plan.read_bytes());request=request_input(args.request);root=Path(plan['records']);private=root/'continuous';private.mkdir(mode=0o700)
 transport,_=h.configuration(Path(plan['config']));config=j.configuration(Path(plan['journey']),transport['user'])
 pin=hashlib.sha256((h.digest(args.request)+h.digest(args.plan)+j.identity(config,transport)).encode()).hexdigest()
 with h.Journal(root,pin) as journal:
  s=ps.Session(plan,request,transport,config,journal);s.context=j.context_from(h.read_attempts(root));test=s.context['runId']
  h.require(test==s.context.get('create',{}).get('runId') and config['cloudDomain']=='aoscloud.io','CONTINUOUS_SCOPE_CHANGED')
  s.master_owned=True;s.touched=True;s.retirement_completed=False
  output=s.edits/'continuous';output.mkdir(mode=0o700)
  issues=[];sequence=0;recording=None;recorder=None;viewer=None
  def event(label,**facts):
   try:
    stamp=recorder.remote("import json,time,datetime;print(json.dumps(dict(host_time_seconds=time.monotonic(),utc=datetime.datetime.now(datetime.timezone.utc).isoformat())))")
    stamp['video_time_seconds']=round(stamp['host_time_seconds']-recording['firstFrameHostSeconds'],6)
   except Exception:stamp=dict(host_time_seconds=None,video_time_seconds=None,utc=h.utc(),clockEvidenceUnavailable=True)
   row=dict(label=label.replace('\u2014','-').replace('\u2013','-'),**stamp,**facts)
   for p in (private/'timeline.jsonl',output/'timeline.jsonl'):
    with p.open('a') as stream:stream.write(json.dumps(row,ensure_ascii=True)+'\n')
   print(json.dumps(row),flush=True);return row
  def phase(label):s.phase(label,'continuous recording: '+label)
  def remote_state():
   payload=dict(config=config,kind='observe',args={},phase='observe',requestId=str(uuid4()),expectedRun=test)
   program=j.WORKER.read_text()+'\nREQUEST='+repr(payload)+'''
with contextlib.redirect_stdout(io.StringIO()),contextlib.redirect_stderr(io.StringIO()):
 w=Worker(REQUEST)
 with w.imports():
  w.binding();ops=exchange('operations');snap=exchange('snapshot');platform=exchange('platform')
  value=dict(active=ops.get('active'),uncertain=ops.get('uncertain'),sessionId=ops['sessionId'],jobs=[{k:r.get(k) for k in ('id','action','state','profile','team','version','release','serviceId')} for r in ops['jobs']],browserTest=snap['runId'],platform={k:(platform.get('value') or {}).get(k) for k in ('online','installedVersion','pendingVersion')})
print(json.dumps(value))
'''
   return h.parse(h.remote(transport,shlex.quote(s.python)+" -I -B - <<'CONTINUOUS_READ'\n"+program+'\nCONTINUOUS_READ\n',timeout=40))
  initial=remote_state();h.require(initial['active'] is None and not initial['uncertain'],'CURRENT_OPERATION_RECONCILIATION_REQUIRED');h.atomic(private/'initial.json',initial)
  # Finish only the interrupted per-segment recorder; preserve its immutable head.
  old=Recorder(transport,plan['session']+'-take07-s2',root/'S2')
  exists=old.remote("import json,pathlib; p=pathlib.Path(ROOT);print(json.dumps(dict(exists=p.exists(),owner=json.loads((p/'owner.json').read_bytes()) if (p/'owner.json').exists() else None)))")
  if exists['exists']:
   old.owner=exists['owner']['requestId'];old.finish(stop=True)
  sig=reconcile_signature(transport,helper_root(transport),private);h.require('code' not in sig,'CAPTURE_SIGNATURE_REQUIRED')
  screen=permission_probe(transport,helper_root(transport),'continuous-'+uuid4().hex[:12]);h.require(screen['screenRecordingPermitted'],'SCREEN_RECORDING_PERMISSION_REQUIRED')
  recorder=Recorder(transport,plan['session']+'-continuous',private);recording=recorder.start(screen,3600)
  phase('recording-started');event('Continuous recording started',candidate=config['manifestSha256'],test=test)
  # Reuse the existing native runner and its exact live profile.
  live=n.Live.__new__(n.Live);live.transport=transport;live.config=config;live.test=test;live.records=root;live.python=s.python;live.scenario='promo-capture';live.started=True
  import re
  h.require(re.fullmatch('native-ui-live-[0-9]{8}-[a-z0-9]+',args.native_run_id),'NATIVE_LIVE_ROOT_INVALID')
  live.root='/Users/'+transport['user']+'/SDV-Qualification/'+args.native_run_id
  saved=h.parse(live.remote("import json,pathlib;r=pathlib.Path("+repr(live.root)+");print(json.dumps(dict(profile=json.loads((r/'live-profile.json').read_bytes()),status=json.loads((r/'runner-status.json').read_bytes()))))"))
  live.profile=saved['profile'];live.runner_pid=saved['status']['pid'];live.runner_digest=h.parse((root/'native-runner-pin.json').read_bytes())['executableSha256']
  live.stages={p.name[len('native-'):-len('.intent.json')] for p in root.glob('native-*.intent.json')};s.native=live
  def query(name,team=None,release=None):return s.query(name,team,release)
  def operation(label,action,**fields):
   phase(label);event(label,kind='action');spec=dict(id='continuous-'+str(len(h.read_attempts(root))+1),kind='presenter',args=dict(action=action,**fields),timeout=360)
   for attempt in range(2):
    row=s.runner.run_step(spec,s.context);s.context=j.context_from(h.read_attempts(root))
    if row['outcome']!='PASS' and row.get('prepared'):row=s.runner.run_step(spec,s.context,previous=row)
    if row['outcome']=='PASS':event(label+' completed',kind='operation-end');return row['observations']['facts']
    current=remote_state();job=next((x for x in current['jobs'] if x['id']==row['requestId']),None)
    event(label+' failed',code=row.get('code'),attempt=attempt+1)
    if current['active'] or current['uncertain']:raise h.Error('CURRENT_OPERATION_RECONCILIATION_REQUIRED')
    if not job or job['state'] not in ('FAILED','BLOCKED','PARTIAL'):break
   issues.append(label);return None
  def wait(label,predicate,seconds=180):
   end=time.monotonic()+seconds
   while time.monotonic()<end:
    try:
     if predicate():event(label,kind='observed-end-state');return True
    except Exception:pass
    time.sleep(2)
   event(label+' not observed',kind='skipped');issues.append(label);return False
  def native(label,stage,action):
   phase(label);event(label,kind='action')
   try:
    receipt=live(dict(schemaVersion=1,stage='promo-'+stage,action=action,test=test,sessionId=initial['sessionId'],state='WAITING_FOR_UI_CLICK'))
    event(label+' input dispatched',receipt=receipt.get('state'));return True
   except Exception as e:
    event(label+' input not confirmed',code=str(e) if str(e).isupper() else 'NATIVE_INPUT_UNCONFIRMED');issues.append(label);return False
  def drive(segment):
   c=query('local')['controller']
   if not(c.get('fresh') and c.get('mode')=='AUTOPILOT' and c.get('speed',0)>3):native(segment+' Autopilot',segment.lower()+'-drive','Autopilot')
   wait(segment+' car driving',lambda:query('local')['controller'].get('speed',0)>3,45)
  def installed(team,version):
   v=query('component' if team=='platform' else 'service',None if team=='platform' else team)
   return (v.get('activeVersion')==version and v.get('vdpData')=='REPORTED_READY') if team=='platform' else v.get('observationState')=='CURRENT' and any(x.get('version')==version and x.get('run_state')=='active' for x in v.get('instances',[]))
  def view(team='vehicle',profile=None,backend=None,**extra):
   nonlocal sequence
   sequence+=1;value=dict(sequence=sequence,team=team,**extra)
   if profile:value['profile']=profile
   if backend:value['backend']=backend
   remote_python(transport,'import pathlib; p=pathlib.Path('+repr(viewroot+'/view.json')+');t=p.with_suffix(".pending");t.write_text('+repr(json.dumps(value))+');t.replace(p)',15)
  def hold():time.sleep(9)
  # Visible UI is read-only. All normal mutations use the existing journey owner.
  tools,_=ui_m1.prepare(transport,Path(plan['workspace']),Path(__file__).resolve().parents[2],s.python,allow_downloads=False)
  ui_m1.transfer(transport,str(Path(__file__).with_name('promo_continuous_view.mjs')),tools+'/promo_continuous_view.mjs')
  viewroot=tools+'/runs/'+plan['session']+'-continuous';bounds=s.normal_layout()['browserBounds']
  viewer_input=dict(records=viewroot,profileDirectory=viewroot+'/browser-profile',modulePath=tools+'/node_modules/@playwright/test/package.json',browserExecutable=tools+'/Google Chrome.app/Contents/MacOS/Google Chrome',windowBounds=dict(zip(('left','top','width','height'),bounds)))
  remote_python(transport,'import pathlib,os;os.umask(0o077);r=pathlib.Path('+repr(viewroot)+');r.mkdir(mode=0o700);(r/"input.json").write_text('+repr(json.dumps(viewer_input))+')',15)
  viewerlog=(private/'viewer-host.log').open('w');viewer=subprocess.Popen(h.ssh_args(transport)+[shlex.join([tools+'/node',tools+'/promo_continuous_view.mjs',viewroot+'/input.json'])],stdin=subprocess.DEVNULL,stdout=viewerlog,stderr=viewerlog,text=True)
  versions={'platform':initial['platform']['installedVersion']}
  def service(segment,team,profile,first=False):
   view(team,profile);prepared=next((r for r in initial['jobs'] if r['action']=='service-prepare' and r['team']==team and r['profile']==profile and r['state']=='COMPLETED'),None)
   if not prepared:prepared=operation(segment+' prepare '+team+' '+profile,'service-prepare',team=team,profile=profile)
   if not prepared:return False
   release=prepared.get('release') or prepared.get('releaseHandle');version=prepared['version']
   existing=next((r for r in initial['jobs'] if r['action']=='service-publish' and r['release']==release and r['state']=='COMPLETED'),None)
   if existing:event(segment+' reuse already published '+release)
   elif not operation(segment+' publish '+team+' '+profile,'service-publish',release=release):return False
   pub=query('publication',release=release)
   if first and not operation(segment+' assign '+team+' '+profile,'service-assign',serviceId=pub['serviceId']):return False
   versions[team]=version;view('vehicle');ok=wait(segment+' '+team+' '+profile+' running',lambda:installed(team,version));hold();return ok
  def platform(segment,profile):
   drive(segment);view('platform',profile);prepared=operation(segment+' prepare VDP '+profile,'prepare',profile=profile)
   if not prepared:return False
   version=prepared['version']
   if not operation(segment+' publish VDP '+profile,'publish',version=version):return False
   native(segment+' Safe Stop',segment.lower()+'-safe','Safe Stop');view('vehicle');ok=wait(segment+' VDP '+profile+' installed',lambda:installed('platform',version),240)
   versions['platform']=version;hold();return ok
  def maneuver(segment,team):
   before=query('backend',team);prior=query('exercise');native(segment+' '+team+' maneuver',segment.lower()+'-'+team,'Brake maneuver' if team=='brake' else 'Tire maneuver')
   wait(segment+' maneuver completed',lambda:query('exercise').get('id')!=prior.get('id') and query('exercise').get('state')=='COMPLETED',120)
   ok=wait(segment+' '+team+' result received',lambda:any(p['id'] not in before['productIds'] and p['version']==versions[team] for p in query('backend',team)['products']),120)
   event(segment+' advice observation',adviceVisible=recorder.guard().get('adviceVisible'));view('vehicle',backend=team);hold();return ok
  try:
   phase('S2');drive('S2');service('S2','brake','v1',True)
   phase('S2b');platform('S2b','v2')
   phase('S2c');service('S2c','brake','v2')
   phase('S3a');service('S3a','brake','v3');event('S3a Brake v3 installed on VDP v2; waiting profile');view('vehicle');hold()
   phase('S3b');platform('S3b','v3');wait('S3b Brake v3 receiving inputs',lambda:any(x.get('fresh') and x.get('connection')=='CONNECTED' and x.get('input')=='RECEIVING' and x.get('version')==versions.get('brake') for x in query('backend','brake').get('functions',[])));hold()
   phase('S4');native('S4 Return to road','s4-return','Return to road');drive('S4');maneuver('S4','brake')
   phase('S5');native('S5 Return to road','s5-return','Return to road');drive('S5');service('S5','tire','v1',True);maneuver('S5','tire')
   phase('S6');native('S6 Return to road','s6-return','Return to road');drive('S6');before=query('backlog');prior=query('exercise');begin=event('S6 External network OFF requested')['utc']
   native('S6 External network OFF','s6-off','External network');wait('S6 External network OFF observed',lambda:query('connectivity')['state']=='OFF',30)
   native('S6 offline Brake maneuver','s6-brake','Brake maneuver');wait('S6 offline maneuver completed',lambda:query('exercise').get('id')!=prior.get('id') and query('exercise').get('state')=='COMPLETED',120)
   queued=query('backlog');ids=set(queued['queuedIds'])-set(before['queuedIds']);end=event('S6 offline assessment queued',queuedCount=len(ids),offlineAdviceVisible=recorder.guard().get('adviceVisible'))['utc'];hold()
   native('S6 External network ON','s6-on','External network');wait('S6 External network ON observed',lambda:query('connectivity')['state']=='ON',30)
   wait('S6 queued results arrived',lambda:bool(ids) and ids.issubset(set(query('backlog')['nativeProductIds'])) and not ids.intersection(query('backlog')['queuedIds']),120)
   view('vehicle',backend='brake',offline=True,version=versions.get('brake'),begin=begin,end=end);hold();event('S6 offline record view requested')
   phase('S7');view('vehicle');native('S7 Return to road','s7-return','Return to road');drive('S7');event('S7 CARLA drive begins - brand review required');time.sleep(50);event('S7 CARLA drive ends')
  except (Exception,KeyboardInterrupt) as e:
   event('Continuous driver interrupted',code=str(e) if str(e).isupper() else 'HARNESS_STEP_FAILED');issues.append('driver interrupted')
   # Leave capture/demo running for recovery; never teardown from a harness error.
   h.atomic(private/'recovery.json',dict(captureRoot=recorder.root,captureOwner=recorder.owner,nativeRoot=live.root,test=test,issues=issues))
   phase('recovery-recording-continues');return 2
  phase('normal-stop');event('Stop demo and keep data requested')
  remote_python(transport,'import pathlib;pathlib.Path('+repr(viewroot+'/stop.json')+').write_text("{}")',15);viewer.wait(timeout=20);viewerlog.close();live.close()
  s.step('continuous-shutdown','shutdown',timeout=150);event('Stop demo and keep data verified')
  done=recorder.finish(stop=True);phase('export');event('Continuous recording stopped',durationSeconds=done['durationSeconds'])
  master=s.master/'continuous';recorder.pull(['master.mov','recording.json','complete.json','master-identity.json','guard-observations.jsonl'],master)
  parts=[]
  for part in media_parts(done['durationSeconds'],'continuous'):
   media=recorder.export(part['name'],part['end']-part['start'],[],start=part['start']);recorder.pull([part['name']+'.mp4',part['name']+'-media.json'],output,existing=True);parts.append(dict(**part,media=media))
  h.atomic(output/'parts.json',parts)
  shell=shlex.join(h.ssh_args(transport)[:-1]);subprocess.run(['/usr/bin/rsync','-pt','-e',shell,transport['user']+'@'+transport['host']+':'+shlex.quote(viewroot+'/viewer.jsonl'),str(output)+'/'],check=True,capture_output=True,timeout=30)
  (output/'report.md').write_text('# Continuous R-001 recording\n\nOne unchanged native display recording. Normal journey operations, one retry after a known terminal failure. No per-segment shot gates.\n\nTest: '+test+'\n\nAlready completed publications at continuation: '+json.dumps([x.get('release') for x in initial['jobs'] if x['action']=='service-publish' and x['state']=='COMPLETED'])+'. S1 remains partial; applying and installed marks were not stamped before its pause.\n\nIssues/skips: '+json.dumps(issues)+'\n\nNormal Stop-and-keep-data verified; Docker Engine and persistent Test data preserved. S7 brand review remains for Claude.\n')
  append_guard_report(output/'report.md',master/'guard-observations.jsonl','continuous',recording,done['durationSeconds']);recorder.close();normalize_promotion_text(output)
  phase('complete');print(json.dumps(dict(outcome='COMPLETE',issues=issues,master=str(master),edits=str(output))),flush=True);return 0
if __name__=='__main__':sys.exit(main())
