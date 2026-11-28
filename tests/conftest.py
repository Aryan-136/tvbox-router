from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

import pytest

from tvbox_router.adb import Adb, CommandResult

MEMINFO = "MemTotal:        2027412 kB\nMemFree:          100000 kB\nMemAvailable:     515000 kB\n"
IP_ROUTE = "192.168.1.0/24 dev wlan0 proto kernel scope link src 192.168.1.50 \n"
IP_ADDR = (
    "2: wlan0    inet 192.168.1.50/24 brd 192.168.1.255 scope global wlan0\n"
    "13: tun1    inet 100.101.102.103/32 scope global tun1\n"
)
BOX_ARP = (
    "IP address       HW type     Flags       HW address            Mask     Device\n"
    "192.168.1.1      0x1         0x2         aa:bb:cc:00:00:01     *        wlan0\n"
    "192.168.1.244    0x1         0x2         aa:bb:cc:00:02:44     *        wlan0\n"
    "192.168.1.77     0x1         0x0         00:00:00:00:00:00     *        wlan0\n"
)
PROPS = {
    "ro.product.model": "TX6 mini", "ro.build.version.release": "9", "ro.build.version.sdk": "28",
    "ro.hardware": "sun50iw6p1", "ro.product.cpu.abilist": "armeabi-v7a,armeabi",
    "ro.build.type": "userdebug", "ro.adb.secure": "0",
}
PACKAGES = [
    "com.tailscale.ipn", "org.xbmc.kodi", "com.google.android.youtube", "com.android.settings",
    "com.oranth.tvlauncher", "com.oranth.setmac", "com.android.music", "com.android.vending",
]


