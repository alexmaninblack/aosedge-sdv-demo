#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""SSD-built actual native Vision panel; bounded synthetic M4 UI qualification.

Not a live Source, VM/model check or uninterrupted stability acceptance.
"""
import argparse
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tarfile
import time

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(Path(__file__).parent))
import remote_harness as h

FEED=r'''import json,os,pathlib,sys,time
root=pathlib.Path(sys.argv[1]);p=root/'feed-owners.json'
v=json.loads(p.read_bytes()) if p.exists() else dict(count=0,pid=0,overlap=False)
alive=False
if v['pid']:
 try:os.kill(v['pid'],0);alive=True
 except ProcessLookupError:pass
n=v['count']+1;p.write_text(json.dumps(dict(count=n,pid=os.getpid(),overlap=v['overlap'] or alive)))
packet=json.loads((root/'packet.json').read_bytes());reads=0
for line in sys.stdin:
 assert line=='next\n';reads+=1
 if n<=4 and (n>1 or reads>1):
  print('VISION_FEED_FAILURE WRITE_DEADLINE errno=0',file=sys.stderr,flush=True);raise SystemExit(1)
 value=json.loads(json.dumps(packet));frame=2 if n==1 else 1 if reads==1 else 3
 value['frame'].update(frame=frame,simulationTimeNs=frame*100000000,sensorSimulationTimeNs=frame*100000000)
 print(json.dumps(value,separators=(',',':')),flush=True)
'''

MAIN=r'''
import AppKit
import CryptoKit
import ImageIO
import Darwin
signal(SIGPIPE,SIG_IGN)
let root=URL(fileURLWithPath:CommandLine.arguments[1]),sid="00000000-0000-4000-8000-000000000001"
let bitmap=CGContext(data:nil,width:1280,height:720,bitsPerComponent:8,bytesPerRow:0,space:CGColorSpaceCreateDeviceRGB(),bitmapInfo:CGImageAlphaInfo.noneSkipLast.rawValue)!
bitmap.setFillColor(NSColor.darkGray.cgColor);bitmap.fill(CGRect(x:0,y:0,width:1280,height:720))
let bytes=NSMutableData()
let destination=CGImageDestinationCreateWithData(bytes,"public.jpeg" as CFString,1,nil)!
CGImageDestinationAddImage(destination,bitmap.makeImage()!,nil);precondition(CGImageDestinationFinalize(destination))
let jpeg=bytes as Data,digest=SHA256.hash(data:jpeg).map{String(format:"%02x",$0)}.joined()
let packet:[String:Any]=["schemaVersion":1,"kind":"native-vision-display","sourceId":sid,"state":"AVAILABLE","reason":"CURRENT","captureAgeMs":100,
 "frame":["frame":2,"simulationTimeNs":200000000,"sensorSimulationTimeNs":200000000,"sha256":digest],
 "image":["encoding":"JPEG","width":1280,"height":720,"bytes":jpeg.count,"sha256":digest,"base64":jpeg.base64EncodedString()],
 "visualization":["pathValid":true,"path":[[10,20],[30,40]],"detectionsValid":true,"detections":[]],"serviceVersions":["perception":"0.1.1","assessment":"0.1.1"]]
try! JSONSerialization.data(withJSONObject:packet).write(to:root.appendingPathComponent("packet.json"))
let application=NSApplication.shared;application.setActivationPolicy(.regular)
let window=NSWindow(contentRect:NSRect(x:120,y:120,width:640,height:700),styleMask:[.titled,.closable],backing:.buffered,defer:false)
window.title="Vision recovery qualification — SYNTHETIC";window.setAccessibilityIdentifier("driving.vision.window")
let panel=VisionDisplayPanel(frame:NSRect(x:0,y:0,width:640,height:700),feedCommand:[CommandLine.arguments[2],"-I","-B",root.appendingPathComponent("feed.py").path,root.path],source:sid)
window.contentView=panel;window.makeKeyAndOrderFront(nil);application.activate(ignoringOtherApps:true)
var frames:[UInt64]=[],phases:[String]=[],oldDuringRecovery=false,geometryChanged=false
func rect(_ view:NSView)->[Double] {[Double(view.frame.minX),Double(view.frame.minY),Double(view.frame.width),Double(view.frame.height)]}
let geometry=[rect(panel.camera),rect(panel.tabs),rect(panel.pathButton),rect(panel.objectButton)]
let began=ProcessInfo.processInfo.systemUptime
Timer.scheduledTimer(withTimeInterval:0.05,repeats:true){timer in
 let camera=panel.camera
 let phase:String
 switch camera.feedPhase {
 case .starting:phase="STARTING"
 case .live:phase="LIVE"
 case .reconnecting(let n):phase="RECONNECTING_\(n)"
 case .exhausted:phase="EXHAUSTED"
 case .unavailable:phase="UNAVAILABLE"
 case .stopped:phase="STOPPED"
 }
 if phases.last != phase && phases.count<24 {phases.append(phase)}
 if camera.fresh,let frame=camera.packet?.frame,frames.last != frame,frames.count<12 {frames.append(frame)}
 if phase.hasPrefix("RECONNECTING") && camera.fresh {oldDuringRecovery=true}
 geometryChanged = geometryChanged || geometry != [rect(camera),rect(panel.tabs),rect(panel.pathButton),rect(panel.objectButton)]
 let state:[String:Any]=["phase":phase,"fresh":camera.fresh,"frames":frames,"phases":phases,"geometry":geometry,"geometryChanged":geometryChanged,"oldDuringRecovery":oldDuringRecovery,"reconnectVisible": !panel.reconnectButton.isHidden]
 let data=try! JSONSerialization.data(withJSONObject:state);try! data.write(to:root.appendingPathComponent("fixture-state.json"),options:.atomic)
 if FileManager.default.fileExists(atPath:root.appendingPathComponent("finish.request").path) || ProcessInfo.processInfo.systemUptime-began>35 {
  timer.invalidate();panel.close();window.orderOut(nil)
  DispatchQueue.main.asyncAfter(deadline:.now()+0.5){application.terminate(nil)}
 }
}
application.run()
'''


def worker(context):
    import re
    c=json.loads(context.read_bytes());root=context.parent;out=dict(outcome='NOT_COMPLETE',syntheticOnly=True,vmStarted=False,acceptanceClaimed=False)
    child=None;retained={};began=time.monotonic()
    try:
        h.require(subprocess.check_output(['/usr/sbin/sysctl','-n','hw.model'],text=True).strip()=='Mac16,8','RECOVERY_FIXTURE_M4_REQUIRED')
        desktop=subprocess.check_output(['/usr/sbin/ioreg','-n','Root','-d1'],text=True)
        h.require(not re.search('CGSSessionScreenIsLocked[^\r\n]{0,16}Yes',desktop),'RECOVERY_FIXTURE_SCREEN_LOCKED')
        journal=Path('.run/demo-current/journal.json');native=Path.home()/'SDV-Vision-Camera-Image-Lab-Data'
        j=json.loads((native/journal).read_bytes());v=j['vehicles']['test']
        h.require(v['unitId']=='af6d074a-6ce1-49ba-b613-0476e7b6d1b5' and v['localVmId']=='89273f16-4be0-4b22-b4cb-58d08533c8bc'
            and j['source']['state']==v['runtime']['state']=='STOPPED','RECOVERY_FIXTURE_IDLE_SAME_VM_REQUIRED')
        retained={Path.home()/n:(Path.home()/n/journal).read_bytes() for n in ('SDV-Lab-Data','SDV-Vision-Lab-Data','SDV-Vision-Native-Lab-Data','SDV-Vision-Camera-Lab-Data','SDV-Vision-Camera-Image-Lab-Data')}
        for name,pin in c['files'].items():h.require(h.digest(root/name)==pin,'RECOVERY_FIXTURE_INPUT_CHANGED')
        app=root/'Native Vision Recovery Fixture.app';binary=app/'Contents/MacOS/RecoveryFixture'
        subprocess.run(['/usr/bin/codesign','--verify','--deep','--strict','-R','=identifier "org.aosedge.sdvlab.vision.recovery-fixture" and anchor apple generic and certificate leaf[subject.OU] = "3NF57VKB3V"',str(app)],check=True,capture_output=True,timeout=20)
        py=c['main']['packageRoot']+'/demo-artifacts/aosedge-sdv-demo/host-runtime/python/bin/python3.12'
        child=subprocess.Popen([str(binary),str(root),py],stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        def wait(predicate,seconds):
            end=time.monotonic()+seconds
            while time.monotonic()<end:
                h.require(child.poll() is None,'RECOVERY_FIXTURE_OWNER_EXITED')
                path=root/'fixture-state.json'
                if path.is_file():
                    value=json.loads(path.read_bytes())
                    if predicate(value):return value
                time.sleep(.1)
            raise h.Error('RECOVERY_FIXTURE_EFFECT_UNCONFIRMED')
        exhausted=wait(lambda s:s['phase']=='EXHAUSTED' and s['reconnectVisible'],16)
        owner=json.loads((root/'feed-owners.json').read_bytes());h.require(owner['count']==4 and not owner['overlap'],'RECOVERY_FIXTURE_BUDGET_OR_OVERLAP')
        h.require(not exhausted['fresh'] and not exhausted['oldDuringRecovery'],'RECOVERY_FIXTURE_OLD_IMAGE_ON_LOSS')
        h.atomic(root/'manual-reconnect-intent.json',dict(action='vision.reconnect',attemptOnce=True))
        code='''tell application "System Events"
set p to first application process whose unix id is PID
set ws to windows of p
if (count ws) is not 1 then error "WINDOW_NOT_UNIQUE"
set w to item 1 of ws
if value of attribute "AXIdentifier" of w is not "driving.vision.window" then error "WRONG_WINDOW"
set foundItems to {}
repeat with e in entire contents of w
try
if value of attribute "AXIdentifier" of e is "vision.reconnect" then set end of foundItems to contents of e
end try
end repeat
if (count foundItems) is not 1 then error "RECONNECT_NOT_UNIQUE"
set b to item 1 of foundItems
if not enabled of b then error "RECONNECT_DISABLED"
perform action "AXPress" of b
return "PRESSED"
end tell'''.replace('PID',str(child.pid))
        pressed=subprocess.run(['/usr/bin/osascript','-e',code],capture_output=True,text=True,timeout=8)
        h.require(pressed.returncode==0 and pressed.stdout.strip()=='PRESSED','RECOVERY_FIXTURE_MANUAL_AX_FAILED')
        recovered=wait(lambda s:s['fresh'] and 3 in s['frames'],6)
        owner=json.loads((root/'feed-owners.json').read_bytes())
        h.require(owner['count']==5 and not owner['overlap'] and 1 not in recovered['frames'] and not recovered['oldDuringRecovery']
            and not recovered['geometryChanged'] and not recovered['reconnectVisible'],'RECOVERY_FIXTURE_REPLAY_LAYOUT_OR_RESET')
        from vision_native_controls import prove
        controls=root/'native-controls';controls.mkdir();prove(child.pid,controls)
        out.update(outcome='PASS_NATIVE_RECOVERY_FIXTURE_NOT_LIVE_ACCEPTANCE',exactProductionPanel=True,exhausted=exhausted,recovered=recovered,
            manualSemanticPress=True,helperLaunches=owner['count'],ownerOverlap=False,vehicleControlWritten=False)
    except Exception as error:
        value=str(error);out['code']=value if value.isupper() and len(value)<180 else type(error).__name__
    finally:
        if child is not None:
            (root/'finish.request').touch(exist_ok=True)
            try:child.wait(timeout=4)
            except subprocess.TimeoutExpired:child.terminate();child.wait(timeout=5)
            out['nativeStopped']=child.poll() is not None
        out['journalsUnchanged']=all((p/Path('.run/demo-current/journal.json')).read_bytes()==raw for p,raw in retained.items())
        rows=subprocess.check_output(['/bin/ps','-axo','command='],text=True).splitlines()
        out['ownedFeedAbsent']=not any(str(root/'feed.py') in line and line.lstrip().startswith(c['main']['packageRoot']+'/demo-artifacts/') for line in rows)
        out['seconds']=round(time.monotonic()-began,2);h.atomic(root/'result.json',out)
    return 0 if out['outcome']=='PASS_NATIVE_RECOVERY_FIXTURE_NOT_LIVE_ACCEPTANCE' and out.get('nativeStopped') and out['ownedFeedAbsent'] and out['journalsUnchanged'] else 1


def main():
    p=argparse.ArgumentParser();p.add_argument('--config',type=Path);p.add_argument('--worker',type=Path);a=p.parse_args()
    if a.worker:return worker(a.worker)
    from vision_vm_campaign import configuration
    sys.path.insert(0,str(ROOT/'scripts/distribution'))
    from build_scratch import directory
    from vision_bootstrap import authorized_identity
    import plistlib
    c=configuration(a.config);records=Path(c['records'])/'vision-display-recovery-fixture-01';remote=Path(c['remoteRoot'])/records.name
    h.require(not records.exists(),'RECOVERY_FIXTURE_EXISTS_RECONCILE')
    gateway=ROOT.parent/'vision-camera-gateway';sources=[gateway/'tools/native/DrivingCore.swift',gateway/'tools/native/VisionDisplay.swift']
    hashes={str(f):h.digest(f) for f in sources}
    candidate=json.loads(Path('/Volumes/SDV-Dev/sdv/build/vision-services/host-candidate-15/native-ui-build.json').read_bytes())
    h.require(all(candidate['inputHashes'].get(f)==pin for f,pin in hashes.items()),'RECOVERY_FIXTURE_NOT_PRODUCT_PANEL')
    with directory(ROOT) as scratch:
        app=scratch/'Native Vision Recovery Fixture.app';(app/'Contents/MacOS').mkdir(parents=True)
        (scratch/'main.swift').write_text(MAIN)
        binary=app/'Contents/MacOS/RecoveryFixture'
        policy=scratch/'offline.sb';policy.write_text('(version 1)\n(allow default)\n(deny network*)\n')
        subprocess.run(['/usr/bin/sandbox-exec','-f',str(policy),'/usr/bin/xcrun','swiftc','-O','-target','arm64-apple-macos26.0','-module-cache-path',str(scratch/'cache'),*map(str,sources),str(scratch/'main.swift'),'-o',str(binary),'-framework','AppKit'],check=True,capture_output=True,timeout=90)
        (app/'Contents/Info.plist').write_bytes(plistlib.dumps(dict(CFBundleIdentifier='org.aosedge.sdvlab.vision.recovery-fixture',CFBundleName='Native Vision Recovery Fixture',CFBundleExecutable='RecoveryFixture',CFBundlePackageType='APPL',LSMinimumSystemVersion='26.0')))
        subprocess.run(['/usr/bin/codesign','--sign',authorized_identity(),'--timestamp=none',str(app)],check=True,capture_output=True,timeout=30)
        h.require(all(h.digest(Path(f))==pin for f,pin in hashes.items()),'RECOVERY_FIXTURE_SOURCE_CHANGED')
        records.mkdir(mode=0o700)
        archive=records/'fixture.tar'
        with tarfile.open(archive,'w') as out:out.add(app,arcname=app.name)
    (records/'feed.py').write_text(FEED)
    scripts=[Path(__file__),Path(__file__).with_name('remote_harness.py'),Path(__file__).with_name('vision_native_controls.py')]
    context=dict(main=c['main'],productionInputs=hashes,archiveSha256=h.digest(archive),files={f.name:h.digest(f) for f in [*scripts,records/'feed.py']})
    h.atomic(records/'context.json',context);q=shlex.quote;h.remote(c['transport'],'umask 077\nmkdir '+q(str(remote)),timeout=15)
    options=h.ssh_args(c['transport'])[1:-1];options.remove('-T');i=options.index('-b');options[i:i+2]=['-o','BindAddress='+options[i+1]]
    h.run(['/usr/bin/scp',*options,*map(str,[archive,*scripts,records/'feed.py',records/'context.json']),c['transport']['user']+'@'+c['transport']['host']+':'+str(remote)+'/'],timeout=30)
    py=c['main']['packageRoot']+'/demo-artifacts/aosedge-sdv-demo/host-runtime/python/bin/python3.12'
    code='''from pathlib import Path
import json,hashlib,tarfile,subprocess
p=Path(REMOTE);c=json.loads((p/'context.json').read_bytes());a=p/'fixture.tar'
assert hashlib.sha256(a.read_bytes()).hexdigest()==c['archiveSha256']
with tarfile.open(a) as t:
 for row in t:
  q=Path(row.name);assert not q.is_absolute() and '..' not in q.parts and (row.isdir() or row.isfile()) and not row.issym() and not row.islnk()
 t.extractall(p,filter='data')
r=subprocess.run([PY,'-I','-B',str(p/'vision_display_recovery_fixture.py'),'--worker',str(p/'context.json')],capture_output=True,timeout=45)
assert (p/'result.json').is_file()
print((p/'result.json').read_text())
'''.replace('REMOTE',repr(str(remote))).replace('PY',repr(py))
    result=json.loads(h.remote(c['transport'],shlex.join([py,'-I','-B','-c',code]),timeout=55));h.atomic(records/'result.json',result)
    print(json.dumps(result));return 0 if result['outcome']=='PASS_NATIVE_RECOVERY_FIXTURE_NOT_LIVE_ACCEPTANCE' and result['journalsUnchanged'] and result['ownedFeedAbsent'] else 1


if __name__=='__main__':raise SystemExit(main())
