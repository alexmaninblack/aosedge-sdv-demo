# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Closed semantic native Vision display actions; no vehicle/Cloud operations."""
import json
import subprocess
import remote_harness as h


def action(pid,kind):
    choices={'telemetry':('','Telemetry'),'vision':('','Vision'),
             'path':('vision.layer.path',''),'objects':('vision.layer.objects',''),
             'reconnect':('vision.reconnect','')}
    h.require(kind in choices,'VISION_NATIVE_DISPLAY_ACTION_FORBIDDEN')
    identifier,label=choices[kind]
    code='''tell application "System Events"
set p to first application process whose unix id is PID
set ws to windows of p
if (count ws) is not 1 then error "VISION_WINDOW_NOT_UNIQUE"
set w to item 1 of ws
if value of attribute "AXIdentifier" of w is not "driving.vision.window" then error "VISION_WINDOW_ID_INVALID"
set es to entire contents of w
if (count es)>500 then error "VISION_TREE_LIMIT"
set foundItems to {}
repeat with i from 1 to count es
set e to item i of es
set itemId to ""
set itemTitle to ""
set itemRole to ""
try
set itemId to value of attribute "AXIdentifier" of e
end try
try
set itemTitle to value of attribute "AXTitle" of e
end try
if itemTitle is missing value or itemTitle is "" then
try
set itemTitle to value of attribute "AXDescription" of e
end try
end if
try
set itemRole to value of attribute "AXRole" of e
end try
if (IDENTIFIER is not "" and itemId is IDENTIFIER) or (LABEL is not "" and itemTitle is LABEL and itemRole is in {"AXRadioButton", "AXButton"}) then set end of foundItems to contents of e
end repeat
if (count foundItems) is not 1 then error "VISION_DISPLAY_CONTROL_NOT_UNIQUE"
set b to item 1 of foundItems
if not enabled of b then error "VISION_DISPLAY_CONTROL_DISABLED"
perform action "AXPress" of b
try
return "PRESSED|" & ((value of attribute "AXValue" of b) as text)
on error
return "PRESSED|UNKNOWN"
end try
end tell'''.replace('PID',str(pid)).replace('IDENTIFIER',json.dumps(identifier)).replace('LABEL',json.dumps(label))
    result=subprocess.run(['/usr/bin/osascript','-e',code],capture_output=True,text=True,timeout=15)
    if result.returncode or not result.stdout.startswith('PRESSED|'):
        error=h.Error('VISION_NATIVE_DISPLAY_INPUT_FAILED');error.native_diagnostic=dict(exit=result.returncode,diagnostic=result.stderr[:1800]);raise error
    return result.stdout.strip().partition('|')[2]


def prove(pid,root):
    values={}
    try:
        for name,expected in (('telemetry','1'),('vision','1'),('path','0'),('path','1'),('objects','0'),('objects','1')):
            index=len(values);key=str(index)+'-'+name
            h.atomic(root/(key+'-intent.json'),dict(action=name,expectedValue=expected,attemptOnce=True))
            value=action(pid,name);h.require(value==expected,'VISION_NATIVE_DISPLAY_EFFECT_UNCONFIRMED');values[key]=value
    except h.Error as error:
        h.atomic(root/'native-controls-error.json',dict(code=str(error),details=getattr(error,'native_diagnostic',{})));raise
    proof=dict(outcome='PASS_NATIVE_VISION_TELEMETRY_AND_LAYERS',values=values,vehicleControlWritten=False)
    h.atomic(root/'result.json',proof);return proof
