"""Rebuild the enemy label catalog from an installed NieR:Automata (development tool).

Needs network access on first use and a local g++. The package ships its own curated
name table in src/neur_automata/data/creatures.json, in a different shape from this output.
"""

import argparse
import hashlib
import json
import re
import struct
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
import xml.etree.ElementTree as ET
from collections import defaultdict
from io import BytesIO
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class CatalogFormatError(ValueError):
    """An extracted game asset is incomplete or has an unexpected layout."""


def dat_member(data: bytes, wanted: str) -> bytes:
    """Read one named member of a NieR DAT archive."""
    if len(data) < 32 or data[:4] != b"DAT\0":
        raise CatalogFormatError("invalid DAT header")
    count, offsets_at, _ext_at, names_at, sizes_at = struct.unpack_from("<5I", data, 4)
    if count > 10000 or not all(x < len(data) for x in (offsets_at, names_at, sizes_at)):
        raise CatalogFormatError("invalid DAT table offsets")
    if offsets_at + count * 4 > len(data) or sizes_at + count * 4 > len(data):
        raise CatalogFormatError("truncated DAT table")
    if names_at + 4 > len(data):
        raise CatalogFormatError("truncated DAT name table")
    alignment = struct.unpack_from("<I", data, names_at)[0]
    if not 1 <= alignment <= 256:
        raise CatalogFormatError("invalid DAT name alignment")
    position = names_at + 4
    for i in range(count):
        parts = []
        for _ in range(100):
            if position + alignment > len(data):
                raise CatalogFormatError("truncated DAT filename")
            chunk = data[position : position + alignment]
            position += alignment
            parts.append(chunk.rstrip(b"\0"))
            if chunk[-1] == 0:
                break
        else:
            raise CatalogFormatError("DAT filename exceeds limit")
        try:
            name = b"".join(parts).decode("ascii")
        except UnicodeDecodeError as exc:
            raise CatalogFormatError("invalid DAT filename") from exc
        if name == wanted:
            offset = struct.unpack_from("<I", data, offsets_at + 4 * i)[0]
            size = struct.unpack_from("<I", data, sizes_at + 4 * i)[0]
            if offset + size > len(data):
                raise CatalogFormatError("DAT member exceeds archive")
            return data[offset : offset + size]
    raise CatalogFormatError(f"DAT member missing: {wanted}")


def parse_bxm(data: bytes) -> ET.Element:
    """Decode the game BXM node table and Shift-JIS string pool."""
    if len(data) < 16 or data[:4] not in (b"BXM\0", b"XML\0"):
        raise CatalogFormatError("invalid BXM header")
    _flags, node_count, pair_count, pool_size = struct.unpack_from(">IHHI", data, 4)
    pool = 16 + node_count * 8 + pair_count * 4
    if not node_count or pool + pool_size > len(data):
        raise CatalogFormatError("truncated BXM tables")
    nodes = [struct.unpack_from(">4H", data, 16 + 8 * i) for i in range(node_count)]
    pairs = [
        struct.unpack_from(">2H", data, 16 + node_count * 8 + 4 * i) for i in range(pair_count)
    ]

    def string(offset: int) -> str:
        if offset == 0xFFFF:
            return ""
        if offset >= pool_size:
            raise CatalogFormatError("BXM string offset outside pool")
        start = pool + offset
        end = data.find(b"\0", start, pool + pool_size)
        if end < 0:
            raise CatalogFormatError("unterminated BXM string")
        return data[start:end].decode("shift_jis")

    elements = []
    for children, first, attrs, index in nodes:
        if index >= pair_count or index + attrs >= pair_count:
            raise CatalogFormatError("invalid BXM data index")
        name, value = map(string, pairs[index])
        if not name:
            raise CatalogFormatError("empty BXM node name")
        attributes = {
            string(pairs[index + j + 1][0]): string(pairs[index + j + 1][1]) for j in range(attrs)
        }
        element = ET.Element(name, attributes)
        element.text = value or None
        elements.append(element)
        if children and first >= node_count:
            raise CatalogFormatError("invalid BXM child index")
    for i, (children, first, _attrs, _index) in enumerate(nodes):
        if not children:
            continue
        # Direct siblings occupy consecutive records before the first child's descendants.
        last = nodes[first][1]
        indices = [first, *range(first + 1, last)]
        if last > node_count or len(indices) != children or first <= i:
            raise CatalogFormatError("invalid BXM tree")
        for child in indices:
            elements[i].append(elements[child])
    return elements[0]


