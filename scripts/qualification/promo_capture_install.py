#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""One M1-only helper install/permission scenario; no demo or Cloud operations."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shlex
import subprocess
import time
from uuid import uuid4

import journey as j
import remote_harness as h
from promo_capture_build import APP, BUNDLE, EXECUTABLE
from promo_capture_campaign import CANDIDATE

HERE = Path(__file__).resolve().parent
M1_SIGNER = '72C154EAA01FB315A549A0CBE14123DC1B7945B6'
PYTHON = '/opt/homebrew/bin/python3.12'


def remote_python(transport, program, timeout=30):
    return h.remote(transport, shlex.quote(PYTHON) + " -I -B - <<'PROMO_CAPTURE'\n" + program +
                    '\nPROMO_CAPTURE\n', timeout=timeout)


def preflight(transport, config):
    h.require(config['manifestSha256'] == CANDIDATE['manifestSha256'], 'PROMO_CANDIDATE_CHANGED')
    request = dict(config=config, kind='observe', args={}, phase='observe', requestId=str(uuid4()), expectedRun=None)
    program = j.WORKER.read_text() + '\nREQUEST=' + repr(request) + '''
answer=None;stage='candidate'
try:
 with contextlib.redirect_stdout(io.StringIO()),contextlib.redirect_stderr(io.StringIO()):
  w=Worker(REQUEST)
  with w.imports():
   require(subprocess.check_output(['/usr/bin/uname','-m'],text=True).strip()=='arm64','M1_ARM64_REQUIRED')
   require(Path('/dev/console').stat().st_uid==os.getuid(),'TARGET_CONSOLE_CHANGED')
   stage='internal-storage'
   import plistlib
   volume=Path('/System/Volumes/Data')
   require(Path.home().stat().st_dev==volume.stat().st_dev,'M1_INTERNAL_STORAGE_REQUIRED')
   disk=plistlib.loads(subprocess.check_output(['/usr/sbin/diskutil','info','-plist',str(volume)],timeout=10))
   require(disk.get('Internal') is True,'M1_INTERNAL_STORAGE_REQUIRED')
   stage='desktop'
   from aosedge_demo_orchestrator.host_runtime import selected
   screen=json.loads(subprocess.check_output([str(selected(w.state).entry('presenter')),'screen'],text=True,timeout=5))
   require(screen['desktopState']=='UNLOCKED','TARGET_DESKTOP_NOT_UNLOCKED')
   stage='owners';owners=wait_for_exit(timeout=1)
   engine=docker_info()
   require(engine is not None and engine['runningContainers']==0,'M1_DEMO_CONTAINERS_PRESENT')
   free=shutil.disk_usage(Path.home()).free
   require(free>=4*2**30,'CAPTURE_DISK_RESERVE_UNAVAILABLE')
   answer=dict(candidate=w.pin,screen=screen,freeBytes=free,internalStorage=True,**owners,cloudCalls=0,
    dockerEngineId=engine['engineId'],runningContainers=engine['runningContainers'])
except Exception as e:answer=dict(code=fixed_code(str(e)) or 'PROMO_PREFLIGHT_UNAVAILABLE',stage=stage,errorClass=type(e).__name__)
print(json.dumps(answer))
'''
    # Worker already imports shutil in the normal qualification runtime.
    program = 'import shutil\n' + program
    value = h.parse(remote_python(transport, program, timeout=25))
    h.require('code' not in value, value.get('code', 'PROMO_PREFLIGHT_UNAVAILABLE'))
    return value


def helper_root(transport):
    source = h.digest(HERE/'native/PromoCapture.swift')[:16]
    return '/Users/' + transport['user'] + '/SDV-Qualification/promo-capture/helper-' + source


def transfer(transport, source, target):
    shell = shlex.join(h.ssh_args(transport)[:-1])
    subprocess.run(['/usr/bin/rsync', '-pt', '-e', shell, str(source),
                    transport['user'] + '@' + transport['host'] + ':' + shlex.quote(target)],
                   check=True, capture_output=True, timeout=30)


