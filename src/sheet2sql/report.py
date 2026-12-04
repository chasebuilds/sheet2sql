"""HTML data-quality and schema report (frosted-glass style) and the migration.md summary."""

from __future__ import annotations

from collections import Counter
from html import escape

from .analyze import Analysis
from .normalize import Plan

CSS = """
:root{--wall:#cdb9a3;--wall-2:#e9ddcf;--wood:#6b4a33;--wood-2:#8a6447;--floor:#b89a80;--glow:#fff6e6;--leaf:#6f7f52;
--ink:#2a2019;--ink-2:rgba(42,32,25,.62);--ink-3:rgba(42,32,25,.38);--glass:rgba(255,250,244,.20);--glass-edge:rgba(255,255,255,.55);
--card:rgba(255,252,248,.52);--card-hi:rgba(255,255,255,.78);--shadow:rgba(70,40,20,.22);--me:#e2583a;--good:#1f9a72;
--good-bg:rgba(31,154,114,.14);--bad:#c8452c;--bad-bg:rgba(226,88,58,.14);--warn:#a8670f;--warn-bg:rgba(200,130,20,.15);
--solid:#2a2019;--solid-fg:#fbf5ee;--f-ui:"Onest","Segoe UI",system-ui,sans-serif;--f-num:"Geist Mono",ui-monospace,"Cascadia Mono",monospace;
--r-lg:28px;--r-md:18px;--r-pill:999px}
@media (prefers-color-scheme:dark){:root:not([data-theme="light"]){--wall:#2a1f19;--wall-2:#3b2c22;--wood:#1d140e;--wood-2:#33241a;
--floor:#241a14;--glow:#ffb867;--leaf:#2f3a24;--ink:#f6ece2;--ink-2:rgba(246,236,226,.66);--ink-3:rgba(246,236,226,.38);
--glass:rgba(34,24,18,.32);--glass-edge:rgba(255,255,255,.14);--card:rgba(48,36,28,.55);--card-hi:rgba(70,54,42,.75);
--shadow:rgba(0,0,0,.45);--me:#ff7a55;--good:#4fd1a1;--good-bg:rgba(79,209,161,.14);--bad:#ff8a6a;--bad-bg:rgba(255,122,85,.16);
--warn:#f0b45a;--warn-bg:rgba(240,180,90,.15);--solid:#f6ece2;--solid-fg:#2a2019;color-scheme:dark}}
*{box-sizing:border-box}html,body{min-height:100%;margin:0}
body{background:var(--wall);color:var(--ink);font-family:var(--f-ui);font-size:14px;line-height:1.5;-webkit-font-smoothing:antialiased}
.num,code{font-family:var(--f-num);font-variant-numeric:tabular-nums}
code{font-size:12px;background:var(--card);padding:1px 6px;border-radius:6px}
.room{position:fixed;inset:0;z-index:0;overflow:hidden;background:radial-gradient(60% 50% at 78% 18%,var(--glow),transparent 70%),
linear-gradient(180deg,var(--wall-2) 0%,var(--wall) 62%,var(--floor) 62.2%,var(--floor) 100%)}
.room i{position:absolute;display:block}
.room .panel{left:0;top:0;width:13%;height:70%;background:repeating-linear-gradient(90deg,var(--wood) 0 18px,var(--wood-2) 18px 22px)}
.room .shelf{right:6%;top:8%;width:30%;height:46%;border-radius:6px;background:linear-gradient(180deg,var(--wood-2),var(--wood))}
.room .lamp{left:26%;top:18%;width:160px;height:160px;border-radius:50%;background:radial-gradient(circle,var(--glow) 0%,transparent 65%)}
.room .plant{right:2%;bottom:14%;width:120px;height:240px;border-radius:60px 60px 20px 20px;background:radial-gradient(ellipse at 50% 30%,var(--leaf),transparent 70%)}
.glass{background:var(--glass);-webkit-backdrop-filter:blur(26px) saturate(150%);backdrop-filter:blur(26px) saturate(150%);
border:1px solid var(--glass-edge);box-shadow:inset 0 1px 0 var(--glass-edge),0 24px 60px -20px var(--shadow)}
.card{background:var(--card);border:1px solid var(--glass-edge);border-radius:var(--r-md);box-shadow:inset 0 1px 0 var(--glass-edge)}
.app{position:relative;z-index:1;max-width:1180px;margin:0 auto;display:flex;flex-direction:column;gap:14px;padding:18px 16px 60px}
.bar{display:flex;align-items:center;gap:8px;padding:7px 8px;border-radius:var(--r-pill);position:sticky;top:10px;z-index:4;overflow-x:auto}
.bar b{padding:7px 14px;white-space:nowrap}
.bar a{font-size:13px;color:var(--ink-2);text-decoration:none;padding:8px 14px;border-radius:var(--r-pill);white-space:nowrap}
.bar a:hover{background:var(--card-hi);color:var(--ink)}
.stage{border-radius:var(--r-lg);padding:clamp(18px,3vw,30px);display:flex;flex-direction:column;gap:16px}
h1{margin:0;font-size:clamp(24px,3.4vw,32px);font-weight:600;letter-spacing:-.025em}
h2{margin:0 0 10px;font-size:17px;font-weight:600}h3{margin:0 0 8px;font-size:15px;font-weight:600}
.sub{margin:4px 0 0;color:var(--ink-2);max-width:72ch}
.tiles{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px}
.tile{padding:16px 18px;display:flex;flex-direction:column;gap:4px}
.tile .lbl{font-size:12px;color:var(--ink-2)}.tile .big{font-size:28px;font-weight:500}
.panel-card{padding:18px 20px;min-width:0}
.pill{display:inline-flex;font-size:11px;font-weight:600;padding:2px 8px;border-radius:var(--r-pill);white-space:nowrap}
.good{background:var(--good-bg);color:var(--good)}.bad{background:var(--bad-bg);color:var(--bad)}
.warn{background:var(--warn-bg);color:var(--warn)}.flat{background:var(--card);color:var(--ink-2)}
.scroll{overflow-x:auto}table{width:100%;border-collapse:collapse;font-size:13px;min-width:520px}
th{text-align:left;font-weight:500;color:var(--ink-2);font-size:12px;padding:0 10px 8px;white-space:nowrap}
td{padding:8px 10px;border-top:1px solid var(--glass-edge);vertical-align:top}tbody tr:hover td{background:var(--card)}
td.n,th.n{text-align:right;white-space:nowrap}.note{font-size:12px;color:var(--ink-2)}
ol.changes{margin:0;padding-left:20px;display:flex;flex-direction:column;gap:10px;max-width:90ch}
pre{margin:0;font:12px/1.55 var(--f-num);overflow-x:auto;white-space:pre}
@media (max-width:860px){.tiles{grid-template-columns:repeat(2,minmax(0,1fr))}}
"""

