# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Pinned bootstrap sent as a private SSH command; no retained owner is invoked."""
import hashlib
import io
import json
import os
from pathlib import Path
import platform
import signal
import subprocess
import sys
import tarfile
import tempfile

JOURNAL=Path('.run/demo-current/journal.json')


def require(ok,code):
    if not ok:raise ValueError(code)


def atomic(name,value):
    scratch=ROOT/(name+'.pending')
    with scratch.open('x') as stream:json.dump(value,stream,sort_keys=True);stream.write('\n')
    scratch.rename(ROOT/name)


def empty_lsof(*args):
    done=subprocess.run(['/usr/sbin/lsof',*args],capture_output=True,timeout=5)
    return done.returncode==1 and not done.stdout and not done.stderr


def snapshot():
    root=Path.home()/'SDV-Vision-Camera-Image-Lab-Data'
    original=(root/JOURNAL).read_bytes();j=json.loads(original);v=j['vehicles']['test'];disk=root/v['overlay']
    comm=subprocess.check_output(['/bin/ps','-axo','pid=,comm='],text=True).splitlines()
    args=subprocess.check_output(['/bin/ps','-axo','pid=,command='],text=True).splitlines()
    commands={r.split(None,1)[0]:r.split(None,1)[1] for r in args if len(r.split(None,1))==2}
    qemu=any(Path(r.split(None,1)[1]).name=='qemu-system-aarch64' and
         (str(root) in commands.get(r.split(None,1)[0],'') or v['localVmId'] in commands.get(r.split(None,1)[0],''))
         for r in comm if len(r.split(None,1))==2)
    require(v['localVmId']=='89273f16-4be0-4b22-b4cb-58d08533c8bc' and v['unitId']=='af6d074a-6ce1-49ba-b613-0476e7b6d1b5'
            and j['source']['state']==v['runtime']['state']=='STOPPED' and disk.is_file() and not disk.is_symlink()
            and not qemu and empty_lsof('-t',str(disk)),'RETAINED_VISION_NOT_STOPPED')
    require(all(empty_lsof('-nP','-iTCP:'+str(port),'-sTCP:LISTEN','-t') for port in (2000,16443,18080,v['sshPort'])),
            'RETAINED_PORT_OCCUPIED')
    info=disk.stat();return original,(info.st_dev,info.st_ino,info.st_size,info.st_mtime_ns),tuple(
        (Path.home()/name/JOURNAL).read_bytes() for name in RETAINED)


def receive(parent,expected):
    archive=sys.stdin.buffer.read(24*1024**2+1)
    require(len(archive)<=24*1024**2 and hashlib.sha256(archive).hexdigest()==expected,'ARCHIVE_PIN_INVALID')
    with tarfile.open(fileobj=io.BytesIO(archive),mode='r:gz') as source:
        members=source.getmembers();names={p.name for p in members}
        require(8<len(members)<40 and len(names)==len(members) and {'manifest.json','worker.py','executor'}<=names,'ARCHIVE_INVENTORY_INVALID')
        require(all(p.isfile() and 0<p.size<=24*1024**2 and not Path(p.name).is_absolute() and '..' not in Path(p.name).parts
                    and (p.name in ('manifest.json','executor','worker.py') or p.name.endswith('.py') and
                         p.name.startswith(('camera-access/src/','camera-access/shared/','tests/'))) for p in members),'ARCHIVE_MEMBER_INVALID')
        pins=json.load(source.extractfile('manifest.json'))
        require(set(pins)==names-{'manifest.json'},'ARCHIVE_MANIFEST_INVALID')
        for name,digest in pins.items():
            contents=source.extractfile(name).read()
            require(hashlib.sha256(contents).hexdigest()==digest,'ARCHIVE_MEMBER_PIN_INVALID')
            path=parent/name;path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
            with path.open('xb') as stream:stream.write(contents)
            path.chmod(0o500 if name=='executor' else 0o400)
    return pins['executor']


