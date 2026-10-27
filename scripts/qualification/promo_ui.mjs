// SPDX-FileCopyrightText: 2026 maninblack
// SPDX-License-Identifier: MIT
// R-001: real semantic Presenter controls, separately pinned native controls.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {createRequire} from 'node:module';
import {pathToFileURL} from 'node:url';
import {readBroker} from './ui_read_broker.mjs';
import {idle, acknowledgement} from './ui_pilot.mjs';
import {command, facts, installed, browserFailure, completedExercise} from './ui_journey.mjs';

const origin='http://127.0.0.1:18080';
const profiles={platform:['Braking telemetry','Brake analysis','Tire & advisory'],
  brake:['Braking windows','Condition assessment','Driver advisory'],tire:['Tire health']};
const cards={platform:'Vehicle Data Platform installed details',brake:'Brake service details',tire:'Tire service details'};
export function moving(c) {return c?.fresh===true && c.held===false && c.mode==='AUTOPILOT' && c.speed>3;}
export function stopped(c) {return c?.fresh===true && !c.held && c.mode==='SAFE_STOP' && c.speed>=0 && c.speed<.05 && c.brake>=.99;}
export function emptyFactoryService(text) {return /Not installed|Service not observed/.test(text) && !/Capability V[123]|release\s+\d/i.test(text);}
export function reconciledVdp(resume,operations,snapshot,platform) {
  assert(['connect-before-S1','connected-before-S1','after-S1'].includes(resume?.stage) && /^\d+\.\d+\.\d+$/.test(resume.version),'PROMO_RESUME_SCOPE_INVALID');
  assert(operations.active===null && !operations.uncertain,'PROMO_RESUME_OWNER_NOT_IDLE');
  for(const [id,action] of [[resume.publishRequest,'publish'],[resume.provisionRequest,'provision']]) {
    const rows=operations.jobs.filter(j=>j.id===id && j.action===action && j.state==='COMPLETED');
    assert(rows.length===1 && (action!=='publish' || rows[0].version===resume.version),'PROMO_RESUME_RECEIPT_CHANGED');
  }
  if(resume.stage!=='connect-before-S1')assert(operations.jobs.filter(j=>j.id===resume.connectRequest
    && j.action==='connect-test' && j.state==='COMPLETED').length===1,'PROMO_RESUME_CONNECTION_RECEIPT_REQUIRED');
  assert(snapshot.registrationComplete===true && platform.state==='CURRENT' && platform.value?.online==='ONLINE'
    && (resume.stage==='after-S1'?platform.value.installedVersion===resume.version:
      platform.value.pendingVersion===resume.version && platform.value.installedVersion==='0.0.0'),'PROMO_RESUME_PENDING_VDP_REQUIRED');
  return {version:resume.version,profile:'v1'};
}
export function recordKey(row) {return JSON.stringify([row.message.messageType,row.message.serviceVersion,row.message.eventId,row.backendReceivedAt]);}
export function initialWindowArgs(bounds) {
  assert(bounds && Object.keys(bounds).sort().join(',')==='height,left,top,width'
    && Object.values(bounds).every(v=>Number.isInteger(v) && Math.abs(v)<16000)
    && bounds.width>=360 && bounds.height>=390,'PROMO_NORMAL_BROWSER_BOUNDS_REQUIRED');
  return [`--window-position=${bounds.left},${bounds.top}`,`--window-size=${bounds.width},${bounds.height}`];
}
export function offlineRecords(value,version,begin,end,prior) {
  return (value.observations?.assessments?.data?.items??[]).filter(row=>{
    const m=row.message??{}, t=Date.parse(row.sourceEventTime??m.sourceEventTime??m.assessedAt??m.createdAt);
    return m.serviceVersion===version && m.messageType==='BRAKE_HEALTH_ASSESSMENT'
      && ['DURABLY_RECEIVED','DURABLE_ACCEPTED'].includes(row.deliveryState)
      && !prior.includes(m.assessmentId) && t>=begin && t<=end && Date.parse(row.backendReceivedAt)>=end;
  });
}

