# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Bounded M4-only AX reader diagnosis; synthetic data, never live acceptance."""
import json
from pathlib import Path
import signal
import subprocess
import sys
import threading
import time

sys.path.insert(0,str(Path(__file__).resolve().parent))
import remote_harness as h
import vision_presenter_page as page


def run(context):
    assert subprocess.check_output(['/usr/sbin/sysctl','-n','hw.model'],text=True).strip()=='Mac16,8'
    c=json.loads(context.read_bytes());root=context.parent
    package=Path(c['main']['packageRoot']);bundle=Path(c['host']['bundle'])
    sys.path.insert(0,str(package/'aosedge-sdv-demo/apps/demo-orchestrator/src'))
    import aosedge_demo_orchestrator
    aosedge_demo_orchestrator.__path__.insert(0,str(bundle/'Contents/Resources/tooling/aosedge-sdv-demo/apps/demo-orchestrator/src/aosedge_demo_orchestrator'))
    from aosedge_demo_orchestrator import presenter,vision_presenter,vision_observation,vision_bootstrap
    native=Path('/Users/alexagizim/SDV-Vision-Camera-Image-Lab-Data')
    journal='.run/demo-current/journal.json'
    retained={p:(p/journal).read_bytes() for p in [native,*[Path.home()/n for n in vision_bootstrap.RETAINED_INSTANCE_NAMES]]}
    config=json.loads((native/'.local/demo-control/workspace/state.json').read_bytes())['workspace']
    command=config['presenterCommand'];assert command[1]=='present'
    original=Path(command[2]);layout=json.loads(original.read_bytes());layout['_foregroundPids']=[];layout['_terminalWindows']=[]
    h.atomic(root/'layout.json',layout)
    reads=0
    def read():
        nonlocal reads
        reads+=1
        v=vision_observation.unavailable();v['reason']='RESULT_STALE'
        v['state']='AVAILABLE' if reads%4<2 else 'UNAVAILABLE'
        return dict(profile='vision',vision=v,controller=dict(state='RUNNING'),source=dict(state='RUNNING'))
    server=presenter.make_server(vision_presenter.assets(root/'assets'),address=('127.0.0.1',18080),reader=read,vision_only=True)
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    child=None;out=dict(syntheticOnly=True,vmStarted=False,acceptanceClaimed=False)
    try:
        child=subprocess.Popen([command[0],'present',str(root/'layout.json')],stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        time.sleep(15)
        page.await_content(child.pid,expected_state=None)
        views=[]
        for _ in range(20):
            start=time.monotonic();view=page.inspect(child.pid)
            views.append(dict(seconds=round(time.monotonic()-start,3),view=view,analysis=page.analysis_state(view)))
        out['reader']=views
        out['readerSha256']=h.digest(Path(page.__file__))
        out['completeStateReads']=sum(v['analysis'] in page.ANALYSIS_STATES for v in views)
        # Same exact owner and page; broaden observation only, not acceptance.
        script='''tell application "System Events"
set p to first application process whose unix id is PID
set ws to windows of p whose name is "Demo Presenter — Platform"
set es to entire contents of item 1 of ws
set observedItems to {}
repeat with e in es
set axLine to ""
repeat with a in {"AXRole", "AXSubrole", "AXTitle", "AXValue", "AXDescription", "AXDOMIdentifier"}
try
set v to value of attribute (a as text) of e
if v is not missing value then set axLine to axLine & (a as text) & ":" & (v as text) & "|"
end try
end repeat
if (count axLine)>600 then set axLine to text 1 thru 600 of axLine
set end of observedItems to axLine
end repeat
set AppleScript's text item delimiters to linefeed
return observedItems as text
end tell'''.replace('PID',str(child.pid))
        v=subprocess.run(['/usr/bin/osascript','-e',script],capture_output=True,text=True,timeout=25)
        out['allRoles']=dict(exit=v.returncode,rows=v.stdout[:32768],error=v.stderr[:1000])
    finally:
        if child is not None:
            child.send_signal(signal.SIGTERM);child.wait(timeout=10);out['nativeStopped']=True
        server.shutdown();thread.join(timeout=5);server.server_close();out['serverStopped']=not thread.is_alive()
        out['allJournalsUnchanged']=all((p/journal).read_bytes()==raw for p,raw in retained.items())
        h.atomic(root/'result.json',out)
    return out


if __name__=='__main__':run(Path(sys.argv[1]))
