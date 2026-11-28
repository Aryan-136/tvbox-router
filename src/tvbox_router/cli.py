"""Command-line entry point: ``tvbox-router <command>``."""

from __future__ import annotations

import argparse
import ipaddress
import json
import os
import sys
import webbrowser
from collections.abc import Callable, Sequence
from datetime import datetime
from pathlib import Path

from . import (
    __version__,
    debloat,
    deploy,
    device,
    discovery,
    health,
    lockdown,
    netscan,
    report,
    tailscale,
    tune,
    wol,
)
from .adb import Adb, AdbError
from .http import Http, UrllibHttp
from .tailscale_api import ApiKeyMissing, TailscaleAPI, api_key_from_env

AdbFactory = Callable[[argparse.Namespace], Adb]


def _default_adb(ns: argparse.Namespace) -> Adb:
    return Adb(serial=ns.serial, adb_path=ns.adb)


def _print(obj: object, as_json: bool) -> None:
    if as_json:
        print(json.dumps(obj, indent=2, default=str))
    elif isinstance(obj, dict):
        width = max((len(str(k)) for k in obj), default=0)
        for k, v in obj.items():
            print(f"{str(k).ljust(width)}  {v}")
    else:
        print(obj)


# -- commands -------------------------------------------------------------
def cmd_info(adb: Adb, ns: argparse.Namespace, http: Http) -> int:
    adb.connect()
    _print(device.inspect(adb).as_dict(), ns.json)
    return 0


def cmd_debloat(adb: Adb, ns: argparse.Namespace, http: Http) -> int:
    adb.connect()
    p = debloat.plan(debloat.installed_packages(adb), debloat.DEFAULT_REMOVE, set(ns.keep or []))
    print(f"to remove ({len(p.remove)}): {', '.join(p.remove) or '-'}")
    if p.skipped_protected:
        print(f"protected, skipped: {', '.join(p.skipped_protected)}")
    if not ns.apply:
        print("dry run: nothing changed (add --apply)")
        return 0
    log = Path(ns.log)
    res = debloat.apply(adb, p.remove, log)
    failed = {k: v for k, v in res.items() if v != "Success"}
    print(f"removed {len(res) - len(failed)}, failed {len(failed)}; restore log: {log}")
    for k, v in failed.items():
        print(f"  FAIL {k}: {v}")
    return 1 if failed else 0


def cmd_restore(adb: Adb, ns: argparse.Namespace, http: Http) -> int:
    adb.connect()
    pkgs = list(ns.package or []) + (debloat.load_log(Path(ns.log)) if ns.log else [])
    if not pkgs:
        print("nothing to restore: give --log or --package", file=sys.stderr)
        return 2
    res = debloat.restore(adb, pkgs)
    _print(res, ns.json)
    return 0 if all("installed" in v.lower() for v in res.values()) else 1


def cmd_tune(adb: Adb, ns: argparse.Namespace, http: Http) -> int:
    adb.connect()
    res = tune.apply(adb)
    _print(res, ns.json)
    return 0 if all(res.values()) else 1


def cmd_tailscale_install(adb: Adb, ns: argparse.Namespace, http: Http) -> int:
    adb.connect()
    apk = Path(ns.apk) if ns.apk else tailscale.download_apk(http, Path(ns.download_dir))
    print(f"installing {apk.name} (checksum verified)" if not ns.apk else f"installing {apk}")
    tailscale.install(adb, apk)
    res = tailscale.grant_and_autostart(adb)
    tailscale.launch(adb)
    _print(res, ns.json)
    print("next: `tvbox-router tailscale-login` and sign in, then add the subnet route in the app")
    return 0 if all(res.values()) else 1


def cmd_tailscale_login(adb: Adb, ns: argparse.Namespace, http: Http) -> int:
    adb.connect()
    tailscale.launch(adb)
    url = tailscale.login_url(adb)
    if not url:
        print("no login URL found yet: press 'Log in' in the app on the box, then retry", file=sys.stderr)
        return 1
    print(url)
    return 0


