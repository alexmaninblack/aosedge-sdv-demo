# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Periodic soak drive proof. CARLA observation cannot change control or tick ownership."""
from dataclasses import dataclass
import importlib
import json
import math
from pathlib import Path
import sys
import time
from uuid import uuid4

import remote_harness as h


START_SECONDS = 15
DRIVE_SECONDS = 30
RED_SECONDS = 60  # Cumulative per drive; never reset the outer soak timer.
ROUND_SECONDS = 120
MIN_SAMPLES = 10
APPROACH_SECONDS = 75
ARM_RED_SECONDS = 60
MIN_MEASURED_RED_SECONDS = 1
CONTROLLED_RED_SECONDS = 5
STOP_LINE_TOLERANCE_METERS = 15
SCENE_SNAPSHOT_SECONDS = 2


def fresh_analysis(vision):
    age, frame = vision.get('captureAgeMs'), vision.get('frame')
    return (vision.get('state') == 'AVAILABLE' and vision.get('reason') != 'RESULT_STALE' and type(age) in (int, float)
            and math.isfinite(age) and 0 <= age <= 1000 and type(frame) is int and frame >= 0)


@dataclass(frozen=True)
class Signal:
    actor: int
    color: str


class CarlaSignalReader:
    """Use the selected Source SDK and completed frames, never a default green."""

    def __init__(self, source):
        runner = source['runnerCommand']
        sdk = Path(runner[runner.index('--python-api-root') + 1]).resolve(strict=True)
        sys.path.insert(0, str(sdk))
        try:
            api = importlib.import_module('carla')
        finally:
            sys.path.pop(0)
        h.require(Path(api.__file__).resolve().is_relative_to(sdk), 'SOAK_DRIVE_CARLA_SDK_MISMATCH')
        self.api = api
        self.client = api.Client('127.0.0.1', 2000)
        self.client.set_timeout(2.)
        self.world = self.client.get_world()

    def read(self, controller, tracked):
        before = self.world.get_snapshot()
        # The controller publishes a completed frame after the CARLA tick.
        # Reject unavailable, old, cross-actor, and mid-read CARLA snapshots.
        if not 0 <= before.frame - controller['frameId'] <= 2:
            return None
        ego = self.world.get_actor(controller['egoActorId'])
        ego_snapshot = before.find(controller['egoActorId'])
        if ego is None or ego_snapshot is None:
            return None
        if tracked is None:
            if not ego.is_at_traffic_light():
                return None
            light = ego.get_traffic_light()
            if light is None:
                return None
            velocity = ego_snapshot.get_velocity()
            control = ego.get_control()
            if 3.6 * math.hypot(velocity.x, velocity.y, velocity.z) > .5 or not (
                    control.brake >= .95 and abs(control.throttle) <= .05):
                return None
        else:
            # The ego API can return green when there is no affecting light.
            # Read the actual previously observed signal actor instead.
            light = self.world.get_actor(tracked)
            if light is None or light.id != tracked or not light.type_id.startswith('traffic.traffic_light'):
                return None
        color = str(light.get_state()).split('.')[-1]
        return (Signal(light.id, color) if self.world.get_snapshot().frame == before.frame
                and color in ('Red', 'Yellow', 'Green') else None)


