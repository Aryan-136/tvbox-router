# Roadmap

Ideas, roughly ordered by value. Contributions welcome.

## Done
- **Network discovery** (`discover`): all subnets from the box, this PC, Tailscale routes and manual targets; device identification; HTML, Markdown and JSON reports.
- **Wake-on-LAN** (`wol`): local broadcast, or remote through the box using a temporary MAC pin.
- **GitOps deploys** (`apply` + `deploy.yml`): push to GitHub and boxes converge when they come online.

## Next
- **`provision` command**: run `debloat → tune → tailscale-install → tailscale-login → approve` in one go, with a resume point after sign-in.
- **Auth-key login**: sign the box in with a pre-approved, tagged auth key instead of the browser flow, so a new box needs no interaction.
- **Watchdog**: a scheduled `health --json` that sends an alert to email, Telegram or Slack when a box goes offline or the VPN drops.
- **Report diff**: compare two `discover` runs and flag new or vanished devices, for example an unknown device that appeared on the LAN.
- **Multi-box inventory**: a `boxes.toml` file listing name → serial → expected subnet, plus `health --all` for a fleet view.

## Later
- **MAC vendor lookup**: offline OUI table for better identification (Hikvision, HP, Synology…).
- **UDP discovery**: mDNS, SSDP and SNMP to name printers, TVs and cameras.
- **Exit node mode**: route all internet traffic through an office's connection, for example to reach IP-restricted portals.
- **Firewall on rooted boxes**: an iptables rule that allows adb on the Tailscale interface only, as a second layer on top of key auth.
- **Linux variant**: the same flow for Armbian on microSD (`tailscale up --advertise-routes`).
- **Remote screen**: `scrcpy` over Tailscale for GUI-only fixes.
