"""Score type and key inference against the synthetic corpus's known truth."""

from __future__ import annotations

import tempfile
from collections import Counter
from pathlib import Path

from .analyze import analyze
from .synth import generate


def score_seed(seed: int, work: Path) -> dict:
    res = generate(work / f"seed{seed}", seed)
    an = analyze(res["paths"])
    found = {t.name: t for t in an.tables}
    truth = res["truth"]
    cols = right = 0
    misses = []
    for tname, spec in truth.items():
        t = found.get(tname)
        for cname, want in spec["types"].items():
            cols += 1
            got = None
            if t is not None:
                got = next((c.logical for c in t.columns if c.name == cname), None)
            if got == want:
                right += 1
            else:
                misses.append(f"{tname}.{cname}: want {want}, got {got}")
    pk_right = sum(1 for tname, spec in truth.items() if tname in found and found[tname].pk == spec["pk"])
    got_fks = {(t.name, fk["column"], fk["ref_table"]) for t in an.tables for fk in t.fks}
    tp = len(got_fks & res["fks"])
    return {
        "seed": seed,
        "tables_expected": len(truth),
        "tables_found": len(set(found) & set(truth)),
        "extra_tables": sorted(set(found) - set(truth)),
        "columns": cols,
        "types_right": right,
        "pk_total": len(truth),
        "pk_right": pk_right,
        "fk_true": len(res["fks"]),
        "fk_found": len(got_fks),
        "fk_tp": tp,
        "misses": misses + [f"fk false positive: {f}" for f in sorted(got_fks - res["fks"])] + [f"fk missed: {f}" for f in sorted(res["fks"] - got_fks)],
    }


def evaluate(seeds: list[int], work: Path | None = None) -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(work) if work else Path(tmp)
        per = [score_seed(s, base) for s in seeds]
    tot = Counter()
    for p in per:
        for k in ("tables_expected", "tables_found", "columns", "types_right", "pk_total", "pk_right", "fk_true", "fk_found", "fk_tp"):
            tot[k] += p[k]
    return {
        "seeds": seeds,
        "table_detection": round(tot["tables_found"] / tot["tables_expected"], 3),
        "type_accuracy": round(tot["types_right"] / tot["columns"], 3),
        "pk_accuracy": round(tot["pk_right"] / tot["pk_total"], 3),
        "fk_precision": round(tot["fk_tp"] / tot["fk_found"], 3) if tot["fk_found"] else 0.0,
        "fk_recall": round(tot["fk_tp"] / tot["fk_true"], 3),
        "columns_scored": tot["columns"],
        "per_seed": per,
    }
