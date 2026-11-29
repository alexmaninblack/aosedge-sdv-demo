# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Bounded scene-geometry ablation; no assets, physics settings or clocks edited.

Environment-object disabling also removes collision: these are diagnostic
scenes, never a qualified product profile. A normal owned source restart is
mandatory after this campaign because CARLA exposes no enabled-state getter.
"""
from collections import Counter
import json
import math
from pathlib import Path
import os
import re
import time

from vision_camera import require
from vision_render import GEOMETRY_FAST, RenderProbe

BUILDINGS=('Buildings',)
BACKGROUND=('Buildings','Walls','Fences','Poles','Vegetation','Static','Other')
PROTECTED=('Roads','RoadLines','Sidewalks','TrafficSigns','TrafficLight','Car',
           'Truck','Bus','Pedestrians','Rider','Motorcycle','Bicycle','Ground',
           'Terrain','Bridge','RailTrack','GuardRail','Water','Sky')


def label(value):return str(value).rsplit('.',1)[-1]


def select_ids(objects,groups):
    require(set(groups)<=set(BACKGROUND),'SCENE_GROUP_DENIED')
    def owner(o):
        match=re.fullmatch(r'(.*)_(?:SM|SKM)_\d+|(.*)_Inst_\d+_\d+',getattr(o,'name',''))
        return next((v for v in match.groups() if v is not None),None) if match else None
    owners={}
    for o in objects:
        key=owner(o)
        if key is not None:owners.setdefault(key,set()).add(label(o.type))
    whole={}
    for o in objects:
        key=owner(o)
        if (key is not None and owners[key]<=set(groups)
                and re.fullmatch(r'.*_(?:SM|SKM)_\d+',getattr(o,'name',''))):
            whole.setdefault(key,int(o.id))
    ids=[];actors=set()
    for o in objects:
        if label(o.type) not in groups:continue
        key=owner(o)
        if key is None:continue  # Unknown object kind cannot be safely disabled.
        if key in whole:
            if key not in actors:ids.append(whole[key]);actors.add(key)
            continue
        instance=bool(re.fullmatch(r'.*_Inst_\d+_\d+',o.name))
        if not instance:
            # CARLA's SMComp branch hides the complete owning actor, not just
            # one mesh. Never hide an owner containing a protected/other label.
            if not owners[key]<=set(groups) or key in actors:continue
            actors.add(key)
        ids.append(int(o.id))
    require(len(ids)<=75000 and len(ids)==len(set(ids)),'SCENE_SELECTION_LIMIT')
    return sorted(ids)


def batches(ids):
    require(len(ids)<=75000 and len(ids)==len(set(ids)),'SCENE_SELECTION_LIMIT')
    return [ids[i:i+256] for i in range(0,len(ids),256)]


def definitions(profile):
    def phase(name,groups=(),seconds=30):
        return name,True,True,True,dict(width=1280,height=720,postprocess=True,
            rayTracing=True,render=dict(GEOMETRY_FAST),sceneGroups=list(groups),seconds=seconds)
    if profile=='render-scene-static':
        return [phase('S0-full-scene'),phase('S1-without-buildings',BUILDINGS),
                phase('S2-without-background',BACKGROUND),phase('S3-reenabled-scene')]
    if profile=='render-scene-motion':
        return [phase('D0-full-scene',seconds=60),
                phase('D1-without-background',BACKGROUND,seconds=90)]
    require(profile=='render-scene-restored-static','SCENE_PROFILE_DENIED')
    return [phase('F0-fresh-process-baseline',seconds=35)]


class SceneProbe(RenderProbe):
    def __init__(self,*args,restore_counts=None,previous_pid=None,**kwargs):
        super().__init__(*args,**kwargs)
        self.restore_counts=restore_counts;self.previous_pid=previous_pid
        self.scene_events=[];self.disabled=[];self.catalog=[];self.counts={}
        self.layer=None;self.scene_reenabled=False
        self.scene_uncertain=False;self.batch_sequence=0

    def save_scene(self):
        (self.output/'scene-settings.json').write_text(json.dumps(dict(
            baselineCounts=self.counts,protectedLabels=PROTECTED,
            phases=self.scene_events,layerCheck=self.layer,carlaPid=self.carla_pid,
            inProcessReenabled=self.scene_reenabled,
            exactOriginalEnabledFlagsReadable=False,
            uncertainObjectRequest=self.scene_uncertain,
            finalOwnedSourceRestartRequired=True,
            collisionChangedOnlyForDiagnosticObjects=True,
            assetsChanged=False,productConfigurationChanged=False),indent=2)+'\n')

    def inventory(self):
        objects=list(self.world.get_environment_objects(self.carla.CityObjectLabel.Any))
        require(0<len(objects)<=100000,'SCENE_INVENTORY_LIMIT')
        return objects,dict(Counter(label(o.type) for o in objects))

    def check_layers(self):
        """One unload and one restore; RPC return is not effect evidence."""
        count=self.counts.get('Buildings',0)
        self.layer=dict(group='Buildings',baselineCount=count,unloadIntent=True,
                        effect='NOT_OBSERVED',loadIntent=False)
        self.save_scene()
        self.world.unload_map_layer(self.carla.MapLayer.Buildings)
        deadline=time.monotonic()+5
        while True:
            _,counts=self.inventory();after=counts.get('Buildings',0)
            if after<count or time.monotonic()>=deadline:break
            time.sleep(.3)
        self.layer.update(afterUnloadCount=after,
            effect='INVENTORY_CHANGED' if after<count else 'NO_INVENTORY_CHANGE')
        self.layer['loadIntent']=True;self.save_scene()
        self.world.load_map_layer(self.carla.MapLayer.Buildings)
        deadline=time.monotonic()+8
        while True:
            objects,counts=self.inventory()
            if counts.get('Buildings',0)==count:break
            require(time.monotonic()<deadline,'SCENE_LAYER_RESTORE_UNCONFIRMED')
            time.sleep(.3)
        self.layer.update(afterRestoreCount=counts.get('Buildings',0),countRestored=True)
        # Loading a genuine sublevel can recreate the object registry.
        self.catalog=objects
        self.save_scene()
        print(json.dumps(dict(stage='scene-layer-check',state='COMPLETE',
                              facts=self.layer)),flush=True)

    def rays(self):
        transform=self.ego.get_transform();rows=[]
        start=transform.transform(self.carla.Location(x=2,y=0,z=1.4))
        for yaw in (-23,-12,0,12,23):
            for pitch in (0,8):
                angle=math.radians(yaw)
                end=transform.transform(self.carla.Location(x=250*math.cos(angle),
                    y=250*math.sin(angle),z=1.4+250*math.tan(math.radians(pitch))))
                hits=list(self.world.cast_ray(start,end))
                require(len(hits)<1000,'SCENE_RAY_LIMIT')
                rows.append(dict(yaw=yaw,pitch=pitch,labels=dict(Counter(label(h.label) for h in hits))))
        return rows

    def apply_enabled(self,ids,enabled):
        parts=batches(ids)
        for number,chunk in enumerate(parts,1):
            self.batch_sequence+=1
            row=dict(sequence=self.batch_sequence,ids=chunk,enabled=enabled,
                     state='INTENT',at=time.time())
            with (self.output/'scene-batches.jsonl').open('a') as stream:
                stream.write(json.dumps(row)+'\n');stream.flush();os.fsync(stream.fileno())
            self.scene_uncertain=True
            self.world.enable_environment_objects(chunk,enabled)
            self.scene_uncertain=False
            with (self.output/'scene-batches.jsonl').open('a') as stream:
                stream.write(json.dumps(dict(sequence=self.batch_sequence,state='RETURNED',at=time.time()))+'\n')
            if number%16==0 or number==len(parts):
                print(json.dumps(dict(stage='scene-objects-enable' if enabled else 'scene-objects-disable',
                    state='IN_PROGRESS' if number<len(parts) else 'COMPLETE',
                    batchesCompleted=number,batchesTotal=len(parts),objectsRequested=len(ids))),flush=True)

    def reenable(self):
        if self.scene_uncertain:return  # Normal owner shutdown resets unknown outcomes.
        if self.disabled:
            ids=list(self.disabled)
            self.scene_events.append(dict(stage='reenable-intent',ids=ids));self.save_scene()
            self.apply_enabled(ids,True);self.disabled=[]
        self.scene_reenabled=True

    def phase_run(self,definition,psutil):
        name,_,_,_,config=definition
        ids=select_ids(self.catalog,config['sceneGroups'])
        selected=set(ids)
        # Persist exact intent before the single synchronous request. Unknown
        # outcomes are reconciled by source shutdown/restart, not request replay.
        row=dict(phase=name,groups=config['sceneGroups'],disableIds=ids,
                 affectedCounts=dict(Counter(label(o.type) for o in self.catalog if int(o.id) in selected)),
                 mechanisms=dict(actorWide=sum(bool(re.fullmatch(r'.*_(?:SM|SKM)_\d+',o.name)) for o in self.catalog if int(o.id) in selected),
                                 instanceZeroScale=sum(bool(re.fullmatch(r'.*_Inst_\d+_\d+',o.name)) for o in self.catalog if int(o.id) in selected)),
                 worldFrameBefore=self.world.get_snapshot().frame)
        self.scene_events.append(row);self.save_scene()
        current=set(self.disabled)
        self.disabled=sorted(current|selected);self.scene_reenabled=False;self.save_scene()
        self.apply_enabled(sorted(current-selected),True)
        self.apply_enabled(sorted(selected-current),False)
        self.disabled=ids;self.scene_reenabled=not ids
        row['requestReturned']=True
        row['collisionRayEvidence']=self.rays()
        row['effectEvidence']='Review camera sample together with ray labels; request return alone is not proof'
        self.save_scene()
        # No detailed profiler or native invalid ProfileGPU timers are started.
        super().phase_run(definition,psutil)
        self.warmup=6

    def run(self):
        import psutil
        pids=[p.pid for p in psutil.process_iter(['name']) if p.info['name']=='CarlaUnreal']
        require(len(pids)==1,'EXACT_RENDERER_REQUIRED');self.carla_pid=pids[0]
        require(self.previous_pid is None or self.carla_pid!=self.previous_pid,
                'SCENE_FRESH_PROCESS_REQUIRED')
        self.catalog,self.counts=self.inventory()
        require(self.counts.get('Buildings',0)>0,'SCENE_BUILDINGS_REQUIRED')
        if self.restore_counts is not None:
            require(all(self.counts.get(k,0)==self.restore_counts.get(k,0) for k in BACKGROUND),
                    'SCENE_FRESH_CATALOG_MISMATCH')
        self.save_scene()
        try:
            if self.profile=='render-scene-static':self.check_layers()
            return super().run()
        finally:
            try:self.reenable()
            finally:self.save_scene()
