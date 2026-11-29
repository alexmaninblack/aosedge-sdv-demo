# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent))
import vision_stage_compare as compare


class OfflineComparison(unittest.TestCase):
    def test_nearest_clock_retains_interval_and_anchor_distance(self):
        clock = compare.Clock([
            dict(guestNs=1000, hostBeforeNs=10000, hostAfterNs=10010),
            dict(guestNs=2000, hostBeforeNs=11020, hostAfterNs=11040)])
        self.assertEqual(clock.bounds(2010), (11030, 11050, 10/10**9))
        self.assertEqual(clock.bounds(990), (9990, 10000, 10/10**9))

    def profile(self):
        n = 10**9
        def event(stage, ns, **kwargs):
            return dict(stage=stage, frame=5, ns=ns, **kwargs)
        data = {
            'stage-events.jsonl': [
                event('PAIR', n+1000, beginNs=n, receivedNs=n-10_000_000, olderReceivedNs=n-20_000_000),
                event('CALIBRATION', n+3_000_000, beginNs=n+1_000_000, durationNs=2_000_000),
                event('RAW', n+105_000_000, beginNs=n+103_000_000, durationNs=2_000_000,
                      totalMs=100, autodriveMs=80, autosteerMs=70, autospeedMs=75),
                event('POST', n+120_000_000, beginNs=n+116_000_000, durationNs=4_000_000, accepted=True)],
            'stage-host.jsonl': [
                dict(beginNs=6*n, endNs=6*n+20_000_000, state='WARMING', reason='CAPTURE_GAP', frame=None, captureAgeMs=None),
                dict(beginNs=6*n+200_000_000, endNs=6*n+240_000_000, state='AVAILABLE', reason='CURRENT', frame=5, captureAgeMs=300)],
            'stage-guest.jsonl': [],
            'stage-clock.jsonl': [dict(guestNs=n, hostBeforeNs=6*n, hostAfterNs=6*n+2_000_000)]}
        with patch.object(compare, 'rows', side_effect=lambda path: data[path.name]), patch.object(Path, 'glob', return_value=[]):
            return compare.Profile(Path('/unused'))

    def test_same_clock_pipeline_and_parallel_model_timings(self):
        p = self.profile()
        v = p.window(0, 1)
        self.assertEqual(v['metrics']['perception_total_ms']['median'], 100)
        self.assertEqual(v['metrics']['perception_autodrive_ms']['median'], 80)
        self.assertEqual(v['metrics']['guest_admission_to_gateway_ack_ms']['median'], 130)
        self.assertEqual(v['apiStates'], dict(WARMING=1, AVAILABLE=1))
        # 40 ms API interval + 2 ms clock interval, both half-widths retained.
        self.assertEqual(v['metrics']['capture_to_guest_admission_half_interval_ms']['median'], 21)
        self.assertEqual(v['metrics']['api_result_age_ms']['n'], 1)

    def test_no_api_sample_during_ui_is_not_relabelled_as_outage(self):
        v = self.profile().window(.03, .08)
        self.assertEqual(v['apiStates'], {})
        self.assertEqual(v['metrics']['api_result_age_ms'], dict(n=0))
        self.assertEqual(v['cpu']['samples'], 0)

    def test_missing_bracket_is_explicit(self):
        self.assertEqual(self.profile().cpu(.03, .08, bracket=True), dict(coverage='NO_COMPLETE_BRACKET'))

    def test_guest_clock_is_required(self):
        with self.assertRaisesRegex(ValueError, 'CLOCK_OBSERVATIONS_REQUIRED'):
            compare.Clock([])


if __name__ == '__main__':
    unittest.main()
