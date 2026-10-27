#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Scenario-first R-001 promotion capture. Default/--dry-run is entirely offline."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import sys
import time

import remote_harness as h

CANDIDATE = dict(
    version='1.2.0-rc.4-presenter.3',
    source='ba43e23f4e2bc27ce8f388050fb530272f5f5cca',
    manifestSha256='b52101995a45044d74e246c42ddd3cac18f13ba3a52e1e0ed6a29f1e449c9b8e',
    dmgSha256='79bee97b2eaced6a6403087b68452279b6b82caee3495a854952048c60fb6f9d',
    dmgBytes=14161585913,
    handoff='7de17e82e521f011597ad1c6aeb4f69131d5fbe7')
REQUIRED_SEGMENTS = ('S0', 'S1', 'S2', 'S2b', 'S2c', 'S3b', 'S4', 'S5', 'S6', 'S7')
SURFACES = ('Presenter', 'Driving Control', 'CARLA', 'backend card')


def request_input(path):
    """Refuse the obsolete v1 before any target activity or output creation."""
    raw = h.unlinked(path).read_bytes()
    h.require(len(raw) <= 131072, 'PROMO_REQUEST_TOO_LARGE')
    value = h.parse(raw)
    h.require(isinstance(value, dict) and value.get('request') == 'R-001', 'PROMO_REQUEST_INVALID')
    answers = value.get('alex_answers_2026_10_27')
    h.require(isinstance(answers, dict) and bool(answers), 'R001_AUTHORIZED_V2_INPUT_MISSING')
    segments = value.get('segments')
    h.require(isinstance(segments, list) and all(isinstance(row, dict) for row in segments),
              'PROMO_SEGMENTS_INVALID')
    ids = [row.get('id') for row in segments]
    h.require(all(isinstance(name, str) for name in ids) and len(set(ids)) == len(ids)
              and set(REQUIRED_SEGMENTS) <= set(ids) <= set(REQUIRED_SEGMENTS) | {'S3a'},
              'R001_V2_SEGMENTS_MISSING_OR_UNKNOWN')
    return value


def segment_order(request, *, brake_v3_before_vdp_v3=False):
    """Retain the request's order; S3a requires an explicit boolean opt-in."""
    h.require(type(brake_v3_before_vdp_v3) is bool, 'PROMO_UPDATE_ORDER_OPTION_INVALID')
    order = [row['id'] for row in request['segments']
             if row['id'] != 'S3a' or brake_v3_before_vdp_v3]
    h.require(len(order) == len(set(order)) and set(REQUIRED_SEGMENTS) <= set(order),
              'PROMO_UPDATE_ORDER_INVALID')
    if brake_v3_before_vdp_v3:
        h.require('S3a' in order and order.index('S3a') < order.index('S3b'),
                  'PROMO_BRAKE_BEFORE_VDP_ORDER_INVALID')
    expected = ['S0','S1','S2','S2b','S2c'] + (['S3a'] if brake_v3_before_vdp_v3 else []) + ['S3b','S4','S5','S6','S7']
    h.require(order == expected, 'PROMO_DEPENDENCY_ORDER_INVALID')
    return order


def capture_plan(request):
    option = request.get('open_option', {}).get('brake_v3_before_vdp_v3', False)
    order = segment_order(request, brake_v3_before_vdp_v3=option)
    rows = {row['id']: row for row in request['segments']}
    # v2.1 renamed the two effect marks but retained their old hold references.
    aliases = {'BRAKE_V3_NOT_READY': 'BRAKE_V3_WAITING', 'BRAKE_V3_READY': 'BRAKE_V3_RUNNING_READY'}
    result = []
    for identity in order:
        row = rows[identity]
        holds = [dict(hold, at=aliases.get(hold['at'], hold['at'])) for hold in row.get('holds', [])]
        h.require(all(hold['at'] in row['marks'] and finite(hold['sec']) and hold['sec'] >= 6
                      for hold in holds), 'PROMO_HOLD_MARK_INVALID')
        result.append(dict(id=identity, actions=row['actions'], marks=row['marks'], holds=holds,
                           stills=row.get('stills', []), readable=row.get('readable', [])))
    answers = request['alex_answers_2026_10_27']
    h.require('s6_network_control' in answers and 'OFF' in answers['s6_network_control']
              and 'ON' in answers['s6_network_control'], 'R001_S6_COORDINATE_AUTHORIZATION_REQUIRED')
    return dict(testPolicy='FRESH_FACTORY', brakeV3BeforeVdpV3=option, segments=result,
                publicationOrder=['VDP v1', 'Brake v1', 'VDP v2', 'Brake v2'] +
                (['Brake v3', 'VDP v3'] if option else ['VDP v3', 'Brake v3']) + ['Tire v1'],
                cleanup='STOP_DEMO_AND_KEEP_DATA', retirement='REQUIRES_EXACT_OWNED_TARGET_PREFLIGHT',
                reusedPublicationFootage='S1-S5', s7DriveSeconds=50,
                orderedStages=['read-only-preflight', 'retire-exact-owned-Test-if-present',
                    'fresh-Factory42-controller-and-simulator', '15s-calibration', 'S0',
                    'prepare-and-publish-VDP-v1-before-provisioning-unfilmed',
                    'provision-Test-online-and-connect-Manual-unfilmed'] + [s for s in order if s!='S0'] +
                    ['Stop-and-keep-data', 'verify-owned-processes-and-listeners-exited',
                     'CFR-parts-stills-marks-and-digest-checked-delivery','final-export-helper-exit-check'],
                expectedSessionMinutes=dict(minimum=60, maximum=90, excludes='helper installation, manual grants, export/transfer'),
                partPolicy=dict(maxSeconds=90, bitrate=24000000, fps=30, maxBytesExclusive=400000000),
                authorizationScope=dict(cloud='Production Aos Cloud; current OEM/SP only',
                    vehicle='new Test only; preserve Production-role vehicle',
                    retirement='normal lifecycle; exact current owned Test only',
                    releases='serial publicationOrder only; normal selected signers',
                    coordinateInput=['S6 External network OFF','S6 External network ON'],
                    automaticResume=False),
                visualReview=['calibration legibility at 100% and 2x crop','S7 brand billboards; no approved route'])


