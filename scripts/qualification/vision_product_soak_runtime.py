# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Own the exact temporary host executable and the guest /run projection."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

import remote_harness as h
from vision_exchange_live_worker import guest, parking, state, vacant
from vision_exchange_live_lanes_measure import runtime_owner

CASE='vision-native-stability-soak-10'
SIGNAL_SOAK_CASE='vision-native-stability-soak-11'
BOUND_SIGNAL_SOAK_CASE='vision-native-stability-soak-12'
SNAPSHOT_SOAK_CASE='vision-native-stability-soak-13'
SHORT_CASE='vision-native-signal-drive-01'
RED_CASE='vision-native-red-start-drive-01'
CONTROLLED_CASE='vision-native-controlled-signal-drive-01'
CONTROLLED_CASE_02='vision-native-controlled-signal-drive-02'


class Projection:
    def __init__(self,root,config,native):
        self.root=root;self.config=config;self.native=native;self.directory=None;self.runtime=None
        self.guest_attempted=False;self.starting=False;self.start_check=None;self.stock=None;self.stock_pin=None
        self.overlay=state(native)['vehicles']['test']['overlay'];s=(native/self.overlay).stat();self.disk=(s.st_dev,s.st_ino)

    def catalog(self,v,bootstrap):
        if self.config.get('productShortDrive') is True:
            expected=((CONTROLLED_CASE,CONTROLLED_CASE_02) if self.config.get('controlledSignal')
                      else (RED_CASE,) if self.config.get('requireRedStart') is True else (SHORT_CASE,))
        elif self.config.get('controlledSignalBeforeTimer'):
            expected=(BOUND_SIGNAL_SOAK_CASE,SNAPSHOT_SOAK_CASE)
        else:
            expected=(SIGNAL_SOAK_CASE if self.config.get('soakControlledSignal') else CASE,)
        h.require(self.root.name in expected and not os.environ.get('SDV_VISION_LANES_TRACE') and all(parking(self.native).values()),'PRODUCT_SOAK_HOST_SCOPE')
        stock=v.SignedVisionCatalog(bootstrap);self.stock=stock.source_assets()['runtime'];self.stock_pin=h.digest(self.stock)
        base=self.root.parent.parent/'.tmp';info=base.stat()
        h.require(base.is_dir() and not base.is_symlink() and info.st_uid==os.getuid() and info.st_mode&0o777==0o700,'PRODUCT_SOAK_SCRATCH_UNSAFE')
        self.directory=Path(tempfile.mkdtemp(prefix='vs',dir=base));self.runtime=self.directory/'carla-ego-runtime'
        for name in ('carla-ego-runtime','camera-access'):
            staged=self.root/name;expected=self.config['files'][name]
            h.require(staged.is_file() and not staged.is_symlink() and h.digest(staged)==expected,'PRODUCT_SOAK_STAGED_BYTES')
            target=self.directory/name;staged.rename(target);target.chmod(0o500 if name=='carla-ego-runtime' else 0o400)
        signed=subprocess.run(['/usr/bin/codesign','--verify','--strict',str(self.runtime)],capture_output=True,timeout=10)
        h.require(signed.returncode==0 and h.digest(self.runtime)!=self.stock_pin,'PRODUCT_SOAK_RUNTIME_INVALID')
        class PrivateRuntimeCatalog(v.SignedVisionCatalog):
            def source_assets(inner):
                assets=super().source_assets()
                h.require(assets['runtime']==self.stock,'PRODUCT_SOAK_SIGNED_SELECTION_CHANGED')
                return dict(assets,runtime=self.runtime)
        return PrivateRuntimeCatalog(bootstrap)

    def prepare(self):
        self.guest_attempted=True;c=self.config
        blobs=[(self.root/'stage-launcher').read_bytes().hex(),c['files']['stage-launcher'],(self.root/'probe.py').read_bytes().hex(),
            c['files']['probe.py'],c['stockModulePins'],(self.directory/'camera-access').read_bytes().hex(),
            c['files']['camera-access'],c['stockCameraEntrySha256']]
        prep=guest(self.native,'short_prepare_product(bytes.fromhex(%r),%r,bytes.fromhex(%r),%r,%r,bytes.fromhex(%r),%r,%r)'%tuple(blobs))
        h.atomic(self.root/'guest-prepare.json',prep);h.require(all(prep.values()),'PRODUCT_SOAK_CAMERA_PROJECTION_FAILED')
        return prep

    def check(self):
        proof=dict(runtimePid=runtime_owner(self.runtime),guest=guest(self.native,'short_soak_owners()'))
        if self.start_check is None:
            self.start_check=proof;h.atomic(self.root/'product-owner-start.json',proof)
        h.require(proof==self.start_check,'PRODUCT_SOAK_OWNER_CHANGED')

    def restore(self):
        if not self.guest_attempted:return True
        audit=None
        try:
            audit=guest(self.native,'short_soak_audit()');h.atomic(self.root/'guest-audit.json',audit)
        finally:
            result=guest(self.native,'short_restore_product()');h.atomic(self.root/'guest-restored.json',result)
        return all(result.values()) and audit['scopedAvcDenials']==0 and audit['selinuxEnforcing']

    def remove(self):
        if self.directory is None:return False
        target=self.directory;comm=subprocess.check_output(['/bin/ps','-axo','comm='],text=True,timeout=5).splitlines()
        h.require(target.parent==self.root.parent.parent/'.tmp' and target.name.startswith('vs') and not target.is_symlink()
            and self.runtime not in map(Path,comm) and vacant('-t','+D',str(target)),'PRODUCT_SOAK_RUNTIME_IN_USE')
        shutil.rmtree(target)
        return not target.exists() and h.digest(self.stock)==self.stock_pin and not any((self.root/n).exists() for n in ('carla-ego-runtime','camera-access'))

    def stop_check(self,driver,presenter):
        checks=parking(self.native,driver,presenter);overlay=state(self.native)['vehicles']['test']['overlay'];s=(self.native/overlay).stat()
        checks['sameDiskInodeAndDevice']=overlay==self.overlay and (s.st_dev,s.st_ino)==self.disk
        h.atomic(self.root/'owned-stop.json',checks);return all(checks.values())
