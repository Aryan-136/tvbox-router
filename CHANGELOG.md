# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/).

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