def media_parts(duration, segment):
    """Frame-aligned, fixed-quality parts; never squeeze motion into a low bitrate."""
    h.require(finite(duration) and duration > 0 and duration <= 3600, 'PROMO_PART_DURATION_INVALID')
    frames = math.ceil(duration*30-0.000001)
    count = math.ceil(frames/2700)
    return [dict(name=segment if count == 1 else segment+'-part%02d' % (i+1),
                 start=i*90, end=min(frames, (i+1)*2700)/30) for i in range(count)]


def finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def observed_mark(event, recording, *, segment, video_file, trim_start, trim_end):
    """Map an M1 observed effect into an elapsed-time-preserving segment export.

    All seconds use the M1 mach_absolute_time/CMClock host clock. A developer
    timestamp or click intent is insufficient evidence of an observed effect.
    The exporter must trim at trim_start and preserve duration (30-fps CFR).
    """
    first = recording.get('firstFramePTS', {})
    h.require(type(first.get('value')) is int and type(first.get('timescale')) is int
              and first['timescale'] > 0, 'PROMO_FIRST_FRAME_PTS_INVALID')
    host = recording.get('firstFrameHostSeconds')
    callback = recording.get('firstCallbackHostSeconds')
    h.require(finite(host) and finite(callback)
              and abs(first['value'] / first['timescale'] - host) < 0.000001
              and 0 <= callback - host < 2, 'PROMO_CLOCK_BINDING_INVALID')
    h.require(event.get('kind') == 'observed-effect'
              and event.get('clock') == recording.get('clock')
              == 'CMClockGetHostTimeClock/mach_absolute_time', 'PROMO_OBSERVED_M1_EFFECT_REQUIRED')
    when = event.get('monotonicSeconds')
    h.require(finite(when) and finite(trim_start) and finite(trim_end)
              and 0 <= trim_start < trim_end, 'PROMO_MARK_TIMING_INVALID')
    master_time = when - host
    h.require(trim_start <= master_time < trim_end, 'PROMO_MARK_OUTSIDE_SEGMENT')
    h.require(event.get('seen_in') in SURFACES and isinstance(event.get('mark'), str)
              and isinstance(event.get('wall'), str) and isinstance(event.get('note', ''), str),
              'PROMO_MARK_FIELDS_INVALID')
    h.require(segment in (*REQUIRED_SEGMENTS, 'S3a')
              and Path(video_file).name == video_file and video_file.endswith('.mp4'),
              'PROMO_MARK_FILE_INVALID')
    return dict(mark=event['mark'], segment=segment, video_file=video_file,
                t=round(master_time - trim_start, 6), wall=event['wall'],
                seen_in=event['seen_in'], note=event.get('note', ''))


