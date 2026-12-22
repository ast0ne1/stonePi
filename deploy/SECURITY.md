# StonePi security notes

StonePi is a private hub on your home network. Default install is **trusted LAN**. Use these controls before exposing StonePi beyond your network.

## First boot

1. Sign in as `admin` with the random password the installer prints at the end (generated only when no accounts exist yet; kept for root in `/etc/stonepi/initial-admin.txt`, mode `0600` — `sudo cat` it if you missed it). The installer passes it to Auth through `/etc/stonepi/auth.env` only, not the shared `stonepi.env` every app loads. Auth itself never falls back to a well-known `admin`/`admin` password: with no `ADMIN_PASSWORD` it generates one and writes `data/initial-admin.txt` (dev) or relies on the installer file on the Pi.
2. Change the admin password under **Settings → General → Your password** (a banner stays until you do — browsing is not blocked). `initial-admin.txt` is not updated afterwards; delete it once changed if you like.
3. Demoting an admin, changing someone's app grants, disabling an app for the household, changing a password, or deleting a person **revokes their sessions** (or everyone's, when apps are disabled) so sibling apps don't keep trusting old cookie claims until the 14-day expiry.
4. Prefer Vault for API keys (Dashboard → Settings → Vault).

## Exposure modes

Default is **home network**. Flip anytime under **Dashboard → Settings → Network → Network exposure** (writes `/var/lib/stonepi/exposure`). Apps read that file on each request — **no service restart**.

Installer also seeds `STONEPI_EXPOSURE=lan` in `/etc/stonepi/stonepi.env` as a fallback when the file is missing.

| Mode | Behaviour |
|------|-----------|
| Home network (`lan`) | OPDS / X3 / sync file APIs open on LAN when catalog login is off (CrossPoint-friendly). |
| Internet-facing (`public`) | Catalog token required for OPDS, `/api/x3`, and `/api/v1/files` + device tasks. Firmware that cannot send a token must use Tailscale/VPN. ICS feeds require sign-in. Stricter FileServe URL-fetch SSRF. |

Nginx returns 404 at the edge, whatever the exposure ([`nginx/stonepi-public-deny-display.conf`](nginx/stonepi-public-deny-display.conf)), for:

- every app's `/api/display` (Dashboard scrapes them over loopback)
- Notify's unsigned loopback endpoints, `/notify/api/events` (event ingest) and `/notify/api/push-trmnl` (Dashboard automations). Apps call `127.0.0.1:8012` directly. Notify also only accepts them as `application/json`, which a web page can't send without a CORS preflight.
- the signed service-to-service APIs under `api/internal/`

Optional TLS: [`nginx/stonepi-tls.conf`](nginx/stonepi-tls.conf).

## Tailscale remote access

`install.sh` installs Tailscale from its signed apt repository (`pkgs.tailscale.com`, key in `/usr/share/keyrings/tailscale-archive-keyring.gpg`; no `curl | sh`) and enables `tailscaled` so the appliance is ready out of the box. If that fails the install carries on with a warning and the ready check lists it; re-run the installer to retry. Admins only **Enable → Connect → approve the auth link** under **Settings → Network**. That does **not** change nginx routes or LAN URLs (`stonepi.local`, LAN IP) — Tailscale is an extra path onto the same edge.

Prefer Tailscale with exposure left on **Home network**. Use **Internet-facing** only for true public HTTPS / raw port exposure.

After Tailscale is connected, StonePi enables **Tailscale Serve** so the MagicDNS name works as **`https://<name>.ts.net/`** (TLS terminated by Tailscale, proxied to local nginx on port 80). Plain **`http://`** to the MagicDNS name or Tailscale IP also works when your client is on the same tailnet. LAN URLs (`stonepi.local`) are unchanged. Serve needs **HTTPS Certificates** turned on for the tailnet (Tailscale admin console, DNS page); if they were off when you connected, turn them on and press **Settings → Network → Turn on HTTPS**, which sets up Serve and fetches the certificate (`stonepi-tailscale serve`).

