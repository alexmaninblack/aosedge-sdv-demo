# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Offline regression checks for the real M4 Presenter evidence reader."""
import itertools
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock,patch

import remote_harness as h
import vision_presenter_page as p


def view(state='AVAILABLE',extra=()):
    return dict(text={p.HEADER:['Vision Pilot'],p.PLATFORM:['Analysis',state,'Overview','Perception','Assessment',*extra]},
                webAreas={p.HEADER:1,p.PLATFORM:1},analysisCards=[state])


class PresenterPageTests(unittest.TestCase):
    def test_unavailable_is_not_available(self):
        with patch.object(p,'inspect',return_value=view('UNAVAILABLE')),patch.object(p.time,'sleep'),patch.object(p.time,'monotonic',side_effect=itertools.count()):
            with self.assertRaisesRegex(h.Error,'VISIBLE_CONTENT_NOT_CONFIRMED'):
                p.await_content(123,timeout=3,expected_state='AVAILABLE')

    def test_truthful_unavailable_is_a_valid_navigation_screen(self):
        with patch.object(p,'inspect',return_value=view('UNAVAILABLE')):
            self.assertEqual(p.analysis_state(p.await_content(123,expected_state=None)),'UNAVAILABLE')

    def test_unrelated_available_word_cannot_mask_a_missing_or_unknown_analysis_card(self):
        for value in (view('UNKNOWN',extra=['AVAILABLE']),dict(text={p.HEADER:['Vision Pilot'],p.PLATFORM:['AVAILABLE','Overview','Perception','Assessment']},webAreas={})):
            with patch.object(p,'inspect',return_value=value),patch.object(p.time,'sleep'),patch.object(p.time,'monotonic',side_effect=itertools.count()):
                with self.assertRaisesRegex(h.Error,'VISIBLE_CONTENT_NOT_CONFIRMED'):p.await_content(123,timeout=3)

    def test_replaced_text_child_does_not_erase_the_exact_live_status_group(self):
        value=view('UNAVAILABLE');value['text'][p.PLATFORM].remove('UNAVAILABLE')
        with patch.object(p,'inspect',return_value=value):
            self.assertEqual(p.analysis_state(p.await_content(123)),'UNAVAILABLE')

    def test_missing_duplicate_or_invalid_status_groups_fail_closed(self):
        for cards in ([],['AVAILABLE','AVAILABLE'],[''],['UNKNOWN']):
            self.assertIsNone(p.analysis_state(dict(view(),analysisCards=cards)))

    def test_state_read_is_scoped_to_the_original_dom_status_group(self):
        rows=p.PLATFORM+'|AXApplicationStatus|UNAVAILABLE\n'+p.HEADER+'|AXApplicationStatus|AVAILABLE\n'+p.PLATFORM+'|AXStaticText|AVAILABLE\n'
        with patch.object(p.subprocess,'run',return_value=subprocess.CompletedProcess([],0,rows,'')) as read:
            result=p.inspect(123)
        self.assertEqual(result['analysisCards'],['UNAVAILABLE']);self.assertEqual(p.analysis_state(result),'UNAVAILABLE')
        script=read.call_args.args[0][-1]
        self.assertIn('"AXDOMIdentifier" of e is "state"',script)
        self.assertIn('"AXSubrole" of e is "AXApplicationStatus"',script)
        self.assertIn('"AXValue" of static texts of e',script)

    def test_initial_native_adoption_is_observed_before_tab_inputs(self):
        clock=iter(range(100));reads=[]
        with patch.object(p.time,'monotonic',side_effect=lambda:next(clock)),patch.object(p.time,'sleep'),patch.object(p,'inspect',side_effect=lambda pid:reads.append(pid) or view('UNAVAILABLE')):
            result=p.await_content(123,expected_state='UNAVAILABLE',settle_seconds=10)
        self.assertIn('UNAVAILABLE',result['text'][p.PLATFORM]);self.assertGreater(len(reads),1)

    def test_real_ax_rows_parse_but_other_windows_do_not(self):
        rows=p.HEADER+'|AXWebArea|\n'+p.HEADER+'|AXHeading| Vision Pilot\n'+p.PLATFORM+'|AXStaticText| AVAILABLE\nUnrelated|AXStaticText|not ours\n'
        with patch.object(p.subprocess,'run',return_value=subprocess.CompletedProcess([],0,rows,'')):
            result=p.inspect(123)
        self.assertEqual(result['webAreas'][p.HEADER],1)
        self.assertEqual(result['text'][p.PLATFORM],['AVAILABLE'])
        self.assertNotIn('not ours',str(result))

    def test_failed_ax_read_retains_bounded_diagnostic(self):
        with patch.object(p.subprocess,'run',return_value=subprocess.CompletedProcess([],1,'','x'*2000)):
            with self.assertRaises(h.Error) as caught:p.inspect(123)
        self.assertEqual(len(caught.exception.native_diagnostic['diagnostic']),1800)

    def test_only_closed_read_only_tab_inputs_allowed(self):
        with patch.object(p.subprocess,'run') as run:
            with self.assertRaisesRegex(h.Error,'TAB_FORBIDDEN'):p.press_tab(123,'Start VM')
        run.assert_not_called()

    def test_failed_proof_saves_exact_boundary_without_replaying_input(self):
        error=h.Error('PRESENTER_NATIVE_TAB_INPUT_FAILED');error.native_diagnostic=dict(exit=1)
        workspace=Mock();workspace.configuration.return_value=dict(placement=dict(hostPid=123))
        with tempfile.TemporaryDirectory() as directory,patch.object(p,'await_content',return_value=view()),patch.object(p,'press_tab',side_effect=error) as press:
            with self.assertRaises(h.Error):p.prove(workspace,Path(directory))
            self.assertTrue((Path(directory)/'native-page-error.json').is_file())
            self.assertFalse((Path(directory)/'native-page-proof.json').exists())
            press.assert_called_once_with(123,'Perception')


if __name__=='__main__':unittest.main()
