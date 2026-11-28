import json

import pytest

from tvbox_router import cli, deploy
from tvbox_router.adb import Adb

FLEET = """
[[box]]
name = "hq"
serial = "10.0.0.2:5555"
routes = ["192.168.1.0/24"]
keep = ["org.xbmc.kodi"]

[[box]]
name = "branch"
serial = "10.0.0.3:5555"
routes = ["192.168.20.0/24"]
debloat = false
"""


def test_parse_fleet():
    hq, branch = deploy.parse_fleet(FLEET)
    assert hq.name == "hq" and hq.keep == ["org.xbmc.kodi"] and hq.tune is True
    assert branch.debloat is False


@pytest.mark.parametrize("text,msg", [
    ("", "at least one"),
    ("[[box]]\nname='a'\n", "'serial' is required"),
    ("[[box]]\nname='a'\nserial='x'\ncolour='red'\n", "unknown keys"),
    ("[[box]]\nname='a b'\nserial='x'\n", "invalid name"),
    ("[[box]]\nname='a'\nserial='x'\n[[box]]\nname='a'\nserial='y'\n", "unique"),
    ("[[box]\n", "not valid TOML"),
])
def test_parse_fleet_rejects(text, msg):
    with pytest.raises(deploy.FleetError, match=msg):
        deploy.parse_fleet(text)


def test_parse_fleet_rejects_bad_cidr():
    with pytest.raises(ValueError):
        deploy.parse_fleet("[[box]]\nname='a'\nserial='x'\nroutes=['999.1.1.0/24']\n")


def test_hash_changes_with_spec_but_is_stable():
    a = deploy.parse_fleet(FLEET)[0]
    assert a.config_hash() == deploy.parse_fleet(FLEET)[0].config_hash()
    b = deploy.parse_fleet(FLEET.replace('keep = ["org.xbmc.kodi"]', "keep = []"))[0]
    assert a.config_hash() != b.config_hash()


def spec():
    return deploy.parse_fleet(FLEET)[0]


def test_offline_box_is_skipped(adb, box):
    box.connect_ok = False
    r = deploy.apply_box(adb, spec(), http=None)
    assert r.status == "offline"
    assert not any("settings put" in s for s in box.shells)


def test_unauthorized_box_is_offline(adb, box):
    box.state = "unauthorized"
    assert deploy.apply_box(adb, spec(), http=None).status == "offline"


def test_apply_converges_and_records_state(adb, box, tmp_path):
    r = deploy.apply_box(adb, spec(), http=None, log_dir=tmp_path)
    assert r.status == "applied", r.problems
    assert "org.xbmc.kodi" in box.packages  # kept
    assert "com.google.android.youtube" not in box.packages  # removed
    assert box.settings["global/stay_on_while_plugged_in"] == "7"
    assert box.settings["secure/always_on_vpn_app"] == "com.tailscale.ipn"
    state = json.loads(box.pushed[deploy.STATE_PATH])
    assert state["hash"] == spec().config_hash()


def test_second_run_is_up_to_date_and_changes_nothing(adb, box, tmp_path):
    deploy.apply_box(adb, spec(), http=None, log_dir=tmp_path)
    before = len(box.shells)
    r = deploy.apply_box(adb, spec(), http=None, log_dir=tmp_path)
    assert r.status == "up-to-date"
    assert not any("settings put" in s or "uninstall" in s for s in box.shells[before:])


def test_changed_config_is_reapplied(adb, box, tmp_path):
    deploy.apply_box(adb, spec(), http=None, log_dir=tmp_path)
    changed = deploy.parse_fleet(FLEET.replace('keep = ["org.xbmc.kodi"]', "keep = []"))[0]
    r = deploy.apply_box(adb, changed, http=None, log_dir=tmp_path)
    assert r.status == "applied"
    assert "org.xbmc.kodi" not in box.packages


def test_force_reapplies(adb, box, tmp_path):
    deploy.apply_box(adb, spec(), http=None, log_dir=tmp_path)
    assert deploy.apply_box(adb, spec(), http=None, force=True, log_dir=tmp_path).status == "applied"


def test_dry_run_changes_nothing(adb, box):
    r = deploy.apply_box(adb, spec(), http=None, dry_run=True)
    assert r.status == "would-apply"
    assert any("remove" in c and "com.google.android.youtube" in c for c in r.changes)
    assert not any("settings put" in s or "uninstall" in s for s in box.shells)
    assert deploy.STATE_PATH not in box.pushed


def test_installs_tailscale_when_missing(adb, box, tmp_path, monkeypatch):
    box.packages.remove("com.tailscale.ipn")
    apk = tmp_path / "ts.apk"
    apk.write_bytes(b"x")
    monkeypatch.setattr(deploy.tailscale, "download_apk", lambda http, d: apk)
    r = deploy.apply_box(adb, spec(), http=None, log_dir=tmp_path)
    assert r.status == "applied" and "installed Tailscale" in r.changes
    assert "com.tailscale.ipn" in box.packages


def test_warns_when_box_is_on_unexpected_lan(adb, box, tmp_path):
    other = deploy.parse_fleet(FLEET)[1]  # declares 192.168.20.0/24, box is on 192.168.1.0/24
    r = deploy.apply_box(adb, other, http=None, log_dir=tmp_path)
    assert any("not on" in p for p in r.problems)


def test_failure_is_reported_not_raised(adb, box, monkeypatch):
    def boom(*a, **k):
        raise OSError("disk full")

    monkeypatch.setattr(deploy, "write_state", boom)
    r = deploy.apply_box(adb, spec(), http=None)
    assert r.status == "failed" and "disk full" in r.problems


def test_cli_apply(box, tmp_path, capsys, monkeypatch):
    cfg = tmp_path / "fleet.toml"
    cfg.write_text(FLEET, encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    code = cli.main(["--json", "apply", "--config", str(cfg), "--box", "hq"],
                    adb_factory=lambda ns: Adb(serial=ns.serial, runner=box))
    out = json.loads(capsys.readouterr().out)
    assert code == 0 and [r["box"] for r in out] == ["hq"] and out[0]["status"] == "applied"


def test_cli_apply_offline_exit_codes(box, tmp_path, capsys):
    box.connect_ok = False
    cfg = tmp_path / "fleet.toml"
    cfg.write_text(FLEET, encoding="utf-8")
    argv = ["apply", "--config", str(cfg), "--box", "hq"]
    factory = lambda ns: Adb(serial=ns.serial, runner=box)  # noqa: E731
    assert cli.main(argv, adb_factory=factory) == 0  # offline is not a failure...
    assert cli.main([*argv, "--require-online"], adb_factory=factory) == 1  # ...unless required


def test_cli_apply_missing_config(tmp_path, capsys):
    assert cli.main(["apply", "--config", str(tmp_path / "nope.toml")]) == 2
