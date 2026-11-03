# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
import subprocess
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import vision_display_diagnostic as d


class DisplayDiagnosticTests(unittest.TestCase):
    def test_time_dependent_diagnostic_matches_soak_probe_offsets_without_quiet_ax_reads(self):
        self.assertEqual(d.plan(2),(1200,[0,900],5))
        self.assertEqual(d.plan(1),(210,[30,110],1))
        self.assertEqual(d.plan(3),(1200,[0,900],5))
        with self.assertRaisesRegex(ValueError,'CASE_INVALID'):d.plan(4)

    def test_exit_evidence_projects_only_closed_diagnostics_from_existing_keyboard_log(self):
        with tempfile.TemporaryDirectory() as name:
            p=Path(name)/'events.jsonl'
            rows=[dict(source='keyboard',message='VISION_FEED_FAILURE WRITE_DEADLINE errno=0',privateKey='PRIVATE'),
                dict(source='keyboard',message='VISION_FEED_CHILD_EXIT status=1 reason=1'),
                dict(source='other',message='VISION_FEED_READER_EOF'),
                dict(source='keyboard',message='VISION_FEED_PRIVATE PRIVATE'),dict(source='keyboard',message='PRIVATE')]
            p.write_text('\n'.join(map(json.dumps,rows)))
            observed=d.fixed_exit_events(p)
        self.assertEqual(observed,[dict(code='VISION_FEED_FAILURE WRITE_DEADLINE errno=0'),dict(code='VISION_FEED_CHILD_EXIT status=1 reason=1')])
        self.assertNotIn('PRIVATE',str(observed))

    def test_feed_process_observation_requires_exact_native_parent_and_socket(self):
        rows=['4 123 1.5 100 S python native_vision_feed.py --socket /owned/s',
            '5 999 2.0 200 S python native_vision_feed.py --socket /owned/s',
            '6 123 2.0 200 S python native_vision_feed.py --socket /other/s',
            '8 123 2.0 200 S python native_vision_feed.py --socket /owned/s-other',
            '7 123 2.0 200 S python other.py --socket /owned/s']
        self.assertEqual(d.feed_children(rows,123,'/owned/s'),[dict(pid=4,cpuPercent=1.5,rssBytes=102400,state='S')])

    def test_camera_observation_is_closed_and_read_only(self):
        with patch.object(d.subprocess,'run',return_value=subprocess.CompletedProcess([],0,'Vision camera, original analyzed frame\n','')) as read:
            self.assertEqual(d.camera(123),'MATCHED')
        script=read.call_args.args[0][-1]
        self.assertIn('"driving.vision.window"',script);self.assertIn('"vision.camera"',script)
        self.assertNotIn('AXPress',script);self.assertNotIn('perform action',script)

    def test_unknown_or_missing_native_label_is_not_a_fresh_frame(self):
        for text in ('','some frame','Vision camera unavailable or stale'):
            with patch.object(d.subprocess,'run',return_value=subprocess.CompletedProcess([],0,text,'')):
                self.assertNotEqual(d.camera(123),'MATCHED')
        with patch.object(d.subprocess,'run',return_value=subprocess.CompletedProcess([],1,'Vision camera, original analyzed frame','')):
            self.assertEqual(d.camera(123),'AX_UNCONFIRMED')


if __name__=='__main__':unittest.main()
