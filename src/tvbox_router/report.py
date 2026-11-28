"""Render a discovery result as JSON, Markdown and a self-contained HTML page."""

from __future__ import annotations

import html
import json
from pathlib import Path

from .discovery import DiscoveryResult

KIND_COLORS = {
    "CCTV/DVR": "#c0392b", "Printer": "#8e44ad", "NAS": "#d35400", "Router/Gateway": "#2c3e50",
    "Windows PC": "#2471a3", "File share (SMB)": "#1e8449", "FTP server": "#b7950b",
    "Android (ADB)": "#117a65", "SSH": "#5d6d7e", "Database": "#6c3483", "VNC": "#a04000",
    "Web device": "#566573", "Unknown": "#95a5a6",
}


def _svc(h: dict) -> str:
    return ", ".join(f"{p}/{s}" for p, s in zip(h["open_ports"], h["services"], strict=True)) or "-"


def to_markdown(r: DiscoveryResult) -> str:
    d = r.as_dict()
    lines = ["# Network discovery report", "", f"Scanned {r.started} to {r.finished}", "",
             "## Networks", "", "| Subnet | Found via | Hosts up |", "|---|---|---|"]
    for t in r.targets:
        n = sum(1 for h in r.hosts if h.subnet == t.subnet)
        lines.append(f"| {t.subnet} | {', '.join(t.sources)} | {n} |")
    lines += ["", "## Summary", ""] + [f"- **{k}**: {v}" for k, v in d["summary"].items()]  # type: ignore[union-attr]
    for t in r.targets:
        lines += ["", f"## {t.subnet}", "", "| IP | Type | Name | MAC | Open ports | Identified as |",
                  "|---|---|---|---|---|---|"]
        for h in d["hosts"]:  # type: ignore[union-attr]
            if h["subnet"] != t.subnet:
                continue
            ident = "; ".join(h["banners"].values()) or "-"
            lines.append(f"| {h['ip']} | {', '.join(h['labels']) or h['kind']} | {h['hostname'] or '-'} | "
                         f"{h['mac'] or '-'} | {_svc(h)} | {ident.replace('|', '/')} |")
    if r.notes:
        lines += ["", "## Notes", ""] + [f"- {n}" for n in r.notes]
    return "\n".join(lines) + "\n"


def to_html(r: DiscoveryResult) -> str:
    d = r.as_dict()
    e = html.escape

    def badge(label: str) -> str:
        return f'<span class="b" style="background:{KIND_COLORS.get(label, "#7f8c8d")}">{e(label)}</span>'

    summary = "".join(f'<div class="card"><div class="n">{v}</div>{badge(k)}</div>'
                      for k, v in d["summary"].items())  # type: ignore[union-attr]
    sections = []
    for t in r.targets:
        rows = []
        for h in d["hosts"]:  # type: ignore[union-attr]
            if h["subnet"] != t.subnet:
                continue
            links = " ".join(
                f'<a href="{scheme}://{e(h["ip"])}:{p}/" target="_blank" rel="noopener">{p}</a>'
                for p, scheme in ((80, "http"), (8080, "http"), (8000, "http"), (443, "https"),
                                  (5001, "https"), (21, "ftp"))
                if p in h["open_ports"])
            rows.append(
                f"<tr><td class='ip'>{e(h['ip'])}</td>"
                f"<td>{''.join(badge(x) for x in (h['labels'] or [h['kind']]))}</td>"
                f"<td>{e(h['hostname'] or '')}</td><td class='mono'>{e(h['mac'] or '')}</td>"
                f"<td class='mono'>{e(_svc(h))}</td>"
                f"<td>{e('; '.join(h['banners'].values()))}</td><td>{links}</td></tr>")
        sections.append(
            f"<h2>{e(t.subnet)} <small>via {e(', '.join(t.sources))} · {len(rows)} hosts</small></h2>"
            "<table><thead><tr><th>IP</th><th>Type</th><th>Name</th><th>MAC</th><th>Open ports</th>"
            f"<th>Identified as</th><th>Open</th></tr></thead><tbody>{''.join(rows) or '<tr><td colspan=7>No hosts found</td></tr>'}"
            "</tbody></table>")
    notes = "".join(f"<li>{e(n)}</li>" for n in r.notes)
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Network discovery report</title>
<style>
:root{{color-scheme:light dark;--fg:#1c2833;--bg:#fbfcfc;--line:#d5d8dc;--muted:#707b7c}}
@media (prefers-color-scheme:dark){{:root{{--fg:#eaecee;--bg:#17202a;--line:#34495e;--muted:#aab7b8}}}}
body{{font:14px/1.45 system-ui,Segoe UI,sans-serif;color:var(--fg);background:var(--bg);margin:2rem auto;max-width:1200px;padding:0 1rem}}
h1{{margin:0}} .meta{{color:var(--muted);margin:.25rem 0 1.5rem}}
h2{{margin-top:2rem;font-size:1.15rem}} h2 small{{color:var(--muted);font-weight:400;font-size:.85rem}}
.cards{{display:flex;flex-wrap:wrap;gap:.75rem}} .card{{border:1px solid var(--line);border-radius:8px;padding:.6rem .9rem;min-width:110px}}
.n{{font-size:1.6rem;font-weight:600}}
table{{width:100%;border-collapse:collapse;margin-top:.5rem}} th,td{{text-align:left;padding:.4rem .5rem;border-bottom:1px solid var(--line);vertical-align:top}}
th{{font-weight:600;color:var(--muted);font-size:.8rem;text-transform:uppercase}}
.b{{display:inline-block;color:#fff;border-radius:4px;padding:0 .4rem;margin:0 .25rem .2rem 0;font-size:.78rem;white-space:nowrap}}
.mono,.ip{{font-family:ui-monospace,Consolas,monospace;font-size:.85rem}} .ip{{white-space:nowrap}}
a{{color:#2e86c1;margin-right:.35rem}}
</style></head><body>
<h1>Network discovery report</h1>
<div class="meta">{e(r.started)} → {e(r.finished)} · {len(r.targets)} networks · {len(r.hosts)} hosts</div>
<div class="cards">{summary}</div>
{''.join(sections)}
{f'<h2>Notes</h2><ul>{notes}</ul>' if notes else ''}
</body></html>
"""


def write_all(r: DiscoveryResult, out_dir: Path, stamp: str) -> dict[str, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = {
        "json": out_dir / f"network-{stamp}.json",
        "md": out_dir / f"network-{stamp}.md",
        "html": out_dir / f"network-{stamp}.html",
        "latest": out_dir / "latest.json",
    }
    payload = json.dumps(r.as_dict(), indent=2)
    paths["json"].write_text(payload, encoding="utf-8")
    paths["latest"].write_text(payload, encoding="utf-8")
    paths["md"].write_text(to_markdown(r), encoding="utf-8")
    paths["html"].write_text(to_html(r), encoding="utf-8")
    return paths
