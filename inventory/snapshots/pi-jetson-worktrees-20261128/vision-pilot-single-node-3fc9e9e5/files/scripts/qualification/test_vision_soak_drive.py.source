# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, call, patch

import remote_harness as h
import vision_soak_drive as d


def frame(i, speed=2, brake=0, mode='AUTOPILOT'):
    return dict(frameId=i, egoActorId=7, resetGeneration=0, activeMode=mode, speedKmh=speed, brake=brake)


def vision(i, age=350):
    return dict(state='AVAILABLE', reason='CURRENT', frame=i, captureAgeMs=age)


RED = d.Signal(12, 'Red')
GREEN = d.Signal(12, 'Green')


class DriveGateTests(unittest.TestCase):
    def test_red_wait_does_not_consume_the_post_green_window(self):
        g = d.DriveGate(0)
        self.assertFalse(g.observe(1, frame(10, 0, 1), RED, vision(10)))
        for i in range(2, 25):
            self.assertFalse(g.observe(i, frame(10+i, 0, 1), RED, vision(10+i)))
        self.assertEqual(g.phase, 'WAIT_GREEN')
        self.assertEqual((g.moving, g.fresh_moving), (0, 0))
        self.assertFalse(g.observe(25, frame(35, 0, 1), GREEN, vision(35)))
        for i in range(10):
            self.assertFalse(g.observe(26+.5*i, frame(36+i), None, vision(36+i, 1000)))
        self.assertFalse(g.observe(55.9, frame(50), None, vision(50)))
        self.assertTrue(g.observe(56, frame(51), None, vision(51)))
        self.assertEqual((g.red_stops, g.green_signals, g.red_wait), (1, 1, 24))

    def test_red_after_initial_motion_requires_new_post_green_proof(self):
        g = d.DriveGate(0)
        for i in range(1, 13):g.observe(i, frame(i), None, vision(i))
        self.assertEqual(g.fresh_moving, 12)
        g.observe(13, frame(13, 0, 1), RED, vision(13))
        self.assertEqual(g.fresh_moving, 0)
        g.observe(36, frame(36, 0, 1), GREEN, vision(36))
        with self.assertRaisesRegex(h.Error, 'NO_MOTION_AFTER_GREEN'):
            g.observe(51, frame(51, 0, 0), None, vision(51))

    def test_unconfirmed_stop_never_extends_the_motion_deadline(self):
        for signal, brake in ((None, 1), (d.Signal(12, 'Yellow'), 1), (RED, 0)):
            with self.subTest(signal=signal, brake=brake):
                g = d.DriveGate(0)
                g.observe(1, frame(1, 0, brake), signal, vision(1))
                with self.assertRaisesRegex(h.Error, 'ACTUAL_MOTION_NOT_CONFIRMED'):
                    g.observe(15, frame(15, 0, brake), signal, vision(15))

    def test_only_green_from_the_same_signal_can_release_the_hold(self):
        g = d.DriveGate(0)
        g.observe(1, frame(1, 0, 1), RED, vision(1))
        g.observe(3, frame(3, 0, 1), d.Signal(13, 'Green'), vision(3))
        self.assertEqual(g.phase, 'WAIT_GREEN')
        with self.assertRaisesRegex(h.Error, 'MOVED_WITHOUT_CONFIRMED_GREEN'):
            g.observe(4, frame(4), None, vision(4))

    def test_green_wait_is_cumulative_and_bounded(self):
        g = d.DriveGate(0)
        g.observe(1, frame(1, 0, 1), RED, {})
        g.observe(41, frame(41, 0, 1), GREEN, {})
        g.observe(42, frame(42), None, {})
        g.observe(45, frame(45, 0, 1), RED, {})
        with self.assertRaisesRegex(h.Error, 'GREEN_WAIT_EXPIRED'):
            g.observe(65, frame(65, 0, 1), GREEN, {})

    def test_motion_does_not_pass_with_old_duplicate_or_stationary_analysis(self):
        g = d.DriveGate(0)
        g.observe(1, frame(1, 0, 1), RED, vision(1))
        g.observe(3, frame(3, 0, 1), GREEN, vision(3))
        for i in range(4, 16):
            g.observe(i, frame(i), None, vision(i, 1000.001) if i%2 else vision(3))
        for i in range(16, 30):
            g.observe(i, frame(i, 0), None, vision(i))
        with self.assertRaisesRegex(h.Error, 'FRESH_MOVING_ANALYSIS_NOT_CONFIRMED'):
            g.observe(34, frame(34, 0), None, vision(34))
        self.assertEqual((g.moving, g.fresh_moving), (12, 0))

    def test_red_does_not_mask_autopilot_loss(self):
        g = d.DriveGate(0)
        g.observe(1, frame(1, 0, 1), RED, vision(1))
        with self.assertRaisesRegex(h.Error, 'MODE_CHANGED'):
            g.observe(2, frame(2, 0, 1, 'SAFE_STOP'), RED, vision(2))

    def test_pre_movement_capture_cannot_count_even_if_within_age_limit(self):
        g = d.DriveGate(0)
        g.observe(1, frame(90, 0, 1), RED, vision(80))
        g.observe(25, frame(100, 0, 1), GREEN, vision(85))
        for i in range(12):g.observe(26+i*.5, frame(110+i), None, vision(90+i))
        self.assertEqual((g.moving,g.fresh_moving),(12,0))

    def test_non_red_path_still_uses_thirty_seconds_and_ten_moving_results(self):
        g = d.DriveGate(0)
        for i in range(1, 11):self.assertFalse(g.observe(i, frame(i), None, vision(i)))
        self.assertFalse(g.observe(30.9, frame(31), None, vision(31)))
        self.assertTrue(g.observe(31, frame(32), None, vision(32)))


