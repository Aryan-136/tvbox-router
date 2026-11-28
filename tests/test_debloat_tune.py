import json

import pytest

from tvbox_router import debloat, tune


@pytest.mark.parametrize("pkg", [
    "com.tailscale.ipn", "com.android.settings", "com.android.providers.media",
    "com.oranth.tvlauncher", "com.oranth.setmac", "com.google.android.gms", "android",
])
def test_protected(pkg):
    assert debloat.is_protected(pkg)


def test_default_list_never_contains_protected():
    assert not [p for p in debloat.DEFAULT_REMOVE if debloat.is_protected(p)]


def test_plan_splits_protected_missing_and_keep():
    installed = {"org.xbmc.kodi", "com.android.music", "com.tailscale.ipn"}
    p = debloat.plan(installed, ["org.xbmc.kodi", "com.android.music", "com.tailscale.ipn", "x.y"],
                     keep={"com.android.music"})
    assert p.remove == ["org.xbmc.kodi"]
    assert p.skipped_protected == ["com.tailscale.ipn"]
    assert p.not_installed == ["x.y"]


def test_apply_refuses_protected_even_if_asked(adb, box):
    res = debloat.apply(adb, ["com.tailscale.ipn", "org.xbmc.kodi"])
    assert res["com.tailscale.ipn"] == "refused (protected)"
    assert res["org.xbmc.kodi"] == "Success"
    assert "com.tailscale.ipn" in box.packages
    assert not any("uninstall" in s and "tailscale" in s for s in box.shells)


def test_apply_writes_restore_log_and_restore_round_trip(adb, box, tmp_path):
    log = tmp_path / "removed.json"
    debloat.apply(adb, ["org.xbmc.kodi", "com.android.music"], log)
    data = json.loads(log.read_text(encoding="utf-8"))
    assert data["removed"] == ["org.xbmc.kodi", "com.android.music"]
    assert "org.xbmc.kodi" not in box.packages

    res = debloat.restore(adb, debloat.load_log(log))
    assert all("installed" in v for v in res.values())
    assert "org.xbmc.kodi" in box.packages


def test_uninstall_is_reversible_user0_keep_data(adb, box):
    debloat.apply(adb, ["org.xbmc.kodi"])
    assert "pm uninstall -k --user 0 org.xbmc.kodi" in box.shells


def test_tune_applies_and_verifies_all(adb, box):
    res = tune.apply(adb)
    assert len(res) == len(tune.SERVER_SETTINGS)
    assert all(res.values())
    assert box.settings["global/stay_on_while_plugged_in"] == "7"
    assert box.settings["global/wifi_sleep_policy"] == "2"