def run():
    require(not ROOT.exists() and not ROOT.is_symlink(),'REMOTE_CASE_ALREADY_EXISTS')
    before=snapshot();ROOT.mkdir(mode=0o700)
    atomic('intent.json',dict(onlyEphemeralGateway=True,archiveSha256=sys.argv[4],remotePid=os.getpid()))
    scratch=ROOT.parent.parent/'.tmp'
    scratch.mkdir(mode=0o700,exist_ok=True)
    require(scratch.is_dir() and not scratch.is_symlink() and scratch.stat().st_uid==os.getuid()
            and scratch.stat().st_mode&0o777==0o700,'REMOTE_SCRATCH_UNSAFE')
    result=dict(outcome='NOT_COMPLETE')
    try:
        with tempfile.TemporaryDirectory(prefix='t',dir=scratch) as name:
            parent=Path(name)
            # Existing test PKI helper appends a short random leaf plus assignment.sock.
            require(len(os.fsencode(parent))+len('/carla-viss-mtls-test-4294967295/assignment.sock')<104,'FIXTURE_SOCKET_PATH_TOO_LONG')
            result['executorSha256']=receive(parent,sys.argv[4])
            child=subprocess.Popen([sys.executable,'-I','-B',str(parent/'worker.py')],cwd=parent,
                stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,start_new_session=True)
            try:out,_=child.communicate(timeout=40)
            except subprocess.TimeoutExpired:
                os.killpg(child.pid,signal.SIGTERM)
                try:child.communicate(timeout=3)
                except subprocess.TimeoutExpired:os.killpg(child.pid,signal.SIGKILL);child.communicate(timeout=3)
                raise ValueError('FIXTURE_BUDGET_EXCEEDED') from None
            require(child.returncode==0 and len(out)<8192,'WORKER_OUTPUT_INVALID')
            result.update(json.loads(out))
            require(empty_lsof('-t','+D',str(parent)),'FIXTURE_FILE_HANDLES_REMAIN')
        result['scratchRemoved']=not parent.exists()
    except Exception as error:
        detail=str(error);result.update(outcome='NOT_COMPLETE',bootstrapCode=detail if detail.isupper() and detail.replace('_','').isalnum() and len(detail)<80 else type(error).__name__)
    finally:
        try:
            after=snapshot();result.update(sameVisionVmAndUnit=True,visionNeverStarted=before[0]==after[0],
                diskIdentityAndMetadataUnchanged=before[1]==after[1],retainedJournalsByteEqual=before[2]==after[2])
            if before!=after:result['outcome']='NOT_COMPLETE'
        except Exception:result.update(outcome='NOT_COMPLETE',retainedPreservationVerified=False)
        atomic('result.json',result)
    return result


if __name__=='__main__':
    os.umask(0o077)
    ROOT=Path(sys.argv[2]);RETAINED=tuple(json.loads(sys.argv[3]))
    require(ROOT.parent==Path.home()/'SDV-Qualification/vision-vm-m4'
            and ROOT.name in ('vision-exchange-mtls-01','vision-exchange-mtls-lanes-01') and len(RETAINED)==4
            and all(Path(name).name==name for name in RETAINED),'FIXTURE_SCOPE_INVALID')
    require(platform.machine()=='arm64' and subprocess.check_output(['/usr/sbin/sysctl','-n','hw.model'],text=True).strip()=='Mac16,8','EXACT_M4_REQUIRED')
    if sys.argv[1]=='preflight':
        require(ROOT.parent.is_dir() and not ROOT.exists() and not ROOT.is_symlink(),'REMOTE_CASE_NOT_AVAILABLE');snapshot();value={'ready':True}
    elif sys.argv[1]=='status':
        value=json.loads((ROOT/'result.json').read_bytes()) if (ROOT/'result.json').is_file() else {'outcome':'UNKNOWN_NO_RELAUNCH'}
    elif sys.argv[1]=='verify':
        require(len(sys.argv)==5,'FIXTURE_VERIFY_SCOPE_INVALID');snapshot()
        intent=json.loads((ROOT/'intent.json').read_bytes());pid=intent['remotePid']
        require(type(pid) is int and pid>1,'FIXTURE_OWNER_INVALID')
        owner=subprocess.run(['/bin/ps','-p',str(pid),'-o','pid='],capture_output=True,timeout=5)
        value=dict(exactOwnerExited=owner.returncode==1 and not owner.stdout,retainedVisionStopped=True,
                   archiveMatches=intent['archiveSha256']==sys.argv[4],resultSha256=hashlib.sha256((ROOT/'result.json').read_bytes()).hexdigest())
    else:
        require(sys.argv[1]=='run' and len(sys.argv)==5,'FIXTURE_ACTION_INVALID');value=run()
    print(json.dumps(value,sort_keys=True),flush=True)
