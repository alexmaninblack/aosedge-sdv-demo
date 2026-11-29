// SPDX-FileCopyrightText: 2026 maninblack
// SPDX-License-Identifier: MIT
#pragma once

#include <array>
#include <atomic>
#include <chrono>
#include <cstdint>

// Test executor only: closed numeric cross-thread observation, no new endpoint.
namespace vision_lanes_fixture {
inline std::int64_t Now() {
  return std::chrono::duration_cast<std::chrono::nanoseconds>(
      std::chrono::steady_clock::now().time_since_epoch()).count();
}
inline std::atomic<std::int64_t> get_begin{0},get_write_begin{0},get_release{0};
inline std::array<std::atomic<std::int64_t>,2> post_admitted{},post_written{};
inline unsigned post_count=0;  // Gateway event-loop thread only.

inline bool BeginGet() {
  std::int64_t empty=0;
  return get_begin.compare_exchange_strong(empty,Now());
}

inline unsigned AdmitPost(bool get_slot_active) {
  if (!get_slot_active||!get_begin.load()||get_release.load()||post_count>=2)return 0;
  post_admitted[post_count].store(Now());
  return ++post_count;
}
} // namespace vision_lanes_fixture
