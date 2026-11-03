# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Real native Presenter content checks; no window owner, VM or Cloud actions."""
import json
import subprocess
import time
import remote_harness as h

PLATFORM='Demo Presenter — Platform'
HEADER='Demo Presenter — Header'
ANALYSIS_STATES=frozenset(('AVAILABLE','WARMING','UNAVAILABLE','INCOMPATIBLE'))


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
set roleName to ""
try
set roleName to value of attribute "AXRole" of e
end try
if windowName is "Demo Presenter — Platform" and roleName is "AXGroup" then
try
if value of attribute "AXDOMIdentifier" of e is "state" and value of attribute "AXSubrole" of e is "AXApplicationStatus" then
-- The status group is stable; render() replaces its text child every 200 ms.
-- Read its current children in one event, not an old entire-contents reference.
set statusValues to value of attribute "AXValue" of static texts of e
set statusText to ""
if (count statusValues) is 1 then set statusText to item 1 of statusValues as text
set end of observedItems to windowName & "|AXApplicationStatus|" & statusText
end if
end try
end if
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
    if result.returncode!=0 or len(result.stdout)>=65536:
        error=h.Error('PRESENTER_NATIVE_AX_READ_FAILED');error.native_diagnostic=dict(exit=result.returncode,diagnostic=result.stderr[:1800]);raise error
    records={HEADER:[],PLATFORM:[]};web={HEADER:0,PLATFORM:0};statuses=[]
    for row in result.stdout.splitlines():
        parts=row.split('|',2)
        if len(parts)!=3 or parts[0] not in records:continue
        if parts[1]=='AXApplicationStatus' and parts[0]==PLATFORM:statuses.append(parts[2].strip())
        elif parts[1]=='AXWebArea':web[parts[0]]+=1
        elif parts[2].strip():records[parts[0]].append(parts[2].strip())
    return dict(text=records,webAreas=web,analysisCards=statuses)


def contains(view,window,words):
    text='\n'.join(view['text'][window])
    return all(word in text for word in words)


def analysis_state(view):
    cards=view.get('analysisCards',[])
    return cards[0] if len(cards)==1 and cards[0] in ANALYSIS_STATES else None


def await_content(pid,words=('Overview','Perception','Assessment'),timeout=18,expected_state=None,settle_seconds=0):
    began=time.monotonic();deadline=began+timeout
    while True:
        view=inspect(pid)
        state=analysis_state(view)
        state_ok=state in ANALYSIS_STATES if expected_state is None else state==expected_state
        if state_ok and contains(view,HEADER,('Vision Pilot',)) and contains(view,PLATFORM,words) and time.monotonic()-began>=settle_seconds:return view
        if time.monotonic()>=deadline:
            error=h.Error('PRESENTER_VISIBLE_CONTENT_NOT_CONFIRMED');error.native_diagnostic=view;raise error
        time.sleep(.2)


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
set roleName to ""
try
set roleName to value of attribute "AXRole" of e
end try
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
    if result.returncode!=0 or result.stdout.strip()!='PRESENTER_TAB_DISPATCHED':
        error=h.Error('PRESENTER_NATIVE_TAB_INPUT_FAILED');error.native_diagnostic=dict(exit=result.returncode,diagnostic=result.stderr[:1800]);raise error


def prove(workspace,records,label='native-page',expected_state='AVAILABLE'):
    pid=workspace.configuration()['placement']['hostPid']
    states={}
    try:
        # The shared native owner adopts its client generation on its first
        # five-second idle check (HTTP deadline three seconds). Observe the
        # original page through that bounded startup window before dispatching
        # any tab input; never replay a click lost to initial adoption.
        baseline=await_content(pid,('Overview','Perception','Assessment','Vision controller','Camera source','Analysis'),expected_state=expected_state,settle_seconds=10)
        for name,words in (('Perception',('AutoSteer','AutoSpeed','AutoDrive')),('Assessment',('Assessment service','Result validity')),('Overview',('Interpreted road path','Lead vehicle'))):
            h.atomic(records/(label+'-'+name.lower()+'-intent.json'),dict(action='presenter-tab',tab=name,attemptOnce=True))
            press_tab(pid,name);states[name]=await_content(pid,words)
    except h.Error as error:
        h.atomic(records/(label+'-error.json'),dict(code=str(error),details=getattr(error,'native_diagnostic',{})));raise
    result=dict(outcome='PASS_NATIVE_PRESENTER_VISIBLE_CONTENT_AND_TABS',nativePresenterPid=pid,headerVisible=True,
        platformDocumentVisible=True,tabsVerified=list(states),liveStatusVisible=True,observedAnalysisState=analysis_state(baseline),
        requiredAnalysisState=expected_state,windowOwner='shared-native-presenter')
    h.atomic(records/(label+'-proof.json'),result);return result
