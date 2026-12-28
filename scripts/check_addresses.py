"""Check native/'s address tables against game executables on disk (development tool).

Usage: python scripts/check_addresses.py EXE... [--tsv addresses.tsv]

Picks each executable's table by PE timestamp and image size, as the adapter does,
then checks every scan, expected-bytes check, vtable slot and text caller against
the file. For build 26534214 it also follows references in the executable
from one address to another. The code section must not be encrypted; an executable that
SteamStub protects needs a decrypted dump. With --tsv, also checks that each address
of build 26534214 is the new_rva of a verified row. Needs `pip install pefile`.
"""

import argparse
import csv
import re
import struct
import sys
from pathlib import Path

import pefile
from address_tables import numbers, source, tables
from live_addresses import SCRIPT_ONLY

MAPPED = "26534214"  # the build the --tsv map leads to
WINDOW_VTABLE = 0xD03D40  # cUINormalMessageWindow, the dialogue window's class
NOVEL_VTABLE = 0xD04490  # cUINovelWindow, the class of the story's text screens
POD_TALK_VTABLE = 0xD04700  # cUIPodTalkWindow
ENDING_CARD_VTABLE = 0xD107E8  # UIEndRollRoute, the card with an ending's title
ENDING_CREDITS_VTABLE = 0xCEA478  # cPf10, the phase of the credits of endings A to D
TEXT_TABLE = 0x870570  # which of two sets of texts a language uses; -1 for the current one
NOVEL_SETUP = 0x10B123  # the setup of the novel window: lea rcx, [window]; call; lea rax, [vtable]
POD_TALK_SETUP = 0x10B186  # the same of the Pods' window
UI_STEP_CALL = 0x9D51CD  # the UI step's only caller: lea rcx, [manager]; call
# Vtable slots the adapter reads: (vtable field or address, slot offset, function field).
SLOTS = (
    ("bullet_vtable", 0x40, "bullet_update"),
    ("collider_vtable", 0x20, "raycast_method"),
    (WINDOW_VTABLE, 0xE8, "choice_highlight"),
    (NOVEL_VTABLE, 0xE8, "novel_highlight"),
    (POD_TALK_VTABLE, 0xE8, "pod_highlight"),
    (ENDING_CARD_VTABLE, 0x08, "ending_card"),
    (ENDING_CREDITS_VTABLE, 0x10, "ending_credits"),
)
PROGRAM_PRESS_CALL = 0x528F21  # program_press's only caller
PLACE_SCRIPT = 0x4F1720  # Pl0000.setPosRotResetHap, a script's way to place_player
PAUSE_OBJECTIVE = 0x9224B3  # the pause menu's read of the objective: mov esi, [objective]
TRAVEL_MENU = 0x604C5B  # the travel menu's wait for a choice: cmp [pick], rbx
HACK_MENU_CALL = 0x9A5A92  # hack_menu's only caller
HACK_END_CALL = 0x842423  # the end of an ordinary hack
SHIP_UPDATE_CALL = 0x504A3C  # ship_update's only caller
BOARD_TIMERS = 0x988164  # the update of a board's timers: lea rcx, [board_timers]
CREDITS_SHIP_CALL = 0x504B36  # credits_ship_update's only caller
BOX_STEP = 0x2F5B25  # the box's update calls box_choice
BOX_OPEN = 0x2F578A  # the next box that waits: lea rcx, [box]
BOX_RESULT = 0x2F4810  # (number), what was answered: mov eax, [box_number]
PHASE_STEP = 0x862C41  # mov rcx, [running_phase]
CREDITS_START = 0x85EBC4  # the shooter starts: lea rcx, [credits_waves]
CREDITS_AGAIN = 0x85F84E  # its next try: inc [credits_deaths]
CREDITS_JUMP = 0x85F896  # and its start: lea rcx, [phases]; ..; call go_to_phase
PLAYER_NOTICE = 0x8CA120  # shows the name of another player and drops its record
ONLINE_CHECK = 0x801253  # cmp [online], 0
OFFER_YES = 0x7C9210  # what a Yes to the offer to connect does
FRAME_TIME = 0x869900  # addss xmm0, [frame_time]
DOCUMENT_TEXT = 0x8D7C80  # draws a document's text in its window
DRAW_CALL = 0x1D0DF9  # fill_draw's only caller
PLACE_CALL = 0x1D1012  # what draws a picture calls place_draw last
QUEST_STATE = 0x3F5EC0  # the state of a quest by its row: lea rcx, [save_data] after 6 bytes
QUEST_ROW = 0x3F5F90  # the row of a quest by its number: lea rax, [quest_table] after 2 bytes
SCANNER_SEARCH = 0x6FB49E  # the Scanner's search: mov rbx, [first hidden item]
# References of build 26534214 that the adapter's addresses must agree with: (from,
# offset of the rel32, bytes of the instruction after it, to).
LINKS = (
    ("auto_use_item", 0x132, 0, "item_manager"),
    ("auto_use_item", 0x137, 0, "item_count"),
    ("auto_use_item", 0x298, 0, "use_item"),
    ("auto_use_item", 0x29F, 0, "item_log"),
    ("item_log", 0x43, 0, "item_manager"),
    ("item_count", 0x14, 0, "inventory"),
    ("item_usable", 0x56, 0, "inventory"),
    ("choice_confirm", 0x28, 1, "choice_recorder"),
    (TEXT_TABLE, 0x06, 0, "text_language"),
    (PROGRAM_PRESS_CALL, 1, 0, "program_press"),
    ("pod_scanning", 0x71, 0, "equipped_programs"),
    ("program_press", 0x1E6, 0, "charge_stop"),
    ("program_launch", 0x2E6, 0, "charge_stop"),
    (UI_STEP_CALL, 1, 0, "ui_step"),
    (PLACE_SCRIPT, 0x11, 0, "place_player"),
    ("ground_loaded", 0x06, 1, "open_world"),
    ("document_open", 0x12E, 0, "documents"),
    (DOCUMENT_TEXT, 0x4F, 0, "text_groups"),
    (DOCUMENT_TEXT, 0x56, 0, "game_text"),
    ("ending_card", 0x1D8, 0, "ui_resource"),
    (TRAVEL_MENU, 3, 0, "fast_travel_pick"),
    (PAUSE_OBJECTIVE, 2, 0, "objective"),
    (QUEST_STATE, 9, 0, "save_data"),
    (QUEST_ROW, 5, 0, "quest_table"),
    (HACK_END_CALL, 1, 0, "hack_end"),
    (HACK_MENU_CALL, 1, 0, "hack_menu"),
    ("hack_end", 0x293, 4, "hacking_phase"),
    ("hack_end", 0x2FB, 1, "hacking_story"),
    ("hack_end", 0x318, 4, "hacking_flags"),
    ("hack_end", 0x38F, 0, "hacking_target"),
    ("hack_end", 0x68C, 0, "hacking_option"),
    ("hack_end", 0x54, 4, "hacking_board"),
    (SHIP_UPDATE_CALL, 1, 0, "ship_update"),
    ("ship_update", 0x150, 0, "minigame_end"),
    (BOARD_TIMERS, 3, 0, "board_timers"),
    (FRAME_TIME, 4, 0, "frame_time"),
    (CREDITS_SHIP_CALL, 1, 0, "credits_ship_update"),
    (BOX_STEP, 1, 0, "box_choice"),
    (BOX_OPEN, 3, 0, "box"),
    (BOX_RESULT, 2, 0, "box_number"),
    (PHASE_STEP, 3, 0, "running_phase"),
    (CREDITS_START, 3, 0, "credits_waves"),
    (CREDITS_AGAIN, 2, 0, "credits_deaths"),
    (CREDITS_JUMP, 3, 0, "phases"),
    (CREDITS_JUMP, 0x14, 0, "go_to_phase"),
    (PLAYER_NOTICE, 0x48, 0, "other_players_lock"),
    (PLAYER_NOTICE, 0xA1, 0, "other_players"),
    (ONLINE_CHECK, 2, 1, "online"),
    (OFFER_YES, 0x2F, 0, "go_online"),
    (OFFER_YES, 0x56, 1, "save_goes_online"),
    ("start_hack", 0x09, 1, "hacking_phase"),
    ("minigame_end", 0x06, 1, "hacking_phase"),
    ("minigame_end", 0x1A, 0, "hacking_flags"),
    ("create_texture", 0x571, 0, "destroy_texture"),
    (DRAW_CALL, 1, 0, "fill_draw"),
    (PLACE_CALL, 1, 0, "place_draw"),
    # The windows' manager, which begins 8 bytes before its dialogue window.
    (UI_STEP_CALL, -4, 8, "message_manager"),
    (NOVEL_SETUP, 3, 0, "novel_window"),
    (NOVEL_SETUP, 15, 0, NOVEL_VTABLE),
    (POD_TALK_SETUP, 3, 0, "pod_talk_window"),
    (POD_TALK_SETUP, 15, 0, POD_TALK_VTABLE),
)
# Where the functions around a program press read the table of equipped programs, as
# an offset from the image base.
TABLE_COMPARES = {"program_press": (0x19C, 0x246, 0x2A7), "program_launch": (0x154,)}
# The code the android's levers expect, with the displacements the adapter computes:
# (field, function in code_checks.hpp, bytes, (offset of the rel32, bytes of the
# instruction after it, field it reaches)).
LEVERS = (
    ("self_destruct_input", "self_destruct_input", 40,
     ((6, 4, "flags_stop"), (18, 4, "flags_stop2"), (30, 4, "flags_game"))),
    ("lockon_difficulty", "lockon_test", 21, ((1, 0, "difficulty_getter"),)),
    ("difficulty_getter", "difficulty_getter", 7, ((2, 0, "difficulty"),)),
)
# The --tsv map is keyed by the addresses of build 7020666, the build the adapter was
# written against. These are that build's addresses for every field, so that the map
# ties each field to its own row: a value that is some other row's address fails.
TABLE_OLD = {
    "render_text": [0x12EAC0], "raycast": [0x7BA470], "raycast_query": [0x1BA940],
    "raycast_method": [0x1B9000], "copy_vec4": [0x25E3C0], "pod_aim_point": [0x637910],
    "pod_aim_entity": [0x6379C0], "bullet_update": [0x66DE00], "beam_update": [0x6C9F80],
    "r010_update": [0x6EE900], "choice_confirm": [0x88A490], "compose_text": [0x8B8320],
    "ui_step": [0x94AA60],
    "special_press": [0x52432B], "special_held": [0x524372], "special_decay": [0x524B08],
    "special_consumer": [0x49944B], "primary_press": [0x524426], "primary_consumer": [0x499276],
    "beam_copy_call": [0x6CA896],
    "auto_use_item": [0x5082E0], "item_count": [0x7DB330], "item_usable": [0x7E6A20],
    "use_item": [0x83B830], "item_log": [0x8BEB10], "item_sound": [0x8881E0],
    "program_press": [0x522930], "program_launch": [0x473620],
    "item_manager": [0xF490F8], "inventory": [0x132E410],
    "r010_copy_calls": [0x6EECAA, 0x6EECE9, 0x6EEECA, 0x6EF193, 0x6EF307, 0x6EF347, 0x6EF6D1],
    "text_callers": [
        0x8FFB38, 0x8D1E51, 0x9A1316, 0x9A88C8, 0x8FF84E, 0x8D1F0D, 0x8FFC78, 0x8FBD8D, 0x8FBDC4,
        0x900430, 0x96D06C, 0x8FF8D4, 0x900B40, 0x8FFBD8, 0x8FFA9F, 0x8FF7C6, 0x8FF689,
    ],
    "string_vtable": [0xC27338], "bullet_vtable": [0xC584D8], "lockon_vtable": [0xC834B0],
    "collider_vtable": [0xDA15A0], "stream_x": [0xF498B0], "stream_z": [0xF498B4],
    "stream_valid": [0xF498BC], "stream_enabled": [0xF498C4], "open_world": [0x11D6D84],
    "room_table": [0xF518B0], "room_slot": [0x12FF410], "room_slot_used": [0x12FF414],
    "phase": [0xF57A80], "subphase": [0xF57A88], "fast_travel_destination": [0xFB2E20],
    "scene_flags": [0xFB5398], "scene_flag_count": [0xFB53A0], "charname_table": [0xFB5AA0],
    "lockon_type": [0x1000384], "camera": [0x10137E0], "flags_sta": [0x101C6D0],
    "flags_stop": [0x101C6E0], "flags_stop2": [0x101C6E4], "flags_game": [0x101C700],
    "scene_state": [0x101CF38], "continue_state": [0x11DFA4C], "game_mode": [0x11DFA5C],
    "area": [0x1487584], "collision_world": [0x12437B8], "location_manager": [0x1250E80],
    "message_manager": [0x14071B8], "novel_window": [0x1408020],
    "pod_talk_window": [0x14083E0], "text_windows": [0x1407548, 0x14078F0],
    "boss_bar": [0x1408EB0], "subtitle_manager": [0x1409A80], "item_slots": [0x147F3B4],
    "more_item_slots": [0x1480254], "equipped_programs": [0x1487578],
    "hidden_items": [0x1246D70],
    "difficulty": [0x1488590], "partner_stance_setting": [0x1488594],
    "self_destruct_setting": [0x148859C],
}
# Fields without a verified row in the --tsv map. They were confirmed by reading the
# code, and check_exe pins them to the executable.
TABLE_READ = {
    "charge_stop": [0x483A90], "program_update": [0x6DE980], "pod_scanning": [0x5C9050],
    "skill_hand_update": [0x5F02A0], "lockon_component": [0x48B2B0], "entity_search": [0x7E3620],
    "bomb_aim_copy": [0x6EBE3A], "volt_search_call": [0x6E4C93],
    "program_lockon_calls": [0x6E14A1, 0x6E38BD, 0x6E423D, 0x6E484E, 0x6E9539, 0x6E9A20,
                             0x6E9B3E, 0x6EAF9B, 0x6EBE5B],
    "place_player": [0x4EAA70], "ground_loaded": [0x7BCE20],
    "partner_stance_getter": [0x9C1920],
    "partner_stance_calls": [0x49719D, 0x4971ED, 0x49723D, 0x49728D, 0x4972DD],
    "novel_choice_callers": [0x8FBE7E, 0x8FBF61], "novel_highlight": [0x8CC4C0],
    "pod_choice_caller": [0x8FC0FA], "pod_highlight": [0x8CC570],
    "choice_highlight": [0x8CC450], "choice_recorder": [0xF60928], "text_language": [0xF65A40],
    "self_destruct_input": [0x4985B0], "difficulty_getter": [0x9C18A0],
    "lockon_difficulty": [0x514A97], "ship_hit_difficulty": [0x46B6B7, 0x46B2D6],
    "document_open": [0x911230], "game_text": [0x9B47E0], "documents": [0xF5AD90],
    "ending_card": [0x90FAF0], "ending_credits": [0x850B10], "ui_resource": [0x126E90],
    "text_groups": [0x1413690], "fast_travel_pick": [0x100A5C8],
    "objective": [0x14881B8], "quest_table": [0xC427E0], "save_data": [0x144EE50],
    "hack_menu": [0x9908C0], "minigame_end": [0x7FE020],
    "hack_end": [0x81A2E0], "hacking_flags": [0x11DF06C], "hacking_phase": [0x11DF078],
    "ship_update": [0x4B5F80], "start_hack": [0x800000], "hacking_board": [0x128D3B8],
    "board_timers": [0x1409490], "frame_time": [0x101CEE0],
    "hacking_story": [0x11DF080], "hacking_target": [0x12469C8], "hacking_option": [0xF498E4],
    "create_texture": [0x253800], "destroy_texture": [0x24C430], "fill_draw": [0x231160],
    "place_draw": [0x1C64E0],
    "credits_ship_update": [0x4A9910], "box_choice": [0x2F0610], "go_online": [0x3F3980],
    "go_to_phase": [0x758F70], "running_phase": [0x13DF970], "credits_waves": [0x13DE120],
    "credits_deaths": [0x13DF9BC], "other_players": [0xF613F8], "box": [0xEF7090],
    "box_number": [0xFB2204], "phases": [0x101CF30], "online": [0x13BC31C],
    "save_goes_online": [0x1487661], "other_players_lock": [0x1408E80],
}