class ControlledSignalScene:
    """Bind one stop line in the current map before modifying an isolated scene."""

    def __init__(self, reader, plan, ego, records):
        self.reader, self.world, self.ego, self.records = reader, reader.world, ego, records
        self.road = self.world.get_map()
        self.ref = reader.api.Location(x=plan['x'], y=plan['y'], z=plan['z'])
        self.lane = plan['lane']
        self.approach_roads = (plan['road'], plan['approachRoad'])
        angle = math.radians(plan['yaw'])
        self.direction = (math.cos(angle), math.sin(angle))
        ref_wp = self.road.get_waypoint(self.ref, project_to_road=True)
        h.require(self.road.name.endswith('/Town10HD_Opt') and ref_wp is not None and
                  (ref_wp.road_id, ref_wp.lane_id) == (plan['road'], plan['lane']), 'CONTROLLED_SIGNAL_MAP_MISMATCH')
        self.light = self._bind_light()
        self.freeze_sent = self.color_sent = self.green_sent = self.restore_sent = False
        self.original = None

    def _bind_light(self):
        lights = [actor for actor in self.world.get_actors() if actor.type_id.startswith('traffic.traffic_light')]
        lane_candidates = 0
        matches = []
        for light in lights:
            stops = [wp for wp in light.get_stop_waypoints() if wp is not None
                     and wp.road_id in self.approach_roads and wp.lane_id == self.lane]
            if not stops:
                continue
            lane_candidates += 1
            if any(0 <= wp.transform.location.distance(self.ref) <= STOP_LINE_TOLERANCE_METERS for wp in stops):
                matches.append(light)
        selected = matches[0] if len(matches) == 1 else None
        h.atomic(self.records/'controlled-signal-binding.json', dict(
            mapName=self.road.name.rsplit('/',1)[-1],
            road=self.approach_roads[0], approachRoad=self.approach_roads[1], lane=self.lane,
            stopLineToleranceMeters=STOP_LINE_TOLERANCE_METERS, trafficLightCount=len(lights),
            laneCandidateCount=lane_candidates, stopLineMatchCount=len(matches),
            selectedActor=selected.id if selected is not None else None))
        h.require(matches, 'CONTROLLED_SIGNAL_LANE_NOT_CONFIRMED')
        h.require(selected is not None, 'CONTROLLED_SIGNAL_BINDING_AMBIGUOUS')
        # This ID is evidence for this episode only; it was not used to select.
        return selected

    def near_approach(self, controller):
        snap = self.world.get_snapshot()
        if not 0 <= snap.frame-controller['frameId'] <= 2:
            return False
        ego = snap.find(self.ego)
        if ego is None:
            return False
        pose = ego.get_transform()
        point, heading = pose.location, pose.get_forward_vector()
        wp = self.road.get_waypoint(point, project_to_road=True)
        dx, dy = self.ref.x-point.x, self.ref.y-point.y
        forward, lateral = dx*heading.x+dy*heading.y, abs(dx*heading.y-dy*heading.x)
        return (wp is not None and wp.road_id in self.approach_roads and wp.lane_id == self.lane
                and -1 <= forward <= 32 and lateral <= 2.5 and abs(self.ref.z-point.z) <= 2)

    @staticmethod
    def _wait(condition, code):
        deadline = time.monotonic() + 4
        while not condition():
            h.require(time.monotonic() < deadline, code)
            time.sleep(.1)

    def red(self):
        actors = self.world.get_actors()
        moving = {actor.id for actor in actors if actor.type_id.startswith(('vehicle.', 'walker.'))}
        lights = [actor for actor in actors if actor.type_id.startswith('traffic.traffic_light')]
        h.require(moving == {self.ego} and self.light.id in {actor.id for actor in lights}
                  and not any(actor.is_frozen() for actor in lights), 'CONTROLLED_SIGNAL_SCENE_NOT_ISOLATED')
        self.lights = lights
        h.atomic(self.records/'controlled-red-intent.json', dict(actor=self.light.id, redOnce=True, isolatedEgo=True))
        self.freeze_sent = True
        self.world.freeze_all_traffic_lights(True)
        self._wait(lambda: all(actor.is_frozen() for actor in lights), 'CONTROLLED_SIGNAL_FREEZE_NOT_CONFIRMED')
        self.original = self.light.get_state()
        self.color_sent = True
        red = self.reader.api.TrafficLightState.Red
        self.light.set_state(red)
        self._wait(lambda: self.light.get_state() == red, 'CONTROLLED_SIGNAL_RED_NOT_CONFIRMED')
        h.atomic(self.records/'controlled-red-confirmed.json', dict(actor=self.light.id, state='Red', frozen=True))

    def green(self):
        h.require(not self.green_sent and self.light.is_frozen() and
                  self.light.get_state() == self.reader.api.TrafficLightState.Red, 'CONTROLLED_SIGNAL_RED_LOST')
        h.atomic(self.records/'controlled-green-intent.json', dict(actor=self.light.id, greenOnce=True))
        self.green_sent = True
        self.light.set_state(self.reader.api.TrafficLightState.Green)

    def restore(self):
        if not self.freeze_sent or self.restore_sent:
            return
        self.restore_sent = True
        color_ok = not self.color_sent
        unfrozen = False
        try:
            if self.color_sent:
                self.light.set_state(self.original)
                self._wait(lambda: self.light.get_state() == self.original, 'CONTROLLED_SIGNAL_RESTORE_COLOR_UNCONFIRMED')
                color_ok = True
        finally:
            try:
                self.world.freeze_all_traffic_lights(False)
                self._wait(lambda: not any(actor.is_frozen() for actor in self.lights), 'CONTROLLED_SIGNAL_UNFREEZE_NOT_CONFIRMED')
                unfrozen = True
            finally:
                h.atomic(self.records/'controlled-signal-restored.json', dict(actor=self.light.id,
                         originalColorRestored=color_ok, cycleResumed=unfrozen))

    def cleared(self, controller):
        if not self.green_sent or self.restore_sent or controller['speedKmh'] <= 1:
            return False
        snap = self.world.get_snapshot()
        if not 0 <= snap.frame-controller['frameId'] <= 2:
            return False
        ego = snap.find(self.ego)
        if ego is None:
            return False
        point = ego.get_transform().location
        ahead = (point.x-self.ref.x)*self.direction[0]+(point.y-self.ref.y)*self.direction[1]
        actor = self.world.get_actor(self.ego)
        if actor is None or ahead < 12:
            return False
        current = actor.get_traffic_light()
        return current is None or current.id != self.light.id


