import hashlib

import pytest

from tvbox_router import tailscale
from tvbox_router.tailscale_api import ApiKeyMissing, TailscaleAPI, api_key_from_env

from .conftest import FakeHttp

INDEX = (b'<a href="tailscale-android-universal-1.98.0.apk">x</a>'
         b'<a href="tailscale-android-universal-1.104.7.apk">y</a>'
         b'<a href="tailscale-android-universal-1.104.10.apk">z</a>')


def test_latest_apk_uses_numeric_version_order():
    assert tailscale.latest_apk_name(INDEX.decode()) == "tailscale-android-universal-1.104.10.apk"


def test_latest_apk_none_found():
    with pytest.raises(RuntimeError):
        tailscale.latest_apk_name("<html></html>")


def _apk_http(data: bytes, sha: str) -> FakeHttp:
    url = tailscale.PKGS_URL + "tailscale-android-universal-1.104.10.apk"
    return FakeHttp(files={tailscale.PKGS_URL: INDEX, url: data, url + ".sha256": sha.encode()})


def test_download_verifies_checksum(tmp_path):
    data = b"apk-bytes"
    path = tailscale.download_apk(_apk_http(data, hashlib.sha256(data).hexdigest() + "  f.apk\n"), tmp_path)
    assert path.read_bytes() == data


def test_download_rejects_bad_checksum(tmp_path):
    with pytest.raises(tailscale.ChecksumError):
        tailscale.download_apk(_apk_http(b"evil", "0" * 64), tmp_path)
    assert not list(tmp_path.iterdir())  # nothing written


def test_grant_and_autostart(adb, box):
    res = tailscale.grant_and_autostart(adb)
    assert res == {"vpn_consent": True, "always_on": True}
    assert "appops set com.tailscale.ipn ACTIVATE_VPN allow" in box.shells
    assert box.settings["secure/always_on_vpn_lockdown"] == "0"


def test_find_login_url():
    log = "I/x: open login.tailscale.com/a/abc123 \nI/x: https://login.tailscale.com/a/zzz999"
    assert tailscale.find_login_url(log) == "https://login.tailscale.com/a/zzz999"
    assert tailscale.find_login_url("nothing") is None


def test_install_missing_apk(adb, tmp_path):
    from tvbox_router.adb import AdbError
    with pytest.raises(AdbError):
        tailscale.install(adb, tmp_path / "nope.apk")


# -- API -------------------------------------------------------------------
def _api_http(other_routes: list[str]) -> FakeHttp:
    state = {"enabled": [], "expiry": False}

    def set_routes(body):
        state["enabled"] = body["routes"]
        return {"advertisedRoutes": ["192.168.1.0/24"], "enabledRoutes": body["routes"]}

    def set_key(body):
        state["expiry"] = body["keyExpiryDisabled"]
        return {}

    return FakeHttp(api={
        ("GET", "/tailnet/-/devices"): {"devices": [
            {"id": "1", "hostname": "tx6-mini", "name": "tx6-mini.tail.ts.net"},
            {"id": "2", "hostname": "nas", "name": "nas.tail.ts.net"},
        ]},
        ("GET", "/device/1/routes"): lambda _b: {"advertisedRoutes": ["192.168.1.0/24"],
                                                "enabledRoutes": state["enabled"]},
        ("GET", "/device/2/routes"): {"advertisedRoutes": other_routes, "enabledRoutes": other_routes},
        ("POST", "/device/1/routes"): set_routes,
        ("POST", "/device/1/key"): set_key,
        ("GET", "/device/1"): lambda _b: {"keyExpiryDisabled": state["expiry"]},
    })


def test_approve_enables_routes_and_disables_expiry():
    http = _api_http(["10.0.0.0/24", "0.0.0.0/0"])
    res = TailscaleAPI(http, "tskey-api-test").approve("tx6-mini")
    assert res["enabled_routes"] == ["192.168.1.0/24"]
    assert res["key_expiry_disabled"] is True
    assert res["overlaps"] == []  # exit-node route ignored
    assert all(h["Authorization"] == "Bearer tskey-api-test" for *_x, h in http.requests)


def test_approve_reports_overlap():
    res = TailscaleAPI(_api_http(["192.168.0.0/16"]), "k").approve("tx6-mini")
    assert res["overlaps"] == [
        {"device": "nas", "route": "192.168.0.0/16", "conflicts_with": "192.168.1.0/24"},
    ]


def test_approve_rejects_unadvertised_route():
    with pytest.raises(ValueError):
        TailscaleAPI(_api_http([]), "k").approve("tx6-mini", ["10.9.9.0/24"])


def test_unknown_device():
    with pytest.raises(LookupError):
        TailscaleAPI(_api_http([]), "k").approve("ghost")


def test_api_key_only_from_env(monkeypatch):
    monkeypatch.delenv("TS_API_KEY", raising=False)
    with pytest.raises(ApiKeyMissing):
        api_key_from_env()
    monkeypatch.setenv("TS_API_KEY", " tskey-api-x ")
    assert api_key_from_env() == "tskey-api-x"
