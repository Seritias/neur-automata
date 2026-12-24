"""The code and data/neuro_text.toml must name the same entries and placeholders."""

import ast
from pathlib import Path

import pytest

import neur_automata
from neur_automata.neuro_text import TEXT, phrase, phrases, placeholders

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


def test_a_wrong_key_or_placeholder_fails_loudly():
    with pytest.raises(KeyError):
        phrase("status.no_such_entry")
    with pytest.raises(KeyError):
        phrases("status.no_such_table")
    with pytest.raises(ValueError):
        phrase("status.hostiles", count=3)
    with pytest.raises(ValueError):
        phrase("status.more_hostiles")
    with pytest.raises(ValueError):
        phrases("results.pod_order.effect", human="Vedal")
