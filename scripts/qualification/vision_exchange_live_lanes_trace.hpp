// SPDX-FileCopyrightText: 2026 maninblack
// SPDX-License-Identifier: MIT
#pragma once

#include <cstdlib>
#include <ctime>
#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>

// One private, bounded A/B experiment. All calls are on the Gateway event loop.
namespace vision_live_lanes {
namespace j = boost::json;
inline std::uint64_t Now() { return clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW); }

struct PostRef { unsigned phase; std::size_t row; };
struct Trace {
  unsigned phase=0;
  std::uint64_t start=0, before_write=0, get_frame=0;
  bool holding=false, finished=true, overflow=false;
  j::array posts;
  j::object observation;

  bool Arm(unsigned next) {
    if (!std::getenv("SDV_VISION_LANES_TRACE") || !finished || next!=phase+1 || next>2) return false;
    phase=next; start=before_write=get_frame=0; posts.clear(); observation.clear();
    finished=false; overflow=false; return true;
  }
  bool Split() const { return phase==2; }
  bool Holding() const { return holding && !before_write; }
  void Begin(unsigned current,std::string_view body) {
    if (current!=phase) return;
    try {get_frame=j::parse(body).as_object().at("frame").as_object().at("frame").to_number<std::uint64_t>();}
    catch (const std::exception &) {}
    start=Now();holding=true;
  }
  std::optional<PostRef> Post(std::string_view body) {
    if(posts.size()>=8){overflow=true;return {};}
    auto row=j::object{{"beginNs",Now()},{"frame",nullptr},{"sequence",nullptr},{"status",0},{"ackNs",nullptr}};
    try {
      const auto message=j::parse(body);const auto &obj=message.as_object();
      const auto &assess=obj.contains("assessment")?obj.at("assessment").as_object():obj;
      row["frame"]=assess.at("frames").as_array().back().as_object().at("frame").to_number<std::uint64_t>();
      row["sequence"]=assess.at("producer").as_object().at("sequence").to_number<std::uint64_t>();
    }catch(const std::exception &){}
    posts.push_back(std::move(row));return PostRef{phase,posts.size()-1};
  }
  void Status(PostRef ref,unsigned status) {
    if(ref.phase==phase && !finished) posts[ref.row].as_object()["status"]=status;
  }
  void Ack(PostRef ref) {
    if(ref.phase==phase && !finished) posts[ref.row].as_object()["ackNs"]=Now();
  }
  void BeforeWrite(std::string_view wire) {
    before_write=Now();
    try {
      const auto row=j::parse(wire).as_object();const auto &age=row.at("captureAgeMs");
      observation={{"available",row.at("state")=="AVAILABLE"}, {"stale",row.at("reason")=="RESULT_STALE"},
        {"ageMs",age.is_number()?age:j::value(nullptr)}, {"frame",row.at("frame")},{"sequence",row.at("sequence")}};
    }catch(const std::exception &){}
  }
  void Finish(unsigned current,bool ok) {
    if(current!=phase || finished)return;
    const auto release=Now();holding=false;finished=true;
    const auto text=j::serialize(j::object{{"phase",phase},{"getFrame",get_frame},{"getBeginNs",start},
      {"getWriteNs",before_write},{"getReleaseNs",release},{"getWriteOk",ok},{"overflow",overflow},
      {"posts",posts},{"atGetWrite",observation}})+"\n";
    const auto path=std::getenv("SDV_VISION_LANES_TRACE");if(!path || text.size()>4096)return;
    const int fd=open(path,O_WRONLY|O_APPEND|O_NOFOLLOW|O_CLOEXEC);if(fd<0)return;
    struct stat st{};
    if(fstat(fd,&st)==0 && S_ISREG(st.st_mode) && st.st_uid==getuid() && (st.st_mode&077)==0 && st.st_size<=4096){
      const auto written=write(fd,text.data(),text.size());(void)written;
    }
    close(fd);
  }
};
}  // namespace vision_live_lanes
