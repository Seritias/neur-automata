import hashlib
import importlib.util
import struct
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/build_catalog.py"
spec = importlib.util.spec_from_file_location("build_catalog", SCRIPT)
script = importlib.util.module_from_spec(spec)
spec.loader.exec_module(script)
CatalogFormatError = script.CatalogFormatError
build_catalog = script.build_catalog
catalog_from_files = script.catalog_from_files
dat_member = script.dat_member
join_catalog = script.join_catalog
parse_bxm = script.parse_bxm


def _book(rows):
    book = ET.Element("Book")
    types = ET.SubElement(book, "Type")
    for type_id, ui_id in ((0, "0"), (1, "10"), (2, "20")):
        row = ET.SubElement(types, "Type_" + str(type_id))
        ET.SubElement(row, "TypeID").text = str(type_id)
        ET.SubElement(row, "UIID").text = ui_id
    records = ET.SubElement(book, "EmList")
    for i, (em_id, type_id, category, override) in enumerate(rows):
        row = ET.SubElement(records, "List_" + str(i))
        for key, value in (
            ("EmID", em_id),
            ("Type", type_id),
            ("Category", category),
            ("UIID", override),
        ):
            ET.SubElement(row, key).text = str(value)
    return book


def _messages(*pairs):
    return [{"event_name": key, "texts": [{"line": value}]} for key, value in pairs]


def test_join_preserves_ambiguity_and_uses_only_standard_family_labels():
    book = _book(
        [
            ("em0000", 0, 0, -1),
            ("em0000", 2, 4, "0x000a"),
            ("em0010", 1, 0, -1),
            ("em0010", 2, 0, -1),
            ("em0020", 1, 0, "0x000a"),
            ("em1000", 1, 2, -1),
            ("em1000", 1, 2, -1),
            ("pl0000", 0, 0, -1),
        ]
    )
    messages = _messages(
        ("PAUSE_ENEMY_0000", "Small Stubby"),
        ("PAUSE_ENEMY_000a", "Quest Child"),
        ("PAUSE_ENEMY_0010", "Medium Biped"),
        ("PAUSE_ENEMY_0020", "Small Flyer"),
    )
    entries = join_catalog(book, messages)["em_ids"]
    assert entries["em0000"] == {
        "name": None,
        "family_labels": ["Small Stubby"],
        "labels": ["Small Flyer", "Small Stubby"],
    }
    assert entries["em0010"]["name"] is None
    assert entries["em0010"]["family_labels"] == ["Medium Biped", "Small Flyer"]
    assert entries["em0020"] == {
        "name": "Medium Biped",
        "family_labels": ["Medium Biped"],
        "labels": ["Medium Biped"],
    }
    assert entries["em1000"]["name"] == "Medium Biped"
    assert "pl0000" not in entries


def test_unknown_type_label_prevents_false_unique_name():
    book = _book([("em1000", 1, 0, -1), ("em1000", 2, 0, "0x0abc")])
    messages = _messages(("PAUSE_ENEMY_0010", "Marx"))
    assert join_catalog(book, messages)["em_ids"]["em1000"] == {
        "name": None,
        "family_labels": ["Marx"],
        "labels": ["Marx"],
    }


def test_damaged_archive_and_missing_game_paths(tmp_path):
    with pytest.raises(CatalogFormatError, match="DAT header"):
        dat_member(b"broken", "EmList.bxm")
    with pytest.raises(CatalogFormatError, match="BXM header"):
        parse_bxm(b"broken")
    with pytest.raises(CatalogFormatError, match="MCD JSON"):
        catalog_from_files(b"broken", b"not JSON")
    with pytest.raises(FileNotFoundError, match="data002.cpk"):
        build_catalog(tmp_path)


def test_dat_member_rejects_out_of_bounds_member():
    data = bytearray(128)
    data[:4] = b"DAT\0"
    struct.pack_into("<5I", data, 4, 1, 32, 36, 40, 64)
    struct.pack_into("<I", data, 32, 120)
    struct.pack_into("<I", data, 40, 16)
    data[44:56] = b"EmList.bxm\0"
    struct.pack_into("<I", data, 64, 20)
    with pytest.raises(CatalogFormatError, match="exceeds archive"):
        dat_member(bytes(data), "EmList.bxm")


def _variant_catalog(name="Engels", *, variant=None):
    entries = {"em1100": {"name": name, "family_labels": [name], "labels": [name]}}
    if variant is not None:
        entries["em1101"] = variant
    return {"schema": 1, "em_ids": entries, "source": {"archives": []}}


def test_verified_variant_uses_catalog_name_and_records_asset_evidence(monkeypatch):
    canonical_dat, variant_dat = b"canonical asset", b"variant asset"
    monkeypatch.setattr(script, "_EM1100_DAT_SHA", hashlib.sha256(canonical_dat).hexdigest())
    monkeypatch.setattr(script, "_EM1101_DAT_SHA", hashlib.sha256(variant_dat).hexdigest())
    catalog = _variant_catalog("Localized Engels")
    catalog["em_ids"]["em1100"]["family_labels"] = []
    assets = {"em/em1100.dat": canonical_dat, "em/em1101.dat": variant_dat}

    script._add_em1101_variant(catalog, lambda _cpk, member, _dest: assets[member])

    assert catalog["em_ids"]["em1101"] == {
        "name": None,
        "family_labels": ["Localized Engels"],
        "labels": ["Localized Engels"],
    }
    evidence = catalog["source"]["asset_variants"]["em1101"]
    assert evidence["catalog_id"] == "em1100"
    assert {item["path"] for item in evidence["assets"]} == {
        "data006.cpk/em/em1100.dat",
        "data016.cpk/em/em1101.dat",
    }


@pytest.mark.parametrize("missing", [False, True])
def test_variant_requires_both_exact_assets(monkeypatch, missing):
    canonical_dat = b"canonical asset"
    monkeypatch.setattr(script, "_EM1100_DAT_SHA", hashlib.sha256(canonical_dat).hexdigest())
    monkeypatch.setattr(
        script, "_EM1101_DAT_SHA", hashlib.sha256(b"expected variant").hexdigest()
    )
    catalog = _variant_catalog()

    def extract(_cpk, member, _dest):
        if member == "em/em1101.dat":
            if missing:
                raise FileNotFoundError(member)
            return b"modified variant"
        return canonical_dat

    script._add_em1101_variant(catalog, extract)
    assert "em1101" not in catalog["em_ids"]
    assert "asset_variants" not in catalog["source"]


def test_variant_requires_unambiguous_canonical_name_and_preserves_exact_row():
    ambiguous = _variant_catalog()
    ambiguous["em_ids"]["em1100"]["labels"].append("Another label")
    exact = {"name": "Exact unit", "family_labels": ["Exact unit"], "labels": ["Exact unit"]}
    existing = _variant_catalog(variant=exact)

    def unexpected_extract(*_args):
        pytest.fail("assets should not be extracted without an eligible catalog entry")

    script._add_em1101_variant(ambiguous, unexpected_extract)
    script._add_em1101_variant(existing, unexpected_extract)
    assert "em1101" not in ambiguous["em_ids"]
    assert existing["em_ids"]["em1101"] is exact
