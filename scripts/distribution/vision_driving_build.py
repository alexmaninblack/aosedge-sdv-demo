#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Compile the separate native Vision composition on the selected SSD only."""
import importlib.util
import json
from pathlib import Path
import plistlib
import subprocess

from build_scratch import directory
from native_bundle import sha256


def build(gateway,output):
    gateway=Path(gateway).resolve();output=Path(output).absolute()
    if output.exists() or not output.parent.is_dir() or output.parent.stat().st_dev!=gateway.stat().st_dev:
        raise ValueError('VISION_DRIVING_NEW_SAME_VOLUME_OUTPUT_REQUIRED')
    selector=gateway/'tools/native_ui_sources.py'
    spec=importlib.util.spec_from_file_location('vision_native_sources',selector)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    sources=module.sources(gateway,'vision');hashes={str(p):sha256(p) for p in [selector,*sources]}
    with directory(output.parent) as scratch:
        app=scratch/'DrivingControlVision.app';(app/'Contents/MacOS').mkdir(parents=True)
        binary=app/'Contents/MacOS/VisionDrivingControl'
        (app/'Contents/Info.plist').write_bytes(plistlib.dumps(dict(CFBundleIdentifier='org.aosedge.sdvlab.driving-control.vision',
            CFBundleName='Driving Control Vision',CFBundleDisplayName='Driving Control Vision',CFBundleExecutable='VisionDrivingControl',
            CFBundlePackageType='APPL',CFBundleVersion='1',CFBundleShortVersionString='0.1.0',LSMinimumSystemVersion='26.0',NSHighResolutionCapable=True)))
        policy=scratch/'offline.sb';policy.write_text('(version 1)\n(allow default)\n(deny network*)\n')
        command=['/usr/bin/sandbox-exec','-f',str(policy),'/usr/bin/xcrun','swiftc','-O','-target','arm64-apple-macos26.0',
            '-module-cache-path',str(scratch/'cache'),*map(str,sources),'-o',str(binary),'-framework','AppKit']
        result=subprocess.run(command,capture_output=True,text=True,timeout=120)
        if result.returncode:raise ValueError('VISION_NATIVE_COMPILE_FAILED: '+result.stderr[-4000:])
        if any(sha256(Path(p))!=pin for p,pin in hashes.items()):raise ValueError('VISION_NATIVE_SOURCE_CHANGED')
        output.mkdir(mode=0o700);app.rename(output/app.name)
        receipt=dict(outcome='COMPILED_NOT_SIGNED_OR_LIVE_QUALIFIED',profile='vision',inputHashes=hashes,
            binarySha256=sha256(output/app.name/'Contents/MacOS/VisionDrivingControl'),network='denied',healthPackageChanged=False)
        (output/'receipt.json').write_text(json.dumps(receipt,indent=2)+'\n')
        return receipt
