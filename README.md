# tvbox-router

[![CI](https://github.com/Aryan-136/tvbox-router/actions/workflows/ci.yml/badge.svg)](https://github.com/Aryan-136/tvbox-router/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.10%2B-3776AB?logo=python&logoColor=white)
![Platform](https://img.shields.io/badge/platform-Windows%20%7C%20Linux%20%7C%20macOS-555)
![License](https://img.shields.io/badge/license-MIT-green)
![Dependencies](https://img.shields.io/badge/runtime%20deps-0-brightgreen)

Turn a cheap Android TV box into a **plug-and-play remote-access gateway** for an office LAN.

Plug the box into a network, power it on, and every device on that LAN (NAS, FTP server,
printers, CCTV, router admin page…) becomes reachable from anywhere through
[Tailscale](https://tailscale.com). You don't need port forwarding, a static IP, or Linux on the
box. It also works behind CGNAT.

![Architecture](docs/images/architecture.svg)

`tvbox-router` is a small, dependency-free Python CLI. It configures the box over `adb` in
repeatable, tested steps. It can also map every network you can reach and wake PCs in other
offices.

<p align="center">
  <img src="docs/images/report.png" alt="Network discovery report" width="49%">
  <img src="docs/images/terminal.png" alt="health and wol output" width="49%">
</p>
<p align="center"><sub>Screenshots use fictional demo data. Regenerate them with
<code>python scripts/make_demo_assets.py --png</code>.</sub></p>

## Commands

| Step | Command | What it does |
|---|---|---|
| Inspect | `info` | Model, SoC, Android version, root, RAM, LAN subnet, Tailscale IP |
| Clean up | `debloat [--apply]` | Removes bloatware *reversibly* (`pm uninstall -k --user 0`), writes a restore log |
| Undo | `restore --log FILE` | Re-enables everything `debloat` removed |
| Tune | `tune` | Never sleep, Wi-Fi always on, no animations, no screensaver |
| Install | `tailscale-install` | Downloads the latest APK, **verifies SHA-256**, installs it, pre-grants VPN consent, exempts it from Doze, makes it the **always-on VPN** |
| Sign in | `tailscale-login` | Prints the login URL so you can approve the box from your PC |
| Detect | `subnets` | Shows the LAN subnet(s) the box is on |
| Approve | `approve --hostname NAME` | Uses the Tailscale API to enable the routes, **disable key expiry** and warn about overlapping subnets |
| Lock | `lock-adb [--reboot]` | Turns on adb RSA-key authentication (rooted/userdebug firmware) |
| Monitor | `health` | Checks reachability, VPN up, auto-start, adb auth, memory, LAN; exits non-zero on problems |
| Discover | `discover [--open]` | Finds **every reachable network** (the box's LAN, this PC's LANs, all Tailscale subnet routes, plus any `--target`), finds every device on each, identifies FTP / NAS / printer / CCTV / Windows PC / router, and writes HTML + Markdown + JSON reports |
| Wake | `wol <ip\|hostname\|mac>` | Wake-on-LAN. Uses a broadcast on the local LAN, or goes **through the box** to wake PCs in another office |

## Requirements

- An Android TV box running Android 8+, with **ADB debugging** enabled (many boxes ship with network adb on port 5555).
- `adb` ([platform-tools](https://developer.android.com/tools/releases/platform-tools)) on your PC.
- Python 3.10+.
- A Tailscale account.

Tested on a TX6 mini (Allwinner H6, 2 GB RAM, Android 9 userdebug).

## Install

```bash
git clone https://github.com/Aryan-136/tvbox-router.git
cd tvbox-router
python -m venv .venv
. .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
```

## Quick start

```bash
export TVBOX_SERIAL=192.168.1.50:5555          # Windows: $env:TVBOX_SERIAL="192.168.1.50:5555"
export ADB_PATH=/path/to/adb                   # if adb is not on PATH

tvbox-router info
tvbox-router debloat                 # dry run: shows what would be removed
tvbox-router debloat --apply         # removes it, writes removed-apps.json
tvbox-router tune
tvbox-router tailscale-install
tvbox-router tailscale-login         # open the printed URL and sign in
```

Next, on the box, open **Tailscale → Settings → Subnet routing**:

1. Turn **off** *Use Tailscale subnets*. The box is the router, so it must not route its own LAN back through the tunnel.
2. **Add route** with the subnet that `tvbox-router subnets` printed.

Then approve the route from your PC:

```bash
export TS_API_KEY=tskey-api-...      # create in Admin console → Settings → Keys; revoke after use
tvbox-router approve --hostname tx6-mini
```

From now on, use the box's Tailscale IP as the serial (`TVBOX_SERIAL=100.x.y.z:5555`) to manage it from anywhere.

```bash
tvbox-router lock-adb --reboot       # optional, rooted firmware only
tvbox-router health
```

## Network discovery: one command, every network

```bash
tvbox-router discover --open
```

1. **Collects subnets** from four sources, merged and de-duplicated:
   - the box's own LAN, when `--serial` or `TVBOX_SERIAL` is set;
   - this PC's physical adapters (virtual adapters for WSL, Hyper-V, Docker, VPNs and Tailscale are skipped);
   - every approved subnet route in your tailnet (`tailscale status --json`; no API key needed);
   - anything you pass with `--target 10.10.8.0/24` (repeatable).
2. **Finds hosts** by ping and by TCP probes on 31 common ports. Through the box it also learns
   **MAC addresses**: the box pings its whole LAN and reads its ARP table, and this PC's ARP table
   is read too.
3. **Identifies devices** from their ports, HTTP `Server`/`<title>` and service banners:
   CCTV/DVR (RTSP 554, Dahua 37777, XMeye 34567, Hikvision pages), printers (9100/631/515),
   NAS (Synology 5000/5001, NFS, AFP), Windows PCs (RDP or RPC+SMB), SMB shares, FTP, routers,
   SSH, databases, VNC and Android/ADB.
4. **Writes reports** to `reports/`: a self-contained HTML page with one-click links to web UIs
   and FTP, a Markdown table, and JSON. `reports/latest.json` is the inventory that `wol` reads.

Subnets larger than `--max-hosts` (default 1024) are skipped with a note. Scanning is read-only:
TCP connect probes plus one `GET /` on web ports.

**Reaching another office's network** (for example `10.10.8.0/24` from Surat) needs a subnet
router on that network: a box plugged in there, or a route added on an existing box whose LAN
router can reach it. Once that route is approved, `discover` finds it automatically.

## Wake-on-LAN

![Remote Wake-on-LAN flow](docs/images/wol-flow.svg)

```bash
tvbox-router wol 192.168.1.244          # MAC looked up in reports/latest.json
tvbox-router wol acct-pc                # or by hostname
tvbox-router wol 192.168.1.244 --mac aa:bb:cc:dd:ee:ff --via box
```

- `--via local` (the default when no box is set) broadcasts from this PC. Use it on the same LAN.
- `--via box` (the default when `--serial` is set) is for **remote offices**. Broadcasts can't
  cross Tailscale, and a sleeping PC can't answer ARP. So the box (as root) briefly **pins the
  PC's MAC** in its neighbour table, this PC sends three unicast magic packets through the
  Tailscale subnet route, and the pin is then removed so a later DHCP change can't break routing
  to that IP.
- The target PC must have Wake-on-LAN enabled in BIOS/UEFI and in its network adapter settings.
  It usually needs a wired Ethernet connection.

## Security notes

- **Network adb on port 5555 means full control of the box** for anyone on the LAN. Run
  `lock-adb` when the firmware allows it (userdebug or rooted). After that, only PCs whose
  `~/.android/adbkey.pub` is installed can connect. Keep `~/.android/adbkey` private and backed up.
- Even with key auth on, an unknown PC triggers an *"Allow USB debugging?"* prompt on the TV.
  Tell on-site staff to press **Cancel**, or run the box without a screen.
- The Tailscale API key is read **only** from the `TS_API_KEY` environment variable. It is never
  taken as a command-line argument and never written to disk. Use a short-lived key and revoke it
  after use.
- The box exposes the **entire** LAN to your tailnet. Restrict who can reach what with ACLs; see
  [docs/acl-example.hujson](docs/acl-example.hujson).
- Only deploy the box on networks you own or are authorised to administer, and only run
  `discover` on those networks. Port scanning other people's networks may be illegal.
- `reports/` contains a full map of your network (IPs, MACs, services). It is git-ignored; don't
  share it.

## Running in several offices

Each office must use a **different subnet**, for example `192.168.10.0/24` and
`192.168.20.0/24`. If two offices advertise the same range, clients cannot tell which office
`192.168.1.50` belongs to. `approve` warns when a new route overlaps one that is already in your
tailnet.

To skip manual approval when a box moves to another office, tag the boxes and use
`autoApprovers`; see [docs/acl-example.hujson](docs/acl-example.hujson).

## Tests

```bash
pytest                                   # unit tests, run against a simulated box
TVBOX_SERIAL=100.x.y.z:5555 pytest -m live   # read-only checks against a real box
ruff check .
```

CI runs the unit tests and ruff on Linux and Windows for Python 3.10, 3.12 and 3.13.

## Limitations

- Adding the subnet route inside the Android app is still a manual step. The app has no
  documented intent or API for it.
- `lock-adb` needs firmware with `su` and a writable system partition. Stock retail firmware
  usually has neither.
- Many Allwinner H6 boxes can't boot Linux from USB, only from microSD. This tool deliberately
  keeps Android.
- Remote Wake-on-LAN needs root on the box to pin the MAC. Stock Android `toybox nc` (0.7.x)
  can't send UDP, so the packet is sent from your PC through the tunnel.
- `discover` doesn't scan UDP-only services (SNMP, mDNS) and doesn't look up MAC vendors.

## Roadmap

See [docs/ROADMAP.md](docs/ROADMAP.md).

## License

[MIT](LICENSE) © Aryan Pandya. See [CHANGELOG.md](CHANGELOG.md), [SECURITY.md](SECURITY.md) and [CONTRIBUTING.md](CONTRIBUTING.md).
