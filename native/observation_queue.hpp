#pragma once

#include <array>
#include <atomic>
#include <cstdint>
#include <cstring>
#include <mutex>

namespace niero {

struct Observation {
  enum class Kind : uint8_t { ui_text, subtitle } kind{};
  uint64_t seq{}, tick_ms{}, first_tick_ms{};
  uint32_t caller_rva{}, selected_id{}, repeat_count{1};
  uint8_t channel{};
  char text[2001]{}, outcome[40]{}, dialogue_id[40]{};
};

class ObservationQueue {
public:
  static constexpr size_t capacity = 128;
  static constexpr size_t high_capacity = 32;
  static constexpr size_t low_capacity = capacity - high_capacity;

  bool try_push(Observation value) noexcept {
    if (!value.seq) value.seq = next_seq_.fetch_add(1, std::memory_order_relaxed) + 1;
    if (!mutex_.try_lock()) {
      dropped_.fetch_add(1, std::memory_order_relaxed);
      return false;
    }
    std::lock_guard<std::mutex> lock(mutex_, std::adopt_lock);
    value.first_tick_ms = value.tick_ms;
    const bool high = value.kind == Observation::Kind::subtitle ||
        std::strcmp(value.outcome, "promoted") == 0 ||
        std::strcmp(value.outcome, "speaker_attached") == 0 ||
        std::strcmp(value.outcome, "objective") == 0;
    const bool coalescible = std::strcmp(value.outcome, "promoted") != 0;
    if (coalescible) {
      const uint64_t hash = fingerprint(value);
      for (auto &seen : recent_) {
        if (seen.hash != hash || !seen.tick_ms || value.tick_ms < seen.tick_ms ||
            value.tick_ms - seen.tick_ms > 2000) continue;
        seen.tick_ms = value.tick_ms;
        const auto count = high ? high_size_ : low_size_;
        for (size_t i = 0; i < count; ++i) {
          auto &queued = high ? high_[(high_head_ + i) % high_capacity]
                              : low_[(low_head_ + i) % low_capacity];
          if (queued.seq == seen.seq) {
            queued.tick_ms = value.tick_ms;
            ++queued.repeat_count;
            break;
          }
        }
        deduped_.fetch_add(1, std::memory_order_relaxed);
        return true;
      }
    }
    if (!high) {
      if (low_size_ == low_capacity) {
        dropped_.fetch_add(1, std::memory_order_relaxed);
        return false;
      }
      low_[(low_head_ + low_size_++) % low_capacity] = value;
    } else {
      if (high_size_ == high_capacity) {
        dropped_.fetch_add(1, std::memory_order_relaxed);
        return false;
      }
      high_[(high_head_ + high_size_++) % high_capacity] = value;
    }
    if (coalescible)
      recent_[recent_cursor_++ % recent_.size()] =
          {fingerprint(value), value.seq, value.tick_ms};
    return true;
  }

  bool try_pop(Observation &out) noexcept {
    if (!mutex_.try_lock()) return false;
    std::lock_guard<std::mutex> lock(mutex_, std::adopt_lock);
    if (high_size_) {
      out = high_[high_head_];
      high_head_ = (high_head_ + 1) % high_capacity;
      --high_size_;
      return true;
    }
    if (!low_size_) return false;
    out = low_[low_head_];
    low_head_ = (low_head_ + 1) % low_capacity;
    --low_size_;
    return true;
  }

  uint64_t dropped() const noexcept { return dropped_.load(std::memory_order_relaxed); }
  uint64_t deduped() const noexcept { return deduped_.load(std::memory_order_relaxed); }

private:
  struct Seen { uint64_t hash{}, seq{}, tick_ms{}; };
  static uint64_t fingerprint(const Observation &value) noexcept {
    uint64_t hash = 1469598103934665603ull;
    const auto mix = [&](const unsigned char *bytes, size_t length) {
      for (size_t i = 0; i < length; ++i) {
        hash ^= bytes[i];
        hash *= 1099511628211ull;
      }
    };
    mix(reinterpret_cast<const unsigned char *>(&value.kind), sizeof(value.kind));
    mix(reinterpret_cast<const unsigned char *>(&value.caller_rva), sizeof(value.caller_rva));
    mix(reinterpret_cast<const unsigned char *>(&value.selected_id), sizeof(value.selected_id));
    mix(reinterpret_cast<const unsigned char *>(&value.channel), sizeof(value.channel));
    mix(reinterpret_cast<const unsigned char *>(value.text), std::strlen(value.text));
    mix(reinterpret_cast<const unsigned char *>(value.outcome), std::strlen(value.outcome));
    mix(reinterpret_cast<const unsigned char *>(value.dialogue_id), std::strlen(value.dialogue_id));
    return hash;
  }
  std::array<Observation, high_capacity> high_{};
  std::array<Observation, low_capacity> low_{};
  std::array<Seen, 64> recent_{};
  std::mutex mutex_;
  size_t high_head_{}, high_size_{}, low_head_{}, low_size_{}, recent_cursor_{};
  std::atomic<uint64_t> next_seq_{}, dropped_{}, deduped_{};
};

} // namespace niero
