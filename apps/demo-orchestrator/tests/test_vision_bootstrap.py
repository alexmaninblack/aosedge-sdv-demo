# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Hermetic signed-catalog fixtures; no signature, image or live-VM claim."""
import hashlib
import json
from pathlib import Path
import plistlib
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from aosedge_demo_orchestrator import vision_bootstrap as v
from aosedge_demo_orchestrator.environment import EnvironmentService,EnvironmentError
from aosedge_demo_orchestrator.images import ImageError

BASE='a'*64


class BootstrapTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name).resolve();self.bundle=self.root/'Vision.bundle'
        self.resources=self.bundle/'Contents/Resources';self.resources.mkdir(parents=True)
        (self.bundle/'Contents/Info.plist').write_bytes(plistlib.dumps(dict(CFBundleIdentifier=v.IDENTIFIER,CFBundlePackageType='BNDL')))
        entries={'images/main-qemuarm64.img':b'unit-image-not-a-VM',
                 'camera-access/payload.tar':b'unit-payload',
                 'tooling/aosedge-sdv-demo/apps/demo-orchestrator/src/aosedge_demo_orchestrator/vision_bootstrap.py':b'# unit fixture\n',
                 'tooling/aosedge-sdv-demo/config/fixture.json':b'{}'}
        files=[]
        for name,raw in entries.items():
            path=self.resources/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(raw);path.chmod(0o444)
            files.append(dict(path=name,bytes=len(raw),sha256=hashlib.sha256(raw).hexdigest()))
        self.manifest=dict(schemaVersion=1,kind='signed-vision-bootstrap',profile=v.PROFILE,bundleIdentifier=v.IDENTIFIER,
            teamIdentifier=v.TEAM,baseProgramManifestSha256=BASE,sources=dict(integration='a'*40,platform='b'*40),
            factory=dict(files[0],version=v.VERSION,architecture='main-qemuarm64',format='raw',unitModel=v.MODEL,
                         nodeType=v.NODE_TYPE,componentType=v.COMPONENT),cameraPayload=dict(files[1],version='0.1.0'),files=files)
        self.save()
        self.sig=patch.object(v,'_signature');self.signature=self.sig.start();self.addCleanup(self.sig.stop)

    def save(self):
        p=self.resources/'bootstrap.json'
        if p.exists():p.chmod(0o644)
        p.write_text(json.dumps(self.manifest));p.chmod(0o444)

    def test_verified_catalog_exposes_only_exact_vision_selector(self):
        checked=v.verify(self.bundle,BASE)
        base=SimpleNamespace(**{n:self.root/n for n in ('root','workspace','project','input_root','input_project')})
        catalog=v.SignedVisionCatalog(checked,base)
        self.assertEqual(v.COMPONENT,self.manifest['factory']['componentType'])
        self.assertEqual(v.VM_PROFILE,catalog.resolve(v.SELECTOR).runtime_profile)
        self.assertEqual(base.input_root,catalog.input_root)
        self.assertEqual(v.NODE_TYPE,catalog.unit_configuration['nodes'][0]['nodeType'])
        for selector in ('latest','6.1.1-maninblack.42/main-qemuarm64',None):
            with self.assertRaises(ImageError):catalog.resolve(selector)
        with self.assertRaises(ImageError):catalog.resolve(v.SELECTOR,self.resources/'images/main-qemuarm64.img')
        with self.assertRaises(ImageError):catalog.component_support('anything')
        self.signature.assert_called_once_with(self.bundle)

    def test_main_environment_cannot_adopt_vision_input(self):
        checked=v.verify(self.bundle,BASE)
        base=SimpleNamespace(**{n:self.root/n for n in ('root','workspace','project','input_root','input_project')})
        catalog=v.SignedVisionCatalog(checked,base)
        with self.assertRaisesRegex(EnvironmentError,'PROFILE_BINDING'):
            EnvironmentService(self.root,catalog=catalog,qemu_img='unused')
        env=EnvironmentService(self.root,catalog=catalog,qemu_img='unused',vm_profile=v.VM_PROFILE)
        self.assertEqual(v.VM_PROFILE,env.vm_profile)

    def test_foreign_program_or_bundle_identity_fail_closed(self):
        with self.assertRaisesRegex(ImageError,'BASE_PROGRAM'):v.verify(self.bundle,'b'*64)
        for key,value in (('profile','main'),('teamIdentifier','OTHERTEAM00'),('bundleIdentifier','main.setup')):
            previous=self.manifest[key];self.manifest[key]=value;self.save()
            with self.assertRaises(ImageError):v.verify(self.bundle,BASE)
            self.manifest[key]=previous

    def test_image_successor_is_distinct_and_retains_all_previous_instances(self):
        contract=json.loads((Path(__file__).resolve().parents[3]/'contracts/vision-vm/bootstrap.v1.json').read_bytes())
        self.assertEqual(contract['nativeInstanceName'],v.INSTANCE_NAME)
        self.assertEqual(contract['verificationSetTitle'],v.SET_TITLE)
        self.assertEqual(contract['factoryVersion'],v.VERSION)
        self.assertEqual(tuple(contract['retainedInstanceNames']),v.RETAINED_INSTANCE_NAMES)
        self.assertIn('SDV-Vision-Camera-Lab-Data',v.RETAINED_INSTANCE_NAMES)
        self.assertNotIn(v.INSTANCE_NAME,v.RETAINED_INSTANCE_NAMES)
        self.manifest['factory']['version']='6.1.1-vision-camera.2';self.save()
        with self.assertRaisesRegex(ImageError,'FACTORY_PROFILE'):v.verify(self.bundle,BASE)

    def test_vdp_model_or_component_are_not_vision_bootstrap(self):
        for key,value in (('componentType','aos-vm-1.0.0-main-qemuarm64-vehicle-data-provider'),
                          ('unitModel',{'name':'aos-vm','version':'1.0.0'}),('nodeType','aos-vm-main')):
            previous=self.manifest['factory'][key];self.manifest['factory'][key]=value;self.save()
            with self.assertRaisesRegex(ImageError,'FACTORY_PROFILE'):v.verify(self.bundle,BASE)
            self.manifest['factory'][key]=previous

    def test_changed_source_or_unsigned_extra_file_are_rejected(self):
        source=self.resources/self.manifest['files'][2]['path'];source.chmod(0o644);source.write_bytes(b'changed');source.chmod(0o444)
        with self.assertRaises(ImageError):v.verify(self.bundle,BASE)

    def test_verified_handle_detects_subsequent_change(self):
        checked=v.verify(self.bundle,BASE)
        p=self.resources/'camera-access/payload.tar';p.chmod(0o644);p.write_bytes(b'changed');p.chmod(0o444)
        with self.assertRaisesRegex(ImageError,'CHANGED'):checked.unchanged()

    def test_undeclared_resource_and_path_escape_and_link_are_rejected(self):
        (self.resources/'extra.json').write_text('{}')
        with self.assertRaisesRegex(ImageError,'UNDECLARED'):v.verify(self.bundle,BASE)
        for path in ('../image','/image','a/../b','a\\b','a//b'):
            with self.assertRaises(ImageError):v.resource(self.resources,path)
        link=self.resources/'linked';link.symlink_to(self.root)
        with self.assertRaises(ImageError):v.resource(self.resources,'linked/file')

    def test_signature_failure_is_not_an_ad_hoc_fallback(self):
        self.signature.side_effect=ImageError('VISION_BOOTSTRAP_SIGNATURE_INVALID')
        with self.assertRaisesRegex(ImageError,'SIGNATURE_INVALID'):v.verify(self.bundle,BASE)

    def test_codesign_receives_inline_requirement_not_a_filename(self):
        self.sig.stop()
        signed=SimpleNamespace(returncode=0,stdout='',stderr='Identifier='+v.IDENTIFIER+'\nTeamIdentifier='+v.TEAM+'\nAuthority=Apple Development: fixture\n')
        with patch.object(v.subprocess,'run',return_value=signed) as run:
            v._signature(self.bundle)
        arguments=run.call_args_list[0].args[0]
        self.assertTrue(arguments[arguments.index('-R')+1].startswith('=identifier '))

    def host_extension(self):
        descriptor=dict(schemaVersion=1,kind='signed-vision-ingress-host',profile=v.PROFILE,
            baseProgramManifestSha256=BASE,rootfsVersion='6.1.1-vision-camera.5',cameraVersion='0.1.1',
            sources=dict(integration='a'*40,platform='c'*40,gateway='d'*40),
            assets=dict(runtime=v.HOST_RUNTIME,runner=v.HOST_RUNNER))
        files={v.HOST_DESCRIPTOR:json.dumps(descriptor).encode(),v.HOST_RUNTIME:b'unit-native-fixture',
            v.HOST_RUNNER:b'# runner',v.HOST_PREFIX+'tools/run_m5.py':b'# helper',
            v.HOST_PREFIX+'tools/behavior_agent_controller.py':b'# controller',
            v.HOST_PREFIX+'native/lib/libssl.3.dylib':b'unit-lib',
            v.HOST_PREFIX+'native/lib/libcrypto.3.dylib':b'unit-lib'}
        for name,raw in files.items():
            path=self.resources/name;path.parent.mkdir(parents=True,exist_ok=True)
            path.write_bytes(raw);path.chmod(0o555 if name==v.HOST_RUNTIME else 0o444)
            self.manifest['files'].append(dict(path=name,bytes=len(raw),sha256=hashlib.sha256(raw).hexdigest()))
        self.save();return descriptor

    def test_closed_host_extension_keeps_manufacturing_provenance(self):
        old=v.verify(self.bundle,BASE);self.assertEqual(v._host_assets(old),{})
        self.host_extension();checked=v.verify(self.bundle,BASE)
        assets=v._host_assets(checked)
        self.assertEqual(assets,dict(runtime=self.resources/v.HOST_RUNTIME,runner=self.resources/v.HOST_RUNNER))
        self.assertEqual(checked.platform_revision,'b'*40)
        self.assertEqual(checked.image.version,'6.1.1-vision-camera.5')

    def test_only_a_verified_services_descriptor_grants_the_two_exchange_scopes(self):
        base=SimpleNamespace(**{n:self.root/n for n in ('root','workspace','project','input_root','input_project')})
        descriptor=self.host_extension()
        self.assertEqual(v.SignedVisionCatalog(v.verify(self.bundle,BASE),base).vision_exchange_scopes,())
        descriptor.update(kind='signed-vision-services-host',rootfsVersion='6.1.1-vision-camera.6',cameraVersion='0.1.2',exchangeScopes=['vision-context-read','vision-assessment-publish'])
        descriptor['sources']['services']='e'*40
        def replace():
            raw=json.dumps(descriptor).encode();path=self.resources/v.HOST_DESCRIPTOR;path.chmod(0o644);path.write_bytes(raw);path.chmod(0o444)
            row=next(row for row in self.manifest['files'] if row['path']==v.HOST_DESCRIPTOR);row.update(bytes=len(raw),sha256=hashlib.sha256(raw).hexdigest());self.save()
        replace();catalog=v.SignedVisionCatalog(v.verify(self.bundle,BASE),base)
        self.assertEqual(catalog.vision_exchange_scopes,('vision-context-read','vision-assessment-publish'))
        self.assertEqual(catalog.resolve(v.SELECTOR).version,v.VERSION)
        descriptor['exchangeScopes'].append('control');replace()
        with self.assertRaisesRegex(ImageError,'HOST_EXCHANGE_SCOPE'):v.verify(self.bundle,BASE)

    def test_host_extension_cannot_select_an_arbitrary_runtime(self):
        descriptor=self.host_extension();descriptor['assets']['runtime']='tooling/other'
        path=self.resources/v.HOST_DESCRIPTOR;raw=json.dumps(descriptor).encode()
        path.chmod(0o644);path.write_bytes(raw);path.chmod(0o444)
        row=next(vv for vv in self.manifest['files'] if vv['path']==v.HOST_DESCRIPTOR)
        row.update(bytes=len(raw),sha256=hashlib.sha256(raw).hexdigest());self.save()
        with self.assertRaisesRegex(ImageError,'HOST_DESCRIPTOR_INVALID'):v.verify(self.bundle,BASE)

    def test_native_display_requires_its_sealed_composition_and_exact_contract(self):
        descriptor=self.host_extension()
        base=SimpleNamespace(**{n:self.root/n for n in ('root','workspace','project','input_root','input_project')})
        self.assertFalse(v.SignedVisionCatalog(v.verify(self.bundle,BASE),base).vision_native_display)
        raw=b'{"unit":"native display contract fixture"}'
        additions={v.HOST_VISION_KEYBOARD:b'fixture executable',v.HOST_VISION_APP+'/Contents/Info.plist':plistlib.dumps(dict(
            CFBundleIdentifier='org.aosedge.sdvlab.driving-control.vision',CFBundleExecutable='VisionDrivingControl')),
            v.HOST_PREFIX+'tools/native_vision_feed.py':b'# fixture feed',
            'tooling/aosedge-sdv-demo/contracts/vision-vm/native-display.v1.json':raw}
        for name,data in additions.items():
            path=self.resources/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(data);path.chmod(0o555 if name==v.HOST_VISION_KEYBOARD else 0o444)
            self.manifest['files'].append(dict(path=name,bytes=len(data),sha256=hashlib.sha256(data).hexdigest()))
        descriptor.update(kind='signed-vision-display-host',rootfsVersion='6.1.1-vision-camera.6',cameraVersion='0.1.3',
            exchangeScopes=['vision-context-read','vision-assessment-publish'],nativeDisplayContractSha256=hashlib.sha256(raw).hexdigest())
        descriptor['sources']['services']='e'*40
        descriptor['assets'].update(keyboard=v.HOST_VISION_KEYBOARD,**{'keyboard-app':v.HOST_VISION_APP})
        def replace():
            raw=json.dumps(descriptor).encode();p=self.resources/v.HOST_DESCRIPTOR;p.chmod(0o644);p.write_bytes(raw);p.chmod(0o444)
            row=next(r for r in self.manifest['files'] if r['path']==v.HOST_DESCRIPTOR);row.update(bytes=len(raw),sha256=hashlib.sha256(raw).hexdigest());self.save()
        replace();catalog=v.SignedVisionCatalog(v.verify(self.bundle,BASE),base)
        self.assertTrue(catalog.vision_native_display);self.assertEqual(catalog.source_assets()['keyboard'],self.resources/v.HOST_VISION_KEYBOARD)
        self.assertEqual(catalog.vision_exchange_scopes,('vision-context-read','vision-assessment-publish'))
        descriptor['nativeDisplayContractSha256']='f'*64;replace()
        with self.assertRaisesRegex(ImageError,'NATIVE_DISPLAY_CONTRACT'):v.verify(self.bundle,BASE)

    def test_host_resources_without_the_closed_descriptor_fail(self):
        self.host_extension()
        (self.resources/v.HOST_DESCRIPTOR).unlink()
        self.manifest['files']=[row for row in self.manifest['files'] if row['path']!=v.HOST_DESCRIPTOR];self.save()
        with self.assertRaisesRegex(ImageError,'HOST_DESCRIPTOR_MISSING'):v.verify(self.bundle,BASE)


if __name__=='__main__':unittest.main()