## Network

- App processes bind **`HOST=127.0.0.1`**. Do not publish the app ports (8001–8014) publicly; only nginx (or a tunnel) should be reachable.
- Dashboard, Library, Notify and FileServe run with **`NoNewPrivileges=no`** so they can use NOPASSWD sudo — each only for fixed root helpers in `/usr/local/sbin`: Dashboard for `stonepi-service-helper` (start/stop/restart/is-active/logs of one validated `stonepi-*` unit; no sudoers wildcards on `systemctl`/`journalctl`), `stonepi-tailscale`, `stonepi-hostname`, `stonepi-backup-helper`, `stonepi-tailscale-acl`, `stonepi-update-helper`, `stonepi-world-embed-helper`; Library for `stonepi-library-helper`; Notify for `stonepi-carthing-helper`; FileServe for `stonepi-fileserve-upload-helper` (nginx `/files/` upload body size). Those two write only `/etc/nginx/snippets/stonepi-fileserve-body.conf` and `stonepi-world-embed.conf`, and restore the previous file if `nginx -t` fails. Other app units keep `NoNewPrivileges=yes`. The installer's ready check verifies Notify's unit setting.
- **FileServe's sudo is the narrowest:** it serves uploaded content, so sudoers allows only `stonepi-fileserve-upload-helper apply <2–3 digits>` (regex args; older sudo falls back to `apply *`). The helper accepts exactly one integer from 10 to 512, only from `stonepi-files` or root, writes a fixed path (no environment overrides, never through a symlink), holds a lock, and logs each change to the journal (`journalctl -t stonepi-fileserve-upload`). The unit adds a sandbox (`ProtectHome`, `PrivateTmp`, kernel/cgroup/clock protections, `RestrictSUIDSGID`) that the helper inherits. `stonepi-world-embed-helper` (Dashboard) has the same checks for `stonepi-dash`, at most 10 origins, logged as `stonepi-world-embed`.
- App virtualenvs (`/opt/stonepi/apps/*/.venv`) are `root:root`, read-only to service users: root runs their `pip`/`python` during install and updates.
- Cockpit on **`https://…:9090`** is separate — the host firewall allows it from private/LAN/tailnet ranges only and drops it on `tailscale0`. Overview links use HTTPS; the installer upgrades old `http://` `COCKPIT_URL` values.
- Access via **`stonepi.local`**, Pi LAN IP, or router LAN DNS (e.g. **`stonepi.home`**). Portal login and Home links follow the host you typed.
- `stonepi.local` needs Avahi (`avahi-daemon` + `avahi-utils`). If `.local` fails, use the Pi LAN IP or router DNS; `sudo systemctl restart avahi-daemon` often restores IPv4 mDNS.
- Rate limits trust **`X-Real-IP`** from nginx (not client-supplied leftmost `X-Forwarded-For`).
- **Web pages on the displays** (Notify → Displays → Web pages) are captured by headless Chromium on the Pi. A captured page can't call this Pi's loopback services: any request to 127.0.0.1, ::1, localhost or a name that resolves to loopback is aborted unless it goes to the page's own origin, and service workers are blocked. A name that changes its answer between the check and the connection (DNS rebinding) can still get through; Notify's JSON-only endpoints are the backstop. Logged capture URLs drop their query string.

## Host firewall (nftables)

Installer applies [`nftables/stonepi.nft`](nftables/stonepi.nft) via [`nftables/install-firewall.sh`](nftables/install-firewall.sh):

