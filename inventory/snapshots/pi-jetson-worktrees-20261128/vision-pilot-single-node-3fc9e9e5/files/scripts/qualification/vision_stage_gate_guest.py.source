# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Exact owned /run observer controls. Appended to the existing guest helper."""
import signal


def gate_capability():
    check()
    help_text=call(['systemctl','--help'])
    assert '--kill-whom=' in help_text or '--kill-who=' in help_text,'GATE_SYSTEMCTL_CAPABILITY_MISSING'
    raw=call(['journalctl','-b','-k','--no-pager','-o','json','-n','1'])
    lines=[json.loads(v) for v in raw.splitlines() if v.startswith('{')]
    assert lines and lines[-1].get('__CURSOR'),'GATE_AUDIT_CURSOR_REQUIRED'
    return dict(signalControlSupported=True,kernelAuditCursorAvailable=True,permissionsChanged=False)


def gate_snapshot():
    result = {}
    for role, unit in UNITS.items():
        p = properties(unit);pid = int(p['MainPID'])
        assert p['ActiveState'] == 'active' and p['NRestarts'] == '0' and pid > 1, 'GATE_OWNER_UNHEALTHY'
        assert p['ExecStart'].startswith('{ path='+str(ROOT/'exec'/role)+' ;'), 'GATE_UNOWNED_EXECUTABLE'
        status = dict(v.split(':',1) for v in Path('/proc/'+str(pid)+'/status').read_text().splitlines() if ':' in v)
        mask = int(status['SigCgt'].strip(),16)
        assert all(mask & (1 << (int(s)-1)) for s in (signal.SIGUSR1,signal.SIGUSR2)), 'GATE_HANDLERS_NOT_READY'
        result[role] = pid
    return result


def arm_gate():
    check();path = ROOT/'private/gate.json'
    assert ROOT.is_dir() and not path.exists(), 'GATE_ARM_ALREADY_ATTEMPTED'
    owners = gate_snapshot()
    # Read-only capability check, before any live recording transition.
    help_text = call(['systemctl','--help'])
    option = '--kill-whom=main' if '--kill-whom=' in help_text else '--kill-who=main' if '--kill-who=' in help_text else None
    assert option is not None, 'GATE_SYSTEMCTL_CAPABILITY_MISSING'
    audit=call(['journalctl','-b','-k','--no-pager','-o','json','-n','1'])
    lines=[json.loads(v) for v in audit.splitlines() if v.startswith('{')]
    audit_cursor=lines[-1]['__CURSOR'] if lines else None
    assert audit_cursor is not None,'GATE_AUDIT_CURSOR_REQUIRED'
    value = dict(owners=owners,generation=0,enabled=False,killOption=option,auditCursor=audit_cursor)
    path.write_text(json.dumps(value));path.chmod(0o600)
    return dict(armed=True,owners=owners,generation=0,enabled=False,handlersReady=True)


def switch_gate(enabled,expected_generation):
    check();assert type(enabled) is bool and expected_generation in (0,1), 'GATE_INPUT_INVALID'
    path = ROOT/'private/gate.json';old = json.loads(path.read_bytes())
    assert old['generation'] == expected_generation and old['enabled'] is not enabled, 'GATE_DUPLICATE_OR_UNKNOWN_OPERATION'
    assert gate_snapshot() == old['owners'], 'GATE_OWNER_CHANGED'
    # Persist the one-shot intent BEFORE sending anything. An uncertain call is
    # never repeated, even if a subset of roles already received its signal.
    assert 'attemptedGeneration' not in old, 'GATE_PREVIOUS_OPERATION_UNRECONCILED'
    old['attemptedGeneration'] = expected_generation+1
    path.write_text(json.dumps(old))
    signum = 'USR1' if enabled else 'USR2'
    for role, unit in UNITS.items():
        assert properties(unit)['MainPID'] == str(old['owners'][role]), 'GATE_OWNER_CHANGED'
        call(['systemctl','kill',old['killOption'],'--signal='+signum,unit])
    assert gate_snapshot() == old['owners'], 'GATE_OWNER_CHANGED'
    value = dict(owners=old['owners'],generation=expected_generation+1,enabled=enabled,killOption=old['killOption'],auditCursor=old['auditCursor'])
    path.write_text(json.dumps(value))
    return dict(signalSentOnce=True,owners=value['owners'],generation=value['generation'],enabled=enabled)


def gate_collect(cursor=None):
    value=collect(cursor);path=ROOT/'private/gate.json';state=json.loads(path.read_bytes())
    args=['journalctl','-b','-k','--no-pager','-o','json','-n','1000']
    if state['auditCursor']:args.append('--after-cursor='+state['auditCursor'])
    raw=call(args);assert len(raw)<2*1024**2,'GATE_AUDIT_BATCH_LIMIT'
    denied=0;count=0
    for line in raw.splitlines():
        if not line.startswith('{'):continue
        row=json.loads(line);count+=1;state['auditCursor']=row.get('__CURSOR',state['auditCursor'])
        message=row.get('MESSAGE','')
        if type(message) is str and 'avc:  denied' in message.replace('avc: denied','avc:  denied') and any(':'+domain+':' in message for domain in ('camera_access_t','camera_ingress_t','vision_exchange_t')):denied+=1
    assert count<1000,'GATE_AUDIT_CURSOR_OVERRUN'
    path.write_text(json.dumps(state))
    value.update(freshScopedAvcDenials=denied,auditRows=count,selinuxEnforcing=call(['getenforce']).strip()=='Enforcing')
    return value
