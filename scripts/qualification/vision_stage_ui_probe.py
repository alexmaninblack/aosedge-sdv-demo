# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""One-shot original native UI probes inside the stage-observation owner.

The page/controls/matched-display implementations and their deadlines are
unchanged. A failed freshness proof is evidence, never a request to retry it.
"""
import math
import time
import remote_harness as h

OFFSETS=(0,900,1800)

def snapshot(value):
    vision=value.get('vision') or {};state=vision.get('state');age=vision.get('captureAgeMs')
    h.require(state in ('AVAILABLE','UNAVAILABLE','WARMING','INCOMPATIBLE'),'STAGE_UI_STATE_INVALID')
    h.require(age is None or type(age) in (int,float) and math.isfinite(age) and 0<=age<=1000,'STAGE_UI_AGE_INVALID')
    return dict(analysisState=state,captureAgeMs=age)

class Probes:
    def __init__(self,root,page,controls,display,read,clock=time.monotonic):
        self.root=root;self.page=page;self.controls=controls;self.display=display;self.read=read;self.clock=clock;self.results=[]

    def due(self,elapsed):
        return len(self.results)<len(OFFSETS) and elapsed>=OFFSETS[len(self.results)]

    def run(self,elapsed):
        h.require(self.due(elapsed),'STAGE_UI_PROBE_NOT_DUE')
        index=len(self.results);case=self.root/('stage-ui-probe-%02d'%index);case.mkdir(mode=0o700)
        sampled=self.clock();before=snapshot(self.read());sampled_end=self.clock();began=self.clock()
        entry=dict(index=index,scheduledSeconds=OFFSETS[index],startedSeconds=elapsed+began-sampled,
            hostBeginNs=int(began*1e9),before=before,beforeReadBeginNs=int(sampled*1e9),beforeReadEndNs=int(sampled_end*1e9),
            phases=[],outcome='NOT_COMPLETE',nativeFreshConfirmed=False)
        h.atomic(case/'intent.json',dict(index=index,scheduledSeconds=OFFSETS[index],attemptOnce=True,originalProbeOrder=True,
            modelOrControlMutation=False,ageOrDeadlineChanged=False))
        try:
            for name,action in (('presenter',self.page),('native-controls',self.controls),('matched-display',self.display)):
                at=self.clock();phase=dict(name=name,hostBeginNs=int(at*1e9));entry['phases'].append(phase)
                try:
                    result=action(case)
                    if name=='matched-display':
                        entry['nativeFreshConfirmed']=result['nativeWindowIdentityVerified'] is True
                        h.require(entry['nativeFreshConfirmed'],'STAGE_UI_FRESH_NATIVE_IMAGE_NOT_CONFIRMED')
                    phase['outcome']='CONFIRMED'
                except h.Error:
                    phase['outcome']='FINDING';raise
                finally:phase['hostEndNs']=int(self.clock()*1e9)
            entry['outcome']='NATIVE_UI_PROBE_CONFIRMED'
        except h.Error as error:
            code=str(error)
            h.require(code.replace('_','').isalnum() and code.isupper() and len(code)<180,'STAGE_UI_UNBOUNDED_ERROR')
            entry.update(outcome='UI_PROBE_FINDING',code=code)
        finally:
            ended=self.clock();entry.update(hostEndNs=int(ended*1e9),endedSeconds=elapsed+ended-sampled,
                seconds=round(ended-began,3))
            # No additional AX request or image fetch: only the original API
            # observation after the entire original UI sequence.
            entry['afterReadBeginNs']=int(self.clock()*1e9);entry['after']=snapshot(self.read());entry['afterReadEndNs']=int(self.clock()*1e9)
            h.atomic(case/'result.json',entry)
        self.results.append(entry);h.atomic(self.root/'stage-ui-progress.json',dict(
            scheduledSeconds=list(OFFSETS),completed=len(self.results),findings=sum(v['outcome']=='UI_PROBE_FINDING' for v in self.results),last=entry))
        return entry
