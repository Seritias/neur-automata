#pragma once

#include <array>
#include <cstdint>
#include <string>
#include <string_view>

namespace neur {

// The game's CharName key (14c050): reflected CRC-32 of the ASCII-lowercased
// code, top bit cleared. Codes longer than 0x7f characters hash to 0.
constexpr uint32_t charname_hash(std::string_view code) {
  if (code.size() > 0x7f)
    return 0;
  uint32_t crc = ~0u;
  for (char c : code) {
    const auto byte = static_cast<uint8_t>(c >= 'A' && c <= 'Z' ? c - 'A' + 'a' : c);
    crc ^= byte;
    for (int bit = 0; bit < 8; ++bit)
      crc = crc & 1 ? (crc >> 1) ^ 0xedb88320u : crc >> 1;
  }
  return ~crc & 0x7fffffffu;
}

// The composer (8b8320) uses the xti option when present, otherwise the
// message id's suffix (M1050_S0197_G0010_300_n02 -> n02).
inline std::string speaker_code(std::string_view id, std::string_view xti) {
  if (!xti.empty())
    return std::string(xti);
  const auto at = id.find_last_of('_');
  return at == std::string_view::npos ? std::string() : std::string(id.substr(at + 1));
}

// The game looks up two characters under another code when its texts are English.
constexpr std::string_view english_code(std::string_view code) {
  if (code == "vw")
    return "simone";
  if (code == "sarutoru")
    return "jean";
  return code;
}

// One composed message: the bytes it appended to its window's raw buffer, and
// who the game says speaks it.
struct SpeakerRecord {
  uint64_t from{}, to{};
  bool has_id{}, masked{};
  std::string code, name; // name: the game's English CharName, when it has one
};

// What Neuro hears as the speaker. A masked line names nobody: its code often
// spells out the hidden identity, such as "(adam)".
inline std::string spoken_speaker(const SpeakerRecord &r) {
  if (r.masked || !r.has_id || r.name == "-") // "-" stands for a speaker without a name
    return {};
  if (!r.name.empty())
    return r.name;
  return r.code.starts_with('(') ? std::string() : r.code;
}

// Recent messages of one window. The composer only appends, so a message that
// starts before an older one ended means the buffer was reset.
class SpeakerLog {
public:
  void add(SpeakerRecord record) {
    for (auto &old : ring_)
      if (old.to > record.from)
        old = {};
    ring_[next_++ % ring_.size()] = std::move(record);
  }
  const SpeakerRecord *find(uint64_t cursor) const {
    for (const auto &r : ring_)
      if (r.to > r.from && r.from <= cursor && cursor < r.to)
        return &r;
    return nullptr;
  }

private:
  std::array<SpeakerRecord, 64> ring_{};
  size_t next_{};
};

} // namespace neur
