# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Exact same-VM /run-only profiler transaction and closed numeric collection."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import time

ROOT=Path('/run/aos-vision-stage-profile')
UNITS={'camera':'aos-camera-access.service','ingress':'aos-camera-ingress.service','exchange':'aos-vision-exchange.service'}
TYPES={'camera':'camera_access_exec_t','ingress':'camera_ingress_exec_t','exchange':'vision_exchange_exec_t'}

def call(args,timeout=20):
    done=subprocess.run(args,capture_output=True,text=True,timeout=timeout)
    assert done.returncode==0,'STAGE_GUEST_COMMAND_FAILED'
    return done.stdout

def properties(name):
    value=dict(row.split('=',1) for row in call(['systemctl','show',name,'--property=MainPID,ActiveState,NRestarts,User,Group,ExecStart,FragmentPath']).splitlines() if '=' in row)
    # ExecStart also prints volatile timestamps, PID and exit status. Compare
    # the actual executable/argv/ignore_errors, not an old process identity.
    value['ExecStart']=value['ExecStart'].split(' ; start_time=',1)[0]
    return value

def dropin(role):return Path('/run/systemd/system')/(UNITS[role]+'.d/97-vision-stage-profile.conf')
def text(role):return '[Service]\nExecStart=\nExecStart='+str(ROOT/'exec'/role)+'\n'

def check():
    assert os.geteuid()==0 and Path('/etc/machine-id').read_text().strip()=='89273f164be04b22b4cb58d08533c8bc','STAGE_SAME_VM_REQUIRED'
    assert call(['getenforce']).strip()=='Enforcing','STAGE_ENFORCING_REQUIRED'

def prepare(binary,probe):
    check();assert not ROOT.exists() and not any(dropin(role).exists() for role in UNITS),'STAGE_OTHER_OWNER'
    before={role:properties(unit) for role,unit in UNITS.items()}
    assert before['camera']['ActiveState']=='active','STAGE_CAMERA_BASELINE_REQUIRED'
    ROOT.mkdir(mode=0o755);(ROOT/'private').mkdir(mode=0o700)
    stock={role:dict(v) for role,v in before.items()}
    (ROOT/'private/stock.json').write_text(json.dumps(stock))
    (ROOT/'private/policy').write_bytes(Path('/sys/fs/selinux/policy').read_bytes())
    (ROOT/'private/slot').write_text(os.readlink('/var/aos/workdirs/sm/runtimes/systemd-slot-camera-access/active'))
    call(['systemctl','stop',UNITS['exchange'],UNITS['ingress'],UNITS['camera']],30)
    assert all(properties(v)['MainPID']=='0' for v in UNITS.values()),'STAGE_STOP_NOT_CONFIRMED'
    (ROOT/'exec').mkdir(mode=0o755)
    call(['mount','-t','tmpfs','-o','size=2m,mode=0755,nodev','tmpfs',str(ROOT/'exec')])
    call(['chcon','-t','camera_access_store_t',str(ROOT)])
    target=ROOT/'probe.py';target.write_bytes(probe);target.chmod(0o444)
    call(['chcon','-t','camera_access_store_t',str(target)])
    for role in UNITS:
        target=ROOT/'exec'/role;target.write_bytes(binary);target.chmod(0o555)
        call(['chcon','-t',TYPES[role],str(target)])
        path=dropin(role);path.parent.mkdir(mode=0o755,parents=True,exist_ok=True)
        assert not path.parent.is_symlink() and path.parent.stat().st_uid==0 and not path.parent.stat().st_mode&0o022
        path.write_text(text(role));path.chmod(0o644)
    call(['systemctl','daemon-reload'])
    call(['systemctl','start',UNITS['camera']],15)
    after={role:properties(unit) for role,unit in UNITS.items()}
    assert after['camera']['ActiveState']=='active' and int(after['camera']['MainPID'])>0,'STAGE_PROFILE_CAMERA_NOT_STARTED'
    return dict(prepared=True,stockPolicyUnchanged=(ROOT/'private/policy').read_bytes()==Path('/sys/fs/selinux/policy').read_bytes(),
                originalPayloadUnchanged=True,temporaryOnly=True)

