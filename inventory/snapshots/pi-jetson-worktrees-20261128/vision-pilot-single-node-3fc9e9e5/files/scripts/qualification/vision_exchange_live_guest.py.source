# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Append to the frozen guest helpers. Own only one /run Exchange override."""
import signal
import zipfile

SHORT_UNIT=UNITS['exchange']
SHORT_DROP=Path('/run/systemd/system')/(SHORT_UNIT+'.d/96-vision-exchange-short-measure.conf')
SHORT_TEXT='[Service]\nExecStart=\nExecStart='+str(ROOT/'exec/exchange')+'\n'
SHORT_BASE=Path('/var/aos/workdirs/sm/runtimes/systemd-slot-camera-access')
SHORT_HARDENING=('User,Group,SupplementaryGroups,NoNewPrivileges,CapabilityBoundingSet,AmbientCapabilities,ProtectSystem,'
    'ProtectHome,PrivateTmp,PrivateDevices,ProtectKernelTunables,ProtectKernelModules,ProtectKernelLogs,ProtectControlGroups,'
    'RestrictAddressFamilies,RestrictNamespaces,RestrictSUIDSGID,LockPersonality,ReadWritePaths,SELinuxContext,SocketBindDeny,IPAddressDeny,IPAddressAllow')


def short_hash(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def short_immutable():
    active=os.readlink(SHORT_BASE/'active');assert active in ('slots/a','slots/b'),'SHORT_SLOT_INVALID'
    payload=SHORT_BASE/active/'bin/camera-access'
    assert payload.is_file() and not payload.is_symlink(),'SHORT_INSTALLED_PAYLOAD_INVALID'
    return dict(slot=active,payload=short_hash(payload),policy=short_hash(Path('/sys/fs/selinux/policy')),
                launcher=short_hash(Path('/usr/libexec/aos-vision-exchange-launcher')))


def short_service():
    p=properties(SHORT_UNIT)
    return dict(command=p['ExecStart'],fragment=p['FragmentPath'],
                hardening=call(['systemctl','show',SHORT_UNIT,'--property='+SHORT_HARDENING]))


def short_records(path):return json.loads((ROOT/'private'/path).read_bytes())


def short_save(path,value):
    with (ROOT/'private'/path).open('x') as stream:json.dump(value,stream)


def short_prepare(binary,launcher_pin,probe,probe_pin,members):
    check()
    assert not ROOT.exists() and not ROOT.is_symlink() and not SHORT_DROP.exists() and not SHORT_DROP.is_symlink() and not any(dropin(role).exists() for role in UNITS),'SHORT_OTHER_OVERRIDE'
    stock=short_service();initial=properties(SHORT_UNIT)
    assert initial['MainPID']=='0' and initial['ActiveState']=='inactive' and stock['command'].startswith('{ path=/usr/libexec/aos-vision-exchange-launcher ;'),'SHORT_STOCK_EXCHANGE_REQUIRED'
    assert properties(UNITS['camera'])['ActiveState']=='active' and properties(UNITS['ingress'])['MainPID']=='0','SHORT_CAMERA_BASELINE_CHANGED'
    immutable=short_immutable()
    with zipfile.ZipFile(SHORT_BASE/immutable['slot']/'bin/camera-access') as installed:
        assert all(hashlib.sha256(installed.read(name)).hexdigest()==pin for name,pin in members.items()),'SHORT_STOCK_MODULE_PIN_CHANGED'
    assert hashlib.sha256(binary).hexdigest()==launcher_pin and hashlib.sha256(probe).hexdigest()==probe_pin,'SHORT_INPUT_DIGEST_MISMATCH'
    help_text=call(['systemctl','--help']);option='--kill-whom=main' if '--kill-whom=' in help_text else '--kill-who=main' if '--kill-who=' in help_text else None
    assert option is not None,'SHORT_SIGNAL_CAPABILITY_REQUIRED'
    audit=[json.loads(line) for line in call(['journalctl','-b','-k','--no-pager','-o','json','-n','1']).splitlines() if line.startswith('{')]
    assert audit and audit[-1].get('__CURSOR'),'SHORT_AUDIT_CURSOR_REQUIRED'
    ROOT.mkdir(mode=0o755);(ROOT/'private').mkdir(mode=0o700)
    short_save('stock.json',dict(service=stock,immutable=immutable,killOption=option,auditCursor=audit[-1]['__CURSOR'],
                                launcherPin=launcher_pin,probePin=probe_pin))
    (ROOT/'exec').mkdir(mode=0o755)
    call(['mount','-t','tmpfs','-o','size=2m,mode=0755,nodev','tmpfs',str(ROOT/'exec')])
    call(['chcon','-t','camera_access_store_t',str(ROOT)])
    target=ROOT/'probe.py';target.write_bytes(probe);target.chmod(0o444)
    call(['chcon','-t','camera_access_store_t',str(target)])
    launcher=ROOT/'exec/exchange';launcher.write_bytes(binary);launcher.chmod(0o555)
    call(['chcon','-t','vision_exchange_exec_t',str(launcher)])
    SHORT_DROP.parent.mkdir(mode=0o755,parents=True,exist_ok=True)
    assert not SHORT_DROP.parent.is_symlink() and SHORT_DROP.parent.stat().st_uid==0 and not SHORT_DROP.parent.stat().st_mode&0o022,'SHORT_DROPIN_PARENT_UNSAFE'
    with SHORT_DROP.open('x') as stream:stream.write(SHORT_TEXT)
    SHORT_DROP.chmod(0o644);call(['systemctl','daemon-reload'])
    projected=short_service()
    assert projected['command'].startswith('{ path='+str(launcher)+' ;') and all(projected[k]==stock[k] for k in ('fragment','hardening')),'SHORT_PROJECTION_CHANGED_HARDENING'
    assert short_immutable()==immutable,'SHORT_IMMUTABLE_CHANGED'
    return dict(prepared=True,exchangeOnly=True,stockModulesMatched=True,policyUnchanged=True,hardeningUnchanged=True)


def short_pid(require_signal=True):
    p=properties(SHORT_UNIT);pid=int(p['MainPID'])
    assert pid>1 and p['ActiveState']=='active' and p['NRestarts']=='0' and p['ExecStart'].startswith('{ path='+str(ROOT/'exec/exchange')+' ;'),'SHORT_EXCHANGE_OWNER_CHANGED'
    proc=Path('/proc')/str(pid)
    status=dict(row.split(':',1) for row in (proc/'status').read_text().splitlines() if ':' in row)
    uid=__import__('pwd').getpwnam('aos-vision-exchange').pw_uid;gid=__import__('grp').getgrnam('aos-vision-exchange').gr_gid
    assert uid>0 and gid>0 and set(map(int,status['Uid'].split()))=={uid} and set(map(int,status['Gid'].split()))=={gid} and status['NoNewPrivs'].strip()=='1','SHORT_EXCHANGE_IDENTITY_CHANGED'
    assert all(int(status[key].strip(),16)==0 for key in ('CapInh','CapPrm','CapEff','CapBnd','CapAmb')) and (proc/'attr/current').read_text().strip().split(':')[2]=='vision_exchange_t','SHORT_EXCHANGE_SECURITY_CHANGED'
    if require_signal:assert int(status['SigCgt'].strip(),16)&(1<<(signal.SIGUSR1-1)),'SHORT_HANDLER_NOT_READY'
    return pid


def short_events(pid):
    raw=call(['journalctl','-b','--no-pager','-o','json','-n','2000','-u',SHORT_UNIT,'_PID='+str(pid)],15)
    assert len(raw)<2*1024**2,'SHORT_JOURNAL_LIMIT'
    events=[]
    for line in raw.splitlines():
        if not line.startswith('{'):continue
        row=json.loads(line);message=row.get('MESSAGE','')
        if type(message) is str and message.startswith('VXSHORT '):
            value=json.loads(message[8:]);assert value['kind'] in ('READY','SUMMARY'),'SHORT_EVENT_INVALID';events.append(value)
    assert 1<=len(events)<=2 and events[0]=={'kind':'READY','patchVerified':True},'SHORT_PROBE_READY_UNCONFIRMED'
    return events


def short_owners(pid,require_signal=True):
    assert short_pid(require_signal)==pid,'SHORT_EXCHANGE_PID_CHANGED'
    models=processes()
    assert set(models)=={'perception','assessment'},'SHORT_MODEL_OWNER_MISSING'
    owners={role:int(properties(UNITS[role])['MainPID']) for role in ('camera','ingress')}
    assert all(pid>1 for pid in owners.values()),'SHORT_CAMERA_OWNER_MISSING'
    return dict(models={role:row['pid'] for role,row in models.items()},oem=dict(owners,exchange=pid))


def short_arm():
    check();stock=short_records('stock.json');pid=short_pid()
    assert short_events(pid)==[{'kind':'READY','patchVerified':True}],'SHORT_MEASUREMENT_ALREADY_RAN'
    owners=short_owners(pid);short_save('arm-intent.json',dict(pid=pid,owners=owners))
    assert short_pid()==pid,'SHORT_SIGNAL_OWNER_CHANGED'
    began=time.monotonic_ns();call(['systemctl','kill',stock['killOption'],'--signal=USR1',SHORT_UNIT]);end=time.monotonic_ns()
    assert short_pid()==pid,'SHORT_EXCHANGE_STOPPED_WHEN_ARMED'
    return dict(signalSentOnce=True,owners=owners,guestArmCallMs=round((end-began)/1e6,3),guestSignalBeforeNs=began,guestSignalAfterNs=end)


def short_check():
    check();arm=short_records('arm-intent.json');owners=short_owners(arm['pid'])
    assert owners==arm['owners'],'SHORT_OWNER_RESTARTED'
    return dict(unchanged=True)


def short_collect():
    check();stock=short_records('stock.json');arm=short_records('arm-intent.json')
    assert properties(SHORT_UNIT)['MainPID']=='0','SHORT_EXCHANGE_NOT_DRAINED'
    events=short_events(arm['pid']);assert len(events)==2 and events[1]['kind']=='SUMMARY','SHORT_SUMMARY_MISSING'
    audit=audit_since(stock['auditCursor'])
    return dict(summary={k:v for k,v in events[1].items() if k!='kind'},scopedAvcDenials=audit['freshScopedAvcDenials'],selinuxEnforcing=audit['selinuxEnforcing'])


def short_restore():
    check()
    if not ROOT.exists():
        assert not SHORT_DROP.exists(),'SHORT_ORPHANED_OVERRIDE'
        return dict(overrideAbsent=True,noProjectionCreated=True)
    stock=short_records('stock.json')
    if SHORT_DROP.exists():
        assert not SHORT_DROP.is_symlink() and SHORT_DROP.read_text()==SHORT_TEXT,'SHORT_DROPIN_CHANGED'
        if properties(SHORT_UNIT)['MainPID']!='0':call(['systemctl','stop',SHORT_UNIT],15)
        assert properties(SHORT_UNIT)['MainPID']=='0','SHORT_STOP_NOT_CONFIRMED'
        SHORT_DROP.unlink();call(['systemctl','daemon-reload'])
    if os.path.ismount(ROOT/'exec'):call(['umount',str(ROOT/'exec')])
    assert short_immutable()==stock['immutable'] and short_service()==stock['service'],'SHORT_STOCK_RESTORE_MISMATCH'
    assert ROOT.parent==Path('/run') and ROOT.name=='aos-vision-stage-profile' and not ROOT.is_symlink(),'SHORT_RESTORE_SCOPE_CHANGED'
    shutil.rmtree(ROOT)
    return dict(stockRestored=True,slotAndPayloadUnchanged=True,policyUnchanged=True,overrideAbsent=not SHORT_DROP.exists() and not ROOT.exists())


def short_product_store():
    metadata=SHORT_BASE/'state/installed.json';version=Path('/etc/aos/version')
    assert not (SHORT_BASE/'state/transaction.json').exists(),'PRODUCT_CAMERA_TRANSACTION_PENDING'
    root=call(['findmnt','--noheadings','--output','UUID','--target',str(SHORT_BASE)]).strip()
    assert len(root)==36 and version.read_text().strip()=='VERSION="6.1.1-vision-camera.6"' and Path('/var/aos/.provisionstate').exists(), 'PRODUCT_STORE_NOT_RETAINED'
    assert json.loads(metadata.read_bytes()).get('Version')=='0.1.3','PRODUCT_CAMERA_VERSION_CHANGED'
    return dict(store=root,installed=short_hash(metadata),machine=short_hash(Path('/etc/machine-id')),rootfs=short_hash(version))


def short_prepare_product(binary,launcher_pin,probe,probe_pin,members,entry,entry_pin,stock_entry):
    assert short_immutable()['payload']==stock_entry and hashlib.sha256(entry).hexdigest()==entry_pin and stock_entry!=entry_pin,'PRODUCT_ENTRY_PINS'
    assert 0<len(entry)<=131072,'PRODUCT_ENTRY_LIMIT'
    retained=short_product_store()
    result=short_prepare(binary,launcher_pin,probe,probe_pin,members)
    target=ROOT/'camera-access'
    with target.open('xb') as stream:stream.write(entry)
    target.chmod(0o444);call(['chcon','-t','camera_access_store_t',str(target)])
    short_save('product-data.json',retained)
    assert short_hash(target)==entry_pin,'PRODUCT_ENTRY_STAGE_FAILED'
    return dict(result,builtCameraPayloadProjected=True,stockCameraStorePinned=True)


def short_restore_product():
    try:
        preserved=(ROOT/'private/product-data.json').is_file() and short_records('product-data.json')==short_product_store()
    except Exception:
        preserved=False
    return dict(short_restore(),retainedCameraStoreAndMachineUnchanged=preserved)


def short_soak_owners():
    check();pid=short_pid(False)
    assert short_events(pid)==[{'kind':'READY','patchVerified':True}],'SOAK_PLAIN_EXCHANGE_NOT_READY'
    return short_owners(pid,False)


def short_soak_audit():
    check();stock=short_records('stock.json');audit=audit_since(stock['auditCursor'])
    return dict(scopedAvcDenials=audit['freshScopedAvcDenials'],selinuxEnforcing=audit['selinuxEnforcing'])
