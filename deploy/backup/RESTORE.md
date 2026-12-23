# StonePi SD-card recovery

StonePi backups are consistent snapshots, not a live `dd` of the running card.

For a brand-new OS install of the apps themselves, follow [../INSTALL.md](../INSTALL.md) first.

## Backup kinds

| Kind | Where | Retention | Purpose |
|------|--------|-----------|---------|
| **Local** | `/var/backups/stonepi/current` | Single copy (replaced each run) | Convenience restore / Recover when the SD still boots |
| **USB (offline)** | `/mnt/stonepi-backup/RaspberryPi-Backup/<stamp>/` | Accumulates stamps on the stick | Survives SD failure |
| **Network** | `<share>/<folder>/<hostname>/stonepi-<hostname>-<date>.tar.zst` on an SMB share or SFTP server | Newest N copies (default 4), optional age limit | Survives SD failure and a lost stick |

Local does **not** survive SD-card death — keep USB or Network copies for disasters.

Enable and schedule local backups under **Dashboard → Settings → Backup**. Network (set up on the same page) sends each new local backup to the share right after it finishes, uploads it as one file, reads it back and checks its SHA-256 before old copies are removed. A USB stick labelled `STONEPI-BACKUP` gets a copy of the latest local backup when you plug it in (apps keep running); if that backup is older than the USB card's setting (24 hours by default), a fresh local backup runs first. `sudo stonepi-backup --usb-full` still makes a separate full USB backup.

## Granular restore (preferred)

1. Flash Raspberry Pi OS onto a replacement SD card and boot it.
2. Copy this repository onto the Pi (see [INSTALL.md](../INSTALL.md)).
3. Run `sudo bash deploy/install.sh --hostname stonepi`.
4. Plug in the USB drive labelled `STONEPI-BACKUP`.
5. Mount it and run:
   `sudo stonepi-restore /mnt/.../RaspberryPi-Backup/TIMESTAMP`
6. Reboot.

