# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Same-VM cache migration, with original cache directories preserved."""
import filecmp
import json
import os
from pathlib import Path
import shutil
import sqlite3
import stat
import subprocess


def require(ok,code):
    if not ok:raise ValueError(code)


def call(args):
    try:return subprocess.check_output(args,text=True,stderr=subprocess.PIPE,timeout=150)
    except subprocess.CalledProcessError as error:
        kind='RECOVERY_COMMAND_'+Path(args[0]).name.upper()+('_'+args[1].upper() if args[0]=='systemctl' else '')+'_FAILED'
        raise ValueError(kind) from error


def restored_baseline(value):
    root=value.get('nativeRoot',{})
    return (value.get('rootfsVersion')=='6.1.1-vision-camera.5' and root.get('version')=='6.1.1-vision-camera.5'
        and root.get('preinstalled') is True and root.get('manifestDigest')==''
        and root.get('itemId')=='aos-vision-vm-1.0.0-main-qemuarm64-rootfs'
        and root.get('subjectId')=='aos-vision-vm-main' and value.get('enforcing') is True and value.get('readOnlyRoot') is True)


def inspect():
    require(Path('/etc/machine-id').read_text().strip()=='89273f164be04b22b4cb58d08533c8bc','RECOVERY_GUEST_ID_CHANGED')
    require(call(['getenforce']).strip()=='Enforcing','RECOVERY_ENFORCING_REQUIRED')
    root=next(line.split() for line in Path('/proc/mounts').read_text().splitlines() if line.split()[1]=='/')
    require('ro' in root[3].split(','),'RECOVERY_IMMUTABLE_ROOT_REQUIRED')
    work=Path('/var/aos/workdirs/sm/runtimes/rootfs')
    require(not any((work/n).exists() for n in ('pending_instance.json','do_update','do_apply','updated','failed')),'RECOVERY_NATIVE_UPDATE_ACTIVE')
    cm=json.loads(Path('/etc/aos/cm.cfg').read_bytes());sm=json.loads(Path('/etc/aos/sm.cfg').read_bytes())
    with sqlite3.connect('file:/var/aos/workdirs/cm/cm.db?mode=ro',uri=True) as db:
        rows=db.execute('SELECT version,state,indexDigest FROM imagemanager WHERE itemID=?',('40ed2e6e-2aee-45f5-af80-3ab6928771ff',)).fetchall()
    return dict(rootfsVersion=Path('/etc/aos/version').read_text().strip().removeprefix('VERSION="').removesuffix('"'),
        cameraVersion=json.loads(Path('/var/aos/workdirs/sm/runtimes/systemd-slot-camera-access/state/installed.json').read_bytes())['Version'],
        nativeRoot=json.loads((work/'installed_instance.json').read_bytes()),rootCatalog=[dict(zip(('version','state','indexDigest'),r)) for r in rows],
        readOnlyRoot=True,enforcing=True,cmInstallPath=cm['imageManager']['installPath'],smImagePath=sm.get('imageManager',{}).get('imagePath'),
        owners={n:call(['systemctl','show',n,'-p','ActiveState','-p','NRestarts']).splitlines() for n in ('aos-cm','aos-sm','aos-iam')})


def migrate():
    before=inspect();require(restored_baseline(before),'RECOVERY_PREINSTALLED_CHECKPOINT_CHANGED')
    require(os.path.ismount('/var/aos/downloads'),'RECOVERY_DOWNLOADS_NOT_MOUNTED')
    pairs=[(Path('/var/aos/workdirs/cm/imagemanager/install'),Path('/var/aos/downloads/vision-services/cm-images')),
        (Path('/var/aos/workdirs/sm/images'),Path('/var/aos/downloads/vision-services/sm-images'))]
    require(before['cmInstallPath']==str(pairs[0][0]) and before['smImagePath'] is None,'RECOVERY_LEGACY_CACHE_PROFILE_CHANGED')
    for source,target in pairs:
        require(source.is_dir() and not source.is_symlink() and not source.with_name(source.name+'.recovery-original').exists(),'RECOVERY_ORIGINAL_CACHE_NOT_OWNED')
        require(not target.is_symlink() and (not target.exists() or target.is_dir()),'RECOVERY_TARGET_CACHE_UNSAFE')
    canonical={p:Path(p).read_bytes() for p in ('/etc/aos/cm.cfg','/etc/aos/sm.cfg','/etc/aos/iam.cfg','/etc/aos/resources.cfg','/sys/fs/selinux/policy')}
    call(['systemctl','stop','aos-cm','aos-sm']);promoted=[]
    try:
        for source,target in pairs:
            target.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
            if not target.exists():call(['cp','-a','--',str(source),str(target)])
            else:
                for entry in source.rglob('*'):
                    other=target/entry.relative_to(source)
                    if other.exists() or other.is_symlink():
                        require((entry.is_symlink() and other.is_symlink() and os.readlink(entry)==os.readlink(other)) or
                            (not entry.is_symlink() and not other.is_symlink() and
                             ((entry.is_dir() and other.is_dir()) or (entry.is_file() and other.is_file() and filecmp.cmp(entry,other,shallow=False)))),
                            'RECOVERY_CACHE_CONTENT_CONFLICT')
                # Copy only missing entries. GNU cp -n can return failure when
                # verified existing cache entries are intentionally skipped.
                for entry in sorted(source.rglob('*'),key=lambda p:len(p.parts)):
                    other=target/entry.relative_to(source)
                    if not other.exists() and not other.is_symlink():call(['cp','-a','--',str(entry),str(other)])
            for entry in source.rglob('*'):
                other=target/entry.relative_to(source)
                require(other.exists() or other.is_symlink(),'RECOVERY_CACHE_COPY_INCOMPLETE')
                if entry.is_file() and not entry.is_symlink():require(filecmp.cmp(entry,other,shallow=False),'RECOVERY_CACHE_COPY_CHANGED')
            # Temporary compatibility for the old immutable configuration.
            # Both fixed cache destinations are already accepted native paths;
            # the successor uses them directly. No database or /etc edit.
            original=source.with_name(source.name+'.recovery-original');source.rename(original)
            os.symlink(str(target),str(source));promoted.append((source,target,original))
        call(['systemctl','start','aos-sm','aos-cm'])
        after=inspect();require(after['rootCatalog']==before['rootCatalog'],'RECOVERY_NATIVE_CATALOG_CHANGED')
        require(all(Path(p).read_bytes()==value for p,value in canonical.items()),'RECOVERY_IMMUTABLE_CONFIG_OR_POLICY_CHANGED')
        require(all(source.resolve()==target and original.is_dir() for source,target,original in promoted),'RECOVERY_CACHE_BRIDGE_UNCONFIRMED')
        return dict(outcome='PASS_NATIVE_CACHE_MIGRATION_BEFORE_FOTA',sameCatalog=True,canonicalConfigAndPolicyUnchanged=True,
            originalCachesPreserved=True,databaseManuallyChanged=False,cacheDestinations=[str(t) for s,t,o in promoted],snapshot=after)
    except Exception:
        call(['systemctl','stop','aos-cm','aos-sm'])
        for source,target,original in reversed(promoted):
            require(source.is_symlink() and source.resolve()==target,'RECOVERY_ROLLBACK_BRIDGE_CHANGED');source.unlink();original.rename(source)
        raise
    finally:call(['systemctl','start','aos-sm','aos-cm'])
