# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""At-most-once M1 capture/media adapter. No product controls or Cloud access."""
import json
from pathlib import Path
import re
import shlex
import subprocess
import time
from uuid import uuid4

import remote_harness as h
from promo_capture_build import APP


def normalize_promotion_text(root):
    for path in root.rglob('*'):
        if path.is_file() and path.suffix in ('.md','.json','.jsonl'):
            text=path.read_text();clean=text.replace('\u2014','-').replace('\u2013','-')
            if clean!=text:
                pending=path.with_name(path.name+'.text-pending')
                with pending.open('x') as stream:stream.write(clean)
                pending.replace(path)


def append_guard_report(report, log, segment, recording=None, duration=None, *, rows=None):
    """Retain every observation with M1 video offsets; warning evidence never gates capture."""
    from promo_capture_campaign import media_parts
    first=(recording or {}).get('firstFrameHostSeconds')
    parts=media_parts(duration,segment) if duration else []
    with report.open('a') as output:
        output.write('\nGuard observations - WARN_ONLY; frame review and retakes are manual.\n\n```jsonl\n')
        def emit(values):
            for original in values:
                row=dict(original,segment=segment,blocking=False)
                host=row.get('hostSeconds')
                elapsed=host-first if isinstance(host,(int,float)) and isinstance(first,(int,float)) else None
                part=next((p for p in parts if elapsed is not None and p['start']<=elapsed<p['end']),None)
                row.update(video_file=part['name']+'.mp4' if part else None,
                           t=round(elapsed-part['start'],6) if part else elapsed)
                output.write(json.dumps(row,sort_keys=True)+'\n')
        if rows is not None:emit(rows)
        else:
            try:
                with log.open() as source:emit(json.loads(line) for line in source if line.strip())
            except (OSError,ValueError):output.write(json.dumps(dict(code='GUARD_EVIDENCE_UNAVAILABLE',blocking=False))+'\n')
        output.write('```\n')