class Report:
    def __init__(self):
        self.failed = 0

    def check(self, what: str, good: bool):
        self.failed += not good
        print(f"  {'ok  ' if good else 'FAIL'} {what}")


def hexes(values) -> str:
    return ", ".join(f"{v:x}" for v in values)


def find(section: bytes, start: int, pattern: str) -> list[int]:
    expression = b"".join(
        b"." if byte == "?" else re.escape(bytes([int(byte, 16)])) for byte in pattern.split()
    )
    return [start + m.start() for m in re.finditer(b"(?=" + expression + b")", section, re.S)]


def check_exe(path: Path, builds, keys, report: Report) -> dict[str, dict[str, int]]:
    """Check one executable; returns what the scans found, by build."""
    pe = pefile.PE(str(path), fast_load=True)
    key = (pe.FILE_HEADER.TimeDateStamp, pe.OPTIONAL_HEADER.SizeOfImage)
    build = keys.get(key)
    print(f"{path.name}: timestamp {key[0]:#x}, image size {key[1]:#x} -> "
          + (f"build {build}" if build else "rejected, no table"))
    if build is None:
        return {}
    table = {name: values[0] for name, values in builds[build].items()}
    image = pe.get_memory_mapped_image()
    base = pe.OPTIONAL_HEADER.ImageBase
    text = next(s for s in pe.sections if s.Name.startswith(b".text"))
    start = text.VirtualAddress
    section = image[start : start + text.Misc_VirtualSize]
    code = source("code_checks.hpp")

    def u32(rva):
        return struct.unpack_from("<I", image, rva)[0]

    def target(rva):
        """Where the rel32 at rva points."""
        return (rva + 4 + u32(rva)) & 0xFFFFFFFF

    # The scans, as find_loaded_image uses them.
    scans = {
        name: find(section, start, "".join(re.findall(r'"([^"]*)"', value)))
        for name, value in re.findall(r"char (\w+)_scan\[\] =([^;]*);", code)
    }
    found = {}
    report.check(f"processed scan: 1 match at {hexes(scans['processed'])}",
                 len(scans["processed"]) == 1)
    report.check(f"entity scan: 1 match at {hexes(scans['entity'])}", len(scans["entity"]) == 1)
    if len(scans["processed"]) == 1:
        processed = found["processed"] = scans["processed"][0]
        gap = image.rfind(b"\xcc\xcc\xcc", processed - 0x1000, processed)
        entry = found["process_buttons"] = gap + 3
        held = [h for h in scans["held"] if entry <= h < processed]
        report.check(f"ProcessButtons entry {entry:x}: 1 held match inside",
                     gap > 0 and len(held) == 1)
        prologue = bytes(numbers(re.search(r"process_buttons_entry\[\] = \{([^}]*)\}", code)[1]))
        report.check(f"ProcessButtons entry {entry:x}: {len(prologue)} bytes",
                     image[entry : entry + len(prologue)] == prologue)
    if len(scans["entity"]) == 1:
        entity = scans["entity"][0]
        found["entity_list"] = target(entity + 7)
        found["entity_count"] = target(entity - 6)
        report.check(f"entity list {found['entity_list']:x}, count {found['entity_count']:x}",
                     image[entity - 8 : entity - 6] == b"\x3b\x0d")
        report.check("the live scripts' entity list and count are the scanned ones",
                     all(SCRIPT_ONLY[build][name] == found[name]
                         for name in ("entity_list", "entity_count")))

    checks = re.findall(r"Check \w+\{&Addresses::(\w+), \{([^}]*)\}\}", code)
    if len(checks) != len(re.findall(r"inline constexpr Check ", code)):
        raise SystemExit("could not read every code check")
    for name, value in checks:
        expected, at = bytes(numbers(value)), table[name]
        report.check(f"{name} {at:x}: {len(expected)} bytes",
                     image[at : at + len(expected)] == expected)

    patterns = [
        (name, " ".join("".join(re.findall(r'"([^"]*)"', value)).split()))
        for name, value in re.findall(r"\{&Addresses::(\w+),((?:\s*\"[^\"]*\")+)\}", code)
    ]
    if len(checks) + len(patterns) != code.count("{&Addresses::"):
        raise SystemExit("could not read every code pattern")
    for name, pattern in patterns:
        at, size = table[name], len(pattern.split())
        report.check(f"{name} {at:x}: {size} bytes",
                     find(image[at : at + size], at, pattern) == [at])

    # Checks with relative displacements, which the adapter computes.
    for name, function in (
        ("r010_copy_calls", "copy_vec4"), ("beam_copy_call", "copy_vec4"),
        ("bomb_aim_copy", "copy_vec4"), ("program_lockon_calls", "lockon_component"),
        ("volt_search_call", "entity_search"),
    ):
        for at in builds[build][name]:
            report.check(f"{name} {at:x}: calls {function}",
                         image[at] == 0xE8 and target(at + 1) == table[function])
    report.check(f"hidden_items: the Scanner's search {SCANNER_SEARCH:x} starts there",
                 image[SCANNER_SEARCH : SCANNER_SEARCH + 3] == b"\x48\x8b\x1d"
                 and target(SCANNER_SEARCH + 3) == table["hidden_items"])
    at = table["partner_stance_getter"]
    getter = bytearray(b"\x8b\x05\0\0\0\0\xc3")
    struct.pack_into("<i", getter, 2, table["partner_stance_setting"] - (at + 6))
    report.check(f"partner_stance_getter {at:x}: {len(getter)} bytes",
                 image[at : at + 7] == getter)
    for call in builds[build]["partner_stance_calls"]:
        report.check(f"partner_stance_calls {call:x}: calls partner_stance_getter",
                     image[call] == 0xE8 and target(call + 1) == at)
    at = table["raycast"]
    wrapper = bytearray(numbers(re.search(r"35> code\{([^}]*)\}", code)[1]))
    struct.pack_into("<i", wrapper, 21, table["collision_world"] - (at + 25))
    struct.pack_into("<i", wrapper, 26, table["raycast_query"] - (at + 30))
    report.check(f"raycast {at:x}: {len(wrapper)} bytes", image[at : at + 35] == wrapper)
    for name, function, size, links in LEVERS:
        at = table[name]
        lever = bytearray(numbers(re.search(
            rf"> {function}\(.*?{size}> code\{{([^}}]*)\}}", code, re.S)[1]))
        for offset, after, to in links:
            struct.pack_into("<i", lever, offset, table[to] - (at + offset + 4 + after))
        report.check(f"{name} {at:x}: {size} bytes",
                     len(lever) == size and image[at : at + size] == lever)
    lock_on = source("lock_on.hpp")
    at = table["lockon_difficulty"] + int(re.search(r"level_offset = (\d+)", lock_on)[1])
    level = int(re.search(r"\bhard = (\d+)", lock_on)[1])
    report.check(f"lock-on byte {at:x}: the level of cmp eax, {level}",
                 image[at - 2 : at + 1] == bytes([0x83, 0xF8, level]))
    for at in builds[build]["ship_hit_difficulty"]:
        link = struct.pack("<i", table["difficulty_getter"] - (at + 5))
        report.check(f"ship hit test {at:x}: 9 bytes",
                     image[at : at + 9] == b"\xe8" + link + b"\x83\xf8\x03\x75")
    for vtable, offset, method in SLOTS:
        at = table.get(vtable, vtable)
        slot = struct.unpack_from("<Q", image, at + offset)[0]
        name = "vtable" if vtable == at else vtable
        report.check(f"{name} {at:x} slot +{offset:x} holds {method}",
                     slot == base + table[method])
    if build == MAPPED:
        for name, offsets in TABLE_COMPARES.items():
            report.check(f"{name} {table[name]:x} goes by equipped_programs",
                         all(u32(table[name] + at) == table["equipped_programs"]
                             for at in offsets))
        for origin, offset, after, to in LINKS:
            at = table.get(origin, origin) + offset
            wanted = table.get(to, to)
            report.check(f"link {at:x} -> {to if to in table else 'vtable'} {wanted:x}",
                         (target(at) + after) & 0xFFFFFFFF == wanted)

    # The adapter does not check the text callers itself.
    for at in (*builds[build]["text_callers"], *builds[build]["novel_choice_callers"],
               *builds[build]["pod_choice_caller"]):
        report.check(f"text caller {at:x}: returns from a call to render_text",
                     image[at - 5] == 0xE8 and target(at - 4) == table["render_text"])
    return {build: found}


