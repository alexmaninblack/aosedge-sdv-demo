# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Same retained-VM stage profile, not a retry of the failed three-hour soak."""
import json
from pathlib import Path
import shlex
import subprocess
import sys
import time

import remote_harness as h

def guest(native,root,action,cursor=None,data=None):
    from aosedge_demo_orchestrator.environment import JOURNAL
    from aosedge_demo_orchestrator.vm import access_path
    from aosedge_demo_orchestrator.guest_access import ssh_command
    item=json.loads((native/JOURNAL).read_bytes())['vehicles']['test']
    command=ssh_command(access_path(native,'test'),item['sshPort'],8)
    source=(root/'vision_stage_guest.py').read_text()
    gated=json.loads((root/'context.json').read_bytes()).get('observerAba',False)
    if gated:source+='\n'+(root/'vision_stage_gate_guest.py').read_text()
    if action=='prepare':
        probe=(root/'vision_stage_probe.py').read_bytes()
        if gated:
            from vision_stage_gate_probe import compose
            probe=compose(probe)
        expression='prepare(bytes.fromhex('+repr((root/'stage-launcher').read_bytes().hex())+'),bytes.fromhex('+repr(probe.hex())+'))'
    elif action=='restore':expression='restore()'
    elif action=='arm':
        h.require(gated,'STAGE_GATE_NOT_AUTHORIZED');expression='arm_gate()'
    elif action=='capability':
        h.require(gated,'STAGE_GATE_NOT_AUTHORIZED');expression='gate_capability()'
    elif action=='gate':
        h.require(gated and type(data) is dict and set(data)=={'enabled','generation'}
            and type(data['enabled']) is bool and data['generation'] in (0,1),'STAGE_GATE_INPUT_INVALID')
        expression='switch_gate('+repr(data['enabled'])+','+repr(data['generation'])+')'
    else:
        h.require(action=='collect','STAGE_GUEST_ACTION_INVALID');expression=('gate_collect(' if gated and (root/'aba-armed.json').is_file() else 'collect(')+repr(cursor)+')'
    code=source+'\ntry:\n value='+expression+'\n print(json.dumps(dict(ok=True,value=value)))\nexcept Exception as error:\n value=str(error);print(json.dumps(dict(ok=False,code=value if value.isupper() and len(value)<150 else type(error).__name__)))\n'
    before=time.monotonic_ns()
    # A binary's hex encoding must not become one Linux exec argument. Stream
    # the program through stdin, as the normal guest qualification helper does.
    marker='VISION_STAGE_PRIVATE_CODE'
    h.require(marker not in code,'STAGE_CODE_DELIMITER_CONFLICT')
    done=subprocess.run(command,input="python3 -I -B - <<'"+marker+"'\n"+code+'\n'+marker+'\n',capture_output=True,text=True,timeout=60)
    after=time.monotonic_ns()
    if done.returncode:
        closed='ARGUMENT_LIMIT' if 'argument list too long' in done.stderr.lower() else 'SSH_FAILED' if done.returncode==255 else 'REMOTE_EXEC_FAILED'
        h.atomic(root/('stage-'+action+'-transport-error.json'),dict(code=closed,exitStatus=done.returncode,codeBytes=len(code),stdoutBytes=len(done.stdout)))
    h.require(done.returncode==0 and len(done.stdout)<8*1024**2,'STAGE_GUEST_TRANSPORT_FAILED')
    result=json.loads(done.stdout);h.require(result['ok'],result.get('code','STAGE_GUEST_FAILED'))
    value=result['value']
    if action=='collect':value.update(hostBeforeNs=before,hostAfterNs=after)
    else:h.atomic(root/('stage-'+action+'.json'),value)
    return value

def start_clock(root,package):
    """The scenario, not an interactive observer, owns this read-only child."""
    with (root/'stage-clock-worker.log').open('x') as log:
        child=subprocess.Popen([sys.executable,'-I','-B',str(root/'vision_stage_clock.py'),'--worker',str(root),'--package',str(package)],
            stdin=subprocess.DEVNULL,stdout=log,stderr=log,start_new_session=True)
    h.atomic(root/'stage-clock-owner.json',dict(pid=child.pid,readOnlyClockSidecar=True,ownedByScenario=True))
    return child

