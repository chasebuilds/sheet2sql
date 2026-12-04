"""Read .xlsx and .csv files into plain cell grids."""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# Above this size, openpyxl read-only mode is used (lower memory, but no merged-cell info).
READ_ONLY_BYTES = 5 * 1024 * 1024


@dataclass
class Sheet:
    name: str
    source: str
    grid: list[list[Any]]
    merges: list[tuple[int, int, int, int]] = field(default_factory=list)  # 0-based r1, c1, r2, c2
    read_only: bool = False

    @property
    def nrows(self) -> int:
        return len(self.grid)

    @property
    def ncols(self) -> int:
        return len(self.grid[0]) if self.grid else 0


def _clean(v: Any) -> Any:
    if isinstance(v, str):
        v = v.strip()
        return v or None
    return v


def _pad(rows: list[list[Any]]) -> list[list[Any]]:
    width = max((len(r) for r in rows), default=0)
    return [r + [None] * (width - len(r)) for r in rows]


def read_csv(path: Path) -> Sheet:
    text = path.read_text(encoding="utf-8-sig")
    try:
        dialect: Any = csv.Sniffer().sniff(text[:4096], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    rows = [[_clean(c) for c in r] for r in csv.reader(io.StringIO(text), dialect)]
    return Sheet(name=path.stem, source=path.name, grid=_pad(rows))


def read_xlsx(path: Path) -> list[Sheet]:
    import openpyxl

    read_only = path.stat().st_size > READ_ONLY_BYTES
    wb = openpyxl.load_workbook(path, read_only=read_only, data_only=True)
    sheets = []
    try:
        for ws in wb.worksheets:
            grid = _pad([[_clean(v) for v in row] for row in ws.iter_rows(values_only=True)])
            merges = []
            if not read_only:
                for m in ws.merged_cells.ranges:
                    r1, c1, r2, c2 = m.min_row - 1, m.min_col - 1, m.max_row - 1, m.max_col - 1
                    merges.append((r1, c1, r2, c2))
                    # Merged cells hold their value only in the top-left cell: copy it across the range.
                    if r1 < len(grid) and c1 < len(grid[r1]):
                        val = grid[r1][c1]
                        for r in range(r1, min(r2 + 1, len(grid))):
                            for c in range(c1, min(c2 + 1, len(grid[r]))):
                                grid[r][c] = val
            sheets.append(Sheet(ws.title, path.name, grid, merges, read_only))
    finally:
        wb.close()
    return sheets


def read_path(path: str | Path) -> list[Sheet]:
    p = Path(path)
    suffix = p.suffix.lower()
    if suffix == ".csv":
        return [read_csv(p)]
    if suffix in (".xlsx", ".xlsm"):
        return read_xlsx(p)
    raise ValueError(f"unsupported file type: {p.name} (expected .xlsx or .csv)")
