"""Command line: sheet2sql analyze|plan|migrate|eval."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .analyze import analyze
from .ddl import render
from .loader import migrate
from .normalize import build_plan
from .report import render_html, render_markdown


def _write(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8")
    print(f"  wrote {path}")


def _summary(an) -> None:
    for t in an.tables:
        pk = ", ".join(t.pk) or "none"
        print(f"  {t.name:<16} {t.nrows:>6} rows  pk=({pk}) {t.pk_confidence:.2f}  {t.region.location}")
        for fk in t.fks:
            print(f"      fk {fk['column']} -> {fk['ref_table']}.{fk['ref_column']} ({fk['confidence']:.2f}, {len(fk['orphans'])} orphans)")
    sev = {s: sum(i["severity"] == s for i in an.issues) for s in ("error", "warn", "info")}
    print(f"  issues: {sev['error']} errors, {sev['warn']} warnings, {sev['info']} notes")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="sheet2sql", description="Spreadsheet to database migrator.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, help_ in [
        ("analyze", "find tables, infer types and keys, write report.html and analysis.json"),
        ("plan", "analyze plus normalization plan and DDL for SQLite and PostgreSQL"),
        ("migrate", "plan plus load into SQLite and reconcile"),
    ]:
        p = sub.add_parser(name, help=help_)
        p.add_argument("files", nargs="+", help=".xlsx or .csv files")
        p.add_argument("--out", default="sheet2sql_out", help="output folder (default: sheet2sql_out)")
        if name == "migrate":
            p.add_argument("--db", help="SQLite file (default: OUT/migrated.db)")
    ev = sub.add_parser("eval", help="score inference on the synthetic corpus")
    ev.add_argument("--seeds", type=int, default=10)
    ev.add_argument("--verbose", action="store_true")
    a = ap.parse_args(argv)

    if a.cmd == "eval":
        from .evaluate import evaluate

        res = evaluate(list(range(1, a.seeds + 1)))
        for k in ("table_detection", "type_accuracy", "pk_accuracy", "fk_precision", "fk_recall", "columns_scored"):
            print(f"{k:<16} {res[k]}")
        if a.verbose:
            for p in res["per_seed"]:
                for m in p["misses"]:
                    print(f"  seed {p['seed']}: {m}")
        return 0

    missing = [f for f in a.files if not Path(f).exists()]
    if missing:
        print(f"error: not found: {', '.join(missing)}", file=sys.stderr)
        return 2
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    print(f"analyzing {len(a.files)} file(s)")
    an = analyze(a.files)
    _summary(an)
    if a.cmd == "analyze":
        _write(out / "analysis.json", json.dumps(an.to_dict(), indent=2, default=str))
        _write(out / "report.html", render_html(an))
        return 0

    plan = build_plan(an)
    ddl_files = []
    for dialect in ("sqlite", "postgres"):
        f = out / f"schema.{dialect}.sql"
        _write(f, render(plan, dialect))
        ddl_files.append(f.name)
    _write(out / "plan.json", json.dumps(plan.to_dict(), indent=2, default=str))
    recon = None
    if a.cmd == "migrate":
        db = Path(a.db) if a.db else out / "migrated.db"
        recon = migrate(plan, db)
        ddl_files.append(db.name)
        _write(out / "reconciliation.json", json.dumps(recon, indent=2, default=str))
        rt = recon["round_trip"]
        print(f"  loaded {db}: {'PASS' if recon['ok'] else 'FAIL'}, {rt['cells']} cells round-tripped, {rt['mismatch_count']} mismatches")
    _write(out / "report.html", render_html(an, plan, recon))
    _write(out / "migration.md", render_markdown(an, plan, recon, ddl_files))
    return 0 if recon is None or recon["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
