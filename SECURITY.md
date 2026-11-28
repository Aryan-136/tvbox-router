# Security policy

## Reporting a vulnerability

Please **do not open a public issue** for security problems. Use GitHub's
[private vulnerability reporting](https://github.com/Aryan-136/tvbox-router/security/advisories/new)
instead. You'll get a reply within 7 days.

## How this tool keeps you safe

| Risk | Mitigation |
|---|---|
| Network adb (port 5555) gives full control of the box | `lock-adb` turns on RSA-key authentication; only keys in `adb_keys` can connect |
| Lock-out when turning on adb auth | The PC's public key is installed and verified **before** `ro.adb.secure` is changed. The prop file is backed up and `unlock-adb` reverts it |
| Leaking the private adb key | Only `adbkey.pub` is accepted. A private key file is rejected before anything is pushed |
| Tampered Tailscale APK | The APK comes over HTTPS from `pkgs.tailscale.com` and must match its published SHA-256, or it isn't installed |
| Tailscale API key exposure | Read only from the `TS_API_KEY` environment variable: never a CLI argument, never written to disk |
| Shell injection into root scripts | IPs are validated with `ipaddress` and other values are `shlex`-quoted before they reach `su` |
| Breaking the box with debloat | Protected packages (launcher, settings, VPN, Tailscale, MAC setter…) are never removed. Removal is `pm uninstall -k --user 0`, which `restore` undoes |
| Network map leaking | `reports/` and `fleet.toml` are git-ignored; CI reads the fleet from a secret and masks box addresses in logs |
| CI compromise | CI uses its own adb key (revocable per box) and an ephemeral `tag:ci` tailnet node; deploy never runs for forks or pull requests |
| Workflow input injection | `workflow_dispatch` inputs are passed through environment variables, never interpolated into scripts |

## Your responsibilities

- Deploy the box and run `discover` only on networks you own or are authorised to administer.
- Revoke any API key or token right after use. Prefer short-lived keys.
- Restrict what tailnet users can reach with ACLs; see [docs/acl-example.hujson](docs/acl-example.hujson).
- Tell on-site staff to press **Cancel** on any *"Allow USB debugging?"* prompt.