def install(transport, root, records, *, prepare_signing=False):
    inputs = [HERE/'promo_capture_build.py', HERE/'native/PromoCapture.swift',
              HERE.parent/'distribution/build_scratch.py']
    targets = [root+'/scripts/qualification/promo_capture_build.py',
               root+'/scripts/qualification/native/PromoCapture.swift',
               root+'/scripts/distribution/build_scratch.py']
    pins = {target: h.digest(source) for source, target in zip(inputs, targets)}
    program = 'ROOT='+repr(root)+'\n'+'''
import os,pathlib,subprocess
os.umask(0o077);p=pathlib.Path(ROOT)
assert not p.exists(),'HELPER_INSTALL_ALREADY_ATTEMPTED_RECONCILE'
p.mkdir(parents=True,mode=0o700)
for name in ['scripts/qualification/native','scripts/distribution']:(p/name).mkdir(parents=True,mode=0o700)
print('PREPARED')
'''
    h.atomic(records/'helper-install.intent.json', dict(root=root, sourcePins=pins, signer=M1_SIGNER,
                                                       bundleId=BUNDLE, attemptStartedAt=h.utc()))
    remote_python(transport, program)
    for source, target in zip(inputs, targets):
        transfer(transport, source, target)
    program = 'PINS='+repr(pins)+'\nROOT='+repr(root)+'\nSIGNER='+repr(M1_SIGNER)+'\nPREPARE_SIGNING='+repr(prepare_signing)+'''
import hashlib,json,pathlib,subprocess
for name,pin in PINS.items():assert hashlib.sha256(pathlib.Path(name).read_bytes()).hexdigest()==pin,'CAPTURE_TRANSFER_CHANGED'
signers=subprocess.run(['/usr/bin/security','find-identity','-v','-p','codesigning'],capture_output=True,text=True,check=True).stdout
assert SIGNER in signers,'AUTHORIZED_M1_CAPTURE_SIGNER_UNAVAILABLE'
child=subprocess.run(['/opt/homebrew/bin/python3.12','-B',ROOT+'/scripts/qualification/promo_capture_build.py',
 '--workspace',ROOT,'--output',ROOT+'/output'],capture_output=True,text=True,timeout=180)
if child.returncode:
 # Compiler diagnostics contain only helper source. Retain privately for diagnosis.
 (pathlib.Path(ROOT)/'compile.log').write_text(child.stdout+child.stderr)
 print(json.dumps(dict(code='M1_HELPER_COMPILE_FAILED',signingAttempted=False)))
else:
 p=pathlib.Path(ROOT)/'output';app=p/'AosEdge Promo Capture.app'
 before=json.loads((p/'build-receipt.json').read_bytes())
 if PREPARE_SIGNING:print(json.dumps(before))
 else:
  fd=__import__('os').open(p/'sign.intent.json',__import__('os').O_WRONLY|__import__('os').O_CREAT|__import__('os').O_EXCL,0o600)
  __import__('os').write(fd,json.dumps(dict(identity=SIGNER,source=before['sourceSha256'])).encode());__import__('os').close(fd)
  signed=subprocess.run(['/usr/bin/codesign','--force','--sign',SIGNER,str(app)],capture_output=True,text=True,timeout=30)
  if signed.returncode:
   (p/'sign.log').write_text(signed.stderr)
   print(json.dumps(dict(code='M1_HELPER_SIGNATURE_UNCONFIRMED',compiled=True,signingAttempted=True)))
  else:
   subprocess.run(['/usr/bin/codesign','--verify','--strict','--deep',str(app)],capture_output=True,check=True,timeout=10)
   before.update(status='SIGNED_NOT_CAPTURE_QUALIFIED',signatureIdentity=SIGNER,
    executableSha256=hashlib.sha256((app/'Contents/MacOS/PromoCapture').read_bytes()).hexdigest())
   (p/'build-receipt.json').write_text(json.dumps(before,indent=2)+'\\n')
   print(json.dumps(before))
'''
    receipt = h.parse(remote_python(transport, program, timeout=200))
    h.atomic(records/'helper-build.json', receipt)
    h.require('code' not in receipt, receipt.get('code', 'CAPTURE_BUILD_UNCONFIRMED'))
    h.require(receipt['status'] == ('COMPILED_NOT_SIGNED' if prepare_signing else 'SIGNED_NOT_CAPTURE_QUALIFIED')
              and receipt['sourceSha256'] == h.digest(HERE/'native/PromoCapture.swift')
              and receipt['signatureIdentity'] == (None if prepare_signing else M1_SIGNER), 'CAPTURE_BUILD_RECEIPT_INVALID')
    return receipt


