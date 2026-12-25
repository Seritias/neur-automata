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
    rows.push_back({handle, 40.0f + handle / 100.0f, Aggression::aggressive});
  // Each pin has a distinct winner outside the first 128 ordinary aggressors.
  rows[499] = {500, 75.0f, Aggression::aggressive}; // focus
  rows[498] = {499, 1.0f, Aggression::aggressive};  // nearest
  rows[497] = {498, 2.0f, Aggression::passive};
  rows[496] = {497, 3.0f, Aggression::unknown};
  auto handles = selected_handles(rows);
  assert(handles.size() == 128);
  assert(std::set<uint32_t>(handles.begin(), handles.end()).size() == 128);
  for (uint32_t pinned : {500u, 499u, 498u, 497u})
    assert(std::find(handles.begin(), handles.end(), pinned) != handles.end());
  assert(handles[0] == 500 && handles[1] == 499 && handles[2] == 498 &&
         handles[3] == 497);
  // The rest of a crowded result remains aggressive until every such row fits.
  for (size_t i = 4; i < handles.size(); ++i)
    assert(handles[i] <= 496);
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
  for (uint32_t pinned : {500u, 499u, 498u, 497u, 494u})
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
