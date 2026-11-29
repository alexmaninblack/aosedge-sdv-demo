# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Read-only additions to the frozen guest collector; never install wrappers."""
import re


def stock_snapshot():
    check()
    assert not ROOT.exists() and not any(dropin(role).exists() for role in UNITS), 'COLLECTOR_WRAPPER_PRESENT'
    config={};owners={}
    for role,unit in UNITS.items():
        p=properties(unit)
        expected='/usr/libexec/aos-'+{'camera':'camera-access','ingress':'camera-ingress','exchange':'vision-exchange'}[role]+'-launcher'
        assert p['ExecStart'].startswith('{ path='+expected+' ;'), 'COLLECTOR_NONSTOCK_EXECUTABLE'
        config[role]=dict(command=p['ExecStart'],user=p['User'],group=p['Group'],fragment=p['FragmentPath'],
            hardening=call(['systemctl','show',unit,'--property=NoNewPrivileges,CapabilityBoundingSet,AmbientCapabilities,ProtectSystem,ProtectHome,PrivateTmp,RestrictAddressFamilies,ReadWritePaths,SELinuxContext']))
        pid=int(p['MainPID']);owners[role]=dict(pid=pid,active=p['ActiveState'],restarts=int(p['NRestarts']))
        if pid:
            proc=Path('/proc')/str(pid)
            status=dict(v.split(':',1) for v in (proc/'status').read_text().splitlines() if ':' in v)
            owners[role].update(uid=[int(v) for v in status['Uid'].split()],gid=[int(v) for v in status['Gid'].split()],
                noNewPrivileges=int(status['NoNewPrivs']),capEff=int(status['CapEff'].strip(),16),
                securityContext=(proc/'attr/current').read_text().strip())
    audit=call(['journalctl','-b','-k','--no-pager','-o','json','-n','1'])
    lines=[json.loads(v) for v in audit.splitlines() if v.startswith('{')]
    assert lines and lines[-1].get('__CURSOR'), 'COLLECTOR_AUDIT_CURSOR_MISSING'
    config['policy']=hashlib.sha256(Path('/sys/fs/selinux/policy').read_bytes()).hexdigest()
    config['slot']=hashlib.sha256(os.readlink('/var/aos/workdirs/sm/runtimes/systemd-slot-camera-access/active').encode()).hexdigest()
    return dict(stockSignature=hashlib.sha256(json.dumps(config,sort_keys=True).encode()).hexdigest(),
        wrappersAbsent=True,selinuxEnforcing=True,owners=owners,processes=processes(),auditCursor=lines[-1]['__CURSOR'])


def audit_since(cursor):
    args=['journalctl','-b','-k','--no-pager','-o','json','-n','10000','--after-cursor='+cursor]
    raw=call(args);assert len(raw)<8*1024**2,'COLLECTOR_AUDIT_LIMIT'
    count=denied=0;last=cursor
    for line in raw.splitlines():
        if not line.startswith('{'):continue
        row=json.loads(line);count+=1;last=row.get('__CURSOR',last);message=row.get('MESSAGE','')
        if type(message) is str and re.search(r'avc:\s+denied',message) and any(':'+domain+':' in message for domain in ('camera_access_t','camera_ingress_t','vision_exchange_t')):denied+=1
    assert count<10000,'COLLECTOR_AUDIT_OVERRUN'
    return dict(freshScopedAvcDenials=denied,auditRows=count,auditCursor=last,selinuxEnforcing=call(['getenforce']).strip()=='Enforcing')


def collector_sample(cursor,audit_cursor):
    value=collect(cursor)
    value.update(audit_since(audit_cursor))
    return value