@dataclass
class FakeBox:
    """Simulates adb + a TV box. Records every shell command."""

    props: dict[str, str] = field(default_factory=lambda: dict(PROPS))
    packages: list[str] = field(default_factory=lambda: list(PACKAGES))
    settings: dict[str, str] = field(default_factory=dict)
    root: bool = True
    root_rw: bool = True
    state: str = "device"
    connect_ok: bool = True
    logcat: str = ""
    adb_keys: str = ""
    calls: list[list[str]] = field(default_factory=list)
    shells: list[str] = field(default_factory=list)
    pushed: dict[str, str] = field(default_factory=dict)
    scripts: list[str] = field(default_factory=list)

    def __call__(self, argv: Sequence[str], timeout: float) -> CommandResult:
        argv = list(argv)
        self.calls.append(argv)
        args = argv[3:] if len(argv) > 2 and argv[1] == "-s" else argv[1:]
        verb = args[0]
        if verb == "connect":
            return CommandResult(0, "connected to x\n" if self.connect_ok else "failed\n", "")
        if verb == "get-state":
            return CommandResult(0, self.state + "\n", "")
        if verb == "push":
            with open(args[1], encoding="utf-8") as fh:
                self.pushed[args[2]] = fh.read()
            return CommandResult(0, "1 file pushed\n", "")
        if verb == "install":
            self.packages.append("com.tailscale.ipn")
            return CommandResult(0, "Performing Streamed Install\nSuccess\n", "")
        if verb == "reboot":
            return CommandResult(0, "", "")
        if verb == "shell":
            self.shells.append(args[1])
            return CommandResult(0, self.shell(args[1]), "")
        return CommandResult(1, "", f"unknown {verb}")

    def shell(self, cmd: str) -> str:  # noqa: C901 - simple dispatcher
        if m := re.fullmatch(r"getprop '?([\w.]+)'?", cmd):
            return self.props.get(m.group(1), "") + "\n"
        if cmd == "cat /proc/meminfo":
            return MEMINFO
        if cmd == "cat /proc/uptime":
            return "1234.5 999.0\n"
        if cmd == "ip route":
            return IP_ROUTE
        if cmd == "ip -o addr":
            return IP_ADDR
        if cmd == "su 0 id":
            return "uid=0(root) gid=0(root)\n" if self.root else "su: not found\n"
        if cmd == "mount":
            return f"/dev/root on / type ext4 ({'rw' if self.root_rw else 'ro'},seclabel)\n"
        if cmd.startswith("pm list packages"):
            flt = cmd.split()[3] if len(cmd.split()) > 3 else ""
            return "".join(f"package:{p}\n" for p in self.packages if flt in p)
        if m := re.fullmatch(r"pm uninstall -k --user 0 (\S+)", cmd):
            if m.group(1) in self.packages:
                self.packages.remove(m.group(1))
                return "Success\n"
            return "Failure [not installed for 0]\n"
        if m := re.fullmatch(r"cmd package install-existing (\S+)", cmd):
            self.packages.append(m.group(1))
            return f"Package {m.group(1)} installed for user: 0\n"
        if m := re.fullmatch(r"settings put (\w+) (\S+) (\S+)", cmd):
            self.settings[f"{m.group(1)}/{m.group(2)}"] = m.group(3)
            return ""
        if m := re.fullmatch(r"settings get (\w+) (\S+)", cmd):
            return self.settings.get(f"{m.group(1)}/{m.group(2)}", "null") + "\n"
        if cmd.startswith("appops get"):
            return "ACTIVATE_VPN: allow\n"
        if cmd == "logcat -d":
            return self.logcat
        if cmd.startswith("su 0 sh /data/local/tmp/tvbox_script.sh"):
            script = self.pushed["/data/local/tmp/tvbox_script.sh"]
            self.scripts.append(script)
            if "echo ADDED" in script:
                self.adb_keys += self.pushed.get("/data/local/tmp/tvbox_pc.pub", "")
                return "ADDED\nOK keys=2\n"
            if "ro.adb.secure=1" in script and "tvbox_pc.pub" in script:
                self.adb_keys += self.pushed.get("/data/local/tmp/tvbox_pc.pub", "")
                self.props["ro.adb.secure"] = "1"
            if m := re.search(r"ip neigh replace (\S+) lladdr (\S+) dev (\S+)", script):
                ip, mac, dev = m.groups()
                return f"{ip} dev {dev} lladdr {mac} PERMANENT\n"
            if "ip neigh del" in script:
                return "UNPINNED\n"
            return "OK keys=1\n"
        if m := re.fullmatch(r"ip route get (\S+)", cmd):
            return f"{m.group(1)} dev wlan0 src 192.168.1.50 uid 0\n"
        if cmd.startswith("for i in "):
            return BOX_ARP
        if m := re.fullmatch(r"cat (\S+) 2>/dev/null", cmd):
            return self.pushed.get(m.group(1), "")
        if cmd.startswith("su 0 sh -c"):
            inner = cmd[len("su 0 sh -c "):].strip("'")
            if inner.startswith("grep -s ro.adb.secure /system/etc/prop.default"):
                return f"ro.adb.secure={self.props['ro.adb.secure']}\n"
            if inner.startswith("cat /data/misc/adb/adb_keys"):
                return self.adb_keys
            return ""
        return ""


@pytest.fixture
def box() -> FakeBox:
    return FakeBox()


@pytest.fixture
def adb(box: FakeBox) -> Adb:
    return Adb(serial="10.0.0.2:5555", adb_path="adb", runner=box)


class FakeHttp:
    def __init__(self, files: dict[str, bytes] | None = None,
                 api: dict[tuple[str, str], Any] | None = None) -> None:
        self.files = files or {}
        self.api = api or {}
        self.requests: list[tuple[str, str, Any, dict[str, str]]] = []

    def get_bytes(self, url: str, headers: dict[str, str] | None = None) -> bytes:
        return self.files[url]

    def request_json(self, method: str, url: str, headers: dict[str, str] | None = None,
                     body: Any = None) -> Any:
        self.requests.append((method, url, body, headers or {}))
        val = self.api[(method, url.split("/api/v2", 1)[1])]
        return val(body) if callable(val) else val
