// SPDX-FileCopyrightText: 2026 maninblack
// SPDX-License-Identifier: MIT
// Reuse only the established test PKI, mTLS media and assignment helpers.
// The server, camera, and result admission link from existing Gateway archives.
#define main existing_viss_network_test_main
#include "viss_network_test.cpp"
#undef main
#ifdef VISION_MTLS_LANES_FIXTURE
#include "vision_exchange_mtls_lanes_hooks.hpp"
#endif

namespace {
void Need(bool value) {
  if (!value) throw std::runtime_error("fixture precondition");
}

constexpr std::array units{"11111111-2222-4333-8444-555555555555", "22222222-3333-4444-8555-666666666666"};
constexpr std::array nodes{"aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee", "bbbbbbbb-cccc-4ddd-8eee-ffffffffffff"};
constexpr auto source = "33333333-4444-4555-8666-777777777777";

void Send(const json::object &value) { std::cout << json::serialize(value) << std::endl; }

int Run() {
  umask(0077);
  EphemeralPki pki;
  pki.Initialize();
  const auto server_id = pki.Server();
  const auto dashboard = pki.Client("dashboard", "urn:aosedge:demo:viss-client:v1:engineering-dashboard");
  const auto client = [&](std::size_t i, std::string role, std::string name) {
    return pki.Client(name+std::to_string(i), "urn:aosedge:demo:viss-client:v1:"+role+":"+units[i]+":"+nodes[i]);
  };
  const std::array selected{client(0,"selected-platform-unit","selected"), client(1,"selected-platform-unit","selected")};
  const std::array runtime{client(0,"platform-update-runtime","runtime"), client(1,"platform-update-runtime","runtime")};
  carla_ego_runtime::LatestVssSignalStore store;
  carla_ego_runtime::VissServerConfig config;
  config.bind_address="127.0.0.1";
  config.port=0;
  config.certificate_chain_file=server_id.certificate.string();
  config.private_key_file=server_id.private_key.string();
  config.strict_client_authentication=true;
  config.client_trust_bundle_file=pki.ca_file().string();
  config.assignment_socket_file=pki.assignment_socket().string();
  config.initial_assignment_generation=0;
  config.engineering_dashboard_certificate_sha256=dashboard.fingerprint;
  config.vision_camera=std::make_shared<carla_ego_runtime::VisionCameraFrames>(source,true);
  config.vision_context_read=true;
  config.vision_assessment_publish=true;
  carla_ego_runtime::VissServer server(store,config);
  server.Start();
  const auto port=server.bound_port();
  Need(port!=0);
  // Private parent-child control pipe only. No secret bytes are emitted.
  Send({{"ready",true},{"port",port},{"pki",pki.directory().string()}});
  int current=-1;
  std::uint64_t generation=0,frame=0;
  std::unique_ptr<MediaClient> media;
  std::string previous_epoch;
  const auto assignment=[&](const std::string &request) {
    return json::parse(AssignmentRequest(pki.assignment_socket(),request)).as_object();
  };
  const auto status=[&]() {
    return assignment(R"({"schemaVersion":1,"action":"status","requestId":"mtls-fixture-read"})");
  };
  std::string cmd;
  for (int n=0;n<32&&std::getline(std::cin,cmd);++n) {
    Need(cmd.size()<16);
    if (cmd=="stop") {
      media.reset();server.Stop();
      Need(!std::filesystem::exists(pki.assignment_socket()));
      Send({{"stopped",true}});return 0;
    }
    if (cmd=="select0"||cmd=="select1") {
      const int next=cmd.back()-'0';
      Need(current!=next);
      if (current>=0) {
        const auto detached=assignment(DetachRequest(generation,units[current],nodes[current]));
        Need(detached.at("result")=="ACCEPTED"&&detached.at("assignmentGeneration").to_number<std::uint64_t>()==++generation);
        media.reset();
        Need(!config.vision_camera->exchange()->Latest()&&!config.vision_camera->exchange()->Display());
      }
      const auto switched=assignment(SelectRequest(generation,units[next],nodes[next],selected[next],runtime[next]));
      Need(switched.at("result")=="ACCEPTED"&&switched.at("assignmentGeneration").to_number<std::uint64_t>()==++generation);
      current=next;
      media=std::make_unique<MediaClient>(port,pki.ca_file(),selected[next]);
      Need(media->header.starts_with("HTTP/1.1 200 OK\r\n"));
      const auto epoch=config.vision_camera->epoch();
      Need(!epoch.empty()&&epoch!=previous_epoch);
      previous_epoch=epoch;
      const auto observation=status();
      Need(observation.at("selectedSource").as_object().at("unitId")==units[current]);
      Need(observation.at("vision").as_object().at("sequence").is_null());
      Send({{"selected",current},{"generation",generation},{"epochChanged",true},{"cleared",true}});
    } else if (cmd=="pair") {
      Need(current>=0);
      json::array frames;
      for (int i=0;i<2;++i) {
        ++frame;
        const auto stamp=static_cast<std::int64_t>(frame*100000000);
        config.vision_camera->exchange()->Snapshot(frame,stamp,3.5);
        Need(config.vision_camera->Publish(frame,stamp,stamp,"fixture-"+std::to_string(frame),previous_epoch));
        const auto latest=config.vision_camera->Latest(frame-1);
        Need(latest&&latest->frame==frame);
        const auto row=json::parse(latest->metadata).as_object();
        frames.push_back(json::object{{"frame",row.at("frame")},{"simulationTimeNs",row.at("simulationTimeNs")},
          {"sensorSimulationTimeNs",row.at("sensorSimulationTimeNs")},{"sha256",row.at("sha256")}});
      }
      Send({{"sourceId",source},{"sourceEpoch",previous_epoch},{"calibrationId",config.vision_camera->calibration_id()},{"frames",frames}});
    } else if (cmd=="status") {
      const auto snapshot=status().at("vision").as_object();
      Send({{"sequence",snapshot.at("sequence")},{"frame",snapshot.at("frame")},
            {"displayPresent",config.vision_camera->exchange()->Display().has_value()}});
#ifdef VISION_MTLS_LANES_FIXTURE
    } else if (cmd=="awaitget"||cmd=="awaitpost"||cmd=="trace") {
      using namespace vision_lanes_fixture;
      if(cmd!="trace"){
        const auto &marker=cmd=="awaitget"?get_begin:post_admitted[0];
        const auto limit=std::chrono::steady_clock::now()+1s;
        while(!marker.load()&&std::chrono::steady_clock::now()<limit)std::this_thread::sleep_for(1ms);
        Need(marker.load()!=0);
      }
      Send({{"getBegin",get_begin.load()},{"getWriteBegin",get_write_begin.load()},{"getRelease",get_release.load()},
        {"postAdmitted",json::array{post_admitted[0].load(),post_admitted[1].load()}},
        {"postWritten",json::array{post_written[0].load(),post_written[1].load()}}});
#endif
    } else throw std::runtime_error("fixture command");
  }
  return 2;
}
} // namespace

int main() {
  try { return Run(); }
  catch (const std::exception &) { std::cout << "{\"fixtureError\":true}" << std::endl;return 1; }
}
