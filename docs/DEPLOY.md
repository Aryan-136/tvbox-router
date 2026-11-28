# Continuous deployment (GitOps)

Push a change to `main` and every box picks it up the next time it is online. You don't need to
SSH or adb into anything by hand.

```
 git push ──► GitHub Actions ──(ephemeral tailnet node, tag:ci)──► adb ──► box
                  ▲   every 30 min + on push             tvbox-router apply
                  └── box offline? skipped, retried next run
```

## How it works

1. **`fleet.toml` declares the desired state** of every box: which LAN it is on, whether to tune
   and debloat, packages to keep or remove, and whether Tailscale must be installed. See
   [`fleet.example.toml`](../fleet.example.toml).
2. **`tvbox-router apply` converges each box to that state, and is idempotent.** After a
   successful run it writes `{"hash", "version", "commit", "applied"}` to
   `/data/local/tmp/tvbox-router.state` on the box. The next run compares hashes:
   - **up-to-date**: the hash matches, so nothing is touched (only a health check runs);
   - **applied**: the config or the tool version changed, so the box is converged;
   - **offline**: the box is unreachable, so it's skipped; that is not a failure;
   - **failed**: something broke, and the job goes red.
3. **[`.github/workflows/deploy.yml`](../.github/workflows/deploy.yml)** runs on every push to
   `main` that touches the code, **every 30 minutes**, and on demand (*Actions → Deploy to boxes →
   Run workflow*, with optional `force` and `box`). It joins your tailnet as a short-lived node
   tagged `tag:ci`, then runs `apply`. A box that was offline is updated within about 30 minutes
   of coming back online.

The workflow **skips itself** (with a notice) until all secrets below exist, so forks and fresh
clones stay green.

## One-time setup (about 10 minutes)

### 1. Tailscale: allow CI to reach the boxes

In the admin console under **Access controls**, add a tag owner and, if you use a restrictive
policy, a rule:

```jsonc
"tagOwners": { "tag:ci": ["autogroup:admin"] },
// with the default "allow all" policy, nothing else is needed. Otherwise:
"acls": [ { "action": "accept", "src": ["tag:ci"], "dst": ["<box-tailscale-ip>:5555"] } ]
```

### 2. Tailscale: create an OAuth client

Go to **Settings → OAuth clients → Generate OAuth client**. Choose scope **Auth Keys (write)**
and tag **`tag:ci`**. Keep the client ID and secret for step 4.

### 3. A dedicated adb key for CI

Never upload your own `~/.android/adbkey`. Make a separate key and authorize it on each box:

```bash
adb keygen ci-adbkey                        # creates ci-adbkey + ci-adbkey.pub
tvbox-router --serial <box>:5555 add-adb-key --pubkey ci-adbkey.pub
```

To revoke CI access later, remove that line from `/data/misc/adb/adb_keys` on the box.

### 4. GitHub secrets

Go to **Settings → Secrets and variables → Actions → New repository secret**, or use the CLI:

```bash
gh secret set TS_OAUTH_CLIENT_ID      # paste the client ID
gh secret set TS_OAUTH_SECRET         # paste the secret
gh secret set ADB_KEY      < ci-adbkey
gh secret set ADB_KEY_PUB  < ci-adbkey.pub
gh secret set FLEET_CONFIG < fleet.toml
```

`FLEET_CONFIG` holds your real `fleet.toml`, so box addresses never appear in the (public) repo.
The workflow also **masks** every serial, host and route from it in the logs.

Then delete the local `ci-adbkey` files, or keep them somewhere safe.

### 5. Try it

Go to **Actions → Deploy to boxes → Run workflow** and tick *force*. The log shows one line per box:

```
[   applied] hq  (config 9de912ed5806aa5b)
             + Tailscale auto-start ensured
             + server settings applied
[   offline] branch  (config 41c0e7a1b2d3f4a5)
             ! cannot connect to ***: ...
```

## Changing the fleet

- **Code or tool update:** push to `main`. The version is part of the config hash, so every box
  re-applies once.
- **Fleet change** (new box, new route, keep or remove an app): update the `FLEET_CONFIG` secret
  (`gh secret set FLEET_CONFIG < fleet.toml`), then *Run workflow*. Or just wait for the next
  scheduled run.

## Alternative: pull agent on an always-on Linux machine

If you'd rather not give GitHub Actions tailnet access, run the reconciler on any Linux machine
that is already in the tailnet (a VPS, a Raspberry Pi…). It pulls the repo and runs `apply`
every 10 minutes. See [`scripts/pull-agent.sh`](../scripts/pull-agent.sh) for the script and
its systemd timer.

## Notes

- GitHub disables scheduled workflows in a repo with no activity for 60 days. Push anything, or
  re-enable the workflow, to resume.
- `apply` can't add the subnet route inside the Tailscale app. That step stays manual, once per
  box. It does warn when a box isn't on the LAN its `routes` declare.
