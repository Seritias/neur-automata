#define WIN32_LEAN_AND_MEAN
#include <MinHook.h>
#include <xmmintrin.h>
#include "addresses.hpp"
#include "code_checks.hpp"
#include "combat_state.hpp"
#include "projectiles.hpp"
#include "enemy_intel.hpp"
#include "location.hpp"
#include "speakers.hpp"
#include "choices.hpp"
#include "game_ray.hpp"
#include "hacking.hpp"
#include "navigation.hpp"
#include "objective.hpp"
#include "moments.hpp"
#include "creature_selection.hpp"
#include "documents.hpp"
#include "endings.hpp"
#include "fishing.hpp"
#include "flight.hpp"
#include "frame_budget.hpp"
#include "game_mode.hpp"
#include "player_state.hpp"
#include "pod_state.hpp"
#include "program_aim.hpp"
#include "program_credit.hpp"
#include "program_kit.hpp"
#include "programs.hpp"
#include "protocol.hpp"
#include "quests.hpp"
#include "input_sources.hpp"
#include "observation_queue.hpp"
#include "partner_stance.hpp"
#include "picture.hpp"
#include "pod_beam.hpp"
#include "pod_control.hpp"
#include "pod_lease.hpp"
#include "program_state.hpp"
#include "scanner.hpp"
#include "shot_object.hpp"
#include "styled_text.hpp"
#include "target_point.hpp"
#include "taunt.hpp"
#include "text_markup.hpp"
#include "two_bodies.hpp"
#include <algorithm>
#include <array>
#include <atomic>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <deque>
#include <mutex>
#include <optional>
#include <span>
#include <nlohmann/json.hpp>
#include <sstream>
#include <string>
#include <unordered_map>
#include <unordered_set>
#include <utility>
#include <vector>
#include <windows.h>
#include <winsock2.h>
#include <ws2tcpip.h>

using json = nlohmann::json;

