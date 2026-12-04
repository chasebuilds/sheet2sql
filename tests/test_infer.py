import datetime as dt
from decimal import Decimal

import pytest

from sheet2sql.infer import infer_column


@pytest.mark.parametrize(
    ("name", "values", "expected"),
    [
        ("count", [1, 2, "3", "1,204", 5], "int"),
        ("price", [1.5, 2, "3.25", 4.0, 10.75], "decimal"),
        ("flag", ["Yes", "no", "Y", "N", "yes"], "bool"),
        ("amount", ["$1,200.00", "$5.50", "(12.00)", "$0.99", "7.25"], "currency"),
        ("rate", ["5%", "12.5%", "0%", "100%", "7%"], "percent"),
        ("contact", ["a@example.com", "b.c@example.com", "d@example.com", "e@example.com", "f@example.com"], "email"),
        ("phone", ["(555) 201-0101", "555.201.0102", "+1 555 201 0103", "555-201-0104", "5552010105"], "phone"),
        ("seen_at", ["2024-03-01 10:15", "2024-03-02 11:00:05", dt.datetime(2024, 3, 3, 9, 30), "03/04/2024 4:05 PM", "2024-03-05T08:00:00"], "datetime"),
        ("status", ["Open", "Closed", "Open", "Open", "Closed", "Pending", "Open", "Closed"], "enum"),
        ("zip", ["02134", "40501", "10001", "07030", "60614"], "text"),
        ("label", ["alpha", "bravo", "charlie", "delta", "echo", "foxtrot"], "text"),
    ],
)
def test_logical_types(name, values, expected):
    assert infer_column(name, values).logical == expected


def test_dates_mixed_formats_and_excel_serials():
    vals = [dt.datetime(2024, 1, 15), 45310, "03/18/2024", "2024-03-19", "20-Mar-2024", "March 21, 2024"]
    p = infer_column("order_date", vals)
    assert p.logical == "date"
    assert p.values[1] == dt.date(2024, 1, 19)  # Excel serial 45310
    assert p.values[2] == dt.date(2024, 3, 18)
    assert not p.violations


def test_day_first_detected_per_column():
    p = infer_column("when", ["13/02/2024", "01/03/2024", "25/12/2023", "02/02/2024", "30/06/2024"])
    assert p.logical == "date" and p.dayfirst is True
    assert p.values[1] == dt.date(2024, 3, 1)


def test_serial_numbers_without_date_evidence_stay_int():
    assert infer_column("units", [45000, 45100, 45200, 45300, 45400]).logical == "int"


def test_decimal_precision_and_scale():
    p = infer_column("weight", ["12.5", "1003.125", "7", "0.25", "88.1"])
    assert (p.logical, p.precision, p.scale) == ("decimal", 7, 3)


def test_violations_and_null_tokens():
    p = infer_column("qty", [1, 2, "two", 4, 5, "N/A", 7, 8, 9, 10])
    assert p.logical == "int"
    assert p.violations == [(2, "two")]
    assert p.null_tokens == 1 and p.nulls == 1
    assert 0.5 < p.confidence < 1.0


def test_percent_values_are_fractions():
    p = infer_column("discount", ["5%", "10%", "15%", "0%", "12.5%"])
    assert p.values[0] == Decimal("0.05") and p.values[4] == Decimal("0.125")


def test_mixed_column_falls_back_to_text_with_low_confidence():
    p = infer_column("misc", [1, "a", 2, "b", 3, "c", dt.datetime(2024, 1, 1), "d"])
    assert p.logical == "text"
    assert p.confidence < 0.6
