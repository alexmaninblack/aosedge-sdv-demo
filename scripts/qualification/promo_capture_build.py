#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Compile the windowless capture app; signing is an explicit M1-only option."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import plistlib
import re
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'distribution'))
from build_scratch import directory, safe

BUNDLE = 'org.aosedge.sdv.qualification.promo-capture'
APP = 'AosEdge Promo Capture.app'
EXECUTABLE = 'PromoCapture'


def build(workspace, output, identity=None):
    os.umask(0o077)
    workspace, output = safe(workspace), safe(output)
    if output.exists() or not output.parent.is_dir():
        raise ValueError('NEW_CAPTURE_BUILD_OUTPUT_REQUIRED')
    if identity is not None and not re.fullmatch('[A-F0-9]{40}', identity):
        raise ValueError('EXACT_CAPTURE_SIGNER_REQUIRED')
    source = HERE / 'native/PromoCapture.swift'
    source_pin = hashlib.sha256(source.read_bytes()).hexdigest()
    with directory(workspace) as scratch:
        app = scratch / APP
        (app / 'Contents/MacOS').mkdir(parents=True)
        info = dict(CFBundleIdentifier=BUNDLE, CFBundleExecutable=EXECUTABLE,
                    CFBundleName='AosEdge Promo Capture', CFBundleDisplayName='AosEdge Promo Capture',
                    CFBundlePackageType='APPL', CFBundleVersion='1',
                    CFBundleShortVersionString='0.1.0', LSMinimumSystemVersion='26.0',
                    LSBackgroundOnly=True, NSHighResolutionCapable=True,
                    NSScreenCaptureUsageDescription='Record the unchanged demo display for authorized promotion capture.')
        (app / 'Contents/Info.plist').write_bytes(plistlib.dumps(info))
        policy = scratch / 'offline.sb'
        policy.write_text('(version 1)\n(allow default)\n(deny network*)\n')
        binary = app / 'Contents/MacOS' / EXECUTABLE
        command = ['/usr/bin/sandbox-exec', '-f', str(policy), '/usr/bin/xcrun', 'swiftc',
                   '-parse-as-library', '-O', '-target', 'arm64-apple-macos26.0',
                   '-module-cache-path', str(scratch / 'swift-cache'), str(source),
                   '-o', str(binary), '-framework', 'AppKit', '-framework', 'ScreenCaptureKit',
                   '-framework', 'AVFoundation', '-framework', 'CoreMedia',
                   '-framework', 'ApplicationServices', '-framework', 'Vision', '-framework', 'CoreImage']
        result = subprocess.run(command, capture_output=True, text=True, timeout=180)
        if result.returncode:
            # Compiler diagnostics contain source only, never runtime/credential inputs.
            print(result.stderr[-12000:], file=sys.stderr)
            raise ValueError('CAPTURE_COMPILE_FAILED')
        architecture = subprocess.check_output(['/usr/bin/lipo', '-archs', str(binary)], text=True).strip()
        if architecture != 'arm64':
            raise ValueError('CAPTURE_ARCHITECTURE_INVALID')
        if hashlib.sha256(source.read_bytes()).hexdigest() != source_pin:
            raise ValueError('CAPTURE_SOURCE_CHANGED')
        if identity:
            subprocess.run(['/usr/bin/codesign', '--force', '--sign', identity, str(app)],
                           check=True, capture_output=True, timeout=30)
            subprocess.run(['/usr/bin/codesign', '--verify', '--strict', '--deep', str(app)],
                           check=True, capture_output=True, timeout=15)
        # Atomic promotion is on the selected workspace filesystem.
        if output.parent.stat().st_dev != scratch.stat().st_dev:
            raise ValueError('CAPTURE_OUTPUT_VOLUME_CHANGED')
        output.mkdir(mode=0o700)
        app.rename(output / APP)
        receipt = dict(status='SIGNED_NOT_CAPTURE_QUALIFIED' if identity else 'COMPILED_NOT_SIGNED',
                       sourceSha256=source_pin, bundleId=BUNDLE, architecture=architecture,
                       executableSha256=hashlib.sha256((output / APP / 'Contents/MacOS' / EXECUTABLE).read_bytes()).hexdigest(),
                       signatureIdentity=identity, backgroundOnly=True, productPayloadChanged=False)
        (output / 'build-receipt.json').write_text(json.dumps(receipt, indent=2) + '\n')
    return receipt


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--workspace', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--identity', help='Already authorized M1 codesigning identity fingerprint')
    args = p.parse_args()
    print(json.dumps(build(args.workspace, args.output, args.identity)))


if __name__ == '__main__':
    main()