class TrafficReaderTests(unittest.TestCase):
    def setUp(self):
        self.reader = d.CarlaSignalReader.__new__(d.CarlaSignalReader)
        self.world = self.reader.world = Mock()
        self.ego = Mock()
        self.light = Mock(id=12, type_id='traffic.traffic_light')
        self.light.get_state.return_value = 'TrafficLightState.Red'
        self.ego.is_at_traffic_light.return_value = True
        self.ego.get_traffic_light.return_value = self.light
        self.ego.get_control.return_value = NS(throttle=0., brake=1.)
        self.world.get_actor.side_effect = {7:self.ego,12:self.light}.get
        snapshot = Mock(frame=101)
        snapshot.find.return_value.get_velocity.return_value = NS(x=0., y=0., z=0.)
        self.world.get_snapshot.return_value = snapshot

    def test_reads_actual_red_and_resolves_tracked_green_even_when_ego_loses_light(self):
        self.assertEqual(self.reader.read(frame(100, 0, 1), None), RED)
        self.ego.is_at_traffic_light.return_value = False
        self.light.get_state.return_value = 'TrafficLightState.Green'
        self.assertIsNone(self.reader.read(frame(100, 0, 1), None))
        self.assertEqual(self.reader.read(frame(100, 0, 1), 12), GREEN)

    def test_no_red_credit_for_uncorrelated_snapshot_or_throttle(self):
        self.assertIsNone(self.reader.read(frame(97, 0, 1), None))
        self.ego.get_control.return_value = NS(throttle=.6, brake=1.)
        self.assertIsNone(self.reader.read(frame(100, 0, 1), None))
        self.ego.get_control.return_value = NS(throttle=0., brake=1.)
        self.world.get_snapshot.side_effect = [self.world.get_snapshot.return_value, NS(frame=102)]
        self.assertIsNone(self.reader.read(frame(100, 0, 1), None))


