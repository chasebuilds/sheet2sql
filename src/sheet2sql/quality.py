"""Data-quality checks: nulls, type violations, duplicates, orphans, outliers, near-duplicate categories."""

from __future__ import annotations

from collections import Counter
from decimal import Decimal
from statistics import median

from .keys import Table
from .util import is_idlike, osa_distance

NUMERIC = {"int", "decimal", "currency", "percent"}


def _issue(kind: str, table: str, severity: str, detail: str, column: str = "", cell: str = "", value: object = "") -> dict:
    return {
        "kind": kind,
        "table": table,
        "column": column,
        "cell": cell,
        "value": "" if value is None else str(value),
        "severity": severity,
        "detail": detail,
    }


def check_table(t: Table) -> list[dict]:
    out: list[dict] = []
    reg = t.region
    for e in reg.excluded:
        out.append(_issue("excluded_row", t.name, "info", f"{e['reason']} left out of the table", cell=f"row {e['row']}", value=e["text"]))
    for c in t.columns:
        if c.nulls:
            sev = "warn" if c.nulls / max(1, c.n) > 0.2 else "info"
            extra = f", {c.null_tokens} written as a null token like N/A" if c.null_tokens else ""
            out.append(_issue("nulls", t.name, sev, f"{c.nulls} of {c.n} empty{extra}", column=c.name))
        for i, raw in c.violations:
            out.append(_issue("type_violation", t.name, "error", f"not a valid {c.logical}", column=c.name, cell=t.addr(i, c.name), value=raw))
        if c.logical in NUMERIC and not is_idlike(c.name):
            out.extend(_outliers(t, c.name))
        if c.logical == "enum":
            out.extend(_near_dupes(t, c.name))

    # Exact duplicate rows, and rows identical apart from the key.
    rows = [tuple(c.values[i] for c in t.columns) for i in range(t.nrows)]
    row_counts = Counter(rows)
    for row, count in row_counts.items():
        if count > 1:
            first = rows.index(row)
            out.append(_issue("duplicate_row", t.name, "error", f"row repeated {count} times", cell=f"row {reg.row_numbers[first]}"))
    if len(t.pk) == 1:
        keyi = t.index(t.pk[0])
        rest = [tuple(v for j, v in enumerate(r) if j != keyi) for r in rows]
        seen: dict[tuple, int] = {}
        for i, r in enumerate(rest):
            if all(v is None for v in r) or row_counts[rows[i]] > 1:
                continue
            if r in seen:
                j = seen[r]
                out.append(
                    _issue(
                        "duplicate_entity",
                        t.name,
                        "warn",
                        f"same values as row {reg.row_numbers[j]} under a different {t.pk[0]}",
                        column=t.pk[0],
                        cell=t.addr(i, t.pk[0]),
                        value=t.col(t.pk[0]).values[i],
                    )
                )
            else:
                seen[r] = i
    for fk in t.fks:
        for i, v in fk["orphans"]:
            out.append(
                _issue(
                    "orphan_fk",
                    t.name,
                    "error",
                    f"no matching {fk['ref_table']}.{fk['ref_column']}",
                    column=fk["column"],
                    cell=t.addr(i, fk["column"]),
                    value=v,
                )
            )
    return out


def _outliers(t: Table, name: str) -> list[dict]:
    c = t.col(name)
    vals = [(i, Decimal(v)) for i, v in enumerate(c.values) if v is not None]
    counts = Counter(v for _, v in vals)
    # Few distinct levels (a price list, a rating scale) are not a distribution to find outliers in.
    if len(vals) < 10 or len(counts) < 10:
        return []
    med = median(v for _, v in vals)
    mad = median(abs(v - med) for _, v in vals)
    if mad == 0:
        return []
    out = []
    for i, v in vals:
        z = Decimal("0.6745") * (v - med) / mad
        if abs(z) > Decimal("3.5") and counts[v] <= max(1, len(vals) // 100):
            out.append(
                _issue("outlier", t.name, "warn", f"modified z-score {float(z):.1f} (median {med})", column=name, cell=t.addr(i, name), value=c.values[i])
            )
    return out


def _near_dupes(t: Table, name: str) -> list[dict]:
    c = t.col(name)
    counts = Counter(v for v in c.values if v is not None)
    by_fold: dict[str, list[str]] = {}
    for v in counts:
        by_fold.setdefault(" ".join(str(v).casefold().split()), []).append(v)
    out = []
    for variants in by_fold.values():
        if len(variants) > 1:
            out.append(_issue("category_variants", t.name, "warn", "same category written differently: " + ", ".join(sorted(variants)), column=name))
    folds = sorted(by_fold, key=lambda f: -sum(counts[v] for v in by_fold[f]))
    for a_i, a in enumerate(folds):
        for b in folds[a_i + 1 :]:
            if min(len(a), len(b)) >= 4 and osa_distance(a, b) == 1:
                rare = by_fold[b][0]
                out.append(_issue("possible_typo", t.name, "warn", f"'{rare}' looks like a typo of '{by_fold[a][0]}'", column=name, value=rare))
    return out
