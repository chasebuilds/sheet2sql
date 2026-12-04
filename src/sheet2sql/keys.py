"""Primary key, composite key and foreign key inference."""

from __future__ import annotations

from dataclasses import dataclass, field
from itertools import combinations
from typing import Any

from .infer import ColumnProfile
from .regions import Region
from .util import is_idlike, singular

KEY_TYPES = {"int", "text", "email", "phone"}
COMPOSITE_TYPES = {"int", "text", "date", "enum"}


@dataclass
class Table:
    name: str
    region: Region
    columns: list[ColumnProfile]
    pk: list[str] = field(default_factory=list)
    pk_confidence: float = 0.0
    pk_reason: str = ""
    candidates: list[dict] = field(default_factory=list)
    fks: list[dict] = field(default_factory=list)

    @property
    def nrows(self) -> int:
        return len(self.region.rows)

    def col(self, name: str) -> ColumnProfile:
        for c in self.columns:
            if c.name == name:
                return c
        raise KeyError(name)

    def index(self, name: str) -> int:
        return [c.name for c in self.columns].index(name)

    def addr(self, row: int, col: str) -> str:
        return self.region.addr(row, self.index(col))


def _clean_key(c: ColumnProfile, n: int) -> bool:
    return c.nulls == 0 and not c.violations and len(c.values) == n


def candidate_keys(t: Table) -> list[dict]:
    n = t.nrows
    if n < 2:
        return []
    size = min(1.0, 0.6 + n / 50)  # uniqueness in a handful of rows is weak evidence
    out = []
    for pos, c in enumerate(t.columns):
        if c.logical not in KEY_TYPES or not _clean_key(c, n) or c.distinct != n:
            continue
        idl = is_idlike(c.name)
        score = 0.5 + 0.3 * idl + 0.1 * (pos == 0) + 0.1 * (c.logical == "int" or (c.logical == "text" and c.max_len <= 12))
        why = ["unique", "no nulls"] + (["id-like name"] if idl else []) + (["first column"] if pos == 0 else [])
        out.append({"columns": [c.name], "confidence": round(min(1.0, score) * size, 3), "reason": ", ".join(why), "pos": pos})
    if not any(k["confidence"] >= 0.6 for k in out):
        pool = [(p, c) for p, c in enumerate(t.columns[:12]) if c.logical in COMPOSITE_TYPES and _clean_key(c, n)]
        for (pa, a), (pb, b) in combinations(pool, 2):
            if len(set(zip(a.values, b.values, strict=True))) != n:
                continue
            idl = is_idlike(a.name) + is_idlike(b.name)
            score = 0.45 + 0.2 * idl
            why = f"pair is unique, {idl} of 2 id-like names"
            out.append({"columns": [a.name, b.name], "confidence": round(min(1.0, score) * size, 3), "reason": why, "pos": pa + pb})
    out.sort(key=lambda k: (-k["confidence"], len(k["columns"]), k["pos"]))
    for k in out:
        k.pop("pos")
    return out


def choose_pk(t: Table) -> None:
    t.candidates = candidate_keys(t)
    if t.candidates:
        best = t.candidates[0]
        t.pk, t.pk_confidence, t.pk_reason = best["columns"], best["confidence"], best["reason"]
    else:
        t.pk, t.pk_confidence, t.pk_reason = [], 0.0, "no unique non-null column or pair; a surrogate key will be added"


def _norm(v: Any) -> Any:
    return v.strip().casefold() if isinstance(v, str) else v


def _name_match(col: str, ref: Table, ref_col: str) -> bool:
    stem = singular(ref.name)
    return col == ref_col or col == f"{stem}_{ref_col}" or (col.startswith(stem) and is_idlike(col)) or (ref_col.endswith(col) and is_idlike(col))


def find_fks(tables: list[Table]) -> None:
    for t in tables:
        t.fks = []
        for c in t.columns:
            if t.pk == [c.name] or c.logical not in KEY_TYPES:
                continue
            present = [(i, _norm(v)) for i, v in enumerate(c.values) if v is not None]
            if len(present) < 2:
                continue
            best = None
            for r in tables:
                if r is t or len(r.pk) != 1:
                    continue
                rc = r.col(r.pk[0])
                if rc.logical != c.logical:
                    continue
                keyset = {_norm(v) for v in rc.values}
                hits = sum(v in keyset for _, v in present)
                inc = hits / len(present)
                named = _name_match(c.name, r, rc.name)
                distinct = len({v for _, v in present})
                if inc < 0.8 or not (named or (distinct >= 10 and c.logical == "text")):
                    continue
                conf = round(inc * (0.95 if named else 0.65), 3)
                if best is None or conf > best["confidence"]:
                    orphans = [(i, c.values[i]) for i, v in present if v not in keyset]
                    best = {
                        "column": c.name,
                        "ref_table": r.name,
                        "ref_column": rc.name,
                        "confidence": conf,
                        "inclusion": round(inc, 3),
                        "reason": ("name match, " if named else "") + f"{hits}/{len(present)} values found in {r.name}.{rc.name}",
                        "orphans": orphans,
                    }
            if best and best["confidence"] >= 0.5:
                t.fks.append(best)