class ControlledSceneTests(unittest.TestCase):
    @staticmethod
    def stop_waypoint(*, road=2, lane=-2, distance=1.):
        p=Mock();p.distance.return_value=distance
        return NS(road_id=road,lane_id=lane,transform=NS(location=p))

    def world(self, *, light_id=14, extra_actor=False, wrong_lane=False, wrong_map=False):
        world=Mock();road=world.get_map.return_value
        world.get_snapshot.return_value=NS(frame=101,find=lambda actor:object() if actor==7 else None)
        road.name='Carla/Maps/Town03' if wrong_map else 'Carla/Maps/Town10HD_Opt'
        road.get_waypoint.return_value=NS(road_id=2,lane_id=-2)
        light=Mock(id=light_id,type_id='traffic.traffic_light')
        other=Mock(id=14 if light_id!=14 else 15,type_id='traffic.traffic_light')
        light.get_stop_waypoints.return_value=[self.stop_waypoint(lane=-1 if wrong_lane else -2)]
        other.get_stop_waypoints.return_value=[self.stop_waypoint(distance=16.)]
        color=['Yellow'];frozen=[False]
        light.get_state.side_effect=lambda:color[0]
        light.set_state.side_effect=lambda new:color.__setitem__(0,new)
        light.is_frozen.side_effect=other.is_frozen.side_effect=lambda:frozen[0]
        world.get_actor.side_effect={light.id:light,other.id:other}.get
        world.get_actors.return_value=[NS(id=7,type_id='vehicle.lincoln.mkz'),light,other]+(
            [NS(id=8,type_id='walker.pedestrian.001')] if extra_actor else [])
        world.freeze_all_traffic_lights.side_effect=lambda new:frozen.__setitem__(0,new)
        api=NS(Location=lambda **p:NS(**p),TrafficLightState=NS(Red='Red',Green='Green'))
        plan=dict(x=109.52,y=49.65,z=.056,yaw=-89.34,lane=-2,road=2,approachRoad=675)
        return NS(api=api,world=world),plan,light,other

    def test_only_the_validated_light_changes_color_and_the_cycle_is_restored_once(self):
        with tempfile.TemporaryDirectory() as name:
            reader,plan,light,other=self.world(light_id=203)
            world=reader.world
            # A single light can affect both segments of the expected lane.
            light.get_stop_waypoints.return_value.append(self.stop_waypoint(road=675,distance=5.))
            scene=d.ControlledSignalScene(reader,dict(plan,actorHint=14),7,Path(name))
            self.assertIs(scene.light,light)
            world.get_actor.assert_not_called()
            self.assertEqual(json.loads((Path(name)/'controlled-signal-binding.json').read_bytes())['selectedActor'],203)
            scene.red();scene.green()
            with self.assertRaisesRegex(h.Error,'CONTROLLED_SIGNAL_RED_LOST'):scene.green()
            scene.restore();scene.restore()
            self.assertEqual(light.set_state.call_args_list,[call('Red'),call('Green'),call('Yellow')])
            other.set_state.assert_not_called()
            self.assertEqual(world.freeze_all_traffic_lights.call_args_list,[call(True),call(False)])
            self.assertTrue(json.loads((Path(name)/'controlled-signal-restored.json').read_bytes())['cycleResumed'])

    def test_does_not_change_the_scene_without_isolation_and_lane_match(self):
        with tempfile.TemporaryDirectory() as name:
            reader,plan,light,_=self.world(extra_actor=True)
            scene=d.ControlledSignalScene(reader,plan,7,Path(name))
            with self.assertRaisesRegex(h.Error,'SCENE_NOT_ISOLATED'):scene.red()
            reader.world.freeze_all_traffic_lights.assert_not_called();light.set_state.assert_not_called()
        with tempfile.TemporaryDirectory() as name:
            reader,plan,light,other=self.world(wrong_lane=True)
            other.get_stop_waypoints.return_value.append(self.stop_waypoint(road=999))
            with self.assertRaisesRegex(h.Error,'LANE_NOT_CONFIRMED'):
                d.ControlledSignalScene(reader,plan,7,Path(name))
            evidence=json.loads((Path(name)/'controlled-signal-binding.json').read_bytes())
            self.assertEqual((evidence['laneCandidateCount'],evidence['stopLineMatchCount']),(1,0))
            reader.world.freeze_all_traffic_lights.assert_not_called()
            light.set_state.assert_not_called();other.set_state.assert_not_called()

    def test_ambiguous_binding_blocks_autopilot_before_any_scene_write(self):
        from aosedge_demo_orchestrator.environment import JOURNAL
        import vision_visible_drive as ui

        reader,plan,light,other=self.world()
        other.get_stop_waypoints.return_value=[self.stop_waypoint(road=675)]
        driver=Mock()
        driver.vision_ui_process.return_value=543
        driver.rpc.return_value=dict(fresh=True,held=False,frame=frame(1,0,1,'SAFE_STOP'))
        app=NS(source_service=NS(driver=driver))
        with tempfile.TemporaryDirectory() as name, patch.object(ui,'press') as press, \
                patch.object(d,'CarlaSignalReader',return_value=reader):
            root=Path(name);journal=root/JOURNAL;journal.parent.mkdir(parents=True)
            journal.write_text(json.dumps(dict(source=dict(runId='run',assignmentGeneration=1))))
            with self.assertRaisesRegex(h.Error,'CONTROLLED_SIGNAL_BINDING_AMBIGUOUS'):
                d.native_soak_drive(app,root,root,Mock(),require_red_start=True,controlled_signal=plan)
            self.assertFalse((root/'red-position-intent.json').exists())
        press.assert_not_called()
        reader.world.freeze_all_traffic_lights.assert_not_called()
        light.set_state.assert_not_called();other.set_state.assert_not_called()

    def test_ambiguous_stop_lines_are_rejected_even_when_one_is_closer(self):
        with tempfile.TemporaryDirectory() as name:
            reader,plan,light,other=self.world(light_id=203)
            other.get_stop_waypoints.return_value=[self.stop_waypoint(distance=7.)]
            with self.assertRaisesRegex(h.Error,'CONTROLLED_SIGNAL_BINDING_AMBIGUOUS'):
                d.ControlledSignalScene(reader,plan,7,Path(name))
            evidence=json.loads((Path(name)/'controlled-signal-binding.json').read_bytes())
            self.assertEqual(evidence['stopLineMatchCount'],2)
            self.assertIsNone(evidence['selectedActor'])
            reader.world.get_actor.assert_not_called()
            reader.world.freeze_all_traffic_lights.assert_not_called()
            light.set_state.assert_not_called();other.set_state.assert_not_called()

    def test_wrong_map_is_rejected_before_inspecting_or_changing_lights(self):
        with tempfile.TemporaryDirectory() as name:
            reader,plan,light,other=self.world(wrong_map=True)
            with self.assertRaisesRegex(h.Error,'CONTROLLED_SIGNAL_MAP_MISMATCH'):
                d.ControlledSignalScene(reader,plan,7,Path(name))
            reader.world.get_actors.assert_not_called()
            reader.world.freeze_all_traffic_lights.assert_not_called()
            light.set_state.assert_not_called();other.set_state.assert_not_called()


