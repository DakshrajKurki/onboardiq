import json

import openpyxl
import pytest

from onboardiq import MappingMemory, build_output, learn, run_import
from onboardiq.bench.generator import generate
from onboardiq.ingest import detect_tables


@pytest.fixture()
def messy_xlsx(tmp_path):
    wb = openpyxl.Workbook()
    ws = wb.active
    rows = [
        ["SHREE STONE EXPORTS"],
        ["Export Register FY 2026-27"],
        [],
        ["Sr No", "Remarks", "POL", "Desh", "Inv No.", "Tarikh", "Consignee", "Qty", "FOB Value (INR)", "GSTIN"],
    ]
    data = [
        [1, "", "Mundra", "Qatar", "SSE/EXP/001", "05/04/2026", "Gulf Stone Trading FZE", "25.5 MT", "₹4,59,000.00", "08AAPFU0939F1ZV"],
        [2, "urgent", "Kandla", "Italy", "SSE/EXP/002", "17/04/2026", "Marmo Italia SRL", "40 MT", "7.2 Lakh", "08AAPFU0939F1ZV"],
        [3, "", "Mundra", "USA", "SSE/EXP/003", "30/04/2026", "Pacific Granite Inc", "18 MT", "3,24,000/-", "08AAPFU0939F1ZA"],
        [4, "", "Pipavav", "Kenya", "SSE/EXP/004", "02/05/2026", "Kenya Stone Works", "22 MT", "₹3,96,000.00", "08AAPFU0939F1ZV"],
        [5, "", "Mundra", "Germany", "SSE/EXP/005", "11/05/2026", "Hamburg Naturstein GmbH", "31 MT", "₹5,58,000.00", "08AAPFU0939F1ZV"],
    ]
    for r in rows + data:
        ws.append(r)
    ws.append(["Grand Total", None, None, None, None, None, None, None, "25,57,000.00", None])
    ws.append([])
    ws.append(["Prepared by: Accounts Dept"])
    path = tmp_path / "manifest.xlsx"
    wb.save(path)
    return path


def test_structure_detection(messy_xlsx):
    res = run_import(messy_xlsx, "export_manifest")
    assert res.table.shape[0] == 5  # totals + footer removed
    titles = [c.title for c in res.cards if c.kind == "structure"]
    assert any("totals" in t for t in titles)


def test_mapping_and_cleaning(messy_xlsx):
    res = run_import(messy_xlsx, "export_manifest")
    by_src = {m.source.split()[-1].lower(): m for m in res.mappings}
    assert by_src["tarikh"].targets == ["invoice_date"]
    assert by_src["consignee"].targets == ["buyer_name"]
    assert by_src["qty"].targets == ["quantity", "unit"]  # "25.5 MT" split 1:N
    assert by_src["remarks"].is_none
    df, cards = build_output(res)
    assert df["fob_value_inr"].to_list()[1] == 720000.0  # "7.2 Lakh"
    assert df["unit"].to_list()[0] == "MT"
    assert str(df["invoice_date"].to_list()[0]) == "2026-04-05"
    assert any(c.kind == "validation" and "exporter_gstin" in c.title for c in cards)  # one bad checksum


def test_memory_makes_second_import_instant(messy_xlsx):
    mem = MappingMemory(":memory:")
    res = run_import(messy_xlsx, "export_manifest", customer="shreestone", memory=mem)
    for card in res.mapping_cards():
        card.approve()
    assert learn(res, mem, "shreestone") > 0
    again = run_import(messy_xlsx, "export_manifest", customer="shreestone", memory=mem)
    assert all(m.origin == "memory" for m in again.mappings)
    assert all(m.route == "auto" for m in again.mappings)


def test_side_by_side_tables_are_split():
    grid = [
        ["Invoice No", "Amount", None, None, "Country", "Count"],
        ["A1", "100", None, None, "Qatar", "2"],
        ["A2", "200", None, None, "Italy", "1"],
        ["A3", "300", None, None, None, None],
    ]
    tables, cards = detect_tables(grid, "s")
    assert len(tables) == 2
    assert tables[0].header == ["Invoice No", "Amount"]


def test_generator_is_deterministic(tmp_path):
    a = generate(tmp_path / "a", 3, 1, seed=42)
    b = generate(tmp_path / "b", 3, 1, seed=42)
    ta = [json.loads(p.with_suffix(".truth.json").read_text())["columns"] for p in a]
    tb = [json.loads(p.with_suffix(".truth.json").read_text())["columns"] for p in b]
    assert ta == tb
