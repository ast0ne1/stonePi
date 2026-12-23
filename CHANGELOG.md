# Changelog — StonePi platform

Platform version lives in [`VERSION`](VERSION). App zips use each app’s `__version__` (see `scripts/build_release_zips.py`).

## Unreleased

### What's new

**Dashboard**
- **Edit the prompts behind AI jobs** in Settings → AI: NewsCast's summaries, translation and importance scoring, and Pebble's personality. Try a prompt before saving, and restore the default any time.
- **A tidier AI page:** Jobs, Model order and Providers tabs, with details that open when you need them.

**NewsCast 0.0.14**
- Summaries keep names and titles as the article gives them and don't talk about "the source text".

### Added
- `stonepi_ai.prompts`: default prompts, fixed rules and the admin's edits (`ai-prompts.json` in the Vault folder).

## 0.8.0 — 2026-12-23

**Your backups can now leave the Pi by themselves, and restoring one is much safer. The Car Thing gets a fish tank, holiday scenes and Spotify by NFC tag.** Phone alerts can go through your own ntfy server.

### What's new

**Dashboard: backups you can rely on**
- **Network backup:** after each local backup, a copy goes to a NAS or another computer (SMB or
  SFTP). It's read back and checked before old copies are removed.
- **Local, USB and Network** sit side by side in Settings → Backup, each with its status, last run
  and one main button. A USB stick now gets a copy of the latest local backup while the apps keep
  running.
- **Check** a copy without restoring it: it opens every database and secret, then says **Passed**, or
  **Failed** and why.
- **Safer restores:** the backup is checked before anything stops, your current data is kept as a
  safety copy, and everything is put back if a step fails. `sudo stonepi-restore --undo` goes back
  afterwards.
- **"Backup in progress"** with a progress bar while a backup has the apps paused, instead of an error
  page or failover.

**Car Thing**
- **Pocket Tank:** a living pixel-art fish tank as the screensaver, a full-page widget or an app you
  open. By StratoBuilds, for noncommercial use.
- **Season's Greetings:** a Christmas tree that fills up through December and a hanukkiah lit night by
  night, on the screensaver or as a widget.
- **NFC tags:** put a tag with a Spotify playlist or album on a USB reader and it starts playing.
- **A simpler Idle page** in Notify → Displays → Car Thing: switches show their settings only while on.

**Notify: phone alerts**
- **Your own ntfy server:** sign in with a password or an access token, and everyone names their own
  topic.
- **Everyday alerts make a sound,** such as reminders and new notices. Quiet hours still silence them.
- **Backup alerts** for admins when a network copy fails, or when one is sent.

**PriceScout 0.0.10**
- **One alert per shop** when several leaflets come out together.

**Security**
- **Stronger backup keys** on new installs. Keys made by older versions can be very short: see
  Upgrading.
- The network share's sign-in is encrypted in backups like the other secrets.

**Licence:** StonePi now has one: the GPL-3.0 for its own code.

**Upgrading from 0.7.0:** re-run the installer
(`curl -fsSL https://stonepi-install.vercel.app/install.sh | sudo bash -s -- --reinstall`). It adds the
tools network backup and Pocket Tank need (`cifs-utils`, `sshfs`, `zstd`, `gcc`, `make`). Then check your
backup key's strength and replace a weak one: the commands are in
[`deploy/backup/RESTORE.md`](deploy/backup/RESTORE.md). Existing keys are never changed for you.

### Added
- **Safer restores:** `stonepi-restore` checks the backup before it stops anything (databases open,
  secrets decrypt with this Pi's `backup.key`), keeps a safety copy of the current data and settings in
  `/var/backups/stonepi/before-restore`, and puts everything back if a step fails.
  `sudo stonepi-restore --undo` goes back to it afterwards.
- **A restore drill that proves the backup works:** it opens every database, decrypts every secret,
  checks the Vault opens and, for USB copies, compares every file's checksum. **Check** beside a copy on
  the network share downloads it, runs the same drill and removes it again. New `stonepi-backup-verify`.
- **Car Thing: NFC tags for Spotify (F31).** A PN532 reader on the Pi's USB starts the Spotify playlist or
  album on a tag. `stonepi-carthing` joins the `dialout` group.
- **Car Thing: Pocket Tank (F32).** Pocket Tank on the panel as a screensaver, mini-app and full-page widget, with their art and model, by StratoBuilds under the PolyForm Noncommercial License (credited in the README). The installer builds its helper on the Pi (`gcc`, `make`). `stonepi_display` adds the `pocket_tank` saver, widget and `open:pocket_tank`.
- **Phone alerts on your own ntfy server:** Notify → Phone alerts signs in to a hosted ntfy with a
  **username and password** or an **access token** (both kept in the Vault) and checks it can send
  before saving, with a plain reason when it can't (wrong sign-in, missing access, unreachable).
  On your own server everyone **names their own topic** on their Notifications page: always
  `stonepi-…`, pre-filled with their username, changeable at any time and checked by sending to it,
  so one access rule (`stonepi-*`) covers StonePi. After a move between servers, people are asked
  to pick a topic again; alerts never go to a topic set up on the old server. ntfy.sh is unchanged.
- **Network backup (F26):** Settings → Backup now shows **Local**, **USB** and **Network** as three
  cards with the same shape (status, last run, where, size, one main action). Network sends the
  latest local backup to an **SMB share** (username + password) or an **SFTP server** (a key the Pi
  makes; the server's host key is confirmed once from Test connection) after every successful local
  backup, as one `tar.zst` file. The upload is read back over the network and its SHA-256 matched
  before it gets its final name and a `.sha256`; only then are old copies removed (keep the newest
  N, default 4, optional age limit; the newest copy always stays and other files in the folder are
  left alone). If the latest local backup is already on the share, a run only checks it is still
  there; **Send again** uploads it anyway. Up to 3 attempts; a failed network copy has its own stamp
  (`last-network-backup.txt`), never changes the local result, shows as Attention in Health and
  sends the new **Network backup failed** alert (admins; **Network backup sent** is opt-in).
  Optional whole-copy encryption with the backup key. **Copies on the share** can be listed and
  restored from the Dashboard (downloaded, checked, then restored like a snapshot). Console:
  `stonepi-network-backup` and new `stonepi-backup-helper` commands.
- **USB copies the local backup:** plugging in `STONEPI-BACKUP` now copies the latest local backup
  to the stick and checks every file, so the apps keep running. If that backup is older than the USB
  card's setting (24 hours, 3 days, 7 days or never; default 24 hours) or missing, a fresh local
  backup runs first (which also sends the network copy). `stonepi-backup --usb-full` keeps the old
  separate full run.
- **Car Thing: Season's Greetings (F30).** A Christmas tree and a hanukkiah with a thought for the
  day, as a screensaver takeover during the holidays and a full-page widget. `stonepi_display`
  adds the `seasons` saver options (off by default) and the `seasons` widget.

### Changed
- **A backup no longer looks like a breakdown:** while one has the apps paused, visitors see "Backup in
  progress" with a progress bar and go back to the Dashboard by themselves, failover waits (up to 30 minutes), and Recover
  says so and switches off restart, stop, restore and reboot (B22). The apps also start again sooner,
  before secrets are encrypted and the Library's packages download.
- **Notify → Car Thing → Idle** is simpler: plain times, one Screensaver section, and a switch for each
  optional part that shows its settings only while on.
- **Settings → Backup → Network** shows a short summary once it's set up, with the form folded away.
- **Backups:** network sign-in in `/etc/stonepi/backup-network/` is encrypted in backups like the
  other secrets. Saving the local schedule no longer drops other settings from `backup.conf`.
- **Licence:** StonePi's own code is now under the **GPL-3.0** ([LICENSE](LICENSE)). Parts made by others keep their
  own terms, listed in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md); Pocket Tank stays noncommercial.
- **Install:** adds `cifs-utils`, `sshfs`, `zstd`, `gcc` and `make`.

### Fixed
- **Backup key strength:** new installs make `backup.key` as text. The old random-bytes key could contain
  a newline or zero byte, and `openssl` ignores everything after the first one, which left some keys very
  short. Existing keys are not changed; `deploy/backup/RESTORE.md` says how to check and replace one.
- **Restore copies every file:** one with the same size and modified second as the live copy could be skipped.
- **Restore** also stops and starts the Car Thing and AgentLink and resets who owns their files (on a
  new card they could end up unreadable), no longer lets an old database log overwrite restored data, and
  keeps the current web server settings if the backup's don't work. Services that were switched off stay
  off. Backups wait for a restore to finish.
- **Run now** starts the backup in the background and brings you back to Settings → Backup afterwards. It
  used to wait for the backup, which stops the Dashboard (B26).
- **PriceScout** sends one alert per shop when several leaflets come out together (B23).
- **Phone alerts:** everyday ones went out at a priority that plays no sound (B24), and an alert no one has
  chosen no longer shows as failed (B25). Notify → History shows local time.
- Turning phone alerts off, running a local backup, and re-sending or turning off the network backup
  ask for confirmation again (B20).
- **Notify → Car Thing:** Re-pair, Disconnect Spotify, and Delete/Restore for configs work again
  instead of answering "Unknown action." (B19).
- **Restore from the Dashboard** (local and USB snapshots) now runs as its own unit
  (`stonepi-restore-job`). It used to run inside the Dashboard, which the restore stops, so it
  could be cut off after the apps were stopped. Settings → Backup shows the last restore's result.
  The helper also checks the real path, so `..` can't reach outside the backup folders.

### App versions in this cut

Platform: **0.8.0**

| System (ships with platform) | Version |
|-----|---------|
| dashboard | 0.8.0 |
| auth | 0.8.0 |
| notify | 0.8.0 |
| agentlink | 0.8.0 |
| recover | 0.8.0 |
| carthing | 0.8.0 |

| Apps | Version |
|-----|---------|
| newscast | 0.0.13 |
| fileserve | 0.0.10 |
| eventtrakr | 0.0.11 |
| pinboard | 0.0.10 |
| studio | 0.0.10 |
| pricescout | 0.0.10 |
| sportguide | 0.0.11 |
| pricewatch | 0.0.9 |
| library | 0.0.9 |
| ripple | 0.0.12 |
| radio | 0.0.11 |

| Packages | Version | Why |
|----------|---------|-----|
| stonepi_display | 0.11.0 | the `pocket_tank` and `seasons` savers and widgets, `open:pocket_tank` |
| stonepi_notify | 0.2.0 | own ntfy server sign-in, named topics, one audible priority for everyday alerts |
| stonepi_watch | 0.2.0 | network backup status and age for Health |
| stonepi_contracts | 0.2.2 | the network backup sent and failed alerts |

Unchanged: stonepi_ai 0.2.0, stonepi_audit 0.1.0, stonepi_auth 0.5.0, stonepi_automations 0.1.1, stonepi_browser 0.2.0, stonepi_update 0.1.1, stonepi_vault 0.2.0.

## 0.7.0 — 2026-11-29

**Pixel World: your apps as a little isometric town, on the Dashboard, a Homepage screen and the Car Thing. The Car Thing also gets a TV remote.** NewsCast lays the day out as a front page you can print; SportGuide finds international rugby; FileServe pages can be shared within the household and kept to the home network; Ripple posts can say when something happened; and Platform AI can share one local model server between all its jobs.

### What's new

**Dashboard: Pixel World**
- **World** (`/world`): a 4×4 isometric pixel town with the StonePi hub in the middle and a plot
  for each app, whose beacon shows how that app is doing. A compact list on small screens.
- **On a Homepage screen:** mint a display token under Settings → Pixel World and put the kiosk
  in a Homepage iframe. The **Homepage embed origins** box decides which machines may embed it
  (this Pi only by default).
- **On the Car Thing:** turn on Settings → Pixel World → Car Thing, then pick **Pixel World** as
  the Idle style or add it as a full-page widget (Notify → Displays → Car Thing). The town is
  drawn live on the panel, not as a screenshot.
- **Show World in the nav** (Settings → View options) hides the menu item if you don't want it.

**Car Thing and Notify**
- **IR remote:** teach a Flirc USB receiver its remote once with the Flirc app on a computer,
  plug it into the Pi, and the remote drives the panel from across the room: pages, OK and
  Back, and play/pause and volume for Spotify and Radio, even while the panel sleeps. Learn and map buttons in Notify → Displays → Car Thing → **Remote**.
- **Remote on the Music and Radio players:** Left/Right change pages until Up or Down highlights
  a control; then the arrows move between the on-screen controls and OK presses one. Back
  clears the highlight first.
- **TRMNL Display preview** in Notify is styled again (fixed below).

**NewsCast 0.0.13**
- **Front page** (`/paper`, the newspaper button beside search): the day's stories as a
  broadsheet with a masthead, dateline, weather and a lead story with its photo. Read **Live**,
  the **Briefing**, or the **Paper** as it was published, back issues included.
- **Side boxes:** Weather, What's on, Sport, Reminders and Price alerts, from your own apps, in
  the order you choose (Settings → General → Front page, where you can also make NewsCast open
  on the front page).
- **Print** on A4 (three columns) or A3 (five), black on white, across as many pages as the
  stories need.
- **Old papers leave the reader queue** once they're older than Keep papers on reader.
- **ABC stories** no longer open with a wall of cricket scores.

**SportGuide 0.0.11**
- **International rugby** from World Rugby: Nations Championship, Nations Cup, men's and women's
  Tests and sevens, with channels from AusSportGuide.
- **Times in your timezone** on Settings → Sources; morning kick-offs from AusSportGuide are no
  longer 12 hours late; no more always-LIVE card made from the page footer.

**FileServe 0.0.10**
- **Upload size** is a setting (10–512 MB, default 100) under Settings → Network.
- **Share a page with the household:** recipients find it under **Shared with me** and skip its
  password when signed in.
- **Keep it on the home network:** a switch refuses FileServe and hosted pages from outside the
  private LAN, Tailscale included.
- **A StonePi sign-in for password-protected pages** in the browser, instead of the system
  popup (games and other non-browser clients still use Basic).

**Ripple 0.0.12**
- **When it happened:** an optional date on a post, shown in the feed and on the family's
  screen, so you can post about last weekend. The newest post stays the one posted last.

**Platform AI and Pebble (AgentLink)**
- **One local model server for every job:** the Ollama provider (now **Ollama or compatible
  server**) can sit behind a shared server with an optional key and its own HTTPS certificate,
  which you check and trust in Settings → AI. It shows the server's status, and is told whether
  a job is someone waiting or background work.
- **Local requests don't count** toward the monthly AI limit any more; only cloud ones do.
- **Pebble's Question planning** has its own model order, and one slow answer no longer benches
  a model for every app.

**Every app**
- **Studio 0.0.10, Library 0.0.9, PriceScout 0.0.9:** the shorter phone bottom nav from 0.6.0
  now comes with their own version numbers, so app updates pick it up. Studio's sites use
  classic scripts so they load in FileServe's sandbox.

**Security**
- **Admin-set nginx values live in `/etc/nginx/snippets/`** and are written by two locked-down
  root helpers that keep the old file if nginx rejects the new one; FileServe runs in a systemd
  sandbox with one narrow sudo rule.
- FileServe's `/files/` no longer carries the platform CSP (hosted Sites keep their own sandbox
  CSP, so WASM games load), and it sends CORS for the sandbox.
