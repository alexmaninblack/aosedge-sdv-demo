# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Offline ownership, memory-bound and measurement tests; no simulator launch."""
import ast
from pathlib import Path
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock

import vision_camera as camera


class CameraContracts(unittest.TestCase):
    def test_latest_is_one_slot_and_counts_replacement(self):
        latest=camera.Latest()
        for i in range(100):latest.offer(i)
        self.assertEqual(latest.take(),99)
        self.assertIsNone(latest.take())
        self.assertEqual(latest.counters(),dict(offered=100,replaced=99,taken=1,pending=0,capacity=1))

    def test_quantiles_exclude_nonfinite(self):
        row=camera.distribution([0,10,20,float('nan'),float('inf')])
        self.assertEqual(row['count'],3)
        self.assertEqual(row['median'],10)
        self.assertEqual(row['p95'],19)
        self.assertIsNone(camera.distribution([])['median'])

    def test_pixels_and_identity_are_checked_before_copy(self):
        frame=NS(frame=4,timestamp=.2,width=2,height=1,raw_data=bytes(8))
        self.assertEqual(camera.frame_metadata(frame,2,1)['frame'],4)
        for field,value,code in [('frame',-1,'FRAME'),('timestamp',float('nan'),'TIME'),
                                 ('width',3,'DIMENSIONS'),('raw_data',bytes(9),'BUFFER')]:
            bad=NS(**vars(frame));setattr(bad,field,value)
            with self.assertRaisesRegex(ValueError,'CAMERA_'+code):camera.frame_metadata(bad,2,1)

    def fixture(self):
        world=Mock();world.get_actors.return_value.filter.return_value=[]
        world.get_settings.return_value=NS(synchronous_mode=True,fixed_delta_seconds=.05,no_rendering_mode=False)
        bp=world.get_blueprint_library.return_value.find.return_value
        bp.has_attribute.return_value=True
        sensor=world.spawn_actor.return_value
        sensor.id=42;sensor.attributes={};sensor.destroy.return_value=True
        carla=NS(Transform=lambda p:p,Location=lambda **kw:kw)
        probe=camera.Probe(world,NS(id=8),carla,Path('/unused'),Mock())
        return probe,world,bp,sensor

    def test_camera_is_attached_to_selected_ego_and_destroyed_once(self):
        probe,world,bp,sensor=self.fixture()
        probe.camera(True);probe.camera(True)
        world.spawn_actor.assert_called_once()
        self.assertIs(world.spawn_actor.call_args.kwargs['attach_to'],probe.ego)
        self.assertIn(('role_name',probe.sensor_role),[c.args for c in bp.set_attribute.call_args_list])
        probe.camera(False);probe.camera(False)
        sensor.stop.assert_called_once();sensor.destroy.assert_called_once()
        self.assertIsNone(probe.sensor)
        self.assertEqual(probe.destroyed_ids,{42})
        world.tick.assert_not_called();world.apply_settings.assert_not_called()

    def test_missing_role_prevents_untraceable_spawn(self):
        probe,world,bp,sensor=self.fixture()
        bp.has_attribute.side_effect=lambda name:name!='role_name'
        with self.assertRaisesRegex(ValueError,'CAMERA_ROLE_ATTRIBUTE_REQUIRED'):probe.camera(True)
        world.spawn_actor.assert_not_called();sensor.destroy.assert_not_called()

    def test_destroy_failure_keeps_handle_for_cleanup(self):
        probe,_,_,sensor=self.fixture();probe.camera(True);sensor.destroy.return_value=False
        with self.assertRaisesRegex(ValueError,'OWNED_CAMERA_DESTROY_FAILED'):probe.camera(False)
        self.assertIs(probe.sensor,sensor)

    def test_profile_separates_viewer_cost_and_has_recovery(self):
        self.assertEqual(len(camera.PHASES),6)
        self.assertEqual(camera.PHASES[0][1:],(False,False,False))
        self.assertEqual(camera.PHASES[-1][1:],(False,False,False))
        self.assertEqual(sum(p[3] for p in camera.PHASES),2)

    def test_probe_has_no_clock_or_vehicle_control_calls(self):
        tree=ast.parse(Path(camera.__file__).read_text())
        called={n.func.attr for n in ast.walk(tree) if isinstance(n,ast.Call) and isinstance(n.func,ast.Attribute)}
        self.assertFalse(called & {'tick','wait_for_tick','apply_settings','apply_control','set_autopilot'})

    def test_native_session_is_a_get_not_an_unavailable_product_action(self):
        from vision_campaign import presenter_session
        identity='f4403642-46bd-463c-84ef-2d0896c019ba'
        read=Mock(return_value=dict(sessionId=identity))
        self.assertEqual(presenter_session(read),identity)
        code=read.call_args.args[0]
        ast.parse(code)
        self.assertIn('/api/presenter/operations',code)
        self.assertNotIn('workspace-restore',code)
        self.assertNotIn('data=',code)
        with self.assertRaises(ValueError):presenter_session(lambda _:dict(sessionId='invalid'))

    def test_native_run_name_meets_existing_adapter_contract(self):
        from vision_campaign import native_name
        self.assertEqual(native_name('camera-06'),'native-ui-live-20261029-camera06')
        with self.assertRaisesRegex(ValueError,'CAMERA_NATIVE_NAME_INVALID'):native_name('../other')

    def test_new_observer_waits_for_ego_snapshot_without_ticking(self):
        world=Mock();ego=NS(id=8,is_alive=True)
        empty=NS(frame=0,find=lambda _:None)
        ready=NS(frame=42,find=lambda identity:object() if identity==8 else None)
        world.get_snapshot.side_effect=[empty,ready]
        self.assertIs(camera.initial_snapshot(world,ego,sleep=lambda _:None),ready)
        world.tick.assert_not_called();world.wait_for_tick.assert_not_called()
        world.get_snapshot.side_effect=None;world.get_snapshot.return_value=empty
        clock=Mock(side_effect=[0,6])
        with self.assertRaisesRegex(ValueError,'EGO_NOT_IN_CURRENT_WORLD'):
            camera.initial_snapshot(world,ego,clock=clock,sleep=lambda _:None)

    def test_progress_drains_coalesced_lines_without_another_pipe_event(self):
        from vision_campaign import progress_frames
        pending,rows=progress_frames(b'',b'{"stage":"A"}\n{"stage":"B"}\n{"sta')
        self.assertEqual(rows,[dict(stage='A'),dict(stage='B')])
        pending,rows=progress_frames(pending,b'ge":"C"}\n')
        self.assertEqual((pending,rows),(b'',[dict(stage='C')]))
        with self.assertRaisesRegex(ValueError,'CAMERA_PROGRESS_LIMIT'):progress_frames(b'',b'x'*16384)

    def test_jpeg_sample_cannot_adopt_raw_transition_frame(self):
        self.assertFalse(camera.sample_matches_format(dict(raw=b'raw'),True))
        self.assertTrue(camera.sample_matches_format(dict(raw=b'raw',jpeg=b'jpeg'),True))
        self.assertTrue(camera.sample_matches_format(dict(raw=b'raw'),False))

    def test_optimization_profiles_keep_calibration_and_bracket_reference(self):
        phases=camera.phase_definitions('optimize-static')
        self.assertEqual(len(phases),8)
        self.assertFalse(phases[0][1]);self.assertFalse(phases[-1][1])
        self.assertEqual(phases[1][4],phases[-2][4])
        self.assertTrue(all(d[2] and d[3] for d in phases if d[1]))
        moving=camera.phase_definitions('optimize-motion')
        self.assertTrue(all(d[4]['width']==1280 and d[4]['height']==720 for d in moving))
        with self.assertRaisesRegex(ValueError,'CAMERA_PROFILE_INVALID'):camera.phase_definitions('other')

    def test_resolution_change_recreates_only_owned_camera(self):
        probe,world,bp,sensor=self.fixture()
        probe.profile='optimize-static'
        probe.camera(True)
        reduced=dict(camera.REFERENCE,width=640,height=360,postprocess=False,rayTracing=False)
        probe.camera(True,reduced)
        self.assertEqual(world.spawn_actor.call_count,2)
        sensor.destroy.assert_called_once()
        attributes=[c.args for c in bp.set_attribute.call_args_list]
        for pair in [('image_size_x','640'),('image_size_y','360'),('enable_postprocess_effects','false'),
                     ('use_ray_tracing','false')]:self.assertIn(pair,attributes)
        self.assertEqual((probe.width,probe.height),(640,360))
        world.apply_settings.assert_not_called();world.tick.assert_not_called()

    def test_callback_keeps_original_pixels_during_profile_switch(self):
        probe,_,_,_=self.fixture()
        original=dict(camera.REFERENCE,width=2,height=1)
        probe.jpeg=True
        frame=NS(frame=4,timestamp=.2,width=2,height=1,raw_data=bytes(8))
        probe.camera_profile=dict(camera.REFERENCE,width=640,height=360)
        probe.callback(frame,original)
        row=probe.raw.take()
        self.assertIsNone(probe.error)
        self.assertEqual((row['width'],row['height']),(2,1))
        self.assertEqual(row['cameraProfile'],original)
        self.assertTrue(row['encodeJpeg'])

    def test_profiling_never_reduces_quality_resolution_or_camera_cadence(self):
        from vision_profile import TRACE_PHASES
        static=camera.phase_definitions('profile-static');moving=camera.phase_definitions('profile-motion')
        self.assertEqual(len(static),6);self.assertEqual(len(moving),3)
        self.assertTrue(all(p[4]==camera.REFERENCE for p in static+moving))
        self.assertFalse(static[0][1]);self.assertFalse(static[-1][1])
        self.assertEqual(len(TRACE_PHASES),5)
        self.assertTrue(TRACE_PHASES<={p[0] for p in static+moving})
        probe,world,bp,_=self.fixture();probe.profile='profile-static';probe.camera(True)
        names={c.args[0] for c in bp.set_attribute.call_args_list}
        self.assertNotIn('enable_postprocess_effects',names);self.assertNotIn('use_ray_tracing',names)

    def test_profile_cpu_units_and_pid_reset_are_honest(self):
        from vision_profile import cpu_delta,category
        self.assertEqual(cpu_delta(2,3,2),50.)
        self.assertEqual(cpu_delta(2,6,2),200.)
        self.assertIsNone(cpu_delta(3,2,2));self.assertIsNone(cpu_delta(2,3,0))
        self.assertEqual(category('CarlaUnreal','',5,10),'carla')
        self.assertEqual(category('Python','ignored secret text',5,5),'measurement')
        self.assertEqual(category('xctrace','',5,12),'profiler')

    def test_vm_and_gpu_counters_keep_units_without_inventing_utilization(self):
        from vision_profile import vm_counters,accelerator_statistics
        v=vm_counters('Mach Virtual Memory Statistics: (page size of 16384 bytes)\nPages free: 10.\nSwapouts: 2.\n')
        self.assertEqual(v,dict(pageSize=16384,counters={'Pages free':10,'Swapouts':2}))
        gpu=accelerator_statistics([{'PerformanceStatistics':{'Device Utilization %':97,'name':'hidden','other':2}}])
        self.assertEqual(gpu,[{'Device Utilization %':97}])

    def test_trace_union_never_double_counts_concurrent_gpu_work(self):
        from vision_profile_export import union_seconds
        self.assertEqual(union_seconds([(0,1),(.5,2),(4,6)],5),3.)
        self.assertEqual(union_seconds([(-1,.5),(.5,1)],1),1.)

    def test_gpu_trace_parser_resolves_references_and_checks_time_domain(self):
        import io
        from vision_profile_export import parse_table
        xml=b'''<table><schema><col><mnemonic>start</mnemonic></col><col><mnemonic>duration</mnemonic></col><col><mnemonic>process</mnemonic></col><col><mnemonic>event-label</mnemonic></col><col><mnemonic>channel-name</mnemonic></col></schema>
        <row><time>0</time><duration>600000000</duration><process id="1" fmt="CarlaUnreal (42)"><pid>42</pid></process><string>GPU Execution 1</string><string>Compute</string></row>
        <row><time>400000000</time><duration>500000000</duration><process ref="1"/><string>Named BasePass encoder</string><string>Fragment</string></row></table>'''
        result=parse_table(io.BytesIO(xml),'metal-gpu-intervals',1.,{42})
        self.assertTrue(result['timingValid']);self.assertEqual(result['busyPercent'],90.)
        self.assertEqual(result['processBusySeconds'],{'carla':.9})
        self.assertEqual(result['hardwareExecutionRows'],2)
        self.assertEqual(result['coveredSpanBusyPercent'],100.)
        bad=xml.replace(b'600000000',b'6000000000')
        result=parse_table(io.BytesIO(bad),'metal-gpu-intervals',1.,{42})
        self.assertFalse(result['timingValid']);self.assertIsNone(result['busyPercent'])


if __name__=='__main__':unittest.main()
