// SPDX-FileCopyrightText: 2026 maninblack
// SPDX-License-Identifier: MIT
// Read-only presentation navigation for the continuous recording.
import fs from 'node:fs';import path from 'node:path';import {createRequire} from 'node:module';
import {initialWindowArgs,offlineRecords,recordKey} from './promo_ui.mjs';
const input=JSON.parse(fs.readFileSync(process.argv[2],'utf8')),origin='http://127.0.0.1:18080';
const {chromium}=createRequire(input.modulePath)('@playwright/test');let context,last=0;
const log=value=>fs.appendFileSync(path.join(input.records,'viewer.jsonl'),JSON.stringify(value)+'\n');
try{
 context=await chromium.launchPersistentContext(input.profileDirectory,{executablePath:input.browserExecutable,headless:false,chromiumSandbox:true,viewport:null,args:[`--app=${origin}/#native-browser`,'--no-first-run','--no-default-browser-check','--disable-background-networking','--disable-component-update','--disable-sync',...initialWindowArgs(input.windowBounds)]});
 await context.route('**/*',route=>route.request().method()==='GET' && new URL(route.request().url()).origin===origin?route.continue():route.abort());
 const page=context.pages()[0]??await context.newPage();page.setDefaultTimeout(5000);await page.goto(origin+'/#native-browser');
 const button=name=>page.getByRole('button',{name,exact:true}),dialog=()=>page.getByRole('dialog');
 console.log('VIEWER_READY');
 while(!fs.existsSync(path.join(input.records,'stop.json'))){
  let command;try{command=JSON.parse(fs.readFileSync(path.join(input.records,'view.json'),'utf8'));}catch{}
  if(command && command.sequence!==last){last=command.sequence;
   try{
    if(await dialog().count())await dialog().getByRole('button',{name:'Close dialog',exact:true}).click();
    await button(command.team==='platform'?'Platform Team':command.team==='brake'?'Brake Team':command.team==='tire'?'Tire Team':'Vehicle').click();
    if(command.profile){const p={platform:['Braking telemetry','Brake analysis','Tire & advisory'],brake:['Braking windows','Condition assessment','Driver advisory'],tire:['Tire health']};await page.getByRole('group',{name:'Capability profile',exact:true}).getByRole('button',{name:command.profile+' '+p[command.team][Number(command.profile[1])-1],exact:true}).click();}
    if(command.backend){await button((command.backend==='brake'?'Brake':'Tire')+' backend Open dashboard').click();}
    let recordOpened=false,sourceEventVisible=false,backendReceivedVisible=false;
    if(command.offline){
     const r=await page.request.get(origin+'/api/presenter/backend/brake'),v=await r.json();
     const matches=offlineRecords(v,command.version,Date.parse(command.begin),Date.parse(command.end),[]);
     if(matches.length===1){await dialog().getByRole('button',{name:'Records',exact:true}).click();const key=recordKey(matches[0]);
      for(let p=0;p<32 && !recordOpened;p++){for(const b of await dialog().locator('button[data-record-ref]').all())if(await b.getAttribute('data-record-ref')===key){await b.click();recordOpened=true;break;}
       if(!recordOpened){const next=dialog().getByRole('navigation',{name:'Backend record pages'}).getByRole('button',{name:'Next',exact:true});if(!await next.count() || !await next.isEnabled())break;await next.click();}}
      if(recordOpened){const text=await dialog().innerText();sourceEventVisible=text.includes('Source event');backendReceivedVisible=text.includes('Backend received');}
     }
    }
    log({sequence:last,view:command,recordOpened,sourceEventVisible,backendReceivedVisible});
   }catch{log({sequence:last,code:'VIEW_NAVIGATION_SKIPPED',view:command});}
  }
  await new Promise(r=>setTimeout(r,300));
 }
}finally{if(context)await context.close();console.log('VIEWER_CLOSED');}