class CaptureTest:
    """A named 15-second scenario. No Test, Cloud, publication or lab action."""
    def __init__(self, transport, config, records, session):
        from promo_recorder import Recorder
        self.transport, self.config, self.records, self.session = transport, config, records, session
        self.recorder = Recorder(transport, session+'-capture-test', records)
        self.screen = self.completion = self.media = None
        self.master_path = Path('/Volumes/SDV-Dev/sdv/promo-capture')/(session+'-capture-test')
        self.edit_path = Path.home()/'Claude/Projects/AosEdge promotion/video/capture/sessions'/(session+'-capture-test')

    def preflight(self):
        from promo_capture_install import preflight, permission_probe, helper_root
        h.require(not self.master_path.exists() and not self.edit_path.exists(), 'CAPTURE_TEST_DELIVERY_ALREADY_EXISTS')
        facts = preflight(self.transport, self.config)
        self.screen = permission_probe(self.transport, helper_root(self.transport), self.session+'-capture-before')
        h.require(self.screen.get('screenRecordingPermitted') is True, 'SCREEN_RECORDING_PERMISSION_REQUIRED')
        h.require(self.screen['width'] > 1920 and self.screen['height'] > 1080, 'NATIVE_ABOVE_FULL_HD_REQUIRED')
        facts['captureDisplay'] = self.screen
        return facts

    def capture(self):
        value = self.recorder.start(self.screen, 15)
        self.recording = value
        # The helper's deadline is based on its actual first frame, never SSH launch time.
        time.sleep(15)
        self.completion = self.recorder.finish()
        return dict(firstFrame=value, **self.completion)

    def export(self):
        self.media = self.recorder.export('capture-test', self.completion['durationSeconds'],
                                          [dict(name='capture-test', t=7.5)])
        return self.media

    def deliver(self):
        self.recorder.pull(['master.mov', 'recording.json', 'complete.json', 'master-identity.json','guard-observations.jsonl'], self.master_path)
        identity = self.completion['masterIdentity']
        master = self.master_path/'master.mov'
        h.require(master.stat().st_size == identity['bytes'] and h.digest(master) == identity['sha256'],
                  'CAPTURE_MASTER_TRANSFER_MISMATCH')
        self.recorder.pull(['capture-test.mp4', 'capture-test.png', 'capture-test-media.json'], self.edit_path)
        from promo_capture_install import permission_probe, helper_root
        after = permission_probe(self.transport, helper_root(self.transport), self.session+'-capture-after')
        impact = dict(frontmostUnchanged=after.get('frontmostPID') == self.screen.get('frontmostPID'),
                      windowGeometryUnchanged=after.get('windowGeometrySha256') == self.screen.get('windowGeometrySha256'),
                      windowsCreated=0, activationRequests=0, inputEventsInjected=0,
                      concurrentDemoAutomation='NOT_RUN; handoff had stopped the demo')
        h.atomic(self.edit_path/'marks.json', [])
        report = '\n'.join([
            '# R-001 capture test', '', 'Candidate: '+CANDIDATE['version'],
            'Source: '+CANDIDATE['source'], 'Application manifest: '+CANDIDATE['manifestSha256'],
            '', f"Resolution: {self.media['width']} × {self.media['height']} native pixels.",
            f"Edit: H.264, verified 30 fps CFR, {self.media['frames']} frames, {self.media['bytes']} bytes (<400 MB).",
            f"Master: HEVC, maximum 30 fps, {self.completion['masterBytes']} bytes.",
            f"Source cadence: {self.completion['frames']} change-driven frames; maximum gap {self.completion['maximumSourceGapSeconds']:.6f} s; encoder backpressure {self.completion['encoderBackpressureFrames']} frames.",
            'CFR duplication preserves real elapsed time; sparse static-display updates are reported, not hidden.',
            'Automation impact: '+json.dumps(impact, sort_keys=True)+'.',
            'The current demo was stopped at handoff and was left in that state. No Test or Cloud call.',
            'Legibility at 100% and a 2× crop, and brand/secret visual review: awaiting Claude/Alex review.',
            'Cleanup is recorded by the enclosing scenario after independent process-exit checks.',
            'No recording-session segment has been run.', ''])
        (self.edit_path/'report.md').write_text(report)
        import shutil
        from promo_recorder import append_guard_report
        shutil.copyfile(self.master_path/'guard-observations.jsonl',self.edit_path/'guard-observations.jsonl')
        append_guard_report(self.edit_path/'report.md',self.edit_path/'guard-observations.jsonl',
                            'capture-test',self.recording,self.completion['durationSeconds'])
        append_guard_report(self.edit_path/'report.md',None,'preflight',rows=[self.screen,after])
        return dict(masterFolder=str(self.master_path), editFolder=str(self.edit_path), automationImpact=impact)

    def cleanup(self):
        from promo_capture_install import preflight
        h.require(self.recorder.close(), 'CAPTURE_HELPER_EXIT_UNCONFIRMED')
        facts = preflight(self.transport, self.config)
        facts.update(helperExited=True, demoDataPreserved=True, dockerEnginePreserved=True)
        return facts


