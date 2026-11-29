#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Compile one temporary fixed-path profiler launcher in the warm SSD Builder."""
import hashlib
import json
import os
from pathlib import Path
import runpy
import shlex
import subprocess
import sys
import time

ROOT=Path(__file__).resolve().parents[2]
PROJECT='/home/yocto/r61-build/factory42-475dc7c1ef3ac303'

def main():
    output=Path('/Volumes/SDV-Dev/sdv/build/vision-services/stage-profile-launcher-01')
    if output.exists():
        previous=json.loads((output/'result.json').read_bytes())
        assert previous.get('code')=='ModuleNotFoundError' and previous.get('builderStopped') and not (output/'stage-launcher').exists()
    else:output.mkdir(mode=0o700)
    os.environ.update(R61_BUILDER_ROOT='/Volumes/SDV-Dev/sdv/build/factory-builder',R61_BUILDER_VOLUME_UUID='F92AB578-22AA-4DAC-B8DD-7DC0EB831396',R61_BUILDER_SSH_PORT='10024',R61_BUILDER_DNS_PORT='18054')
    sys.path.insert(0,str(ROOT/'scripts/distribution'));from build_scratch import directory
    sys.path.insert(0,str(ROOT/'scripts'))
    b=runpy.run_path(str(ROOT/'scripts/r6-1-builder'),run_name='builder_library')
    result=dict(outcome='NOT_COMPLETE',imageBuilt=False,policyBuilt=False);owned=False;began=time.monotonic()
    def run(args,timeout=120):
        done=subprocess.run(args,capture_output=True,text=True,timeout=timeout)
        assert done.returncode==0,'STAGE_TARGET_COMPILE_COMMAND_FAILED'
        return done.stdout
    try:
        assert b['resolve_running']() is None,'BUILDER_OTHER_OWNER_RUNNING'
        owned=True;b['start'](False);b['wait_ready']()
        source=Path(__file__).with_name('vision_stage_launcher.c');pin=hashlib.sha256(source.read_bytes()).hexdigest()
        code='''import hashlib,json,os,pathlib,shlex,subprocess,tempfile
p=pathlib.Path(PROJECT)
v={s.split('=',1)[0].removeprefix('export '):shlex.split(s)[1].split('=',1)[1] for s in (p/'yocto/build-main/tmp/work/cortexa57-aos-linux/aos-servicemanager/git/temp/run.do_compile').read_text().splitlines() if s.startswith(('export PATH=','export CC='))}
with tempfile.TemporaryDirectory(prefix='vision-stage-',dir=p/'.tmp') as d:
 d=pathlib.Path(d);s=d/'launcher.c';s.write_bytes(bytes.fromhex(SOURCE))
 assert hashlib.sha256(s.read_bytes()).hexdigest()==PIN
 o=d/'stage-launcher'
 r=subprocess.run([*shlex.split(v['CC']),'-Wall','-Wextra','-Werror',str(s),'-o',str(o)],env=dict(os.environ,PATH=v['PATH']),capture_output=True,timeout=45)
 assert r.returncode==0,'COMPILE_FAILED'
 out=p/'vision-stage-profile-launcher-01';assert not out.exists();out.mkdir(mode=0o700)
 (out/o.name).write_bytes(o.read_bytes())
 print(json.dumps(dict(outcome='PASS_TARGETED_PROFILE_LAUNCHER',bytes=o.stat().st_size,sha256=hashlib.sha256(o.read_bytes()).hexdigest())))
'''.replace('PROJECT',repr(PROJECT)).replace('SOURCE',repr(source.read_bytes().hex())).replace('PIN',repr(pin))
        result.update(json.loads(run(b['ssh_base']()+['python3 -B -c '+shlex.quote(code)])))
        with directory(ROOT) as scratch:
            target=scratch/'stage-launcher'
            run(b['scp_base']()+['yocto@127.0.0.1:'+PROJECT+'/vision-stage-profile-launcher-01/stage-launcher',str(target)],30)
            assert hashlib.sha256(target.read_bytes()).hexdigest()==result['sha256']
            (output/'stage-launcher').write_bytes(target.read_bytes())
        result['sourceSha256']=pin
    except Exception as error:result['code']=str(error) if str(error).isupper() else type(error).__name__
    finally:
        if owned:b['stop']();result['builderStopped']=b['resolve_running']() is None
        result['seconds']=round(time.monotonic()-began,2)
        (output/'result.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result),flush=True)
    return 0 if result['outcome'].startswith('PASS_') and result.get('builderStopped') else 1

if __name__=='__main__':raise SystemExit(main())
