# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Offline selection/scene contracts. Never starts a development-Mac runtime."""
import unittest
from types import SimpleNamespace
from vision_scene import select_ids,definitions,batches,BACKGROUND,PROTECTED


class SceneContracts(unittest.TestCase):
    def test_protected_objects_are_never_selected(self):
        objects=[SimpleNamespace(id=i,type=k,name='Actor_Inst_0_'+str(i)) for i,k in enumerate(BACKGROUND+PROTECTED)]
        self.assertEqual(select_ids(objects,BACKGROUND),list(range(len(BACKGROUND))))
        self.assertFalse(set(BACKGROUND)&set(PROTECTED))
        with self.assertRaisesRegex(ValueError,'GROUP_DENIED'):select_ids(objects,['Car'])

    def test_duplicates_stop_instead_of_double_mutation(self):
        o=SimpleNamespace(id=1,type='Buildings',name='Actor_Inst_0_1')
        with self.assertRaisesRegex(ValueError,'SELECTION_LIMIT'):select_ids([o,o],BACKGROUND)

    def test_mixed_actor_cannot_hide_roads_but_instance_is_individual(self):
        objects=[SimpleNamespace(id=1,type='Buildings',name='Mixed_SM_0'),
                 SimpleNamespace(id=2,type='Roads',name='Mixed_SM_1'),
                 SimpleNamespace(id=3,type='Buildings',name='Mixed_Inst_0_1')]
        self.assertEqual(select_ids(objects,BACKGROUND),[3])

    def test_large_scene_is_bounded_and_each_batch_has_unique_exact_targets(self):
        ids=list(range(48369));parts=batches(ids)
        self.assertTrue(all(0<len(p)<=256 for p in parts))
        self.assertEqual([i for p in parts for i in p],ids)

    def test_safe_actor_switch_replaces_thousands_of_instance_edits(self):
        objects=[SimpleNamespace(id=i,type='Buildings',name='B_Inst_0_'+str(i)) for i in range(1000)]
        objects.append(SimpleNamespace(id=2000,type='Buildings',name='B_SM_0'))
        self.assertEqual(select_ids(objects,('Buildings',)),[2000])

    def test_baseline_rendering_camera_and_restore_are_fixed(self):
        p=definitions('render-scene-static')
        self.assertEqual(p[0][4]['sceneGroups'],[]);self.assertEqual(p[-1][4]['sceneGroups'],[])
        self.assertTrue(all(x[1:4]==(True,True,True) for x in p))
        self.assertTrue(all(x[4]['render']==p[0][4]['render'] for x in p))
        self.assertTrue(all((x[4]['width'],x[4]['height'])==(1280,720) for x in p))
        self.assertEqual(len(definitions('render-scene-restored-static')),1)
        with self.assertRaisesRegex(ValueError,'PROFILE_DENIED'):definitions('other')


if __name__=='__main__':unittest.main()
