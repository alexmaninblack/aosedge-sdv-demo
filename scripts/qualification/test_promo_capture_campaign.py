# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
import contextlib
import io
import json
from pathlib import Path
import unittest
from unittest.mock import patch
from unittest.mock import Mock
from types import SimpleNamespace

import promo_capture_campaign as promo
import promo_capture_install as installer
from build_scratch import directory as scratch_directory

WORKSPACE = Path(__file__).resolve().parents[2]


class PromoInputGate(unittest.TestCase):
    def test_obsolete_request_has_no_target_or_output_side_effects(self):
        with scratch_directory(WORKSPACE) as directory:
            path = Path(directory) / 'request.json'
            path.write_text(json.dumps(dict(request='R-001', version='draft v1', segments=[])))
            with patch.object(promo.h, 'remote') as remote, contextlib.redirect_stdout(io.StringIO()) as output:
                self.assertEqual(promo.main(['--request', str(path)]), 2)
            remote.assert_not_called()
            self.assertEqual([p.name for p in Path(directory).iterdir()], ['request.json'])
            self.assertEqual(json.loads(output.getvalue())['code'], 'R001_AUTHORIZED_V2_INPUT_MISSING')

    def test_authorization_answers_do_not_supply_missing_segment_contracts(self):
        with scratch_directory(WORKSPACE) as directory:
            path = Path(directory) / 'request.json'
            path.write_text(json.dumps(dict(request='R-001', alex_answers_2026_10_27={'approved': True}, segments=[])))
            with self.assertRaisesRegex(ValueError, 'R001_V2_SEGMENTS_MISSING_OR_UNKNOWN'):
                promo.request_input(path)

    def test_optional_incompatible_branch_is_off_by_default(self):
        order = ['S0', 'S1', 'S2', 'S2b', 'S2c', 'S3a', 'S3b', 'S4', 'S5', 'S6', 'S7']
        request = dict(segments=[dict(id=name) for name in order])
        self.assertNotIn('S3a', promo.segment_order(request))
        self.assertEqual(promo.segment_order(request, brake_v3_before_vdp_v3=True), order)
        with self.assertRaisesRegex(ValueError, 'PROMO_UPDATE_ORDER_OPTION_INVALID'):
            promo.segment_order(request, brake_v3_before_vdp_v3='false')

    def test_option_cannot_select_an_absent_or_reversed_branch(self):
        request = dict(segments=[dict(id=name) for name in promo.REQUIRED_SEGMENTS])
        with self.assertRaisesRegex(ValueError, 'PROMO_BRAKE_BEFORE_VDP_ORDER_INVALID'):
            promo.segment_order(request, brake_v3_before_vdp_v3=True)
        request['segments'].append(dict(id='S3a'))
        with self.assertRaisesRegex(ValueError, 'PROMO_BRAKE_BEFORE_VDP_ORDER_INVALID'):
            promo.segment_order(request, brake_v3_before_vdp_v3=True)

    def test_request_option_controls_serial_publication_plan_and_renamed_hold(self):
        request = dict(segments=[dict(id=name, actions=[], marks=[], holds=[]) for name in
                                  [*promo.REQUIRED_SEGMENTS[:5], 'S3a', *promo.REQUIRED_SEGMENTS[5:]]])
        wait = next(row for row in request['segments'] if row['id'] == 'S3a')
        wait.update(marks=['BRAKE_V3_WAITING'], holds=[dict(at='BRAKE_V3_NOT_READY', sec=8, still=True)])
        request['open_option'] = dict(brake_v3_before_vdp_v3=True)
        request['alex_answers_2026_10_27'] = dict(s6_network_control='S6 External network OFF then ON only')
        result = promo.capture_plan(request)
        self.assertEqual(result['publicationOrder'][4:6], ['Brake v3', 'VDP v3'])
        self.assertEqual(next(row for row in result['segments'] if row['id'] == 'S3a')['holds'][0]['at'],
                         'BRAKE_V3_WAITING')
        del request['open_option']
        result = promo.capture_plan(request)
        self.assertEqual(result['publicationOrder'][4:6], ['VDP v3', 'Brake v3'])
        self.assertNotIn('S3a', [row['id'] for row in result['segments']])


