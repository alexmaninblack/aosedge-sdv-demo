# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Generate one private diagnostic TU from the pinned Gateway, never in its tree."""
import hashlib
from pathlib import Path
import os
import shlex
import subprocess

from vision_exchange_mtls_campaign import GATEWAY, GATEWAY_REV, OPENSSL

HERE = Path(__file__).resolve().parent
BUILD = Path('/Volumes/SDV-Dev/sdv/build/vision-services/gateway-live')


def generate(original):
    source = original

    def edit(before, after):
        nonlocal source
        if source.count(before) != 1:
            raise ValueError('LANES_GATEWAY_ANCHOR_CHANGED')
        source = source.replace(before, after, 1)

    edit('#include <charconv>', '#include <charconv>\n#include "vision_exchange_live_lanes_trace.hpp"')
    edit('+ (config_.vision_context_read || config_.vision_assessment_publish ? 1 : 0);',
         '+ (config_.vision_context_read ? 1 : 0) + (config_.vision_assessment_publish ? 1 : 0);')
    edit('''        const auto access=owner_.AuthorizePeer(websocket_.next_layer().native_handle(),false,true);
        if(!access){RejectUpgrade(http::status::forbidden);return;}access_=*access;exchange_=true;''',
         '''        const unsigned lane=context_path?1:2;
        const auto tag=upgrade_request_["X-SDV-Vision-Lanes"];
        const unsigned phase=context_path && tag=="1"?1:context_path && tag=="2"?2:0;
        const auto access=owner_.AuthorizePeer(websocket_.next_layer().native_handle(),false,lane,phase);
        if(result_path && owner_.lane_trace_.Holding())
          lane_post_=owner_.lane_trace_.Post(upgrade_request_.body());
        if(!access){RejectUpgrade(http::status::forbidden);return;}
        access_=*access;exchange_=lane;lane_phase_=phase;''')
    edit('''      http::async_write(websocket_.next_layer(),*rejection_,[self=shared_from_this()](boost::system::error_code,std::size_t){self->Stop();});
    }

    void RejectUpgrade''',
         '''      if(lane_post_)owner_.lane_trace_.Status(*lane_post_,static_cast<unsigned>(status));
      if(lane_phase_ && context && status==http::status::ok){
        owner_.lane_trace_.Begin(lane_phase_,body.empty()?rejection_->body():body);
        timer_.expires_after(std::chrono::milliseconds(300));
        timer_.async_wait([self=shared_from_this()](boost::system::error_code error){
          if(!error && !self->finished_){
            self->owner_.lane_trace_.BeforeWrite(self->config_.vision_camera->exchange()->Observation());
            self->WriteVisionMeasurement();
          }
        });
      }else WriteVisionMeasurement();
    }

    void WriteVisionMeasurement(){
      http::async_write(websocket_.next_layer(),*rejection_,[self=shared_from_this()](boost::system::error_code error,std::size_t){
        if(self->lane_post_ && !error)self->owner_.lane_trace_.Ack(*self->lane_post_);
        if(self->lane_phase_)self->lane_get_written_=!error;
        self->Stop();
      });
    }

    void RejectUpgrade''')
    # At the return above the context body has already moved into rejection_.
    source = source.replace('body.empty()?rejection_->body():body', 'rejection_->body()')
    edit('''      ++owner_.rejected_connections_;
      rejection_.emplace(status, upgrade_request_.version());''',
         '''      ++owner_.rejected_connections_;
      if(lane_post_)owner_.lane_trace_.Status(*lane_post_,static_cast<unsigned>(status));
      rejection_.emplace(status, upgrade_request_.version());''')
    edit('''          [self = shared_from_this()](boost::system::error_code, std::size_t) {
            self->Finish();
          });
    }

    void StartMedia''',
         '''          [self = shared_from_this()](boost::system::error_code error, std::size_t) {
            if(self->lane_post_ && !error)self->owner_.lane_trace_.Ack(*self->lane_post_);
            self->Finish();
          });
    }

    void StartMedia''')
    edit('''        owner_.ReleaseRole(access_->role,media_,exchange_);
      }''',
         '''        owner_.ReleaseRole(access_->role,media_,exchange_);
        if(lane_phase_)owner_.lane_trace_.Finish(lane_phase_,lane_get_written_);
      }''')
    edit('    bool exchange_ = false;', '''    unsigned exchange_ = 0;
    unsigned lane_phase_ = 0;
    bool lane_get_written_ = false;
    std::optional<vision_live_lanes::PostRef> lane_post_;''')
    edit('AuthorizePeer(SSL *ssl_handle,bool media=false,bool exchange=false)',
         'AuthorizePeer(SSL *ssl_handle,bool media=false,unsigned exchange=0,unsigned phase=0)')
    edit('''      if(!config_.vision_camera || (!config_.vision_context_read && !config_.vision_assessment_publish) || access->role!=VissClientRole::SelectedPlatformUnit || active_exchange_!=0)return std::nullopt;
      ++active_exchange_;return access;''',
         '''      if(!config_.vision_camera || access->role!=VissClientRole::SelectedPlatformUnit || exchange>2 ||
          (exchange==1?!config_.vision_context_read:!config_.vision_assessment_publish))return std::nullopt;
      if(phase && (active_exchange_[0] || active_exchange_[1] || !lane_trace_.Arm(phase)))return std::nullopt;
      if(active_exchange_[exchange-1] || (!lane_trace_.Split() && (active_exchange_[0] || active_exchange_[1])))return std::nullopt;
      ++active_exchange_[exchange-1];return access;''')
    edit('''  void ReleaseRole(VissClientRole role,bool media=false,bool exchange=false) {
    if(exchange){if(active_exchange_>0)--active_exchange_;return;}''',
         '''  void ReleaseRole(VissClientRole role,bool media=false,unsigned exchange=0) {
    if(exchange){if(active_exchange_[exchange-1]>0)--active_exchange_[exchange-1];return;}''')
    edit('+active_media_+active_exchange_,', '+active_media_+active_exchange_[0]+active_exchange_[1],')
    edit('  std::uint64_t active_exchange_=0;',
         '  std::array<std::uint64_t,2> active_exchange_{};\n  vision_live_lanes::Trace lane_trace_;')
    return source


