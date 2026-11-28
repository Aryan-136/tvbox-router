"""Install and configure the Tailscale Android app over adb."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

from .adb import Adb, AdbError
from .http import Http

PKG = "com.tailscale.ipn"
PKGS_URL = "https://pkgs.tailscale.com/stable/"
APK_RE = re.compile(r"tailscale-android-universal-(\d+(?:\.\d+)+)\.apk")
LOGIN_RE = re.compile(r"https://login\.tailscale\.com/a/[A-Za-z0-9]+|login\.tailscale\.com/a/[A-Za-z0-9]+")


class ChecksumError(RuntimeError):
    pass


def _version_key(v: str) -> tuple[int, ...]:
    return tuple(int(x) for x in v.split("."))


def latest_apk_name(index_html: str) -> str:
    versions = sorted(set(APK_RE.findall(index_html)), key=_version_key)
    if not versions:
        raise RuntimeError("no Android APK found on pkgs.tailscale.com")
    return f"tailscale-android-universal-{versions[-1]}.apk"


def download_apk(http: Http, dest_dir: Path) -> Path:
    """Download the newest universal APK and verify its published SHA-256."""
    name = latest_apk_name(http.get_bytes(PKGS_URL).decode("utf-8", "replace"))
    url = PKGS_URL + name
    data = http.get_bytes(url)
    expected = http.get_bytes(url + ".sha256").decode().split()[0].strip().lower()
    actual = hashlib.sha256(data).hexdigest()
    if actual != expected:
        raise ChecksumError(f"SHA-256 mismatch for {name}: got {actual}, expected {expected}")
    dest_dir.mkdir(parents=True, exist_ok=True)
    path = dest_dir / name
    path.write_bytes(data)
    return path


def is_installed(adb: Adb) -> bool:
    return f"package:{PKG}" in adb.shell(f"pm list packages {PKG}", check=False)


def grant_and_autostart(adb: Adb) -> dict[str, bool]:
    """Pre-grant VPN consent, exempt from Doze, make it the always-on VPN."""
    adb.shell(f"appops set {PKG} ACTIVATE_VPN allow")
    adb.shell(f"dumpsys deviceidle whitelist +{PKG}", check=False)
    adb.shell(f"settings put secure always_on_vpn_app {PKG}")
    adb.shell("settings put secure always_on_vpn_lockdown 0")
    return {
        "vpn_consent": "allow" in adb.shell(f"appops get {PKG} ACTIVATE_VPN", check=False),
        "always_on": adb.shell("settings get secure always_on_vpn_app").strip() == PKG,
    }


def launch(adb: Adb) -> None:
    adb.shell(f"monkey -p {PKG} -c android.intent.category.LAUNCHER 1", check=False)


def find_login_url(logcat: str) -> str | None:
    found = LOGIN_RE.findall(logcat)
    if not found:
        return None
    url = found[-1]
    return url if url.startswith("https://") else "https://" + url


def login_url(adb: Adb) -> str | None:
    return find_login_url(adb.shell("logcat -d", check=False, timeout=120))


def install(adb: Adb, apk: Path) -> None:
    if not apk.is_file():
        raise AdbError(f"APK not found: {apk}")
    adb.install(str(apk))