def reconcile_signature(transport, root, records):
    """Inspect the retained bytes; never call codesign --sign again over SSH."""
    program = 'ROOT='+repr(root)+'\nSIGNER='+repr(M1_SIGNER)+'\nSOURCE='+repr(h.digest(HERE/'native/PromoCapture.swift'))+'''
import hashlib,json,os,pathlib,shlex,subprocess
p=pathlib.Path(ROOT)/'output';app=p/'AosEdge Promo Capture.app'
receipt=json.loads((p/'build-receipt.json').read_bytes())
assert receipt['sourceSha256']==SOURCE,'CAPTURE_SOURCE_CHANGED'
binary=app/'Contents/MacOS/PromoCapture'
requirement='anchor apple generic and certificate leaf = H"'+SIGNER+'" and identifier "org.aosedge.sdv.qualification.promo-capture"'
verified=subprocess.run(['/usr/bin/codesign','--verify','--strict','--deep','-R='+requirement,str(app)],capture_output=True,timeout=10)
if verified.returncode==0:
 receipt.update(status='SIGNED_NOT_CAPTURE_QUALIFIED',signatureIdentity=SIGNER,
  executableSha256=hashlib.sha256(binary.read_bytes()).hexdigest())
 (p/'build-receipt.json').write_text(json.dumps(receipt,indent=2)+'\\n')
 print(json.dumps(receipt))
else:
 # Exact operator command, on the retained compiled candidate; no password input,
 # keychain alteration, private-key export or programmatic retry.
 assert hashlib.sha256(binary.read_bytes()).hexdigest()==receipt['executableSha256'],'UNCONFIRMED_SIGNATURE_CHANGED_BYTES'
 command=p/'Sign AosEdge Promo Capture.command'
 expected=receipt['executableSha256']
 python="import hashlib,pathlib; assert hashlib.sha256(pathlib.Path("+repr(str(binary))+").read_bytes()).hexdigest()=="+repr(expected)+",'CAPTURE_BINARY_CHANGED'"
 lines=['#!/bin/sh','set -eu',
  '/opt/homebrew/bin/python3.12 -I -B -c '+shlex.quote(python),
  '/usr/bin/codesign --force --sign '+shlex.quote(SIGNER)+' '+shlex.quote(str(app)),
  '/usr/bin/codesign --verify --deep --strict '+shlex.quote('-R='+requirement)+' '+shlex.quote(str(app))]
 content='\\n'.join(lines)+'\\n'
 if command.exists():assert command.read_text()==content,'OPERATOR_SIGNING_COMMAND_CHANGED'
 else:
  fd=os.open(command,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o700)
  os.write(fd,content.encode());os.fsync(fd);os.close(fd)
 print(json.dumps(dict(code='M1_CAPTURE_SIGNING_REQUIRES_OPERATOR',operatorCommand=str(command),
  app=str(app),sourceSha256=SOURCE,signatureVerified=False,signingReplayed=False)))
'''
    value = h.parse(remote_python(transport, program))
    h.atomic(records/'signature-reconciliation.json', value)
    return value


def permission_probe(transport, root, session):
    app = root + '/output/' + APP
    probe = '/Users/' + transport['user'] + '/SDV-Qualification/promo-capture/' + session + '-permission'
    program = 'APP='+repr(app)+'\nROOT='+repr(probe)+'''
import json,os,pathlib,subprocess,time
os.umask(0o077);root=pathlib.Path(ROOT)
assert not root.exists(),'PERMISSION_PROBE_ALREADY_ATTEMPTED'
root.mkdir(mode=0o700);status=root/'probe.json'
subprocess.run(['/usr/bin/codesign','--verify','--deep','--strict',APP],check=True,capture_output=True,timeout=10)
subprocess.run(['/usr/bin/open','-g','-j','-n','-a',APP,'--args','probe',str(status)],check=True,capture_output=True,timeout=10)
end=time.monotonic()+15
while not status.exists() and time.monotonic()<end:time.sleep(.1)
assert status.exists(),'CAPTURE_PERMISSION_PROBE_UNCERTAIN'
value=json.loads(status.read_bytes())
def alive():
 names=subprocess.run(['/bin/ps','-axo','comm='],capture_output=True,text=True,check=True).stdout.splitlines()
 return any(name.startswith(APP+'/Contents/MacOS/') for name in names)
while alive() and time.monotonic()<end:time.sleep(.1)
assert not alive(),'CAPTURE_PERMISSION_HELPER_EXIT_UNCONFIRMED'
value['helperExited']=True
print(json.dumps(value))
'''
    return h.parse(remote_python(transport, program, timeout=30))