// One translation unit in parts. Each part needs those before it and says at its top what
// it holds.
#include "shared_state.hpp"
#include "game_memory.hpp"
#include "program_hooks.hpp"
#include "aim_hooks.hpp"
#include "control_hooks.hpp"
#include "dialogue_hooks.hpp"
#include "choice_hooks.hpp"
#include "credits_hooks.hpp"
#include "scene_hooks.hpp"
#include "android_hooks.hpp"
#include "hacking_hooks.hpp"
static std::optional<neur::CameraAxes> camera_axes();
#include "hack_board_hooks.hpp"
#include "item_hooks.hpp"
#include "title_logo_hooks.hpp"
#include "probe_hooks.hpp"
#include "startup.hpp"
#include "samples.hpp"
#include "snapshot.hpp"
static std::string observation_line(uint64_t seq, uint64_t tick,
                                    const char *kind, const json &data) {
  return encode(json{{"type", "event"}, {"schema", 1}, {"session", session},
                     {"process_id", GetCurrentProcessId()},
                     {"native_seq", seq}, {"tick_ms", tick}, {"kind", kind},
                     {"data", data}}) + "\n";
}
static std::string queued_observation_line(const neur::Observation &event) {
  json data = {{"text", event.text}, {"outcome", event.outcome},
               {"repeat_count", event.repeat_count},
               {"first_tick_ms", event.first_tick_ms}};
  if (event.dialogue_id[0]) data["dialogue_id"] = event.dialogue_id;
  data["caller_rva"] = hex(event.caller_rva);
  return observation_line(event.seq, event.tick_ms, "ui_text", data);
}
static std::string native_state_line(uint64_t snapshot_seq) {
  const auto tick = now_ms();
  const auto player = player_valid ? player_sample.behavior : uintptr_t{};
  uintptr_t panel{};
  const bool panel_read = build &&
      read_at(exe_base + build->message_manager + 0x378, panel);
  std::array<uint32_t, 3> source_words{};
  const bool source_read = player && read_at(player + 0xca0 + 0x720, source_words);
  const auto last_input = last_player_input.load();
  const bool talking = panel_read && panel;
  const bool world = player_valid && !talking && player_sample.health > 0 &&
                     neur::input_recent(tick, last_input);
  json missing = json::array();
  uint32_t candidate_count = 0, excluded_count = 0;
  for (const auto &e : entity_samples) {
    float distance{};
    if (reported_creature(e, distance)) ++candidate_count;
    else if (e.type.starts_with(".?AVEm")) ++excluded_count;
    if (wildlife(e) || (e.object_id & 0xffff0000) != 0x20000 ||
        missing.size() >= 12) continue;
    char id[7]{};
    snprintf(id, sizeof(id), "em%04x", e.object_id & 0xffff);
    if (creature_names.contains(id)) continue;
    bool seen = false;
    for (const auto &row : missing) if (row["em_id"] == id) { seen = true; break; }
    if (!seen) missing.push_back({{"em_id", id}, {"object_id", hex(e.object_id)},
                                  {"model", hex(e.model)}, {"class", e.type}});
  }
  const auto flags = read_game_flags();
  uint32_t phase{}, flight_attached{};
  char subphase[33]{};
  if (build) {
    read_at(exe_base + build->phase, phase);
    read_bytes(exe_base + build->subphase, subphase, 32);
    if (player) read_at(player + 0x15b60, flight_attached);
  }
  for (auto &c : subphase)
    if (c && (c < 32 || c > 126)) c = '?';
  json data = {{"snapshot_seq", snapshot_seq},
               {"sampled_after_snapshot", true},
               {"game_flags", {{"read", flags.read}, {"sta", hex(flags.sta)},
                               {"stop", hex(flags.stop)}, {"stop2", hex(flags.stop2)},
                               {"game", hex(flags.game)}, {"game_mode", flags.game_mode},
                               {"scene_state", flags.scene_state},
                               {"continue_state", flags.continue_state},
                               {"area", flags.area}, {"phase", hex(phase)},
                               {"subphase", std::string(subphase)},
                               {"flight_attached", flight_attached},
                               {"gameplay", gameplay_now.load()}}},
               {"player_valid", player_valid},
               {"player_handle", player_valid ? hex(player_sample.handle) : ""},
               {"player_position", player_valid ? json(player_sample.position) : json(nullptr)},
               {"player_health", player_valid ? json(player_sample.health) : json(nullptr)},
               {"mode_evidence", {{"panel_read", panel_read}, {"panel_open", talking},
                                   {"input_age_ms", neur::input_age(tick, last_input)},
                                   {"world_predicate", world}}},
               {"input_permissions", {{"read", source_read},
                                       {"source_words", source_read ? json(source_words) : json(nullptr)}}},
               {"hooks", {{"input", input_hook_installed.load()},
                           {"render", render_hook_installed.load()},
                           {"aim", aim_hook_installed.load()},
                           {"bullet", bullet_hook_installed.load()},
                           {"laser", laser_hooks_installed.load()}}},
               {"settings", {{"record_observations", record_observations},
                               {"pod_control", enable_pod_control},
                               {"observe_ui_text_log", observe_ui_text}}},
               {"pod", {{"selected", selected_pod().at != 0},
                         {"pod_type", static_cast<int>(selected_pod().type)},
                         {"control_owner", applied_ownership.load()}}},
               {"entity_counts", {{"sampled", entity_samples.size()},
                                    {"reported", candidate_count},
                                    {"excluded_machine", excluded_count}}},
               {"missing_catalog", missing},
               {"loss", {{"queue_dropped", observations.dropped()},
                          {"transport_dropped", observation_transport_dropped.load()},
                          {"render_read_failures", render_read_failures.load()},
                          {"render_utf8_failures", render_utf8_failures.load()},
                          {"coalesced", observations.deduped()},
                          {"hook_errors", hook_errors.load()}}}};
  data["field_failures"] = {{"entity_list", entity_list_failures},
                             {"entity_descriptor", entity_descriptor_failures},
                             {"entity_behavior", entity_behavior_failures},
                             {"entity_position", entity_position_failures}};
  return observation_line(++native_observation_seq, tick, "native_state", data);
}
static void handle_control(const std::string &line) {
  try {
    const auto j = json::parse(line);
    if (j.value("type", std::string()) != "control" ||
        j.value("protocol", 0) != neur::protocol ||
        j.value("session", std::string()) != session)
      return;
    const auto seq = j.at("based_on_seq").get<uint64_t>();
    const auto revision = j.at("revision").get<uint64_t>();
    const auto lease = j.at("lease_ms").get<uint32_t>();
    const auto program_nonce = j.value("program_nonce", uint64_t{});
    if (seq > sequence || sequence - seq > 10 || seq < last_control_seq ||
        revision < last_revision || lease > 1000)
      return;
    const auto creature = [&](const char *key) -> uint32_t {
      if (!j.contains(key) || !j[key].is_string())
        return 0;
      const auto id = j[key].get<std::string>();
      for (const auto &e : entity_samples) {
        float distance{};
        if (reported_creature(e, distance) && id == creature_id(e.handle))
          return e.handle;
      }
      return 0;
    };
    uint32_t target = creature("target");
    const bool wants_target = j.contains("target") && !j["target"].is_null();
    if (wants_target) {
      const auto id = j["target"].get<std::string>();
      if (const auto object = shot_object_handle.load();
          !target && object && id == "e-" + hex(object).substr(2))
        target = object;
    }
    last_revision = revision;
    last_control_seq = seq;
    lease_choice(j, lease);
    lease_stance(j, lease);
    hack_board::take_lease(j, lease);
    const bool active = j.value("takeover", false) && lease > 0;
    const bool available = enable_pod_control && input_hook_installed &&
                           gameplay_now.load() &&
                           selected_pod().at && player_valid &&
                           input_sources(player_sample.behavior).primary &&
                           neur::input_recent(now_ms(), last_player_input.load());
    if (!active || !available) {
      clear_control();
      return;
    }
    neur::Order order;
    order.expires = now_ms() + lease;
    order.target = flying_now.load() ? 0 : target;
    order.fire = j.value("fire", false);
    order.epoch = connection_number;
    order.revision = revision;
    order.program_nonce = program_nonce;
    const auto pod_field = [&](const char *key) {
      return j.contains(key) && j[key].is_string() ? neur::pod_named(j[key].get<std::string>())
                                                   : neur::PodType::none;
    };
    order.program_pod = pod_field("program_pod");
    // An unknown name on a Pod keeps id 0, which no equipped program has.
    if (const auto *program = neur::program_named(j.value("program", std::string())))
      order.program_id = program->id;
    order.program_kit = j.value("program_kit", false);
    order.program_charge = std::clamp(j.value("program_charge", 0), 0, 2);
    order.switch_nonce = j.value("switch_nonce", uint64_t{});
    order.switch_pod = pod_field("switch_pod");
    order.self_destruct_nonce = j.value("self_destruct_nonce", uint64_t{});
    order.taunt_nonce = j.value("taunt_nonce", uint64_t{});
    order.taunt_target = creature("taunt_target");
    order.heal_nonce = j.value("heal_nonce", uint64_t{});
    if (order.heal_nonce)
      order.heal_item = neur::recovery_item(j.value("heal_item", std::string()));
    if (j.contains("light") && j["light"].is_boolean())
      order.light = j["light"].get<bool>();
    order.intercept = j.value("intercept", false);
    publish_order(wants_target && !target ? order.without_target() : order);
  } catch (...) {
    log_line("ignored invalid control JSON");
  }
}
static void client_loop() {
  WSADATA ws{};
  if (WSAStartup(MAKEWORD(2, 2), &ws)) {
    log_line("WSAStartup failed");
    return;
  }
  while (running) {
    logo::follow(false);
    hack_board::over();
    SOCKET sock = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
    if (sock == INVALID_SOCKET) { // out of buffers for the moment, perhaps
      Sleep(1000);
      continue;
    }
    sockaddr_in addr{};
    addr.sin_family = AF_INET;
    addr.sin_port = htons(9877);
    addr.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    if (connect(sock, reinterpret_cast<sockaddr *>(&addr), sizeof(addr)) ==
        SOCKET_ERROR) {
      closesocket(sock);
      Sleep(1000);
      continue;
    }
    last_revision = 0;
    last_control_seq = 0;
    sequence = 0;
    session = std::to_string(GetCurrentProcessId()) + "-" +
              std::to_string(now_ms()) + "-" +
              std::to_string(++connection_number);
    clear_control();
    clear_choice();
    hack_board::clear_lease();
    log_line("connected to Python bridge 127.0.0.1:9877 session=" + session);
    u_long nonblock = 1;
    ioctlsocket(sock, FIONBIO, &nonblock);
    std::string recvbuf, sendbuf;
    bool pending_observation = false;
    uint64_t last_send = 0;
    uint64_t last_state = 0;
    uint64_t event_window = 0;
    unsigned event_bytes = 0;
    // Stale lines from before this connection would reach Neuro as new.
    {
      std::lock_guard<std::mutex> lock(dialogue_mutex);
      while (!dialogue_events.empty() && now_ms() - dialogue_events.front().created > 10000)
        dialogue_events.pop_front();
    }
    while (running) try {
      logo::follow(true);
      hack_board::over();
      const auto now = now_ms();
      // Keep at most one unsent snapshot. A slow peer loses samples, never
      // bytes from a frame.
      if (now - last_send >= 100 && sendbuf.empty()) {
        sendbuf = encode(snapshot()) + "\n";
        if (sendbuf.size() > neur::frame_limit) {
          log_line("snapshot exceeds 64KiB");
          break;
        }
        last_send = now;
      }
      // Snapshot/control service takes precedence. Limit observation traffic
      // to 8 KiB per second and one complete frame per idle worker iteration.
      if (record_observations && sendbuf.empty() && now - last_send < 100) {
        if (now - event_window >= 1000) {
          event_window = now;
          event_bytes = 0;
        }
        if (event_bytes < 8192) {
          if (now - last_state >= 1000) {
            auto line = native_state_line(sequence);
            last_state = now;
            if (line.size() <= 4096 && event_bytes + line.size() <= 8192) {
              event_bytes += static_cast<unsigned>(line.size());
              sendbuf = std::move(line);
              pending_observation = true;
            } else ++observation_transport_dropped;
          } else {
            neur::Observation event;
            if (observations.try_pop(event)) {
              auto line = queued_observation_line(event);
              if (line.size() <= 4096 && event_bytes + line.size() <= 8192) {
                event_bytes += static_cast<unsigned>(line.size());
                sendbuf = std::move(line);
                pending_observation = true;
              } else ++observation_transport_dropped;
            }
          }
        }
      }
      if (!sendbuf.empty()) {
        const int sent =
            send(sock, sendbuf.data(), static_cast<int>(sendbuf.size()), 0);
        if (sent > 0) {
          sendbuf.erase(0, static_cast<size_t>(sent));
          if (sendbuf.empty()) pending_observation = false;
        }
        else if (sent == SOCKET_ERROR && WSAGetLastError() != WSAEWOULDBLOCK)
          break;
      }
      char buf[4096];
      const int got = recv(sock, buf, sizeof(buf), 0);
      if (got > 0) {
        recvbuf.append(buf, got);
        size_t pos;
        while ((pos = recvbuf.find('\n')) != std::string::npos) {
          if (pos > neur::frame_limit) {
            log_line("bridge frame exceeds 64KiB");
            break;
          }
          auto line = recvbuf.substr(0, pos);
          recvbuf.erase(0, pos + 1);
          handle_control(line);
        }
        if (recvbuf.size() > neur::frame_limit) {
          log_line("bridge frame exceeds 64KiB");
          break;
        }
      } else if (got == 0)
        break;
      else if (WSAGetLastError() != WSAEWOULDBLOCK)
        break;
      const auto order = current_order();
      if (order.expires && !order.leased(now))
        clear_control();
      int32_t difficulty{};
      const bool known = build && read_at(exe_base + build->difficulty, difficulty);
      android::lift_lock_on(neur::lock_on::lift(
          current_order().leased(now_ms()), known ? std::optional(difficulty) : std::nullopt));
      android::lift_ship_hit(known && difficulty == neur::lock_on::very_hard &&
                             hack_board::is_hers());
      Sleep(10);
    } catch (const std::exception &error) {
      // Never let a sampling or serialization error take the game down.
      log_line(std::string("bridge loop error: ") + error.what());
      clear_control();
      break;
    } catch (...) {
      log_line("bridge loop error");
      clear_control();
      break;
    }
    if (pending_observation && !sendbuf.empty())
      ++observation_transport_dropped;
    closesocket(sock);
    clear_control();
    clear_choice();
    hack_board::clear_lease();
    android::lift_lock_on(false);
    android::lift_ship_hit(false);
    log_line("bridge disconnected; control released");
    Sleep(1000);
  }
  WSACleanup();
}
static DWORD WINAPI worker(void *) {
  HMODULE pinned{};
  GetModuleHandleExW(GET_MODULE_HANDLE_EX_FLAG_PIN |
                         GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS,
                     reinterpret_cast<LPCWSTR>(&worker), &pinned);
  const auto path = module_dir() + L"\\neur-automata-native.log";
  log_file = _wfopen(path.c_str(), L"a");
  log_line("NeuR:Automata native diagnostics start");
  log_line(neur::protocol_marker);
  load_config();
  load_creature_names();
  bool found = false;
  for (int attempt = 0; attempt <= 15 && running; ++attempt) {
    if (find_loaded_image(attempt)) {
      found = true;
      break;
    }
    if (attempt < 15)
      Sleep(1000);
  }
  log_line(found ? "processed signature found after startup"
                 : "processed signature still absent after 15 seconds; runtime "
                   "diagnostics only");
  install_input_observer();
  install_game_hooks();
  install_laser_hooks();
  install_program_aim_hooks();
  android::install();
  if (enable_probe) {
    probe_live::install();
    CloseHandle(CreateThread(nullptr, 0, probe_live::server, nullptr, 0, nullptr));
  }
  client_loop();
  return 0;
}
static HMODULE original_dinput() {
  std::call_once(system_dinput_once, [] {
    wchar_t dir[MAX_PATH]{};
    GetSystemDirectoryW(dir, MAX_PATH);
    std::wstring p = std::wstring(dir) + L"\\dinput8.dll";
    system_dinput = LoadLibraryW(p.c_str());
  });
  return system_dinput;
}
static void *original(const char *name) {
  auto m = original_dinput();
  return m ? reinterpret_cast<void *>(GetProcAddress(m, name)) : nullptr;
}
extern "C" __declspec(dllexport) HRESULT WINAPI
DirectInput8Create(HINSTANCE a, DWORD b, REFIID c, LPVOID *d, void *e) {
  using F = HRESULT(WINAPI *)(HINSTANCE, DWORD, REFIID, LPVOID *, void *);
  auto f = reinterpret_cast<F>(original("DirectInput8Create"));
  return f ? f(a, b, c, d, e) : E_FAIL;
}
extern "C" __declspec(dllexport) HRESULT WINAPI DllCanUnloadNow() {
  using F = HRESULT(WINAPI *)();
  auto f = reinterpret_cast<F>(original("DllCanUnloadNow"));
  return f ? f() : S_FALSE;
}
extern "C" __declspec(dllexport) HRESULT WINAPI DllGetClassObject(REFCLSID a,
                                                                  REFIID b,
                                                                  LPVOID *c) {
  using F = HRESULT(WINAPI *)(REFCLSID, REFIID, LPVOID *);
  auto f = reinterpret_cast<F>(original("DllGetClassObject"));
  return f ? f(a, b, c) : CLASS_E_CLASSNOTAVAILABLE;
}
extern "C" __declspec(dllexport) HRESULT WINAPI DllRegisterServer() {
  using F = HRESULT(WINAPI *)();
  auto f = reinterpret_cast<F>(original("DllRegisterServer"));
  return f ? f() : E_FAIL;
}
extern "C" __declspec(dllexport) HRESULT WINAPI DllUnregisterServer() {
  using F = HRESULT(WINAPI *)();
  auto f = reinterpret_cast<F>(original("DllUnregisterServer"));
  return f ? f() : E_FAIL;
}
BOOL WINAPI DllMain(HINSTANCE h, DWORD reason, LPVOID exiting) {
  if (reason == DLL_PROCESS_ATTACH) {
    self_module = h;
    DisableThreadLibraryCalls(h);
    auto t = CreateThread(nullptr, 0, worker, nullptr, 0, nullptr);
    if (t)
      CloseHandle(t);
  } else if (reason == DLL_PROCESS_DETACH) {
    running = false;
    // When the game exits, its code goes too.
    if (!exiting)
      android::unload();
  }
  return TRUE;
}
