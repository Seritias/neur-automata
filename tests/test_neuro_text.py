"""The code and data/neuro_text.toml must name the same entries and placeholders."""

import ast
import re
from pathlib import Path
from string import Formatter
from typing import get_args

import neur_automata
from neur_automata.healing import SIZES
from neur_automata.models import RULES, STANCES, Mode, Trial
from neur_automata.neuro_text import TEXT, phrase, placeholders

LOOKUPS = ("phrase", "plural", "phrases")


def literal_keys(node: ast.expr, where: str) -> list[str]:
    """The keys a lookup can name: one literal, or the two literals of `a if x else b`."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return [node.value]
    if isinstance(node, ast.IfExp):
        return literal_keys(node.body, where) + literal_keys(node.orelse, where)
    raise AssertionError(f"{where}: the key must be written out, not computed")


def lookups():
    """Every lookup in the package: (function, keys, names of the values, place)."""
    for path in sorted(Path(neur_automata.__file__).parent.glob("*.py")):
        if path.name == "neuro_text.py":
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                    and node.func.id in LOOKUPS):
                continue
            where = f"{path.name}:{node.lineno}"
            assert all(value.arg for value in node.keywords), f"{where}: name every value"
            values = {value.arg for value in node.keywords}
            yield node.func.id, literal_keys(node.args[0], where), values, where


def entries_of(function: str, key: str) -> list[str]:
    if function == "phrase":
        return [key]
    if function == "plural":
        return [f"{key}.one", f"{key}.many"]
    return [name for name in TEXT if name.startswith(f"{key}.") and "." not in name[len(key) + 1:]]


def test_the_code_and_the_file_name_the_same_entries_and_placeholders():
    used = set()
    for function, keys, values, where in lookups():
        for key in keys:
            entries = entries_of(function, key)
            assert entries, f"{where}: the file has no entries under {key}"
            for entry in entries:
                assert entry in TEXT, f"{where}: the file has no entry {entry}"
                wanted = placeholders(TEXT[entry])
                # The entries of a table are alternatives, so one may leave a value unused.
                matches = wanted <= values if function == "phrases" else wanted == values
                assert matches, f"{where}: {entry} has {sorted(wanted)}, the code {sorted(values)}"
            used.update(entries)
    assert sorted(set(TEXT) - used) == [], "entries no code uses"


# What the code looks up in each table by a value it only has at run time. The first
# test reads a table's keys from the file, so it cannot see one that is missing.


def programs_of_the_adapter() -> set[str]:
    source = Path(__file__).parents[1] / "native/programs.hpp"
    return set(re.findall(r'\{\d+, "([^"]+)"', source.read_text("utf-8")))


def hack_options() -> set[str]:
    source = Path(__file__).parents[1] / "native/hacking_menu.hpp"
    return set(re.findall(r'case \w+: return "([^"]+)"', source.read_text("utf-8")))


TABLES = {
    "status.marker.directions": {str(angle) for angle in range(0, 360, 45)},
    "status.pod_kind": {"A", "B", "C"},
    "status.gun.aim": set(RULES),
    "context.focus_ended.reason": {"defeated", "destroyed", "lost", "peaceful"},
    "context.fight_update.boss_state": {"75", "50", "25"},
    "actions.program": programs_of_the_adapter(),
    "results.pod_program.charging": {"1", "2"},
    "context.program.reason": {
        "target_lost", "no_target", "play_ended", "not_ready", "order_changed",
        "ownership_lost", "went_down", "no_activation", "program_changed", "player_changed",
        "switch_failed", "pod_not_owned",
        "invalid_target", "input_unavailable", "unavailable", "android_busy",
    },
    "context.self_destruct.reason": {
        "ownership_lost", "interrupted", "android_busy", "no_activation", "setting_off",
        "one_hp", "already_running", "already_berserk",
    },
    "status.fishing.line": {"none", "out", "spent"},
    "context.fishing.catch": {"pod_b", "iron_pipe", "unnamed"},
    "context.taunt.reason": {
        "ownership_lost", "not_hostile", "light_blocked", "no_activation",
    },
    "context.heal.reason": {
        "ownership_lost", "no_answer", "not_in_play", "dead", "full_hp", "out_of_stock",
        "game_refused", "unknown_item",
    },
    "context.trial.name": set(get_args(Trial)),
    "context.trial.breaks": {"no_pod", "dark", "unhurt"},
    "context.trial.off": {"no_pod", "dark"},
    "names.recovery_item": set(SIZES),
    "context.hack_walk.scene": {"ad1", "abd"},
    "context.hack.failed_reason": {"time", "lives"},
    "forces.hack.effect": hack_options(),
    "forces.ending_e.effect": {
        f"{about} {option}" for about in ("give-up", "connect", "help", "pods")
        for option in ("yes", "no")
    },
    "forces.hack_orders.trait": {
        "follows", "moves", "shoots", "shoots-four-ways", "shoots-all-around", "shoots-three",
        "shoots-wide", "shoots-missiles", "explodes",
    },
    "results.suspended.program": {"riding", "fishing", "person"},
    "results.suspended.mode": set(get_args(Mode)) - {"world", "flight"},
    "results.pod_target.effect": set(RULES),
    "results.partner_stance.effect": set(STANCES),
}


def test_each_table_has_the_keys_the_code_looks_up():
    looked_up = {key for function, keys, _, _ in lookups() if function == "phrases" for key in keys}
    assert looked_up == set(TABLES), "list every table that the code reads with phrases()"
    for table, keys in TABLES.items():
        assert {name[len(table) + 1:] for name in entries_of("phrases", table)} == keys, table


def test_no_entry_uses_a_conversion_or_a_format():
    # The placeholders are compared by name only, so `{count:z}` would pass and then fail
    # in the middle of a session.
    for key, template in TEXT.items():
        for _, name, spec, conversion in Formatter().parse(template):
            assert not spec and not conversion, f"{key}: write {{{name}}} without a format"


def test_a_quote_that_ends_its_own_sentence_takes_the_place_of_the_full_stop():
    def answered(option: str) -> str:
        return phrase("results.choose.answered", option=option)

    assert answered("Agree to help.") == 'You have already answered "Agree to help."'
    assert answered("Agree to help") == 'You have already answered "Agree to help".'
