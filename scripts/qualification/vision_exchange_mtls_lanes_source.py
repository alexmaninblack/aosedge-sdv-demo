# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Exact transformation of one C++ source into the isolated executor TU only."""


def generate(original):
    source=original
    def change(before,after):
        nonlocal source
        if source.count(before)!=1:raise ValueError('LANES_FIXTURE_SOURCE_ANCHOR_CHANGED')
        source=source.replace(before,after,1)

    change('#include "carla_ego_runtime/viss_server.hpp"',
           '#include "carla_ego_runtime/viss_server.hpp"\n#include "vision_exchange_mtls_lanes_hooks.hpp"')
    change('+ (config_.vision_context_read || config_.vision_assessment_publish ? 1 : 0);',
           '+ (config_.vision_context_read ? 1 : 0) + (config_.vision_assessment_publish ? 1 : 0);')
    change('''        const auto access=owner_.AuthorizePeer(websocket_.next_layer().native_handle(),false,true);
        if(!access){RejectUpgrade(http::status::forbidden);return;}access_=*access;exchange_=true;''',
           '''        const unsigned lane=context_path?1U:2U;
        const auto access=owner_.AuthorizePeer(websocket_.next_layer().native_handle(),false,lane);
        if(!access){RejectUpgrade(http::status::forbidden);return;}access_=*access;exchange_=lane;''')
    change('''          const auto reason=config_.vision_camera->exchange()->Publish(upgrade_request_.body());status=http::status::accepted;
          body=json::serialize''',
           '''          const auto reason=config_.vision_camera->exchange()->Publish(upgrade_request_.body());status=http::status::accepted;
          if(reason=="CURRENT")fixture_post_index_=vision_lanes_fixture::AdmitPost(owner_.active_exchange_[0]!=0);
          body=json::serialize''')
    change('''      http::async_write(websocket_.next_layer(),*rejection_,[self=shared_from_this()](boost::system::error_code,std::size_t){self->Stop();});
    }

    void RejectUpgrade''',
           '''      if(context && status==http::status::ok && target.ends_with("&frame=5") && vision_lanes_fixture::BeginGet()){
        fixture_delayed_get_=true;
        timer_.expires_after(std::chrono::milliseconds(300));
        timer_.async_wait([self=shared_from_this()](boost::system::error_code error){
          if(!error && !self->finished_){
            vision_lanes_fixture::get_write_begin.store(vision_lanes_fixture::Now());
            self->WriteFixtureVisionResponse();
          }
        });
      }else if(fixture_post_index_==1){
        // Keep one POST ACK pending so the same-method limit/deadline can be checked.
        timer_.expires_after(std::chrono::milliseconds(120));
        timer_.async_wait([self=shared_from_this()](boost::system::error_code error){
          if(!error && !self->finished_)self->WriteFixtureVisionResponse();
        });
      }else WriteFixtureVisionResponse();
    }

    void WriteFixtureVisionResponse(){
      http::async_write(websocket_.next_layer(),*rejection_,[self=shared_from_this()](boost::system::error_code error,std::size_t){
        if(!error && self->fixture_post_index_)
          vision_lanes_fixture::post_written[self->fixture_post_index_-1].store(vision_lanes_fixture::Now());
        self->Stop();
      });
    }

    void RejectUpgrade''')
    change('''        owner_.ReleaseRole(access_->role,media_,exchange_);
      }''',
           '''        owner_.ReleaseRole(access_->role,media_,exchange_);
        if(fixture_delayed_get_)vision_lanes_fixture::get_release.store(vision_lanes_fixture::Now());
      }''')
    change('    bool exchange_ = false;', '''    unsigned exchange_ = 0;
    unsigned fixture_post_index_ = 0;
    bool fixture_delayed_get_ = false;''')
    change('AuthorizePeer(SSL *ssl_handle,bool media=false,bool exchange=false)',
           'AuthorizePeer(SSL *ssl_handle,bool media=false,unsigned exchange=0)')
    change('''      if(!config_.vision_camera || (!config_.vision_context_read && !config_.vision_assessment_publish) || access->role!=VissClientRole::SelectedPlatformUnit || active_exchange_!=0)return std::nullopt;
      ++active_exchange_;return access;''',
           '''      if(!config_.vision_camera || access->role!=VissClientRole::SelectedPlatformUnit ||
          exchange>2 || (exchange==1?!config_.vision_context_read:!config_.vision_assessment_publish) || active_exchange_[exchange-1]!=0)return std::nullopt;
      ++active_exchange_[exchange-1];return access;''')
    change('''  void ReleaseRole(VissClientRole role,bool media=false,bool exchange=false) {
    if(exchange){if(active_exchange_>0)--active_exchange_;return;}''',
           '''  void ReleaseRole(VissClientRole role,bool media=false,unsigned exchange=0) {
    if(exchange){if(active_exchange_[exchange-1]>0)--active_exchange_[exchange-1];return;}''')
    change('+active_media_+active_exchange_,','+active_media_+active_exchange_[0]+active_exchange_[1],')
    change('  std::uint64_t active_exchange_=0;', '  std::array<std::uint64_t,2> active_exchange_{};')
    return source