SEV = {"error": "bad", "warn": "warn", "info": "flat"}


def _conf(x: float) -> str:
    cls = "good" if x >= 0.8 else "warn" if x >= 0.5 else "bad"
    return f'<span class="pill {cls}">{x:.2f}</span>'


def _tile(label: str, value: object, note: str = "") -> str:
    return f'<div class="card tile"><span class="lbl">{escape(label)}</span><span class="big num">{escape(str(value))}</span><span class="note">{escape(note)}</span></div>'


def render_html(an: Analysis, plan: Plan | None = None, recon: dict | None = None) -> str:
    e = escape
    sev = Counter(i["severity"] for i in an.issues)
    rows = sum(t.nrows for t in an.tables)
    out = [
        "<!doctype html><html lang='en'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>",
        "<title>sheet2sql report</title>",
        "<link rel='stylesheet' href='https://fonts.googleapis.com/css2?family=Onest:wght@400;500;600;700&family=Geist+Mono:wght@400;500&display=swap'>",
        f"<style>{CSS}</style></head><body>",
        '<div class="room" aria-hidden="true"><i class="panel"></i><i class="shelf"></i><i class="lamp"></i><i class="plant"></i></div>',
        '<div class="app"><nav class="bar glass"><b>sheet2sql</b><a href="#schema">Schema</a><a href="#keys">Keys</a>',
        '<a href="#normalize">Normalize</a><a href="#quality">Quality</a><a href="#load">Load</a></nav><main class="stage glass">',
        f"<div><h1>Spreadsheet migration report</h1><p class='sub'>Sources: {e(', '.join(an.sources))}. "
        f"{len(an.tables)} tables found, {rows} data rows.</p></div>",
        '<div class="tiles">',
        _tile("Tables found", len(an.tables), f"{len(an.notes)} note blocks skipped"),
        _tile("Data rows", rows, f"{sum(len(t.region.excluded) for t in an.tables)} total/note rows left out"),
        _tile("Errors", sev.get("error", 0), "type violations, orphans, duplicates"),
        _tile("Warnings", sev.get("warn", 0), "nulls, outliers, category spelling"),
        "</div>",
    ]
    for w in an.warnings:
        out.append(f"<p class='note'>{e(w)}</p>")

    out.append('<section id="schema"><h2>Inferred schema</h2>')
    for t in an.tables:
        out.append(
            f'<div class="card panel-card" style="margin-bottom:12px"><h3>{e(t.name)} <span class="note">{e(t.region.location)}</span></h3><div class="scroll"><table><thead><tr>'
        )
        out.append(
            "<th>Column</th><th>Header</th><th>Type</th><th>Confidence</th><th class='n'>Nulls</th><th class='n'>Distinct</th><th>Notes</th></tr></thead><tbody>"
        )
        for c in t.columns:
            shape = f"({c.precision},{c.scale})" if c.precision is not None else ""
            notes = "; ".join(x for x in [f"group: {c.group}" if c.group else "", c.note, f"{len(c.violations)} violations" if c.violations else ""] if x)
            out.append(
                f"<tr><td><code>{e(c.name)}</code></td><td>{e(c.header)}</td><td>{e(c.logical)}{e(shape)}</td><td>{_conf(c.confidence)}</td>"
                f"<td class='n num'>{c.nulls}</td><td class='n num'>{c.distinct}</td><td class='note'>{e(notes)}</td></tr>"
            )
        out.append("</tbody></table></div></div>")
    out.append("</section>")

    out.append(
        '<section id="keys" class="card panel-card"><h2>Keys</h2><div class="scroll"><table><thead><tr><th>Table</th><th>Key</th><th>Kind</th><th>Confidence</th><th>Why</th></tr></thead><tbody>'
    )
    for t in an.tables:
        if t.pk:
            out.append(
                f"<tr><td>{e(t.name)}</td><td><code>{e(', '.join(t.pk))}</code></td><td>primary{' (composite)' if len(t.pk) > 1 else ''}</td><td>{_conf(t.pk_confidence)}</td><td class='note'>{e(t.pk_reason)}</td></tr>"
            )
        else:
            out.append(f"<tr><td>{e(t.name)}</td><td>none</td><td>primary</td><td>{_conf(0)}</td><td class='note'>{e(t.pk_reason)}</td></tr>")
        for k in t.candidates[1:4]:
            out.append(
                f"<tr><td>{e(t.name)}</td><td><code>{e(', '.join(k['columns']))}</code></td><td>candidate</td><td>{_conf(k['confidence'])}</td><td class='note'>{e(k['reason'])}</td></tr>"
            )
        for fk in t.fks:
            out.append(
                f"<tr><td>{e(t.name)}</td><td><code>{e(fk['column'])}</code> &rarr; <code>{e(fk['ref_table'])}.{e(fk['ref_column'])}</code></td>"
                f"<td>foreign</td><td>{_conf(fk['confidence'])}</td><td class='note'>{e(fk['reason'])}</td></tr>"
            )
    out.append("</tbody></table></div></section>")

    out.append('<section id="normalize" class="card panel-card"><h2>Normalization</h2>')
    if plan is None:
        out.append("<p class='note'>Run <code>sheet2sql plan</code> to see suggested changes.</p>")
    elif not plan.changes:
        out.append("<p class='note'>No changes suggested.</p>")
    else:
        out.append("<ol class='changes'>")
        for ch in plan.changes:
            tag = '<span class="pill good">applied</span>' if ch.applied else '<span class="pill warn">suggested</span>'
            out.append(
                f"<li>{tag} <b>{e(ch.kind.replace('_', ' '))}</b>: <code>{e(ch.table)}</code> &rarr; <code>{e(ch.target)}</code>. {e(ch.explanation)}</li>"
            )
        out.append("</ol>")
    out.append("</section>")

    out.append(
        '<section id="quality" class="card panel-card"><h2>Data quality</h2><div class="scroll"><table><thead><tr><th>Severity</th><th>Kind</th><th>Table</th><th>Column</th><th>Cell</th><th>Value</th><th>Detail</th></tr></thead><tbody>'
    )
    order = {"error": 0, "warn": 1, "info": 2}
    for i in sorted(an.issues, key=lambda x: (order[x["severity"]], x["table"], x["kind"])):
        out.append(
            f"<tr><td><span class='pill {SEV[i['severity']]}'>{e(i['severity'])}</span></td><td>{e(i['kind'])}</td><td>{e(i['table'])}</td>"
            f"<td><code>{e(i['column'])}</code></td><td class='num'>{e(i['cell'])}</td><td>{e(i['value'][:40])}</td><td class='note'>{e(i['detail'])}</td></tr>"
        )
    out.append("</tbody></table></div></section>")

    out.append('<section id="load" class="card panel-card"><h2>Load and reconciliation</h2>')
    if recon is None:
        out.append("<p class='note'>Run <code>sheet2sql migrate</code> to load into SQLite and reconcile.</p>")
    else:
        verdict = '<span class="pill good">all checks passed</span>' if recon["ok"] else '<span class="pill bad">mismatch</span>'
        rt = recon["round_trip"]
        out.append(
            f"<p>{verdict} Round trip: {rt['cells']} cells compared, {rt['mismatch_count']} mismatches. {recon['rejects']} rejected cells kept in <code>sheet2sql_rejects</code>. Foreign key violations: {recon['foreign_key_violations']}.</p>"
        )
        out.append(
            "<div class='scroll'><table><thead><tr><th>Table</th><th class='n'>Expected rows</th><th class='n'>Loaded rows</th><th>Checksum</th><th>Result</th></tr></thead><tbody>"
        )
        for t in recon["tables"]:
            ok = '<span class="pill good">ok</span>' if t["ok"] else '<span class="pill bad">mismatch</span>'
            out.append(
                f"<tr><td>{e(t['table'])}</td><td class='n num'>{t['expected_rows']}</td><td class='n num'>{t['loaded_rows']}</td><td class='num'>{e(t['loaded_checksum'])}</td><td>{ok}</td></tr>"
            )
        out.append("</tbody></table></div>")
    out.append("</section></main></div></body></html>")
    return "\n".join(out)