def join_catalog(em_list: ET.Element, mcd_messages: list[dict]) -> dict:
    """Join Unit Data rows to their exact localized MCD labels."""
    if em_list.tag != "Book":
        raise CatalogFormatError("unexpected EmList root")
    types_node = em_list.find("Type")
    records_node = em_list.find("EmList")
    if types_node is None or records_node is None:
        raise CatalogFormatError("EmList missing Type or record table")
    types = {}
    for row in types_node:
        types[int(row.findtext("TypeID"))] = row.findtext("UIID")
    labels = {}
    for message in mcd_messages:
        key = message.get("event_name", "")
        lines = message.get("texts", [])
        if re.fullmatch(r"PAUSE_ENEMY_[0-9a-f]{4}(?:_US)?", key, re.I):
            value = " ".join(x.get("line", "").strip() for x in lines).strip()
            if value and "<" not in value and len(value) <= 80:
                labels[key] = value

    by_id = defaultdict(list)
    for row in records_node:
        em_id = (row.findtext("EmID") or "").lower()
        if not re.fullmatch(r"em[0-9a-f]{4}", em_id):
            continue
        type_id = int(row.findtext("Type"))
        if type_id not in types:
            raise CatalogFormatError(f"missing Unit Data type {type_id}")
        # Type UIID is the model/family name. Row UIID is often a loadout
        # modifier (for example "Shield-equipped"), not a creature name.
        code = types[type_id].zfill(4)
        if not re.fullmatch(r"[0-9a-f]{4}", code, re.I):
            continue
        # The US-specific event wins if both variants are present.
        key = f"PAUSE_ENEMY_{code}"
        label = labels.get(key + "_US", labels.get(key))
        by_id[em_id].append((int(row.findtext("Category")), label))
    if not by_id:
        raise CatalogFormatError("no enemy records found")

    entries = {}
    for em_id, records in sorted(by_id.items()):
        known = sorted({label for _category, label in records if label})
        standard = sorted({label for category, label in records if category == 0 and label})
        # An unknown record may hide a different variant, so a single name requires
        # complete coverage as well as agreement across all records.
        unique = known[0] if len(known) == 1 and all(label for _, label in records) else None
        entries[em_id] = {"name": unique, "family_labels": standard, "labels": known}
    return {"schema": 1, "em_ids": entries}


def catalog_from_files(em_list_bxm: bytes, mcd_json: bytes) -> dict:
    try:
        messages = json.loads(mcd_json)["messages"]
    except (ValueError, KeyError, TypeError) as exc:
        raise CatalogFormatError("invalid MCD JSON") from exc
    if not isinstance(messages, list):
        raise CatalogFormatError("invalid MCD messages")
    return join_catalog(parse_bxm(em_list_bxm), messages)


