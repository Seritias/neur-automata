"""The text sent to Neuro. All of it is in data/neuro_text.toml; this module only fills it in."""

import re
import tomllib
from collections.abc import Sequence
from functools import cache
from pathlib import Path
from string import Formatter

SOURCE = Path(__file__).with_name("data") / "neuro_text.toml"


def _flatten(table: dict, prefix: str = "") -> dict[str, str]:
    flat = {}
    for key, value in table.items():
        if isinstance(value, dict):
            flat.update(_flatten(value, f"{prefix}{key}."))
        elif isinstance(value, str):
            flat[prefix + key] = value
        else:
            raise TypeError(f"{SOURCE.name}: {prefix}{key} must be text or a table")
    return flat


class Phrase(str):
    """A filled-in entry that still knows its key, which names the message it leads."""

    key: str


# Every entry by its dotted key, such as "status.row.boss".
TEXT = _flatten(tomllib.loads(SOURCE.read_text(encoding="utf-8")))


@cache
def placeholders(template: str) -> frozenset[str]:
    return frozenset(name for _, name, _, _ in Formatter().parse(template) if name is not None)


def _fill(template: str, values: dict[str, object]) -> Phrase:
    """A quoted text that ends its own sentence takes the place of the full stop after it."""
    def stop(match: re.Match) -> str:
        quoted = f"{values[match[1]]}{match[2]}"
        return match[0][:-1] if quoted.endswith(('."', '!"', '?"')) else match[0]

    return Phrase(re.sub(r'\{(\w+)\}("?)\.(?!\.)', stop, template).format(**values))


def phrase(key: str, /, **values: object) -> Phrase:
    """One entry, filled in. The values must be exactly the entry's placeholders."""
    if key not in TEXT:
        raise KeyError(f"{SOURCE.name} has no entry {key}")
    template = TEXT[key]
    if placeholders(template) != set(values):
        raise ValueError(
            f"{SOURCE.name}: {key} has the placeholders {sorted(placeholders(template))}, "
            f"but the code fills in {sorted(values)}"
        )
    text = _fill(template, values)
    text.key = key
    return text


def joined(separator: str, parts: Sequence[Phrase]) -> Phrase:
    """Several entries as one text, under the key of the first."""
    text = Phrase(separator.join(parts))
    text.key = parts[0].key
    return text


def plural(key: str, count: int, /, **values: object) -> Phrase:
    """The `one` or the `many` entry under a key, by count."""
    return phrase(f"{key}.one" if count == 1 else f"{key}.many", **values)


def phrases(key: str, /, **values: object) -> dict[str, Phrase]:
    """Every entry directly under a key, filled in, by its own name.

    The entries are alternatives (one per order, per game mode), so one may leave
    a value unused, but none may have a placeholder that is not among the values.
    """
    start = key + "."
    found = {
        name[len(start):]: template
        for name, template in TEXT.items()
        if name.startswith(start) and "." not in name[len(start):]
    }
    if not found:
        raise KeyError(f"{SOURCE.name} has no entries under {key}")
    filled = {}
    for name, template in found.items():
        unknown = placeholders(template) - set(values)
        if unknown:
            raise ValueError(
                f"{SOURCE.name}: {start}{name} has the placeholders {sorted(unknown)}, "
                f"which the code does not fill in"
            )
        filled[name] = _fill(template, values)
        filled[name].key = start + name
    return filled
