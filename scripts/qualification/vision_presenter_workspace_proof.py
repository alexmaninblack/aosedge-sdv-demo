#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Use the unchanged installed Presenter workspace owner for live Vision review."""
import argparse
import json
from pathlib import Path
import shlex
import subprocess
import sys
import traceback
sys.path.insert(0,str(Path(__file__).resolve().parent))
import remote_harness as h

NATIVE_CSS='''
/* Shared native Presenter shell: one full-width header and one content pane. */
body[data-native="header"]{height:100vh;overflow:hidden}
body[data-native="header"] header{height:100vh;max-width:none;padding:8px 24px}
body[data-native="header"] h1{font-size:25px}
body[data-native="header"] nav,body[data-native="header"] main,body[data-native="header"] footer{display:none}
body[data-native="browser"] header{display:none}
body[data-native="browser"] nav{padding-top:6px;height:54px}
body[data-native="browser"] main{padding:18px;min-height:0}
body[data-native="browser"] footer{padding:10px 18px}
'''
NATIVE_JS='''
// The same native Presenter host opens #native-header and #native-browser.
const nativePart=location.hash.match(/^#native-(header|browser)$/);
if(nativePart)document.body.dataset.native=nativePart[1];
'''


def worker(path,settle=False):
    c=json.loads(path.read_bytes());root=path.parent;out=dict(outcome='NOT_COMPLETE')
    try:
        package=Path(c['main']['packageRoot']);bundle=Path(c['host']['bundle'])
        sys.path.insert(0,str(package/'aosedge-sdv-demo/apps/demo-orchestrator/src'))
        import aosedge_demo_orchestrator
        from aosedge_demo_orchestrator import runtime_paths
        aosedge_demo_orchestrator.__path__.insert(0,str(bundle/'Contents/Resources/tooling/aosedge-sdv-demo/apps/demo-orchestrator/src/aosedge_demo_orchestrator'))
        from aosedge_demo_orchestrator import vision_bootstrap as v,vision_presenter
        from aosedge_demo_orchestrator.environment import EnvironmentService,JOURNAL
        from aosedge_demo_orchestrator.application import DemoOrchestrator
        from aosedge_demo_orchestrator.vm import VMService
        from aosedge_demo_orchestrator.workspace import WorkspaceService
        b=v.verify(bundle,c['main']['manifestSha256']);h.require(b.manifest_sha256==c['host']['manifestSha256'],'WORKSPACE_SIGNED_HOST_CHANGED')
        native=Path.home()/v.INSTANCE_NAME;before=(native/JOURNAL).read_bytes();state=json.loads(before)
        h.require(state['vehicles']['test']['unitId']=='af6d074a-6ce1-49ba-b613-0476e7b6d1b5' and state['source']['state']=='RUNNING'
            and (root/'ready.json').is_file() and not (root/'result.json').exists(),'WORKSPACE_ACTIVE_SAME_REVIEW_REQUIRED')
        # Only disposable assets already served by this review are projected.
        # The signed bundle, installed UI binary and shared workspace code stay unchanged.
        assets=root/'assets/assets'
        for name,stock,suffix in (('vision.css',vision_presenter.CSS,NATIVE_CSS),('vision.js',vision_presenter.JS,NATIVE_JS)):
            if settle:
                h.require((root/(name+'.before-native')).read_text()==stock and (assets/name).read_text()==stock+suffix,'WORKSPACE_PROOF_PROJECTION_CHANGED')
                continue
            target=assets/name;raw=target.read_text();h.require(raw==stock,'WORKSPACE_PROOF_BASE_ASSET_CHANGED')
            backup=root/(name+'.before-native');h.require(not backup.exists(),'WORKSPACE_PROOF_ALREADY_ATTEMPTED')
            target.rename(backup);replacement=root/(name+'.native-projection');replacement.write_text(stock+suffix);replacement.chmod(0o600);replacement.replace(target)
        with runtime_paths.installed_session(native):
            env=EnvironmentService(catalog=v.SignedVisionCatalog(b),vm_profile=v.VM_PROFILE);vm=VMService(env)
            app=DemoOrchestrator(environment_service=env,vm_service=vm)
            layout=WorkspaceService(env,app.source_service.driver).execute('restore',recovery=settle)
        out.update(outcome='PASS_SHARED_PRESENTER_WORKSPACE' if layout['state']=='PLACED_AWAITING_VISUAL_REVIEW' else 'INCOMPLETE_SHARED_PRESENTER_WORKSPACE',
            workspace=layout,lifecycleUnchanged=(native/JOURNAL).read_bytes()==before,signedHostChanged=False,
            customWindowOwner=False,transientAssetsOnly=True)
    except Exception as error:
        value=str(error);out.update(code=value if value.isupper() and len(value)<180 else type(error).__name__,
            errorFrames=[dict(file=Path(f.filename).name,line=f.lineno) for f in traceback.extract_tb(error.__traceback__)[-4:]])
    h.atomic(root/('native-workspace-settled.json' if settle else 'native-workspace-proof.json'),out);print(json.dumps(out),flush=True)
    return 0


def main():
    p=argparse.ArgumentParser();p.add_argument('--config',type=Path);p.add_argument('--worker',type=Path);p.add_argument('--settle',action='store_true');a=p.parse_args()
    if a.worker:return worker(a.worker,a.settle)
    from vision_vm_campaign import configuration
    c=configuration(a.config);remote=Path(c['remoteRoot'])/'vision-human-visual-review-01';source=Path(__file__)
    options=h.ssh_args(c['transport'])[1:-1];options.remove('-T');i=options.index('-b');options[i:i+2]=['-o','BindAddress='+options[i+1]]
    h.run(['/usr/bin/scp',*options,str(source),c['transport']['user']+'@'+c['transport']['host']+':'+str(remote)+'/'],timeout=20)
    py=c['main']['packageRoot']+'/demo-artifacts/aosedge-sdv-demo/host-runtime/python/bin/python3.12'
    print(h.remote(c['transport'],shlex.join([py,'-I','-B',str(remote/source.name),'--worker',str(remote/'context.json')]+(['--settle'] if a.settle else [])),timeout=90),flush=True)


if __name__=='__main__':main()
