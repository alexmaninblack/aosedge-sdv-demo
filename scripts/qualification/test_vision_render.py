# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Offline tests only; never connect to a simulator on the development Mac."""
import unittest
from unittest.mock import Mock,patch
from pathlib import Path

import vision_render as r


class RenderContracts(unittest.TestCase):
    def test_native_protocol_fixed_messages(self):
        self.assertEqual(r.pack([0,1,'console_command',[[False],'r.VSync']]),
                         b'\x94\x00\x01\xafconsole_command\x92\x91\xc2\xa7r.VSync')
        for value in (None,False,True,0,127,'a'*31,'b'*32,'c'*256,[1,None,[[1,True]]]):
            data=r.pack(value);self.assertEqual(r.unpack(data),(value,len(data)))

    def test_fragmented_response_is_not_replayed(self):
        data=r.pack([1,1,None,[[1,True]]])
        for n in range(len(data)):
            with self.assertRaises(EOFError):r.unpack(data[:n])
        stream=Mock();stream.recv.side_effect=[data[:3],data[3:]]
        with patch.object(r.socket,'create_connection') as create:
            create.return_value.__enter__.return_value=stream
            self.assertEqual(r.native_rpc('console_command',['ProfileGPU']),[[1,True]])
            stream.sendall.assert_called_once()
            self.assertEqual(create.call_args.args[0],('127.0.0.1',2000))

    def test_other_rpc_and_oversize_denied(self):
        with self.assertRaisesRegex(ValueError,'METHOD_DENIED'):r.native_rpc('apply_control',[])
        with self.assertRaisesRegex(ValueError,'METHOD_DENIED'):r.native_rpc('get_server_version',[])
        with self.assertRaisesRegex(ValueError,'REQUEST_LIMIT'):r.pack('x'*1024)
        with self.assertRaisesRegex(ValueError,'RESPONSE_LIMIT'):r.unpack(b'\xdb\x00\x01\x00\x00')

    def test_independent_profiles_have_recovery_and_diagnostic_label(self):
        phases=r.definitions('render-static')
        self.assertEqual(len(phases),14)
        self.assertFalse(phases[0][1]);self.assertFalse(phases[-1][1])
        diagnostic=[p for p in phases if p[4]['width']!=1280]
        self.assertEqual([p[0] for p in diagnostic],['R10-diagnostic-floor'])
        self.assertTrue(all(set(p[4]['render']) <= set(r.CVARS) for p in phases))
        self.assertEqual(phases[-2][4]['render'],{})
        self.assertTrue(all(p[4]['postprocess'] for p in phases))

    def test_motion_contains_real_180_second_full_resolution_trial(self):
        motion=r.definitions('render-motion')
        soak=[p for p in motion if p[4]['seconds']==180]
        self.assertEqual(len(soak),1)
        self.assertEqual((soak[0][4]['width'],soak[0][4]['height']),(1280,720))

    def test_no_cvar_change_before_independent_baseline(self):
        console=r.Console.__new__(r.Console);console.original=None
        with self.assertRaisesRegex(ValueError,'CHANGE_DENIED'):console.apply(r.TAA)

    def test_restore_reads_back_effective_values(self):
        console=r.Console.__new__(r.Console);console.changed=True
        console.original={k:{'VALUE':'1'} for k in r.CVARS}
        console.send=Mock();console.snapshot=Mock(return_value=console.original)
        self.assertTrue(console.restore());self.assertFalse(console.changed)
        self.assertEqual(console.send.call_count,len(r.CVARS))

    def test_metal_level_is_startup_only_not_a_fake_runtime_change(self):
        self.assertNotIn('rhi.Metal.RuntimeDebugLevel',r.CVARS)
        self.assertIn('rhi.Metal.RuntimeDebugLevel',r.OBSERVED)
        from vision_render_startup import remote_class
        remote=remote_class()({},dict(packageRoot='/package'),root=Path('/Users/test/SDV-Qualification/probe'),validation_off=True)
        step=dict(id='source',kind='restore',args={'owner':'source'},timeout=10)
        with patch('remote_harness.remote',return_value='{"outcome":"PASS","code":"TEST","facts":{}}') as call:
            remote(step,'prepare',dict(runId='test'),'request')
        code=call.call_args.args[1]
        self.assertIn("EXTRA=['-MetalRuntimeDebugLevel=0']",code)
        self.assertIn('finally:host_runtime.simulator_command=original',code)
        self.assertNotIn('setentitlements',code)

    def test_recovery_never_changes_material_quality(self):
        for profile in ('render-recovery-static','render-recovery-motion','render-metal-static','render-metal-motion'):
            for phase in r.definitions(profile):
                self.assertNotIn('r.MaterialQualityLevel',phase[4]['render'])

    def test_feasibility_never_accepts_fallback_or_short_diagnostic(self):
        from vision_feasibility_report import qualify
        row=dict(capture=True,phase='W0-metal-validation-off-geometry',
                 cleanCamera=dict(fps=10),cleanWorld=dict(fps=20,observedSeconds=60),
                 cameraIntervalMs=dict(p95=100),cleanSamples=60,cleanStale=0)
        self.assertTrue(qualify(row)['numericPass'])
        self.assertFalse(qualify(dict(row,phase='T04-reference-repeat'))['numericPass'])
        self.assertFalse(qualify(dict(row,cleanWorld=dict(fps=20,observedSeconds=1)))['numericPass'])
        self.assertFalse(qualify(dict(row,phase='T03d-diagnostic-minimum-lit'))['numericPass'])
        self.assertFalse(qualify(dict(row,phase='R01-reference'))['numericPass'])


if __name__=='__main__':unittest.main()
