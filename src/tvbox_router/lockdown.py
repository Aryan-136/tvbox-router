"""Turn on adb RSA-key authentication on rooted (userdebug) firmware.

Order matters: the PC's public key is installed *before* auth is switched on,
so the operator is never locked out. A backup of the prop file is kept.
"""

from __future__ import annotations

import re
from pathlib import Path

from .adb import Adb, AdbError

KEYS = "/data/misc/adb/adb_keys"
PROP_CANDIDATES = ("/system/etc/prop.default", "/default.prop", "/vendor/default.prop")
REMOTE_PUB = "/data/local/tmp/tvbox_pc.pub"
PUBKEY_RE = re.compile(r"^[A-Za-z0-9+/=]{100,}(?:[ \t][^\r\n]*)?$")  # comment may contain spaces


class LockdownError(RuntimeError):
    pass


def default_pubkey() -> Path:
    return Path.home() / ".android" / "adbkey.pub"


def validate_pubkey(text: str) -> str:
    key = text.strip()
    if not PUBKEY_RE.match(key):
        raise LockdownError("not an adb public key (expected adbkey.pub contents)")
    return key


def build_enable_script(prop_path: str) -> str:
    """Root shell script: add key if absent, fix perms, back up + flip prop."""
    return "\n".join([
        "set -e",
        f"PUB={REMOTE_PUB}; K={KEYS}; P={prop_path}",
        '[ -s "$PUB" ] || { echo "ERR empty key"; exit 1; }',
        'touch "$K"',
        'grep -qF "$(cat "$PUB")" "$K" || { cat "$PUB" >> "$K"; echo >> "$K"; }',
        'chown system:shell "$K"; chmod 640 "$K"; restorecon "$K" 2>/dev/null || true',
        '[ -f "$P.bak" ] || cp -p "$P" "$P.bak"',
        "sed -i 's/^ro.adb.secure=.*/ro.adb.secure=1/' \"$P\"",
        "grep -q '^ro.adb.secure=1' \"$P\" || echo 'ro.adb.secure=1' >> \"$P\"",
        'rm -f "$PUB"; sync',
        'echo "OK keys=$(wc -l < "$K")"',
    ])


def build_add_key_script() -> str:
    """Root shell script: authorize one more public key; doesn't touch ro.adb.secure."""
    return "\n".join([
        "set -e",
        f"PUB={REMOTE_PUB}; K={KEYS}",
        '[ -s "$PUB" ] || { echo "ERR empty key"; exit 1; }',
        'touch "$K"',
        'if grep -qF "$(cat "$PUB")" "$K"; then echo ALREADY;',
        'else cat "$PUB" >> "$K"; echo >> "$K"; echo ADDED; fi',
        'chown system:shell "$K"; chmod 640 "$K"; restorecon "$K" 2>/dev/null || true',
        'rm -f "$PUB"; sync',
        'echo "OK keys=$(grep -c . "$K")"',
    ])


def add_key(adb: Adb, pubkey: Path) -> str:
    """Authorize another PC / CI runner. Works whether or not auth is already on."""
    key = validate_pubkey(pubkey.read_text(encoding="utf-8"))
    if not adb.has_root():
        raise LockdownError("root (su) is not available; cannot edit adb_keys")
    adb.push(str(pubkey), REMOTE_PUB)
    out = adb.run_root_script(build_add_key_script())
    if "OK" not in out or key.split()[0] not in adb.root_shell(f"cat {KEYS}"):
        raise LockdownError(f"adding key failed: {out.strip()}")
    return out.strip()


def build_disable_script(prop_path: str) -> str:
    return "\n".join([
        "set -e",
        f"P={prop_path}",
        "sed -i 's/^ro.adb.secure=.*/ro.adb.secure=0/' \"$P\"",
        "sync",
        "echo OK",
    ])


def find_prop_file(adb: Adb) -> str:
    for p in PROP_CANDIDATES:
        if "ro.adb.secure" in adb.root_shell(f"grep -s ro.adb.secure {p} || true", check=False):
            return p
    raise LockdownError("ro.adb.secure not found in a writable prop file")


def _require_writable_root(adb: Adb) -> None:
    if not adb.has_root():
        raise LockdownError("root (su) is not available; key auth needs a userdebug/rooted firmware")
    mounts = adb.shell("mount", check=False)
    if not re.search(r" on / type \S+ \(rw", mounts) and not re.search(r" on /system type \S+ \(rw", mounts):
        raise LockdownError("system partition is read-only; refusing to modify it")


def enable(adb: Adb, pubkey: Path) -> str:
    key = validate_pubkey(pubkey.read_text(encoding="utf-8"))
    _require_writable_root(adb)
    prop = find_prop_file(adb)
    adb.push(str(pubkey), REMOTE_PUB)
    out = adb.run_root_script(build_enable_script(prop))
    if "OK" not in out:
        raise LockdownError(f"enable script failed: {out.strip()}")
    if key.split()[0] not in adb.root_shell(f"cat {KEYS}"):
        raise AdbError("key not present after install; NOT rebooting")
    return out.strip()


def disable(adb: Adb) -> str:
    _require_writable_root(adb)
    return adb.run_root_script(build_disable_script(find_prop_file(adb))).strip()
