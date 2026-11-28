<h1 align="center">📦 tvbox-router</h1>

<p align="center">
  <b>Turn a cheap Android TV box into a plug-and-play remote-access gateway for your office LAN.</b><br>
  Plug it in, power it on, and reach every NAS, FTP server, printer and camera on that network from anywhere.
</p>

<p align="center">
  <a href="https://github.com/Aryan-136/tvbox-router/actions/workflows/ci.yml"><img src="https://github.com/Aryan-136/tvbox-router/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <img src="https://img.shields.io/badge/python-3.10%2B-3776AB?logo=python&logoColor=white" alt="Python 3.10+">
  <img src="https://img.shields.io/badge/platform-Windows%20%7C%20Linux%20%7C%20macOS-555" alt="Platforms">
  <img src="https://img.shields.io/badge/tests-135-brightgreen" alt="Tests">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-green" alt="MIT"></a>
</p>

<p align="center"><img src="docs/images/demo.svg" alt="Animated terminal demo: health, discover and apply" width="820"></p>

---

## Contents

- [Why](#why)
- [Features](#features)
- [How it works](#how-it-works)
- [Requirements](#requirements)
- [Install](#install)
- [Quick start](#quick-start-15-minutes)
- [Command reference](#command-reference)
- [Network discovery](#network-discovery)
- [Wake-on-LAN](#wake-on-lan)
- [Continuous deployment (GitOps)](#continuous-deployment-gitops)
- [Multiple offices](#multiple-offices)
- [Security](#security)
- [Troubleshooting](#troubleshooting)
- [Development](#development)
- [Limitations and roadmap](#limitations-and-roadmap)

## Why

Remote access to a small office usually means port forwarding, a static IP, a VPN appliance, or
a PC left running. Many ISPs (Jio, Airtel and others) put you behind **CGNAT**, so port forwarding
isn't even possible.

An Android TV box costs about the same as a meal out, uses about 3 W, and is usually always on.
With [Tailscale](https://tailscale.com)'s Android app acting as a **subnet router**, it becomes a
WireGuard gateway into the whole LAN, and no inbound ports are needed. `tvbox-router` makes that
setup **repeatable, tested and manageable from anywhere**.

## Features

- 🔌 **Plug-and-play gateway.** The box joins your tailnet on boot and advertises its LAN.
- 🧹 **Safe hardening.** Reversible debloat (a restore log is written), never-sleep tuning, and a protected-package list.
- 🔐 **Locked down.** The Tailscale APK is SHA-256 verified, adb requires RSA keys, and API keys are read from the environment only.
- 🩺 **Health checks** that tell you about problems before your users do.
- 🗺️ **One-command network discovery.** It finds every reachable subnet and identifies FTP, NAS, printers, CCTV, PCs and routers, then writes an HTML report.
- ⏰ **Wake-on-LAN** for PCs in *another* office, through the box.
- 🚀 **GitOps deploys.** Push to GitHub and boxes converge when they come online.
- 🪶 **No dependencies to manage.** Pure-stdlib Python (only `tomli` on Python 3.10), Windows-first, with 135 tests.

<p align="center">
  <img src="docs/images/report.png" alt="Network discovery report" width="49%">
  <img src="docs/images/terminal.png" alt="health and wol output" width="49%">
</p>
<p align="center"><sub>Screenshots use fictional demo data. Regenerate them with <code>python scripts/make_demo_assets.py --png</code>.</sub></p>

## How it works

<p align="center"><img src="docs/images/architecture.svg" alt="Architecture: office LAN → TV box → Tailscale tunnel → you" width="900"></p>

| Layer | What runs | Role |
|---|---|---|
| Box | Android + **Tailscale app** (subnet router, always-on VPN) | Forwards tailnet traffic into the office LAN |
| Your PC / CI | **`tvbox-router`** (this repo) | Configures, checks and maps the box and LAN over `adb` |
| Transport | `adb` over Tailscale (`100.x.y.z:5555`), key-authenticated | Manage the box from anywhere |

No custom code runs on the box. It is stock Android plus the official Tailscale app, so
there's nothing extra to break, and a factory reset puts it back to normal.

## Requirements

- An **Android TV box**, Android 8+, with ADB debugging enabled. Many boxes ship with network adb
  on port 5555. *Tested:* TX6 mini (Allwinner H6, 2 GB, Android 9 userdebug).
- **adb** from [platform-tools](https://developer.android.com/tools/releases/platform-tools).
- **Python 3.10+**.
- A **Tailscale** account (the free plan is fine).
- Optional: **root** on the box (userdebug firmware) for `lock-adb`, `add-adb-key` and remote `wol`.

## Install

```bash
git clone https://github.com/Aryan-136/tvbox-router.git
cd tvbox-router
python -m venv .venv
. .venv/bin/activate              # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
tvbox-router --version
```

## Quick start (15 minutes)

<p align="center"><img src="docs/images/quickstart.svg" alt="Six steps: connect, clean up, tune, Tailscale, route, lock" width="900"></p>

**1. Point the tool at the box** (its LAN IP the first time):

```bash
export TVBOX_SERIAL=192.168.1.50:5555     # Windows: $env:TVBOX_SERIAL="192.168.1.50:5555"
export ADB_PATH=/path/to/adb              # only if adb is not on PATH
tvbox-router info
```

**2. Clean it up and make it a server:**

```bash
tvbox-router debloat              # dry run: shows what would be removed
tvbox-router debloat --apply      # removes it; writes removed-apps.json for `restore`
tvbox-router tune
```

**3. Install Tailscale and sign in:**

```bash
tvbox-router tailscale-install    # downloads, verifies SHA-256, installs, sets always-on VPN
tvbox-router tailscale-login      # open the printed URL on your PC and approve
```

**4. Advertise the LAN.** On the box, open **Tailscale → Settings → Subnet routing**:

- turn **off** *Use Tailscale subnets*. The box is the router, so it must not route its own LAN
  back through the tunnel;
- **Add route** with the subnet from `tvbox-router subnets`, for example `192.168.1.0/24`.

**5. Approve the route and disable key expiry:**

```bash
export TS_API_KEY=tskey-api-...   # Admin console → Settings → Keys. Revoke it afterwards!
tvbox-router approve --hostname <box-machine-name>
```

**6. Lock it down and switch to the tunnel:**

```bash
export TVBOX_SERIAL=100.x.y.z:5555        # the box's Tailscale IP: works from anywhere now
tvbox-router lock-adb --reboot            # rooted firmware: require adb RSA keys
tvbox-router health                       # ok True
```

Done. From any device in your tailnet, open `ftp://192.168.1.20`, `\\192.168.1.30\share`, the
router UI, and so on, just as if you were in the office.

## Command reference

| Command | What it does |
|---|---|
| `info` | Model, SoC, Android version, root, RAM, LAN subnet, Tailscale IP |
| `debloat [--apply] [--keep PKG…]` | Removes bloat **reversibly** (`pm uninstall -k --user 0`); a dry run unless `--apply` |
| `restore --log FILE \| --package PKG…` | Brings removed apps back |
| `tune` | Never sleep, Wi-Fi always on, no animations or screensaver; each setting is verified |
| `tailscale-install [--apk FILE]` | Downloads and SHA-256-verifies the latest APK, installs it, pre-grants VPN consent, exempts it from Doze, sets always-on VPN |
| `tailscale-login` | Prints the sign-in URL shown on the box |
| `subnets` | LAN subnet(s) the box is on |
| `approve --hostname NAME [--route CIDR…]` | Tailscale API: enables routes, disables key expiry, warns on overlap (`TS_API_KEY`) |
| `lock-adb [--reboot]` / `unlock-adb` | Turns adb RSA-key authentication on or off (root) |
| `add-adb-key --pubkey FILE` | Authorizes another PC or CI runner (root; idempotent) |
| `health` | Reachability, VPN, auto-start, adb auth, memory, LAN; exit code 1 on problems |
| `discover [--target CIDR…] [--open]` | Maps every reachable network and device; writes reports |
| `wol TARGET [--via local\|box]` | Wake-on-LAN by IP, hostname or MAC |
| `apply [--config fleet.toml] [--dry-run] [--force]` | Converges boxes to their declared state (GitOps) |

Global options: `--serial` (or `TVBOX_SERIAL`), `--adb` (or `ADB_PATH`), and `--json` for
machine-readable output.

## Network discovery

```bash
tvbox-router discover --open
```

<p align="center"><img src="docs/images/discovery.svg" alt="Discovery pipeline: subnet sources → merge → sweep → identify → reports" width="900"></p>

One command, every network:

1. **Collects subnets** from four sources, merged and de-duplicated:
   - the box's LAN;
   - this PC's physical adapters (WSL, Hyper-V, Docker, VPN and Tailscale adapters are skipped);
   - every approved **Tailscale subnet route** (`tailscale status --json`; no API key needed);
   - anything you pass with `--target 10.10.8.0/24`.
2. **Finds hosts** by ping and by TCP probes on 31 common ports. It learns **MAC addresses** from
   the box (which pings its whole LAN and reads its ARP table) and from this PC's ARP table.
3. **Identifies devices** from their ports, HTTP `Server`/`<title>` and service banners:
   CCTV/DVR (RTSP, Dahua, XMeye, Hikvision), printers (9100/631/515), NAS (Synology, NFS, AFP),
   Windows PCs, SMB shares, FTP, routers (incl. MikroTik), SSH, databases, VNC and Android/ADB.
4. **Writes reports** to `reports/`: a self-contained HTML page with one-click links to web UIs
   and FTP, Markdown, and JSON. `reports/latest.json` is the inventory that `wol` reads.

Subnets larger than `--max-hosts` (default 1024) are skipped with a note. Probes are read-only:
TCP connect plus one `GET /` on web ports. Two `/24` subnets take about 2½ minutes. The HTML
report is shown in [Features](#features); open [docs/demo/report.html](docs/demo/report.html) for
the full demo page.

## Wake-on-LAN

<p align="center"><img src="docs/images/wol-flow.svg" alt="Remote Wake-on-LAN flow" width="900"></p>

```bash
tvbox-router wol 192.168.1.44                     # MAC looked up in reports/latest.json
tvbox-router wol acct-pc                          # …or by hostname
tvbox-router wol 192.168.1.44 --mac aa:bb:cc:dd:ee:ff --via box
```

- **`--via local`** (the default without a box) broadcasts from this PC. Use it on the same LAN.
- **`--via box`** (the default with `--serial`) is for **another office**. Broadcasts can't cross
  the tunnel and a sleeping PC can't answer ARP, so the box (as root) briefly **pins the MAC**,
  this PC sends three unicast magic packets through the subnet route, and the pin is then
  **removed** so a later DHCP change can't break routing.
- The target needs Wake-on-LAN enabled in BIOS/UEFI and in the NIC driver, and usually a wired
  connection.

## Continuous deployment (GitOps)

Declare the desired state of every box in `fleet.toml`
([example](fleet.example.toml)) and let GitHub Actions converge them:

<p align="center"><img src="docs/images/gitops.svg" alt="GitOps flow: git push → GitHub Actions → tailnet → boxes (applied / up-to-date / offline)" width="900"></p>

```bash
tvbox-router apply --dry-run      # what would change
tvbox-router apply                # converge; records a config hash on the box
tvbox-router apply                # → [up-to-date]: nothing touched
```

<p align="center"><img src="docs/images/apply.png" alt="apply output: dry run, applied, up-to-date, offline" width="720"></p>

A box that was offline is updated within about 30 minutes of coming back. Setup (a Tailscale
OAuth client, a dedicated CI adb key and a handful of repository secrets) takes about 10 minutes; see
**[docs/DEPLOY.md](docs/DEPLOY.md)**. If you prefer a pull model, run
[`scripts/pull-agent.sh`](scripts/pull-agent.sh) on any always-on Linux host in your tailnet.

## Multiple offices

- Give every office a **different subnet**, for example `192.168.10.0/24` and `192.168.20.0/24`.
  If two offices both use `192.168.1.0/24`, clients can't tell them apart. `approve` warns about
  overlaps.
- Tag the boxes and use `autoApprovers`, so a box that moves to a new office needs no manual
  approval. See [docs/acl-example.hujson](docs/acl-example.hujson).
- To reach a network the box isn't directly on (for example `10.10.8.0/22` behind the office
  router), add that route in the app too. Once it's approved, `discover` finds it automatically.

## Security

<p align="center"><img src="docs/images/security.svg" alt="Defence in depth: tunnel, adb key auth, verified installs, secrets hygiene, reversible changes" width="900"></p>

- **Network adb means full control of the box.** Run `lock-adb` so that only authorized RSA keys
  can connect. Keep `~/.android/adbkey` private and backed up. An unknown PC still triggers an
  *"Allow USB debugging?"* prompt on the TV, so tell on-site staff to press **Cancel**.
- **Secrets** (`TS_API_KEY`, GitHub secrets) come from the environment only and are never written
  to disk or logs. Use short-lived keys and revoke them after use.
- **The box exposes the whole LAN to your tailnet.** Restrict access with ACLs
  ([example](docs/acl-example.hujson)).
- **`reports/` and `fleet.toml` are git-ignored** because they map your network.
- Only deploy the box, and only run `discover`, on networks you own or are authorised to
  administer.

Full threat model and how to report vulnerabilities: **[SECURITY.md](SECURITY.md)**.

## Troubleshooting

| Symptom | Fix |
|---|---|
| `cannot connect to …:5555` | The box is off or its Wi-Fi dropped. `health` says `reachable False`. Check power and cable; the box rejoins Tailscale by itself after boot |
| `device not in 'device' state (unauthorized?)` | This PC's key isn't authorized. Run `add-adb-key` from an authorized PC, or press *Allow* on the TV |
| Can't reach LAN IPs remotely | Route not approved (`approve`), *Use Tailscale subnets* is on in the box app, or the subnet overlaps your local LAN |
| `tailscale-login` prints nothing | Press **Log in** in the app on the box first, then retry |
| `lock-adb`: `system partition is read-only` | Retail firmware without root; key auth can't be turned on there |
| `wol` doesn't wake the PC | WoL is off in BIOS or the NIC driver; the PC is on Wi-Fi; or you used `--via local` from another office |
| Windows console shows `?` in reports | Harmless. The output is made safe for cp1252; the HTML report has the real characters |

## Development

```bash
ruff check .
pytest                                        # 133 unit tests against a simulated box
TVBOX_SERIAL=100.x.y.z:5555 pytest -m live    # read-only checks against a real box
python scripts/make_demo_assets.py --png      # regenerate README screenshots
```

CI runs ruff and the tests on Ubuntu and Windows for Python 3.10, 3.12 and 3.13. See
[CONTRIBUTING.md](CONTRIBUTING.md) and the [CHANGELOG](CHANGELOG.md).

## Limitations and roadmap

- Adding the subnet route inside the Android app is a manual step, once per box. The app has
  no documented intent or API for it.
- `lock-adb`, `add-adb-key` and remote `wol` need root and a writable system partition.
- Stock Android `toybox nc` (0.7.x) can't send UDP, so remote WoL packets come from your PC
  through the tunnel.
- `discover` doesn't scan UDP-only services (mDNS, SNMP) or look up MAC vendors yet.

What's next (watchdog alerts, report diffs, auth-key login, fleet health) is in
**[docs/ROADMAP.md](docs/ROADMAP.md)**.

## License

[MIT](LICENSE) © Aryan Pandya