def restore():
    check()
    if not ROOT.exists():return dict(profilerAbsent=True)
    stock=json.loads((ROOT/'private/stock.json').read_bytes())
    call(['systemctl','stop',UNITS['exchange'],UNITS['ingress'],UNITS['camera']],30)
    assert all(properties(v)['MainPID']=='0' for v in UNITS.values()),'STAGE_PROFILE_OWNERS_NOT_STOPPED'
    for role in UNITS:
        path=dropin(role)
        if path.exists():
            assert path.is_file() and not path.is_symlink() and path.read_text()==text(role),'STAGE_DROPIN_CHANGED'
            path.unlink()
    call(['systemctl','daemon-reload'])
    if os.path.ismount(ROOT/'exec'):call(['umount',str(ROOT/'exec')])
    assert Path('/sys/fs/selinux/policy').read_bytes()==(ROOT/'private/policy').read_bytes(),'STAGE_POLICY_CHANGED'
    assert os.readlink('/var/aos/workdirs/sm/runtimes/systemd-slot-camera-access/active')==(ROOT/'private/slot').read_text(),'STAGE_SLOT_CHANGED'
    for role,unit in UNITS.items():
        now=properties(unit)
        assert now['ExecStart']==stock[role]['ExecStart'] and now['User']==stock[role]['User'] and now['Group']==stock[role]['Group'],'STAGE_STOCK_COMMAND_NOT_RESTORED'
    # Source has already stopped ingress/exchange normally. Restore the OEM
    # camera owner to its healthy retained baseline, then normal VM stop follows.
    call(['systemctl','start',UNITS['camera']],15)
    assert properties(UNITS['camera'])['ActiveState']=='active','STAGE_STOCK_CAMERA_NOT_RESTORED'
    assert ROOT.parent==Path('/run') and ROOT.name=='aos-vision-stage-profile' and not ROOT.is_symlink()
    shutil.rmtree(ROOT)
    return dict(stockCommandsRestored=True,policyUnchanged=True,slotUnchanged=True,profilerAbsent=not ROOT.exists(),cameraHealthy=True)

def numbers(path):
    try:return {k:int(v) for k,v in (row.split() for row in path.read_text().splitlines()) if v.isdigit()}
    except (OSError,ValueError):return {}

def processes():
    found={}
    for proc in Path('/proc').iterdir():
        if not proc.name.isdigit():continue
        try:
            args=(proc/'cmdline').read_bytes()[:4096].split(b'\0')
            # The fixed launcher execs the same /app/entry.py path in both
            # containers. Resolve only that candidate's deployed manifest;
            # do not guess its role from a Python module name in argv.
            if b'/app/entry.py' not in args:continue
            identity=json.loads((proc/'root/app/service-manifest.json').read_bytes())
            role={'vision-perception':'perception','vision-assessment':'assessment'}.get(identity.get('codename'))
            if role is None:continue
            lines=[v[3:] for v in (proc/'cgroup').read_text().splitlines() if v.startswith('0::')]
            assert len(lines)==1
            group=Path('/sys/fs/cgroup'+lines[0]);cpu=(group/'cpu.max').read_text().split()
            stats=(proc/'stat').read_text().rpartition(') ')[2].split()
            row=dict(pid=int(proc.name),cpuQuotaUs=int(cpu[0]) if cpu[0]!='max' else -1,cpuPeriodUs=int(cpu[1]),
                     cpuStat=numbers(group/'cpu.stat'),memoryBytes=int((group/'memory.current').read_text()),
                     memoryEvents=numbers(group/'memory.events'),userTicks=int(stats[11]),systemTicks=int(stats[12]))
            assert role not in found,'STAGE_MULTIPLE_SERVICE_PROCESSES';found[role]=row
        except (FileNotFoundError,ProcessLookupError):continue
    return found

def collect(cursor=None):
    check();began=time.monotonic_ns()
    # This immutable guest's systemd has no PCRE2 grep support. Filter bounded
    # structured rows locally; never export unrelated owner journal messages.
    args=['journalctl','-b','--no-pager','-o','json','-n','10000']
    for unit in UNITS.values():args.extend(['-u',unit])
    if cursor:args.append('--after-cursor='+cursor)
    raw=call(args,15);assert len(raw)<8*1024**2,'STAGE_LOG_BATCH_LIMIT'
    events=[];last=cursor
    for line in raw.splitlines():
        if not line.startswith('{'):continue
        value=json.loads(line);message=value.get('MESSAGE','');last=value.get('__CURSOR',last)
        if not message.startswith('VSTAGE '):continue
        row=json.loads(message[7:]);assert set(row)>={'stage','ns'}
        assert row['stage'] in ('PROBE','PAIR','ADMIT','INGRESS','CONTEXT','POST','CALIBRATION','RAW','LATEST','ASSESSMENT')
        assert all(type(v) in (int,float,bool) for k,v in row.items() if k!='stage')
        events.append(row);last=value['__CURSOR']
    return dict(beginNs=began,endNs=time.monotonic_ns(),events=events,cursor=last,processes=processes(),
                owners={role:{k:v for k,v in properties(unit).items() if k in ('ActiveState','MainPID','NRestarts')} for role,unit in UNITS.items()})