def cmd_subnets(adb: Adb, ns: argparse.Namespace, http: Http) -> int:
    adb.connect()
    subnets = device.parse_lan_subnets(adb.shell("ip route", check=False))
    _print({"lan_subnets": subnets}, ns.json)
    return 0 if subnets else 1


def cmd_approve(adb: Adb | None, ns: argparse.Namespace, http: Http) -> int:
    api = TailscaleAPI(http, api_key_from_env())
    res = api.approve(ns.hostname, ns.route or None)
    _print(res, ns.json)
    if res["overlaps"]:
        print("WARNING: route overlaps another subnet router; clients may reach the wrong LAN",
              file=sys.stderr)
        return 3
    return 0


def cmd_lock_adb(adb: Adb, ns: argparse.Namespace, http: Http) -> int:
    adb.connect()
    print(lockdown.enable(adb, Path(ns.pubkey)))
    print("adb key auth takes effect after reboot" + ("; rebooting now" if ns.reboot else
                                                       " (run with --reboot or reboot the box)"))
    if ns.reboot:
        adb.reboot()
    return 0


def cmd_add_adb_key(adb: Adb, ns: argparse.Namespace, http: Http) -> int:
    adb.connect()
    print(lockdown.add_key(adb, Path(ns.pubkey)))
    return 0


def cmd_unlock_adb(adb: Adb, ns: argparse.Namespace, http: Http) -> int:
    adb.connect()
    print(lockdown.disable(adb))
    return 0


def cmd_health(adb: Adb, ns: argparse.Namespace, http: Http) -> int:
    h = health.check(adb)
    _print(h.as_dict(), ns.json)
    return 0 if h.ok else 1


def _parse_ports(spec: str) -> tuple[int, ...]:
    if spec == "top":
        return tuple(netscan.PORTS)
    ports = tuple(int(p) for p in spec.split(",") if p.strip())
    if not ports or any(not 0 < p < 65536 for p in ports):
        raise ValueError(f"bad --ports {spec!r}")
    return ports


def cmd_discover(adb: Adb | None, ns: argparse.Namespace, http: Http) -> int:
    opts = netscan.ScanOptions(ports=_parse_ports(ns.ports), timeout=ns.timeout,
                               concurrency=ns.concurrency, do_ping=not ns.no_ping, do_dns=not ns.no_dns)
    res = discovery.discover(
        adb=None if ns.no_box else adb, extra=ns.target or [], use_local=not ns.no_local,
        use_tailscale=not ns.no_tailscale, opts=opts, max_hosts=ns.max_hosts,
        progress=lambda m: print(m, file=sys.stderr))
    paths = report.write_all(res, Path(ns.out), datetime.now().strftime("%Y%m%d-%H%M%S"))
    if ns.json:
        print(json.dumps(res.as_dict(), indent=2))
    else:
        print(report.to_markdown(res))
        print("reports: " + ", ".join(str(p) for k, p in paths.items() if k != "latest"))
    if ns.open:
        webbrowser.open(paths["html"].resolve().as_uri())
    return 0 if res.targets else 1


def cmd_wol(adb: Adb | None, ns: argparse.Namespace, http: Http) -> int:
    mac, found_ip = wol.resolve(ns.mac or ns.target, Path(ns.inventory))
    ip = ns.ip or found_ip or (ns.target if _is_ip(ns.target) else None)
    via = ns.via
    if via == "auto":
        via = "box" if adb is not None and ip else "local"
    if via == "box":
        if adb is None or not ip:
            raise ValueError("--via box needs --serial and the target IP")
        adb.connect()
        sent = wol.send_via_box(adb, mac, ip, ns.port)
        res: dict[str, object] = {"mac": mac, "ip": ip, "via": "box", **sent}
    else:
        bcast = wol.subnet_broadcast(ip) if ip else "255.255.255.255"
        res = {"mac": mac, "ip": ip, "via": "local",
               "sent": wol.send_local(mac, broadcast=bcast, ip=ip, port=ns.port)}
    _print(res, ns.json)
    return 0


