"""Find table regions inside a sheet: header row, merged group headers, notes and total rows."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Any

from .reader import Sheet
from .util import col_letter, dedupe, slug

TOTAL_RE = re.compile(r"^(grand\s+|sub-?)?(totals?|sum)\s*:?$", re.I)
MAX_HEADER_SCAN = 6


@dataclass
class Region:
    sheet: str
    source: str
    name: str
    title: str | None
    first_col: int
    header_row: int | None  # 1-based sheet row, None when no header was found
    columns: list[str]
    headers: list[str]
    groups: list[str | None]
    rows: list[list[Any]]
    row_numbers: list[int]  # 1-based sheet row of each data row
    excluded: list[dict] = field(default_factory=list)

    def addr(self, i: int, j: int) -> str:
        return f"{col_letter(self.first_col + j)}{self.row_numbers[i]}"

    @property
    def location(self) -> str:
        last = col_letter(self.first_col + len(self.columns) - 1)
        top = self.header_row or (self.row_numbers[0] if self.row_numbers else 1)
        bottom = self.row_numbers[-1] if self.row_numbers else top
        return f"{self.source}:{self.sheet}!{col_letter(self.first_col)}{top}:{last}{bottom}"


def _runs(idx: list[int]) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    for i in idx:
        if out and i == out[-1][1] + 1:
            out[-1] = (out[-1][0], i)
        else:
            out.append((i, i))
    return out


def _split(g: list[list[Any]], r1: int, c1: int, r2: int, c2: int) -> list[tuple[int, int, int, int]]:
    """Recursively split a rectangle on fully blank rows, then fully blank columns."""
    rows = [r for r in range(r1, r2 + 1) if any(g[r][c] is not None for c in range(c1, c2 + 1))]
    if not rows:
        return []
    cols = [c for c in range(c1, c2 + 1) if any(g[r][c] is not None for r in rows)]
    rbands, cbands = _runs(rows), _runs(cols)
    if len(rbands) > 1:
        return [x for a, b in rbands for x in _split(g, a, cols[0], b, cols[-1])]
    if len(cbands) > 1:
        return [x for a, b in cbands for x in _split(g, rows[0], a, rows[-1], b)]
    return [(rows[0], cols[0], rows[-1], cols[-1])]


def _is_group_row(sheet: Sheet, r: int, c1: int, c2: int) -> bool:
    return any(m[0] <= r <= m[2] and m[3] > m[1] and m[1] <= c2 and m[3] >= c1 for m in sheet.merges)


def _build(sheet: Sheet, rect: tuple[int, int, int, int]) -> Region | dict:
    r1, c1, r2, c2 = rect
    g = sheet.grid
    width = c2 - c1 + 1
    if width < 2 or r2 - r1 < 1:
        text = " ".join(str(v) for r in range(r1, r2 + 1) for v in g[r][c1 : c2 + 1] if v is not None)
        return {"cell": f"{col_letter(c1)}{r1 + 1}", "text": text}
    title, header, groups = None, None, [None] * width
    i = r1
    while i <= min(r2, r1 + MAX_HEADER_SCAN):
        vals = g[i][c1 : c2 + 1]
        filled = [v for v in vals if v is not None]
        if len(filled) < max(2, math.ceil(0.5 * width)):
            if title is None and len(filled) == 1 and isinstance(filled[0], str):
                title = filled[0]
            i += 1
            continue
        all_text = all(isinstance(v, str) for v in filled)
        if all_text and i < r2 and len(set(filled)) < len(filled) and _is_group_row(sheet, i, c1, c2):
            groups = list(vals)
            i += 1
            continue
        if all_text:
            header = i
        break
    if header is not None:
        raw = [g[header][c] for c in range(c1, c2 + 1)]
        headers = [str(v) if v is not None else f"column {k + 1}" for k, v in enumerate(raw)]
        start = header + 1
    else:
        headers = [f"column {k + 1}" for k in range(width)]
        start = i
    names = [slug(h) for h in headers]
    if len(set(names)) < len(names):
        names = [f"{slug(gr)}_{n}" if gr and names.count(n) > 1 else n for n, gr in zip(names, groups, strict=True)]
    names = dedupe(names)
    grp = [str(gr) if gr is not None and str(gr) != h else None for gr, h in zip(groups, headers, strict=True)]

    rows, nums, excluded = [], [], []
    for r in range(start, r2 + 1):
        vals = list(g[r][c1 : c2 + 1])
        filled = [v for v in vals if v is not None]
        if not filled:
            continue
        first = filled[0]
        if isinstance(first, str) and TOTAL_RE.match(first):
            excluded.append({"row": r + 1, "reason": "total row", "text": first})
            continue
        rows.append(vals)
        nums.append(r + 1)
    # Trailing note rows: a single long text cell.
    while rows:
        filled = [v for v in rows[-1] if v is not None]
        long_enough = len(filled[0]) > (12 if width >= 3 else 30) if filled and isinstance(filled[0], str) else False
        if len(filled) == 1 and long_enough:
            excluded.append({"row": nums[-1], "reason": "note row", "text": filled[0]})
            rows.pop()
            nums.pop()
        else:
            break
    excluded.sort(key=lambda e: e["row"])
    return Region(
        sheet=sheet.name,
        source=sheet.source,
        name="",
        title=title,
        first_col=c1,
        header_row=header + 1 if header is not None else None,
        columns=names,
        headers=headers,
        groups=grp,
        rows=rows,
        row_numbers=nums,
        excluded=excluded,
    )


def find_regions(sheet: Sheet) -> tuple[list[Region], list[dict]]:
    """Return (regions, notes). Notes are small text blocks that are not tables."""
    if not sheet.grid:
        return [], []
    regions: list[Region] = []
    notes: list[dict] = []
    for rect in _split(sheet.grid, 0, 0, sheet.nrows - 1, sheet.ncols - 1):
        built = _build(sheet, rect)
        if isinstance(built, Region):
            if built.rows:
                regions.append(built)
        else:
            notes.append({"sheet": sheet.name, **built})
    for k, reg in enumerate(regions, 1):
        if reg.title:
            reg.name = slug(reg.title, "table")
        elif len(regions) == 1:
            reg.name = slug(sheet.name, "table")
        else:
            reg.name = f"{slug(sheet.name, 'table')}_{k}"
    return regions, notes