def check_tsv(path: Path, table, scanned, report: Report):
    with path.open(encoding="utf-8", newline="") as stream:
        rows = {
            int(row["old_rva"], 16): row
            for row in csv.DictReader(stream, delimiter="	", quoting=csv.QUOTE_NONE)
        }
    verified = {int(r["new_rva"], 16) for r in rows.values() if r["status"] == "verified"}
    print(f"{path.name}: build {MAPPED} against its verified rows")

    def matches(old: int, new: int) -> bool:
        row = rows.get(old)
        return bool(row) and row["status"] == "verified" and int(row["new_rva"], 16) == new

    if set(table) != set(TABLE_OLD) | set(TABLE_READ):
        raise SystemExit("TABLE_OLD does not name every field of the address table")
    for name, news in table.items():
        if name in TABLE_READ:
            print(f"  note {name}: {hexes(TABLE_READ[name])} -> {hexes(news)} was read in the "
                  "code, not mapped")
            continue
        olds = TABLE_OLD[name]
        if len(olds) != len(news) or not all(map(matches, olds, news)):
            report.check(f"{name}: {hexes(olds)} -> {hexes(news)}", False)
    mapped = [news for name, news in table.items() if name not in TABLE_READ]
    count = sum(map(len, mapped))
    report.check(f"{count} addresses in {len(mapped)} fields compared", count > 0)
    for name, at in scanned.items():
        report.check(f"scan result {name}: {at:x}", at in verified)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("exe", type=Path, nargs="+")
    parser.add_argument("--tsv", type=Path, help="address map with new_rva and status columns")
    args = parser.parse_args()
    builds, keys = tables()
    report = Report()
    scanned = {}
    for exe in args.exe:
        scanned |= check_exe(exe, builds, keys, report)
    if args.tsv:
        check_tsv(args.tsv, builds[MAPPED], scanned.get(MAPPED, {}), report)
    print(f"{report.failed} failed")
    sys.exit(bool(report.failed))


if __name__ == "__main__":
    main()