def run(app,native,workspace,root,duration=2100,ui_probes=False):
    from vision_services_soak import owners,api
    initial=owners(app,native,workspace);began=time.monotonic();samples=events=0;cursor=None;next_guest=0
    h.require(duration==2100,'STAGE_QUALIFIED_DURATION_REQUIRED')
    probes=None
    if ui_probes:
        from vision_stage_ui_probe import Probes
        from vision_presenter_page import prove as page
        from vision_native_controls import prove as controls
        from vision_services_review import native_display_proof
        probes=Probes(root,lambda case:page(workspace,case,expected_state=None),
            lambda case:controls(initial['drivingControl'],case),lambda case:native_display_proof(app,native,case),api)
    with (root/'stage-events.jsonl').open('x') as event_log,(root/'stage-host.jsonl').open('x') as host_log,(root/'stage-guest.jsonl').open('x') as guest_log:
        while time.monotonic()-began<duration:
            cycle=time.monotonic();seconds=round(cycle-began,2)
            h.require(not (root/'stop.request').exists(),'STAGE_OPERATOR_STOPPED')
            h.require(owners(app,native,workspace)==initial,'STAGE_SOURCE_OWNER_CHANGED')
            t0=time.monotonic_ns();view=api();t1=time.monotonic_ns();vision=view.get('vision') or {}
            value=dict(seconds=seconds,beginNs=t0,endNs=t1,state=vision.get('state'),reason=vision.get('reason'),
                       frame=vision.get('frame'),cameraFrame=vision.get('cameraFrame'),captureAgeMs=vision.get('captureAgeMs'))
            h.require(value['state'] in ('AVAILABLE','UNAVAILABLE','WARMING','INCOMPATIBLE'),'STAGE_API_STATE_INVALID')
            h.require(value['reason'] is None or value['reason'].replace('_','').isupper(),'STAGE_API_REASON_INVALID')
            host_log.write(json.dumps(value)+'\n');host_log.flush();samples+=1
            if seconds>=next_guest:
                collected=guest(native,root,'collect',cursor);cursor=collected.pop('cursor');batch=collected.pop('events')
                h.require(len(batch)<=20000,'STAGE_EVENT_BATCH_LIMIT')
                for row in batch:event_log.write(json.dumps(row,separators=(',',':'))+'\n')
                event_log.flush();events+=len(batch)
                collected['seconds']=seconds;guest_log.write(json.dumps(collected)+'\n');guest_log.flush()
                h.require(set(collected['processes'])=={'perception','assessment'},'STAGE_SERVICE_PROCESS_MISSING')
                h.require(all(v['ActiveState']=='active' and int(v['MainPID'])>0 and v['NRestarts']=='0' for v in collected['owners'].values()),'STAGE_PROFILE_OEM_OWNER_UNHEALTHY')
                next_guest=seconds+5
            h.require(event_log.tell()<32*1024**2 and host_log.tell()<2*1024**2 and guest_log.tell()<4*1024**2,'STAGE_EVIDENCE_LIMIT')
            h.atomic(root/'stage-progress.json',dict(state='MEASURING',seconds=seconds,requiredSeconds=duration,
                      hostSamples=samples,stageEvents=events,analysisState=value['state'],captureAgeMs=value['captureAgeMs'],
                      uiProbesCompleted=len(probes.results) if probes else 0))
            if probes is not None and probes.due(seconds):
                probes.run(time.monotonic()-began)
            time.sleep(max(0,1-(time.monotonic()-cycle)))
        collected=guest(native,root,'collect',cursor);collected.pop('cursor');batch=collected.pop('events')
        for row in batch:event_log.write(json.dumps(row,separators=(',',':'))+'\n')
        events+=len(batch);collected['seconds']=round(time.monotonic()-began,2);guest_log.write(json.dumps(collected)+'\n')
    result=dict(outcome='STAGE_MEASUREMENT_ENDED_NOT_ACCEPTANCE',actualSeconds=round(time.monotonic()-began,2),
                hostSamples=samples,stageEvents=events,productRebuilt=False,permissionsChanged=False,ageLimitChanged=False)
    if probes is not None:
        h.require(len(probes.results)==3,'STAGE_UI_PROBE_COVERAGE_INCOMPLETE')
        result['uiProbes']=dict(completed=3,scheduledSeconds=[0,900,1800],findings=sum(v['outcome']=='UI_PROBE_FINDING' for v in probes.results))
        h.atomic(root/'stage-ui-result.json',dict(acceptanceClaimed=False,probes=probes.results))
    h.atomic(root/'stage-measured.json',result);return result
