#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Bounded read-only discovery of the authenticated Cloud rollout contract."""
import argparse
import contextlib
import io
import json
from pathlib import Path
import re
import shlex
import subprocess
import sys
import urllib.error
import urllib.request
sys.path.insert(0,str(Path(__file__).resolve().parent))
import remote_harness as h


def sdk(tooling, mode):
    sys.path.insert(0,tooling);r=json.loads(sys.stdin.read())
    from aosedge_demo_orchestrator.unit_cloud import Cloud
    with contextlib.redirect_stdout(io.StringIO()),contextlib.redirect_stderr(io.StringIO()):
        cloud=Cloud(r)
        out={}
        if mode=='native':
            from aosedge_demo_orchestrator.environment import JOURNAL
            from aosedge_demo_orchestrator.vm import access_path
            from aosedge_demo_orchestrator.guest_access import ssh_command
            native=Path.home()/'SDV-Vision-Camera-Image-Lab-Data';state=json.loads((native/JOURNAL).read_bytes());item=state['vehicles']['test']
            assert item['unitId']=='af6d074a-6ce1-49ba-b613-0476e7b6d1b5'
            probe='''import json,pathlib,sqlite3
p=pathlib.Path('/var/aos/workdirs/sm/runtimes/rootfs')
out=dict(version=pathlib.Path('/etc/aos/version').read_text().strip(),native=json.loads((p/'installed_instance.json').read_bytes()),flags=[n for n in ('pending_instance.json','do_update','do_apply','updated','failed') if (p/n).exists()])
with sqlite3.connect('file:/var/aos/workdirs/cm/cm.db?mode=ro',uri=True) as db:
 out['schema']=db.execute('SELECT name,sql FROM sqlite_master WHERE type=?',('table',)).fetchall()
 rows=db.execute('SELECT desiredStatus,updateState FROM updatemanager').fetchall()
 def project(v):
  if isinstance(v,list):return [project(i) for i in v if isinstance(i,(list,dict))]
  if isinstance(v,dict):return {k:(x if k in ('itemId','version','type','subjectId','state','phase') and isinstance(x,(str,int,bool)) else project(x)) for k,x in v.items() if isinstance(x,(list,dict)) or k in ('itemId','version','type','subjectId','state','phase')}
  return None
 out['desiredUpdate']=[]
 for desired,update in rows:
  out['desiredUpdate'].append(dict(desired=project(json.loads(desired)) if desired else None,state=update if isinstance(update,str) and update.isalpha() and len(update)<32 else 'UNRECOGNIZED'))
 out['rootCatalog']=db.execute('SELECT version,state FROM imagemanager WHERE itemID=?',('40ed2e6e-2aee-45f5-af80-3ab6928771ff',)).fetchall()
print(json.dumps(out))
'''
            done=subprocess.run(ssh_command(access_path(native,'test'),item['sshPort'],5),input='python3 -c '+shlex.quote(probe)+'\n',capture_output=True,text=True,timeout=30)
            out=dict(exit=done.returncode,stdout=done.stdout,stderr=done.stderr[-1500:],hostVm=item['runtime']['state'])
        elif mode=='docs':
            for path in ('docs','docs/','swagger/','schema/'):
                req=urllib.request.Request(cloud.base+path,headers={'Accept':'text/html,application/json'})
                try:
                    with cloud.opener.open(req,timeout=12) as response:
                        raw=response.read(262145);text=raw.decode(errors='replace')
                        out[path]=dict(status=response.status,contentType=response.headers.get('Content-Type'),
                            links=re.findall(r'(?:url|src|href)\s*[:=]\s*[\"\']([^\"\']{1,200})',text),
                            schemaHints=[text[max(0,m.start()-80):m.end()+120] for m in re.finditer('schema|swagger|openapi',text,re.I)][:12])
                except urllib.error.HTTPError as error:out[path]=dict(status=error.code)
        elif mode in ('schema','membership-schema'):
            schema=cloud.call('openapi.json')
            paths={k:v for k,v in schema['paths'].items() if ('/units/' in k and 'unit-sets' in k or '/unit-sets/' in k and '/units' in k) and 'fleet' not in k} if mode=='membership-schema' else {k:v for k,v in schema['paths'].items() if 'fleet-validation' in k}
            refs=set(re.findall(r'#/components/schemas/([^" ]+)',json.dumps(paths)))
            definitions={};pending=list(refs)
            while pending:
                name=pending.pop()
                if name in definitions:continue
                value=schema['components']['schemas'][name];definitions[name]=value
                pending.extend(re.findall(r'#/components/schemas/([^" ]+)',json.dumps(value)))
            out=dict(paths=paths,definitions=definitions)
        elif mode=='routes':
            schema=cloud.call('openapi.json')
            out={k:{method:op.get('summary') for method,op in value.items() if isinstance(op,dict)} for k,value in schema['paths'].items()
                if any(s in k for s in ('batch','schedule','desired','campaign'))}
        elif mode=='fleet':
            out['permissions']=[p for p in cloud.user['effectivePermissions'] if 'validation_batch' in p]
            if 'fleet_validation_batch_list' in out['permissions']:
                out['batches']=cloud.pages('fleet-validation-batch/?fleet_id=3871b7c7-c105-4cac-bec9-d9e4447c2a3d')
        else:
            for path in ('campaigns/','units/af6d074a-6ce1-49ba-b613-0476e7b6d1b5/available-components/'):
                try:out[path]=cloud.call(path) if 'available-components' in path else cloud.pages(path)
                except Exception as error:out[path]=dict(error=str(error))
            units=cloud.pages('units/');out['rootTypeRecipients']=[];out['unitCount']=len(units)
            assert len(units)<=16
            for summary in units:
                unit=cloud.call('units/'+summary['id']+'/')
                roots=[v for v in unit.get('unit_update_components') or [] if v.get('type')=='aos-vision-vm-1.0.0-main-qemuarm64-rootfs']
                if roots:out['rootTypeRecipients'].append(dict(id=unit['id'],status=unit['status'],roots=roots))
            out['fleet']=cloud.call('fleets/3871b7c7-c105-4cac-bec9-d9e4447c2a3d/')
            out['root6Batch']=cloud.call('verification-batch/4a301d10-2ecf-488a-8446-effecbfd39b9/')
            out['fleetBatches']=cloud.pages('fleets/3871b7c7-c105-4cac-bec9-d9e4447c2a3d/fleet-validation-batches/')
    print(json.dumps(out))


