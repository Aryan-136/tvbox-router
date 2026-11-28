# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/).

## [0.3.0] - 2026-11-28
### Added
- `apply`: GitOps deployment. `fleet.toml` declares each box's desired state, and `apply`
  converges it idempotently. A config hash is stored on the box, so unchanged boxes are
  `up-to-date` and offline boxes are skipped and retried.
- `.github/workflows/deploy.yml`: on push to `main`, every 30 minutes, and on demand, joins the
  tailnet as `tag:ci` and runs `apply`. Box addresses come from a secret and are masked in logs;
  the workflow skips itself until secrets exist. See `docs/DEPLOY.md`.
- `add-adb-key`: authorizes another PC or CI runner on the box (idempotent).
- `scripts/pull-agent.sh`: a pull-based alternative for an always-on Linux host.
- README rewritten with a table of contents, features, quick start, troubleshooting and FAQ.
- Images: animated terminal demo, quick-start, discovery, GitOps and security diagrams, an `apply` screenshot and a social preview card.

### Fixed
- `adbkey.pub` files whose comment contains a space (Windows usernames such as `user@IT Manager`)
  were rejected as invalid.

## [0.2.0] - 2026-11-28
### Added
- `discover`: one command finds every reachable network (the box's LAN, this PC's adapters,
  Tailscale subnet routes and `--target`). It sweeps hosts by ping, TCP and ARP, identifies
  FTP / NAS / printer / CCTV / Windows PC / router / SSH devices, and writes HTML, Markdown and
  JSON reports. `--open` opens the HTML report.
- `wol`: Wake-on-LAN, either by local broadcast or remotely through the box (temporary MAC pin,
  then unicast through the tunnel, then unpin).
- README diagrams and screenshots, generated from fictional data by `scripts/make_demo_assets.py`.
- SECURITY.md, CONTRIBUTING.md and issue templates.

### Fixed
- Printing a report on a Windows cp1252 console crashed on non-ASCII text.

### Changed
- Remote wake no longer relies on the box's `nc`. Stock Android toybox 0.7.x can't send UDP.

## [0.1.0] - 2026-11-28
### Added
- `info`, `debloat` / `restore`, `tune`, `tailscale-install`, `tailscale-login`, `subnets`,
  `approve`, `lock-adb` / `unlock-adb` and `health`.
- Unit tests against a simulated box, opt-in live tests, and CI on Linux and Windows.
