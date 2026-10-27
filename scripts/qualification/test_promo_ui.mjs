// SPDX-FileCopyrightText: 2026 maninblack
// SPDX-License-Identifier: MIT
import assert from 'node:assert/strict';
import test from 'node:test';
import {PassThrough} from 'node:stream';
import {moving,stopped,offlineRecords,recordKey,initialWindowArgs,emptyFactoryService,reconciledVdp} from './promo_ui.mjs';
import {readBroker} from './ui_read_broker.mjs';
test('warm connection skips completed publication and provisioning only for the exact pending release',()=>{
  const resume={stage:'connect-before-S1',version:'123.0.0',publishRequest:'published',provisionRequest:'provisioned'};
  const ops={active:null,uncertain:false,jobs:[{id:'published',action:'publish',state:'COMPLETED',version:'123.0.0'},
    {id:'provisioned',action:'provision',state:'COMPLETED'}]};
  const snapshot={registrationComplete:true};
  const platform={state:'CURRENT',value:{online:'ONLINE',pendingVersion:'123.0.0',installedVersion:'0.0.0'}};
  assert.deepEqual(reconciledVdp(resume,ops,snapshot,platform),{version:'123.0.0',profile:'v1'});
  assert.throws(()=>reconciledVdp({...resume,publishRequest:'different'},ops,snapshot,platform),/RECEIPT_CHANGED/);
  assert.throws(()=>reconciledVdp(resume,{...ops,active:'busy'},snapshot,platform),/NOT_IDLE/);
  assert.throws(()=>reconciledVdp(resume,ops,{registrationComplete:false},platform),/PENDING_VDP_REQUIRED/);
  assert.throws(()=>reconciledVdp(resume,ops,snapshot,{...platform,value:{...platform.value,installedVersion:'123.0.0'}}),/PENDING_VDP_REQUIRED/);
  const connected={...resume,stage:'connected-before-S1',connectRequest:'connected'};
  assert.throws(()=>reconciledVdp(connected,ops,snapshot,platform),/CONNECTION_RECEIPT_REQUIRED/);
  assert.deepEqual(reconciledVdp(connected,{...ops,jobs:[...ops.jobs,{id:'connected',action:'connect-test',state:'COMPLETED'}]},snapshot,platform),{version:'123.0.0',profile:'v1'});
});
test('fresh unprovisioned Factory service slots use the actual pinned wording',()=>{
  assert(emptyFactoryService('Brake Health Service not observed Independent service'));
  assert(emptyFactoryService('Tire Health Not installed Independent service'));
  assert(!emptyFactoryService('Brake Health Capability V1 · release 1.2.3'));
  assert(!emptyFactoryService('Service not observed Capability V2 · release 1.2.3'));
});

test('movement and Safe Stop require fresh independent physical state',()=>{
  const c={fresh:true,held:false,mode:'AUTOPILOT',speed:8,brake:0};assert(moving(c));
  for(const change of [{fresh:false},{held:true},{mode:'MANUAL'},{speed:0},{speed:3}])assert(!moving({...c,...change}));
  assert(stopped({...c,mode:'SAFE_STOP',speed:0,brake:1}));
  assert(!stopped({...c,mode:'SAFE_STOP',speed:0,brake:.2}));
});
test('initial browser placement requires the complete normal-owner bounds',()=>{
  assert.deepEqual(initialWindowArgs({left:900,top:100,width:880,height:1000}),['--window-position=900,100','--window-size=880,1000']);
  assert.throws(()=>initialWindowArgs({left:900,top:100,width:880,height:1000,move:true}),/BOUNDS_REQUIRED/);
  assert.throws(()=>initialWindowArgs({left:NaN,top:100,width:880,height:1000}),/BOUNDS_REQUIRED/);
});
test('offline record selection refuses stale versions, old records, wrong interval and pre-reconnect receipt',()=>{
  const begin=Date.parse('2026-10-27T10:00:00Z'),end=begin+15000;
  const good={backendReceivedAt:new Date(end+5000).toISOString(),deliveryState:'DURABLY_RECEIVED',
    message:{messageType:'BRAKE_HEALTH_ASSESSMENT',serviceVersion:'1.2.3',assessmentId:'new',eventId:'opaque-event',
      sourceEventTime:new Date(begin+5000).toISOString()}};
  const select=(row,prior=[])=>offlineRecords({observations:{assessments:{data:{items:[row]}}}},'1.2.3',begin,end,prior);
  assert.equal(select(good).length,1);assert.equal(select(good,['new']).length,0);
  for(const row of [{...good,deliveryState:'CONFLICT'},
    {...good,backendReceivedAt:new Date(begin).toISOString()},
    {...good,message:{...good.message,serviceVersion:'1.2.2'}},
    {...good,message:{...good.message,sourceEventTime:new Date(begin-1000).toISOString()}},
    {...good,message:{...good.message,sourceEventTime:'invalid'}}])assert.equal(select(row).length,0);
  assert.deepEqual(JSON.parse(recordKey(good)),['BRAKE_HEALTH_ASSESSMENT','1.2.3','opaque-event',good.backendReceivedAt]);
});
test('dialog pause is propagated without replay or another armed request',async()=>{
  const input=new PassThrough(),output=new PassThrough();const broker=readBroker(input,output);const sent=[];
  output.on('data',value=>sent.push(JSON.parse(value)));
  const p=broker.request('capture',{action:'guard'});
  input.write('{"id":1,"ok":false,"code":"SYSTEM_DIALOG_VISIBLE"}\n');
  await assert.rejects(p,/SYSTEM_DIALOG_VISIBLE/);assert.equal(sent.length,1);
  assert.throws(()=>broker.request('native',{action:'Autopilot'}),/NOT_IDLE/);broker.close();
});