| Allow | Notes |
|-------|--------|
| TCP 22 | SSH — private source ranges only (same as Recover; do not port-forward 22 from the internet) |
| TCP 80, 443 | nginx |
| TCP 8099 | Recover (Recovery Console) escape hatch — private source ranges only (RFC 1918, link-local, Tailscale `100.64.0.0/10`, IPv6 ULA/link-local) |
| UDP 41641 + `tailscale0` | Tailscale |
| UDP 5353 | mDNS |
| TCP 9090 | Cockpit — **not** via `tailscale0` (dropped before the `tailscale0` accept); otherwise private source ranges only |
| TCP 5000, 7000; UDP 319–320, 6001–6011; TCP/UDP 32768–60999 | Odio's AirPlay (shairport-sync) and Spotify Connect (spotifyd), for Radio's speaker — private source ranges only, like Recover |
| (no new rule) UDP replies to Radio's SSDP search | Radio finds DLNA speakers with an SSDP search from an ephemeral port; replies arrive through the LAN-only 32768–60999 rule above. Radio only talks to speakers on private literal addresses (never loopback or the internet), and only to control URLs on the host that answered. Speakers fetch `/radio/relay/<token>` over plain HTTP on port 80 (signed, one stream, 6 hours). For HLS stations the relay fetches the station's playlists and segments itself; every one of those addresses (and each redirect) passes the same stream-address check, sizes are capped, and encrypted HLS is refused. |
| *dropped:* TCP 6600, 8018, 8080 | Odio's MPD, API (no sign-in) and myMPD bind all interfaces; dropped everywhere, `tailscale0` included, so only Radio reaches them over loopback |

Default input policy is **drop**. The rules live in their own `table inet stonepi`, which the installer replaces on its own (`delete table` + re-add) — no `flush ruleset`, so tailscaled's tables survive a re-install.

Recover listens on `0.0.0.0:8099` over **plain HTTP** on purpose: it is the break-glass console for when nginx or the apps are down, so it cannot sit behind them. It is a root console (HTTP Basic, user `stonepi`), hence the source-range restriction above; LAN clients reaching the Pi only by a global IPv6 address fall back to IPv4. Do not port-forward 8099. Prefer `http://stonepi.local/recover/` (through nginx) when nginx is up. Recover's login lockout (5 failures per client IP, 30 overall, per 15 minutes) needs the real client address, but every nginx request arrives from loopback, as would one from any compromised local app. So nginx proves itself with a shared secret: the installer generates `/etc/stonepi/recover-proxy.token` once (`root:root 0600`) and rebuilds `/etc/nginx/snippets/stonepi-recover-proxy.conf` (`root 0600`, read by nginx's root master process) from it on every run; `location /recover/` includes the snippet, which sends `X-StonePi-Proxy`. Recover trusts `X-Real-IP` / `X-Forwarded-Host` only from loopback **with** a matching token (constant-time compare, file re-read when it changes). Any other local caller is keyed on its socket address, so all of them share one `127.0.0.1` bucket and can't rotate a forged `X-Real-IP` past the per-IP limit. If the token file is missing, Recover trusts no proxy headers (nginx traffic then shares that bucket too) and logs a warning; re-run the installer. The Recover password itself must be at least 12 characters when set from Dashboard → Settings → Vault. App processes remain on **`127.0.0.1`** (8001–8014: Notify 8012, Car Thing 8013, Kiwix 8014). Health → Listening compares `ss` against this expected set (plus Avahi/Tailscale process names and Tailscale companion / `100.x` binds, and Odio's ports once `stonepi-odio-setup` has installed it).

Re-apply: `sudo bash /opt/stonepi/deploy/nftables/install-firewall.sh`

## X3 / CrossPoint on the internet

1. Prefer **Tailscale** (Settings → Network) or Cloudflare Tunnel so the reader stays private.
2. If public: set **Internet-facing** in Settings → Network, set a strong **catalog / sync token** in NewsCast Settings → Reader, and configure the reader with Basic/Bearer/`?token=`.
3. Do not force catalog login on LAN if CrossPoint crashes — use public mode only when exposed.

## Vault