def execute_capture_test(operations, records):
    phases = ('preflight', 'capture', 'export', 'deliver', 'cleanup')
    results = []; outcome = 'PASS'; code = None
    for name in phases:
        if name != 'cleanup' and outcome != 'PASS':
            results.append(dict(stage=name, outcome='NOT_RUN')); continue
        began = time.monotonic()
        h.atomic(records/(name+'.intent.json'), dict(stage=name, startedAt=h.utc()))
        print(json.dumps(dict(stage=name, state='STARTED')), flush=True)
        try:
            facts = getattr(operations, name)()
            row = dict(stage=name, outcome='PASS', facts=facts)
        except (Exception, KeyboardInterrupt) as error:
            import re
            value = str(error)
            code = value if re.fullmatch('[A-Z][A-Z0-9_]{1,100}', value) else 'CAPTURE_TEST_UNCERTAIN'
            row = dict(stage=name, outcome='FAIL' if name == 'cleanup' else 'BLOCKED', code=code)
            outcome = row['outcome']
        row['seconds'] = round(time.monotonic()-began, 3)
        results.append(row); h.atomic(records/(name+'.result.json'), row)
        print(json.dumps({k: row[k] for k in ('stage', 'outcome', 'seconds')}), flush=True)
    report = dict(scenario='R001_CAPTURE_TEST_15_SECONDS', outcome=outcome, code=code,
                  candidate=CANDIDATE, stages=results, cleanupConfirmed=results[-1]['outcome'] == 'PASS',
                  recordingSession='NOT_RUN', testCreation=False, cloudCalls=0, labActions=False)
    h.atomic(records/'capture-test-report.json', report)
    if getattr(operations, 'edit_path', None) is not None and operations.edit_path.exists():
        h.atomic(operations.edit_path/'capture-test-report.json', report)
        with (operations.edit_path/'report.md').open('a') as stream:
            stream.write('\nVerified cleanup: '+str(report['cleanupConfirmed'])+'.\n')
    return 0 if outcome == 'PASS' else 2


def main(argv=None):
    os.umask(0o077)
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--request', type=Path, required=True)
    p.add_argument('--capture-test', action='store_true')
    p.add_argument('--dry-run', action='store_true')
    p.add_argument('--run-session', action='store_true')
    p.add_argument('--plan', type=Path, help='Private fresh-Test session target selection')
    p.add_argument('--config', type=Path)
    p.add_argument('--journey', type=Path)
    p.add_argument('--records', type=Path)
    p.add_argument('--session')
    args = p.parse_args(argv)
    try:
        request = request_input(args.request)
        plan = capture_plan(request)
        h.require(sum((args.capture_test,args.run_session,args.dry_run)) <= 1,'PROMO_MODE_CONFLICT')
        if not args.capture_test and not args.run_session:
            print(json.dumps(dict(outcome='PLAN_ONLY',liveActionsStarted=False,candidate=CANDIDATE,
                                  requestVersion=request.get('version'),plan=plan,
                                  captureTest='NOT_RUN',recordingSession='NOT_RUN'),indent=2))
            return 0
        if args.run_session:
            h.require(args.plan is not None,'PROMO_PRIVATE_PLAN_REQUIRED')
            import promo_session as session
            import journey as j
            target=session.configuration(args.plan)
            transport,_=h.configuration(Path(target['config']))
            config=j.configuration(Path(target['journey']),transport['user'])
            pin=hashlib.sha256((h.digest(args.request)+h.digest(args.plan)+j.identity(config,transport)).encode()).hexdigest()
            with h.Journal(Path(target['records']),pin) as journal:
                return session.execute(session.Session(target,request,transport,config,journal))
        h.require(all((args.config, args.journey, args.records, args.session)), 'PROMO_CAPTURE_TEST_TARGET_REQUIRED')
        import journey as j
        transport, _ = h.configuration(args.config)
        config = j.configuration(args.journey, transport['user'])
        h.require(not args.records.exists(), 'NEW_CAPTURE_TEST_RECORDS_REQUIRED')
        with h.Journal(args.records, h.digest(args.request)):
            return execute_capture_test(CaptureTest(transport, config, args.records, args.session), args.records)
    except (ValueError, OSError) as error:
        code = str(error) if str(error) in (
            'R001_AUTHORIZED_V2_INPUT_MISSING', 'R001_V2_SEGMENTS_MISSING_OR_UNKNOWN',
            'PROMO_CAPTURE_TEST_TARGET_REQUIRED') else 'PROMO_INPUT_UNAVAILABLE'
        print(json.dumps(dict(outcome='BLOCKED', code=code, liveActionsStarted=False,
                              candidate=CANDIDATE, captureTest='NOT_RUN')))
        return 2


if __name__ == '__main__':
    sys.exit(main())
