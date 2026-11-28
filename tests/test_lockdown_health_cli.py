import json

import pytest

from tvbox_router import cli, health, lockdown
from tvbox_router.adb import Adb

PUB = "QAAAA" + "B" * 600 + "= user@pc\n"


@pytest.fixture
def pubkey(tmp_path):
    p = tmp_path / "adbkey.pub"
    p.write_text(PUB, encoding="utf-8")
    return p


def test_validate_pubkey():
    assert lockdown.validate_pubkey(PUB).startswith("QAAAA")
    with pytest.raises(lockdown.LockdownError):
        lockdown.validate_pubkey("-----BEGIN PRIVATE KEY-----")


def test_enable_script_adds_key_before_flipping_prop():
    s = lockdown.build_enable_script("/system/etc/prop.default")
    assert s.index("adb_keys") < s.index("ro.adb.secure=1")
    assert 'cp -p "$P" "$P.bak"' in s  # backup kept
    assert s.startswith("set -e")


def test_enable_happy_path(adb, box, pubkey):
    lockdown.enable(adb, pubkey)
    assert box.pushed["/data/local/tmp/tvbox_pc.pub"] == PUB
    assert box.props["ro.adb.secure"] == "1"
    assert PUB.split()[0] in box.adb_keys


def test_enable_refuses_without_root(adb, box, pubkey):
    box.root = False
    with pytest.raises(lockdown.LockdownError, match="root"):
        lockdown.enable(adb, pubkey)
    assert box.scripts == []


def test_enable_refuses_readonly_system(adb, box, pubkey):
    box.root_rw = False
    with pytest.raises(lockdown.LockdownError, match="read-only"):
        lockdown.enable(adb, pubkey)
    assert box.scripts == []


def test_enable_rejects_private_key_file(adb, box, tmp_path):
    bad = tmp_path / "adbkey"
    bad.write_text("-----BEGIN PRIVATE KEY-----\nabc\n", encoding="utf-8")
    with pytest.raises(lockdown.LockdownError):
        lockdown.enable(adb, bad)
    assert box.pushed == {}  # private key never leaves the PC


def test_health_reports_problems(adb, box):
    h = health.check(adb)
    assert h.reachable and h.tailscale_ip == "100.101.102.103"
    assert not h.ok
    assert any("always-on" in p for p in h.problems)
    assert any("unauthenticated" in p for p in h.problems)


def test_health_all_good(adb, box):
    box.settings["secure/always_on_vpn_app"] = "com.tailscale.ipn"
    box.props["ro.adb.secure"] = "1"
    h = health.check(adb)
    assert h.ok, h.problems


def test_health_unauthorized(adb, box):
    box.state = "unauthorized"
    h = health.check(adb)
    assert not h.reachable and "unauthorized" in h.problems[0]


# -- CLI -------------------------------------------------------------------
def run(box, argv, capsys):
    code = cli.main(["--serial", "10.0.0.2:5555", *argv],
                    adb_factory=lambda ns: Adb(serial=ns.serial, runner=box))
    return code, capsys.readouterr()


def test_cli_debloat_is_dry_run_by_default(box, capsys):
    code, out = run(box, ["debloat"], capsys)
    assert code == 0 and "dry run" in out.out
    assert not any("uninstall" in s for s in box.shells)


def test_cli_debloat_apply(box, capsys, tmp_path):
    log = tmp_path / "r.json"
    code, out = run(box, ["debloat", "--apply", "--keep", "org.xbmc.kodi", "--log", str(log)], capsys)
    assert code == 0
    assert "org.xbmc.kodi" in box.packages
    assert "com.google.android.youtube" not in box.packages
    assert "com.tailscale.ipn" in box.packages


def test_cli_info_json(box, capsys):
    code, out = run(box, ["--json", "info"], capsys)
    assert code == 0 and json.loads(out.out)["model"] == "TX6 mini"


def test_cli_health_exit_code(box, capsys):
    code, _ = run(box, ["health"], capsys)
    assert code == 1


def test_cli_missing_serial(capsys, monkeypatch):
    monkeypatch.delenv("TVBOX_SERIAL", raising=False)
    assert cli.main(["info"]) == 2
    assert "serial" in capsys.readouterr().err


def test_cli_approve_without_key(capsys, monkeypatch):
    monkeypatch.delenv("TS_API_KEY", raising=False)
    assert cli.main(["approve", "--hostname", "x"]) == 2
    assert "TS_API_KEY" in capsys.readouterr().err


def test_cli_restore_needs_input(box, capsys):
    code, out = run(box, ["restore"], capsys)
    assert code == 2


def test_cli_subnets(box, capsys):
    code, out = run(box, ["subnets"], capsys)
    assert code == 0 and "192.168.1.0/24" in out.out


def test_add_key_appends_without_touching_adb_secure(adb, box, pubkey):
    out = lockdown.add_key(adb, pubkey)
    assert "OK" in out
    script = box.scripts[-1]
    assert "ro.adb.secure" not in script and "ADDED" in script
    assert box.props["ro.adb.secure"] == "0"


def test_add_key_needs_root(adb, box, pubkey):
    box.root = False
    with pytest.raises(lockdown.LockdownError, match="root"):
        lockdown.add_key(adb, pubkey)


def test_add_key_rejects_private_key(adb, box, tmp_path):
    bad = tmp_path / "adbkey"
    bad.write_text("-----BEGIN PRIVATE KEY-----\nabc\n", encoding="utf-8")
    with pytest.raises(lockdown.LockdownError):
        lockdown.add_key(adb, bad)
    assert box.pushed == {}


def test_pubkey_comment_with_space_is_accepted():
    """Regression: Windows usernames with spaces ('user@IT Manager') were rejected."""
    key = "QAAAA" + "B" * 600 + "= user@IT Manager\n"
    assert lockdown.validate_pubkey(key).endswith("IT Manager")