def await_controlled_scene_snapshot(world, controller, records):
    """Wait for the new observer's stream; never tick the controller's world."""
    actor, minimum = controller['egoActorId'], controller['frameId']
    h.require(type(minimum) is int and minimum>=0,'CONTROLLED_SIGNAL_CONTROLLER_FRAME_INVALID')
    began = time.monotonic()
    first_frame = None
    while True:
        snapshot = world.get_snapshot()
        if first_frame is None:first_frame = snapshot.frame
        elapsed = time.monotonic()-began
        ready = elapsed <= SCENE_SNAPSHOT_SECONDS and snapshot.frame>=minimum and snapshot.find(actor) is not None
        if ready or elapsed>=SCENE_SNAPSHOT_SECONDS:
            h.atomic(records/'controlled-signal-snapshot.json',dict(
                ready=ready, controllerFrame=minimum, initialWorldFrame=first_frame,
                observedWorldFrame=snapshot.frame, waitMs=round(elapsed*1000,1)))
            h.require(ready,'CONTROLLED_SIGNAL_SNAPSHOT_NOT_READY')
            return
        time.sleep(min(.05,SCENE_SNAPSHOT_SECONDS-elapsed))


class DriveGate:
    """One bounded round. Reset the moving proof, not the soak, after red."""

    def __init__(self, start):
        self.hard_deadline = start + ROUND_SECONDS
        self.motion_deadline = start + START_SECONDS
        self.measure_until = None
        self.movement_frame = None
        self.tracked = self.hold_started = None
        self.red_wait = 0.
        self.red_stops = self.green_signals = 0
        self.autopilot = False
        self.last_frame = self.last_analysis = -1
        self.moving = self.fresh_moving = 0

    @property
    def phase(self):
        if self.tracked is not None:
            return 'WAIT_GREEN'
        if self.measure_until is not None:
            return 'MEASURE_MOTION'
        return 'WAIT_MOTION_AFTER_GREEN' if self.green_signals else 'WAIT_MOTION'

    def observe(self, now, controller, signal, vision):
        h.require(now < self.hard_deadline, 'SOAK_DRIVE_ROUND_DEADLINE')
        frame, mode, speed = (controller[k] for k in ('frameId', 'activeMode', 'speedKmh'))
        h.require(type(frame) is int and frame >= 0 and frame >= self.last_frame,
                  'SOAK_DRIVE_CONTROLLER_FRAME_REGRESSION')
        h.require(type(speed) in (int, float) and math.isfinite(speed) and speed >= 0, 'SOAK_DRIVE_SPEED_INVALID')
        new_frame = frame > self.last_frame
        self.last_frame = frame
        advancing = fresh_analysis(vision) and vision['frame'] > self.last_analysis
        if advancing:
            self.last_analysis = vision['frame']
        if mode != 'AUTOPILOT':
            h.require(not self.autopilot, 'REVIEW_DRIVE_MODE_CHANGED')
            h.require(now < self.motion_deadline, 'REVIEW_DRIVE_ACTUAL_MOTION_NOT_CONFIRMED')
            return False
        self.autopilot = True

        if self.tracked is not None:
            h.require(self.red_wait + now - self.hold_started < RED_SECONDS, 'SOAK_DRIVE_GREEN_WAIT_EXPIRED')
            if new_frame and signal == Signal(self.tracked, 'Green'):
                self.red_wait += now - self.hold_started
                self.tracked = self.hold_started = None
                self.green_signals += 1
                self.motion_deadline = now + START_SECONDS
            else:
                h.require(speed <= 1, 'SOAK_DRIVE_MOVED_WITHOUT_CONFIRMED_GREEN')
                return False

        if self.measure_until is None:
            h.require(now < self.motion_deadline, 'SOAK_DRIVE_NO_MOTION_AFTER_GREEN' if self.green_signals
                      else 'REVIEW_DRIVE_ACTUAL_MOTION_NOT_CONFIRMED')

        if new_frame and signal is not None and signal.color == 'Red' and speed <= .5 and controller['brake'] >= .95:
            self.tracked, self.hold_started = signal.actor, now
            self.red_stops += 1
            self.measure_until = None
            self.movement_frame = None
            self.moving = self.fresh_moving = 0
            return False

        if self.measure_until is not None and now >= self.measure_until:
            h.require(self.moving >= MIN_SAMPLES and self.fresh_moving >= MIN_SAMPLES,
                      'REVIEW_DRIVE_FRESH_MOVING_ANALYSIS_NOT_CONFIRMED')
            return True

        if new_frame and speed > 1:
            if self.measure_until is None:
                self.measure_until = now + DRIVE_SECONDS
                self.movement_frame = frame
            self.moving += 1
            self.fresh_moving += advancing and vision['frame'] >= self.movement_frame
        return False