- The Pixel World kiosk token is never put in a URL, and Ripple's `/api/display` is refused at
  the public edge.

**Upgrading from 0.6.0:** re-run the installer
(`curl -fsSL https://stonepi-install.vercel.app/install.sh | sudo bash -s -- --reinstall`). It moves
an existing upload limit and embed list into `/etc/nginx/snippets/` and installs the helpers.
FileServe 0.0.10's upload-size setting needs platform 0.7.0: update the platform first.

### Added
- **Pixel World (F19):** Dashboard `/world` paints the v1.2 town sprites (shared + plots + pieces);
  same `state.json`, kiosk token and Settings tab. Homepage surface gates the display token; mint
  no longer puts the token in the URL. **Car Thing Idle style + full-page widget** draw the town
  live on the panel (compositor + Dashboard house state over loopback); Settings → Pixel World →
  Car Thing is a real surface toggle; `stonepi_display` gains the `pixelworld` saver and widget.
- **Homepage embed origins** (backlog U50): Settings → Pixel World lists the Homepage machine
  origin(s) allowed to iframe `/world`; saving rewrites `/etc/nginx/snippets/stonepi-world-embed.conf` via
  `stonepi-world-embed-helper` (nginx reload). Default allowlist is `'self'` only.
- **FileServe** (backlog U44, U46–U48): configurable upload size (10–512 MB, default 100) synced
  to nginx `/files/`; branded page login (Basic kept for non-browser clients); share a Hosted
  Pages card with household users (Shared with me); Settings toggle to refuse access outside
  the private LAN.
- **Admin-set nginx values survive updates:** the FileServe upload limit and Pixel World embed
  origins live in `/etc/nginx/snippets/` (`stonepi-fileserve-body.conf`,
  `stonepi-world-embed.conf`), not the shipped tree. The installer seeds the defaults only when
  missing and carries an older `/opt/stonepi/deploy/nginx/` value across once. Both helpers keep
  the previous file if `nginx -t` rejects the new one.
- **Ripple** (backlog U35): optional “When it happened” date on posts; feed and display labels
  use it; newest/hero stays by when you posted.
- **Car Thing IR remote** (backlog F24): a Flirc USB IR receiver plugged into the Pi, with its
  remote, drives the Car Thing panel and plays, pauses and changes the volume of Spotify and
  StonePi Radio, also while the panel sleeps. Map buttons in Notify → Displays → Car Thing →
  Remote. `stonepi_display`: Car Thing configs gain `remote.keys` (key, name, action). The Car
  Thing udev rule also lets the panel service read the receiver. **Hybrid focus on Music/Radio
  players:** Left/Right keep changing pages until Up or Down highlights a control; then the
  D-pad moves among on-screen controls by position; Back clears focus first (second Back
  leaves). Home cards and lists are unchanged.
- **Platform AI (`stonepi_ai`) and a shared local model server** (backlog F23). The Ollama
  provider can now sit behind a server or proxy that several jobs share:
  - **Optional server key:** `OLLAMA_API_KEY` in Settings → Vault → AI is sent as a bearer key
    (chat and the model list). Plain Ollama still needs none.
  - **Trusted certificate:** Settings → AI → Ollama can pin the certificate of an `https://`
    server with its own CA or a self-signed certificate (**Fetch from server**, compare the
    SHA-256 fingerprint, **Trust this certificate**). Fetch takes what the server publishes at
    `/cert.pem` (its CA), else the certificate it presents, and checks it really verifies the
    server under its name before you trust it. Only that certificate is accepted for the URL;
    the system store and other providers are untouched. A key over plain `http://` gets a
    warning.
  - **What the job is:** calls to a local server carry `X-StonePi-Function`, `X-StonePi-Class`
    (`interactive`, `batch` or `long`, declared per function in the catalog) and
    `X-StonePi-Tier`, so a shared server can answer people before background work. Cloud
    providers never get these.
  - **Pebble's planner is its own job,** `pebble.plan` (Question planning), so it can have its own
    model order. An existing Pebble model order is copied to it once.
  - **Thinking off for Ollama:** requests send `reasoning_effort: "none"` (small thinking models
    otherwise return empty answers); a server that refuses the field is retried without it.
  - Settings → AI warns when a Studio job (long output) has a local model first.
  - **Local requests no longer count toward the shared monthly AI limit:** it's a guard on
    cloud requests, and Ollama ones cost nothing. A job that falls back from the local server to
    the cloud counts once; at the limit, local models keep working.
  - The provider is now called **Ollama (or compatible server)**, and its row shows the server's
    own status (running, waiting, loaded model) when the server reports one at `/health`.