def main():
    p=argparse.ArgumentParser();p.add_argument('--config',type=Path);p.add_argument('--sdk');p.add_argument('--mode',choices=('docs','campaigns','schema','native','routes','fleet','membership-schema'),default='docs');a=p.parse_args()
    if a.sdk:return sdk(a.sdk,a.mode)
    from vision_vm_campaign import configuration
    c=configuration(a.config);py=c['main']['packageRoot']+'/demo-artifacts/aosedge-sdv-demo/host-runtime/python/bin/python3.12'
    source=Path(__file__).read_text().split('def main():',1)[0]
    code='''import sys,json,subprocess
from pathlib import Path
c=json.loads(Path(CONTEXT).read_bytes());package=Path(c['main']['packageRoot']);bundle=Path(c['host']['bundle'])
sys.path.insert(0,str(package/'aosedge-sdv-demo/apps/demo-orchestrator/src'))
import aosedge_demo_orchestrator
from aosedge_demo_orchestrator import runtime_paths
tooling=bundle/'Contents/Resources/tooling/aosedge-sdv-demo/apps/demo-orchestrator/src';aosedge_demo_orchestrator.__path__.insert(0,str(tooling/'aosedge_demo_orchestrator'))
from aosedge_demo_orchestrator import vision_bootstrap as v
from aosedge_demo_orchestrator.environment import JOURNAL
from aosedge_demo_orchestrator.status import load_configuration
from aosedge_demo_orchestrator.cloud_runtime import launch
from aosedge_demo_orchestrator.cloud_connection import cloud_binding
native=Path.home()/v.INSTANCE_NAME;state=json.loads((native/JOURNAL).read_bytes())
assert state['vehicles']['test']['unitId']=='af6d074a-6ce1-49ba-b613-0476e7b6d1b5'
with runtime_paths.installed_session(native):
 config=load_configuration(native);sdk,env=launch(native,config['cloudPython'],'unit_cloud.py')
 request=dict(credential=str(config['cloudProfiles']['oem-delivery']['credential']),cloudDomain='aoscloud.io',ownerId=cloud_binding(state)['ownerId'])
 source=SOURCE
 source=source.replace("sys.path.insert(0,str(Path(__file__).resolve().parent))\\nimport remote_harness as h",'')
 runner=source+'\\nsdk('+repr(str(tooling))+','+repr(MODE)+')'
 done=subprocess.run([sdk[0],'-I','-B','-c',runner],input=json.dumps(request),capture_output=True,text=True,env=env,timeout=90)
 print(done.stdout if done.returncode==0 else json.dumps(dict(exit=done.returncode,diagnostic=done.stderr[-1500:])))
'''.replace('CONTEXT',repr(c['remoteRoot']+'/vision-catalog-recovery-04/context.json')).replace('SOURCE',repr(source)).replace('MODE',repr(a.mode))
    print(h.remote(c['transport'],shlex.join([py,'-I','-B','-c',code]),timeout=100))


if __name__=='__main__':main()
