"""GitOps-style deployment: converge every box to the state declared in fleet.toml.

``apply`` is idempotent. Each box stores a hash of the config it last converged
to in ``STATE_PATH``. When the hash matches, the box is reported *up-to-date* and
left alone. Offline boxes are skipped; the next scheduled run retries them.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from . import __version__, debloat, health, tailscale, tune
from .adb import Adb, AdbError
from .device import parse_lan_subnets, subnets_overlap
from .http import Http

if sys.version_info >= (3, 11):
    import tomllib
else:  # pragma: no cover
    import tomli as tomllib

STATE_PATH = "/data/local/tmp/tvbox-router.state"
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,62}$")


class FleetError(ValueError):
    pass


@dataclass(frozen=True)
class BoxSpec:
    name: str
    serial: str
    routes: list[str] = field(default_factory=list)
    tune: bool = True
    debloat: bool = True
    keep: list[str] = field(default_factory=list)
    extra_remove: list[str] = field(default_factory=list)
    install_tailscale: bool = True

    def config_hash(self) -> str:
        """Changes whenever the desired state or the tool version changes."""
        payload = json.dumps({"spec": asdict(self), "version": __version__}, sort_keys=True)
        return hashlib.sha256(payload.encode()).hexdigest()[:16]


@dataclass
class ApplyResult:
    box: str
    status: str  # offline | up-to-date | applied | would-apply | failed
    changes: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    config_hash: str = ""

    def as_dict(self) -> dict[str, object]:
        return asdict(self)


_ALLOWED = {f for f in BoxSpec.__dataclass_fields__}


def parse_fleet(text: str) -> list[BoxSpec]:
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise FleetError(f"fleet config is not valid TOML: {exc}") from exc
    boxes = data.get("box")
    if not isinstance(boxes, list) or not boxes:
        raise FleetError("fleet config needs at least one [[box]] table")
    specs: list[BoxSpec] = []
    for i, raw in enumerate(boxes):
        unknown = set(raw) - _ALLOWED
        if unknown:
            raise FleetError(f"box #{i + 1}: unknown keys {sorted(unknown)}")
        for key in ("name", "serial"):
            if not isinstance(raw.get(key), str) or not raw[key]:
                raise FleetError(f"box #{i + 1}: '{key}' is required")
        if not NAME_RE.match(raw["name"]):
            raise FleetError(f"box #{i + 1}: invalid name {raw['name']!r}")
        for r in raw.get("routes", []):
            subnets_overlap(r, r)  # raises ValueError on a bad CIDR
        specs.append(BoxSpec(**raw))
    names = [s.name for s in specs]
    if len(set(names)) != len(names):
        raise FleetError("box names must be unique")
    return specs


def load_fleet(path: Path) -> list[BoxSpec]:
    if not path.is_file():
        raise FleetError(f"fleet config not found: {path}")
    return parse_fleet(path.read_text(encoding="utf-8"))


def read_state(adb: Adb) -> dict[str, str]:
    raw = adb.shell(f"cat {STATE_PATH} 2>/dev/null", check=False).strip()
    try:
        data = json.loads(raw) if raw else {}
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def write_state(adb: Adb, spec: BoxSpec, commit: str) -> None:
    state = {"hash": spec.config_hash(), "version": __version__, "commit": commit,
             "applied": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    fd, local = tempfile.mkstemp(suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(state, fh)
        adb.push(local, STATE_PATH)
    finally:
        os.unlink(local)


def current_commit() -> str:
    if os.environ.get("GITHUB_SHA"):
        return os.environ["GITHUB_SHA"][:12]
    try:
        return subprocess.run(["git", "rev-parse", "--short=12", "HEAD"], capture_output=True,
                              text=True, timeout=10, check=False).stdout.strip() or "unknown"
    except OSError:
        return "unknown"


def apply_box(adb: Adb, spec: BoxSpec, http: Http, *, force: bool = False, dry_run: bool = False,
              download_dir: Path = Path("downloads"), log_dir: Path = Path("reports")) -> ApplyResult:
    res = ApplyResult(box=spec.name, status="failed", config_hash=spec.config_hash())
    try:
        adb.connect()
        if adb.state() != "device":
            res.status, res.problems = "offline", ["not in 'device' state (unauthorized key?)"]
            return res
    except AdbError as exc:
        res.status, res.problems = "offline", [str(exc)]
        return res

    try:
        if not force and read_state(adb).get("hash") == res.config_hash:
            res.status = "up-to-date"
            res.problems = health.check(adb).problems or []
            return res

        # Plan everything first so --dry-run can show it.
        need_ts = spec.install_tailscale and not tailscale.is_installed(adb)
        removals: list[str] = []
        if spec.debloat:
            wanted = list(debloat.DEFAULT_REMOVE) + spec.extra_remove
            removals = debloat.plan(debloat.installed_packages(adb), wanted, set(spec.keep)).remove
        lan = parse_lan_subnets(adb.shell("ip route", check=False))
        missing = [r for r in spec.routes if not any(subnets_overlap(r, s) for s in lan)]
        if missing:
            res.problems.append(f"box is not on {missing} (LAN is {lan}); routes may be wrong")

        plan = (["install Tailscale"] if need_ts else []) + \
               (["ensure Tailscale auto-start"] if spec.install_tailscale else []) + \
               (["apply server settings"] if spec.tune else []) + \
               ([f"remove {len(removals)} apps: {', '.join(removals)}"] if removals else [])
        if dry_run:
            res.status, res.changes = "would-apply", plan
            return res

        if need_ts:
            tailscale.install(adb, tailscale.download_apk(http, download_dir))
            res.changes.append("installed Tailscale")
        if spec.install_tailscale:
            granted = tailscale.grant_and_autostart(adb)
            if not all(granted.values()):
                res.problems.append(f"Tailscale auto-start incomplete: {granted}")
            res.changes.append("Tailscale auto-start ensured")
        if spec.tune:
            bad = [k for k, ok in tune.apply(adb).items() if not ok]
            res.changes.append("server settings applied")
            if bad:
                res.problems.append(f"settings not applied: {bad}")
        if removals:
            out = debloat.apply(adb, removals, log_dir / f"removed-apps-{spec.name}.json")
            failed = [p for p, r in out.items() if r != "Success"]
            res.changes.append(f"removed {len(removals) - len(failed)} apps")
            if failed:
                res.problems.append(f"could not remove {failed}")

        res.problems += health.check(adb).problems or []
        write_state(adb, spec, current_commit())
        res.status = "applied"
    except (AdbError, OSError, RuntimeError, ValueError) as exc:
        res.status = "failed"
        res.problems.append(str(exc))
    return res