### Fixed
- **Platform AI: one slow answer no longer benches a model for every app** (backlog B14). A
  timeout the job chose itself (Pebble's 6 s planner, the Test button) now only moves that job to
  the next model; a timeout at the default, or no connection, still cools the model off.
- **Platform AI: a busy shared server** (error code `gateway_busy`) moves that job to the next
  model without cooling the server off for other apps; NewsCast's catch-up stops and resumes on
  its next refresh.
- **Notify: the TRMNL Display preview is styled again on the Pi.** The platform CSP added in
  0.6.0 blocked the TRMNL framework (CSS, JS and fonts from `https://trmnl.com`), so the builder
  preview showed bare text while the device itself rendered fine. nginx now allows `trmnl.com` in
  `script-src`, `style-src` and `font-src`.
- **NewsCast** (0.0.13): front-page print runs to as many pages as the stories need; ABC's
  score rail is dropped from articles (B18). **SportGuide** (0.0.11): AusSportGuide 24-hour
  times, Featured events, competition-line leagues, the footer LIVE card (B17) and UTC
  "Updated" times (B16).

### Security
- **FileServe `/files/`:** nginx no longer attaches the platform CSP on that location (other
  security headers kept, HSTS on TLS). Hosted Sites use FileServe's sandbox CSP alone so WASM
  games are not blocked by the platform `script-src`; FileServe also sends CORS on hosted
  responses and page Basic-auth 401s for the opaque sandbox.
- **Root helpers:** `stonepi-fileserve-upload-helper` takes only `apply <MB>` (sudoers argument
  match on sudo 1.9.10+, range re-checked, fixed path, journal log); `stonepi-world-embed-helper`
  only writes the embed snippet. Both run `nginx -t` and restore the previous file on failure.
  `stonepi-fileserve.service` runs sandboxed.
- **Pixel World:** a minted kiosk token is shown once on Settings (not in a redirect URL), the
  kiosk cookie is `Secure` on HTTPS, and the token is refused when the Homepage surface is off.
- Ripple's `GET /api/display` is denied at the public edge; the Car Thing reads the town from
  Dashboard's signed internal `GET /api/internal/world/state` over loopback.

### App versions in this cut

Platform: **0.7.0**

| System (ships with platform) | Version |
|-----|---------|
| dashboard | 0.7.0 |
| auth | 0.7.0 |
| notify | 0.7.0 |
| agentlink | 0.7.0 |
| recover | 0.7.0 |
| carthing | 0.7.0 |

| Apps | Version |
|-----|---------|
| newscast | 0.0.13 |
| fileserve | 0.0.10 |
| eventtrakr | 0.0.11 |
| pinboard | 0.0.10 |
| studio | 0.0.10 |
| pricescout | 0.0.9 |
| sportguide | 0.0.11 |
| pricewatch | 0.0.9 |
| library | 0.0.9 |
| ripple | 0.0.12 |
| radio | 0.0.11 |

| Packages | Version | Why |
|----------|---------|-----|
| stonepi_ai | 0.2.0 | shared local model server: optional bearer key, pinned HTTPS certificate, job function/class/tier headers, `busy` fall-over, thinking off for Ollama, local requests exempt from the `llm` limit, server status; a caller's own timeout no longer benches the model (B14) |
| stonepi_display | 0.10.0 | Car Thing `remote.keys` (IR remote), the `pixelworld` Idle style and full-page widget |

Unchanged: stonepi_audit 0.1.0, stonepi_auth 0.5.0, stonepi_automations 0.1.1, stonepi_browser 0.2.0, stonepi_contracts 0.2.1, stonepi_notify 0.1.1, stonepi_update 0.1.1, stonepi_vault 0.2.0, stonepi_watch 0.1.0 (test and sample names only). `stonepi_brand` (static files) adds the font licences.

## 0.6.0 — 2026-11-01

**Radio, the household's internet radio — on your phone, a speaker, or the Pi — and a Car Thing that plays it in real Winamp skins.** EventTrakr opens on a map of the week; Pinboard becomes a board you can lay out freely; Ripple tells the family about holidays and when to call; Pebble answers sport and price questions; and platform security is tighter across CSRF, sessions, backups, Recover, and the firewall.

### What's new

**Radio 0.0.11 (new app)**
- **Play on:** listen on **This device** (with lock-screen controls and AirPlay from an iPhone or
  Mac), on a **speaker** on the home network (DLNA, e.g. iEAST AudioCast M5), or on **StonePi**
  itself. What's playing moves with you when you switch.
- **My Radio:** the household's **Home stations** (admins look after them) and **My favourites**
  (each person's stars) on one page.
- **Discover:** popular in your country, trending now, more like your favourites, and genres that
  really are that genre, from Radio Browser.
- **Now Playing:** the station's logo and the song on air, play/pause, stop, volume and four
  presets; a player bar on every page that opens it, and no pause when you change page.
- **On the Pi:** Radio plays through **Odio**, which the installer sets up. It also makes the Pi
  an AirPlay and Spotify Connect speaker on the home network.

**Car Thing and Notify**
- **Radio on the Car Thing** in **real skins**: Classic Winamp (2.91), Nintendo AMP BOY,
  RealPlayer and TouchAmp, drawn from the original skins and filling the panel, with the station's kbps and kHz in their boxes. The main window
  shows on its own; **PL** opens the playlist with your presets. Plain follows the panel theme.
  Radio plays on the panel's own **Play on** speaker, and the dial turns its volume.
- **Each player can wear the other's look:** Spotify in a Radio skin, or Radio in Spotify's Now
  Playing look (Look → Music / Look → Radio). The artwork screensaver follows the choice.
- **Audio launcher:** one page with Spotify and StonePi Radio cards; Back returns to it.
- **Web pages keep their captures:** each page has its own refresh time (15 minutes at least).
  The TRMNL reuses a capture until then; the Car Thing shows "Updated 14:05" with a ↻ button.
  This also settles the slow captures (backlog U22): a page is captured once per refresh
  time and shared, instead of on every push.
- **Spotify in a Radio skin** works like Winamp: Previous / Next skip tracks, Shuffle and
  Repeat toggle, the time counts the track and the position bar follows it.
- **System** groups services under System and Apps, with every app's icon.
- **TRMNL:** the time in a dashboard's footer reads "Updated 14:05".

**EventTrakr 0.0.11**
- **A map of what's on this week** is the new home page: pins on venues, a week card with a bar
  per day, filters, and "Wrong place?" to move a pin.
- **Deduplication — one card per night out.** Listings from several sources that are the same
  event merge into one, with **Also on: BrugByen** (and a link) for the others; **×** splits a
  source back off if they aren't the same. The same source listing the same start under two
  titles folds into one card too.
- **Exhibitions and other runs stay on** until their last day.
- **Copenhagen's 12 local committee calendars**, with two new categories: Committee meetings and
  Flea markets.

**Pinboard 0.0.10**
- **Canvas:** lay the board out freely: drag and resize cards and areas, zoom and pan, and
  double-click to add a card there. It fills the window on a laptop.
- **Links, notes, reminders and checklists** as cards, with link previews, four pin colours and
  styles, and Done.
- **Add links from anywhere:** a bookmarklet, an iPhone Shortcut, or Android's share sheet.
- **Users permission** renamed to **Add and pin cards** (was "Post notices"; same capability id).

**Ripple 0.0.11**
- **Holidays:** upcoming public holidays, ours and the family's, as a short note on their
  TRMNL ("Christmas Day · Fri 25 Dec · both"), with a region for holidays that only apply to
  part of a country. Fetched once a day from Nager.Date.
- **Good time to call:** set our sleep and work hours, and the board says "Good time to call
  · until 23:00 your time" or "We're asleep · back from 07:00 your time", in their time.

**Pebble (AgentLink), SportGuide 0.0.10 and PriceWatch 0.0.9**
- **Sport:** "any football on tonight?", "when do Arsenal play next?", with channels and your
  teams first.
- **Prices:** "has the TV dropped yet?", from PriceWatch's last checks (no Bright Data quota).
- Both are off for each Pebble until switched on in Notify → Sidekick.
- **Sidekick → What Pebble can use** is grouped by app (StonePi, Weather, EventTrakr, Pinboard,
  NewsCast, SportGuide, PriceWatch) with switch toggles.

**Every app**
- Radio is on Home, in the app switcher, Health, Services, Recover, backups and the `stonepi` CLI.
- Health → Listening expects Odio's ports once it's installed.
- **Phone bottom nav sits lower:** the bar no longer stacks the home-indicator inset twice, so it
  takes less height; sheets, the + button and toasts clear the shorter bar.

**Security**
- **CSRF on every save:** NewsCast and EventTrakr now check the CSRF token on every signed-in
  form and background save, not just sign-in, so another page on the household address can't
  act as you. Every other app already did; the Car Thing preview in Notify only takes JSON.
  CSRF also requires Origin/Referer to match Host, so a page on another port can't reuse the
  readable `stonepi_csrf` cookie. Log out is POST + CSRF too (a forged GET no longer signs
  you out).
- **Session claims stay fresh:** demoting an admin, changing app grants, disabling an app for
  the household, or deleting a person revokes sessions so cookie `adm`/`apps`/`perms` can't
  linger for up to 14 days. An unreadable revocation ledger fails closed.
- **No silent `admin`/`admin`:** Auth generates a random first password when `ADMIN_PASSWORD`
  isn't set (run-dev still uses admin/admin on purpose).
- Notify's loopback event ingest and TRMNL push, and Dashboard's Car Thing restart/details,
  use signed internal v2 (body hash) when the session secret is set.
- Odio's own API has no sign-in, so it listens on loopback only; the firewall drops its, myMPD's
  and MPD's ports everywhere but the Pi itself, and allows AirPlay and Spotify Connect from the
  home network and tailnet only.
- Radio's stream relay links are signed, one stream each, for six hours, at most four at once;
  stations can't point at the Pi's own services, and station logos are fetched and served by
  Radio so pages load nothing from other sites.
- **Backup secrets encrypted:** each stamp encrypts `vault.key` and sensitive `/etc/stonepi`
  files with a Pi-local `/etc/stonepi/backup.key` that never leaves the Pi; keep an offline
  copy for SD-card disaster recovery.
- **SSH and Cockpit** accept only private/LAN/tailnet source ranges (same set as Recover), not
  the open internet.
- **Recover:** password at rest is Argon2 (legacy plaintext rehashed); the log view masks
  password/token-like journal values.
- App `cryptography` pins aligned to **50.0.1** (NewsCast, EventTrakr, FileServe).

### Added
- **Radio** (`apps/radio`, `stonepi-radio`, port 8016, loopback): nginx `/radio/` in both
  configs (its `/api/display` blocked at the edge) and `/radio/relay/` unbuffered on port 80 too;
  systemd unit in `stonepi.target`, backup (`radio.sqlite`; not the logo cache) and restore,
  Recover, the `stonepi` CLI and run-dev. Signed internal API for the Car Thing
  (`/api/internal/now|play|transport|volume|outputs|art`).
- **Odio for Radio:** `deploy/stonepi-odio-setup.sh` installs a pinned, hash-checked Odio
  release as the user `odio` (PulseAudio, MPD, myMPD, the Odio API, AirPlay, Spotify Connect),
  run by the installer after the firewall; `--no-odio` skips it.
- **Car Thing:** Radio widget and screen (four bitmap skins from skins.webamp.org plus Plain,
  `fitSkins()` scaling, PL toggle), the Audio launcher widget, Radio on the artwork screensaver,
  `GET /radio/art`, and the look settings (`music.look_from`, `radio.look_from`).
- **Web page refresh:** `refresh_min` on each page (15–1440), `stonepi_display.refresh_seconds`
  and `webcapture.capture_timed` (with `X-Captured-At` to the Car Thing), the panel's
  `GET /web/{page}.json` stamp and `?fresh=1`.
- **Agent reads:** a signed `POST /api/internal/agent` in SportGuide (`get_sport`,
  `get_my_teams`) and PriceWatch (`get_price_alerts`); AgentLink's `get_today` gains a sport line.
- **EventTrakr:** `places`, `event_sightings` and `dedupe_exclusions` tables; Leaflet 1.9.4
  served from the app; Nominatim lookups (one a second, 150 a run).
- **Pinboard:** `pinboard.sqlite` (the old `pinboard.json` imported once and kept as
  `pinboard.json.migrated`), link previews saved on the Pi, a web app manifest.

### Changed
- **EventTrakr opens on the map** (`/`); the Agenda stays at `/agenda`.
- **The Car Thing's web screensaver** follows the page's refresh time; its own 1–5 minute
  setting is gone.
- **Radio on the artwork screensaver** shows its skin by default (Look → Radio → Now Playing for
  the look it had).
- **Omitron** is removed from the Car Thing's Radio looks; saved Omitron configs become Plain.
- Pebble's facts may be up to 12,000 characters (was 9,000).

### Fixed
- **Phone bottom nav and overlays:** across every app the bar's padding no longer adds the
  home-indicator inset again on top of what the page already clears, and sheets / + / toasts
  use matching offsets so they clear the shorter bar.
- **NewsCast papers on the reader use the name from Settings** (for example
  `NewsCast - 01-11-2026`), not the internal `news-2026-11-01`. Send already showed that
  name in the preview; the file on the reader stayed `news-…` until this cut. A copy
  already on the reader under the old name is removed on the next send.
- **TRMNL System tile:** uptime is one short token (`20d`, `4h`, `45m`) so the Up column no
  longer wraps `20d 4h` onto a second line and clips.
- **TRMNL Storage tile:** title is the hostname (e.g. stonepi) like System; backup age is
  `6d ago` instead of `6 days ago` so it fits the column.
- **TRMNL title-bar clock:** each Display can pick 12-hour (AM/PM) or 24-hour for the
  "Updated …" stamp, next to the existing date style (e.g. Sat 31 Oct, 2:30 PM).

### Security
- **Backup restore zip-slip hardened** in FileServe and NewsCast (reject `../` and symlinks).
- **TRMNL merge strings are HTML-escaped** before Liquid (Pinboard lines, alerts, display name).
- **Studio preview sandboxed** (no `allow-same-origin`).
- **Open-redirect fixes:** EventTrakr solo login `?next=` path-only; FileServe CSRF reject
  same-host Referer only.
- NewsCast (`require_csrf` on every router) and EventTrakr (one `before_request`) check
  `csrf_token` or `X-StonePi-CSRF` against the `stonepi_csrf` cookie on every POST; exempt are
  the signed agent reads, device endpoints with their own token, and Log out. CSRF also
  requires Origin/Referer to match Host (cross-port double-submit). Auth Log out is POST +
  CSRF; a forged GET no longer clears the session.
- **Auth session revocation** on admin demotion, grant changes, platform app disable, and
  user delete; revocation ledger read errors fail closed. First admin password is random when
  `ADMIN_PASSWORD` is unset (not `admin`/`admin`).
- Notify loopback `/api/events` and `/api/push-trmnl`, and Dashboard Car Thing unit
  restart/details, require internal v2 signatures when the session secret is set.
- EventTrakr OAuth token encryption no longer uses a well-known fallback string.
- Notify's Car Thing preview proxy refuses a POST that isn't `application/json` (415).
- nftables: AirPlay and Spotify Connect from LAN and tailnet addresses only; Odio's API (8018),
  myMPD (8080) and MPD (6600) dropped except on loopback; SSH and Cockpit limited to private
  source ranges (Cockpit still dropped on `tailscale0`).
- Backup stamps encrypt `vault.key` and sensitive `/etc/stonepi` files with
  `/etc/stonepi/backup.key` (never stored in the stamp); restore decrypts them mode 600.
- Recover stores `recover.passwd` as Argon2 (rehashes legacy plaintext); `/logs` redacts
  password/token-like journal values; OpenAPI schema URL disabled.
- NewsCast, EventTrakr and FileServe pin `cryptography==50.0.1`.

### App versions in this cut

Platform: **0.6.0**

| System (ships with platform) | Version |
|-----|---------|
| dashboard | 0.6.0 |
| auth | 0.6.0 |
| notify | 0.6.0 |
| agentlink | 0.6.0 |
| recover | 0.6.0 |
| carthing | 0.6.0 |

| Apps | Version |
|-----|---------|
| newscast | 0.0.12 |
| fileserve | 0.0.9 |
| eventtrakr | 0.0.11 |
| pinboard | 0.0.10 |
| studio | 0.0.9 |
| pricescout | 0.0.8 |
| sportguide | 0.0.10 |
| pricewatch | 0.0.9 |
| library | 0.0.8 |
| ripple | 0.0.11 |
| radio | 0.0.11 (new) |

| Packages | Version | Why |
|----------|---------|-----|
| stonepi_display | 0.9.0 | each web page's refresh time (`refresh_min`, `refresh_seconds`), `webcapture.capture_timed`, the Car Thing's look settings (`look_from`) and Radio looks (RealPlayer, TouchAmp; Omitron gone), the TRMNL footer's "Updated" stamp (12/24-hour clock); System uptime as one short token; TRMNL merge strings HTML-escaped before Liquid |
| stonepi_auth | 0.5.0 | Radio in the catalog and the app switcher; CSRF Origin/Referer must match Host; shared session revocation ledger (fail closed); shared + FAB clears the shorter phone bottom nav |
| stonepi_contracts | 0.2.1 | Radio's app label |

Unchanged: stonepi_ai 0.1.1, stonepi_audit 0.1.0, stonepi_automations 0.1.1, stonepi_browser 0.2.0, stonepi_notify 0.1.1, stonepi_update 0.1.1, stonepi_vault 0.2.0 (`cryptography>=50` floor), stonepi_watch 0.1.0. `stonepi_brand` (static files) adds the Radio icon.

## 0.5.0 — 2026-10-25

**Pebble, a cute little voice sidekick for StonePi, and Ripple, family news on a screen far away.** Ripple is a new app; NewsCast, EventTrakr and Pinboard get new versions so Pebble can read them; the app switcher, Health and Services follow your Home order in every app; and both new features are built as shared plumbing the next device or display app can reuse.

### What's new

**Ripple 0.0.10 (new app)**
- **Family updates for a TRMNL e-ink display:** post short updates and choose which ones appear
  on the family's screen. Anyone you grant Ripple to can post; authors edit or delete their own
  posts, and admins any post.
- **Photos with captions:** previews and an upload bar while you post, and small previews in the
  feed. Location and camera details are removed from every photo, and photos are only visible
  inside Ripple.
- **The family display:**
  - Set it up from Ripple → Settings → Family display: pick the TRMNL model and paste the
    webhook, and StonePi does the rest.
  - Up to 4 photos from the last few days show together, prepared for e-ink on the Pi, so only
    the finished image leaves it.
  - Each post shows its day, date and time ("Sun 25/10 8:31 AM"), never "Today", which could be
    wrong in the family's time zone.
  - Optionally, a friendly line at the top: your city, the part of the day, the time difference
    and your weather ("Copenhagen · Sunday evening · 10 h behind you · 8° overcast").
  - The screen updates shortly after each change.
- **In Notify:** Add a Display offers **Ripple family board**, which needs just a name, the TRMNL
  model and the webhook, sets up the rest and sends the first image.

**Pebble (new) and Notify → Sidekick**
- **Pebble** is a small round companion: a Waveshare ESP32-S3-Touch-AMOLED-1.75C running the
  [Pebble firmware](https://github.com/ast0ne1/pebble-esp32). Push to talk (or use a wake word),
  ask out loud at home or out and about, and it answers out loud; its face shows how the house
  is doing.
- **Sidekick** (new in Notify's menu, and in Dashboard → Settings): add a Pebble by typing the
  code it shows, choose who it belongs to, name it, pick how to talk to it, let it work **away
  from home**, choose what it may use, or remove it. Recent activity lists what each Pebble did,
  never what was said.
- **Set up speech:** when Pebble can't listen or speak yet, one button installs speech on the Pi
  in the background (about 200 MB, a few minutes) and the page follows it until it's ready. On a
  32-bit OS it says speech needs 64-bit Raspberry Pi OS.
- **What Pebble can use:** the weather at home (for every Pebble; set the place in Notify → Car
  Thing → Look → Weather location), and, switched on per Pebble: today at a glance, your events
  (EventTrakr), reminders and notices (Pinboard), and today's briefing and news search
  (NewsCast). Each use re-checks that the owner still has the app.
- **Conversation:** it remembers your last question and its answer for 2 minutes, in memory only,
  so you can answer its follow-ups ("which category?" "Sport"). The model that answers is set in
  Dashboard → Settings → AI → **Spoken replies**.
- **Moods:** happy, content, curious, sleepy, worried, upset or proud, from StonePi's health,
  your day and recent chats. Overdue reminders become its caption.
- **Voice and quiet hours:** eleven English voices with Preview, and household quiet hours
  (default 22:00–07:00) when every Pebble looks sleepy.
- **Away from home:** a Pebble allowed away reaches StonePi over HTTPS through Tailscale Funnel,
  switched on only while a Pebble needs it. Pairing works at home only.

**NewsCast 0.0.11**
- **Pebble can read your Briefing:** whether today's paper is ready, its top headlines with their
  summaries, one category at a time ("what's in the news in sport?"), and search.

**EventTrakr 0.0.10**
- **Pebble can read your events:** what's on today, tonight, tomorrow, this weekend or next week,
  optionally of one kind ("community events next week"), and search.

**Pinboard 0.0.9**
- **Pebble can read the board:** your reminders and the household's, and the notices (never
  someone else's reminders).

**Every app**
- The app switcher follows your Home order, and so do the apps on Health and Services.
- Ripple is on Home and in the app switcher, with its icon; Recover lists AgentLink and Ripple.
- Wi-Fi power saving is off on the Pi, so `stonepi.local` and device requests no longer stall
  while the radio dozes.

**Security**
- Pebble's voice is turned into text on the Pi and never leaves it; only the text of a question,
  plus what that Pebble may read, goes to the AI model you chose.
- Each Pebble is bound to one person, its token stored hashed, and every use is checked and
  logged (never what was said).
- Ripple's family display opens only with a one-off key from the Pi itself, and its photos are
  never public.

### Built to reuse

What Pebble and Ripple needed was built as shared StonePi plumbing, so the next agent, device
or display app starts from here rather than from scratch.

- **AgentLink, one way in for every agent and device.** Pebble is its first adapter. A new
  device or agent needs only an adapter that turns its protocol into a tool call; pairing,
  binding to one person, per-device switches, re-checking each use against the owner's apps,
  and the audit log are already there and are managed in Notify → Sidekick.
- **Apps answer once, for any agent.** NewsCast, EventTrakr, Pinboard and Notify (the weather)
  each serve their reads at a signed `/api/internal/agent` endpoint, described by typed tool
  specs (`stonepi_contracts.agent`) that also map onto MCP tools. A new agent gets them with no
  app changes.
- **Speech on the Pi** (faster-whisper, piper, eleven voices, StonePi's vocabulary, the speed
  check, Set up speech) belongs to AgentLink, not to Pebble, and so do the moods.
- **Away from home:** the Funnel route carries only device requests and is on only while a
  device needs it.
- **Shared packages:** signed internal calls v2 (the body is signed, so the user a call answers
  for can't be swapped) and `stonepi_audit` are for any app.
- **App pages on displays:** an app marks a page as its display page in the catalog
  (`display_page`, `capture_key`) and gets a one-click Display in Notify, a one-off key per
  capture, the panel's size and bit depth, and a push after each change. Ripple is the first.

### Added
- **AgentLink** (`apps/agentlink`, `stonepi-agentlink`, port 8015, loopback): bindings (one
  device ↔ one person, tokens stored as SHA-256), the tool registry, per-binding switches and
  `invoke()` checking binding → tool → params → policy → owner, with every call in an audit log
  (`stonepi_audit`, 90 days). Device API `/agent/pebble/v1`
  ([Pebble protocol v1](https://github.com/ast0ne1/pebble-esp32/blob/main/PROTOCOL.md)); ask
  pipeline faster-whisper → read tools as facts → `stonepi_ai` `pebble.reply` → piper.
- **Ripple** (`apps/ripple`, `stonepi-ripple`, port 8017, user `stonepi-ripple`,
  `MemoryMax=384M`): nginx `/ripple/` in both configs, installer, backup (`ripple.sqlite` plus
  photos), restore and the `stonepi` CLI.
- **Agent reads** at a signed `POST /api/internal/agent` in NewsCast, EventTrakr and Pinboard
  (per user), and in Notify for `get_weather` (the Car Thing's weather place and units,
  Open-Meteo, cached 10 minutes).
- **Notify → Sidekick** (`/sidekick`) over AgentLink's signed internal API; **app display pages**
  (`app/app_pages.py`): one-off capture keys, `/api/internal/web/changed` (batched 20 s) and
  `/api/internal/web/app-displays/{app}`; Add a Display → Ripple family board.
- nginx: `/agent/pebble/v1/` on port 80 (plain HTTP on the LAN, never redirected) and a
  loopback-only listener on `127.0.0.1:8091` for Funnel that refuses pairing.
- `deploy/stonepi-pebble-funnel.sh` (Funnel on/off), `deploy/stonepi-speech-setup.sh` (speech
  engines, a voice and a speed check; `--start` / `--status` for Sidekick's Set up speech, run as
  the transient unit `stonepi-speech-setup`) and `deploy/stonepi-wifi-powersave.sh`
  (NetworkManager `wifi.powersave = 2`).
- New shared pieces: `stonepi_auth.internal` v2 (signs the request body), `packages/stonepi_audit`,
  `stonepi_contracts.agent` (tool registry types), `stonepi_display.weather` (WMO labels, shared
  by the Car Thing and Ripple), `stonepi_display.webimage.quantize_grey`; `stonepi_brand` adds the
  Ripple and AgentLink icons.

### Changed
- **The app switcher follows your Home order.** The Dashboard keeps your saved order in a
  `stonepi-launcher-order` cookie (on Home and when you save), and the shared header orders the
  switcher by it; Health and Services sort user apps by it too
  (`stonepi_auth.header.launcher_order_from_cookie`). Before, they used the default order.
- **Display pushes held back** (one already running, the hourly limit, a TRMNL back-off) are
  marked `held`, so a caller can try again; a page change drops only that page's cached captures
  (`webcapture.forget`).
- Backups include AgentLink's pairings (not its speech models).

### Security
- Notify may run only `stonepi-pebble-funnel` and `stonepi-speech-setup --start` / `--status`
  as root (exact sudoers rules, no other arguments).
- Signed internal calls v2 cover the request body, so the user an agent read answers for can't
  be swapped; every `/api/internal/` path stays refused at nginx.
- Ripple's capture keys work once, for two minutes, only from the Pi itself (loopback, not
  through nginx); EXIF (GPS, camera) is stripped from every photo.

### App versions in this cut

Platform: **0.5.0**

| System (ships with platform) | Version |
|-----|---------|
| dashboard | 0.5.0 |
| auth | 0.5.0 |
| notify | 0.5.0 |
| agentlink | 0.5.0 |
| recover | 0.5.0 |
| carthing | 0.5.0 |

| Apps | Version |
|-----|---------|
| newscast | 0.0.11 |
| fileserve | 0.0.9 |
| eventtrakr | 0.0.10 |
| pinboard | 0.0.9 |
| studio | 0.0.9 |
| pricescout | 0.0.8 |
| sportguide | 0.0.9 |
| pricewatch | 0.0.8 |
| library | 0.0.8 |
| ripple | 0.0.10 |

| Packages | Version | Why |
|----------|---------|-----|
| stonepi_auth | 0.4.0 | signed internal calls v2 (body signed); the app switcher follows the Home order (`stonepi-launcher-order`, read back with `launcher_order_from_cookie`); Ripple and AgentLink in the catalog, with `capture_key` / `display_page` |
| stonepi_display | 0.8.0 | one-off capture keys for app pages (`set_key_provider`, `capture_url`), the panel's bit depth passed to captures, `quantize_grey`, shared weather labels (`weather`), `forget` for one page's captures, `held` pushes |
| stonepi_contracts | 0.2.0 | agent tool registry types (`agent`); Ripple's app label |
| stonepi_ai | 0.1.1 | `pebble.reply` (Spoken replies) |
| stonepi_audit | 0.1.0 | new: AgentLink's audit log |

## 0.4.0 — 2026-10-21

**Web pages on your displays, a redesigned Car Thing, and a round of improvements across the apps from using StonePi on a phone.** NewsCast, EventTrakr, FileServe and SportGuide all get new versions; the shared header, app switcher and Health page are tidied up in every app; and two of Notify's endpoints are no longer reachable from the network.

### What's new

**Displays (Notify and the Car Thing)**
- **Web pages on the displays:** any page the Pi can reach (a Homepage dashboard, say) can show on a TRMNL e-ink panel, as a Car Thing widget or as its screensaver. Set them up under Notify → Displays → Web pages.
- **Car Thing:** a new System screen (services as cards, with uptime, memory and recent log lines, and a restart you can watch), a restyled Now Playing, four Windows 98 screensavers, and a page header you can set to Always, Auto-hide or Off. The time on the artwork screensaver has its own position, size and backing.
- **Notify's Car Thing editor** is simpler: four tabs (Pages, Buttons, Idle, Look), with one-off setup on its own page and **Default** buttons to put StonePi's colours back.
- **Spotify sign-in expiry:** Notify shows when the Car Thing's Spotify sign-in runs out and warns you 14 days before.

**NewsCast 0.0.10**
- Tap anywhere on a Briefing card to open or close it, not just the arrow.
- Smaller story titles on phones, so a card shows more than its headline.

**EventTrakr 0.0.9**
- **Agenda view** (Settings → General): choose which filter chips show above your Agenda (categories, Free, sources), just for you.
- **Price pills:** green with the price for paid events, blue for free, grey when no price is listed.
- **Category pills** get an icon and a colour, and admins can pick each category's colour in Settings → Categories.

**FileServe 0.0.9**
- From the iPhone home-screen app, hosted pages open in a viewer with **Back**, the page's title and **Open in Safari**, so you're no longer stuck on the page.
- The page-count pill is gone from the header.

**SportGuide 0.0.9**
- Team badges on football cards, above each team's name, downloaded to the Pi once and served from there.
- Shorter, clearer Refresh popups.

**Every app**
- The shared header has a divider between an app's own buttons and the shared ones, and its icons are the same size in every app.
- The app switcher highlights the app you tap straight away, instead of showing two apps selected.
- Notify's bell opens the same "Your alerts" panel as Dashboard home, and the Notifications page has a **Back** link.
- Health shows the address you're connected through (for example your Tailscale name), not always `stonepi.local`.
- **Settings → Network → Turn on HTTPS** finishes HTTPS for Tailscale once it's enabled in the Tailscale admin console.

**Security**
- Notify's event and TRMNL-push endpoints are blocked at nginx and only accept JSON.
- Captured web pages can't reach the Pi's own services.

### Added
- **Web pages on the displays** (backlog F14; spec `ideation/web-capture.md`): any web page the Pi can reach (e.g. a self-hosted Homepage dashboard), captured with the shared headless Chromium. On **TRMNL** as its own panel: a Web page Display converts the capture for e-ink (greyscale, auto-invert for dark pages, 1/2/4-bit, threshold or dither) and POSTs the PNG to TRMNL's Webhook Image plugin, skipping unchanged images. On the **Car Thing** as a full-page widget and a screensaver style (snapshots, refreshed only while on screen). New `stonepi_browser.capture_page` and, in `stonepi_display`, `webpages` (store, CSS presets), `webcapture` (shared, coalesced capture cache), `webimage` (e-ink and LCD conversion, true greyscale PNG writer) and a `kind: "web"` Display.
- **Spotify sign-in expiry warning** (backlog U21): Notify's Car Thing Music card shows when the 6-month Spotify sign-in runs out (editable), warns in the last 14 days, and a daily check sends the new admin events `carthing.spotify_expiring` / `carthing.spotify_expired` (new Car Thing group in the `stonepi_contracts` event catalog). `stonepi_display.carthing` gains `music_expiry`, `set_music_expiry` and `mark_music_alert`.
- `stonepi-tailscale serve`: sets up Tailscale Serve for the MagicDNS name if it isn't (HTTPS → nginx :80) and has tailscaled fetch the certificate (`tailscale cert` into its own store; nothing written for nginx). Used by Dashboard → Settings → Network → Turn on HTTPS (backlog U23).
- `stonepi_display.carthing`: `music.saver_time` (show, pos, size, backing) for the artwork screensaver's time, and `color_defaults` in the editor catalog (StonePi's accent and clock colours, for the editor's Default buttons).
- **Car Thing: a redesigned System screen**: a health strip, a Check line, services as cards, and a service page with how long it's been running, memory, restarts and its last log lines (from Dashboard's new signed `/api/internal/units/details`), plus a restart that shows its progress.
- **Car Thing: a restyled Now Playing** after Mira and Nocturne: four backgrounds coloured from the artwork, tap or drag to seek, a liked tick that knows (after one Spotify Reconnect), ⋯ for speakers and presets, a large volume bar, and preset tiles when nothing plays. `stonepi_display.carthing` gains `music.np` (background, controls, accent, edge); `stonepi_display.spotify` asks for `user-library-read`.
- **Notify: a simpler Car Thing page.** The editor is the page (status pills, a config menu, four tabs: Pages, Buttons, Idle, Look) and the one-off setup (device, Spotify sign-in, saved configs, earlier versions) moves to `/displays/carthing/setup` with one Save. Page pills, a 6-space bar, draggable widget rows with Small/Half/Full, and new pages start empty. Nothing was removed.
- **Car Thing: four more Windows 98 screensavers** (Flying Through Space, Mystify Your Mind, 3D Flower Box, 3D Maze) and a grouped Style dropdown in the editor. `stonepi_display.carthing` gains their options and `SAVER_GROUPS`.
- **Car Thing: configurable page header and screensaver time.** The page strip can be Always, Auto-hide or Off with its contents chosen, as a config default (`header`) that a page can override; Show time on the screensavers gets a position, size and backing (`time_pos`, `time_size`, `time_backing`). `stonepi_display.carthing` gains `normalize_header` and `page_header`.
- `deploy/install.sh` installs Playwright for Notify (it shares the Chromium download with EventTrakr and SportGuide); `scripts/run_dev.py` installs `stonepi_browser` into Notify's venv.

### Changed
- **User apps in this cut** (from an iPhone and desktop review): NewsCast 0.0.10 (smaller titles on phones, tap a card to open it), EventTrakr 0.0.9 (Agenda view toggles, price pill, category icons and colours), FileServe 0.0.9 (a viewer with Back for the iPhone home-screen app), SportGuide 0.0.9 (team badges on football cards). Each app's CHANGELOG has the details.
- **Shared header: a divider between an app's own controls and the shared ones** (backlog U30). A thin line now sits before the bell, app switcher and avatar in every app, so search and Refresh no longer run into them, mostly noticeable on phones. It hides itself when nothing comes before the shared icons (Notify, Auth's status page).
- `stonepi_auth.alerts.bell_panel` builds a bell panel from a status Notify computed itself, and `stonepi_contracts.app_status_from_body` turns a `/api/me/apps/{app}` body into bell state (used by `app_alerts_status` too). A panel's `bell_app` keys the browser's seen/cleared marks to the panel's data rather than the app showing it.

### Fixed
- **App switcher on phones:** the app you tap takes the highlight at once, while its page loads, instead of the tapped and the current app both looking selected (a phone kept the tapped tile's hover look). Hover highlights now only show with a mouse.
- The installer's Vault migration now looks at PriceWatch's real database (`/var/lib/stonepi/pricewatch/pricewatch.sqlite`); it checked the old in-app path and printed "skip missing". A Bright Data key PriceWatch had to keep in its own settings (Vault unavailable at the time) now moves into the Vault.
- **Shared header icons are the same size in every app**: 40×40 (36×36 on phones), like the Dashboard. Apps that give their own `.icon-btn` a 44px minimum height (Studio, Pinboard, FileServe and most others) drew the bell, app switcher and avatar 40×44, or 36×44 on phones. The header now pins the size, and the Refresh icon is 20px everywhere (`stonepi_brand` `app-base.css`).
- **The header divider only shows after an app's own controls** (search, Refresh). A status pill alone no longer counts, including ones an app hides on phones with CSS, so Pinboard and FileServe show no divider, like Studio.
- Car Thing: the panel waits up to 120 s for a web snapshot (Notify's worst case with the Chromium lock), and each refresh downloads the image once instead of twice. The Music card renders without asking the Car Thing service; the page's status poll turns it red on `invalid_grant`. The Spotify expiry check runs once a day after 09:00 local time and retries once an hour if it fails (the full error is logged once, then one line per retry).
- A TRMNL push holds a per-Display lock, so a **Push now** during a scheduled push is skipped instead of both passing the hourly budget check and overwriting each other's push log.
- Captures wait at most 60 s for the shared Chromium lock (`chromium_lock(timeout=)`, new `ChromiumBusy`), so a long EventTrakr or SportGuide scrape no longer stalls every Display.
- A web image over TRMNL's 1 MB isn't sent: the Display says to use fewer greys or turn dithering off. A 413 from TRMNL now says the image is too big instead of blaming the plugin type.
- The capture cache's per-capture locks are reference-counted, so cache eviction can't let two captures of the same page run at once, and locks no longer pile up.
- New web pages pick their id under the store lock (`create_page`), so two pages added at once with the same name can't overwrite each other.
- The web page preview fails closed on a Pi with no session secret, like the Car Thing editor.
- `stonepi-notify.service` gets `CPUWeight=50`, `IOWeight=50` and `MemoryHigh=600M` for its Chromium (no hard limit on a core service). The installer's ready check now checks that Notify can start Chromium.

### Security
- **Notify's unsigned loopback endpoints are off the edge.** `/notify/api/events` (event ingest) and `/notify/api/push-trmnl` (Dashboard automations) were reachable through nginx from the LAN and Tailscale without sign-in. nginx now returns 404 for both at every exposure level, and Notify only accepts them as `application/json`, which a web page can't send without a CORS preflight. Dashboard's automation push now sends a JSON body.
- **Captured web pages (F14) can't call this Pi's loopback services.** `stonepi_browser.capture_page` aborts any request to a loopback address (127.0.0.1, ::1, ::ffff:127.0.0.1, localhost, or a name that resolves to one) unless it goes to the page's own origin, and blocks service workers, whose requests would skip that check. A name that changes its answer between the check and the connection (DNS rebinding) can still get through; Notify's JSON-only endpoints are the backstop. Logged capture URLs drop their query string.

### App versions in this cut

Platform: **0.4.0**

| System (ships with platform) | Version |
|-----|---------|
| dashboard | 0.4.0 |
| auth | 0.4.0 |
| notify | 0.4.0 |
| recover | 0.4.0 |
| carthing | 0.4.0 |

| Apps | Version |
|-----|---------|
| newscast | 0.0.10 |
| fileserve | 0.0.9 |
| eventtrakr | 0.0.9 |
| pinboard | 0.0.8 |
| studio | 0.0.9 |
| pricescout | 0.0.8 |
| sportguide | 0.0.9 |
| pricewatch | 0.0.8 |
| library | 0.0.8 |

| Packages | Version | Why |
|----------|---------|-----|
| stonepi_auth | 0.3.0 | shared header: divider before the shared icons, icon sizes pinned; `bell_panel` for Notify's in-process bell |
| stonepi_contracts | 0.1.4 | `app_status_from_body`; `carthing.spotify_expiring` / `carthing.spotify_expired` events |
| stonepi_display | 0.7.0 | web pages on the displays (`webpages`, `webimage`, `webcapture`, TRMNL Web page Displays); Car Thing web widget and screensaver, Windows 98 screensavers, page header, System details, Now Playing look, `music.saver_time`, editor colour defaults; per-Display push lock |
| stonepi_browser | 0.2.0 | `capture_page` (loopback blocked, no service workers); `chromium_lock(timeout=)` and `ChromiumBusy` |

## 0.3.0 — 2026-10-17

**AI set up once for the whole Pi, and the Car Thing becomes a Spotify remote.** Dashboard → Settings → AI holds the providers and model order for every app, and NewsCast summarises on the Pi by default with AI as an opt-in. The Car Thing gains Spotify Now Playing and controls, new screensavers, Clock and Weather widgets and a weather screen. Also: Recover's home tidied up, the shared header on Notify, Recover and Auth, and the Car Thing counted on the Dashboard's Displays line.

### Added
- **Car Thing Music: Spotify Now Playing and controls** (backlog F7; spec `ideation/carthing-spotify.md`). The Car Thing becomes a Spotify remote again: Now Playing, a music widget, the artwork screensaver, Speakers, presets 1–4 and dial volume, all through the Spotify Web API from the panel service (no audio on the Pi). Sign-in is one Spotify account for the house, connected in Notify → Displays → Car Thing with your own Spotify developer app. New `stonepi_display.spotify`: authorization code + PKCE (no client secret), pasted-callback parsing, Spotify link normalising, and the `TokenSource` the panel uses (access tokens in memory; rotated refresh tokens saved back to the Vault). The Car Thing config gains a `music` section (presets, default speaker, options), a `music` mini-app and widget, a Music action group and `music` as a live line. New Vault keys `SPOTIFY_CLIENT_ID` and `SPOTIFY_REFRESH_TOKEN`. `stonepi_vault.Vault.reload()` drops the 30-second read cache, so a service sees another app's save at once.
- **AI is set up once for the whole Pi** (backlog F13; new package `packages/stonepi_ai`). Apps no longer keep their own AI keys, providers or model pickers; they ask the package for a job (`newscast.summary`, `studio.game`, …) and it does the rest.
  - **Providers:** Gemini (Google AI Studio key, `GEMINI_API_KEY`, new in the Vault), Anthropic, OpenAI and Ollama (or any OpenAI-compatible server, by URL). Keys stay in the Vault and are read with `get_secret`; the rest lives in `ai-config.json` in the Vault folder, written by Dashboard → Settings → AI. Apps read the file directly, so AI keeps working while Dashboard is down. OpenAI, Gemini (through its OpenAI-compatible endpoint) and Ollama go to `/chat/completions`, Anthropic to `/messages`; plain httpx, no SDKs.
  - **Tiers and overrides:** every model the admin adds sits in a ranked list per tier (Cheap, Standard, Best). Each job asks for a tier (apps suggest one in the package's catalog, never a model); the admin can move a job to another tier or give it its own list. An empty tier borrows the nearest one, so a new app works as soon as any model is ranked. Fresh installs start with Gemini 3.5 Flash-Lite → Claude Haiku 4.5 → GPT-4.1 mini for Cheap, Standard starts with Gemini 3.8 Flash → Claude Sonnet 5 → GPT-4.1, and Best with Claude Sonnet 5 → GPT-4.1; only providers with a key are used.
  - **Free / Paid per key and model:** Ollama is always Free, OpenAI and Anthropic always Paid; Gemini asks once whether the key has billing, and each Gemini model can be changed. NewsCast's catch-up uses Free models only.
  - **Falling over and shared health:** a 429, used-up quota, rejected key, missing model or outage moves the job to the next model and puts that model in `ai-health.json` (cooling off for 5–60 minutes, or as long as the provider's Retry-After says), which every app reads: a rate limit in NewsCast makes Studio skip that model too. When every model for a job fails, the app uses its own fallback and one admin alert goes to Notify (`system.ai_unavailable`, new event, approved on fresh installs).
  - **Monthly AI request limit:** every request counts toward a shared `llm` quota (`stonepi_vault.quota`, default 20,000 requests a month, Free models included as a safety net); at the limit apps use their non-AI paths until the period resets.
- **Gemini models are 3.x** (backlog B11): Google closed Gemini 2.5 to keys that hadn't used it before (new keys get a 404), so the suggested models are Gemini 3.5 Flash-Lite, 3.8 Flash and 3.1 Pro (preview). A config already saved with the 2.5 models moves to these once, in its tiers and job lists too; a custom name you gave a model is kept, and a 2.5 model you add back afterwards stays. Gemini 3 Flash models can't switch thinking off, and which thinking levels they take varies (3.8 Flash refuses "minimal"), so they're asked for "low" and short replies get at least 1,024 tokens of room; a model that refuses its thinking level is asked again without one, and that error no longer puts the model on a one-hour cool-off as "model not available". 2.5 Flash still has thinking switched off.
- `deploy/install.sh` and `scripts/run_dev.py` install `stonepi_ai` into the Dashboard, NewsCast and Studio venvs.
- **NewsCast summarises on the Pi** (backlog U18a): the 2–3 key sentences, word for word, with sumy (LexRank), instead of the article cut at ~420 characters. AI is opt-in under NewsCast → Settings → AI (U18b): summaries, translation and importance each choose AI or the non-AI path, and each story records how it was made (U1). Stories that fell back are redone when AI returns ("catch-up"), Free models only.
- **Car Thing screensavers and widgets** (backlog U12, U13, U14, U19, U20): Bouncing logo, Matrix and 3D Pipes screensavers beside the clock; the screensaver can have its own clock face; Weather and Clock widgets (small, half, full page); a weather screen with the next 12 hours and the week, opened from the Weather widget, a clock tap or an action.

### Changed
- **Shared StonePi header on Notify, Recover and Auth** (backlog U16, U17): the app switcher and avatar menu as in every other app. Recover falls back to a plain header when Auth is down.
- **Recover home tidied up** (backlog U11): a status card, problems first with healthy services folded and grouped, Restart on the row and Stop/Logs in a ⋯ menu, the newest 3 backups, and Clear failover only while it's on.
- **Dashboard's Displays line counts the Car Thing** (backlog B10), e.g. "2 screens · TRMNL pushing · Car Thing connected".
- Studio's own model choice moves into the platform AI config once; its model picker and `STUDIO_LLM_BASE_URL` are gone.

### Fixed
- **Car Thing weather could stay blank for 15 minutes** after one failed fetch (backlog B12); it's retried after a minute, and failed fetches are logged.
- **NewsCast picked section pages as stories** on sites with the date in the link's slug (The Age, SMH and other Nine papers).

### App versions in this cut

Platform: **0.3.0**

| System (ships with platform) | Version |
|-----|---------|
| dashboard | 0.3.0 |
| auth | 0.3.0 |
| notify | 0.3.0 |
| recover | 0.3.0 |
| carthing | 0.3.0 |

| Apps | Version |
|-----|---------|
| newscast | 0.0.9 |
| fileserve | 0.0.8 |
| eventtrakr | 0.0.8 |
| pinboard | 0.0.8 |
| studio | 0.0.9 |
| pricescout | 0.0.8 |
| sportguide | 0.0.8 |
| pricewatch | 0.0.8 |
| library | 0.0.8 |

| Packages | Version | Why |
|----------|---------|-----|
| stonepi_ai | 0.1.0 | new: platform AI providers, tiers and per-job routing, fall-over, shared `ai-health.json`, Gemini 3 thinking handling |
| stonepi_display | 0.6.0 | Spotify sign-in and tokens (`spotify`); Car Thing Music mini-app, widget, actions and `music` config; Clock, Weather and screensaver-clock config; screensaver styles |
| stonepi_vault | 0.2.0 | shared `llm` request quota; `Vault.reload()` |
| stonepi_contracts | 0.1.3 | `system.ai_unavailable` event |

## 0.2.0 — 2026-10-11

**A new look.** StonePi gets its own design system across every app, with one shared header, app icons, light and dark themes, and a Home that greets you by name and fits on a phone screen. Also: the NewsCast Briefing fills in during a refresh, a Clear button in the bell, TRMNL plans per Display, steadier Car Thing links, and a fix for admins locking themselves out.

### Added
- **New look: the StonePi design system** (backlog F6; spec `ideation/ui-refresh.md`). StonePi's own identity replaces the warm-paper palettes and the red accent across every app, both themes (Dark, Light, System).
  - **`packages/stonepi_brand` is the single source of the look:** self-hosted Sora (titles), IBM Plex Sans (text) and IBM Plex Mono (ports, versions, numbers); `tokens.css` generated from the design system's `tokens.json` by `build_tokens.py` (never hand-edited); `components.css` and `app-base.css` (shared buttons, inputs, cards, banners, status pills); the StonePi mark in five variants; fixed app and system icons with favicon, home-screen and PWA sizes (`render_icons.py`). Served at `/assets/brand/` by nginx and by `stonepi_auth.brand` in run-dev; every page links it through `stonepi/head.html`.
  - **Matte, calm, colour only for meaning:** no wallpaper, glass, blur or gradients, no coloured side stripes; Sand primary buttons on dark, Basalt on light; Rust only for errors and destructive actions; status is always dot + word.
  - **Icons:** each app has a fixed icon (its category colour, one Sand piece) in its header, the app switcher, Home, Services, Users, Updates and as its favicon and home-screen icon. Dashboard uses the StonePi mark.
  - **Shared header restyled:** matte top bar, design-system icon buttons, Rust bell dot, the switcher with the app icons, pill theme switch in the avatar menu.
  - **Dashboard Home:** the date, a welcome message and **Your apps** as cards with the app icons (Cards, List and Icons layouts all kept). The welcome message is per person, in Settings → General → Appearance: Time of day (default, by your browser's clock), Hello, your own text (up to 60 characters, `{name}` for your name) or none. Stored in Auth (`PUT /api/me/welcome`).
  - **Health** stats are widgets with meters that turn amber above 80 % and red above 95 % and say so in words.
  - **Removed:** the colour palettes (Default, Ocean, Forest, Slate) and **App colours** (`/settings/app-colours`); saved choices are ignored, icons have fixed colours now.
  - **Car Thing screen:** design-system palette and fonts (served by the panel service, cached by the device), Sand accent, Basalt background and Sora clock for **new** configs; saved configs keep their colours. App icons on page widgets; the StonePi mark on the pairing and restart screens.
  - **TRMNL:** the title bar shows the StonePi mark instead of TRMNL's icon. **Re-paste the universal template into TRMNL for every Display** (Notify → Displays → the Display → template) to get it; the screen keeps working with the old template until you do.
  - **Install site:** same lockup, tokens and fonts; small-cut mark as favicon.
  - The X3 / NewsCast reader paper is unchanged.
  - **Docs:** new phone-sized screenshots in `docs/screenshots/` (Home, Health, Services, sign-in, Users, Settings), shown three to a row in the README. READMEs brought up to date: Notify's Phone alerts (was Destinations), the platform Phone alerts permission (was NewsCast's ntfy flag), NewsCast's AI tab and bottom bar, EventTrakr's settings tabs, TRMNL plans, palettes and App colours removed, and two app READMEs' broken sign-in images.
- **Shared app header and bottom bar in every app** (backlog U2, U6, U10; spec `ideation/stonepi-navigation-plan.md`). One component in `stonepi_auth` (`stonepi/header.html`, `stonepi_auth.header`) gives every app the same header, left to right: app logo, search, the app's primary action (Refresh in NewsCast, EventTrakr, PriceScout, SportGuide and PriceWatch), the bell, the app switcher and your avatar. Each app only supplies its logo, search page, primary action and tabs, so the coming restyle (F6) changes one header instead of nine.
  - **App switcher** (grid icon) replaces the Home tab: **Home** (the Dashboard, with the house icon), then the nine apps in Home order, the current one highlighted.
  - **Avatar menu:** who's signed in, light/dark/system, Manage account (Dashboard → Settings → Your password) and Log out in red below a divider. The sign-in page has its own light/dark switch.
  - **Bell panel, per app:** which of that app's alerts you have on, the last alert it sent you (what, when, whether it reached your phone) and **Preferences** (`/me/notifications`). A dot marks a new alert from that app since you last opened its panel. With nothing set up, or none of that app's alerts on, the panel says so first, with a button to set them up. The bell itself still only appears once an admin has phone alerts on. On the **Dashboard** the bell's panel is an overview across every app: the alerts you have on, grouped by app, and your last five notifications with whether each reached your phone. Notify gains `/api/me/apps/{app}`; `stonepi_contracts.app_alerts_status` caches it per person and app for a minute.
  - **Bottom bars** carry 2–4 destinations with Settings last; Home leaves every bar, Search moves to the header (NewsCast, PriceScout, EventTrakr), Sources moves into Settings (NewsCast, PriceScout, SportGuide, EventTrakr), and Add/Create/New notice become a floating **+**. EventTrakr goes from 8 tabs to 4. Panels open as dropdowns, near full-width over a dimmed backdrop on phones, and close on a tap outside, Esc or Back; under ~420 px the header shows only the app logo.
- **Car Thing Sleep action** (backlog U8): a mappable action that goes straight to the dimmed screensaver, or turns the backlight off where the panel controls it; any input wakes it. New configs map it to swipe up. Car Thing configs now record the actions they knew about (`actions_known`, `stonepi_display`), so an action added later is allowed in older allow-lists instead of silently blocked.
- **Car Thing:** swipes now register on the device (the panel claimed touch gestures from the browser, which had been cancelling them as scrolls; lists still scroll). Swipe left/right turn pages by default. Notify's editor groups Touch gestures in Controls, shows swipe callouts under the drawing, and draws arrow zones on its screen while mapping.
- **Car Thing drop-outs fixed at the cause:** the panel service ran `adb reverse --list` every 30 s, and on the Car Thing's firmware that takes ADB down along with the whole USB link, so the panel froze ~30 s after every takeover (12 times in a row across three ports). It no longer lists: the panel's 15 s check-ins prove the link, and the reverse is only re-created (plainly) after 45 s without one.
- **Car Thing link:** when the USB link to the Pi drops, the panel shows a "Lost connection to StonePi · reconnecting…" bar instead of looking frozen, retries every 3 s and reloads its view when the link is back. The udev rule keeps the Car Thing out of USB autosuspend. The panel service now logs connects, takeover steps and disconnects (quiet on routine HTTP polling).
- **TRMNL push limits** (`stonepi_display`): per-Display Standard / TRMNL+ plan with the documented payload and hourly limits, unchanged-screen skips and 429 back-off.
- **Alerts bell** opens the personal alerts page at its new address, `/me/notifications` (`stonepi_auth` / `stonepi_contracts`), fixing browsers stuck on a cached pre-rename redirect to Notify.
- **Dashboard:** Home → Reorder has **Default order**, which resets the tiles to the platform order.
- **Notify event** `newscast.push_missed` ("Not delivered to reader", personal) in `stonepi_contracts`; pre-approved on fresh installs, existing installs approve it once in Notify → Events.

### Changed
- **Install site:** the nine apps as cards with their icons, and the Home screen beside the title (light or dark to match the visitor's setting), and a "Made for your phone" row of NewsCast, EventTrakr and SportGuide (light, captured from a real StonePi). Displays are named as TRMNL and Car Thing. Install page: no emoji or exclamation marks; one Callout style (warning for the invisible-password note, neutral for the rest); the two passwords explained once in step 1; a "read the script first" link beside the install command (`/install.sh` now served as plain text). New **Callout** component (`.sp-callout`, `.sp-callout--warning`) in `stonepi_brand` components.css.
- **Dashboard on phones** keeps the **StonePi** wordmark in its header (apps still show just their icon on narrow phones).
- **Bell panel: Clear.** Each panel has a **Clear** link that hides what it lists, for you only: nothing is deleted and Notify → History still has every delivery. Clearing on the Dashboard clears every app; inside an app it clears just that app. New alerts show again as they arrive (`stonepi_notify` `bell_cleared.json`, Notify `POST /api/me/apps/{app}/clear`, shared header).
- **Phones (new look):** the app icon in every header is the same size as the header buttons (40 px, 36 px on narrow phones), and Refresh matches them (icon-only on phones, labelled for screen readers). The bell panel's empty state reads "No notifications yet. When one of your apps sends you something, you'll see it here."
- **Home tile order** by default: NewsCast, EventTrakr, SportGuide, PriceScout, PriceWatch, Pinboard, Library, FileServe, Studio (`stonepi_auth.DEFAULT_LAUNCHER_ORDER`). People who reordered keep theirs.
- **NewsCast:** new installs start with BBC World as the only feed. **Daily refresh at** (Settings → Schedule) runs the Once-a-day refresh at a fixed time; a **reader auto-push window** looks for the e-reader for 30 minutes after something is queued; the X3 cover shows the lead story's photo; paper alerts go out once per edition. Details in [apps/newscast/CHANGELOG.md](apps/newscast/CHANGELOG.md).
- **Dashboard → Settings → Vault** is one list: each secret once, with its status, env var name and action on one row.

### Fixed
- **NewsCast: the Briefing fills in during a refresh.** Each source's new stories are saved as soon as that source is done, and the Briefing swaps its list in place, keeping open stories and your filter, instead of waiting for every source and reloading. When two sources carry the same story, the first keeps it. Also: the morning paper no longer publishes late, and sources are no longer reseeded on every start.
- **Health said "ntfy off"** while phone alerts worked; it now follows Notify's per-person setup.
- **Bell panel said "Couldn't reach Notify" when Notify was fine but slow** (e.g. just after a restart). The bell now keeps showing its last good answer for up to 15 minutes, waits a little longer on its first look, and if it truly can't check it says "Couldn't load your alerts just now" instead of implying Notify is down (`stonepi_contracts`, `stonepi_auth`).
- **Admins could lock themselves out** by switching their own role to User on Dashboard → Users (it autosaves), even as the only admin. Auth now keeps at least one enabled admin and refuses self-demotion, self-disable and self-delete; the Dashboard locks your own role switch.

### App versions in this cut

Platform: **0.2.0**

| System (ships with platform) | Version |
|-----|---------|
| dashboard | 0.2.0 |
| auth | 0.2.0 |
| notify | 0.2.0 |
| recover | 0.2.0 |
| carthing | 0.2.0 |

| Apps | Version |
|-----|---------|
| newscast | 0.0.8 |
| fileserve | 0.0.8 |
| eventtrakr | 0.0.8 |
| pinboard | 0.0.8 |
| studio | 0.0.8 |
| pricescout | 0.0.8 |
| sportguide | 0.0.8 |
| pricewatch | 0.0.8 |
| library | 0.0.8 |

| Packages | Version | Why |
|----------|---------|-----|
| stonepi_auth | 0.2.0 | design system serving (`brand`), shared head and restyled header, bell Clear, alias and welcome, `DEFAULT_LAUNCHER_ORDER` |
| stonepi_contracts | 0.1.2 | bell keeps its last good answer when Notify is slow; `newscast.push_missed` event |
| stonepi_display | 0.5.0 | TRMNL plans per Display, push skips and back-off; Car Thing Sleep action, `actions_known`, Sand/Basalt defaults; StonePi mark in TRMNL's title bar |
| stonepi_notify | 0.1.1 | bell Clear (`bell_cleared.json`); personal test notifications recorded |
| stonepi_brand | (static files) | the design system: tokens, fonts, logos, app and system icons, components |

## 0.1.9 — 2026-10-04

Fresh-install fixes, the new **Library** app, **PriceWatch** retailer trust scores, a **Jungle** source for EventTrakr, football channels from two guides in **SportGuide**, and a security review of all of it. 

### Added
- **EventTrakr permissions** (Dashboard → Users): Manage sources, Instagram & Facebook, Share agenda publicly, Google Calendar sync, enforced on pages, APIs and background jobs. Existing members keep everything except Instagram & Facebook (paid Bright Data) with no admin action; app permissions can now declare a catalog `default` that Auth applies to older grants and new people.
- **EventTrakr search** matches every word in any order across title, place, source, category and description, ignoring case and accents (æ/ø/å), ranks title matches first, and no longer silently filters by your default location.
- **Car Thing panel (new platform service, `apps/carthing`, versioned with the platform):** a Spotify Car Thing plugged into the Pi by USB becomes an 800×480 touch + dial control panel. Plan: `ideation/carthing-plan.md`.
  - **Firmware untouched:** the device keeps its own (ADB-enabled Thing Labs) firmware. `stonepi-carthing` borrows its screen the way [pything](https://github.com/trwy7/pything) does (MIT): `adb reverse tcp:8013`, plus a redirect page pushed to the device's `/tmp` and bind-mounted over its web app. Switching the panel off, unplugging or rebooting the Car Thing gives it its own app back. Pairs by itself with a fresh device token on each connect.
  - **Panel:** Home cards and lightweight list → detail mini-apps for **System, SportGuide, EventTrakr, NewsCast, Pinboard**; screensaver with **seven clock faces** (bold, thin, segment LCD, stacked, split-flap, analogue, word clock), clock/accent/quiet-hours colours, date, weather (Open-Meteo) and a live line; dimming and quiet hours on the real backlight over adb where available, otherwise by palette. Every button, the dial, long presses and swipes map to actions, limited by a per-config list of allowed actions. Server-rendered fragments, ~15 KB of plain JS for the firmware's older Chromium; checks in every 15 s.
  - **Restart StonePi services** from the System mini-app, behind a 4-digit admin PIN (salted; lockout after wrong tries) that the admin can switch off (then a one-tap confirm). Dashboard does the restart through a new signed endpoint, `/api/internal/units/restart`, limited to catalog units.
  - **Notify → Displays → Car Thing:** switch the panel on/off, re-pair, PIN; **saved configs** (one active; copy, rename, delete, export/import JSON, last 10 versions restorable); editor tabs Home · Controls · Actions · Idle · Clock · Look beside a drawing of the Car Thing with the live panel (unsaved draft) in its screen: click its buttons/dial to map them or to try them. Configs live in Notify's data folder (`carthing/`), so backups include them.
  - **Feeds:** each app's loopback `/api/display` gains opt-in `?items=N` (`card` + `items`); the plain call is unchanged. NewsCast now exposes headlines.
  - **Pages:** up to 6 pages of widgets instead of one Home, turned by hand (Next/Previous/Go to page N on any button, dial or swipe, plus page dots) or on a timer that pauses while someone uses the panel; screensaver and quiet hours still come first, and "Screensaver after 0" keeps a dashboard up by day. Existing configs and exports load as page 1.
  - **Widget sizes:** small, half and full page; a large System widget (CPU, memory, temperature, disk with bars, services, uptime) and a new Clock & weather widget (screensaver faces, 3-hourly and 3-day forecast when large).
  - **Install:** apt `adb` (best effort), user `stonepi-carthing`, udev rule, unit installed but not enabled, root helper `stonepi-carthing-helper` (sudo for `stonepi-notify` only), ready-check lines. Not a catalog app (no tile, no Watch row): ships in the platform zip via `PLATFORM_SERVICE_APP_IDS`.
- **Library (new user app, 0.0.7):** offline Wikipedia and references through Kiwix at `/library/` (port 8009, unit `stonepi-library`, capability *Manage content*). Featured Wikipedia, Wikivoyage, Wiktionary and Gutenberg in each size with "Fits" / "Doesn't fit", plus **keyword search across the whole Kiwix catalogue** and links pasted from browse.library.kiwix.org. Spec: `ideation/offline-library.md`; details in `apps/library/CHANGELOG.md`.
  - **Reader:** `stonepi-kiwix` (loopback 8014, not a catalog app) at `/library/read/` behind nginx `auth_request` against the Library's `/_auth`, so StonePi sign-in applies on the LAN and Tailscale alike. It runs only while content is installed.
  - **Root helper** `stonepi-library-helper` (sudo for `stonepi-library` only): installs `kiwix-tools` from apt, mounts a USB stick or SSD by UUID (ext4 or exFAT; FAT32 refused; the backup drive only if ext4) and sets the content folder.
  - **Downloads:** background, resumable, verified against Kiwix's SHA-256, kept across restarts; updates swap safely, or replace in place when both copies won't fit; storage moves between microSD, USB and a custom folder.
  - **Backup:** ZIMs are never in the per-run copy; Library settings, the content list, the Kiwix drop-in, the fstab line and the Kiwix `.deb`s always are. Optionally (Library → Settings → Backup, with a capacity check) ZIMs go to USB backups in one shared, incremental, verified store (`stonepi-backup-library`); a copy that doesn't fit marks the run `STATUS=partial` and alerts admins. Restore reinstalls Kiwix offline, restores the drive mount and copies content back (to the microSD if the drive is gone).
  - **Dashboard:** Library tile with live status ("Installing Wikipedia · 71%") via a new catalog flag, `live_status`. **Recover** lists `stonepi-library`.
  - **Notify events:** `library.content_installed` (household), `library.download_failed`, `library.update_available`, `library.storage_missing`, `library.backup_capacity` (admin).
- **PriceWatch 0.0.7:** **Compare** (every retailer's offer with price, delivery, total, stock and trust score, and **Watch this**); **retailer trust scores** from Trustpilot via Bright Data (background lookups within the shared Bright Data limit) with PriceRunner's own rating as an opt-in fallback; per-watch minimum score, "Require a rating", Ignore / warn for cheaper low-rated shops, and "Target includes delivery". New Notify event `pricewatch.low_rated_offer` (personal, warning), pre-approved on fresh installs. Spec `ideation/pricewatch-trust-score.md`.
- **EventTrakr 0.0.7:** **Jungle Copenhagen** (`jungle.am/events`, Food & Drink) in the recommended sources, read from the site's own event data over plain HTTP (no headless browser).
- **Bright Data monthly limit, shared by all apps** (`stonepi_vault.quota`, default **5,000 records**: the free tier): EventTrakr (Facebook, Instagram) and PriceWatch (Trustpilot) count against one allowance kept in the Vault folder (`quota-brightdata.json`, group-writable like the Vault; no installer change). Each call books its maximum first and settles the real record count after, so the limit can't be passed; scheduled jobs also spread it evenly across the period, while manual buttons can use what's left. The period resets on a chosen **day of the month** (default 1; matches the Bright Data billing date; a day past a short month's end uses its last day). When the limit is reached, calls are skipped and sources keep what they have until the reset. Set the limit and reset day in EventTrakr → Settings → Data Providers or PriceWatch → Settings → Trust scores; both show this period's usage per app. A feature can have its own **allowance inside the limit** (EventTrakr's Instagram polling: default 2,000). Replaces PriceWatch's own 500-record cap.
- **Dashboard → Settings → Vault:** a **Data providers** group: `BRIGHTDATA_API_KEY` (EventTrakr, moved from NewsCast) and `PRICEWATCH_BRIGHTDATA_API_KEY`. `scripts/migrate_secrets_to_vault.py` also moves a PriceWatch key out of its database.
- **Installer ready check:** the install ends by checking, as each service user, that data folders are writable and owned, the Vault reads and saves, Notify's status is readable, the exposure flag is writable, sudo works for services/logs/backups/updates, and tesseract and Chromium are present. Saved to `/var/lib/stonepi/ready-check`; the install site reports it.
- **Dashboard:** QR code for the Tailscale login link (Settings → Network).

### Changed
- **SportGuide 0.0.7:** football reads **timezone.football** (channels in the Pi's own country) and **WheresTheMatch** (UK channels, marked "(UK)" outside the UK) and merges them per match, from each site's HTML structure over plain HTTP (browser as fallback). Matches show the channel, "Club's official stream", "Channel TBC" or "Not on TV in <country>" instead of "Check guide", and open the match's own page. Adds `beautifulsoup4`.
- **PriceWatch:** watches are private to whoever created them; admins still see and manage every watch.
- **Installer:** one pip run per app (requirements plus shared packages together), skipped when nothing changed; pip upgrades itself only for a new virtualenv. Re-running the installer no longer uninstalls and reinstalls every package.
- **Installer:** one shared, root-owned Chromium for EventTrakr and SportGuide, installed once (headless shell only, ~150 MB less); Playwright's `install-deps` (its own apt update + install) runs only if Chromium can't start. Installs `tesseract-ocr` for EventTrakr's poster reading.
- **Installer, faster:** one apt run with the right package names for Bookworm or Trixie (no failing first attempt), `unattended-upgrades` included; shared StonePi packages install without a throwaway build environment per package per app, and pip no longer upgrades itself in every new venv. About half the Python install time per app.
- **Dashboard:** live tile status is fetched in the background, so a slow or stopped app can't hold up Home.
- **Faster pages and a quieter Pi** (it shares its CPU with Tailscale's encryption, so this matters most remotely):
  - Auth remembers whether the factory password is still set instead of re-running argon2 (~0.2-0.4 s of CPU) on every admin page, and sign-in no longer blocks Auth's other requests while it checks a password.
  - Dashboard's background monitor re-checks nginx with `systemctl` every 20 s instead of every 2 s, and only rebuilds its summary when something was refreshed; automations reuse its results instead of probing every service again each minute; the USB backup check no longer walks every file on mounted drives.
  - Dashboard Services pages use the monitor's results instead of probing every service per visit; Settings → Network reads the Tailscale API settings from the Vault directly (no root helper starting Python twice); Settings caches Notify's summary for 30 s; Home skips an admin-only Auth call for members.
  - The Tailscale sign-in poll runs every 4 s and stops after 5 minutes instead of calling the Tailscale CLI every 2 s indefinitely.
  - NewsCast remembers which icon belongs to which feed until the icon folder changes, instead of searching it and reading files for every feed and story on each page.
  - Apps no longer write an access-log line per request to the journal (nginx already logs requests); Library downloads use idle disk priority; the reader's per-asset access check runs without a thread hop.
- **Release builds** come from an LF export of the tag (`git -c core.autocrlf=false archive …`); see `deploy/RELEASE.md`.
- **Install summary** shows the Recover console login (user `stonepi` and its password) next to the first admin password, and says it is a separate login. The web bootstrap's final box shows it too.
- **Installer:** pip runs with `PYTHONWARNINGS=ignore:DEPRECATION`, hiding the wall of piwheels `pytz` "Wheel filename is not correctly normalised" warnings on fresh installs.

### Fixed
- **Upgrades restart Recover and the failover monitor.** The installer only ran `enable --now`, which leaves a running unit on its old code, so after an update Recover kept showing the old version and its new Dashboard button and Sign out didn't work until a reboot.
- **CPU readings** (Car Thing, Dashboard, TRMNL) are the use since the last reading instead of a fresh 0.12 s sample that mostly read 0–3%.
- **Car Thing editor:** button and dial labels sat on the device drawing and overran at desktop widths; they now sit around it.
- **Upgrades from early setups:** apps whose env file lacked `STONEPI_DATA_DIR` kept files under `/opt/stonepi/apps/<app>/data` (FileServe hosted pages, NewsCast favicons); once the installer added the key they read `/var/lib/stonepi/<app>` and existing FileServe pages returned Not Found. The installer now copies those files across once (never overwriting, no databases/secrets/keys; the `/opt` copy is kept).
- **Library reader:** PDFs in a ZIM opened as "This page has been blocked by Chrome" (Kiwix's CSP `sandbox` stops Chrome's PDF viewer); nginx now drops that header for PDFs only.
- **Sign-in to a Library link:** Auth's redirect back to `/library/...` was rewritten to `/auth/library/...` (a 404) because `/library` was missing from the platform path list in `stonepi_auth.prefix`; a test now checks every catalog path.
- **Dashboard Library tile:** shows its standard description; the live line appears only while a download runs (it showed the installed title, e.g. "Knots").
- **Fresh installs — Health** returned an internal error: the installer locked Notify's data folder (`chmod 700`) and Dashboard reads Notify's status from it. `/var/lib/stonepi/notify` is now group-readable by `stonepi-dash`, and an unreadable status file shows as not configured.
- **Fresh installs — Settings → Network → exposure** couldn't be saved (`/var/lib/stonepi/exposure` was created as root). It's owned by `stonepi-dash`, and a failed save shows a message.
- **Fresh installs — Vault:** only Dashboard could write it, so Notify's ntfy token was silently not saved and NewsCast, EventTrakr and PriceWatch kept keys in their own databases. The Vault is group-writable for every service user (`2770`, files `660`); saves re-read the store under a file lock and swap it in atomically, and a store that can't be read is never overwritten. Notify reports a failed token save.
- **Fresh installs — data ownership:** migrations run as root after services start, and SQLite could leave root-owned `-wal`/`-shm` files. The installer restores every owner afterwards (`fix_data_ownership`).
- **0.1.8 release tarball** had CRLF scripts (built on Windows), so the installer stopped at line 2.
- **Restore** reset the Vault to `750`/`640`, undoing the fix above; it now matches the installer.
- **Restore** never restored Library content (wrong arguments to the copier).
- **SportGuide on phones:** the football league filters were squeezed to an invisible strip and long lists could clip. League filters are one swipeable row on phones and wrap from tablet width up.
- **SportGuide:** football leagues come from the competition, not club names (an FA Cup tie with Man United was filed under Premier League; "International Friendlies" under Serie A).
- **PriceWatch:** the low-rated warning repeated when a shop's price went up and back down; "Current lowest" went blank when no offer passed the stock/condition filters.
- **Library — custom folder** storage always failed on a Pi ("Can't write there"): the app checked the folder before the root helper had created it. The helper now prepares it first (`prepare-folder`), opens `/media/<user>` desktop mounts to the Library and its reader (ACL, traverse only; installs `acl`), and a failed reader switch is reported instead of ignored.
- **Library — Kiwix install** waits for the apt lock (busy on a freshly flashed Pi) and runs outside the Library's memory limit, so it can't be killed half-way.
- **Restore** rewrites the Library drive's exFAT `uid`/`gid` for this Pi's `stonepi-library`, and folders it creates for restored content belong to the Library.
- **Installer:** restarts the Kiwix reader if it's running so a changed unit applies, and the ready check covers it (group membership, can read Library data, running when enabled).
- `backup.conf` written by the local-schedule save pinned `APPS` without newer apps and dropped other keys; it keeps `INCLUDE_LIBRARY_CONTENT`, and backups add `stonepi-library` to an older pinned list.
- **Auth:** after signing in you land on the Dashboard page you asked for (e.g. Notifications) instead of a 404 at `/auth/notifications`.

### Security
- **Recover login lockout** can no longer be dodged by a local process forging X-Real-IP: the installer writes a root-only token (`/etc/stonepi/recover-proxy.token`) into a root-only nginx snippet that nginx sends on `/recover/`, and Recover trusts proxy headers only alongside it. The Recover password set from Settings → Vault must be at least 12 characters.
- **Per-app permissions audit (2026-10-03):** every user app checked for member actions with household-wide or public impact.
  - **NewsCast:** `require_admin` only checked sign-in, so members could change other members' sources, import catalog packages into the admin's paper and overwrite household settings; admin routes, the sources API and household settings are now properly scoped, and a demoted admin loses NewsCast admin.
  - **FileServe:** new "Publish pages" (on) and "Publish without a password" (off) permissions; protected and switched-off pages only skip the password for their owner or an admin; Studio Publish also needs Studio's permission.
  - **Library:** custom storage folders, drives, backup inclusion, setup and the speed limit are admin-only (the custom folder was only hidden in the page).
  - **PriceWatch / PriceScout:** "Manage watches" and "Strike alerts" enforced; household retention and Bright Data lookup controls admin-only; PriceScout refresh needs "Manage sources" and uses one household postcode.
  - **Pinboard:** "Post notices" and "Assign reminders to others" permissions (on by default).
  - **Background jobs** (NewsCast, PriceWatch, SportGuide, EventTrakr) honour revokes within 5 minutes through a shared Auth roster helper (`stonepi_auth.roster`) instead of waiting for the 14-day sign-in cookie; if Auth is unreachable they carry on as before.
  - **Permissions missing from an older sign-in cookie** use the catalog default, so members keep default-on permissions without signing in again.
- **Restore** no longer runs `chown -R` as root on a folder named in the Library-written manifest; the copier checks `content_dir` and sets ownership file by file.
- **Library root helpers** accept only the backup drive's `StonePi-Library/` folder, and hand an existing folder under `/mnt`, `/media` or `/srv` to the Library only if it's empty, already the Library's, or holds nothing but ZIMs (restore falls back to the microSD otherwise). The backup copier accepts only plain `*.zim` names from allowed folders and never follows links.
- **Library:** a Kiwix metalink file name that isn't a plain `*.zim` name is refused; sign-in return links with tabs, newlines or backslashes no longer leave StonePi.
- **PriceWatch:** members could edit, pause or delete each other's watches (now owner-scoped).
- **Pre-release review (2026-10-03):**
  - **FileServe:** hosted pages, ZIP sites and their assets load in a CSP sandbox (no same-origin) with nosniff, so an uploaded page can't act as whoever opens it; the URL fetch proxy blocks loopback/link-local and re-checks every redirect.
  - **Recover:** CSRF tokens on every form, sign-in rate-limited per IP and overall, restore paths resolved against the backup roots. The password lives only in root-only `/etc/stonepi/recover.passwd` (Vault copies move there and are deleted; Dashboard sets it through the backup helper on stdin, never argv or the Vault). Port 8099 only accepts LAN and tailnet addresses.
  - **NewsCast:** remote SVG favicons are no longer cached (old ones purged) and `/favicons` is served with a locked-down CSP; feed, article and favicon fetches refuse loopback/link-local (and private addresses unless `NEWSCAST_ALLOW_PRIVATE_FEEDS=1`) on every redirect hop.
  - **EventTrakr:** the same for source favicons: no SVG/HTML cached, and `/events/favicon-cache/` is served with a sandbox CSP.
  - **Dashboard sudo:** wildcard `systemctl`/`journalctl` sudo rules replaced by `stonepi-service-helper`, which takes one validated `stonepi-*` unit (logs with `--no-pager`). Automations' backup start and app self-restarts after an update use it too; other apps exit and let systemd restart them.
  - **Venvs are root-owned** (service users could previously plant code that root ran on the next install or update).
  - **First admin password is random** (16 characters, saved root-only to `/etc/stonepi/initial-admin.txt`, printed at the end of install); no more `admin`/`admin`. Login banners no longer quote it.
  - **Fail closed without a session secret:** Library (and the Kiwix reader's `/_auth`), PriceWatch and the Car Thing editor outside dev; Pinboard, Notify, PriceScout, SportGuide and Studio return 503 on a platform install (`/etc/stonepi`) with no secret instead of opening up (solo runs unchanged).
  - **PriceWatch:** the shared Bright Data limit, reset day and key are admin-only.
  - **Car Thing:** udev rule matches only the Car Thing (`18d1:4e40`), not every Google/Android USB device.
  - **Firewall:** Cockpit really is blocked over Tailscale (rule order matched the comments' intent); re-applying the firewall replaces only StonePi's table instead of `flush ruleset`, so Tailscale's rules survive.
  - **Install:** the bootstrap requires the release checksum (`--insecure-skip-checksum` to override) and resumes an interrupted install instead of reporting "already installed"; Tailscale comes from its signed apt repository and a failure no longer aborts the install; `adb` and the Car Thing files are optional; Notify's unit allows sudo so the Car Thing switch works; the ready check covers every enabled app's port.
  - **Upgrades:** `ADMIN_PASSWORD` moves from the shared `stonepi.env` (read by every app) to `auth.env`, which is now root-only 600; the firewall restarts tailscaled once if an earlier `flush ruleset` had wiped its rules (skipped, with a hint, when SSH comes in over Tailscale).
  - **Defaults:** NewsCast, EventTrakr and FileServe bind `127.0.0.1` unless told otherwise; Library reports a missing root helper instead of simulating success on a Pi.
  - **Release build:** `.gitattributes` keeps shipped files LF; `build_release_zips.py` has an explicit deny list (DBs, keys, secrets, `.env*`, caches), converts text to LF, and refuses to build while files `deploy/install.sh` needs are untracked (`--allow-dirty` to override; `--dry-run` to list). Requirements pinned exactly (EventTrakr drops `pytest`).

### App versions in this cut

Platform: **0.1.9**

| System (ships with platform) | Version |
|-----|---------|
| dashboard | 0.1.9 |
| auth | 0.1.9 |
| notify | 0.1.9 |
| recover | 0.1.9 |
| carthing | 0.1.9 |

| Apps | Version |
|-----|---------|
| newscast | 0.0.7 |
| fileserve | 0.0.7 |
| eventtrakr | 0.0.7 |
| pinboard | 0.0.7 |
| studio | 0.0.7 |
| pricescout | 0.0.7 |
| sportguide | 0.0.7 |
| pricewatch | 0.0.7 |
| library | 0.0.7 |

| Packages | Version | Why |
|-----|---------|-----|
| stonepi_auth | 0.1.1 | Library and new app permissions in the catalog, permission defaults, shared Auth roster (`roster`), platform lock (`platform_lock`) |
| stonepi_contracts | 0.1.1 | `library.*` and `pricewatch.low_rated_offer` events |
| stonepi_vault | 0.1.1 | group-writable store, locked atomic saves, shared Bright Data quota (`quota`) |
| stonepi_display | 0.4.0 | Car Thing panel feeds and config (pages, widget sizes; `carthing` module), CPU reading between calls |
| stonepi_automations | 0.1.1 | backup start through `stonepi-service-helper` |
| stonepi_update | 0.1.1 | restarts through `stonepi-service-helper`; a failed restart of another app no longer exits the caller |

## 0.1.8 — 2026-09-29

### Versions (single source)
- App lists come from `APP_CATALOG`: Dashboard Settings → Updates (every app, grouped System / Apps), service icons, Health journal units, and `scripts/build_release_zips.py` (adds the missing `notify` zip).
- Catalog `ships_with: platform` on the system apps (Dashboard, Auth, Notify, Recover): they take the platform version, have no zip of their own, ship inside `stonepi-platform-*.zip`, and Settings → Updates shows them as "Updates with the StonePi platform". `stonepi_auth.UPDATABLE_APP_IDS` = the user apps.
- `build_release_zips.py --versions-table` prints the System / Apps table for each cut from `VERSION` + `__version__`.
- `stonepi_auth.brand.asset_rev()` / `fonts_rev()`: automatic `?v=` cache-busting in every app (Recover has a local copy); no hand-typed tokens left in templates.
- FileServe / NewsCast hide their in-app updater under StonePi (EventTrakr already did).
- Guard tests (`packages/stonepi_auth/tests/test_platform_consistency.py`): no literal `?v=` tokens, zip ids and Recover's unit list match the catalog, `stonepi_contracts.APP_LABELS` matches catalog names.

### Displays / TRMNL
- **Multiple TRMNL Displays** in Notify, each with its own Private Plugin webhook (Vault `DISPLAY_WEBHOOK_URL` / `DISPLAY_WEBHOOK_URL_<ID>`), interval and device.
- **Drag-and-drop screen builder** with a real TRMNL Framework render (sample or live data).
- **Universal Liquid template** pasted once per plugin; layout is part of each push. Payloads carry only the variables a Display's widgets read (≤ 2 KB).
- `stonepi_display` 0.3: `grid`, `templates`, `render`, `push`, `variables` modules replace `layout` / `service` (fixed Household / Status wall designs and the block catalogue are gone). `stonepi_contracts`: `WIDGET_SIZES` (`small` 1×1, `medium` 2×1, `large` 2×2, `wide` full width), widget `code`, `widget_by_code`; `BLOCK_TO_WIDGET` removed.
- Fixed Notify pushes sending variable names the Liquid never read.

### Platform
- **Easy install:** README and `deploy/INSTALL.md` point to [stonepi-install.vercel.app](https://stonepi-install.vercel.app) — flash Raspberry Pi OS, SSH in, `curl -fsSL https://stonepi-install.vercel.app/install.sh | sudo bash`. Releases attach `stonepi-source-<version>.tar.gz` for that bootstrap. `scripts/*-bootstrap-on-pi.sh` overlay helpers are now local-only (gitignored, excluded from the platform zip).
- **Renamed platform services:** Notifications → **Notify** (`apps/notify`, `stonepi-notify`, `/notify/`, `/var/lib/stonepi/notify`, `/etc/stonepi/notify.env`, `STONEPI_NOTIFY_URL`) and Recovery → **Recover** (`apps/recover`, `stonepi-recover`, `/recover/`, `/etc/stonepi/recover.passwd`, Vault `STONEPI_RECOVER_PASSWORD`). Ports unchanged (8012 / 8099). `deploy/stonepi-migrate-renames.sh` (run by `install.sh`, `stonepi-restore` and the full push overlays) retires the old units and carries venv, data, env, passwd, Vault key and failover snippet forward; nginx 308-redirects `/notifications/` and `/recovery/`; old session cookies, grants and `STONEPI_NOTIFICATIONS_*` env names are still honoured.
- **Remote latency (Phases 1–4):** failover hysteresis (3 misses / 2 passes, curl max-time 8); Dashboard overview collector + loopback health probes; background jobs for restore/drill/update; self-hosted fonts at `/assets/fonts/`; nginx static aliases (HTTP + optional TLS), higher keepalive, `absolute_redirect off`; uvicorn `timeout_keep_alive=15`; Tailscale helper socket timeout + Serve-only when proxying loopback:80; CLI `/sports/` + `/watch/`
- **Latency follow-ups:** Home restores saved launcher order; password change forwards Auth session cookie (`fac` clears); Overview overlays disabled apps into Watch; Studio/PriceScout form POSTs sync; collector skips immediate re-probe after prime
- **Pi resource contention (Phase 3):** scraper units Nice/CPU/IO weight + MemoryMax=400M; auth/dashboard MemoryHigh + OOMScoreAdjust; shared `stonepi_browser` Chromium fcntl lock; EventTrakr deep search backgrounded; SportGuide daily refresh scheduler-only; PriceScout boot refresh delayed 10 min; PriceScout/SportGuide SQLite WAL
- **Request-path performance (Phase 2):** vault + hostname 30s TTL caches; Dashboard drops `/api/me` on render (`fac` claim), shared Auth httpx client, Backup/ACL caches; login `next` prefix for NewsCast/EventTrakr/FileServe; EventTrakr/FileServe skip static/favicon work
- **Appliance hostname** is admin-controlled under Dashboard → Settings → Network (`stonepi-hostname` helper + `/var/lib/stonepi/hostname` hot-read via `stonepi_auth.platform_hostname()`). NewsCast/FileServe no longer own a Hostname settings field.
- **App catalog:** Recover is a system service (with Dashboard, Auth, Notify); Dashboard Services groups System / Apps
- **Local backup:** scheduled single copy at `/var/backups/stonepi/current`; dual local/USB stamps; Recover HTML login + restore picker
- Local backup rotate keeps `current.prev` until new `current` is in place; timer uses `Unit=` (not `Requires=` oneshot)
- Vault `STONEPI_RECOVER_PASSWORD` preferred for Recover login; Vault save syncs `recover.passwd`
- **README** opens with the StonePi pitch and tagline ("The bedrock of your digital home."); the use-case table follows the pitch order and lists Notify; Recover (Recovery Console) is in the Portal table.
- `stonepi_watch.summarize()` / `summary_text()`: one Watch headline for Dashboard Health, the status API and TRMNL displays. Several services down read "Multiple services are not running (NewsCast, Studio)" on plain-text surfaces.

### Updates
- **App updates from Settings → Updates work on the Pi.** Dashboard downloads and checks the release; the new root helper `stonepi-update-helper` (installed by `install.sh`, one sudoers line) installs it into the app's own venv, restarts it, waits for its health check and rolls back automatically if it fails. Releases attach `SHA256SUMS` (written by `build_release_zips.py`) and downloads must match it. Platform updates still use the installer (`--reinstall`) until in-place platform updates land.

### Apps
- **Studio projects are per person:** only the owner can open, chat on, rename, delete or publish a project; admins see everything under **All projects** with a filter by person. Pre-existing projects move to the first admin who opens Studio.

### Platform / nginx
- **Tailscale cellular path:** gzip for proxied text, conservative cache for versioned static (`7d` with `?v=`, `1h` without), upstream keepalive, WebSocket-safe Connection map
- Trust Tailscale Serve only from loopback (`real_ip` + forwarded proto map) so rate limits see `100.x` and HTTPS redirects stay correct
- **stonepi-tailscale:** read-only `status`, honest `ServeHTTP` from `serve status --json`, Serve setup only on `up` with timeout + `ServeEnableURL`

### App versions in this cut

Platform: **0.1.8**

| System (ships with platform) | Version |
|-----|---------|
| dashboard | 0.1.8 |
| auth | 0.1.8 |
| notify | 0.1.8 |
| recover | 0.1.8 |

| Apps | Version |
|-----|---------|
| newscast | 0.0.6 |
| fileserve | 0.0.6 |
| eventtrakr | 0.0.6 |
| pinboard | 0.0.6 |
| studio | 0.0.6 |
| pricescout | 0.0.6 |
| sportguide | 0.0.6 |
| pricewatch | 0.0.6 |

## 0.1.7 — 2026-09-24

### UX
- **Settings hub (phone/tablet):** Dashboard and NewsCast use a grouped hub → section drill-in (with L2 panel icons + short subtexts); laptop+ keeps chips/stacked cards
- NewsCast: briefing/sources/filter sheets, catalog seed vs added feeds, mobile sheet scroll fixes
- PriceScout: safer offer ingest when Tjek pages repeat or omit ids

### App versions in this cut
| App | Version |
|-----|---------|
| dashboard | 0.1.7 |
| auth | 0.1.6 |
| newscast | 0.0.4 |
| eventtrakr | 0.0.3 |
| fileserve | 0.0.0.9 |
| pinboard | 0.0.3 |
| pricescout | 0.0.3 |
| sportguide | 0.0.2 |
| studio | 0.0.5 |

## 0.1.6 — 2026-09-22

### UX
- **Global responsive contract**: shared viewport tiers **720 / 1024 / 1440** (side rail at ≥1024 for portal and all apps — removes the 800–899 cliff)
- Auth login/status: phone safe-area, `--tap` targets, denser card padding
- Portal + all apps: main column fills width beside the rail on laptop/desktop; Settings panels 2–3 columns; list/card pages (Saved, Search, Feeds, Pages, events, offers, projects, listings) use multi-column grids
- NewsCast OPDS/URL wrap; Studio split panes fit short laptop heights; Pinboard notice/reminder grids on tablet+
- Docs: [deploy/responsive-audit.md](deploy/responsive-audit.md), ux-stonepi + new-stonepi-app chrome; optional [scripts/responsive](scripts/responsive/) overflow smoke

### App versions in this cut
| App | Version |
|-----|---------|
| dashboard | 0.1.6 |
| auth | 0.1.6 |
| newscast | 0.0.3 |
| eventtrakr | 0.0.3 |
| fileserve | 0.0.0.9 |
| pinboard | 0.0.3 |
| pricescout | 0.0.2 |
| sportguide | 0.0.2 |
| studio | 0.0.5 |

## 0.1.5 — 2026-09-21

### UX
- Portal: browser layout prefs, denser Home / Health / Services cards, Users expand control aligned with Health/Services
- Auth hub with quieter chrome and install guidance
- Mobile: keep bottom nav visible when Settings and other tall pages overscroll
- NewsCast: Device / Sources shells, PaywallSkip, sync activity, scrape↔RSS for dual-mode sources, Today / Yesterday / All by publish date, catalog cleanup, mobile nav and story kickers

### App versions in this cut
| App | Version |
|-----|---------|
| dashboard | 0.1.5 |
| auth | 0.1.5 |
| newscast | 0.0.2 |

## 0.1.4 — 2026-09-20

### UX
- Admin nav: **Health** (monitor) vs **Services** (manage enable/disable); Overview route kept at `/overview`
- Health cards: Version + URL labels; URLs follow the hostname you opened; long URLs wrap in-card
- Services cards: Route + Port only (no Healthy / Status lines); enable toggles unchanged
- Shared Settings chrome: General sliders icon; About cards flush; Studio Settings pills match NewsCast
- Studio: Settings → About; admins edit LLM prompt markdown under Settings → Prompts
- Docs: [docs/screenshots/](docs/screenshots/) gallery linked from the root README

### App versions in this cut
| App | Version |
|-----|---------|
| dashboard | 0.1.4 |
| auth | 0.1.4 |
| studio | 0.0.4 |
| pinboard | 0.0.2 |

## 0.1.3 — 2026-09-20

### UX
- Overview absorbs Watch: conditional alert banner, disk + backup stats, one services grid; Settings Watch tab redirects to Overview
- Services: per-card Enabled toggle (autosave); Dashboard and Auth stay always on
- Users: Accounts list first (rows collapsed); Add account expands the create form; new users default to Dashboard only
- Studio: Create landing (`/`) vs Projects (`/projects`); three-up bottom nav
- Windows split-port: app **Home** nav uses dashboard `PUBLIC_ORIGIN` (no longer loops to the app’s own port)

### App versions in this cut
| App | Version |
|-----|---------|
| dashboard | 0.1.3 |
| auth | 0.1.3 |
| studio | 0.0.3 |

## 0.1.2 — 2026-09-19

### UX
- Overview backup card honest about failed/skipped stamps
- Path-install Sign out stays on `/auth` (hostname you opened), not loopback `AUTH_URL`
- Settings → General: Appearance + own password for everyone; admins keep **Users** nav for household accounts
- Theme/palette cookies + auth status page theming
- Launcher tiles stay on the hostname you opened (relative paths; no `.home` → `.local` flip)
- FileServe `/browse` scoped: own pages for members; admin/root only for anonymous visitors
- App Settings General no longer offers local password change when SSO is on (use portal Settings → General)

### App versions in this cut
| App | Version |
|-----|---------|
| dashboard | 0.1.2 |
| auth | 0.1.2 |

## 0.1.1 — 2026-09-19

### Display / TRMNL
- Design presets: **Status wall** (ops board), **Household focus**, **Custom**
- Landscape preview scaled for laptop Settings; Copy markup works on LAN HTTP
- Service metadata on Status wall from app `/api/display` (Auth sessions, EventTrakr favourites, Studio projects, FileServe pages, Pinboard notices, …)
- nginx edge deny list includes `/auth/api/display` and `/studio/api/display`

### Home
- Launcher reorder is drag-to-place (not arrow buttons)

### Install / ops
- Avahi: install `avahi-utils`, force IPv4 address publish for `stonepi.local`
- Cockpit URL defaults / upgrades to `https://…:9090`
- Installer refuses to proceed without `stonepi-public-deny-display.conf`
- Release assets named `stonepi-{app}-{version}.zip` (+ `STONEPI.txt`); updater prefers that prefix
- Hostname-agnostic portal: works via `stonepi.local`, Pi IP, or router LAN DNS (e.g. `stonepi.home`)

### Fixes
- EventTrakr favourite toast no longer reports “Removed” on API errors
- Login / “Back to apps” / app **Home** stay on the hostname you opened (e.g. router `stonepi.home` or LAN IP), not forced to `stonepi.local`
- `safe_next` allows `.home` / `.lan` / private IPs; `portal_home_url()` builds absolute portal links so PrefixRewriter does not turn `/` into `/auth/`

### App versions in this cut
| App | Version |
|-----|---------|
| dashboard | 0.0.2 |
| auth | 0.0.2 |
| eventtrakr | 0.0.2 |
| studio | 0.0.2 |
| (unchanged) newscast, fileserve, pinboard | see each app |

### Packages
- `stonepi_display` 0.1.1 — Status wall Liquid + fixed layouts
- `stonepi_update` — matches `stonepi-{app}-*.zip` (legacy `{app}-*.zip` still accepted)

## 0.1.0 — prior

- Initial packaged platform baseline
