"""Reversible removal of unneeded apps (``pm uninstall -k --user 0``)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from .adb import Adb

# Never removed, even if requested: removing these can brick the UI,
# break networking/VPN, or stop Tailscale from updating.
PROTECTED_EXACT = frozenset({
    "android",
    "com.tailscale.ipn",
    "com.android.systemui",
    "com.android.settings",
    "com.android.tv.settings",
    "com.android.shell",
    "com.android.packageinstaller",
    "com.android.vpndialogs",
    "com.android.inputmethod.latin",
    "com.android.webview",
    "com.android.chrome",
    "com.android.vending",
    "com.google.android.gms",
    "com.google.android.gsf",
    "com.android.bluetooth",
    "com.android.keychain",
    "com.android.certinstaller",
    "com.android.captiveportallogin",
    "com.android.externalstorage",
    "com.android.documentsui",
    "com.android.location.fused",
    "com.android.se",
    "com.android.inputdevices",
})
PROTECTED_PREFIXES = ("com.android.providers.", "android.ext.", "com.google.android.ext.")
PROTECTED_SUBSTRINGS = ("launcher", "setmac")  # home screen; vendor MAC-address setter

# Bloat seen on Allwinner/Amlogic Android TV boxes. Missing ones are skipped.
DEFAULT_REMOVE = (
    # media / store apps
    "com.google.android.youtube", "com.google.android.youtube.tv", "cm.aptoidetv.pt",
    "com.google.android.apps.bard", "com.ionitech.airscreen", "org.xbmc.kodi",
    "org.videolan.vlc", "com.google.android.googlequicksearchbox",
    "com.android.music", "com.android.gallery3d", "com.android.camera2",
    # vendor tools
    "com.softwinner.TvdVideo", "com.softwinner.miracastReceiver", "com.softwinner.dragonbox",
    "com.softwinner.agingdragonbox", "com.softwinner.TvdFileManager", "com.droidlogic.otaupgrade",
    # misc system extras
    "com.android.dreams.basic", "com.android.wallpapercropper", "com.android.printspooler",
    "com.google.android.feedback", "com.google.android.tts", "com.google.android.apps.restore",
    "com.google.android.partnersetup", "com.google.android.carriersetup",
    "com.google.android.syncadapters.calendar",
)


def is_protected(pkg: str) -> bool:
    return (
        pkg in PROTECTED_EXACT
        or pkg.startswith(PROTECTED_PREFIXES)
        or any(s in pkg.lower() for s in PROTECTED_SUBSTRINGS)
    )


def parse_package_list(text: str) -> set[str]:
    return {ln.split(":", 1)[1].strip() for ln in text.splitlines() if ln.startswith("package:")}


@dataclass(frozen=True)
class Plan:
    remove: list[str]
    skipped_protected: list[str]
    not_installed: list[str]


def plan(installed: set[str], wanted: list[str] | tuple[str, ...], keep: set[str] = frozenset()) -> Plan:
    remove, prot, missing = [], [], []
    for pkg in wanted:
        if pkg in keep:
            continue
        if is_protected(pkg):
            prot.append(pkg)
        elif pkg not in installed:
            missing.append(pkg)
        else:
            remove.append(pkg)
    return Plan(remove, prot, missing)


def installed_packages(adb: Adb) -> set[str]:
    return parse_package_list(adb.shell("pm list packages"))


def apply(adb: Adb, pkgs: list[str], log_path: Path | None = None) -> dict[str, str]:
    """Uninstall for user 0 keeping data; write a JSON restore log."""
    results: dict[str, str] = {}
    for pkg in pkgs:
        if is_protected(pkg):  # defence in depth
            results[pkg] = "refused (protected)"
            continue
        results[pkg] = adb.shell(f"pm uninstall -k --user 0 {pkg}", check=False).strip()
    if log_path is not None:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_path.write_text(json.dumps({
            "serial": adb.serial,
            "time": datetime.now(timezone.utc).isoformat(),
            "removed": [p for p, r in results.items() if r == "Success"],
            "results": results,
        }, indent=2), encoding="utf-8")
    return results


def restore(adb: Adb, pkgs: list[str]) -> dict[str, str]:
    return {p: adb.shell(f"cmd package install-existing {p}", check=False).strip() for p in pkgs}


def load_log(path: Path) -> list[str]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return list(data["removed"])