class PromoMediaClock(unittest.TestCase):
    def setUp(self):
        self.recording = dict(firstFramePTS=dict(value=9000000, timescale=1000),
                              firstFrameHostSeconds=9000.0, firstCallbackHostSeconds=9000.017,
                              clock='CMClockGetHostTimeClock/mach_absolute_time')
        self.event = dict(kind='observed-effect', clock=self.recording['clock'],
                          monotonicSeconds=9012.125, mark='SAFE_STOP',
                          wall='2026-10-27T10:00:00Z', seen_in='Driving Control', note='Observed speed 0.0')

    def mark(self):
        return promo.observed_mark(self.event, self.recording, segment='S1', video_file='S1.mp4',
                                   trim_start=10.0, trim_end=30.0)

    def test_first_frame_and_segment_offset_preserve_real_elapsed_time(self):
        result = self.mark()
        self.assertEqual(result['t'], 2.125)
        self.assertEqual(result['wall'], self.event['wall'])
        self.assertEqual(set(result), {'mark', 'segment', 'video_file', 't', 'wall', 'seen_in', 'note'})

    def test_click_time_cannot_be_presented_as_effect_time(self):
        self.event['kind'] = 'click-intent'
        with self.assertRaisesRegex(ValueError, 'PROMO_OBSERVED_M1_EFFECT_REQUIRED'):
            self.mark()

    def test_wall_clock_or_other_machine_cannot_replace_m1_clock(self):
        self.event['clock'] = 'developer-monotonic'
        with self.assertRaisesRegex(ValueError, 'PROMO_OBSERVED_M1_EFFECT_REQUIRED'):
            self.mark()

    def test_mark_outside_trim_is_refused_without_clamping(self):
        for when in [9009.9, 9030.0, 9031.0]:
            self.event['monotonicSeconds'] = when
            with self.assertRaisesRegex(ValueError, 'PROMO_MARK_OUTSIDE_SEGMENT'):
                self.mark()

    def test_bad_first_frame_clock_binding_is_refused(self):
        self.recording['firstFrameHostSeconds'] += 3
        with self.assertRaisesRegex(ValueError, 'PROMO_CLOCK_BINDING_INVALID'):
            self.mark()

    def test_sck_pts_can_be_a_few_milliseconds_after_callback_time(self):
        self.recording['firstCallbackHostSeconds']=self.recording['firstFrameHostSeconds']-0.0051
        self.assertEqual(self.mark()['t'],2.125)

    def test_nonfinite_effect_time_is_refused(self):
        for value in [float('nan'), float('inf'), True]:
            self.event['monotonicSeconds'] = value
            with self.assertRaisesRegex(ValueError, 'PROMO_MARK_TIMING_INVALID'):
                self.mark()


class CaptureTestScenario(unittest.TestCase):
    def operations(self):
        return SimpleNamespace(**{name: Mock(return_value={}) for name in
                                  ('preflight', 'capture', 'export', 'deliver', 'cleanup')})

    def execute(self, ops):
        with scratch_directory(WORKSPACE) as root, contextlib.redirect_stdout(io.StringIO()):
            code = promo.execute_capture_test(ops, root)
            report = json.loads((root/'capture-test-report.json').read_text())
        return code, report

    def test_permission_refusal_does_not_capture_and_always_closes(self):
        ops = self.operations()
        ops.preflight.side_effect = ValueError('SCREEN_RECORDING_PERMISSION_REQUIRED')
        code, report = self.execute(ops)
        self.assertEqual(code, 2)
        ops.capture.assert_not_called(); ops.export.assert_not_called(); ops.deliver.assert_not_called()
        ops.cleanup.assert_called_once()
        self.assertTrue(report['cleanupConfirmed'])
        self.assertEqual(report['recordingSession'], 'NOT_RUN')
        self.assertEqual(report['cloudCalls'], 0)
        self.assertEqual([r['outcome'] for r in report['stages']],
                         ['BLOCKED', 'NOT_RUN', 'NOT_RUN', 'NOT_RUN', 'PASS'])

    def test_uncertain_capture_is_not_replayed_or_exported(self):
        ops = self.operations(); ops.capture.side_effect = ValueError('CAPTURE_START_UNCERTAIN')
        code, report = self.execute(ops)
        self.assertEqual(code, 2)
        ops.capture.assert_called_once(); ops.export.assert_not_called(); ops.cleanup.assert_called_once()
        self.assertEqual(report['code'], 'CAPTURE_START_UNCERTAIN')

    def test_cleanup_failure_prevents_pass_after_successful_media(self):
        ops = self.operations(); ops.cleanup.side_effect = ValueError('CAPTURE_HELPER_EXIT_UNCONFIRMED')
        code, report = self.execute(ops)
        self.assertEqual(code, 2)
        self.assertEqual(report['outcome'], 'FAIL'); self.assertFalse(report['cleanupConfirmed'])
        ops.deliver.assert_called_once()

    def test_interruption_always_closes_without_export(self):
        ops = self.operations(); ops.capture.side_effect = KeyboardInterrupt()
        code, report = self.execute(ops)
        self.assertEqual(code, 2); ops.cleanup.assert_called_once(); ops.export.assert_not_called()
        self.assertEqual(report['outcome'], 'BLOCKED')

    def test_pass_requires_all_five_phases_in_order(self):
        ops = self.operations(); calls = []
        for name in ('preflight', 'capture', 'export', 'deliver', 'cleanup'):
            getattr(ops, name).side_effect = lambda name=name: calls.append(name) or {}
        code, report = self.execute(ops)
        self.assertEqual(code, 0); self.assertEqual(calls, ['preflight', 'capture', 'export', 'deliver', 'cleanup'])
        self.assertTrue(report['cleanupConfirmed'])


