# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
import copy
from pathlib import Path
import runpy
import unittest


class RecoveryBoundaryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        here=Path(__file__).parent
        cls.host=runpy.run_path(str(here/'vision_catalog_recovery.py'))
        cls.guest=runpy.run_path(str(here/'vision_catalog_recovery_guest.py'))
        cls.automatic=runpy.run_path(str(here/'vision_automatic_delivery_cloud.py'))

    def test_isolation_changes_only_the_exact_owned_network_flag(self):
        identity=self.host['VM'];command=['qemu','-uuid',identity,'-netdev','user,id=aosnet,restrict=off,hostfwd=tcp:127.0.0.1:10022-10.0.0.100:22']
        before=list(command);isolated=self.host['isolated_command'](command,identity)
        self.assertEqual(command,before);self.assertEqual(isolated[:-1],before[:-1]);self.assertEqual(isolated[-1],before[-1].replace('restrict=off','restrict=on'))
        for wrong in ('foreign',''):
            with self.assertRaises(ValueError):self.host['isolated_command'](command,wrong)
        command[-1]+=',hostfwd=tcp:0.0.0.0:8080-:80'
        with self.assertRaises(ValueError):self.host['isolated_command'](command,identity)

    def test_preinstalled_factory_is_not_a_downloaded_catalog_item(self):
        v=dict(rootfsVersion='6.1.1-vision-camera.5',enforcing=True,readOnlyRoot=True,rootCatalog=[],nativeRoot=dict(
            version='6.1.1-vision-camera.5',preinstalled=True,manifestDigest='',itemId='aos-vision-vm-1.0.0-main-qemuarm64-rootfs',subjectId='aos-vision-vm-main'))
        self.assertTrue(self.guest['restored_baseline'](v))
        for key,value in (('preinstalled',False),('manifestDigest','sha256:'+'0'*64),('itemId','foreign'),('version','6.1.1-vision-camera.6')):
            changed=copy.deepcopy(v);changed['nativeRoot'][key]=value
            self.assertFalse(self.guest['restored_baseline'](changed))
        for key in ('enforcing','readOnlyRoot'):
            changed=copy.deepcopy(v);changed[key]=False;self.assertFalse(self.guest['restored_baseline'](changed))

    def test_automatic_reentry_requires_exact_offline_identity(self):
        module=self.automatic;expected=dict(nodeId='same-node')
        value=dict(id=module['UNIT'],system_uid=module['HARDWARE'],status='provisioned',online_status='Offline',
            unit_sets=[module['GROUP']],nodes=[dict(id='same-node',node_id=module['HARDWARE'])])
        module['binding'](value,expected,[module['GROUP']])
        for key,new in (('id','foreign'),('system_uid','foreign'),('status','new'),('online_status','Online'),('unit_sets',[])):
            changed=copy.deepcopy(value);changed[key]=new
            with self.assertRaises(ValueError):module['binding'](changed,expected,[module['GROUP']])


if __name__=='__main__':unittest.main()