def render_markdown(an: Analysis, plan: Plan, recon: dict | None = None, ddl_files: list[str] | None = None) -> str:
    sev = Counter(i["severity"] for i in an.issues)
    lines = [
        "# Migration summary",
        "",
        f"Sources: {', '.join(an.sources)}",
        "",
        "## Source tables",
        "",
        "| Table | Location | Rows | Left out | Primary key | Key confidence |",
        "|---|---|---:|---:|---|---:|",
    ]
    for t in an.tables:
        lines.append(f"| {t.name} | `{t.region.location}` | {t.nrows} | {len(t.region.excluded)} | {', '.join(t.pk) or 'none'} | {t.pk_confidence:.2f} |")
    lines += ["", "## Foreign keys", ""]
    fks = [(t.name, fk) for t in an.tables for fk in t.fks]
    if not fks:
        lines.append("None found.")
    for name, fk in fks:
        lines.append(f"- `{name}.{fk['column']}` -> `{fk['ref_table']}.{fk['ref_column']}` (confidence {fk['confidence']:.2f}, {len(fk['orphans'])} orphans)")
    lines += ["", "## Changes", ""]
    if not plan.changes:
        lines.append("None.")
    for k, ch in enumerate(plan.changes, 1):
        state = "applied" if ch.applied else "suggested only"
        lines.append(f"{k}. **{ch.kind.replace('_', ' ')}** ({state}): `{ch.table}` -> `{ch.target}`. {ch.explanation}")
    lines += ["", "## Target tables", "", "| Table | Rows | Primary key | References |", "|---|---:|---|---|"]
    for d in plan.datasets:
        refs = ", ".join(f"{'/'.join(fk['columns'])} -> {fk['ref_table']}" for fk in d.fks) or "-"
        lines.append(f"| {d.name} | {len(d.rows)} | {', '.join(d.pk)} | {refs} |")
    lines += [
        "",
        "## Data quality",
        "",
        f"{sev.get('error', 0)} errors, {sev.get('warn', 0)} warnings, {sev.get('info', 0)} notes. "
        f"{len(plan.rejects)} cells could not be loaded as typed and are kept in `sheet2sql_rejects`.",
        "",
    ]
    for kind, n in sorted(Counter(i["kind"] for i in an.issues).items()):
        lines.append(f"- {kind}: {n}")
    if ddl_files:
        lines += ["", "## Files", ""] + [f"- `{f}`" for f in ddl_files]
    if recon is not None:
        rt = recon["round_trip"]
        lines += [
            "",
            "## Reconciliation",
            "",
            f"Result: **{'PASS' if recon['ok'] else 'FAIL'}**. Round trip compared {rt['cells']} cells, {rt['mismatch_count']} mismatches. "
            f"Foreign key violations after load: {recon['foreign_key_violations']}.",
            "",
            "| Table | Expected rows | Loaded rows | Checksum | OK |",
            "|---|---:|---:|---|---|",
        ]
        for t in recon["tables"]:
            lines.append(f"| {t['table']} | {t['expected_rows']} | {t['loaded_rows']} | `{t['loaded_checksum']}` | {'yes' if t['ok'] else 'NO'} |")
        lines += ["", "| Source table | Source rows | Loaded rows | Column sums checked | OK |", "|---|---:|---:|---|---|"]
        for s in recon["sources"]:
            sums = ", ".join(x["column"] for x in s["sums"]) or "-"
            lines.append(f"| {s['table']} | {s['source_rows']} | {s['loaded_rows']} | {sums} | {'yes' if s['ok'] else 'NO'} |")
    return "\n".join(lines) + "\n"
