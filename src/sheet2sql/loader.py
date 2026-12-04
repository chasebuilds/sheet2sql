"""Stage 4: load the plan into SQLite and reconcile row counts, checksums and a full round trip."""

from __future__ import annotations

import datetime as dt
import hashlib
import sqlite3
from decimal import Decimal
from pathlib import Path
from typing import Any

from .ddl import q, render
from .normalize import Plan
from .util import is_idlike

DECIMALS = {"decimal", "currency", "percent"}


def canon(v: Any, logical: str, scale: int | None = None, fold: bool = False) -> str:
    """One text form per value, the same whether it comes from memory or from SQLite."""
    if v is None:
        return "\\N"
    if logical == "bool":
        return str(int(bool(v)))
    if logical == "int":
        return str(int(v))
    if logical in DECIMALS:
        return str(Decimal(str(v)).quantize(Decimal(1).scaleb(-(scale or 0))))
    if isinstance(v, dt.datetime):
        return v.isoformat(sep=" ")
    if isinstance(v, dt.date):
        return v.isoformat()
    s = str(v)
    return " ".join(s.casefold().split()) if fold else s


def to_db(v: Any) -> Any:
    if isinstance(v, bool):
        return int(v)
    if isinstance(v, Decimal):
        return str(v)
    if isinstance(v, dt.datetime):
        return v.isoformat(sep=" ")
    if isinstance(v, dt.date):
        return v.isoformat()
    return v


def _checksum(rows: list[tuple[str, ...]]) -> str:
    h = hashlib.sha256()
    for r in sorted(rows):
        h.update("\x1f".join(r).encode("utf-8"))
        h.update(b"\n")
    return h.hexdigest()[:16]


def load(plan: Plan, db_path: str | Path) -> sqlite3.Connection:
    db_path = Path(db_path)
    if db_path.exists():
        db_path.unlink()
    conn = sqlite3.connect(db_path)
    conn.executescript(render(plan, "sqlite"))
    with conn:
        for d in plan.datasets:
            names = d.names
            sql = f"INSERT INTO {q(d.name)} ({', '.join(q(n) for n in names)}) VALUES ({', '.join('?' for _ in names)})"
            conn.executemany(sql, [[to_db(r.get(n)) for n in names] for r in d.rows])
        conn.executemany(
            "INSERT INTO sheet2sql_rejects (table_name, column_name, cell, raw_value, reason) VALUES (?, ?, ?, ?, ?)",
            [(r["table"], r["column"], r["cell"], r["value"], r["reason"]) for r in plan.rejects],
        )
    return conn


def _select(conn: sqlite3.Connection, table: str) -> list[dict]:
    cur = conn.execute(f"SELECT * FROM {q(table)}")
    names = [c[0] for c in cur.description]
    return [dict(zip(names, row, strict=True)) for row in cur.fetchall()]


def reconstruct(plan: Plan, conn: sqlite3.Connection) -> dict[str, list[dict]]:
    """Undo every applied change on data read back from SQLite, giving the source tables again."""
    db = {d.name: _select(conn, d.name) for d in plan.datasets}
    for ch in reversed([c for c in plan.changes if c.applied]):
        rows = db[ch.table]
        det = ch.detail
        if ch.kind == "lookup_table":
            names = {r["id"]: r["name"] for r in db[ch.target]}
            for r in rows:
                r[det["column"]] = names.get(r.pop(det["id_column"]))
        elif ch.kind == "extract_entity":
            ent = {r[det["key"]]: r for r in db[ch.target]}
            for r in rows:
                e = ent.get(r[det["key"]])
                for col in det["deps"]:
                    r[col] = e[col] if e else None
        elif ch.kind == "redundant_column":
            ref = {r[det["ref_pk"]]: r for r in db[ch.target]}
            for r in rows:
                e = ref.get(r[det["fk"]])
                for y, z in det["mapping"].items():
                    r[y] = e[z] if e else None
        elif ch.kind == "repeating_group":
            child = {(r[det["pk"]], r["seq"]): r[det["stem"]] for r in db[ch.target]}
            for r in rows:
                for col, seq in det["members"].items():
                    r[col] = child.get((r[det["pk"]], seq))
    return {name: db[name] for name in plan.snapshot}


