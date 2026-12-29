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
#include "player_name.hpp"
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
#include "bridge_client.hpp"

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