def arm_natural_red(read_frame, read_signal, observe, light_id):
    """Read only while physically parked. No default-green or signal writes."""
    deadline = time.monotonic() + ARM_RED_SECONDS
    first = None
    while time.monotonic() < deadline:
        observe()
        frame = read_frame()
        h.require(frame['activeMode'] == 'SAFE_STOP' and abs(frame['speedKmh']) <= .5 and frame['brake'] >= .99,
                  'SOAK_DRIVE_RED_ARM_NOT_PARKED')
        signal = read_signal(frame, None)
        if signal == Signal(light_id, 'Red'):
            if first is not None and frame['frameId'] > first:
                return frame['frameId']
            first = frame['frameId']
        else:
            first = None
        time.sleep(.25)
    raise h.Error('SOAK_DRIVE_RED_START_NOT_CONFIRMED')


def native_soak_drive(app, native, records, check, *, require_red_start=False, controlled_signal=None):
    from aosedge_demo_orchestrator.environment import JOURNAL
    from vision_visible_drive import press

    driver = app.source_service.driver
    source = json.loads((native/JOURNAL).read_bytes())['source']
    pid = driver.vision_ui_process(source)
    h.require(pid, 'REVIEW_DRIVE_NATIVE_OWNER_REQUIRED')

    def status():
        current = json.loads((native/JOURNAL).read_bytes())['source']
        h.require(all(current[k] == source[k] for k in ('runId', 'assignmentGeneration')), 'REVIEW_DRIVE_SOURCE_CHANGED')
        value = driver.rpc(source, 'status', str(uuid4()))
        h.require(value.get('fresh') and not value.get('held'), 'REVIEW_DRIVE_FRESH_RELEASED_SOURCE_REQUIRED')
        return value['frame']

    first = status()
    h.require(first['activeMode'] in ('SAFE_STOP', 'MANUAL') and abs(first['speedKmh']) < .5,
              'REVIEW_DRIVE_INITIAL_STOP_REQUIRED')
    actor, reset_generation = first['egoActorId'], first['resetGeneration']
    lights = CarlaSignalReader(source)
    h.require(not controlled_signal or require_red_start,'CONTROLLED_SIGNAL_REQUIRES_RED_START')
    scene = None
    if controlled_signal:
        await_controlled_scene_snapshot(lights.world,first,records)
        scene = ControlledSignalScene(lights,controlled_signal,actor,records)
    samples = []
    attempted = passed = stopped = False
    failure = stop_failure = restore_failure = gate = None
    armed = None
    held_red_frames = 0
    start = time.monotonic()

    def same_ego():
        frame = status()
        h.require(frame['egoActorId'] == actor and frame['resetGeneration'] == reset_generation,
                  'SOAK_DRIVE_EGO_CHANGED')
        return frame

    def stop_once():
        nonlocal attempted
        attempted = False  # A lost acknowledgement never authorizes a replay.
        press(pid, 'driving.safe-stop')
        deadline = time.monotonic() + 20
        while True:
            frame = same_ego()
            if frame['activeMode'] == 'SAFE_STOP' and abs(frame['speedKmh']) <= .5 and frame['brake'] >= .99:
                return frame['frameId']
            h.require(time.monotonic() < deadline, 'REVIEW_DRIVE_PHYSICAL_SAFE_STOP_NOT_CONFIRMED')
            time.sleep(.2)

    def observe():
        view = app.source_service.observe(guest=False, timeout=5).get('vision') or {}
        check(view)
        return view

    try:
        check(None)
        if require_red_start:
            h.atomic(records/'red-position-intent.json', dict(action='driving.autopilot', attemptOnce=True,
                     maximumSeconds=APPROACH_SECONDS, target='CONTROLLED_AFFECTING_RED' if scene else 'NATURAL_AFFECTING_RED', shadowOnly=True))
            attempted = True
            press(pid, 'driving.autopilot')
            began = time.monotonic()
            seen_auto = False
            while True:
                check(None)
                now = time.monotonic()
                h.require(now-began < APPROACH_SECONDS, 'SOAK_DRIVE_RED_APPROACH_NOT_FOUND')
                frame = same_ego()
                auto = frame['activeMode'] == 'AUTOPILOT'
                h.require(auto or not seen_auto and now-began < START_SECONDS, 'REVIEW_DRIVE_MODE_CHANGED')
                seen_auto |= auto
                if scene and auto and not scene.freeze_sent and scene.near_approach(frame):
                    scene.red()
                signal = lights.read(frame, None) if auto and frame['speedKmh'] <= .5 and frame['brake'] >= .95 else None
                observe()
                if signal is not None and signal.color == 'Red' and (not scene or scene.color_sent and signal.actor == scene.light.id):
                    red_frame = frame['frameId']
                    try:
                        stopped_frame = stop_once()
                    except Exception as error:
                        stop_failure = error
                        raise
                    h.atomic(records/'red-position-proof.json', dict(signalActor=signal.actor,
                             redFrame=red_frame, stoppedFrame=stopped_frame, safeStopConfirmed=True,
                             approachSeconds=round(now-began,3)))
                    break
                time.sleep(.25)
            armed_frame = arm_natural_red(same_ego, lights.read, observe, signal.actor)
            armed = Signal(signal.actor, 'Red')
            h.atomic(records/'red-start-armed.json', dict(signalActor=signal.actor, frame=armed_frame,
                     color='Red', controlMode='SAFE_STOP', phaseModified=scene is not None))
        h.atomic(records/'visible-motion-intent.json', dict(action='driving.autopilot', attemptOnce=True,
                 seconds=DRIVE_SECONDS, maximumRedWaitSeconds=RED_SECONDS, shadowOnly=True,
                 requireRedStart=require_red_start))
        attempted = True
        press(pid, 'driving.autopilot')
        start = time.monotonic()
        gate = DriveGate(start)
        while True:
            check(None)
            frame = same_ego()
            signal = (lights.read(frame, gate.tracked) if frame['activeMode'] == 'AUTOPILOT'
                      and (gate.tracked is not None or frame['speedKmh'] <= .5) else None)
            view = observe()
            now = time.monotonic()
            h.require(len(samples) < 256, 'SOAK_DRIVE_EVIDENCE_LIMIT')
            samples.append(dict(seconds=round(now-start, 3), phase=gate.phase,
                controllerFrame=frame['frameId'], speedKmh=frame['speedKmh'], brake=frame['brake'],
                signal=signal.color if signal else None, signalActor=signal.actor if signal else None,
                analysisState=view.get('state') if view.get('state') in ('AVAILABLE','UNAVAILABLE','WARMING','INCOMPATIBLE') else None,
                analysisFrame=view.get('frame') if fresh_analysis(view) else None,
                captureAgeMs=view.get('captureAgeMs') if fresh_analysis(view) else None))
            if armed and not gate.red_stops:
                # Do not count a moving start if green arrived during native input.
                h.require(frame['speedKmh'] <= .5 and (signal is None or signal == armed)
                          and now-start < 4, 'SOAK_DRIVE_RED_START_NOT_RETAINED')
            if scene and not scene.green_sent and gate.tracked is not None:
                h.require(gate.tracked == scene.light.id and frame['speedKmh'] <= .5 and frame['brake'] >= .95
                          and (signal is None or signal == armed), 'CONTROLLED_SIGNAL_PHYSICAL_HOLD_LOST')
                if signal == armed and frame['frameId'] > gate.last_frame:held_red_frames += 1
                if signal == armed and held_red_frames >= 3 and now-gate.hold_started >= CONTROLLED_RED_SECONDS:
                    scene.green()
            if gate.observe(now, frame, signal, view):
                h.require(not scene or scene.green_sent,'CONTROLLED_SIGNAL_GREEN_NOT_ATTEMPTED')
                passed = True
                break
            if scene and gate.green_signals and scene.cleared(frame):
                scene.restore()
            if armed and gate.green_signals:
                h.require(gate.red_wait >= MIN_MEASURED_RED_SECONDS, 'SOAK_DRIVE_RED_HOLD_TOO_SHORT')
            time.sleep(.5)
    except Exception as error:
        failure = error
    finally:
        if attempted:
            try:
                # Stop owns one native press even if the start response was lost.
                stop_once()
                stopped = True
            except Exception as error:
                stop_failure = error
        if scene:
            try:scene.restore()
            except Exception as error:restore_failure = error
        def closed_code(error):
            return str(error) if isinstance(error, h.Error) and str(error).replace('_','').isalnum() and str(error).isupper() else type(error).__name__
        result = dict(outcome='PASS_NATIVE_AUTOPILOT_AND_PHYSICAL_SAFE_STOP' if passed and stopped and not restore_failure else 'NOT_COMPLETE',
            shadowOnly=True, windowsRetained=True, samples=samples, safeStopConfirmed=stopped,
            movingSamples=gate.moving if gate else 0, availableAnalysisSamples=gate.fresh_moving if gate else 0,
            redStops=gate.red_stops if gate else 0, confirmedGreens=gate.green_signals if gate else 0,
            redWaitSeconds=round(gate.red_wait,3) if gate else 0,
            redStartArmed=armed is not None,
            controlledGreenSent=bool(scene and scene.green_sent),controlledRedFrames=held_red_frames,
            signalRestoreFailure=closed_code(restore_failure) if restore_failure else None,
            failure=closed_code(failure) if failure else None, stopFailure=closed_code(stop_failure) if stop_failure else None)
        h.atomic(records/'visible-drive-proof.json', result)
    if stop_failure and stop_failure is not failure:
        raise stop_failure from failure
    if restore_failure:
        raise restore_failure from failure
    if failure:
        raise failure
    return result