def reconcile(plan: Plan, conn: sqlite3.Connection) -> dict:
    tables = []
    for d in plan.datasets:
        cols = d.cols
        mem = [tuple(canon(r.get(c.name), c.logical, c.scale) for c in cols) for r in d.rows]
        got = _select(conn, d.name)
        db = [tuple(canon(r[c.name], c.logical, c.scale) for c in cols) for r in got]
        exp_sum, got_sum = _checksum(mem), _checksum(db)
        tables.append(
            {
                "table": d.name,
                "expected_rows": len(mem),
                "loaded_rows": len(db),
                "expected_checksum": exp_sum,
                "loaded_checksum": got_sum,
                "ok": len(mem) == len(db) and exp_sum == got_sum,
            }
        )

    sources = []
    for t in plan.analysis.tables:
        loaded = conn.execute(f"SELECT COUNT(*) FROM {q(t.name)}").fetchone()[0]
        sums = []
        base_cols = set(plan.dataset(t.name).names)
        for c in t.columns:
            if c.logical in DECIMALS | {"int"} and c.name in base_cols and not is_idlike(c.name):
                src = sum((Decimal(str(v)) for v in c.values if v is not None), Decimal(0))
                dbv = conn.execute(f"SELECT TOTAL({q(c.name)}) FROM {q(t.name)}").fetchone()[0]
                # SQLite sums NUMERIC as REAL, so allow float rounding but nothing a lost row would explain.
                ok = abs(Decimal(str(dbv)) - src) <= Decimal("0.005") + abs(src) * Decimal("1e-9")
                sums.append({"column": c.name, "source": str(src), "loaded": f"{dbv:.4f}", "ok": bool(ok)})
        sources.append(
            {
                "table": t.name,
                "source_rows": t.nrows,
                "loaded_rows": loaded,
                "excluded_rows": len(t.region.excluded),
                "sums": sums,
                "ok": loaded == t.nrows and all(s["ok"] for s in sums),
            }
        )

    types = {t.name: {c.name: (c.logical, c.scale) for c in t.columns} for t in plan.analysis.tables}
    folded = {(ch.table, col) for ch in plan.changes if ch.applied and ch.kind in ("lookup_table", "redundant_column") for col in ch.columns}
    back = reconstruct(plan, conn)
    cells, mismatches = 0, []
    for name, snap in plan.snapshot.items():
        ds = plan.dataset(name)
        pk = ds.pk if ds.source == name else []
        tmap = dict(types[name])
        tmap.setdefault("row_id", ("int", None))

        def key(r: dict, pk: list[str] = pk, tmap: dict = tmap) -> tuple:
            return tuple(canon(r[k], *tmap[k]) for k in pk)

        got = {key(r): r for r in back[name]}
        for r in snap:
            g = got.get(key(r))
            for col, v in r.items():
                cells += 1
                logical, scale = tmap[col]
                fold = (name, col) in folded
                a = canon(v, logical, scale, fold)
                b = canon(g.get(col) if g else None, logical, scale, fold)
                if a != b:
                    mismatches.append({"table": name, "column": col, "key": key(r), "expected": a, "loaded": b})
    fk_bad = conn.execute("PRAGMA foreign_key_check").fetchall()
    ok = all(t["ok"] for t in tables) and all(s["ok"] for s in sources) and not mismatches and not fk_bad
    return {
        "ok": ok,
        "tables": tables,
        "sources": sources,
        "round_trip": {"cells": cells, "mismatches": mismatches[:50], "mismatch_count": len(mismatches)},
        "foreign_key_violations": len(fk_bad),
        "rejects": len(plan.rejects),
    }


def migrate(plan: Plan, db_path: str | Path) -> dict:
    conn = load(plan, db_path)
    try:
        return reconcile(plan, conn)
    finally:
        conn.close()
