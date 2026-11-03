# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
import subprocess
import unittest
from unittest.mock import patch

import vision_display_diagnostic as d


class DisplayDiagnosticTests(unittest.TestCase):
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


if __name__=='__main__':unittest.main()