def write_catalog(path: Path, catalog: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(catalog, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


_CPK_REV = "ad5f0b8ab446dadf50ee4d50f139fa777fda357c"
_CPK_SHA = "ab296c68461d0d8666de5120dace8fb160a74a8987f0df3c2888759c01c31f1a"
_MCD_REV = "a5a8e71950839938e27cb3c70d58b77727cb8ac6"
_MCD_SHA = "8d9fa20f8dd44d432189bf2919affecd3025e44299a261b0114e4932fe80d730"
_EM1100_DAT_SHA = "93e93205c023b2420094a3ba0d1274396ce0b064dc828099fe5629e243e80f64"
_EM1101_DAT_SHA = "4dc21ea41aca63c3e5d91edf8a74d821b494714191acbb742a7b55dfd6d506ca"


def _add_em1101_variant(catalog: dict, extract) -> None:
    """Add the one researched asset variant when both installed DATs match."""
    entries = catalog["em_ids"]
    canonical = entries.get("em1100", {})
    name = canonical.get("name")
    if (
        "em1101" in entries
        or not isinstance(name, str)
        or not name
        or canonical.get("labels") != [name]
    ):
        return
    assets = (
        ("data006.cpk", "em/em1100.dat", "em1100.dat", _EM1100_DAT_SHA),
        ("data016.cpk", "em/em1101.dat", "em1101.dat", _EM1101_DAT_SHA),
    )
    try:
        if any(
            hashlib.sha256(extract(cpk, member, dest)).hexdigest() != digest
            for cpk, member, dest, digest in assets
        ):
            return
    except (OSError, subprocess.CalledProcessError, CatalogFormatError):
        return
    entries["em1101"] = {"name": None, "family_labels": [name], "labels": [name]}
    catalog["source"]["asset_variants"] = {
        "em1101": {
            "catalog_id": "em1100",
            "assets": [
                {"path": f"{cpk}/{member}", "sha256": digest}
                for cpk, member, _dest, digest in assets
            ],
        }
    }


def _dependency(owner: str, repo: str, revision: str, digest: str, dest: Path) -> Path:
    if dest.is_dir() and (dest / "README.md").exists():
        return dest
    url = f"https://github.com/{owner}/{repo}/archive/{revision}.tar.gz"
    payload = urllib.request.urlopen(url, timeout=30).read()
    if hashlib.sha256(payload).hexdigest() != digest:
        raise CatalogFormatError(f"checksum mismatch: {repo}")
    dest.mkdir(parents=True, exist_ok=True)
    with tarfile.open(fileobj=BytesIO(payload), mode="r:gz") as archive:
        prefix = f"{repo}-{revision}/"
        for member in archive.getmembers():
            if not member.isfile() or not member.name.startswith(prefix):
                continue
            relative = Path(member.name[len(prefix) :])
            if ".." in relative.parts or relative.is_absolute():
                raise CatalogFormatError("invalid dependency path")
            target = dest / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.extractfile(member) as source:
                target.write_bytes(source.read())
    return dest


def build_catalog(game_dir: Path) -> dict:
    """Extract and join the installed game's short English Unit Data labels."""
    game_dir = Path(game_dir)
    data_dir = game_dir / "data"
    for name in ("data002.cpk", "data009.cpk"):
        if not (data_dir / name).is_file():
            raise FileNotFoundError(data_dir / name)
    cache = ROOT / "native" / "build" / "deps" / "catalog"
    cpk_source = _dependency("darkruss48", "cpk-toolkit", _CPK_REV, _CPK_SHA, cache / "cpk-toolkit")
    mcd_source = _dependency(
        "WoefulWolf", "Automata_MCD_Patcher", _MCD_REV, _MCD_SHA, cache / "mcd-patcher"
    )
    cpk_tool = cache / "cpk-tool"
    if not cpk_tool.is_file():
        subprocess.run(
            [
                "g++",
                "-std=c++17",
                "-O2",
                "-include",
                "algorithm",
                "-include",
                "stdexcept",
                "-o",
                str(cpk_tool),
                *(
                    str(cpk_source / "src" / x)
                    for x in ("main.cpp", "cpk.cpp", "utf.cpp", "crilayla.cpp")
                ),
            ],
            check=True,
        )
    with tempfile.TemporaryDirectory(prefix="neur-automata-catalog-") as tmp:
        work = Path(tmp)

        def extract(cpk: str, member: str, destination: str) -> bytes:
            path = work / destination
            subprocess.run(
                [str(cpk_tool), "-e", str(data_dir / cpk), "-f", member, str(path)],
                check=True,
                stdout=subprocess.DEVNULL,
            )
            return path.read_bytes()

        em_list = dat_member(extract("data002.cpk", "core/coregm.dat", "coregm.dat"), "EmList.bxm")
        pause = extract("data009.cpk", "ui/ui_pause_us.dat", "ui_pause_us.dat")
        mcd = work / "messpause.mcd"
        mcd.write_bytes(dat_member(pause, "messpause.mcd"))
        decoded = work / "messpause.json"
        subprocess.run(
            [sys.executable, str(mcd_source / "mcd.py"), str(mcd), str(decoded)],
            check=True,
            stdout=subprocess.DEVNULL,
        )
        result = catalog_from_files(em_list, decoded.read_bytes())
        result["source"] = {
            "game": "NieR:Automata",
            "locale": "us",
            "archives": ["data002.cpk", "data009.cpk"],
        }
        if (data_dir / "data006.cpk").is_file() and (data_dir / "data016.cpk").is_file():
            _add_em1101_variant(result, extract)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "game_dir",
        nargs="?",
        type=Path,
        default=Path.home() / ".local/share/Steam/steamapps/common/NieRAutomata",
    )
    parser.add_argument(
        "-o", "--output", type=Path, default=ROOT / "native/build/neur-automata-catalog.json"
    )
    args = parser.parse_args()
    catalog = build_catalog(args.game_dir)
    write_catalog(args.output, catalog)
    print(f"Wrote {args.output} ({len(catalog['em_ids'])} enemy IDs)")


if __name__ == "__main__":
    main()
