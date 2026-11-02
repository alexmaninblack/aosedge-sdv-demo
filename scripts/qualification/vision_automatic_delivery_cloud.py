# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Same stopped Vision Unit re-entry into its existing automatic Test cohort.

No campaign, approval, permission, provisioning or release mutation exists here.
"""
import json
import os
from pathlib import Path

UNIT='af6d074a-6ce1-49ba-b613-0476e7b6d1b5'
GROUP='09068ddf-7bb3-4454-bbe7-e24274d30dac'
HARDWARE='89273f164be04b22b4cb58d08533c8bc'


def require(ok,code):
    if not ok:raise ValueError('VISION_AUTO_'+code)


def binding(unit,expected,groups):
    require(unit is not None and unit['id']==UNIT and unit['system_uid']==HARDWARE
        and unit['status']=='provisioned' and unit['online_status']=='Offline' and unit['unit_sets']==groups
        and len(unit['nodes'])==1 and unit['nodes'][0]['id']==expected['nodeId']
        and unit['nodes'][0]['node_id']==HARDWARE,'SAME_STOPPED_UNIT_REQUIRED')


def execute(cloud,r):
    expected=r['vehicles']['test'];require(expected['unitId']==UNIT and expected['unitSetId']==GROUP
        and expected['systemUid']==HARDWARE and r.get('automaticRedelivery') is True,'EXACT_RECOVERY_REQUIRED')
    records=Path(r['operationDirectory']);require(records==Path(__file__).resolve().parent,'RECORD_SCOPE_CHANGED')
    def record(name,value):
        fd=os.open(records/(name+'.json'),os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
        with os.fdopen(fd,'w') as stream:json.dump(value,stream);stream.flush();os.fsync(stream.fileno())
    cloud.require('unit_sets_units_create','unit_sets_units_remove','unit_sets_units_list','units_read','units_nodes_list')
    before=cloud.unit(UNIT,nodes=True);binding(before,expected,[GROUP])
    group=cloud.call('unit-sets/'+GROUP+'/');members=cloud.pages('unit-sets/'+GROUP+'/units/')
    require(group.get('is_validation_set') is True and group.get('allow_unknown_components') is False
        and group.get('fleet')==before['fleet'] and len(members)==1 and members[0]['id']==UNIT,'AUTOMATIC_COHORT_CHANGED')
    units=cloud.pages('units/');require(len(units)<=16,'PEER_READ_BOUND')
    def peer(uid):
        value=cloud.call('units/'+uid+'/')
        return dict(components=value.get('unit_update_components'),groups=[i['id'] for i in value.get('unit_sets') or []],status=value['status'])
    peers={u['id']:peer(u['id']) for u in units if u['id']!=UNIT}
    record('automatic-redelivery-scope',dict(unitId=UNIT,unitSetId=GROUP,sameNode=True,offline=True,
        existingVerificationFlag=True,campaignsChanged=False,permissionsChanged=False,approvalChanged=False))
    body=dict(system_uids=[HARDWARE]);left=False
    try:
        record('automatic-leave-intent',dict(unitId=UNIT,unitSetId=GROUP))
        cloud.call('unit-sets/'+GROUP+'/units/remove/','DELETE',body,expected=204)
        left=True;binding(cloud.unit(UNIT,nodes=True),expected,[])
        require(cloud.pages('unit-sets/'+GROUP+'/units/')==[],'GROUP_NOT_EMPTY_AFTER_LEAVE')
        record('automatic-leave-confirmed',dict(sameUnitProvisioned=True,vmOffline=True))
    finally:
        # Reconcile an uncertain leave; never replay it. Restore only the exact
        # original membership. An uncertain join is left for authoritative read.
        current=cloud.unit(UNIT,nodes=True)
        if current['unit_sets']==[]:
            binding(current,expected,[])
            record('automatic-join-intent',dict(unitId=UNIT,unitSetId=GROUP))
            cloud.call('unit-sets/'+GROUP+'/units/','POST',body,expected=201)
        binding(cloud.unit(UNIT,nodes=True),expected,[GROUP])
        after=cloud.call('unit-sets/'+GROUP+'/')
        require(all(after.get(k)==group.get(k) for k in ('id','title','fleet','is_validation_set','allow_unknown_components',
            'auto_provision_new_nodes','update_strategy')),'GROUP_DEFINITION_CHANGED')
    require(left and all(peer(uid)==value for uid,value in peers.items()),'PEER_OR_MEMBERSHIP_CHANGED')
    record('automatic-join-confirmed',dict(sameUnit=True,sameNode=True,sameGroup=True,allPeersUnchanged=True))
    return dict(sameUnit=True,sameNode=True,sameGroup=True,allPeersUnchanged=True,
        method='OFFLINE_REENTRY_EXISTING_AUTOMATIC_TEST_GROUP',campaignsChanged=False,permissionsChanged=False,approvalChanged=False)