def cmd_apply(adb: Adb | None, ns: argparse.Namespace, http: Http) -> int:
    specs = deploy.load_fleet(Path(ns.config))
    if ns.box:
        specs = [s for s in specs if s.name in ns.box]
        if not specs:
            raise ValueError(f"no box named {ns.box} in {ns.config}")
    factory: AdbFactory = ns.adb_factory
    results = []
    for spec in specs:
        box_adb = factory(argparse.Namespace(serial=spec.serial, adb=ns.adb))
        r = deploy.apply_box(box_adb, spec, http, force=ns.force, dry_run=ns.dry_run)
        results.append(r)
        if not ns.json:
            print(f"[{r.status:>10}] {r.box}  (config {r.config_hash})")
            for c in r.changes:
                print(f"             + {c}")
            for p in r.problems:
                print(f"             ! {p}")
    if ns.json:
        print(json.dumps([r.as_dict() for r in results], indent=2))
    failed = [r for r in results if r.status == "failed"]
    offline = [r for r in results if r.status == "offline"]
    if failed or (ns.require_online and offline):
        return 1
    return 0


def _is_ip(s: str) -> bool:
    try:
        ipaddress.ip_address(s)
    except ValueError:
        return False
    return True


COMMANDS = {
    "info": cmd_info, "debloat": cmd_debloat, "restore": cmd_restore, "tune": cmd_tune,
    "tailscale-install": cmd_tailscale_install, "tailscale-login": cmd_tailscale_login,
    "subnets": cmd_subnets, "approve": cmd_approve, "lock-adb": cmd_lock_adb,
    "unlock-adb": cmd_unlock_adb, "health": cmd_health, "discover": cmd_discover, "wol": cmd_wol,
    "apply": cmd_apply, "add-adb-key": cmd_add_adb_key,
}
NO_DEVICE = {"approve", "apply"}
OPTIONAL_DEVICE = {"discover", "wol"}


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="tvbox-router",
                                description="Turn an Android TV box into a Tailscale subnet router.")
    p.add_argument("--version", action="version", version=__version__)
    p.add_argument("--serial", default=os.environ.get("TVBOX_SERIAL", ""),
                   help="adb serial, e.g. 192.168.1.50:5555 (env TVBOX_SERIAL)")
    p.add_argument("--adb", default=os.environ.get("ADB_PATH", "adb"), help="adb executable (env ADB_PATH)")
    p.add_argument("--json", action="store_true", help="machine-readable output")
    sub = p.add_subparsers(dest="command", required=True)

    sub.add_parser("info", help="show hardware, root, memory, LAN and Tailscale IP")
    d = sub.add_parser("debloat", help="remove bloat apps (dry run unless --apply)")
    d.add_argument("--apply", action="store_true")
    d.add_argument("--keep", nargs="*", metavar="PKG", help="packages to keep")
    d.add_argument("--log", default="removed-apps.json", help="restore log path")
    r = sub.add_parser("restore", help="bring back removed apps")
    r.add_argument("--log", help="restore log written by debloat")
    r.add_argument("--package", nargs="*", metavar="PKG")
    sub.add_parser("tune", help="server settings: never sleep, no animations, Wi-Fi always on")
    t = sub.add_parser("tailscale-install", help="download (verified), install and auto-start Tailscale")
    t.add_argument("--apk", help="use a local APK instead of downloading")
    t.add_argument("--download-dir", default="downloads")
    sub.add_parser("tailscale-login", help="print the sign-in URL shown on the box")
    sub.add_parser("subnets", help="detect the LAN subnet(s) the box is on")
    a = sub.add_parser("approve", help="approve routes + disable key expiry (needs TS_API_KEY)")
    a.add_argument("--hostname", required=True, help="Tailscale machine name, e.g. tx6-mini")
    a.add_argument("--route", nargs="*", help="routes to enable (default: all advertised)")
    lk = sub.add_parser("lock-adb", help="require adb key auth (rooted firmware only)")
    lk.add_argument("--pubkey", default=str(lockdown.default_pubkey()))
    lk.add_argument("--reboot", action="store_true")
    sub.add_parser("unlock-adb", help="turn adb key auth off again")
    ak = sub.add_parser("add-adb-key", help="authorize another PC / CI runner's adbkey.pub (root)")
    ak.add_argument("--pubkey", required=True, help="path to the other machine's adbkey.pub")
    sub.add_parser("health", help="check reachability, VPN, auto-start, adb auth, memory")

    ds = sub.add_parser("discover", help="find every reachable network + device and write a report")
    ds.add_argument("--target", action="append", metavar="CIDR", help="extra subnet (repeatable)")
    ds.add_argument("--no-local", action="store_true", help="skip this PC's own networks")
    ds.add_argument("--no-tailscale", action="store_true", help="skip Tailscale subnet routes")
    ds.add_argument("--no-box", action="store_true", help="don't use the box even if --serial is set")
    ds.add_argument("--ports", default="top", help="'top' or comma list, e.g. 21,80,445")
    ds.add_argument("--timeout", type=float, default=0.8, help="per-probe timeout (s)")
    ds.add_argument("--concurrency", type=int, default=256)
    ds.add_argument("--max-hosts", type=int, default=1024, help="skip subnets bigger than this")
    ds.add_argument("--no-ping", action="store_true")
    ds.add_argument("--no-dns", action="store_true")
    ds.add_argument("--out", default="reports", help="report directory")
    ds.add_argument("--open", action="store_true", help="open the HTML report when done")

    w = sub.add_parser("wol", help="Wake-on-LAN a PC (IP/hostname from last report, or MAC)")
    w.add_argument("target", help="IP, hostname or MAC")
    w.add_argument("--mac", help="MAC address (if not in the report)")
    w.add_argument("--ip", help="target IP (needed for remote wake)")
    w.add_argument("--via", choices=("auto", "local", "box"), default="auto",
                   help="local = broadcast from this PC; box = through the box (remote offices)")
    w.add_argument("--inventory", default="reports/latest.json")
    w.add_argument("--port", type=int, default=9)

    ap = sub.add_parser("apply", help="converge every box in fleet.toml to its declared state (GitOps)")
    ap.add_argument("--config", default=os.environ.get("TVBOX_FLEET", "fleet.toml"),
                    help="fleet config (env TVBOX_FLEET)")
    ap.add_argument("--box", action="append", metavar="NAME", help="only these boxes (repeatable)")
    ap.add_argument("--force", action="store_true", help="re-apply even if the box is up to date")
    ap.add_argument("--dry-run", action="store_true", help="show what would change")
    ap.add_argument("--require-online", action="store_true", help="exit 1 if any box is offline")
    return p


def main(argv: Sequence[str] | None = None, *, adb_factory: AdbFactory = _default_adb,
         http: Http | None = None) -> int:
    # Windows consoles default to cp1252; never crash on device names/banners we print.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    ns = build_parser().parse_args(argv)
    http = http or UrllibHttp()
    try:
        if ns.command in NO_DEVICE or (ns.command in OPTIONAL_DEVICE and not ns.serial):
            adb = None
        else:
            adb = adb_factory(ns)
        ns.adb_factory = adb_factory
        return COMMANDS[ns.command](adb, ns, http)  # type: ignore[arg-type]
    except (AdbError, ApiKeyMissing, lockdown.LockdownError, LookupError, ValueError,
            tailscale.ChecksumError, wol.WolError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
