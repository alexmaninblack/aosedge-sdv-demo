# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""One-time validation of the exact zipapp; no hooks on requests or clocks."""
import hashlib
import os
from pathlib import Path
import sys


def main(expected):
    assert sys.argv[1:]==['exchange'] and Path('/proc/self/attr/current').read_text().strip().split(':')[2]=='vision_exchange_t','SOAK_DOMAIN_REQUIRED'
    entry=Path('/run/aos-vision-stage-profile/camera-access');info=entry.lstat()
    assert entry.is_file() and not entry.is_symlink() and info.st_uid==0 and info.st_mode&0o777==0o444 and 0<info.st_size<=131072,'SOAK_PAYLOAD_MODE'
    assert hashlib.sha256(entry.read_bytes()).hexdigest()==expected,'SOAK_PAYLOAD_PIN'
    sys.path.insert(0,str(entry))
    from aos_camera_access import __main__ as camera
    from aos_vision_exchange import core,daemon,feature_profile,transport
    assert feature_profile.NATIVE_DISPLAY is True and all(module.__file__.startswith(str(entry)+'/')
        for module in (camera,core,daemon,feature_profile,transport)),'SOAK_PAYLOAD_IMPORT_ORIGIN'
    sys.argv=[str(entry),'--exchange'];os.write(2,b'VXSHORT {"kind":"READY","patchVerified":true}\n')
    return camera.main()
