import json
from pathlib import Path

from sheet2sql.cli import main
from sheet2sql.evaluate import evaluate

FIXTURES = Path(__file__).parent / "fixtures"


def test_cli_commands(corpus, tmp_path, capsys):
    files = [str(p) for p in corpus["paths"]]
    assert main(["analyze", *files, "--out", str(tmp_path / "a")]) == 0
    assert (tmp_path / "a" / "report.html").exists()
    data = json.loads((tmp_path / "a" / "analysis.json").read_text(encoding="utf-8"))
    assert len(data["tables"]) == 5

    assert main(["plan", *files, "--out", str(tmp_path / "p")]) == 0
    assert (tmp_path / "p" / "schema.postgres.sql").exists() and not (tmp_path / "p" / "migrated.db").exists()

    assert main(["migrate", *files, "--out", str(tmp_path / "m")]) == 0
    md = (tmp_path / "m" / "migration.md").read_text(encoding="utf-8")
    assert "Result: **PASS**" in md and "## Changes" in md
    html = (tmp_path / "m" / "report.html").read_text(encoding="utf-8")
    assert "backdrop-filter" in html and "all checks passed" in html
    assert "PASS" in capsys.readouterr().out


def test_cli_on_csv_fixture(tmp_path):
    assert main(["migrate", str(FIXTURES / "visits.csv"), "--out", str(tmp_path)]) == 0
    plan = json.loads((tmp_path / "plan.json").read_text(encoding="utf-8"))
    visits = next(t for t in plan["tables"] if t["name"] == "visits")
    types = {c["name"]: c["logical"] for c in visits["columns"]}
    assert types["visited_on"] == "date" and types["fee"] == "decimal" and types["paid"] == "bool"
    assert visits["primary_key"] == ["visit_ref"]


def test_missing_file_is_an_error(tmp_path):
    assert main(["analyze", str(tmp_path / "nope.xlsx")]) == 2


def test_accuracy_on_corpus():
    res = evaluate([1, 2, 3])
    assert res["table_detection"] == 1.0
    assert res["type_accuracy"] >= 0.95
    assert res["pk_accuracy"] == 1.0
    assert res["fk_precision"] == 1.0 and res["fk_recall"] == 1.0
