# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Real native Presenter content checks; no window owner, VM or Cloud actions."""
import json
import subprocess
import time
import remote_harness as h

PLATFORM='Demo Presenter — Platform'
HEADER='Demo Presenter — Header'


def inspect(pid):
    script='''tell application "System Events"
set p to first application process whose unix id is PID
set ws to windows of p
set observedItems to {}
repeat with wi from 1 to count ws
set w to item wi of ws
set windowName to name of w
if windowName is in {"Demo Presenter — Header", "Demo Presenter — Platform"} then
set es to entire contents of w
if (count es)>400 then error "PRESENTER_TREE_LIMIT"
repeat with ei from 1 to count es
set e to item ei of es
set roleName to value of attribute "AXRole" of e
if roleName is in {"AXWebArea", "AXStaticText", "AXHeading", "AXButton", "AXRadioButton"} then
set labelText to ""
repeat with attributeName in {"AXTitle", "AXValue", "AXDescription"}
try
set candidateText to value of attribute (attributeName as text) of e
if candidateText is not missing value then
set candidateText to candidateText as text
if (count candidateText)>180 then set candidateText to text 1 thru 180 of candidateText
set labelText to labelText & " " & candidateText
end if
end try
end repeat
set end of observedItems to windowName & "|" & roleName & "|" & labelText
end if
end repeat
end if
end repeat
set AppleScript's text item delimiters to linefeed
return observedItems as text
end tell'''.replace('PID',str(pid))
    result=subprocess.run(['/usr/bin/osascript','-e',script],capture_output=True,text=True,timeout=15)
    h.require(result.returncode==0 and len(result.stdout)<65536,'PRESENTER_NATIVE_AX_READ_FAILED')
    records={HEADER:[],PLATFORM:[]};web={HEADER:0,PLATFORM:0}
    for row in result.stdout.splitlines():
        parts=row.split('|',2)
        if len(parts)!=3 or parts[0] not in records:continue
        if parts[1]=='AXWebArea':web[parts[0]]+=1
        elif parts[2].strip():records[parts[0]].append(parts[2].strip())
    return dict(text=records,webAreas=web)


def contains(view,window,words):
    text='\n'.join(view['text'][window])
    return all(word in text for word in words)


def await_content(pid,words=('Overview','Perception','Assessment'),timeout=18):
    deadline=time.monotonic()+timeout
    while True:
        view=inspect(pid)
        if contains(view,HEADER,('Vision Pilot',)) and contains(view,PLATFORM,words):return view
        h.require(time.monotonic()<deadline,'PRESENTER_VISIBLE_CONTENT_NOT_CONFIRMED');time.sleep(.2)


def press_tab(pid,name):
    h.require(name in ('Overview','Perception','Assessment'),'PRESENTER_TAB_FORBIDDEN')
    script='''tell application "System Events"
set p to first application process whose unix id is PID
set ws to windows of p whose name is "Demo Presenter — Platform"
if (count ws) is not 1 then error "PRESENTER_WINDOW_NOT_UNIQUE"
set es to entire contents of item 1 of ws
set matchingItems to {}
repeat with ei from 1 to count es
set e to item ei of es
set roleName to value of attribute "AXRole" of e
if roleName is in {"AXButton", "AXRadioButton"} then
set labelText to ""
try
set labelText to value of attribute "AXTitle" of e
end try
if labelText is TAB_NAME then set end of matchingItems to contents of e
end if
end repeat
if (count matchingItems) is not 1 then error "PRESENTER_TAB_NOT_UNIQUE"
perform action "AXPress" of item 1 of matchingItems
return "PRESENTER_TAB_DISPATCHED"
end tell'''.replace('PID',str(pid)).replace('TAB_NAME',json.dumps(name))
    result=subprocess.run(['/usr/bin/osascript','-e',script],capture_output=True,text=True,timeout=15)
    h.require(result.returncode==0 and result.stdout.strip()=='PRESENTER_TAB_DISPATCHED','PRESENTER_NATIVE_TAB_INPUT_FAILED')


def prove(workspace,records,label='native-page'):
    pid=workspace.configuration()['placement']['hostPid']
    baseline=await_content(pid,('Overview','Perception','Assessment','Vision controller','Camera source','AVAILABLE'))
    states={}
    for name,words in (('Perception',('AutoSteer','AutoSpeed','AutoDrive')),('Assessment',('Assessment service','Result validity')),('Overview',('Interpreted road path','Lead vehicle'))):
        h.atomic(records/(label+'-'+name.lower()+'-intent.json'),dict(action='presenter-tab',tab=name,attemptOnce=True))
        press_tab(pid,name);states[name]=await_content(pid,words)
    result=dict(outcome='PASS_NATIVE_PRESENTER_VISIBLE_CONTENT_AND_TABS',nativePresenterPid=pid,headerVisible=True,
        platformDocumentVisible=True,tabsVerified=list(states),liveStatusVisible=True,windowOwner='shared-native-presenter')
    h.atomic(records/(label+'-proof.json'),result);return result
