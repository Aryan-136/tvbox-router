import json
import socket

import pytest

from tvbox_router import cli, wol
from tvbox_router.adb import Adb

MAC = "AA-BB-CC-00-02-44"


@pytest.mark.parametrize("raw", ["aa:bb:cc:00:02:44", "AA-BB-CC-00-02-44", "aabb.cc00.0244", "aabbcc000244"])
def test_parse_mac_formats(raw):
    assert wol.parse_mac(raw) == "aa:bb:cc:00:02:44"


@pytest.mark.parametrize("raw", ["", "aa:bb:cc", "zz:bb:cc:00:02:44", "192.168.1.244"])
def test_parse_mac_invalid(raw):
    with pytest.raises(wol.WolError):
        wol.parse_mac(raw)


def test_magic_packet_layout():
    pkt = wol.magic_packet(MAC)
    assert len(pkt) == 102
    assert pkt[:6] == b"\xff" * 6
    assert pkt[6:12] == bytes.fromhex("aabbcc000244")
    assert pkt[6:] == bytes.fromhex("aabbcc000244") * 16


def test_send_local_delivers_real_udp_packet():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as rx:
        rx.bind(("127.0.0.1", 0))
        rx.settimeout(2)
        port = rx.getsockname()[1]
        sent = wol.send_local(MAC, broadcast="", ip="127.0.0.1", port=port)
        data, _ = rx.recvfrom(200)
    assert sent == [f"127.0.0.1:{port}"]
    assert data == wol.magic_packet(MAC)


def test_pin_and_unpin_scripts():
    s = wol.build_pin_script(MAC, "192.168.1.244", "wlan0")
    assert s.startswith("ip neigh replace 192.168.1.244 lladdr aa:bb:cc:00:02:44 dev wlan0 nud permanent")
    assert wol.build_unpin_script("192.168.1.244", "wlan0").startswith("ip neigh del 192.168.1.244 dev wlan0")


@pytest.mark.parametrize("bad_ip", ["192.168.1.244; reboot", "$(id)", "not-an-ip"])
def test_scripts_reject_shell_injection_in_ip(bad_ip):
    with pytest.raises(ValueError):
        wol.build_pin_script(MAC, bad_ip, "wlan0")
    with pytest.raises(ValueError):
        wol.build_unpin_script(bad_ip, "wlan0")


def test_send_via_box_pins_sends_then_unpins(adb, box, monkeypatch):
    monkeypatch.setattr(wol, "send_local", lambda mac, broadcast, ip, port: [f"{ip}:{port}"])
    res = wol.send_via_box(adb, MAC, "192.168.1.244", gap_s=0)
    assert res == {"iface": "wlan0", "mac_pinned_on_box": True,
                   "sent_from_pc": ["192.168.1.244:9"] * 3, "unpinned": True}
    assert "ip neigh replace" in box.scripts[0] and "ip neigh del" in box.scripts[-1]


def test_send_via_box_unpins_even_if_send_fails(adb, box, monkeypatch):
    def boom(**kw):
        raise OSError("network down")

    monkeypatch.setattr(wol, "send_local", lambda mac, broadcast, ip, port: boom())
    with pytest.raises(OSError):
        wol.send_via_box(adb, MAC, "192.168.1.244", gap_s=0)
    assert "ip neigh del" in box.scripts[-1]


def test_send_via_box_needs_root(adb, box):
    box.root = False
    with pytest.raises(wol.WolError, match="root"):
        wol.send_via_box(adb, MAC, "192.168.1.244")


def _inventory(tmp_path):
    inv = tmp_path / "latest.json"
    inv.write_text(json.dumps({"hosts": [
        {"ip": "192.168.1.244", "hostname": "acct-pc", "mac": "aa:bb:cc:00:02:44"},
        {"ip": "192.168.1.9", "hostname": None, "mac": None},
    ]}), encoding="utf-8")
    return inv


def test_resolve_by_ip_hostname_or_mac(tmp_path):
    inv = _inventory(tmp_path)
    assert wol.resolve("192.168.1.244", inv) == ("aa:bb:cc:00:02:44", "192.168.1.244")
    assert wol.resolve("acct-pc", inv) == ("aa:bb:cc:00:02:44", "192.168.1.244")
    assert wol.resolve(MAC, None) == ("aa:bb:cc:00:02:44", None)
    with pytest.raises(wol.WolError):
        wol.resolve("192.168.1.9", inv)  # known host but no MAC
    with pytest.raises(wol.WolError):
        wol.resolve("192.168.1.244", tmp_path / "missing.json")


def test_cli_wol_auto_uses_box_when_serial_given(box, tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(wol, "send_local", lambda mac, broadcast, ip, port: [f"{ip}:{port}"])
    code = cli.main(["--serial", "10.0.0.2:5555", "--json", "wol", "192.168.1.244",
                     "--inventory", str(_inventory(tmp_path))],
                    adb_factory=lambda ns: Adb(serial=ns.serial, runner=box))
    out = json.loads(capsys.readouterr().out)
    assert code == 0 and out["via"] == "box" and out["mac"] == "aa:bb:cc:00:02:44"


def test_cli_wol_local_without_serial(tmp_path, capsys, monkeypatch):
    calls = []
    monkeypatch.delenv("TVBOX_SERIAL", raising=False)
    monkeypatch.setattr(wol, "send_local", lambda mac, broadcast, ip, port: calls.append(broadcast) or ["x"])
    code = cli.main(["wol", "acct-pc", "--inventory", str(_inventory(tmp_path))])
    assert code == 0 and calls == ["192.168.1.255"]


def test_cli_discover_end_to_end_localhost(tmp_path, capsys, monkeypatch):
    monkeypatch.delenv("TVBOX_SERIAL", raising=False)
    code = cli.main(["discover", "--no-local", "--no-tailscale", "--target", "127.0.0.1/32",
                     "--ports", "1", "--no-ping", "--no-dns", "--timeout", "0.3", "--out", str(tmp_path)])
    out = capsys.readouterr().out
    assert code == 0
    assert "127.0.0.1/32" in out
    assert (tmp_path / "latest.json").is_file()
    assert len(list(tmp_path.glob("network-*.html"))) == 1


def test_cli_discover_bad_ports(capsys, monkeypatch):
    monkeypatch.delenv("TVBOX_SERIAL", raising=False)
    assert cli.main(["discover", "--ports", "0,99999"]) == 2


def test_cli_output_survives_cp1252_console(tmp_path, monkeypatch):
    """Regression: Windows console (cp1252) crashed printing non-ASCII banners."""
    import io
    import sys

    from tvbox_router import discovery, netscan

    host = netscan.Host(ip="10.1.1.5", subnet="10.1.1.0/24", alive_by=["tcp"], open_ports=[80],
                        services=["HTTP"], banners={"80": "Caméra → 网络"}, kind="Web device",
                        labels=["Web device"])
    res = discovery.DiscoveryResult("a", "b", [netscan.Target("10.1.1.0/24", ["manual"])], [], [host])
    monkeypatch.setattr(discovery, "discover", lambda **kw: res)
    raw = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(raw, encoding="cp1252"))
    monkeypatch.delenv("TVBOX_SERIAL", raising=False)
    code = cli.main(["discover", "--out", str(tmp_path)])
    sys.stdout.flush()
    assert code == 0
    assert b"10.1.1.5" in raw.getvalue()
