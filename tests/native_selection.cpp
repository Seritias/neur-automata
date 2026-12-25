#include "creature_selection.hpp"

#include <algorithm>
#include <cassert>
#include <cstdint>
#include <limits>
#include <set>
#include <vector>

using neur::Aggression;
using neur::CreatureCandidate;

static std::vector<uint32_t> selected_handles(const std::vector<CreatureCandidate> &rows,
                                               size_t limit = 128) {
  std::vector<uint32_t> handles;
  for (size_t index : neur::select_creatures(rows, 500, limit)) {
    assert(index < rows.size());
    handles.push_back(rows[index].handle);
  }
  return handles;
}

int main() {
  std::vector<CreatureCandidate> rows;
  for (uint32_t handle = 1; handle <= 500; ++handle)
    rows.push_back({handle, 1000, 40.0f + handle / 100.0f,
                    Aggression::aggressive, false});
  // Each pin has a distinct winner outside the first 128 ordinary aggressors.
  rows[499] = {500, 1000, 75.0f, Aggression::aggressive, false}; // focus
  rows[498] = {499, 800, 1.0f, Aggression::aggressive, false};   // nearest
  rows[497] = {498, 1, 79.0f, Aggression::aggressive, false};    // weakest
  rows[496] = {497, 900, 78.0f, Aggression::aggressive, true};  // protect
  rows[495] = {496, 800, 2.0f, Aggression::passive, false};     // passive
  rows[494] = {495, 800, 3.0f, Aggression::unknown, false};     // unknown
  auto handles = selected_handles(rows);
  assert(handles.size() == 128);
  assert(std::set<uint32_t>(handles.begin(), handles.end()).size() == 128);
  for (uint32_t pinned : {500u, 499u, 498u, 497u, 496u, 495u})
    assert(std::find(handles.begin(), handles.end(), pinned) != handles.end());
  assert(handles[0] == 500 && handles[1] == 499 && handles[2] == 498 &&
         handles[3] == 497 && handles[4] == 496 && handles[5] == 495);
  // The rest of a crowded result remains aggressive until every such row fits.
  for (size_t i = 6; i < handles.size(); ++i)
    assert(handles[i] <= 494);
  assert(selected_handles(rows, 3) == std::vector<uint32_t>({500, 499, 498}));

  std::reverse(rows.begin(), rows.end());
  assert(selected_handles(rows) == handles);
  std::rotate(rows.begin(), rows.begin() + 173, rows.end());
  assert(selected_handles(rows) == handles);
  assert(neur::select_creatures(rows, 0, 0).empty());

  auto with_human = neur::select_creatures(rows, 500, 128, 494);
  assert(with_human.size() == 128);
  assert(rows[with_human[0]].handle == 500);
  assert(rows[with_human[1]].handle == 494);
  std::set<uint32_t> pinned_handles;
  for (size_t index : with_human) pinned_handles.insert(rows[index].handle);
  for (uint32_t pinned : {500u, 499u, 498u, 497u, 496u, 495u, 494u})
    assert(pinned_handles.contains(pinned));
  assert(pinned_handles.size() == 128);
  assert(neur::select_creatures(rows, 500, 128, 500) ==
         neur::select_creatures(rows, 500, 128));

  // The fourth number of a position is whatever the game left there.
  const float nan = std::numeric_limits<float>::quiet_NaN();
  const float inf = std::numeric_limits<float>::infinity();
  for (float w : {nan, inf, 0.0f, 1.0f}) {
    std::array<float, 4> flyer{507.0f, -71.1f, 685.8f, w};
    assert(neur::usable_position(flyer));
    assert(flyer[3] == 1.0f);
  }
  for (float bad : {nan, inf, 1e6f}) {
    std::array<float, 4> broken{507.0f, bad, 685.8f, 1.0f};
    assert(!neur::usable_position(broken));
  }
}
