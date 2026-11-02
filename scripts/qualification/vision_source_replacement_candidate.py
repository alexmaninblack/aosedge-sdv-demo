# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Transient supplement to the unchanged signed Vision guest projection.

Executed only by the pinned recovery proof; not a guest-installed module.
"""


def pending_replacement_state():
    raw=read(RUNTIME/'state/transaction.json',0o600);value=json.loads(raw)
    names=('ItemId','SubjectId','Instance','Version','ManifestDigest','RuntimeId','Preinstalled')
    fields={'schemaVersion','operation','phase','candidateSlot','previousSlot','hasPrevious'}
    fields.update(prefix+name for prefix in ('candidate','previous') for name in names)
    require(set(value)==fields and value['schemaVersion']==2 and value['operation']=='install-or-replace'
        and value['phase']=='waiting-for-safe-stop' and value['hasPrevious'] is True
        and value['candidateSlot'] in ('a','b') and value['previousSlot'] in ('a','b')
        and value['candidateSlot']!=value['previousSlot'],'REPLACEMENT_WAIT_REQUIRED')
    versions=[]
    for prefix in ('candidate','previous'):
        for name in ('ItemId','SubjectId','RuntimeId'):
            require(str(UUID(value[prefix+name]))==value[prefix+name],'REPLACEMENT_IDENTITY_INVALID')
        require(type(value[prefix+'Instance']) is int and value[prefix+'Instance']>=0
            and value[prefix+'Preinstalled'] is False
            and re.fullmatch('sha256:[a-f0-9]{64}',value[prefix+'ManifestDigest'])
            and re.fullmatch(r'0\.1\.(0|[1-9][0-9]*)',value[prefix+'Version']),'REPLACEMENT_METADATA_INVALID')
        versions.append(int(value[prefix+'Version'].split('.')[-1]))
    require(versions[0]>versions[1] and all(value['candidate'+name]==value['previous'+name]
        for name in ('ItemId','SubjectId','Instance','RuntimeId','Preinstalled')),'REPLACEMENT_IDENTITY_CHANGED')
    texts=[]
    for prefix in ('candidate','previous'):
        text=read(RUNTIME/'slots'/value[prefix+'Slot']/'.aos-instance.json',0o400);record=json.loads(text)
        require(record==dict(schemaVersion=1,slot=value[prefix+'Slot'],**{name:value[prefix+name] for name in names}),
            'REPLACEMENT_SLOT_METADATA_CHANGED');texts.append(text)
    installed=read(RUNTIME/'state/installed.json',0o600)
    require(json.loads(installed)==json.loads(texts[1]) and os.path.islink(RUNTIME/'active')
        and os.readlink(RUNTIME/'active')=='slots/'+value['previousSlot'],'REPLACEMENT_ACTIVE_CHANGED')
    return raw,*texts,installed


def pending_replacement_projection(request,trust,item,material,expected):
    require(request['action'] in ('trust-configure','trust-restore'),'REPLACEMENT_RESELECT_ONLY')
    before=pending_replacement_state()
    selected=INPUTS/'selected.json';binding=INPUTS/'viss-update-binding'
    fixed={INPUTS/'viss-update-ca',selected,binding,DROPIN,
        STORE/'selected-platform-unit/client.pem',STORE/'selected-platform-unit/client-key.pem',
        STORE/'platform-update-runtime/client.pem',STORE/'platform-update-runtime/client-key.pem'}
    require(set(expected)==fixed,'REPLACEMENT_PATH_SCOPE_CHANGED')
    old={path:read(path,0o644) for path in (selected,binding)}
    previous_selected=json.loads(old[selected]);previous_binding=json.loads(old[binding])
    next_selected=json.loads(expected[selected][0]);next_binding=json.loads(expected[binding][0])
    previous_generation=previous_selected['selectedSource']['assignmentGeneration'];generation=next_selected['selectedSource']['assignmentGeneration']
    require(type(previous_generation) is int and type(generation) is int
        and 1<=previous_generation<=generation<2**63 and previous_binding['assignmentGeneration']==previous_generation,
        'REPLACEMENT_GENERATION_INVALID')
    previous_selected['selectedSource']['assignmentGeneration']=generation;previous_binding['assignmentGeneration']=generation
    require(previous_selected==next_selected and previous_binding==next_binding,'REPLACEMENT_SOURCE_IDENTITY_CHANGED')
    persistent={path:value for path,value in expected.items() if path not in (DROPIN,selected,binding)}
    require(all(read(path,mode)==value for path,(value,mode) in persistent.items()),'REPLACEMENT_ENROLLMENT_CHANGED')
    present=os.path.lexists(DROPIN)
    require(not present or read(DROPIN,0o644)==expected[DROPIN][0],'REPLACEMENT_DROPIN_CONFLICT')
    validate_material(trust,item,material)
    # An exactly restored projection is an idempotent read, not an SM restart.
    if present and all(old[path]==expected[path][0] for path in old):
        return dict(configured=True,noOp=True,smRestarted=False,resumedPendingReplacement=True,
            persistentEnrollmentUnchanged=True,transactionPreservedAtResume=True,**status(trust))
    trust.call(['systemctl','--no-block','stop','aos-sm.service'])
    try:
        deadline=time.monotonic()+20
        while True:
            values=dict(line.split('=',1) for line in trust.call([
                'systemctl','show','aos-sm.service','-p','ActiveState','-p','Job']).splitlines() if '=' in line)
            if values.get('ActiveState')=='inactive' and values.get('Job') in ('','0'):break
            require(time.monotonic()<deadline,'REPLACEMENT_WRITER_STOP_TIMEOUT');time.sleep(.25)
        require(pending_replacement_state()==before,'REPLACEMENT_NATIVE_STATE_CHANGED')
        require(all(read(path,mode)==value for path,(value,mode) in persistent.items())
            and all(read(path,0o644)==value for path,value in old.items()),'REPLACEMENT_SOURCE_PREIMAGE_CHANGED')
        require(os.path.lexists(DROPIN)==present and (not present or read(DROPIN,0o644)==expected[DROPIN][0]),'REPLACEMENT_DROPIN_CONFLICT')
        for path in (selected,binding,DROPIN):
            value,mode=expected[path];trust.write(path,value,mode)
        require(pending_replacement_state()==before,'REPLACEMENT_NATIVE_STATE_CHANGED')
        trust.call(['systemctl','daemon-reload'])
    except BaseException:
        trust.call(['systemctl','--no-block','start','aos-sm.service'])
        raise
    trust.activate_consumers(['aos-sm.service'])
    return dict(configured=True,noOp=False,smRestarted=True,resumedPendingReplacement=True,
        persistentEnrollmentUnchanged=True,transactionPreservedAtResume=True,**status(trust))


_original_pending_resume=resume_initial_projection
_original_pending_restore=restore_initial_projection


def resume_initial_projection(request,trust,item,material,expected):
    transaction=json.loads(read(RUNTIME/'state/transaction.json',0o600))
    if transaction.get('hasPrevious') is True:
        return pending_replacement_projection(request,trust,item,material,expected)
    return _original_pending_resume(request,trust,item,material,expected)


def restore_initial_projection(request,trust,item,material,expected):
    transaction=json.loads(read(RUNTIME/'state/transaction.json',0o600))
    if transaction.get('hasPrevious') is True:
        return pending_replacement_projection(request,trust,item,material,expected)
    return _original_pending_restore(request,trust,item,material,expected)