class NativeDriveTests(unittest.TestCase):
    def test_binding_waits_for_a_current_snapshot_of_the_owned_ego(self):
        world=Mock()
        world.get_snapshot.side_effect=[NS(frame=0,find=lambda _:None),NS(frame=49,find=lambda _:object()),
                                        NS(frame=50,find=lambda _:None),NS(frame=51,find=lambda _:object())]
        now=[0.]
        clock=NS(monotonic=lambda:now[0],sleep=lambda n:now.__setitem__(0,now[0]+n))
        with tempfile.TemporaryDirectory() as name,patch.object(d,'time',clock):
            root=Path(name)
            d.await_controlled_scene_snapshot(world,frame(50),root)
            proof=json.loads((root/'controlled-signal-snapshot.json').read_bytes())
        self.assertEqual(proof,dict(ready=True,controllerFrame=50,initialWorldFrame=0,
                                    observedWorldFrame=51,waitMs=150.))
        world.tick.assert_not_called()
        world.get_actors.assert_not_called()

    def test_unready_snapshot_is_bounded_and_cannot_enable_autopilot(self):
        from aosedge_demo_orchestrator.environment import JOURNAL
        import vision_visible_drive as ui

        world=Mock();world.get_snapshot.return_value=NS(frame=0,find=lambda _:None)
        driver=Mock();driver.vision_ui_process.return_value=543
        driver.rpc.return_value=dict(fresh=True,held=False,frame=frame(50,0,1,'SAFE_STOP'))
        app=NS(source_service=NS(driver=driver))
        now=[0.]
        clock=NS(monotonic=lambda:now[0],sleep=lambda n:now.__setitem__(0,now[0]+n))
        with tempfile.TemporaryDirectory() as name,patch.object(d,'time',clock),patch.object(ui,'press') as press, \
                patch.object(d,'CarlaSignalReader',return_value=NS(world=world)):
            root=Path(name);journal=root/JOURNAL;journal.parent.mkdir(parents=True)
            journal.write_text(json.dumps(dict(source=dict(runId='run',assignmentGeneration=1))))
            with self.assertRaisesRegex(h.Error,'CONTROLLED_SIGNAL_SNAPSHOT_NOT_READY'):
                d.native_soak_drive(app,root,root,Mock(),require_red_start=True,controlled_signal=dict(road=2))
            proof=json.loads((root/'controlled-signal-snapshot.json').read_bytes())
            self.assertFalse((root/'red-position-intent.json').exists())
        self.assertFalse(proof['ready'])
        self.assertEqual(proof['waitMs'],2000.)
        press.assert_not_called()
        world.tick.assert_not_called()
        world.get_actors.assert_not_called()

    def test_one_armed_drive_has_a_real_red_hold_then_new_motion(self):
        from aosedge_demo_orchestrator.environment import JOURNAL
        import vision_visible_drive as ui

        now=[0.];last=[0];mode=['SAFE_STOP'];presses=[];second_started=[None]
        clock=NS(monotonic=lambda:now[0],sleep=lambda delay:now.__setitem__(0,now[0]+delay))
        def press(pid,action):
            self.assertEqual(pid,543)
            presses.append(action)
            mode[0]='AUTOPILOT' if action=='driving.autopilot' else 'SAFE_STOP'
            if action=='driving.autopilot' and presses.count(action)==2:second_started[0]=now[0]
        def green():
            return second_started[0] is not None and now[0]-second_started[0]>=2
        def rpc(*_):
            last[0]+=1
            moving=mode[0]=='AUTOPILOT' and green()
            return dict(fresh=True,held=False,frame=frame(last[0],3 if moving else 0,0 if moving else 1,mode[0]))
        driver=NS(vision_ui_process=lambda _:543,rpc=rpc)
        service=NS(driver=driver,observe=lambda **_:dict(vision=vision(last[0])))
        with tempfile.TemporaryDirectory() as name,patch.object(d,'time',clock),patch.object(ui,'press',side_effect=press), \
                patch.object(d,'CarlaSignalReader') as reader:
            reader.return_value.read.side_effect=lambda *_:GREEN if green() else RED
            root=Path(name);j=root/JOURNAL;j.parent.mkdir(parents=True)
            j.write_text(json.dumps(dict(source=dict(runId='run',assignmentGeneration=1))))
            proof=d.native_soak_drive(NS(source_service=service),root,root,Mock(),require_red_start=True)
            armed=json.loads((root/'red-start-armed.json').read_bytes())
        self.assertEqual(presses,['driving.autopilot','driving.safe-stop','driving.autopilot','driving.safe-stop'])
        self.assertEqual(armed['color'],'Red');self.assertFalse(armed['phaseModified'])
        self.assertEqual((proof['redStops'],proof['confirmedGreens'],proof['redWaitSeconds']),(1,1,2.))
        self.assertGreaterEqual(proof['availableAnalysisSamples'],10)
        self.assertTrue(proof['safeStopConfirmed'])

    def test_red_start_arming_needs_two_advancing_frames_at_same_signal(self):
        states=Mock(side_effect=[frame(i,0,1,'SAFE_STOP') for i in (1,2,3,3,4)])
        signals=Mock(side_effect=[d.Signal(13,'Red'),None,RED,RED,RED])
        check=Mock()
        clock=NS(monotonic=Mock(side_effect=range(6)),sleep=Mock())
        with patch.object(d,'time',clock):
            self.assertEqual(d.arm_natural_red(states,signals,check,12),4)
        self.assertEqual(check.call_count,5)
        self.assertEqual(signals.call_args_list[-1],call(frame(4,0,1,'SAFE_STOP'),None))

    def test_red_start_does_not_arm_while_car_is_moving(self):
        signal=Mock(return_value=RED)
        clock=NS(monotonic=Mock(side_effect=[0,1]),sleep=Mock())
        with patch.object(d,'time',clock),self.assertRaisesRegex(h.Error,'RED_ARM_NOT_PARKED'):
            d.arm_natural_red(lambda:frame(3,2,1,'SAFE_STOP'),signal,Mock(),12)
        signal.assert_not_called()

    def test_failure_on_red_still_presses_safe_stop_once_and_saves_evidence(self):
        from aosedge_demo_orchestrator.environment import JOURNAL
        import vision_visible_drive as ui

        driver = Mock()
        driver.vision_ui_process.return_value = 543
        driver.rpc.side_effect = [dict(fresh=True, held=False, frame=state) for state in
                                  (frame(1, 0, 1, 'SAFE_STOP'), frame(2, 0, 1), frame(3, 0, 1), frame(4, 0, 1, 'SAFE_STOP'))]
        service = NS(driver=driver, observe=Mock(return_value=dict(vision=vision(1))))
        clock = NS(monotonic=Mock(side_effect=[0., 0., 1., 61., 61.]), sleep=Mock())
        with tempfile.TemporaryDirectory() as name, patch.object(d, 'time', clock), \
                patch.object(ui, 'press') as press, patch.object(d, 'CarlaSignalReader') as lights:
            root=Path(name);j=root/JOURNAL;j.parent.mkdir(parents=True)
            j.write_text(json.dumps(dict(source=dict(runId='run', assignmentGeneration=1))))
            lights.return_value.read.return_value=RED
            with self.assertRaisesRegex(h.Error, 'GREEN_WAIT_EXPIRED'):
                d.native_soak_drive(NS(source_service=service),root,root,Mock())
            proof=json.loads((root/'visible-drive-proof.json').read_bytes())
        self.assertEqual(press.call_args_list, [call(543,'driving.autopilot'),call(543,'driving.safe-stop')])
        self.assertEqual(proof['outcome'], 'NOT_COMPLETE')
        self.assertTrue(proof['safeStopConfirmed'])
        self.assertEqual((proof['redStops'],proof['movingSamples']), (1,0))


if __name__=='__main__':
    unittest.main()