This restores `/var/lib/stonepi` (including Notify's Displays and phone-alert settings and the vault tree), `/etc/stonepi`, and the Nginx site. Application code comes from the installer. Restore chowns app data for all catalog users including `stonepi-notify`.

Radio's database (`radio.sqlite`: Home stations, favourites, speakers) is restored; its station-logo cache isn't backed up and refills as stations play. Odio, the player behind Radio, is set up again by the installer.

## What a restore does

`stonepi-restore` (also behind the Dashboard and Recover buttons):

1. **Checks the backup** while everything still runs: databases open, secrets decrypt, the Vault opens. If not, it stops there and nothing has changed. `--force` restores a backup that fails this check, except when a secret can't be decrypted (that still stops the restore and puts everything back).
2. **Stops the apps and copies the current data and settings** to `/var/backups/stonepi/before-restore` (root only; one copy, replaced by the next restore; without Library ZIMs, speech models and cached station logos, which a restore never touches). It needs room for that copy; `--no-safety-copy` skips it.
3. **Copies the backup in.** If any step fails, the safety copy is put back and the apps start again.
4. **Starts what was running or switched on** and checks it came back.

Changed your mind, or something looks wrong afterwards: `sudo stonepi-restore --undo` puts back the data and settings from just before the restore (anything changed since then is lost). Files in the live data that aren't in the backup are kept by a restore, and are still there afterwards.

If the power goes during a restore, run it again or use `--undo`: the safety copy from the interrupted run is kept.

## Restore drill checklist

Automated: `sudo stonepi-restore-drill` (or Dashboard → Settings → Backup → **Run restore drill**). Picks the newest local or USB snapshot when no path is given. It opens every database, decrypts every secret in memory, proves the Vault's key fits and compares checksums where the backup has them (USB), all without changing anything. `sudo stonepi-restore-drill --network [NAME]` (or **Check** beside a copy on the share) downloads a network copy, does the same and removes the download.

After restore (or periodically on a spare card), verify:

1. `stonepi status` — all catalog units active (auth, dashboard, notify, apps).
2. Open Health (`/overview`) — apps responding, disk/backup look sane.
3. **Notify → Phone alerts** (`/notify/alerts`): ntfy server still present; vault key `STONEPI_NTFY_TOKEN` configured if you used auth.
4. **Notify → Displays**: each TRMNL Display still has its webhook (vault `DISPLAY_WEBHOOK_URL`, `DISPLAY_WEBHOOK_URL_<ID>`). Optional: send a test notification from the bell's Preferences and **Push now** on a Display.
5. Confirm Displays list still has the built-in Dashboard display.

Vault secrets live under `/var/lib/stonepi/vault` and are included in the applications rsync; do not copy credentials into git or logs.

### Encrypted secrets (0.6.0+)

Each backup encrypts `vault.key` and the sensitive `/etc/stonepi` files listed in [`../SECURITY.md`](../SECURITY.md) (Backup). The unwrap key stays on the Pi at `/etc/stonepi/backup.key` and is omitted from every stamp.

- **Same Pi / local stamp:** restore as usual — the live `backup.key` decrypts the stamp.
- **New SD after a dead card:** install StonePi, then copy your offline `backup.key` to `/etc/stonepi/backup.key` (`sudo install -m 600 backup.key /etc/stonepi/backup.key`) **before** `stonepi-restore`. A fresh install's new key cannot unwrap an old stick.
- **Check the key's strength** (keys made by older installs can be short): `sudo head -c 32 /etc/stonepi/backup.key | tr '\000\n' '\n\n' | head -n1 | wc -c` should say 17 or more.
- **Replace a weak key:** move the old one to `/root/stonepi-backup.key.old` (never leave it in `/etc/stonepi`: anything there except `backup.key` goes into backups), run `sudo sh -c 'umask 077; openssl rand -hex 32 > /etc/stonepi/backup.key'`, save the new key off the Pi and make a new backup. Older backups still need the old key.
- **Older plaintext backups** (no `*.stonepi-enc` files) still restore without a key.

## In-Dashboard restore

Settings → Backup lists **local + USB** snapshots. **Restore** runs `stonepi-restore` via the privileged helper (see [What a restore does](#what-a-restore-does)) as its own unit, `stonepi-restore-job`, because the restore stops the Dashboard too; the page shows **Last restore** (done / failed, from `/var/lib/stonepi/last-restore.txt`) once it's back. Logs: `journalctl -u stonepi-restore-job` (network copies: `-u stonepi-network-restore`). Prefer a successful restore drill first.

**Copies on the share** (Settings → Backup → Show copies on the share) restore the same way: the helper downloads the copy to `/var/backups/stonepi/network-restore/`, checks its SHA-256 against the `.sha256` next to it, decrypts it if the whole copy was encrypted, unpacks it, runs `stonepi-restore` on it and removes the download.

## From a network share on a fresh SD card

1. Install StonePi as in [Granular restore](#granular-restore-preferred) steps 1–3, and copy `backup.key` from your offline copy to `/etc/stonepi/backup.key` (`root`, mode `600`).
2. Become root for the rest (`/root` is closed to other users): `sudo -i`
3. Fetch the copy by hand, for example over SMB (it asks for the share's password):
   `mount -t cifs //SERVER/SHARE /mnt -o username=USER,vers=3.0`
   `cp /mnt/stonepi/HOSTNAME/stonepi-HOSTNAME-DATE.tar.zst* /root/ && umount /mnt`
   (or `scp`/`sftp` from an SFTP server).
4. Check it: `cd /root && sha256sum -c stonepi-HOSTNAME-DATE.tar.zst.sha256`.
5. Unpack it: `mkdir /root/restore && zstd -d -c stonepi-HOSTNAME-DATE.tar.zst | tar -C /root/restore -xf -`
   (an encrypted `.tar.zst.enc`: `openssl enc -d -aes-256-cbc -pbkdf2 -iter 600000 -pass file:/etc/stonepi/backup.key -in FILE | zstd -d -c | tar -C /root/restore -xf -`).
6. `stonepi-restore /root/restore`, then `reboot`. Set up Network again in the Dashboard if the share's sign-in changed.

## Recovery Console (Recover)

When Dashboard is unhealthy, nginx redirects `/` to `/recover/` (also `http://stonepi.local:8099/` if nginx is down).

- Sign-in matches the StonePi login look; subtitle **Recovery Console**. More: [apps/recover/README.md](../../apps/recover/README.md).
- Username **`stonepi`**; password lives only in root-only **`/etc/stonepi/recover.passwd`** (set it from Dashboard → Settings → Vault) — **not** your portal or OS password.
- Admins already signed in on the portal may skip the form via SSO cookie.
- Home lists local and USB snapshots for restore.

## Full image restore (optional)

If you also keep an `rpi-clone` or RonR `image-backup` image on the same USB disk, restore that image to the new card first, then boot. Only take those images while `stonepi-backup` has stopped the application units.

Do not `dd` a mounted live SD card.

## USB disk identity

The backup script looks for filesystem **label** `STONEPI-BACKUP` (override in `/etc/stonepi/backup.conf`). It never uses `/dev/sda1` by name.

Format a USB disk once:

```bash
sudo mkfs.ext4 -L STONEPI-BACKUP /dev/sdX1
```

## Run a backup

**USB**

1. Format a USB disk with label `STONEPI-BACKUP`.
2. Plug it into the Pi — a udev rule starts `stonepi-backup` automatically.
3. Or run manually: `sudo systemctl start stonepi-backup`.

**Local**

1. Dashboard → Settings → Backup → enable schedule (daily/weekly) and save.
2. Or **Run local backup now** / `sudo systemctl start stonepi-local-backup`.

**Network**

1. Dashboard → Settings → Backup → **Network**: choose SMB or SFTP, enter the server, share/folder and sign-in (SMB username + password; SFTP uses a key the Pi makes: add its public key to the server's `authorized_keys`), save, **Test connection** (SFTP asks you to confirm the server's fingerprint the first time), then **Turn on network backup** (needs the Local schedule on).
2. It then runs after every local backup. **Send now** sends the latest local backup; if it's already on the share it only checks the copy is still there (**Send again** uploads it anyway).
3. Console: `sudo stonepi-network-backup` (`--force`, `--test`, `--list`), settings with `sudo stonepi-backup-helper network-config KEY=VALUE`, status with `sudo stonepi-backup-helper network-status`.

Stamps: `/var/lib/stonepi/last-local-backup.txt`, `last-usb-backup.txt` and `last-network-backup.txt`. A failed network copy never changes the local result; it shows as Attention in Health and sends the **Network backup failed** alert (Notify → approvals, on by default for new installs).

## Library (offline content)

**Always in every backup:** Library settings (`library.sqlite`), the content list (`backup-manifest.json`), `library.xml`, the Kiwix unit drop-in, the Library drive's fstab line (`manifests/fstab-library.txt`) and the Kiwix `.deb` packages (`packages/kiwix/`), so a restore can reinstall the reader without internet.

**Never in the per-run copy:** the ZIM files themselves (`/var/lib/stonepi/library/zim/` is excluded).

**Opt-in content backup** (Library → Settings → Backup, `INCLUDE_LIBRARY_CONTENT=1` in `backup.conf`): USB backups also copy ZIMs into one shared store, `RaspberryPi-Backup/library-content/`, beside the timestamped runs. Only new or updated files are copied (checked against the recorded size + SHA-256). Removed titles are pruned after a successful copy. The store can be on the same drive as the content; that's a full second copy. A copy that doesn't fit or fails marks the run `STATUS=partial`, and the platform data is still good.

**On restore** (`stonepi-restore DIR`):

1. Kiwix is reinstalled from `packages/kiwix/*.deb` (falls back to apt).
2. The Library drive's fstab line is restored if that drive is plugged in.
3. ZIMs are copied back from `library-content/` into the recorded content folder. If that drive isn't connected, they go to the microSD (`/var/lib/stonepi/library/zim`).
4. On start, the Library app reconciles: it finds files that moved and restarts the reader. Anything still missing shows as **Missing**, with Remove, or install again from Browse.

Skip the content copy with `stonepi-restore DIR --no-library-content`. The restore drill checks the content store against its manifest (sizes only).