export async function run(input) {
  const {chromium,expect}=createRequire(input.modulePath)('@playwright/test');
  const broker=readBroker();let browser,page,session,armed=null,active=null,failed=null;
  const sent=[],stages=[],events=[];let lastGuard=0;
  const record=value=>fs.appendFileSync(path.join(input.records,'promo-events.jsonl'),JSON.stringify(value)+'\n',{mode:0o600});
  const read=async name=>{const r=await page.request.get(origin+'/api/presenter/'+name,{timeout:15000});
    assert(r.ok(),'PROMO_READ_UNAVAILABLE');return r.json();};
  const capture=args=>broker.request('capture',args,150000);
  const guard=async(force=false)=>{if(force || performance.now()-lastGuard>500){await capture({action:'guard'});lastGuard=performance.now();}};
  const query=(name,team,release)=>broker.request('query',{name,...(team?{team}:{}),...(release?{release}:{})});
  const button=name=>page.getByRole('button',{name,exact:true}), dialog=()=>page.getByRole('dialog');
  const close=async()=>{await dialog().getByRole('button',{name:'Close dialog',exact:true}).click();await expect(dialog()).toHaveCount(0);};
  async function until(fn,code,budget=180000,cadence=500) {
    const end=performance.now()+budget;let beat=performance.now();
    while(true){await guard();if(await fn())return;assert(performance.now()<end,code);
      if(performance.now()-beat>15000){console.log(active+': waiting for '+code);beat=performance.now();}
      await new Promise(r=>setTimeout(r,cadence));}
  }
  async function hold(seconds){const end=performance.now()+seconds*1000;while(performance.now()<end){await guard(true);await new Promise(r=>setTimeout(r,250));}}
  const missed=code=>record({segment:active,outcome:'MISSED_SHOT',code,endStateVerified:true});
  async function transient(check,end,code,budget=180000){let seen=false;
    await until(async()=>{if(await check()){seen=true;return true;}return input.plan.allowMissedShots && await end();},code,budget);
    if(!seen)missed(code);return seen;
  }
  async function visual(check,end,code){try{await check();return true;}catch(error){
    if(!input.plan.allowMissedShots || !await end())throw error;missed(code);return false;}}
  async function operate(expected,click,budget=420000) {
    await capture({action:'phase',event:{phase:expected.action,visible:(active?'recording '+active+': ':'background: ')+expected.action+'; Presenter visible'}});
    await guard(true);await until(async()=>idle(await read('operations'),session),'PROMO_OWNER_NOT_IDLE',30000);
    assert(armed===null,'PROMO_ACTION_ARMED');armed=expected;const count=sent.length;
    const response=page.waitForResponse(r=>r.request().method()==='POST' && r.url()===origin+'/api/presenter/operations',{timeout:12000});
    const [,reply]=await Promise.all([click(),response]);assert(sent.length===count+1,'PROMO_SUBMISSION_MISSING');armed=null;
    acknowledgement(reply.status(),reply.status()===202?await reply.json():null,sent.at(-1));let job;
    await until(async()=>{const ops=await read('operations');assert(ops.sessionId===session && !ops.uncertain,'PROMO_OPERATION_UNCERTAIN_NO_REPLAY');
      job=ops.jobs.find(j=>j.id===sent.at(-1).requestId);if(!job || ['ACCEPTED','RUNNING'].includes(job.state))return false;
      assert(job.state==='COMPLETED','PROMO_OPERATION_FAILED_NO_REPLAY');return idle(ops,session);},'PROMO_OPERATION_DEADLINE_NO_REPLAY',budget);
    return facts(job);
  }
  async function confirmed(expected,open,label){await guard(true);await open();await expect(dialog()).toBeVisible();
    return operate(expected,()=>dialog().getByRole('button',{name:label,exact:true}).click());}
  async function mark(name,seen='Presenter',note='Independently observed effect',readable=2) {
    await guard(true);const event={kind:'observed-effect',clock:'node.process.hrtime/diagnostic-only',
      monotonicSeconds:Number(process.hrtime.bigint())/1e9,wall:new Date().toISOString(),mark:name,seen_in:seen,note};
    events.push(event);record({segment:active,...event});await capture({action:'mark',segment:active,event});
    const row=input.plan.segments.find(r=>r.id===active), declared=row.holds.find(h=>h.at===name);
    // All marked states get a still and at least a short readable hold.
    await hold(declared?.sec??readable);
  }
  async function native(suffix,action,predicate,endPredicate=null) {
    await guard(true);const gate={schemaVersion:1,stage:'promo-'+suffix,action,test:input.test,sessionId:session,state:'WAITING_FOR_UI_CLICK'};
    const receipt=await broker.request('native',gate,150000);
    assert(receipt.state==='INPUT_DISPATCHED_THROUGH_NATIVE_RUNNER','PROMO_NATIVE_RECEIPT_MISSING');
    if(endPredicate)return transient(predicate,endPredicate,'PROMO_NATIVE_TRANSIENT_NOT_OBSERVED');
    await until(predicate,'PROMO_NATIVE_EFFECT_NOT_OBSERVED',180000);return true;
  }
  const controller=async()=>(await query('local')).controller;
  async function drive(s){if(!moving(await controller()))await native(s.toLowerCase()+'-drive','Autopilot',async()=>moving(await controller()));}
  async function road(s){await native(s.toLowerCase()+'-return','Return to road',async()=>{
    const c=await controller();return c.fresh && !c.held && c.mode==='MANUAL' && c.speed<=.5 && c.brake>=.99;});}
  async function select(team,profile){await guard(true);await button(team==='platform'?'Platform Team':team==='brake'?'Brake Team':'Tire Team').click();
    await page.getByRole('group',{name:'Capability profile',exact:true}).getByRole('button',
      {name:profile+' '+profiles[team][Number(profile[1])-1],exact:true}).click();}
  const releases={};
  async function publish(team,profile){
    await select(team,profile);
    const prep=await operate(team==='platform'?{action:'prepare',profile}:{action:'service-prepare',team,profile},()=>page.getByTestId('prepare-release').click());
    assert(prep.version && (team==='platform'||prep.releaseHandle),'PROMO_PREPARED_RECEIPT_REQUIRED');
    await confirmed(team==='platform'?{action:'publish',version:prep.version}:{action:'service-publish',release:prep.releaseHandle},
      ()=>button('Sign & publish').click(),team==='platform'?'Sign & publish VDP':'Sign & publish service');
    if(team!=='platform')await until(async()=>(await query('publication',null,prep.releaseHandle)).stage==='READY','PROMO_PUBLICATION_NOT_READY');
    releases[team]={...prep,profile};return prep;
  }
  async function visibleInstalled(team,profile,release){
    await until(async()=>installed(await query(team==='platform'?'component':'service',team==='platform'?undefined:team),team,release),'PROMO_INSTALL_NOT_CONFIRMED');
    await button('Vehicle').click();return visual(()=>expect(button(cards[team])).toContainText('Capability '+profile.toUpperCase()+' · release '+release,{timeout:10000}),
      async()=>installed(await query(team==='platform'?'component':'service',team==='platform'?undefined:team),team,release),'PROMO_VISIBLE_INSTALL_SHOT_MISSING');
  }
  async function service(team,profile,{first=false,motion=false,waiting=false}={}) {
    if(motion)await drive(active);
    const prep=await publish(team,profile);
    if(first) {
      await confirmed({action:'service-assign',serviceId:prep.serviceId},()=>button('Assign to Test').click(),'Assign service to Test');
      await mark(team.toUpperCase()+'_'+profile.toUpperCase()+'_ASSIGNED');
    } else if(active==='S3a')await mark('BRAKE_V3_ASSIGNED','Presenter','Existing assignment retained; newly published v3 delivered serially');
    if(motion){const seen=await transient(async()=>{
      const c=await controller(), p=await read('platform'),inventory=p.value?.inventory, id=inventory?.teamServiceIds?.[team];
      return moving(c) && p.state==='CURRENT' && (inventory?.serviceDetails?.[id]?.value??[]).some(row=>
        row.service_versions?.pending_service_version?.version===prep.version);
    },async()=>installed(await query('service',team),team,prep.version),'PROMO_INSTALL_WHILE_MOVING_NOT_OBSERVED');
      if(seen && team==='brake')await mark('BRAKE_V1_INSTALLING_WHILE_MOVING','Driving Control','Fresh Autopilot speed >3 km/h and matching service install observed');}
    const shown=await visibleInstalled(team,profile,prep.version);
    if(waiting){if(shown)await mark('BRAKE_V3_INSTALLED');
      const text=await visual(async()=>{await button(cards.brake).click();await expect(dialog()).toContainText('Required VDP profile not installed',{timeout:10000});},
        async()=>installed(await query('service','brake'),'brake',prep.version),'BRAKE_V3_WAITING');
      if(text)await mark('BRAKE_V3_WAITING');if(await dialog().count())await close();}
    else if(shown && active!=='S3b')await mark(team.toUpperCase()+'_'+profile.toUpperCase()+'_RUNNING');
    return prep;
  }
  async function vdp(profile,initial=false){
    await drive(active);const prep=initial?releases.platform:await publish('platform',profile);
    await button('Vehicle').click();
    const end=async()=>installed(await query('component'),'platform',prep.version);
    const pending=await transient(async()=>{const p=await read('platform');return p.state==='CURRENT' && p.value?.pendingVersion===prep.version;},end,'PROMO_VDP_PENDING_SHOT_MISSING');
    let shown=false;if(pending)shown=await visual(async()=>{await button(cards.platform).click();await expect(dialog()).toContainText('Pending '+prep.version,{timeout:10000});},end,'PROMO_VDP_PENDING_SHOT_MISSING');
    if(shown && ['S1','S3b'].includes(active))await mark('VDP_'+profile.toUpperCase()+'_PENDING');
    await native(active.toLowerCase()+'-safe','Safe Stop',async()=>stopped(await controller()));
    if(['S1','S3b'].includes(active))await mark('SAFE_STOP','Driving Control','Fresh Safe Stop speed rounds to 0.0 km/h; full brake',0.1);
    if(initial){
      // Do not relabel pending or installed as applying. Observe native FOTA's
      // reported update state while the installed-details surface is visible.
      const applying=await transient(async()=>{const p=await read('platform');return /install|apply|updat/i.test(p.value?.updateStatus??'')
        && !/installed|complete|success/i.test(p.value?.updateStatus??'') && await dialog().count()>0 && (await dialog().innerText()).includes('Pending');},end,'PROMO_VDP_APPLYING_SHOT_MISSING',120000);
      if(applying)await mark('VDP_V1_APPLYING');
    }
    if(await dialog().count())await close();
    if(await visibleInstalled('platform',profile,prep.version))await mark('VDP_'+profile.toUpperCase()+'_INSTALLED');
  }
  async function backend(team){await button('Vehicle').click();await button((team==='brake'?'Brake':'Tire')+' backend Open dashboard').click();
    await expect(dialog()).toBeVisible();await expect(dialog().getByRole('button',{name:'Refresh backend',exact:true})).toBeVisible();}
  async function maneuver(team,offline=false){const prior=await query('exercise'),before=offline?null:await query('backend',team);
    const started=await native(active.toLowerCase()+'-'+team,team==='brake'?'Brake maneuver':'Tire maneuver',async()=>{
      const e=await query('exercise-live');return e.id!==prior.id && e.kind===team && e.fresh && e.ownerMatches && e.state==='RUNNING';},async()=>completedExercise(await query('exercise'),prior,team));
    if(!offline && started)await mark(team==='brake'?'BRAKE_MANEUVER_START':'TIRE_MANEUVER_START','CARLA','Controller independently reports the exact new native exercise RUNNING');
    await until(async()=>completedExercise(await query('exercise'),prior,team),'PROMO_MANEUVER_NOT_COMPLETED');
    if(offline)return;
    if(team==='brake')await mark('BRAKE_EVENT','CARLA','Native Brake exercise completed with physical-stop receipt');
    if(team==='brake'){
      const advice=await transient(async()=>(await capture({action:'guard'})).adviceVisible===true,
        async()=>(await query('backend',team)).products.some(p=>!before.productIds.includes(p.id) && p.version===releases[team].version),'PROMO_ADVICE_NOT_VISIBLE',120000);
      if(advice)await mark('BRAKE_ADVICE_SHOWN','Driving Control','Visible recommendation OCR; still requires human visual review');
    }
    await until(async()=>(await query('backend',team)).products.some(p=>!before.productIds.includes(p.id) && p.version===releases[team].version),'PROMO_NEW_PRODUCT_MISSING');
    await backend(team);await mark(team==='brake'?'BRAKE_BACKEND_RESULT':'TIRE_RESULT','backend card');await close();
  }
  async function segment(id,fn){active=id;console.log(id+': STARTED');await capture({action:'start',segment:id});
    const began=performance.now();await fn();await hold(1);await capture({action:'stop',segment:id,event:{endStateVerified:true}});
    stages.push({stage:id,outcome:'PASS',seconds:(performance.now()-began)/1000});active=null;console.log(id+': PASS');}
  try {
    browser=await chromium.launchPersistentContext(input.profileDirectory,{executablePath:input.browserExecutable,headless:false,
      chromiumSandbox:true,viewport:null,args:[`--app=${origin}/#native-browser`,'--no-first-run','--no-default-browser-check',
        '--disable-background-networking','--disable-component-update','--disable-sync','--disable-default-apps',...initialWindowArgs(input.windowBounds)]});
    page=browser.pages()[0]??await browser.newPage();
    // Initial placement of this new browser only. Never move/resize an existing
    // demo window, and never correct geometry during recording.
    const cdp=await browser.newCDPSession(page),id=(await cdp.send('Browser.getWindowForTarget')).windowId;
    const bounds=(await cdp.send('Browser.getWindowBounds',{windowId:id})).bounds;
    assert(Object.keys(input.windowBounds).every(k=>Math.abs(bounds[k]-input.windowBounds[k])<=2),'PROMO_BROWSER_INITIAL_LAYOUT_MISMATCH');
    await cdp.detach();
    await browser.route('**/*',async route=>{const req=route.request(),url=new URL(req.url());
      if(url.origin!==origin)return route.abort();if(req.method()==='GET')return route.continue();
      try {assert(req.method()==='POST' && url.pathname==='/api/presenter/operations','PROMO_ENDPOINT_REFUSED');
        const c=command(req.postDataJSON(),armed,session,sent.map(s=>s.requestId));record({state:'INTENT',...c});sent.push(c);armed=null;return route.continue();
      }catch{failed='PROMO_UNARMED_MUTATION_REFUSED';return route.abort();}});
    await page.goto(origin+'/#native-browser');session=(await read('operations')).sessionId;
    assert((await read('snapshot')).runId===input.browserTest,'PROMO_BROWSER_BINDING_CHANGED');
    if(input.plan.diagnosticOnly){
      await page.locator('.studio-guide').waitFor({timeout:10000});
      const buttons=[];for(const b of await page.getByRole('button').all())if(await b.isVisible())buttons.push((await b.innerText()).slice(0,240));
      record({diagnostic:'visible-controls',guide:await page.locator('.studio-guide').innerText(),buttons});return 0;
    }
    if(input.plan.resume){
      releases.platform=reconciledVdp(input.plan.resume,await read('operations'),await read('snapshot'),await read('platform'));
      await capture({action:'phase',event:{phase:'resume-connect',visible:'Presenter and simulator retained; continuing verified provisioned Test before S1'}});
    }else{
    await capture({action:'calibration'});
    await segment('S0',async()=>{await button('Vehicle').click();await expect(button(cards.platform)).toContainText(/Factory (baseline|slot)/);
      await expect(button(cards.platform)).not.toContainText(/Capability V[123]/);
      for(const team of ['brake','tire'])assert(emptyFactoryService(await button(cards[team]).innerText()),'PROMO_FACTORY_SERVICE_SLOT_NOT_EMPTY');
      await mark('S0_EMPTY_UNIT');});
    // Publish exact v1 before provision to avoid silently installing a prior
    // session's latest VDP. Preparation is deliberately outside S1 footage.
    await publish('platform','v1');
    await confirmed({action:'provision'},()=>button('Provision to Test').click(),'Provision Test Vehicle');
    }
    await button('Vehicle').click();
    if(!['connected-before-S1','after-S1'].includes(input.plan.resume?.stage))
      await confirmed({action:'connect-test'},()=>button('Connect in Manual').click(),'Connect in Manual');
    const handlers={
      S1:()=>vdp('v1',true),S2:()=>service('brake','v1',{first:true,motion:true}),
      S2b:()=>vdp('v2'),S2c:()=>service('brake','v2'),S3a:()=>service('brake','v3',{waiting:true}),
      S3b:async()=>{await vdp('v3');if(!input.plan.brakeV3BeforeVdpV3)await service('brake','v3');
        await button(cards.brake).click();await expect(dialog()).toContainText('Compatible · VDP V3');
        await expect(dialog()).not.toContainText('Required VDP profile not installed');await close();
        await until(async()=>(await query('backend','brake')).functions.some(f=>f.fresh && f.version===releases.brake.version
          && f.connection==='CONNECTED' && f.input==='RECEIVING'),'PROMO_BRAKE_V3_INPUT_NOT_READY');
        await backend('brake');await expect(dialog()).toContainText('Receiving');await mark('BRAKE_V3_RUNNING_READY','backend card','Compatible VDP V3 and fresh Brake V3 function input receiving');await close();},
      S4:async()=>{await road('S4');await drive('S4');await maneuver('brake');},
      S5:async()=>{await road('S5');const old=releases.brake.version;await service('tire','v1',{first:true,motion:true});
        assert(installed(await query('service','brake'),'brake',old),'PROMO_BRAKE_CHANGED_DURING_TIRE');await maneuver('tire');},
      S6:async()=>{
        await road('S6');await drive('S6');const prior=await query('backend','brake'), localBefore=await query('combined');
        assert((await query('connectivity')).state==='ON' && (await query('platform')).online==='ONLINE','PROMO_S6_ONLINE_BASELINE_REQUIRED');
        await native('s6-off','External network',async()=>(await query('connectivity')).state==='OFF');
        await until(async()=>(await query('platform')).online==='OFFLINE','PROMO_CLOUD_OFFLINE_NOT_OBSERVED');
        await mark('NET_OFF','Presenter','Exact native External network OFF plus current Cloud offline indication');
        const began=Date.now();await maneuver('brake',true);const ended=Date.now();
        let queued;
        await until(async()=>{queued=await query('combined');const b=queued.local.teams.brake;
          return b.model!==localBefore.local.teams.brake.model && b.queuedAssessmentIds.length>0
            && b.queuedAssessmentIds.some(id=>!localBefore.local.teams.brake.queuedAssessmentIds.includes(id))
            && queued.brake.productIds.every(id=>prior.productIds.includes(id));},'PROMO_OFFLINE_ASSESSMENT_NOT_QUEUED');
        await mark('OFFLINE_BRAKE_EVENT','CARLA','New local assessment queued and model advanced while backend has no new product');
        const visible=await capture({action:'guard'});
        if(visible.adviceVisible)await mark('OFFLINE_ADVICE_SHOWN','Driving Control','Recommendation visible offline; may continue from S4');
        else record({segment:'S6',outcome:'ADVICE_NOT_VISIBLE',editWording:'A braking event is assessed; no offline advice claim'});
        assert((await query('connectivity')).state==='OFF','PROMO_S6_OFFLINE_STATE_CHANGED_NO_TOGGLE');
        await native('s6-on','External network',async()=>(await query('connectivity')).state==='ON');await mark('NET_ON','Driving Control');
        const ids=queued.local.teams.brake.queuedAssessmentIds.filter(id=>!localBefore.local.teams.brake.queuedAssessmentIds.includes(id));
        await until(async()=>{const v=await query('backlog');return ids.every(id=>v.nativeProductIds.includes(id)) && ids.every(id=>!v.queuedIds.includes(id));},'PROMO_EXACT_BACKLOG_NOT_DELIVERED');
        await mark('BACKLOG_DELIVERED','backend card','Exact private queued assessment IDs joined to native backend receipts and removed from outbox');
        let matches;await until(async()=>{matches=offlineRecords(await read('backend/brake'),releases.brake.version,began,ended,prior.productIds);return matches.length===1;},'PROMO_EXACT_OFFLINE_RECORD_AMBIGUOUS');
        await backend('brake');await dialog().getByRole('button',{name:'Records',exact:true}).click();
        const key=recordKey(matches[0]);
        // JSON reference contains punctuation; compare the exact attribute, not a CSS interpolation.
        let found=false;
        for(let p=0;p<32 && !found;p++) {
          await guard(true);const buttons=await dialog().locator('button[data-record-ref]').all();
          for(const b of buttons)if(await b.getAttribute('data-record-ref')===key){assert(!found,'PROMO_RECORD_DUPLICATED');await b.click();found=true;}
          if(found)break;
          const next=dialog().getByRole('navigation',{name:'Backend record pages'}).getByRole('button',{name:'Next',exact:true});
          if(!await next.count() || !await next.isEnabled())break;await next.click();
        }
        assert(found,'PROMO_EXACT_OFFLINE_RECORD_NOT_IN_BOUNDED_HISTORY');
        await expect(dialog()).toContainText('Source event');await expect(dialog()).toContainText('Backend received');
        await mark('RECORD_HAPPENED_ARRIVED','backend card','Exact offline interval assessment; source and backend timestamps visible');await close();
      },
      S7:async()=>{await road('S7');await drive('S7');await mark('BROLL_DRIVE','CARLA','Brand review required; no approved route, S7-only retake if necessary');
        await hold(input.plan.s7DriveSeconds);await mark('SESSION_END','CARLA','Drive complete; normal Stop-and-keep-data follows');}
    };
    for(const row of input.plan.segments.filter(r=>r.id!=='S0' && !(input.plan.resume?.stage==='after-S1' && r.id==='S1')))await segment(row.id,handlers[row.id]);
    if(!input.plan.retainDemoOnFailure){
      await button('Demo controls').click();await dialog().getByRole('button',{name:'Stop demo and keep data',exact:true}).click();
      await operate({action:'stop-demo'},()=>dialog().getByRole('button',{name:'Stop demo and keep data',exact:true}).click());
    }
    assert(!failed && armed===null,'PROMO_UNCERTAIN_TERMINAL_STATE');
  } catch(error){failed=failed??browserFailure(error);record({stage:active,outcome:'PAUSED',code:failed,automaticResume:false});}
  finally {if(browser)await browser.close();broker.close();
    fs.writeFileSync(path.join(input.records,'promo-ui-report.json'),JSON.stringify({outcome:failed?'PAUSED':'PASS',code:failed,stages,
      observedEffects:events.length,publications:sent.filter(s=>['publish','service-publish'].includes(s.action)).map(s=>({action:s.action,version:s.version,release:s.release})),
      replayed:false,S7:'REQUIRES_CLAUDE_VISUAL_REVIEW'},null,2)+'\n',{mode:0o600});}
  return failed?2:0;
}
if(process.argv[1] && import.meta.url===pathToFileURL(process.argv[1]).href)process.exitCode=await run(JSON.parse(fs.readFileSync(process.argv[2],'utf8')));
