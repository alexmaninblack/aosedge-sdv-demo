# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
import copy
import ast
import json
from pathlib import Path
from types import ModuleType
import unittest
from unittest.mock import Mock,patch

U='11111111-1111-4111-8111-111111111111'
N='22222222-2222-4222-8222-222222222222'


class PendingReplacementTests(unittest.TestCase):
    def setUp(self):
        here=Path(__file__).parent;root=here.parents[1]
        self.g=ModuleType('replacement_candidate')
        product=root/'apps/demo-orchestrator/src/aosedge_demo_orchestrator/vision_source_guest.py'
        self.g.__file__=str(product)
        exec(product.read_text(),self.g.__dict__)
        self.tx=dict(schemaVersion=2,operation='install-or-replace',phase='waiting-for-safe-stop',hasPrevious=True,
            candidateSlot='a',previousSlot='b')
        for prefix,version,digest in (('candidate','0.1.2','b'),('previous','0.1.1','a')):
            self.tx.update({prefix+k:v for k,v in dict(ItemId=U,SubjectId=N,RuntimeId=U,Instance=0,Version=version,
                ManifestDigest='sha256:'+digest*64,Preinstalled=False).items()})
        self.meta={prefix:dict(schemaVersion=1,slot=self.tx[prefix+'Slot'],**{n:self.tx[prefix+n] for n in
            ('ItemId','SubjectId','RuntimeId','Instance','Version','ManifestDigest','Preinstalled')}) for prefix in ('candidate','previous')}

    def snapshot(self):
        def read(p,mode):
            if p.name=='transaction.json':self.assertEqual(mode,0o600);return json.dumps(self.tx)
            if p.name=='installed.json':self.assertEqual(mode,0o600);return json.dumps(self.meta['previous'])
            self.assertEqual(mode,0o400)
            return json.dumps(self.meta['candidate' if p.parent.name=='a' else 'previous'])
        with patch.object(self.g,'read',side_effect=read),patch.object(self.g.os.path,'islink',return_value=True), \
                patch.object(self.g.os,'readlink',return_value='slots/b'):
            return self.g.pending_replacement_state()

    def test_exact_native_replacement_snapshot(self):self.assertEqual(len(self.snapshot()),4)

    def test_product_functions_equal_live_proven_transient_candidate(self):
        here=Path(__file__).parent;product=Path(self.g.__file__).read_text()
        candidate=(here/'vision_source_replacement_candidate.py').read_text()
        def nodes(text):return {v.name:ast.dump(v,include_attributes=False) for v in ast.parse(text).body if isinstance(v,ast.FunctionDef)}
        a,b=nodes(product),nodes(candidate)
        for name in ('pending_replacement_state','pending_replacement_projection'):self.assertEqual(a[name],b[name])

    def test_first_install_destructive_phase_and_identity_changes_denied(self):
        for key,value in (('phase','committing'),('hasPrevious',False),('candidateSlot','b'),('candidateSlot','../a'),
            ('candidateSubjectId',U),('candidateRuntimeId',N),('candidateInstance',True),('candidatePreinstalled',True),
            ('candidateVersion','0.1.1'),('candidateVersion','1.0.0'),('candidateManifestDigest','invalid')):
            with self.subTest(key=key):
                old=self.tx[key];self.tx[key]=value
                with self.assertRaises((ValueError,TypeError)):self.snapshot()
                self.tx[key]=old

    def test_changed_previous_metadata_denied(self):
        self.meta['previous']['Version']='0.1.0'
        with self.assertRaisesRegex(ValueError,'METADATA_CHANGED'):self.snapshot()

    def projection(self,*,same=False):
        g=self.g;selected=g.INPUTS/'selected.json';binding=g.INPUTS/'viss-update-binding'
        old_selected=dict(schemaVersion=2,selectedSource=dict(unitId=U,nodeId=N,assignmentGeneration=7))
        old_binding=dict(schemaVersion=1,unitId=U,nodeId=N,assignmentGeneration=7)
        new_selected=copy.deepcopy(old_selected);new_binding=copy.deepcopy(old_binding)
        if not same:new_selected['selectedSource']['assignmentGeneration']=8;new_binding['assignmentGeneration']=8
        expected={selected:(json.dumps(new_selected),0o644),binding:(json.dumps(new_binding),0o644),g.DROPIN:('fixed-dropin',0o644),
            g.INPUTS/'viss-update-ca':('same-ca',0o644)}
        for role in ('selected-platform-unit','platform-update-runtime'):
            for name in ('client.pem','client-key.pem'):expected[g.STORE/role/name]=('same-material',0o600)
        old={p:v[0] for p,v in expected.items()};old[selected]=json.dumps(old_selected);old[binding]=json.dumps(old_binding)
        return expected,old

    def test_refresh_writes_only_three_source_projections(self):
        expected,old=self.projection();trust=Mock();trust.call.return_value='ActiveState=inactive\nJob=0\n'
        with patch.object(self.g,'pending_replacement_state',return_value=('tx','candidate','old','installed')), \
                patch.object(self.g,'read',side_effect=lambda p,m:old[p]),patch.object(self.g.os.path,'lexists',return_value=True), \
                patch.object(self.g,'validate_material') as validate,patch.object(self.g,'status',return_value={}):
            result=self.g.pending_replacement_projection(dict(action='trust-configure'),trust,{}, {},expected)
        self.assertTrue(result['transactionPreservedAtResume']);self.assertTrue(result['persistentEnrollmentUnchanged'])
        self.assertEqual([c.args[0] for c in trust.write.call_args_list],[self.g.INPUTS/'selected.json',self.g.INPUTS/'viss-update-binding',self.g.DROPIN])
        validate.assert_called_once();trust.activate_consumers.assert_called_once_with(['aos-sm.service'])

    def test_idempotent_projection_does_not_stop_or_write(self):
        expected,old=self.projection(same=True);trust=Mock()
        with patch.object(self.g,'pending_replacement_state',return_value=('tx','candidate','old','installed')), \
                patch.object(self.g,'read',side_effect=lambda p,m:old[p]),patch.object(self.g.os.path,'lexists',return_value=True), \
                patch.object(self.g,'validate_material'),patch.object(self.g,'status',return_value={}):
            result=self.g.pending_replacement_projection(dict(action='trust-restore'),trust,{}, {},expected)
        self.assertTrue(result['noOp']);trust.call.assert_not_called();trust.write.assert_not_called()

    def test_changed_keys_and_generation_regression_denied_before_writer(self):
        for failure in ('keys','generation'):
            expected,old=self.projection();trust=Mock()
            if failure=='keys':old[self.g.STORE/'selected-platform-unit/client-key.pem']='changed'
            else:
                p=self.g.INPUTS/'selected.json';v=json.loads(expected[p][0]);v['selectedSource']['assignmentGeneration']=6;expected[p]=(json.dumps(v),0o644)
            with patch.object(self.g,'pending_replacement_state',return_value=('tx','candidate','old','installed')), \
                    patch.object(self.g,'read',side_effect=lambda p,m:old[p]),patch.object(self.g.os.path,'lexists',return_value=True):
                with self.assertRaises(ValueError):self.g.pending_replacement_projection(dict(action='trust-configure'),trust,{}, {},expected)
            trust.call.assert_not_called();trust.write.assert_not_called()

    def test_native_change_while_quiescing_denies_writes_and_resumes_owner(self):
        expected,old=self.projection();trust=Mock();trust.call.return_value='ActiveState=inactive\nJob=0\n'
        with patch.object(self.g,'pending_replacement_state',side_effect=[('before',),('changed',)]), \
                patch.object(self.g,'read',side_effect=lambda p,m:old[p]),patch.object(self.g.os.path,'lexists',return_value=True), \
                patch.object(self.g,'validate_material'):
            with self.assertRaisesRegex(ValueError,'NATIVE_STATE_CHANGED'):
                self.g.pending_replacement_projection(dict(action='trust-configure'),trust,{}, {},expected)
        trust.write.assert_not_called();trust.call.assert_any_call(['systemctl','--no-block','start','aos-sm.service'])


if __name__=='__main__':unittest.main()