def execute(transport, config, records, session, *, reconcile=False, prepare_signing=False):
    began = time.monotonic()
    root = helper_root(transport)
    stages = []; outcome = 'BLOCKED'; code = 'PROMO_INSTALL_UNCONFIRMED'; probe = None
    def stage(name, action):
        start = time.monotonic()
        h.atomic(records/(name+'.intent.json'), dict(startedAt=h.utc(), stage=name))
        print(json.dumps(dict(stage=name, state='STARTED')), flush=True)
        try:
            result = action()
        except BaseException:
            row = dict(stage=name, outcome='NOT_COMPLETE', seconds=round(time.monotonic()-start, 3))
            h.atomic(records/(name+'.result.json'), row); stages.append(row)
            raise
        row = dict(stage=name, outcome='PASS', seconds=round(time.monotonic()-start, 3), facts=result)
        h.atomic(records/(name+'.result.json'), row); stages.append(row)
        print(json.dumps(dict(stage=name, outcome='PASS')), flush=True)
        return result
    try:
        h.require(not (reconcile and prepare_signing),'PROMO_INSTALL_MODE_CONFLICT')
        stage('m1-preflight', lambda: preflight(transport, config))
        if reconcile:
            signature = stage('signature-reconciliation', lambda: reconcile_signature(transport, root, records))
            h.require(signature.get('signatureVerified') is not False,
                      signature.get('code', 'CAPTURE_SIGNATURE_UNCONFIRMED'))
        elif prepare_signing:
            stage('helper-build-install', lambda: install(transport, root, records, prepare_signing=True))
            signature = stage('signature-reconciliation', lambda: reconcile_signature(transport, root, records))
            h.require(False, signature.get('code','M1_CAPTURE_SIGNING_REQUIRES_OPERATOR'))
        else:
            stage('helper-build-install', lambda: install(transport, root, records))
        probe = stage('permission-probe', lambda: permission_probe(transport, root, session))
        h.require(probe.get('helperExited') is True, 'CAPTURE_HELPER_EXIT_UNCONFIRMED')
        h.require(probe.get('screenRecordingPermitted') is True, 'SCREEN_RECORDING_PERMISSION_REQUIRED')
        h.require(probe.get('dialogGuardReady') is True, probe.get('dialogGuardCode','DIALOG_GUARD_UNAVAILABLE'))
        outcome, code = 'PASS', 'CAPTURE_HELPER_INSTALLED_PERMISSION_READY'
    except (OSError, ValueError, subprocess.SubprocessError, KeyboardInterrupt) as error:
        value = str(error)
        import re
        code = value if re.fullmatch('[A-Z][A-Z0-9_]{1,100}', value) else 'CAPTURE_INSTALL_UNCERTAIN'
    finally:
        # No demo owner was started. Probe is bounded and exits itself; do not kill an unknown owner.
        # Even a signing refusal must independently establish zero helper owners.
        app = root+'/output/'+APP
        try:
            closure = h.parse(remote_python(transport, 'APP='+repr(app)+'''
import json,subprocess
names=subprocess.run(['/bin/ps','-axo','comm='],capture_output=True,text=True,check=True).stdout.splitlines()
commands=subprocess.run(['/bin/ps','-axo','command='],capture_output=True,text=True,check=True).stdout.splitlines()
root=APP.rsplit('/output/',1)[0]
print(json.dumps(dict(helperExited=not any(name.startswith(APP+'/Contents/MacOS/') for name in names),
 buildProcessesExited=not any(root+'/.tmp/' in command or root+'/scripts/qualification/promo_capture_build.py' in command for command in commands))))
'''))
        except (OSError, ValueError, subprocess.SubprocessError):
            closure = dict(helperExited=False, buildProcessesExited=False)
            outcome, code = 'FAIL', 'CAPTURE_INSTALL_CLEANUP_UNCONFIRMED'
        closed = closure['helperExited'] and closure['buildProcessesExited']
        h.atomic(records/'closed-helper.json', closure)
        report = dict(outcome=outcome, code=code, candidate=CANDIDATE, stages=stages,
                      app=root+'/output/'+APP, permission=probe, cleanupConfirmed=closed,
                      captureTest='NOT_RUN', recordingSession='NOT_RUN', cloudCalls=0,
                      demoStarted=False, seconds=round(time.monotonic()-began, 3))
        h.atomic(records/'install-report.json', report)
        print(json.dumps(report), flush=True)
    return 0 if outcome == 'PASS' else 2


def main():
    os.umask(0o077)
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--config', type=Path, required=True)
    p.add_argument('--journey', type=Path, required=True)
    p.add_argument('--records', type=Path, required=True)
    p.add_argument('--session', required=True)
    p.add_argument('--reconcile-signature', action='store_true', help='Verify operator signature; never sign or rebuild')
    p.add_argument('--prepare-signing', action='store_true', help='Compile on M1 and prepare operator command; never sign or launch')
    args = p.parse_args()
    import re
    h.require(re.fullmatch('[a-z0-9][a-z0-9-]{0,63}', args.session), 'PROMO_SESSION_INVALID')
    transport, _ = h.configuration(args.config)
    config = j.configuration(args.journey, transport['user'])
    h.require(not args.records.exists(), 'NEW_PROMO_INSTALL_RECORDS_REQUIRED')
    pin = hashlib.sha256((HERE/'native/PromoCapture.swift').read_bytes()).hexdigest()
    with h.Journal(args.records, pin):
        return execute(transport, config, args.records, args.session, reconcile=args.reconcile_signature,
                       prepare_signing=args.prepare_signing)


if __name__ == '__main__':
    raise SystemExit(main())
