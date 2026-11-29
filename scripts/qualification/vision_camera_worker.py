# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""M1-only probe bootstrap. Imports the selected installed product, never source."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import signal
import sys
import time
from uuid import uuid4


def execute():
    parser=argparse.ArgumentParser()
    parser.add_argument('--context',required=True,type=Path)
    args=parser.parse_args()
    context=json.loads(args.context.read_bytes())
    print(json.dumps(dict(stage='probe-binding',state='STARTED')),flush=True)
    package=Path(context['packageRoot']);state_root=Path(context['instanceRoot'])
    pin=context['manifestSha256']
    assert hashlib.sha256((package/'application-manifest.json').read_bytes()).hexdigest()==pin,'CANDIDATE_CHANGED'
    sys.path.insert(0,str(package/'aosedge-sdv-demo/apps/demo-orchestrator/src'))
    # The installed tree layout is pinned by the package; no development fallback.
    from aosedge_demo_orchestrator import runtime_paths,installed_control
    from aosedge_demo_orchestrator.status import read_json
    from aosedge_demo_orchestrator.environment import JOURNAL
    from aosedge_demo_orchestrator.application import DemoOrchestrator
    with runtime_paths.installed_session(state_root):
        root,identity=runtime_paths.instance(state_root)
        selection=installed_control.selection(root,identity)
        assert selection['current']==pin,'SELECTION_CHANGED'
        app=DemoOrchestrator()
        state=read_json(root/JOURNAL)
        assert state['vehicles']['test']['localVmId']==context['retainedTest'],'TEST_CHANGED'
        assert state.get('currentVehicle')=='test','SELECTED_TEST_REQUIRED'
        print(json.dumps(dict(stage='probe-assets',state='STARTED')),flush=True)
        runtime=app.source_service.driver.assets()
        sys.path.append(str(runtime['python-api-root']))
        import carla
        from vision_camera import Probe,initial_snapshot
        driver=app.source_service.driver
        def control(require_ready=False):
            if require_ready:
                observed=driver.ready(state)
            else:
                source=state['source']
                assert all(driver.live_process(source[k]) for k in ('simulatorCommand','runnerCommand')),'SOURCE_OWNER_EXITED'
                # Profiling is a read, not a request to drive. Keep the native
                # freshness result as evidence instead of aborting at the
                # transient delay whose cost this observer is measuring.
                observed=driver.rpc(source,'status',str(uuid4()))
            frame=observed.get('frame') or {}
            assert frame.get('runId')==state['source']['runId'],'SOURCE_CHANGED'
            return dict(egoActorId=frame['egoActorId'],frame=frame['frameId'],
                        simulationTime=frame['simulationTime'],fresh=observed.get('fresh') is True,
                        held=observed.get('held') is True,mode=frame['activeMode'],speedKmh=frame['speedKmh'])
        deadline=time.monotonic()+5
        profile=context.get('profile','camera')
        assert profile in ('camera','optimize-static','optimize-motion','profile-static','profile-motion',
                           'render-static','render-motion','render-recovery-static','render-recovery-motion',
                           'render-metal-static','render-metal-motion',
                           'render-scene-static','render-scene-motion','render-scene-restored-static',
                           'startup-static','startup-motion'),'CAMERA_PROFILE_INVALID'
        while True:
            first=control(require_ready=True)
            if profile.endswith('-static'):
                if first['mode']=='MANUAL' and first['speedKmh']<=.5:break
            elif first['mode']=='AUTOPILOT' and not first['held']:break
            assert time.monotonic()<deadline,'EXPECTED_DRIVING_MODE_NOT_OBSERVED'
            time.sleep(.1)
        print(json.dumps(dict(stage='probe-ego',state='STARTED')),flush=True)
        client=carla.Client('127.0.0.1',2000);client.set_timeout(8.)
        world=client.get_world();ego=world.get_actor(first['egoActorId'])
        assert ego and ego.type_id.startswith('vehicle.'),'EGO_UNAVAILABLE'
        initial_snapshot(world,ego)
        output=Path(context['output']);assert output.is_dir() and output.parent==args.context.parent
        observer=None
        if profile.startswith(('profile-','render-','startup-')):
            import psutil
            from vision_profile import Observer
            observer=Observer(output,psutil)
        probe_class=Probe;extra={};scratch=None
        if profile.startswith('render-'):
            from build_scratch import directory
            from vision_render import Console,RenderProbe
            import plistlib
            simulator=Path(runtime['simulator'])
            bundle=plistlib.loads((simulator.parents[1]/'Info.plist').read_bytes())['CFBundleIdentifier']
            assert bundle=='com.YourCompany.CarlaUnreal','RENDER_SANDBOX_ID_CHANGED'
            cache=Path.home()/'Library/Containers'/bundle/'Data/Library/Caches'
            assert cache.is_dir() and not cache.is_symlink(),'RENDER_SANDBOX_CACHE_UNAVAILABLE'
            # CARLA's existing App Sandbox may write only its own container.
            # Diagnostic scratch stays private on the M1 internal disk, and
            # the ownership-checked context removes it after the engine closes
            # each native CSV. No entitlement or privacy permission is changed.
            scratch=directory(cache);scratch_path=scratch.__enter__()
            try:
                probe_class=RenderProbe;extra['console']=Console(scratch_path)
                if profile.startswith('render-scene-'):
                    from vision_scene import SceneProbe
                    probe_class=SceneProbe
                    extra.update(restore_counts=context.get('sceneRestoreCounts'),
                                 previous_pid=context.get('scenePreviousPid'))
                if 'expectedMetalDebugLevel' in context:
                    extra['expected_metal_debug']=context['expectedMetalDebugLevel']
            except BaseException:
                scratch.__exit__(*sys.exc_info());raise
        elif profile.startswith('startup-'):
            from vision_render_startup import StartupProbe
            probe_class=StartupProbe
            extra.update(case=context['renderCase'],startup_csv=context['startupCsv'])
        probe=probe_class(world,ego,carla,output,control,profile=profile,observer=observer,**extra,
                    warmup=5. if profile.startswith('optimize-') else 10.,
                    seconds=60. if observer else 25. if profile=='optimize-static' else 30. if profile=='optimize-motion' else 45.)
        def interrupted(*_):probe.error='OPERATOR_OR_TRANSPORT_INTERRUPTED'
        for signum in (signal.SIGTERM,signal.SIGINT,signal.SIGHUP):signal.signal(signum,interrupted)
        try:
            report=probe.run()
            print(json.dumps(dict(stage='camera',state='COMPLETE',outcome=report['outcome'],
                                  ownSensorsRemoved=report['ownSensorsRemoved'])),flush=True)
        except BaseException as exc:
            code=str(exc) if isinstance(exc,ValueError) and str(exc).replace('_','').isalnum() else type(exc).__name__
            print(json.dumps(dict(stage='camera',state='FAILED',code=code)),flush=True)
            raise SystemExit(1)
        finally:
            if scratch is not None:scratch.__exit__(None,None,None)


def main():
    try:execute()
    except Exception as exc:
        message=str(exc)
        code=message if message.isupper() and message.replace('_','').isalnum() else type(exc).__name__
        print(json.dumps(dict(stage='probe-bootstrap',state='FAILED',code=code)),flush=True)
        raise SystemExit(1)


if __name__=='__main__':main()
