"""Regenerate README screenshots from *fictional* demo data (never a real network).

    python scripts/make_demo_assets.py            # writes docs/demo/*.html
    python scripts/make_demo_assets.py --png      # + screenshots via headless Edge/Chrome
"""

from __future__ import annotations

import argparse
import html
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from tvbox_router import netscan, report  # noqa: E402
from tvbox_router.discovery import DiscoveryResult  # noqa: E402
from tvbox_router.netscan import Host, Target  # noqa: E402

DEMO = ROOT / "docs" / "demo"
IMAGES = ROOT / "docs" / "images"


def _h(ip: str, subnet: str, ports: list[int], mac: str, name: str | None = None,
       banners: dict[str, str] | None = None) -> Host:
    b = banners or {}
    kind, labels = netscan.classify(ip, ports, b)
    return Host(ip=ip, subnet=subnet, alive_by=["ping", "tcp", "arp"] if ports else ["ping", "arp"],
                open_ports=ports, services=[netscan.PORTS.get(p, str(p)) for p in ports], banners=b,
                mac=mac, hostname=name, kind=kind, labels=labels)


def demo_result() -> DiscoveryResult:
    a, b = "192.168.10.0/24", "10.20.0.0/24"
    hosts = [
        _h("192.168.10.1", a, [53, 80, 443], "02:00:00:0a:00:01", "gateway",
           {"80": "lighttpd | Office Router"}),
        _h("192.168.10.20", a, [21, 22, 445, 5000, 5001], "02:00:00:0a:00:14", "nas01",
           {"21": "220 Synology FTP server ready", "5001": "nginx | Synology DiskStation"}),
        _h("192.168.10.25", a, [80, 515, 631, 9100], "02:00:00:0a:00:19", "printer-hall",
           {"80": "HP HTTP Server | HP LaserJet MFP"}),
        _h("192.168.10.30", a, [80, 554, 8000, 37777], "02:00:00:0a:00:1e", "nvr",
           {"80": "App-webs/ | NVR Login"}),
        _h("192.168.10.44", a, [135, 139, 445, 3389], "02:00:00:0a:00:2c", "acct-pc"),
        _h("192.168.10.45", a, [135, 445, 3389], "02:00:00:0a:00:2d", "design-pc"),
        _h("192.168.10.50", a, [5555], "02:00:00:0a:00:32", "tvbox"),
        _h("192.168.10.77", a, [], "02:00:00:0a:00:4d"),
        _h("10.20.0.1", b, [22, 53, 80, 443, 8291], "02:00:00:14:00:01", "mikrotik",
           {"80": "RouterOS router configuration page"}),
        _h("10.20.0.11", b, [21, 22], "02:00:00:14:00:0b", "ftp-branch", {"21": "220 (vsFTPd 3.0.5)"}),
        _h("10.20.0.15", b, [80, 554], "02:00:00:14:00:0f", "cam-gate", {"80": "Hikvision Web"}),
        _h("10.20.0.60", b, [135, 139, 445], "02:00:00:14:00:3c", "branch-pc"),
    ]
    return DiscoveryResult(
        "2026-01-15T10:00:00+00:00", "2026-01-15T10:02:21+00:00",
        [Target(a, ["box:100.64.0.10:5555", "tailscale:tvbox-hq"]), Target(b, ["tailscale:tvbox-branch"])],
        [], hosts, [])


TERMINAL = """$ tvbox-router health
reachable            True
uptime_s             86512.4
mem_available_mb     1264
tailscale_installed  True
tailscale_ip         100.64.0.10
always_on_vpn        True
adb_auth             True
lan_subnets          ['192.168.10.0/24']
problems             []
ok                   True

$ tvbox-router wol acct-pc
mac                02:00:00:0a:00:2c
ip                 192.168.10.44
via                box
iface              wlan0
mac_pinned_on_box  True
sent_from_pc       ['192.168.10.44:9', '192.168.10.44:9', '192.168.10.44:9']
unpinned           True
"""


def _term_line(ln: str) -> str:
    if ln.startswith("$"):
        return f'<span class="p">{html.escape(ln)}</span>'
    return html.escape(ln).replace("True", '<span class="t">True</span>')


def terminal_html(text: str) -> str:
    body = "\n".join(_term_line(ln) for ln in text.splitlines())
    return f"""<!doctype html><html><head><meta charset="utf-8"><style>
body{{margin:0;background:#0b1220;font:15px/1.5 Consolas,ui-monospace,monospace;color:#d1d5db}}
.win{{margin:18px;border-radius:12px;background:#111827;box-shadow:0 10px 30px #0008;overflow:hidden}}
.bar{{background:#1f2937;padding:10px 14px}} .d{{display:inline-block;width:12px;height:12px;border-radius:50%;margin-right:6px}}
pre{{margin:0;padding:16px 22px;white-space:pre}} .p{{color:#67e8f9}} .t{{color:#86efac}}
</style></head><body><div class="win"><div class="bar"><span class="d" style="background:#ef4444"></span>
<span class="d" style="background:#f59e0b"></span><span class="d" style="background:#22c55e"></span></div><pre>{body}</pre></div></body></html>"""


def find_browser() -> str | None:
    for c in (r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
              r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
              "microsoft-edge", "google-chrome", "chromium", "chromium-browser", "chrome"):
        if Path(c).is_file() or shutil.which(c):
            return c if Path(c).is_file() else shutil.which(c)
    return None


def screenshot(browser: str, page: Path, out: Path, size: str) -> None:
    subprocess.run([browser, "--headless=new", "--disable-gpu", "--hide-scrollbars",
                    "--force-device-scale-factor=1", f"--window-size={size}",
                    f"--screenshot={out}", page.resolve().as_uri()],
                   check=True, capture_output=True, timeout=60)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--png", action="store_true")
    args = ap.parse_args()
    DEMO.mkdir(parents=True, exist_ok=True)
    IMAGES.mkdir(parents=True, exist_ok=True)
    r = demo_result()
    (DEMO / "report.html").write_text(report.to_html(r), encoding="utf-8")
    (DEMO / "report.md").write_text(report.to_markdown(r), encoding="utf-8")
    (DEMO / "terminal.html").write_text(terminal_html(TERMINAL), encoding="utf-8")
    print(f"wrote {DEMO}")
    if args.png:
        browser = find_browser()
        if not browser:
            print("no Edge/Chrome found; skipping PNGs", file=sys.stderr)
            return 1
        screenshot(browser, DEMO / "report.html", IMAGES / "report.png", "1280,1180")
        screenshot(browser, DEMO / "terminal.html", IMAGES / "terminal.png", "900,565")
        print(f"wrote {IMAGES / 'report.png'}, {IMAGES / 'terminal.png'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