def pin(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def compile_runtime(scratch,*,product=False):
    source = GATEWAY/'src/viss_server.cpp'
    original = source.read_bytes()
    assert product or original == subprocess.check_output(['/usr/bin/git','show',GATEWAY_REV+':src/viss_server.cpp'], cwd=GATEWAY), 'LANES_GATEWAY_SOURCE_PIN'
    link = shlex.split((BUILD/'CMakeFiles/carla-ego-runtime.dir/link.txt').read_text())
    flags = (BUILD/'CMakeFiles/carla-ego-runtime-viss.dir/flags.make').read_text().splitlines()
    flags = [item for prefix in ('CXX_FLAGS', 'CXX_DEFINES', 'CXX_INCLUDES')
             for line in flags if line.startswith(prefix+' = ') for item in shlex.split(line.split(' = ',1)[1])]
    assert link[0]=='/usr/bin/c++' and link[link.index('-o')+1]=='carla-ego-runtime' and flags, 'LANES_LINK_RECIPE_CHANGED'
    target=scratch/'carla-ego-runtime';generated=scratch/'viss_server_lanes.cpp';obj=scratch/'viss_server_lanes.o'
    if not product:generated.write_text(generate(original.decode()))
    link[link.index('-o')+1]=str(target)
    link.insert(link.index('-o'),str(obj))
    for i,arg in enumerate(link):
        if arg in (str(OPENSSL/'lib/libssl.dylib'),str(OPENSSL/'lib/libcrypto.dylib')):
            link[i]=str(Path(arg).with_suffix('.a'))
    inputs=[(BUILD/arg) for arg in link if arg.endswith(('.a','.o')) and arg!=str(obj)]
    assert len(inputs)>=15 and not any(arg.endswith('.dylib') for arg in link),'LANES_LINK_INPUT_SCOPE'
    before={str(p):pin(p) for p in inputs};env=dict(os.environ,TMPDIR=str(scratch),CLANG_MODULE_CACHE_PATH=str(scratch/'clang-cache'))
    header=GATEWAY/'src/vision_request_slots.hpp';header_pin=pin(header) if product else None
    unit=source if product else generated
    includes=[] if product else ['-I'+str(HERE)]
    subprocess.run(['/usr/bin/c++',*flags,*includes,'-c',str(unit),'-o',str(obj)],cwd=scratch,env=env,check=True,timeout=120)
    subprocess.run(link,cwd=BUILD,env=env,check=True,timeout=80)
    deps=subprocess.check_output(['/usr/bin/otool','-L',str(target)],text=True).splitlines()[1:]
    assert deps and all(line.strip().startswith(('/usr/lib/','/System/Library/')) for line in deps),'LANES_RUNTIME_DEPENDENCIES'
    assert 'arm64' in subprocess.check_output(['/usr/bin/file','-b',str(target)],text=True),'LANES_RUNTIME_ARCH'
    subprocess.run(['/usr/bin/codesign','--verify','--strict',str(target)],check=True,timeout=10)
    assert all(pin(Path(p))==sha for p,sha in before.items()) and source.read_bytes()==original,'LANES_INPUT_MUTATED'
    if product:
        assert pin(header)==header_pin and b'X-SDV-Vision-Lanes' not in target.read_bytes(),'PRODUCT_GATEWAY_INPUT_OR_HOOKS_INVALID'
        return target,dict(runtimeSha256=pin(target),sourceSha256=hashlib.sha256(original).hexdigest(),slotsSha256=header_pin,
            reusedInputs=len(before),onlyVissServerRecompiled=True,existingCarlaObjectsReused=True,diagnosticDelayOrHeaders=False)
    return target,dict(runtimeSha256=pin(target),upstreamSha256=hashlib.sha256(original).hexdigest(),
        generatedSha256=pin(generated),traceSha256=pin(HERE/'vision_exchange_live_lanes_trace.hpp'),
        reusedInputs=len(before),onlyVissServerRecompiled=True,existingCarlaObjectsReused=True)
