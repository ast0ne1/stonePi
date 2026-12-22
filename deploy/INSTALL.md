# Install StonePi on a fresh Raspberry Pi OS

This is the path from a blank SD card to apps that start on every boot.

**Easiest route:** follow [stonepi-install.vercel.app](https://stonepi-install.vercel.app) — flash Raspberry Pi OS, SSH in, and run `curl -fsSL https://stonepi-install.vercel.app/install.sh | sudo bash`. It downloads the latest release and runs the same `deploy/install.sh` described below. The rest of this page covers installing from a local copy of the repo, and everything after install.

**Prefer a guided checklist?** Open [`walkthrough.html`](walkthrough.html) in your browser (double-click or drag into Chrome/Edge). Progress is saved locally in that browser.

## What you need

- Raspberry Pi 4/5 recommended (3B+ works, but Chromium for EventTrakr, SportGuide and Notify's web page captures is heavier)
- MicroSD card (16 GB+)
- [Raspberry Pi Imager](https://www.raspberrypi.com/software/)
- This `stonePi` folder on your PC
- Network (Ethernet or Wi‑Fi set in Imager)

## 1. Flash the OS (Imager)

1. Choose **Raspberry Pi OS** (Bookworm, 64-bit Lite is fine).
2. Open the gear / OS customisation:
   - Set hostname to `stonepi` (optional; the installer can set it too)
   - Enable **SSH** (password or public key)
   - Set username + password (remember these for SSH)
   - Configure Wi‑Fi if you are not using Ethernet
3. Write the image to the SD card.

## 2. Copy StonePi onto the SD card

After Imager finishes, Windows usually remounts the small **boot** partition (often `bootfs`).

**Important:** the card has two partitions. Windows can only read the FAT **boot** one. A large volume that Windows says must be formatted is the Linux root filesystem — **do not format it**. Close that dialog. If `bootfs` does not appear, eject and reinsert the card, or assign a drive letter to the FAT partition in Disk Management.

Copy the whole `stonePi` project folder onto that boot partition so it looks like:

```text
bootfs/
  stonePi/
    apps/
    deploy/
    packages/
    scripts/
    README.md
    …
```

Tips:

- Do **not** copy `.venv` folders (they are Windows-specific). Use `scripts\copy-to-sd.bat E:\` if the boot drive is `E:`.
- Leave out `dist/`, `.git/`, and local `data/` if present.

Eject the card, insert it in the Pi, and power on.

### Alternative: copy over the network (no boot-partition copy)

If Windows never shows a usable boot drive:

1. Flash and boot the Pi with SSH enabled (empty of StonePi is fine).
2. On the Pi: `mkdir -p ~/stonePi`
3. From your PC: `scp -r C:\path\to\stonePi\* USER@stonepi.local:~/stonePi/`
4. SSH in and run `sudo bash ~/stonePi/deploy/install.sh --hostname stonepi`

A guided checklist with the same notes lives in [`walkthrough.html`](walkthrough.html).

## 3. SSH in

From your PC (replace `YOURUSER` with the Imager username):

```bash
ssh YOURUSER@stonepi.local
```

If `.local` does not resolve yet, use the Pi’s IP from your router.

Confirm the copy is on the boot partition:

```bash
ls /boot/firmware/stonePi/deploy/install.sh
```

On older images the path may be `/boot/stonePi/...`.

## 4. Run the installer

Boot partitions are FAT, so run with `bash` (execute bits are not reliable):

```bash
sudo bash /boot/firmware/stonePi/deploy/install.sh --hostname stonepi
```

Or copy to the home directory first (slightly cleaner for re-runs):

```bash
cp -a /boot/firmware/stonePi ~/stonePi
cd ~/stonePi
sudo bash deploy/install.sh --hostname stonepi
```

The installer will:

- Install system packages (Python, Nginx, Avahi + `avahi-utils`, Cockpit, Playwright libs, and `gcc`/`make` so the Car Thing can compile the Pocket Tank helper)
- Install `adb` for the optional Car Thing panel (a failure only warns) and Tailscale from its signed apt repository (a failure only warns; the ready check lists it and a re-run retries)
- Configure Avahi for IPv4 mDNS publish (`stonepi.local`)
- Copy the tree to `/opt/stonepi`
- Create `/etc/stonepi/*.env` (with `STONEPI_DATA_DIR` under `/var/lib/stonepi`) and data dirs
- Upgrade legacy `COCKPIT_URL=http://…:9090` to `https://…`
- Create Python venvs and install dependencies
- Install and **enable** systemd units so apps start on boot
- Configure Nginx path routing (remove stock welcome site; works via `stonepi.local` **and** Pi IP)
- Enable USB-plug backup udev rule; leave weekly **USB** backup timer **disabled**
- Install local-backup unit/timer (timer stays off until enabled in Settings → Backup)
- Enable Cockpit
- Set up **Odio** for Radio (`stonepi-odio-setup`, after the firewall): a pinned, hash-checked Odio release as the user `odio` (PulseAudio, MPD, myMPD, the Odio API, AirPlay and Spotify Connect). Its API listens on loopback only and the firewall keeps MPD and myMPD off the network; AirPlay and Spotify Connect answer on the home network and tailnet. `--no-odio` skips it (install later with `sudo stonepi-odio-setup`); Radio then plays only in browsers and on DLNA speakers
- Run health checks (units active, every enabled app's `/healthz`, edge HTTP) and the ready check (permissions as each service user, sudo helpers, Tailscale, Chromium for EventTrakr, SportGuide and Notify)
- Print the first admin password (first install only) and mark the install complete — an interrupted install is resumed by running the bootstrap command again

First run can take several minutes (pip + one shared Chromium for EventTrakr, SportGuide and Notify, in `/opt/stonepi/.cache/ms-playwright`), plus about 15 for Odio's first install.

## 5. Sign in

On another device on the same LAN:

| URL | What |
|-----|------|
| http://stonepi.local/ or http://PI_IP/ or http://stonepi.home/ | Home / app launcher (Dashboard) |
| http://stonepi.local/auth/login | Sign in |
| http://stonepi.local/news/ | NewsCast |
| http://stonepi.local/files/ | FileServe |
| http://stonepi.local/events/ | EventTrakr |
| http://stonepi.local/pinboard/ | Pinboard |
| http://stonepi.local/studio/ | Studio |
| http://stonepi.local/prices/ | PriceScout |
| http://stonepi.local/sports/ | SportGuide |
| http://stonepi.local/watch/ | PriceWatch |
| http://stonepi.local/library/ | Library (reader at `/library/read/`) |
| http://stonepi.local/ripple/ | Ripple (family updates for a TRMNL) |
| http://stonepi.local/radio/ | Radio (internet radio on your device, a speaker or the Pi) |
| http://stonepi.local/notify/ | Notify (admin: Displays, TRMNL, Car Thing, web pages, ntfy) |
| http://stonepi.local/recover/ or http://stonepi.local:8099/ | Recovery Console (escape hatch; user `stonepi`) |
| https://stonepi.local:9090 or https://PI_LAN_IP:9090 | Cockpit (Linux admin; HTTPS) |

Prefer a **router DHCP reservation + local DNS** name (e.g. `stonepi.home` on a F@ST / ISP gateway) when `stonepi.local` (Avahi) is flaky. Login and app **Home** links follow whichever host you open — they no longer force `.local`.

`stonepi urls` prints the same list using the Pi hostname.

Default account: **admin** with a random password the installer prints at the end of a first install (only when no accounts exist yet). It is also kept for root in `/etc/stonepi/initial-admin.txt` (`sudo cat /etc/stonepi/initial-admin.txt`). Change it immediately under **Settings → General → Your password** (admins reset other accounts under **Users**).

## After install

### Status / restart

```bash
stonepi status
stonepi restart
sudo journalctl -u stonepi-auth -u stonepi-dashboard -f
```

### Re-run the installer

Safe to run again (keeps databases and existing env files):

```bash
cd ~/stonePi   # or /opt/stonepi after first install
sudo bash deploy/install.sh --hostname stonepi
```

When the tree already lives in `/opt/stonepi`, run from there; the installer skips the rsync copy.

### Backup (USB + local)

**USB:** starts automatically when you plug in a disk labelled `STONEPI-BACKUP` (udev). No USB calendar timer by default.

1. Format a USB disk with label `STONEPI-BACKUP` (see [backup/RESTORE.md](backup/RESTORE.md)).
2. Plug it into the Pi — apps pause briefly, then resume.
3. Optional manual run: `sudo systemctl start stonepi-backup`

**Local:** one copy at `/var/backups/stonepi/current`. Enable daily/weekly schedule under **Dashboard → Settings → Backup**, or `sudo systemctl start stonepi-local-backup`.

Check the last run:

```bash
sudo journalctl -u stonepi-backup -n 40 --no-pager
sudo journalctl -u stonepi-local-backup -n 40 --no-pager
cat /var/lib/stonepi/last-local-backup.txt
cat /var/lib/stonepi/last-usb-backup.txt
sudo stonepi-backup-helper list
```

Recovery Console: http://stonepi.local/recover/ — user `stonepi`, password in root-only `/etc/stonepi/recover.passwd`, shown at the end of the install (`sudo cut -d: -f2- /etc/stonepi/recover.passwd` shows it again; change it from Dashboard → Settings → Vault, at least 12 characters). It is never kept in the Vault.
## Fresh OS checklist

- [ ] SSH enabled in Imager
- [ ] `stonePi` folder on boot partition (without `.venv`)
- [ ] `sudo bash …/deploy/install.sh --hostname stonepi` completed
- [ ] http://stonepi.local/ loads
- [ ] First admin password (end of install / `/etc/stonepi/initial-admin.txt`) changed
- [ ] Backup USB labelled and tested once

## Public internet exposure (optional)

Default is **home network only**. Install leaves `STONEPI_EXPOSURE=lan` and `/var/lib/stonepi/exposure` as `lan`. When you put StonePi behind a tunnel or public HTTPS, open **Dashboard → Settings → Network → Network exposure** and choose **Internet-facing**. Apps tighten reader APIs, SSRF guards, and calendar ICS feeds on the next request — no restart and no nginx edit for display scrapes (those are already denied at the edge).

Optional HTTPS: over Tailscale, turn on HTTPS Certificates in the Tailscale admin console and press **Dashboard → Settings → Network → Turn on HTTPS** for `https://<name>.ts.net/`; for public HTTPS, include [`nginx/stonepi-tls.conf`](nginx/stonepi-tls.conf) (Let’s Encrypt paths). Full checklist: [`SECURITY.md`](SECURITY.md).


## Troubleshooting

| Symptom | What to try |
|---------|-------------|
| `stonepi.local` not found | Wait for Avahi; try the Pi IP or router DNS (`stonepi.home`); `sudo systemctl restart avahi-daemon`; `avahi-resolve -n -4 stonepi.local` (needs `avahi-utils`) |
| `stonepi.local` only on IPv6 / browsers fail | Installer sets `use-ipv4=yes` + `publish-addresses=yes`; restart Avahi; use `http://PI_IP/` or router DNS until mDNS recovers |
| Login / Back to apps jumps to `.local` and fails | Upgrade auth + `stonepi_auth` (portal stays on request host); hard-refresh |
| Cockpit won’t open from Overview | Use `https://…:9090` (not http); installer upgrades legacy `COCKPIT_URL` |
| “Welcome to nginx” on IP or hostname | Re-run installer; or `sudo rm -f /etc/nginx/sites-enabled/default && sudo systemctl reload nginx` |
| 502 Bad Gateway | `stonepi status` then `sudo journalctl -u stonepi-auth -e` — often a crash-loop |
| EventTrakr / SportGuide sync or a Notify web page: Playwright executable missing | Re-run the installer, or `sudo PLAYWRIGHT_BROWSERS_PATH=/opt/stonepi/.cache/ms-playwright /opt/stonepi/apps/eventtrakr/.venv/bin/python -m playwright install --only-shell chromium` (one copy shared by all three), then restart the app |
| `PermissionError` on `…/apps/*/data` | Re-run installer (sets `STONEPI_DATA_DIR` + ownership). Or: `sudo chown` the service user on that `data` dir |
| Install fails on apt | `sudo apt-get update` and re-run; check network/DNS |
| Scripts fail with `$'\r'` | Installer strips CR; re-run with `bash`, not a broken `./` from FAT |
| Permission errors under `/opt/stonepi` | Re-run installer as root (`sudo bash …`) |

Application units (enabled on boot):

- `stonepi-auth`
- `stonepi-dashboard`
- `stonepi-newscast`
- `stonepi-fileserve`
- `stonepi-eventtrakr`
- `stonepi-pinboard`
- `stonepi-studio`
- `stonepi-pricescout`
- `stonepi-sportguide`
- `stonepi-pricewatch`
- `stonepi-library`
- `stonepi-ripple`
- `stonepi-radio` (Odio runs as its own units under the user `odio`)

Platform units (enabled on boot):

- `stonepi-notify` — Displays / TRMNL / ntfy / Sidekick
- `stonepi-agentlink` — Pebble and other agent devices (loopback `:8015`; devices reach it through nginx at `/agent/pebble/v1/`). Speech is an optional extra: Notify → Sidekick → **Set up speech** (or `sudo stonepi-speech-setup`) installs faster-whisper, Piper and a voice (64-bit OS only)
- `stonepi-recover` — Recovery Console on `:8099`
- `stonepi-carthing` — Car Thing panel; not enabled by the installer, Notify switches it on and off (Notify → Displays → Car Thing)
- `stonepi-failover-monitor` — points `/` at Recover while Dashboard is down
- `stonepi.target` — groups every StonePi unit

Library reader: `stonepi-kiwix` (kiwix-serve on loopback `:8014`) is installed but not enabled; the Library helper enables and starts it once offline content is installed. Without content it is inactive by design.

Backup units: `stonepi-backup` (USB, runs on insert; the optional weekly `stonepi-backup.timer` is off by default) and `stonepi-local-backup` + `stonepi-local-backup.timer` (timer only when enabled in **Settings → Backup**).