class InstallSigningGate(unittest.TestCase):
    def test_prepare_signing_compiles_once_and_stops_without_probe_or_key_use(self):
        with scratch_directory(WORKSPACE) as root, contextlib.redirect_stdout(io.StringIO()):
            with patch.object(installer, 'preflight', return_value={}), \
                 patch.object(installer, 'install', return_value={'status':'COMPILED_NOT_SIGNED'}) as build, \
                 patch.object(installer, 'reconcile_signature', return_value={
                     'signatureVerified':False,'code':'M1_CAPTURE_SIGNING_REQUIRES_OPERATOR'}) as reconcile, \
                 patch.object(installer, 'permission_probe') as probe, \
                 patch.object(installer, 'remote_python', return_value=json.dumps({
                     'helperExited':True,'buildProcessesExited':True})):
                self.assertEqual(installer.execute({'user':'tester'}, {}, root, 'unit', prepare_signing=True),2)
            report=json.loads((root/'install-report.json').read_text())
        self.assertTrue(build.call_args.kwargs['prepare_signing']);build.assert_called_once()
        reconcile.assert_called_once();probe.assert_not_called()
        self.assertTrue(report['cleanupConfirmed']);self.assertEqual(report['cloudCalls'],0)

    def test_dialog_or_accessibility_observation_never_blocks_screen_permission_ready(self):
        for code in ('SYSTEM_DIALOG_VISIBLE','DIALOG_GUARD_ACCESSIBILITY_REQUIRED'):
            with self.subTest(code=code), scratch_directory(WORKSPACE) as root, contextlib.redirect_stdout(io.StringIO()):
                with patch.object(installer,'preflight',return_value={}), \
                     patch.object(installer,'reconcile_signature',return_value={'signatureIdentity':installer.M1_SIGNER}), \
                     patch.object(installer,'permission_probe',return_value=dict(helperExited=True,
                         screenRecordingPermitted=True,dialogGuardReady=False,dialogGuardCode=code)), \
                     patch.object(installer,'remote_python',return_value=json.dumps(dict(helperExited=True,buildProcessesExited=True))):
                    self.assertEqual(installer.execute({'user':'tester'}, {}, root, 'unit', reconcile=True),0)
                report=json.loads((root/'install-report.json').read_text())
                self.assertEqual(report['outcome'],'PASS')
                self.assertEqual(report['permission']['dialogGuardCode'],code)

    def test_reconciliation_never_rebuilds_or_replays_key_use(self):
        with scratch_directory(WORKSPACE) as root, contextlib.redirect_stdout(io.StringIO()):
            with patch.object(installer, 'preflight', return_value={}), \
                 patch.object(installer, 'install') as build, \
                 patch.object(installer, 'reconcile_signature', return_value={
                     'signatureVerified': False, 'code': 'M1_CAPTURE_SIGNING_REQUIRES_OPERATOR'}) as inspect, \
                 patch.object(installer, 'permission_probe') as probe, \
                 patch.object(installer, 'remote_python', return_value=json.dumps({
                     'helperExited': True, 'buildProcessesExited': True})):
                status = installer.execute({'user': 'tester'}, {}, root, 'unit', reconcile=True)
            report = json.loads((root/'install-report.json').read_text())
        self.assertEqual(status, 2); build.assert_not_called(); inspect.assert_called_once(); probe.assert_not_called()
        self.assertTrue(report['cleanupConfirmed']); self.assertFalse(report['demoStarted'])
        self.assertEqual(report['code'], 'M1_CAPTURE_SIGNING_REQUIRES_OPERATOR')

    def test_install_failure_does_not_launch_the_adhoc_candidate(self):
        with scratch_directory(WORKSPACE) as root, contextlib.redirect_stdout(io.StringIO()):
            with patch.object(installer, 'preflight', return_value={}), \
                 patch.object(installer, 'install', side_effect=ValueError('M1_HELPER_SIGNATURE_UNCONFIRMED')), \
                 patch.object(installer, 'permission_probe') as probe, \
                 patch.object(installer, 'remote_python', return_value=json.dumps({
                     'helperExited': True, 'buildProcessesExited': True})):
                status = installer.execute({'user': 'tester'}, {}, root, 'unit')
            report = json.loads((root/'install-report.json').read_text())
        self.assertEqual(status, 2); probe.assert_not_called()
        self.assertTrue(report['cleanupConfirmed']); self.assertEqual(report['cloudCalls'], 0)


if __name__ == '__main__':
    unittest.main()
