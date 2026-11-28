import pytest

from tvbox_router import device
from tvbox_router.adb import Adb, AdbError, CommandResult


def test_empty_serial_rejected():
    with pytest.raises(ValueError):
        Adb(serial="")


def test_every_command_targets_the_serial(adb, box):
    adb.shell("echo hi")
    assert box.calls[-1][:3] == ["adb", "-s", "10.0.0.2:5555"]


def test_root_shell_quotes_command(adb, box):
    adb.root_shell("echo 'a b'; id")
    assert box.shells[-1].startswith("su 0 sh -c ")
    assert "'\"'\"'" in box.shells[-1]  # shlex-quoted single quote


def test_failed_command_raises():
    def runner(argv, timeout):
        return CommandResult(1, "", "boom")

    with pytest.raises(AdbError, match="boom"):
        Adb(serial="x:5555", runner=runner).shell("id")


def test_connect_failure_raises(adb, box):
    box.connect_ok = False
    with pytest.raises(AdbError):
        adb.connect()


def test_usb_serial_skips_connect(box):
    a = Adb(serial="ABC123", runner=box)
    assert a.connect() == "usb"
    assert box.calls == []


def test_run_root_script_pushes_and_cleans_up(adb, box):
    box.pushed.clear()
    adb.run_root_script("echo one\necho two")
    assert box.pushed["/data/local/tmp/tvbox_script.sh"] == "echo one\necho two\n"
    assert box.shells[-1].endswith("rm -f /data/local/tmp/tvbox_script.sh")


@pytest.mark.parametrize("route,expected", [
    ("192.168.1.0/24 dev wlan0 proto kernel scope link src 192.168.1.50", ["192.168.1.0/24"]),
    ("10.10.8.0/24 dev eth0 proto kernel scope link src 10.10.8.5", ["10.10.8.0/24"]),
    ("100.64.0.0/10 dev tun1 scope link", []),
    ("8.8.8.0/24 dev eth0 scope link", []),  # not private
    ("default via 192.168.1.1 dev wlan0", []),
])
def test_parse_lan_subnets(route, expected):
    assert device.parse_lan_subnets(route) == expected


def test_parse_lan_subnets_dedupes_wifi_and_ethernet():
    text = ("192.168.1.0/24 dev eth0 proto kernel scope link src 192.168.1.5\n"
            "192.168.1.0/24 dev wlan0 proto kernel scope link src 192.168.1.6\n")
    assert device.parse_lan_subnets(text) == ["192.168.1.0/24"]


def test_parse_tailscale_ip():
    assert device.parse_tailscale_ip("inet 192.168.1.50/24\ninet 100.101.102.103/32") == "100.101.102.103"
    assert device.parse_tailscale_ip("inet 192.168.1.50/24") is None


def test_parse_meminfo():
    m = device.parse_meminfo("MemTotal:  2048000 kB\nMemAvailable:   512000 kB\n")
    assert m == {"MemTotal": 2000, "MemAvailable": 500}


@pytest.mark.parametrize("a,b,overlap", [
    ("192.168.1.0/24", "192.168.1.0/24", True),
    ("192.168.0.0/16", "192.168.10.0/24", True),
    ("192.168.1.0/24", "192.168.10.0/24", False),
])
def test_subnets_overlap(a, b, overlap):
    assert device.subnets_overlap(a, b) is overlap


def test_inspect(adb):
    info = device.inspect(adb)
    assert info.model == "TX6 mini"
    assert info.root is True
    assert info.adb_secure is False
    assert info.mem_total_mb == 1979
    assert info.lan_subnets == ["192.168.1.0/24"]
    assert info.tailscale_ip == "100.101.102.103"
