"""Stage 2: turn analyzed tables into a normalized target schema, explaining every change."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any

from .analyze import Analysis
from .util import is_idlike, plural, singular

GROUP_RE = re.compile(r"^(.+?)_?(\d+)$")


@dataclass
class Col:
    name: str
    logical: str
    precision: int | None = None
    scale: int | None = None
    max_len: int = 0
    max_abs: int = 0
    nullable: bool = True


@dataclass
class Dataset:
    name: str
    cols: list[Col]
    rows: list[dict[str, Any]]
    pk: list[str]
    fks: list[dict] = field(default_factory=list)
    source: str | None = None
    surrogate: bool = False

    def col(self, name: str) -> Col:
        for c in self.cols:
            if c.name == name:
                return c
        raise KeyError(name)

    @property
    def names(self) -> list[str]:
        return [c.name for c in self.cols]

    def fk_cols(self) -> set[str]:
        return {c for fk in self.fks for c in fk["columns"]}


@dataclass
class Change:
    kind: str
    table: str
    columns: list[str]
    target: str
    explanation: str
    applied: bool = True
    detail: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {k: v for k, v in self.__dict__.items()}


@dataclass
class Plan:
    analysis: Analysis
    datasets: list[Dataset]
    changes: list[Change]
    rejects: list[dict]
    snapshot: dict[str, list[dict]] = field(default_factory=dict)  # base rows before normalization

    def dataset(self, name: str) -> Dataset:
        for d in self.datasets:
            if d.name == name:
                return d
        raise KeyError(name)

    def to_dict(self) -> dict:
        return {
            "tables": [
                {
                    "name": d.name,
                    "source": d.source,
                    "rows": len(d.rows),
                    "primary_key": d.pk,
                    "columns": [c.__dict__ for c in d.cols],
                    "foreign_keys": d.fks,
                }
                for d in self.datasets
            ],
            "changes": [c.to_dict() for c in self.changes],
            "rejects": self.rejects,
        }


def _fold(v: Any) -> Any:
    return " ".join(v.casefold().split()) if isinstance(v, str) else v


def _fd(rows: list[dict], x: str, y: str) -> dict | None:
    """Return the X -> Y mapping if X functionally determines Y without losing data, else None."""
    mapping: dict[Any, Any] = {}
    for r in rows:
        xv, yv = r[x], r[y]
        if xv is None:
            if yv is not None:
                return None
            continue
        if xv in mapping and mapping[xv] != yv:
            return None
        mapping[xv] = yv
    return mapping if any(v is not None for v in mapping.values()) else None


def _base_datasets(an: Analysis, changes: list[Change], rejects: list[dict]) -> list[Dataset]:
    out = []
    for t in an.tables:
        cols = [Col(c.name, c.logical, c.precision, c.scale, c.max_len, c.max_abs, nullable=any(v is None for v in c.values)) for c in t.columns]
        rows = [{c.name: c.values[i] for c in t.columns} for i in range(t.nrows)]
        for c in t.columns:
            for i, raw in c.violations:
                rejects.append(
                    {"table": t.name, "column": c.name, "cell": t.addr(i, c.name), "value": str(raw), "reason": f"not a valid {c.logical}, loaded as NULL"}
                )
        pk = list(t.pk)
        ds = Dataset(t.name, cols, rows, pk, source=t.name)
        if not pk:
            ds.cols.insert(0, Col("row_id", "int", nullable=False, max_abs=len(rows)))
            for i, r in enumerate(rows, 1):
                r["row_id"] = i
            ds.pk, ds.surrogate = ["row_id"], True
            changes.append(
                Change(
                    "surrogate_key",
                    t.name,
                    ["row_id"],
                    t.name,
                    f"No column or pair of columns in {t.name} is unique and complete, so a row_id surrogate key numbers the rows in sheet order.",
                )
            )
        for col in pk:
            ds.col(col).nullable = False
        for fk in t.fks:
            ds.fks.append({"columns": [fk["column"]], "ref_table": fk["ref_table"], "ref_columns": [fk["ref_column"]], "confidence": fk["confidence"]})
            for i, v in fk["orphans"]:
                rows[i][fk["column"]] = None
                rejects.append(
                    {
                        "table": t.name,
                        "column": fk["column"],
                        "cell": t.addr(i, fk["column"]),
                        "value": str(v),
                        "reason": f"orphan: not in {fk['ref_table']}.{fk['ref_column']}, loaded as NULL",
                    }
                )
            ds.col(fk["column"]).nullable = ds.col(fk["column"]).nullable or bool(fk["orphans"])
        out.append(ds)
    return out


def _repeating_groups(ds: Dataset, all_names: set[str], changes: list[Change]) -> list[Dataset]:
    if len(ds.pk) != 1:
        return []
    groups: dict[str, list[tuple[int, Col]]] = defaultdict(list)
    skip = set(ds.pk) | ds.fk_cols()
    for c in ds.cols:
        m = GROUP_RE.match(c.name)
        if m and c.name not in skip:
            groups[m.group(1).rstrip("_")].append((int(m.group(2)), c))
    new = []
    for stem, members in groups.items():
        if len(members) < 2 or len({c.logical for _, c in members}) != 1:
            continue
        pkc = ds.col(ds.pk[0])
        child = f"{singular(ds.name)}_{plural(stem)}"
        while child in all_names:
            child += "_x"
        all_names.add(child)
        proto = members[0][1]
        rows = [
            {pkc.name: r[pkc.name], "seq": seq, stem: r[c.name]} for r in ds.rows for seq, c in sorted(members, key=lambda m: m[0]) if r[c.name] is not None
        ]
        cols = [
            Col(pkc.name, pkc.logical, pkc.precision, pkc.scale, pkc.max_len, pkc.max_abs, False),
            Col("seq", "int", nullable=False, max_abs=max(s for s, _ in members)),
            Col(stem, proto.logical, proto.precision, proto.scale, max(c.max_len for _, c in members), nullable=False),
        ]
        names = [c.name for _, c in members]
        new.append(Dataset(child, cols, rows, [pkc.name, "seq"], [{"columns": [pkc.name], "ref_table": ds.name, "ref_columns": [pkc.name], "confidence": 1.0}]))
        ds.cols = [c for c in ds.cols if c.name not in names]
        for r in ds.rows:
            for nme in names:
                r.pop(nme)
        changes.append(
            Change(
                "repeating_group",
                ds.name,
                names,
                child,
                f"Columns {', '.join(names)} repeat one attribute ({stem}). They move to {child} with one row per filled value "
                f"({len(rows)} rows), so a fourth {stem} needs a new row, not a new column (first normal form).",
                detail={"pk": pkc.name, "stem": stem, "members": {c.name: s for s, c in members}},
            )
        )
    return new


def _redundant(ds: Dataset, by_name: dict[str, Dataset], changes: list[Change]) -> None:
    for fk in ds.fks:
        if len(fk["columns"]) != 1 or fk["ref_table"] not in by_name:
            continue
        x = fk["columns"][0]
        ref = by_name[fk["ref_table"]]
        refpk = fk["ref_columns"][0]
        ref_rows = {r[refpk]: r for r in ref.rows}
        drop: dict[str, str] = {}
        for y in [c.name for c in ds.cols if c.name not in set(ds.pk) | ds.fk_cols()]:
            mapping = _fd(ds.rows, x, y)
            if mapping is None:
                continue
            for z in ref.names:
                if z == refpk or z in drop.values():
                    continue
                if all(xv in ref_rows and _fold(ref_rows[xv].get(z)) == _fold(yv) for xv, yv in mapping.items()):
                    drop[y] = z
                    break
        if drop:
            ds.cols = [c for c in ds.cols if c.name not in drop]
            for r in ds.rows:
                for y in drop:
                    r.pop(y)
            pairs = ", ".join(f"{y} = {ref.name}.{z}" for y, z in drop.items())
            changes.append(
                Change(
                    "redundant_column",
                    ds.name,
                    list(drop),
                    ref.name,
                    f"{pairs} for every row (matched through {x}). The copy is dropped; join on {x} to get it back. "
                    "Keeping both lets them drift apart (update anomaly).",
                    detail={"fk": x, "ref_pk": refpk, "mapping": drop},
                )
            )


def _extract_entities(ds: Dataset, all_names: set[str], changes: list[Change]) -> list[Dataset]:
    new = []
    n = len(ds.rows)
    while n >= 6:
        best = None
        for xc in ds.cols:
            x = xc.name
            if x in ds.pk or x in ds.fk_cols() or not is_idlike(x) or xc.logical not in ("text", "int"):
                continue
            counts = Counter(r[x] for r in ds.rows if r[x] is not None)
            if not counts or len(counts) > 0.8 * n or sum(c >= 2 for c in counts.values()) < 0.5 * len(counts):
                continue
            deps = []
            for yc in ds.cols:
                y = yc.name
                if y == x or y in ds.pk or y in ds.fk_cols():
                    continue
                if len({r[y] for r in ds.rows}) < 2:  # a constant column depends on everything; skip it
                    continue
                if _fd(ds.rows, x, y) is not None:
                    deps.append(y)
            if deps and (best is None or len(deps) > len(best[1])):
                best = (x, deps)
        if best is None:
            break
        x, deps = best
        stem = next((d[: -len("_name")] for d in deps if d.endswith("_name")), re.sub(r"_(id|code|no|num|key)$", "", x))
        target = plural(stem)
        while target in all_names:
            target += "_x"
        all_names.add(target)
        rows_by: dict[Any, dict] = {}
        for r in ds.rows:
            if r[x] is not None and r[x] not in rows_by:
                rows_by[r[x]] = {x: r[x], **{d: r[d] for d in deps}}
        xcol = ds.col(x)
        cols = [Col(x, xcol.logical, xcol.precision, xcol.scale, xcol.max_len, xcol.max_abs, False)] + [ds.col(d) for d in deps]
        new.append(Dataset(target, cols, list(rows_by.values()), [x]))
        ds.cols = [c for c in ds.cols if c.name not in deps]
        for r in ds.rows:
            for d in deps:
                r.pop(d)
        ds.fks.append({"columns": [x], "ref_table": target, "ref_columns": [x], "confidence": 1.0})
        numeric = [d for d in deps if ds_logical(cols, d) in ("decimal", "currency", "int", "percent")]
        caveat = (
            f" Note: {', '.join(numeric)} never changed for a given {x} in this data; if it can change over time "
            f"(a price on a past order), keep it on {ds.name} instead."
            if numeric
            else ""
        )
        changes.append(
            Change(
                "extract_entity",
                ds.name,
                deps,
                target,
                f"{x} determines {', '.join(deps)} in all {n} rows ({len(rows_by)} distinct {x} values repeated across rows). "
                f"These columns describe the {stem}, not the {singular(ds.name)}, so they move to a new {target} table keyed by {x} "
                f"(third normal form: no non-key column depends on another non-key column).{caveat}",
                detail={"key": x, "deps": deps},
            )
        )
    return new


def ds_logical(cols: list[Col], name: str) -> str:
    return next(c.logical for c in cols if c.name == name)


def _lookups(ds: Dataset, all_names: set[str], enum_names: Counter, changes: list[Change]) -> list[Dataset]:
    new = []
    for i, c in enumerate(list(ds.cols)):
        if c.logical != "enum":
            continue
        counts = Counter(r[c.name] for r in ds.rows if r[c.name] is not None)
        groups: dict[Any, list[str]] = defaultdict(list)
        for v in counts:
            groups[_fold(v)].append(v)
        canon = {}
        for variants in groups.values():
            top = max(variants, key=lambda v: (counts[v], -variants.index(v)))
            for v in variants:
                canon[v] = top
        values = sorted(set(canon.values()), key=str)
        ids = {v: k for k, v in enumerate(values, 1)}
        target = plural(c.name) if enum_names[c.name] == 1 else f"{singular(ds.name)}_{plural(c.name)}"
        while target in all_names:
            target += "_x"
        all_names.add(target)
        id_col = f"{c.name}_id"
        new.append(
            Dataset(
                target,
                [Col("id", "int", nullable=False, max_abs=len(values)), Col("name", "text", max_len=max(len(str(v)) for v in values), nullable=False)],
                [{"id": ids[v], "name": v} for v in values],
                ["id"],
                surrogate=True,
            )
        )
        ds.cols[i] = Col(id_col, "int", nullable=c.nullable, max_abs=len(values))
        for r in ds.rows:
            v = r.pop(c.name)
            r[id_col] = ids[canon[v]] if v is not None else None
        ds.fks.append({"columns": [id_col], "ref_table": target, "ref_columns": ["id"], "confidence": 1.0})
        merged = {v: t for v, t in canon.items() if v != t}
        merged_txt = (" Spelling variants merged: " + ", ".join(f"'{v}' -> '{t}'" for v, t in merged.items()) + ".") if merged else ""
        changes.append(
            Change(
                "lookup_table",
                ds.name,
                [c.name],
                target,
                f"{c.name} holds {len(values)} distinct values repeated across {sum(counts.values())} rows. They move to "
                f"{target}(id, name) and {ds.name}.{c.name} becomes {id_col}, so a renamed category is one update and a misspelt one "
                f"cannot be inserted.{merged_txt}",
                detail={"column": c.name, "id_column": id_col, "variants": merged},
            )
        )
    return new


def _toposort(datasets: list[Dataset]) -> list[Dataset]:
    by = {d.name: d for d in datasets}
    out: list[Dataset] = []
    seen: set[str] = set()

    def visit(d: Dataset, stack: set[str]) -> None:
        if d.name in seen or d.name in stack:
            return
        stack.add(d.name)
        for fk in d.fks:
            if fk["ref_table"] in by:
                visit(by[fk["ref_table"]], stack)
        seen.add(d.name)
        out.append(d)

    for d in datasets:
        visit(d, set())
    return out


def build_plan(an: Analysis) -> Plan:
    changes: list[Change] = []
    rejects: list[dict] = []
    datasets = _base_datasets(an, changes, rejects)
    snapshot = {d.name: [dict(r) for r in d.rows] for d in datasets}
    all_names = {d.name for d in datasets}
    extra: list[Dataset] = []
    for ds in datasets:
        extra += _repeating_groups(ds, all_names, changes)
    by_name = {d.name: d for d in datasets + extra}
    for ds in datasets:
        _redundant(ds, by_name, changes)
    for ds in list(datasets):
        extra += _extract_entities(ds, all_names, changes)
    everything = datasets + extra
    enum_names = Counter(c.name for d in everything for c in d.cols if c.logical == "enum")
    lookups: list[Dataset] = []
    for ds in everything:
        lookups += _lookups(ds, all_names, enum_names, changes)
    return Plan(an, _toposort(everything + lookups), changes, rejects, snapshot)
