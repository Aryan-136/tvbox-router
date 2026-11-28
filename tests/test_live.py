"""Read-only checks against a real box. Skipped unless TVBOX_SERIAL is set.

    TVBOX_SERIAL=100.x.y.z:5555 ADB_PATH=/path/to/adb pytest -m live
"""

import os

import pytest

from tvbox_router import device, health
from tvbox_router.adb import Adb

SERIAL = os.environ.get("TVBOX_SERIAL")
pytestmark = [pytest.mark.live,
              pytest.mark.skipif(not SERIAL, reason="TVBOX_SERIAL not set (no real box)")]


@pytest.fixture(scope="module")
def live_adb() -> Adb:
    a = Adb(serial=SERIAL or "", adb_path=os.environ.get("ADB_PATH", "adb"))
    a.connect()
    return a


def test_live_inspect(live_adb):
    info = device.inspect(live_adb)
    assert info.model
    assert info.mem_total_mb > 0


def test_live_health(live_adb):
    h = health.check(live_adb)
    assert h.reachable
    print(h.as_dict())
    assert h.tailscale_installed
    assert h.tailscale_ip, "Tailscale VPN not up"
    assert h.always_on_vpn