class Recorder:
    def __init__(self, transport, session, records):
        from promo_capture_install import helper_root
        h.require(re.fullmatch('[a-z0-9][a-z0-9-]{0,63}', session), 'PROMO_SESSION_INVALID')
        self.transport, self.records = transport, records
        self.root = '/Users/'+transport['user']+'/SDV-Qualification/promo-capture/'+session
        self.app = helper_root(transport)+'/output/'+APP
        self.started = False
        self.owner = str(uuid4())

    def remote(self, program, timeout=30):
        from promo_capture_install import remote_python
        return h.parse(remote_python(self.transport, 'ROOT='+repr(self.root)+'\nAPP='+repr(self.app)+
                                     '\nOWNER='+repr(self.owner)+'\n'+program, timeout))

    def start(self, screen, duration):
        h.require(type(duration) in (float, int) and 1 <= duration <= 3600, 'PROMO_DURATION_INVALID')
        job = dict(duration=duration, displayId=screen['displayId'], width=screen['width'], height=screen['height'])
        h.atomic(self.records/'record.intent.json', dict(root=self.root, job=job, startedAt=h.utc()))
        self.started = True  # Even response loss requires reconciliation/cleanup of this exact root.
        program = 'JOB='+repr(job)+'''
import json,os,pathlib,subprocess,time
os.umask(0o077);root=pathlib.Path(ROOT)
assert not root.exists(),'CAPTURE_ALREADY_ATTEMPTED_RECONCILE'
names=subprocess.run(['/bin/ps','-axo','comm='],capture_output=True,text=True,check=True).stdout.splitlines()
assert not any(n.startswith(APP+'/Contents/MacOS/') for n in names),'CAPTURE_HELPER_ALREADY_ACTIVE'
root.mkdir(mode=0o700)
fd=os.open(root/'owner.json',os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
os.write(fd,json.dumps(dict(requestId=OWNER,app=APP)).encode());os.fsync(fd);os.close(fd)
fd=os.open(root/'job.json',os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
os.write(fd,json.dumps(JOB).encode());os.fsync(fd);os.close(fd)
subprocess.run(['/usr/bin/codesign','--verify','--strict','--deep',APP],capture_output=True,check=True,timeout=10)
subprocess.run(['/usr/bin/open','-g','-j','-n','-a',APP,'--args','record',str(root/'job.json')],check=True,capture_output=True,timeout=10)
end=time.monotonic()+15
while not (root/'recording.json').exists() and not (root/'failed.json').exists() and time.monotonic()<end:time.sleep(.1)
if (root/'failed.json').exists():print((root/'failed.json').read_text())
elif (root/'recording.json').exists():print((root/'recording.json').read_text())
else:print(json.dumps(dict(code='CAPTURE_START_UNCERTAIN')))
'''
        value = self.remote(program)
        h.require('code' not in value, value.get('code', 'CAPTURE_START_UNCERTAIN'))
        h.atomic(self.records/'recording.json', value)
        return value

    def finish(self, *, stop=False):
        """Poll the existing job. A stop marker never starts/replays recording."""
        program = 'STOP='+repr(stop)+'''
import hashlib,json,os,pathlib,subprocess,time
root=pathlib.Path(ROOT)
assert root.is_dir() and (root/'job.json').is_file(),'CAPTURE_OWNER_UNCONFIRMED'
assert json.loads((root/'owner.json').read_bytes())==dict(requestId=OWNER,app=APP),'CAPTURE_OWNER_CHANGED'
if STOP and not (root/'complete.json').exists() and not (root/'failed.json').exists():
 try:
  fd=os.open(root/'stop.json',os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
  os.write(fd,b'{}');os.fsync(fd);os.close(fd)
 except FileExistsError:pass
end=time.monotonic()+25
def active():
 names=subprocess.run(['/bin/ps','-axo','comm='],capture_output=True,text=True,check=True).stdout.splitlines()
 return any(n.startswith(APP+'/Contents/MacOS/') for n in names)
while active() and time.monotonic()<end:time.sleep(.1)
closed=not active()
if not closed:print(json.dumps(dict(code='CAPTURE_HELPER_EXIT_UNCONFIRMED',helperExited=False)))
elif (root/'failed.json').exists():print(json.dumps(dict(json.loads((root/'failed.json').read_bytes()),helperExited=True)))
elif not (root/'complete.json').exists():print(json.dumps(dict(code='CAPTURE_COMPLETION_UNCONFIRMED',helperExited=True)))
else:
 row=json.loads((root/'complete.json').read_bytes());p=root/'master.mov'
 row.update(helperExited=True,masterBytes=p.stat().st_size)
 # One creation-boundary digest, retained and reused thereafter.
 receipt=root/'master-identity.json'
 if receipt.exists():
  identity=json.loads(receipt.read_bytes());assert identity['bytes']==p.stat().st_size and identity['mtimeNs']==p.stat().st_mtime_ns,'MASTER_IDENTITY_CHANGED'
 else:
  digest=hashlib.sha256()
  with p.open('rb') as stream:
   while chunk:=stream.read(4*1024*1024):digest.update(chunk)
  identity=dict(bytes=p.stat().st_size,mtimeNs=p.stat().st_mtime_ns,sha256=digest.hexdigest())
  fd=os.open(receipt,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
  os.write(fd,json.dumps(identity).encode());os.fsync(fd);os.close(fd)
 row['masterIdentity']=identity;print(json.dumps(row))
'''
        value = self.remote(program, timeout=35)
        h.atomic(self.records/'completion.json', value)
        if value.get('helperExited'):
            self.started = False
        h.require('code' not in value, value.get('code', 'CAPTURE_COMPLETION_UNCONFIRMED'))
        return value

    def guard(self):
        try:
            value = self.remote('''
import json,pathlib,time
root=pathlib.Path(ROOT)
if (root/'pause.json').exists():print((root/'pause.json').read_text())
elif (root/'failed.json').exists():print((root/'failed.json').read_text())
elif (root/'complete.json').exists():print(json.dumps(dict(code='CAPTURE_ENDED_BEFORE_STAGE')))
elif (root/'guard-state.json').exists():
 p=root/'guard-state.json';v=json.loads(p.read_bytes())
 if time.time()-p.stat().st_mtime>10:v['code']='DIALOG_GUARD_HEARTBEAT_STALE'
 print(json.dumps(v))
else:print(json.dumps(dict(code='DIALOG_GUARD_NOT_READY')))
''')
        except (OSError,ValueError,subprocess.SubprocessError):
            value=dict(code='GUARD_OBSERVATION_UNAVAILABLE')
        # Missing trust, a dialog, AX errors, stale/missing evidence and OCR are
        # observations only. Technical recording failures are reconciled by finish.
        value.update(mode='WARN_ONLY',blocking=False)
        try:
            with (self.records/'guard-host-observations.jsonl').open('a') as stream:
                stream.write(json.dumps(value,sort_keys=True)+'\n')
        except OSError:value['hostEvidenceCode']='GUARD_HOST_EVIDENCE_UNAVAILABLE'
        return value

    def export(self, name, duration, stills, *, start=0):
        h.require(re.fullmatch('[A-Za-z0-9_-]{1,80}', name), 'PROMO_EXPORT_NAME_INVALID')
        h.require(0 < duration <= 90 and start >= 0, 'PROMO_EXPORT_RANGE_INVALID')
        request = dict(name=name, start=start, end=start+duration, stills=stills)
        h.atomic(self.records/(name+'-export.intent.json'), request)
        program = 'VALUE='+repr(request)+'''
import json,os,pathlib,subprocess,time
root=pathlib.Path(ROOT);p=root/(VALUE['name']+'-render.json')
assert json.loads((root/'owner.json').read_bytes())==dict(requestId=OWNER,app=APP),'CAPTURE_OWNER_CHANGED'
fd=os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
os.write(fd,json.dumps(VALUE).encode());os.fsync(fd);os.close(fd)
subprocess.run(['/usr/bin/open','-g','-j','-n','-a',APP,'--args','render',str(p)],check=True,capture_output=True,timeout=10)
print(json.dumps(dict(exportStarted=True)))
'''
        self.started = True
        self.remote(program)
        # Poll the same export. No second launch, no alternate encoder on failure.
        began = time.monotonic()
        while time.monotonic()-began < max(120, duration*4):
            value = self.remote('NAME='+repr(name)+'''
import json,pathlib,subprocess
root=pathlib.Path(ROOT);report=root/(NAME+'-media.json')
names=subprocess.run(['/bin/ps','-axo','comm='],capture_output=True,text=True,check=True).stdout.splitlines()
alive=any(n.startswith(APP+'/Contents/MacOS/') for n in names)
if alive:print(json.dumps(dict(state='RUNNING')))
elif report.exists():print(json.dumps(dict(json.loads(report.read_bytes()),helperExited=True)))
elif (root/'failed.json').exists():print(json.dumps(dict(json.loads((root/'failed.json').read_bytes()),helperExited=True)))
else:print(json.dumps(dict(code='EXPORT_COMPLETION_UNCONFIRMED',helperExited=True)))
''')
            if value.get('state') != 'RUNNING':
                self.started = not value.get('helperExited', False)
                h.atomic(self.records/(name+'-media.json'), value)
                h.require('code' not in value and value.get('cfrVerified') is True,
                          value.get('code', 'PROMO_EXPORT_NOT_VERIFIED'))
                return value
            print(json.dumps(dict(stage='media-export', state='IN_PROGRESS', seconds=round(time.monotonic()-began))), flush=True)
            time.sleep(3)
        raise h.Error('MEDIA_EXPORT_UNCERTAIN')

    def pull(self, names, destination, *, existing=False):
        destination = h.unlinked(destination)
        destination.mkdir(parents=True, mode=0o700, exist_ok=existing)
        identities = self.remote('NAMES='+repr(names)+'''
import json,pathlib,hashlib
root=pathlib.Path(ROOT);out={}
for name in NAMES:
 assert pathlib.Path(name).name==name and not name.startswith('.'),'TRANSFER_NAME_INVALID'
 p=root/name;receipt=root/(name+'-transfer-identity.json')
 if receipt.exists():
  v=json.loads(receipt.read_bytes());assert v['bytes']==p.stat().st_size and v['mtimeNs']==p.stat().st_mtime_ns,'TRANSFER_SOURCE_CHANGED'
 else:
  d=hashlib.sha256()
  with p.open('rb') as f:
   while b:=f.read(4*1024*1024):d.update(b)
  v=dict(bytes=p.stat().st_size,mtimeNs=p.stat().st_mtime_ns,sha256=d.hexdigest())
  receipt.write_text(json.dumps(v));receipt.chmod(0o600)
 out[name]=v
print(json.dumps(out))
''', timeout=120)
        shell = shlex.join(h.ssh_args(self.transport)[:-1])
        for name in names:
            h.require(Path(name).name == name and not name.startswith('.'), 'PROMO_TRANSFER_NAME_INVALID')
            h.require(not (destination/name).exists(), 'PROMO_TRANSFER_DESTINATION_EXISTS')
            subprocess.run(['/usr/bin/rsync', '-pt', '-e', shell,
                            self.transport['user']+'@'+self.transport['host']+':'+shlex.quote(self.root+'/'+name),
                            str(destination)+'/' ], check=True, capture_output=True, timeout=180)
            h.require((destination/name).stat().st_size == identities[name]['bytes']
                      and h.digest(destination/name) == identities[name]['sha256'], 'PROMO_TRANSFER_DIGEST_MISMATCH')
        return identities

    def close(self):
        return self.remote('''
import json,os,pathlib,subprocess,time
root=pathlib.Path(ROOT)
def active():
 names=subprocess.run(['/bin/ps','-axo','comm='],capture_output=True,text=True,check=True).stdout.splitlines()
 return any(n.startswith(APP+'/Contents/MacOS/') for n in names)
if active():
 assert (root/'owner.json').is_file() and json.loads((root/'owner.json').read_bytes())==dict(requestId=OWNER,app=APP),'CAPTURE_OWNER_UNCONFIRMED_NO_STOP'
 for name in ['stop.json','cancel-render.json']:
  try:
   fd=os.open(root/name,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
   os.write(fd,b'{}');os.fsync(fd);os.close(fd)
  except FileExistsError:pass
 end=time.monotonic()+25
 while active() and time.monotonic()<end:time.sleep(.1)
print(json.dumps(dict(helperExited=not active())))
''', timeout=35)['helperExited']
