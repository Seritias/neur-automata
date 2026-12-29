// What the adapter does once, when the game starts: it reads its config and the names of the
// creatures, finds the game's code and installs the hooks. dinput8.cpp includes it once,
// after all files with hooks.

static bool load_config() {
  auto path = module_dir() + L"\\neur-automata-native.json";
  FILE *file = _wfopen(path.c_str(), L"rb");
  if (!file)
    return false;
  std::string contents;
  char block[4096];
  size_t size{};
  while ((size = fread(block, 1, sizeof(block), file)) > 0) {
    if (contents.size() + size > 65536) {
      fclose(file);
      log_line("config exceeds 64KiB");
      return false;
    }
    contents.append(block, size);
  }
  fclose(file);
  try {
    auto j = json::parse(contents);
    diagnostic_dump = j.value("dump_loaded_text", false);
    observe_ui_text = j.value("observe_ui_text", false);
    record_observations = j.value("record_observations", true);
    dump_entity_state = j.value("dump_entity_state", false);
    enable_probe = j.value("probe", false);
    // Without a readable config the adapter only observes.
    enable_pod_control = true;
    return true;
  } catch (...) {
    enable_pod_control = false;
    log_line("config parse failed; all controls disabled");
    return false;
  }
}
static void load_creature_names() {
  auto path = module_dir() + L"\\neur-automata-catalog.json";
  FILE *file = _wfopen(path.c_str(), L"rb");
  if (!file) {
    log_line("creature catalog missing; using model identifiers");
    return;
  }
  std::string contents;
  char block[4096];
  size_t size{};
  while ((size = fread(block, 1, sizeof(block), file)) > 0) {
    if (contents.size() + size > 1024 * 1024) {
      fclose(file);
      log_line("creature catalog exceeds 1MiB");
      return;
    }
    contents.append(block, size);
  }
  fclose(file);
  try {
    auto catalog = json::parse(contents);
    if (catalog.at("schema") != 1 || !catalog.at("em_ids").is_object() ||
        catalog.at("em_ids").size() > 2048)
      throw std::runtime_error("unsupported catalog");
    std::unordered_map<std::string, std::string> parsed;
    for (auto &[id, entry] : catalog.at("em_ids").items()) {
      if (id.size() != 6 || !id.starts_with("em") ||
          id.find_first_not_of("0123456789abcdef", 2) != std::string::npos)
        throw std::runtime_error("invalid creature id");
      const auto name = entry.at("name").get<std::string>();
      if (name.empty() || name.size() > 80)
        continue;
      for (unsigned char c : name)
        if (c < 32 || c == 127)
          throw std::runtime_error("invalid creature name");
      parsed.emplace(id, name);
    }
    creature_names = std::move(parsed);
    log_line("loaded game-derived creature names: " + std::to_string(creature_names.size()));
  } catch (const std::exception &e) {
    log_line(std::string("creature catalog rejected: ") + e.what());
  }
}
static bool find_loaded_image(int attempt) {
  exe_base = reinterpret_cast<uintptr_t>(GetModuleHandleW(nullptr));
  IMAGE_DOS_HEADER dos{};
  if (!read_at(exe_base, dos) || dos.e_magic != IMAGE_DOS_SIGNATURE ||
      dos.e_lfanew <= 0 || dos.e_lfanew > 0x1000)
    return false;
  IMAGE_NT_HEADERS64 pe{};
  if (!read_at(exe_base + dos.e_lfanew, pe) ||
      pe.Signature != IMAGE_NT_SIGNATURE)
    return false;
  exe_size = pe.OptionalHeader.SizeOfImage;
  build = neur::addresses_for(pe.FileHeader.TimeDateStamp, exe_size);
  if (attempt == 0)
    log_line("loaded exe base=" + hex(exe_base) + " image_size=" +
             hex(exe_size) + " timestamp=" + hex(pe.FileHeader.TimeDateStamp));
  const auto sections = exe_base + dos.e_lfanew + sizeof(DWORD) +
                        sizeof(IMAGE_FILE_HEADER) +
                        pe.FileHeader.SizeOfOptionalHeader;
  for (unsigned i = 0; i < pe.FileHeader.NumberOfSections; ++i) {
    IMAGE_SECTION_HEADER section{};
    if (!read_at(sections + i * sizeof(section), section))
      return false;
    if (strncmp(reinterpret_cast<const char *>(section.Name), ".text", 5))
      continue;
    const auto start = exe_base + section.VirtualAddress;
    const auto length = static_cast<size_t>(section.Misc.VirtualSize);
    if (attempt == 0)
      log_line("loaded .text start=" + hex(start) + " size=" + hex(length));
    auto processed =
        scan_text(start, length, neur::code::processed_scan);
    if (processed.size() != 1 && attempt < 15) {
      if (attempt == 0)
        log_line(
            "waiting for decrypted loaded .text; processed signature absent");
      return false;
    }
    if (diagnostic_dump) {
      std::wstring out = module_dir() + L"\\neur-automata-loaded-text.bin";
      FILE *f = _wfopen(out.c_str(), L"wb");
      std::vector<uint8_t> memory(length);
      if (f) {
        if (read_bytes(start, memory.data(), length)) {
          fwrite(memory.data(), 1, length, f);
          log_line("loaded .text dumped to neur-automata-loaded-text.bin");
        }
        fclose(f);
      }
    }
    auto held = scan_text(start, length, neur::code::held_scan);
    auto entities = scan_text(start, length, neur::code::entity_scan);
    log_line("signatures processed=" + std::to_string(processed.size()) +
             " held=" + std::to_string(held.size()) +
             " entity=" + std::to_string(entities.size()));
    if (processed.size() == 1)
      log_line("processed match=" + hex(processed[0]));
    if (processed.size() == 1) {
      uintptr_t candidate{};
      const auto lower =
          processed[0] > start + 0x1000 ? processed[0] - 0x1000 : start;
      for (auto a = processed[0] - 3; a >= lower; --a) {
        uint8_t b[3]{};
        if (read_bytes(a, b, sizeof(b)) && b[0] == 0xCC && b[1] == 0xCC &&
            b[2] == 0xCC) {
          candidate = a + 3;
          break;
        }
        if (a == lower)
          break;
      }
      size_t local_held = 0;
      for (const auto address : held)
        if (address >= candidate && address < processed[0])
          ++local_held;
      if (candidate && local_held == 1 &&
          code_is(candidate, neur::code::process_buttons_entry)) {
        process_buttons_entry = candidate;
        log_line("validated ProcessButtons entry=" + hex(candidate) +
                 " local held matches=1");
      } else
        log_line("ProcessButtons candidate rejected: entry or local held "
                 "signature mismatch");
    }
    // The scan finds the list in a build of the game without a table too. Nothing may be read
    // there by the offsets of another build, so without a table there is no player and no
    // creature, and all that is left is to tell the bridge that no hook stands.
    if (!build)
      log_line("this build of the game is not supported: the game runs as without the mod");
    if (build && entities.size() == 1) {
      uint8_t preceding[2]{};
      int32_t list_disp{}, count_disp{};
      if (read_bytes(entities[0] - 8, preceding, sizeof(preceding)) &&
          preceding[0] == 0x3B && preceding[1] == 0x0D &&
          read_at(entities[0] + 7, list_disp) &&
          read_at(entities[0] - 6, count_disp)) {
        entity_list_global = entities[0] + 11 + list_disp;
        entity_count_global = entities[0] - 2 + count_disp;
        log_line("entity list pointer global=" + hex(entity_list_global) +
                 " count global=" + hex(entity_count_global));
      }
    }
    return processed.size() == 1;
  }
  return false;
}
static void install_input_observer() {
  if (!enable_pod_control) {
    log_line("input observer disabled by config");
    return;
  }
  if (!build || !process_buttons_entry || !entity_list_global ||
      !entity_count_global) {
    log_line(
        "input observer refused: signatures or entity globals unavailable");
    return;
  }
  const auto init = MH_Initialize();
  if (init != MH_OK && init != MH_ERROR_ALREADY_INITIALIZED) {
    log_line("MinHook initialization failed status=" + std::to_string(init));
    return;
  }
  const auto created =
      MH_CreateHook(reinterpret_cast<void *>(process_buttons_entry),
                    reinterpret_cast<void *>(&process_buttons_hook),
                    reinterpret_cast<void **>(&original_process_buttons));
  if (created != MH_OK || !original_process_buttons) {
    log_line("ProcessButtons hook creation failed status=" +
             std::to_string(created));
    return;
  }
  const auto enabled =
      MH_EnableHook(reinterpret_cast<void *>(process_buttons_entry));
  if (enabled != MH_OK) {
    log_line("ProcessButtons hook enable failed status=" +
             std::to_string(enabled));
    return;
  }
  input_hook_installed = true;
  log_line("ProcessButtons hook installed at " + hex(process_buttons_entry));
}
static void install_game_hooks() {
  if (!build)
    return;
  auto init = MH_Initialize();
  if (init != MH_OK && init != MH_ERROR_ALREADY_INITIALIZED)
    return;
  auto install = [](uintptr_t address, void *hook, void **original) {
    return MH_CreateHook(reinterpret_cast<void *>(address), hook, original) ==
               MH_OK &&
           MH_EnableHook(reinterpret_cast<void *>(address)) == MH_OK;
  };
#ifdef NEUR_PROBE_MOVE
  probe_live::credits_lab::block_network(install);
#endif
  if (enable_pod_control)
    logo::install(install);
  if (enable_pod_control) {
    if (code_matches(neur::code::pod_aim_point) && code_matches(neur::code::pod_aim_entity)) {
      const bool a = install(exe_base + build->pod_aim_point,
                  reinterpret_cast<void *>(&pod_aim_point_hook),
                  reinterpret_cast<void **>(&original_pod_aim_point));
      const bool b = install(exe_base + build->pod_aim_entity,
                  reinterpret_cast<void *>(&pod_aim_entity_hook),
                  reinterpret_cast<void **>(&original_pod_aim_entity));
      aim_hook_installed = a && b;
      log_line("Pod target setters installed=" + std::to_string(aim_hook_installed));
    }
    if (input_hook_installed)
      items::install(install);
  }
  if (enable_pod_control) {
    uintptr_t entry{};
    // Exact RTTI-backed BehaviorBullet vtable for this supported build.
    if (read_at(exe_base + build->bullet_vtable + 0x40, entry) &&
        entry == exe_base + build->bullet_update) {
      bullet_hook_installed = install(entry, reinterpret_cast<void *>(&bullet_update_hook),
                    reinterpret_cast<void **>(&original_bullet_update));
      log_line("local Pod projectile hook=" + std::to_string(bullet_hook_installed));
    }
  }
  if (enable_pod_control) {
    const auto getter = exe_base + build->partner_stance_getter;
    if (code_is(getter, neur::code::partner_stance_getter(*build)) &&
        std::ranges::all_of(build->partner_stance_calls, [&](uint32_t call) {
          return code_is(exe_base + call, neur::code::call(call, build->partner_stance_getter));
        }))
      stance_hook_installed = install(getter, reinterpret_cast<void *>(&partner_stance_hook),
                                      reinterpret_cast<void **>(&original_partner_stance));
    log_line("partner stance hook=" + std::to_string(stance_hook_installed));
  }
  if (code_matches(neur::code::render_text)) {
    render_hook_installed = install(exe_base + build->render_text,
                            reinterpret_cast<void *>(&render_text_hook),
                            reinterpret_cast<void **>(&original_render_text));
    log_line("UI text observer=" + std::to_string(render_hook_installed));
  }
  if (render_hook_installed && code_matches(neur::code::choice_confirm)) {
    choice_hook_installed = install(exe_base + build->choice_confirm,
                                    reinterpret_cast<void *>(&choice_confirm_hook),
                                    reinterpret_cast<void **>(&original_choice_confirm));
    dialogue_window.hold_ready =
        choice_hook_installed && code_matches(neur::code::choice_highlight);
    novel_window.hold_ready = choice_hook_installed && code_matches(neur::code::novel_highlight);
    pod_window.hold_ready = choice_hook_installed && code_matches(neur::code::pod_highlight);
    log_line("dialogue choice observer=" + std::to_string(choice_hook_installed) +
             " hold=" + std::to_string(dialogue_window.hold_ready) +
             " novel=" + std::to_string(novel_window.hold_ready) +
             " pod=" + std::to_string(pod_window.hold_ready));
  }
  {
    // The wrapper forwards to raycast_query with the collision world; its only
    // collider class's raycast slot is raycast_method. Any mismatch leaves rays off.
    uintptr_t slot{};
    if (code_is(exe_base + build->raycast, neur::code::raycast(*build)) &&
        code_matches(neur::code::raycast_query) &&
        read_at(exe_base + build->collider_vtable + 0x20, slot) &&
        slot == exe_base + build->raycast_method)
      game_ray = reinterpret_cast<neur::ray::Cast>(exe_base + build->raycast);
    log_line("line-of-sight raycast=" + std::to_string(game_ray.load() != nullptr));
  }
  if (input_hook_installed &&
      std::ranges::all_of(neur::code::program_kit, [](const auto &function) {
        return code_matches(build->*function.site, function.bytes);
      })) {
    charge_stop = reinterpret_cast<ChargeStop>(exe_base + build->charge_stop);
    kit_ready = install(exe_base + build->program_press,
                        reinterpret_cast<void *>(&program_press_hook),
                        reinterpret_cast<void **>(&original_program_press)) &&
                install(exe_base + build->program_launch,
                        reinterpret_cast<void *>(&program_launch_hook),
                        reinterpret_cast<void **>(&original_program_launch)) &&
                install(exe_base + build->program_update,
                        reinterpret_cast<void *>(&program_update_hook),
                        reinterpret_cast<void **>(&original_program_update)) &&
                install(exe_base + build->pod_scanning,
                        reinterpret_cast<void *>(&pod_scanning_hook),
                        reinterpret_cast<void **>(&original_pod_scanning));
  }
  log_line("program kit=" + std::to_string(kit_ready.load()));
  if (input_hook_installed &&
      code_matches(build->*neur::code::person_near.site, neur::code::person_near.bytes))
    person_near = reinterpret_cast<PersonNear>(exe_base + build->person_near);
  log_line("person test=" + std::to_string(person_near.load() != nullptr));
  if (render_hook_installed && code_matches(neur::code::compose_text)) {
    speaker_hook_installed = install(exe_base + build->compose_text,
                                     reinterpret_cast<void *>(&compose_hook),
                                     reinterpret_cast<void **>(&original_compose));
    log_line("message composer observer=" + std::to_string(speaker_hook_installed));
  }
  game_text_ready = std::ranges::all_of(neur::code::document_functions, [](const auto &function) {
    return code_matches(build->*function.site, function.bytes);
  });
  if (game_text_ready)
    log_line("document observer=" +
             std::to_string(install(exe_base + build->document_open,
                                    reinterpret_cast<void *>(&document_open_hook),
                                    reinterpret_cast<void **>(&original_document_open))));
  if (std::ranges::all_of(neur::code::ending_functions, [](const auto &function) {
        return code_matches(build->*function.site, function.bytes);
      })) {
    const bool card = install(exe_base + build->ending_card,
                              reinterpret_cast<void *>(&ending_card_hook),
                              reinterpret_cast<void **>(&original_ending_card));
    const bool credits = install(exe_base + build->ending_credits,
                                 reinterpret_cast<void *>(&ending_credits_hook),
                                 reinterpret_cast<void **>(&original_ending_credits));
    log_line("ending observer card=" + std::to_string(card) +
             " credits=" + std::to_string(credits));
  }
  if (code_matches(neur::code::hack_end))
    log_line("hack observer=" +
             std::to_string(install(exe_base + build->hack_end,
                                    reinterpret_cast<void *>(&hack_end_hook),
                                    reinterpret_cast<void **>(&original_hack_end))));
  if (code_matches(build->*neur::code::hack_menu.site, neur::code::hack_menu.bytes))
    hack_menu_installed = install(exe_base + build->hack_menu,
                                  reinterpret_cast<void *>(&hack_menu_hook),
                                  reinterpret_cast<void **>(&original_hack_menu));
  log_line("hacking menu hook=" + std::to_string(hack_menu_installed));
  if (code_matches(neur::code::ship_update))
    hack_board::hack_ship.installed =
        install(exe_base + build->ship_update, reinterpret_cast<void *>(&hack_board::hack_hook),
                reinterpret_cast<void **>(&hack_board::hack_ship.original));
  log_line("hacking ship hook=" + std::to_string(hack_board::hack_ship.installed));
  if (code_matches(build->*neur::code::credits_ship_update.site,
                   neur::code::credits_ship_update.bytes))
    hack_board::credits_ship.installed =
        install(exe_base + build->credits_ship_update,
                reinterpret_cast<void *>(&hack_board::credits_hook),
                reinterpret_cast<void **>(&hack_board::credits_ship.original));
  if (code_matches(build->*neur::code::box_choice.site, neur::code::box_choice.bytes))
    box_hook_installed = install(exe_base + build->box_choice,
                                 reinterpret_cast<void *>(&box_choice_hook),
                                 reinterpret_cast<void **>(&original_box_choice));
  log_line("ending E ship hook=" + std::to_string(hack_board::credits_ship.installed) +
           " offer to connect=" + std::to_string(box_hook_installed));
  if (code_matches(neur::code::ui_step))
    ui_step_hook_installed = install(exe_base + build->ui_step,
                                     reinterpret_cast<void *>(&ui_step_hook),
                                     reinterpret_cast<void **>(&original_ui_step));
  log_line("UI step hook=" + std::to_string(ui_step_hook_installed));
}
static void install_laser_hooks() {
  if (!enable_pod_control || !build || !input_hook_installed ||
      !aim_hook_installed)
    return;
  if (!code_matches(neur::code::r010_update) || !code_matches(neur::code::copy_vec4)) {
    log_line("R010 hook signatures do not match");
    return;
  }
  if (!code_matches(neur::code::special_press) || !code_matches(neur::code::special_held) ||
      !code_matches(neur::code::special_consumer) || !code_matches(neur::code::special_decay) ||
      !code_matches(neur::code::primary_press) || !code_matches(neur::code::primary_consumer)) {
    log_line("R010 special input signatures do not match");
    return;
  }
  for (const auto site : build->r010_copy_calls) {
    if (!calls_copy_vec4(site)) {
      log_line("R010 aim copy site mismatch at " + hex(site));
      return;
    }
  }
  const auto update = reinterpret_cast<void *>(exe_base + build->r010_update);
  const auto copy = reinterpret_cast<void *>(exe_base + build->copy_vec4);
  if (MH_CreateHook(copy, reinterpret_cast<void *>(&copy_vec4_hook),
                    reinterpret_cast<void **>(&original_copy_vec4)) != MH_OK ||
      MH_CreateHook(update, reinterpret_cast<void *>(&update_r010_hook),
                    reinterpret_cast<void **>(&original_update_r010)) != MH_OK ||
      MH_EnableHook(copy) != MH_OK || MH_EnableHook(update) != MH_OK) {
    MH_DisableHook(copy);
    MH_DisableHook(update);
    log_line("R010 hooks unavailable");
    return;
  }
  laser_hooks_installed = true;
  log_line("R010 scoped aim hooks installed");
  // Pod B's beam reuses the copy hook: redirect its raw end inside the laser update.
  const auto laser_update = reinterpret_cast<void *>(exe_base + build->beam_update);
  if (!code_matches(neur::code::beam_update) || !calls_copy_vec4(build->beam_copy_call) ||
      !calls_copy_vec4(build->charged_beam_copy)) {
    log_line("Pod B beam signatures do not match");
    return;
  }
  if (MH_CreateHook(laser_update, reinterpret_cast<void *>(&laser_update_hook),
                    reinterpret_cast<void **>(&original_laser_update)) != MH_OK ||
      MH_EnableHook(laser_update) != MH_OK) {
    MH_DisableHook(laser_update);
    log_line("Pod B beam hook unavailable");
    return;
  }
  beam_hook_installed = true;
  log_line("Pod B beam aim hook installed");
}
static void install_program_aim_hooks() {
  if (!kit_ready || !laser_hooks_installed)
    return;
  const auto calls = [](uint32_t site, uint32_t function) {
    return code_is(exe_base + site, neur::code::call(site, function));
  };
  if (!std::ranges::all_of(neur::code::program_aim, [](const auto &function) {
        return code_matches(build->*function.site, function.bytes);
      }) ||
      !std::ranges::all_of(build->program_lockon_calls, [&](uint32_t site) {
        return calls(site, build->lockon_component);
      }) ||
      !calls(build->bomb_aim_copy, build->copy_vec4) ||
      !calls(build->volt_search_call, build->entity_search)) {
    log_line("program aim signatures do not match");
    return;
  }
  const auto install = [](uint32_t function, void *hook, void **original) {
    auto *at = reinterpret_cast<void *>(exe_base + function);
    return MH_CreateHook(at, hook, original) == MH_OK && MH_EnableHook(at) == MH_OK;
  };
  program_aim_installed =
      install(build->lockon_component, reinterpret_cast<void *>(&lockon_component_hook),
              reinterpret_cast<void **>(&original_lockon_component)) &&
      install(build->entity_search, reinterpret_cast<void *>(&entity_search_hook),
              reinterpret_cast<void **>(&original_entity_search)) &&
      install(build->skill_hand_update, reinterpret_cast<void *>(&skill_hand_update_hook),
              reinterpret_cast<void **>(&original_skill_hand_update));
  log_line("program aim=" + std::to_string(program_aim_installed.load()));
}