- Directory: `STONEPI_VAULT_DIR` (Pi: `/var/lib/stonepi/vault`), owner `stonepi-dash`, group `stonepi-vault`, dir mode `2770` (setgid).
- Files (`vault.key`, `secrets.enc`): mode `660` — every app service user is in `stonepi-vault` and can read **and** save secrets (apps store their own ntfy / Bright Data / OAuth keys; Notify saves `SPOTIFY_CLIENT_ID`, `SPOTIFY_REFRESH_TOKEN` and each TRMNL Display's webhook (`DISPLAY_WEBHOOK_URL_<ID>`), and the Car Thing service, `stonepi-carthing`, saves a rotated Spotify refresh token).
- The Vault folder also holds `ai-config.json` (AI providers and model order, written by Dashboard → Settings → AI) and `ai-health.json` (models cooling off, written by any app using `stonepi_ai`). Neither holds a key.
- **Trust boundary:** the Vault is shared by design, so a compromise of any one app exposes every Vault secret. Keep app API keys there, but never a secret that grants root or more than an app already has. Root-only secrets live outside it, `root:root` mode `0600` under `/etc/stonepi`: the Recover console password (`recover.passwd`, set from Dashboard through `stonepi-backup-helper recover-passwd-set`) and the first admin password (`initial-admin.txt`). The installer moves a Recover password left in the Vault by older releases into `recover.passwd` and deletes the Vault key.
- Migrator: `scripts/migrate_secrets_to_vault.py` (run by `install.sh`); installer re-`chown`s after migrate.
- Apps prefer Vault over env/DB for session and API secrets.

## AI and Studio

AI keys (`GEMINI_API_KEY`, `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, and the optional `OLLAMA_API_KEY` for a model server that asks for one) live in the Vault only and are shared by every app through `stonepi_ai`; the Ollama URL, its optional pinned certificate (public, so not in the Vault) and the model order are in `ai-config.json` (Dashboard → Settings → AI). With a pinned certificate, Ollama calls trust only that certificate; a key over plain `http://` is flagged on the page. Only local providers get the `X-StonePi-*` job headers (function, class, tier); cloud providers never do. `STUDIO_LLM_BASE_URL` is no longer read. Generated Studio sites must satisfy FileServe hosting rules (see Studio prompt / `.cursor/skills/studio-fileserve`).

## Backup

`/var/backups/stonepi/before-restore` (the safety copy a restore keeps) holds the live data with its secrets unencrypted, like the live folders themselves: `root:root`, `0700`, and never sent anywhere. Delete it once you're happy with a restore.

USB labelled `STONEPI-BACKUP` holds application data — treat the stick as sensitive. So does the **network share** (F26): use an account that can only write to the StonePi folder, and turn on **Encrypt the whole copy** if other people can read the share.

Network backup sign-in lives outside the Vault in `/etc/stonepi/backup-network/` (`root:root`, `0700`; files `0600`), written by `stonepi-backup-helper` from stdin (never argv): `smb.cred` (SMB username/password, used as a `mount.cifs` credentials file), or `sftp_ed25519` (a key made on the Pi; key only, no SFTP passwords) plus `known_hosts`. The SFTP host key is pinned only after an admin confirms the fingerprint shown by **Test connection**; later connections use `StrictHostKeyChecking=yes`, so a changed host key stops the backup instead of sending it elsewhere. The share is mounted only during a run (`nosuid,nodev,noexec`, SMB 2.1 or newer). These files are encrypted in every backup like the other secrets. `backup.conf` holds no secrets; values written by the helper are validated and single-quoted because root sources the file.

Sensitive files in each stamp are encrypted with AES-256-CBC (PBKDF2) using a Pi-local key at **`/etc/stonepi/backup.key`** (`root:root` mode `0600`): `vault.key`, every `/etc/stonepi/*.env`, `recover.passwd`, `recover-proxy.token`, and `initial-admin.txt` when present. The key is **never** copied into USB or local stamps. Local restore on the same Pi works automatically. After an SD-card failure, copy `backup.key` from your offline copy (or the old card) onto the new Pi before `stonepi-restore`. Older plaintext stamps still restore.
