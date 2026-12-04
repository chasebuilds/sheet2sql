from pathlib import Path

import openpyxl

from sheet2sql.reader import read_path
from sheet2sql.regions import find_regions

FIXTURES = Path(__file__).parent / "fixtures"


def _book(tmp_path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Report"
    ws["A1"] = "Quarterly stock"
    ws.append(["Item", None, None, None, "Where", None])
    ws.merge_cells("A2:B2")
    ws.merge_cells("E2:F2")
    ws.append(["Code", "Units", None, None, "Site", "City"])
    for i in range(1, 6):
        ws.append([f"X{i}", i * 10, None, None, f"S{i}", "Leeds" if i % 2 else "York"])
    ws.append(["Total", 150])
    ws.append(["This sheet is refreshed every Monday morning"])
    p = tmp_path / "book.xlsx"
    wb.save(p)
    return p


def test_side_by_side_tables_merged_headers_and_totals(tmp_path):
    (sheet,) = read_path(_book(tmp_path))
    regions, _notes = find_regions(sheet)
    assert [r.name for r in regions] == ["quarterly_stock", "report_2"]
    left, right = regions
    assert left.columns == ["code", "units"]
    assert left.groups == ["Item", "Item"]
    assert len(left.rows) == 5
    assert [e["reason"] for e in left.excluded] == ["total row", "note row"]
    assert left.addr(0, 1) == "B4"
    assert right.columns == ["site", "city"] and len(right.rows) == 5
    assert right.groups == ["Where", "Where"]


def test_note_rows_and_title_blocks(tmp_path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws["A1"] = "Exported from the till"
    ws.append([])
    ws.append(["Day", "Sales", "Staff"])
    for d in range(1, 5):
        ws.append([d, d * 100, "Pat"])
    ws.append(["Note: figures exclude VAT and refunds"])
    p = tmp_path / "b.xlsx"
    wb.save(p)
    (sheet,) = read_path(p)
    regions, notes = find_regions(sheet)
    assert len(regions) == 1 and regions[0].header_row == 3
    assert regions[0].excluded[0]["reason"] == "note row"
    assert notes[0]["text"] == "Exported from the till"


def test_csv_reader():
    (sheet,) = read_path(FIXTURES / "visits.csv")
    (reg,), _ = find_regions(sheet)
    assert reg.columns == ["visit_ref", "visitor", "visited_on", "fee", "paid"]
    assert len(reg.rows) == 6
