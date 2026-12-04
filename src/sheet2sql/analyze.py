"""Stage 1: read files, find tables, infer types and keys, check quality."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from .infer import infer_column
from .keys import Table, choose_pk, find_fks
from .quality import check_table
from .reader import read_path
from .regions import find_regions
from .util import is_idlike


@dataclass
class Analysis:
    sources: list[str]
    tables: list[Table]
    notes: list[dict] = field(default_factory=list)
    issues: list[dict] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def table(self, name: str) -> Table:
        for t in self.tables:
            if t.name == name:
                return t
        raise KeyError(name)

    def to_dict(self) -> dict:
        return {
            "sources": self.sources,
            "warnings": self.warnings,
            "notes": self.notes,
            "tables": [
                {
                    "name": t.name,
                    "location": t.region.location,
                    "title": t.region.title,
                    "rows": t.nrows,
                    "excluded_rows": t.region.excluded,
                    "columns": [{**c.to_dict(), "group": c.group} for c in t.columns],
                    "primary_key": {"columns": t.pk, "confidence": t.pk_confidence, "reason": t.pk_reason},
                    "candidate_keys": t.candidates,
                    "foreign_keys": [{k: v for k, v in fk.items() if k != "orphans"} | {"orphans": len(fk["orphans"])} for fk in t.fks],
                }
                for t in self.tables
            ],
            "issues": self.issues,
        }


def _demote_attribute_enums(t: Table) -> None:
    """A low-cardinality text column that maps 1:1 onto an id column is an entity attribute, not a category."""
    ids = [c for c in t.columns if is_idlike(c.name) and c.logical in ("text", "int")]
    for c in t.columns:
        if c.logical != "enum":
            continue
        for idc in ids:
            pairs = {(a, b) for a, b in zip(idc.values, c.values, strict=True) if a is not None and b is not None}
            if pairs and len(pairs) == len({a for a, _ in pairs}) == len({b for _, b in pairs}):
                c.logical = "text"
                c.note = f"one value per {idc.name}: kept as text, not a category"
                break


def analyze(paths: list[str | Path]) -> Analysis:
    tables: list[Table] = []
    notes: list[dict] = []
    warnings: list[str] = []
    used: set[str] = set()
    for p in paths:
        for sheet in read_path(p):
            if sheet.read_only:
                warnings.append(f"{sheet.source}: large file read in read-only mode, merged cells were not expanded")
            regions, sheet_notes = find_regions(sheet)
            notes.extend({"source": sheet.source, **n} for n in sheet_notes)
            for reg in regions:
                name, k = reg.name, 2
                while name in used:
                    name, k = f"{reg.name}_{k}", k + 1
                reg.name = name
                used.add(name)
                cols = []
                for j, cname in enumerate(reg.columns):
                    prof = infer_column(cname, [r[j] for r in reg.rows], reg.headers[j])
                    prof.group = reg.groups[j]
                    cols.append(prof)
                t = Table(name=name, region=reg, columns=cols)
                _demote_attribute_enums(t)
                choose_pk(t)
                tables.append(t)
    find_fks(tables)
    issues = [i for t in tables for i in check_table(t)]
    return Analysis(sources=[Path(p).name for p in paths], tables=tables, notes=notes, issues=issues, warnings=warnings)
