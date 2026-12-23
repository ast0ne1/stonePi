# StonePi

**The bedrock of your digital home.**

StonePi is a private hub for your home on one Raspberry Pi. It brings you the news you want on your e-reader, shows what's on locally and in sport, finds supermarket deals, watches prices, plays internet radio around the house, keeps Wikipedia offline, hosts your household's files and small sites, keeps family far away up to date on a screen in their home, and pushes useful updates to your phone, a wall display, a desk panel or a little voice sidekick you can talk to. Everything sits behind one shared sign-in, on your own network, set up once and left running.

> **Set up a Pi: [stonepi-install.vercel.app](https://stonepi-install.vercel.app)** — one command on stock Raspberry Pi OS (64-bit) for a Raspberry Pi 4 or 5.

## Screenshots

<p align="center">
  <img src="docs/screenshots/login.jpg" alt="The shared sign-in" width="250" />
  <img src="docs/screenshots/home.jpg" alt="Home: a greeting and every app one tap away" width="250" />
  <img src="docs/screenshots/health.jpg" alt="Health: apps, users, disk, backup, memory and temperature" width="250" />
</p>
<p align="center">
  <img src="docs/screenshots/services.jpg" alt="Services: each app's route and port, with on and off switches" width="250" />
  <img src="docs/screenshots/users.jpg" alt="Users: household accounts" width="250" />
  <img src="docs/screenshots/settings.jpg" alt="Settings: General, Network, Vault, Displays, Phone alerts, Sidekick, AI, Automations, Updates, Backup" width="250" />
</p>

*Sign-in, Home and Health; Services, Users and Settings. Every page works on a phone, in light or dark.*

## Apps

Home tiles. Each app has its own README with setup details.

| App | Path | What it does |
|-----|------|--------------|
| **[NewsCast](apps/newscast/README.md)** | `/news/` | A daily paper from feeds you choose, for phone or e-reader (OPDS for CrossPoint and KOReader), and a front page that lays the day out like a broadsheet, with weather, what's on, sport, reminders and price alerts beside the stories, ready to print on A4 or A3. Optional AI summaries and translation. |
| **[EventTrakr](apps/eventtrakr/README.md)** | `/events/` | What's on near you: a map of the week and a 7-day agenda from websites, ICS feeds, Facebook events and Instagram accounts (an event listed by several sources shows once); favourites; webcal and Google Calendar; an optional public agenda. |
| **[SportGuide](apps/sportguide/README.md)** | `/sports/` | Sports TV and stream schedules (AFL, cricket, rugby including internationals from World Rugby, football) for the teams you follow, in your timezone, with kick-off alerts. |
| **[PriceScout](apps/pricescout/README.md)** | `/prices/` | This week's supermarket offers across Danish chains, a shopping list, and Salling food-waste deals for the household postcode. |
| **[PriceWatch](apps/pricewatch/README.md)** | `/watch/` | Watch named products on PriceRunner until they hit your price; Compare every retailer's offer, with Trustpilot trust scores. |
| **[Library](apps/library/README.md)** | `/library/` | Wikipedia, Wikivoyage, Gutenberg and other references offline through Kiwix, on microSD, USB or SSD; the reader is behind sign-in. |
| **[FileServe](apps/fileserve/README.md)** | `/files/` | Put HTML, PDF, Word or zip sites on a household URL, with keep-until, passwords (behind a StonePi sign-in page) and an upload size you set. Share a page with others in the household, or keep FileServe to the home network. Hosted pages load sandboxed. |
| **[Studio](apps/studio/README.md)** | `/studio/` | Chat-build a simple site, guide or game and publish it to FileServe. |
| **[Pinboard](apps/pinboard/README.md)** | `/pinboard/` | The household's board: notes, links, reminders and checklists, in a list or laid out freely on a canvas; add links from any page or the share sheet; pinned cards show on the displays. |
| **[Ripple](apps/ripple/README.md)** | `/ripple/` | Keep family far away up to date: post news and photos (location details removed), with an optional date for when it happened, and the newest appear on a TRMNL e-ink screen at their home, up to four recent photos together, with an optional line for your city, part of the day, time difference and weather, and notes for upcoming public holidays (both countries) and whether it's a good time to call. |
| **[Radio](apps/radio/README.md)** | `/radio/` | Internet radio on your phone or computer, a speaker on the home network (DLNA) or the Pi itself (Odio, set up by the installer, which also makes the Pi an AirPlay and Spotify Connect speaker): the household's Home stations, your own favourites, Discover, and the song on air. On the Car Thing in real Winamp, AMP BOY, RealPlayer and TouchAmp skins. |

## Platform

Always on; not Home tiles.

| Part | Path | Role |
|------|------|------|
| **[Dashboard](apps/dashboard/README.md)** | `/` | Home launcher (your app order carries to the app switcher, Health and Services), **World** (Pixel World: your apps as a little isometric town, each plot's beacon showing how that app is doing; also on a Homepage screen and the Car Thing), **Health** (host and apps, updates live), **Services** (enable, start, stop, restart, logs), **Users**, and admin **Settings**: General, Network, Vault, AI, Pixel World, Automations, Updates, Backup, About. |
| **[Auth](apps/auth/README.md)** | `/auth/` | One household sign-in across every app. |
| **[Notify](apps/notify/README.md)** | `/notify/` | Where apps' updates go: TRMNL wall displays, the Car Thing panel, and ntfy phone alerts. Also shows web pages the Pi can reach (a Homepage dashboard, say) on either display, and **Sidekick**, where Pebbles are paired and managed. |
| **[AgentLink](apps/agentlink/README.md)** | (Pebble API `/agent/pebble/v1/`) | The one way in for agents and agent devices such as **Pebble**: each device is bound to one person, uses only the tools switched on for it, and every use is logged (never what was said). Speech is turned into text and back on the Pi. Managed in Notify → Sidekick. Ships with the platform. |
| **[Car Thing](apps/carthing/README.md)** | (USB) | A Spotify Car Thing plugged into the Pi becomes a touch-and-dial panel: pages of widgets (System, Clock, Clock & weather, Weather, Music, Radio, an Audio launcher, sport, events, news, Pinboard, Pixel World, Pocket Tank, Season's Greetings, a web page with a ↻ to capture it again) under a header that can stay, auto-hide or go, a Spotify remote (Now Playing with artwork-coloured backgrounds, seek and a liked tick; Speakers, presets, dial volume), a Radio player in real Winamp-era skins (each player can wear the other's look) and a weather screen, a screensaver when idle (clock, album artwork, a web page, Pixel World, a live Pocket Tank aquarium, Bouncing logo, Matrix, or the Windows 98 3D Pipes, Flying Through Space, Mystify Your Mind, 3D Flower Box and 3D Maze; a Christmas tree and a hanukkiah can take over during the holidays), and a System screen with each service's state, memory and last log lines, and restarts behind an admin PIN. An IR remote (a Flirc USB receiver in the Pi) can drive it from across the room and play, pause and change the volume of Spotify and Radio even while it sleeps, and an NFC reader starts a Spotify playlist or album when you put its tag down. Set up under Notify → Displays → Car Thing. Ships with the platform. |
| **[Recover](apps/recover/README.md)** | `/recover/`, `:8099` | Recovery Console for when the portal itself is down: restart services, restore a backup. |
| **[Cockpit](https://cockpit-project.org/)** | `:9090` | Web console for the Raspberry Pi's operating system, separate from StonePi: system updates, storage, networking, logs and a terminal in the browser. Installed by the installer; sign in with your Pi's Linux user, not your StonePi account. |

**Displays and alerts.** Apps own their data and only emit when something useful happens; Notify decides where it goes.

- **TRMNL** (e-ink, for a wall or fridge): one Display per screen, laid out in a drag-and-drop builder over a real render of the device, pushed on a timer. A **Web page** Display instead shows a captured web page, converted for e-ink. A **Ripple family board** Display shows Ripple's posts on a TRMNL at family elsewhere: name, model and webhook, and the rest is set up for you (from Ripple → Settings → Family display).
- **Car Thing** (touch and dial, for a desk or dash): saved configs with pages, widget sizes, page header, button and dial actions, clock faces, screensaver styles, the Now Playing look, Spotify music presets and IR remote buttons (learn a button, then pick what it does), edited beside a live preview. Device, Spotify sign-in and saved configs are on its Setup page. The device keeps its own firmware and gets its screen back when the panel is switched off.
- **Pebble** (a cute little voice sidekick for StonePi): push to talk (or use a wake word) and ask about StonePi, the weather, today's events, reminders and notices, the news, sport on TV or your price watches, and it answers out loud; its face shows the house's mood. Each Pebble belongs to one person and only uses the apps switched on for it in Notify → Sidekick; it can work away from home over Tailscale Funnel, switched on per Pebble.
- **ntfy** (phone): paper ready, a PriceWatch strike, an event or kick-off you follow, a backup that needs attention, a Spotify sign-in about to run out. Uses ntfy.sh or your own ntfy server, where everyone picks their own topic.
- **Web pages** (Notify → Displays → Web pages): any page the Pi can reach, captured with the shared headless Chromium, with a clean-up preset, parts to hide, extra CSS and zoom. Shown on a TRMNL Web page Display, or on the Car Thing as a full-page widget or a screensaver.
- **Pixel World on a Homepage screen:** mint a display token under Dashboard → Settings → Pixel World and show the town in a [Homepage](https://gethomepage.dev/) iframe; list the Homepage machine under **Homepage embed origins** (only this Pi may embed it until you do).

## People and permissions

Admins add people under **Users**, choose which apps each person can open, and what they may do inside each app. Admins can do everything. A permission takes the default below until an admin changes it for that person; revoking one also stops that person's background jobs (scheduled scrapes, alerts) within five minutes.

| App | Permission | Default for members |
|-----|------------|---------------------|
| (all apps) | Phone alerts: personal ntfy alerts set up from the bell | off |
| NewsCast | Add custom feeds · View status | off · off |
| EventTrakr | Manage sources · Instagram & Facebook (paid lookups) · Share agenda publicly · Google Calendar sync | on · **off** · on · on |
| PriceScout | Manage sources (stores, refresh) | off |
| PriceWatch | Manage watches · Manage sources · Strike alerts | on · off · on |
| SportGuide | Refresh schedules | off |
| Library | Manage content (install, update, remove) | off |
| FileServe | Publish pages · Publish without a password | on · **off** |
| Studio | Use LLM · Publish to FileServe | off · off |
| Pinboard | Add and pin cards · Assign reminders to others | on · on |
| Ripple | (none: anyone with Ripple posts; authors change their own posts, admins any post and the family display) | — |
| Radio | (none: anyone with Radio plays and keeps their own favourites; admins look after the Home stations) | — |

Defaults that are off cover shared or costly actions: refresh scrapes, multi-gigabyte downloads, paid lookups, AI spend and publishing open pages. Household-wide settings (NewsCast's paper layout and filters, Library storage and backups, PriceWatch retention and lookups, the PriceScout postcode, the Bright Data limit) are admin-only.

## Optional extras

StonePi needs only the Pi and a phone or laptop. Add what fits your household; keys go in **Dashboard → Settings → Vault**.

| Want… | Get… | Where |
|-------|------|-------|
| The paper on an e-reader | **[Xteink X3 / X4](https://www.xteink.com/products/xteink-x3)** with **[CrossPoint](https://crosspointreader.com/)**, or a Kobo with **[KOReader](https://koreader.rocks/)** | NewsCast → Reader ([setup](apps/newscast/README.md#e-reader)) |
| A wall or fridge display | **[TRMNL](https://trmnl.com/)** | Notify → Displays: one Private Plugin per screen, webhook in Vault; a Web page Display uses a Webhook Image plugin instead |
| A voice sidekick | **Pebble**: a Waveshare ESP32-S3-Touch-AMOLED-1.75C running the [Pebble firmware](https://github.com/ast0ne1/pebble-esp32); a 64-bit Raspberry Pi OS for speech | Notify → Sidekick (add with the code it shows); speech engines: Sidekick → **Set up speech** (or `sudo stonepi-speech-setup`); the model that answers: Dashboard → Settings → AI → Spoken replies |
| A screen for family far away | A **[TRMNL](https://trmnl.com/)** at their home with a **Webhook Image** plugin | Ripple → Settings → Family display → Set up the family display |
| A desk or dash control panel | **Spotify Car Thing** with ADB-enabled firmware, on USB | Notify → Displays → Car Thing |
| A remote for the Car Thing | A **[Flirc](https://flirc.tv/)** USB IR receiver in the Pi and its remote (taught once with the Flirc app on a computer) | Notify → Displays → Car Thing → Remote |
| Spotify from an NFC tag | A **PN532** NFC reader on the Pi's USB (mode switch on UART) and tags holding a full `open.spotify.com` playlist or album link | Plug it in; tags open Spotify on the Car Thing |
| Backups off the Pi | An **SMB share** or **SFTP server** on your network (a NAS, say) | Dashboard → Settings → Backup → Network |
| Spotify control on the Car Thing | **Spotify Premium** and your own (free) **[Spotify developer app](https://developer.spotify.com/dashboard)** | Notify → Displays → Car Thing → Setup → Music: paste the client ID and connect (`SPOTIFY_CLIENT_ID`, `SPOTIFY_REFRESH_TOKEN` are saved in the Vault for you). The sign-in lasts 6 months; Notify warns 14 days before it runs out |
| Phone alerts | **[ntfy](https://ntfy.sh/)** topic, on ntfy.sh or your own server | Notify → Phone alerts (server, and a username and password or an access token) |
| AI for Studio and Pebble, and optionally NewsCast | A **[Gemini](https://aistudio.google.com/apikey)** (free tier OK), **[Anthropic](https://console.anthropic.com/)** or **[OpenAI](https://platform.openai.com/api-keys)** key, or a local **[Ollama](https://ollama.com/)** server (or a compatible server that several machines share, with an optional key and its own HTTPS certificate) | Keys in Dashboard → Settings → Vault (`GEMINI_API_KEY`, `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, and `OLLAMA_API_KEY` if your server asks for one); a server's own certificate is checked and trusted under Settings → AI → Ollama; models and their order in Dashboard → Settings → AI (Pebble's are **Question planning** and **Spoken replies**). NewsCast works without AI and only uses it once switched on in its Settings → AI. Only cloud requests count toward the monthly AI limit |
| Facebook events and Instagram in EventTrakr | **[Bright Data](https://brightdata.com/)** | `BRIGHTDATA_API_KEY` |
| Retailer trust scores in PriceWatch | Bright Data (Trustpilot) | `PRICEWATCH_BRIGHTDATA_API_KEY` |
| Favourites in Google Calendar | A Google Cloud OAuth client | EventTrakr → Settings → Calendar Integrations (`GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`) |
| Supermarket food-waste deals | Salling Group API token | PriceScout |
| Remote access | **[Tailscale](https://tailscale.com/)** (installed by the installer) | Settings → Network; for `https://<name>.ts.net/`, turn on HTTPS Certificates in the Tailscale admin console, then **Turn on HTTPS** |

Every app's Bright Data use counts against one shared monthly limit (default 5,000 records), set by an admin in EventTrakr or PriceWatch.

## Install

1. Flash **Raspberry Pi OS Lite (64-bit)** with Raspberry Pi Imager for a Pi 4 or 5: hostname `stonepi`, SSH on, your user and password (and Wi-Fi if needed).
2. SSH in and run the installer:
   ```bash
   ssh YOURUSER@stonepi.local
   ```
   ```bash
   curl -fsSL https://stonepi-install.vercel.app/install.sh | sudo bash
   ```
3. Open http://stonepi.local/ (or `http://<pi-ip>/`) and sign in as **admin** with the random password printed at the end, then change it. To see it again: `sudo cat /etc/stonepi/initial-admin.txt`. The Recovery Console's own password (user `stonepi`) is printed there too: `sudo cut -d: -f2- /etc/stonepi/recover.passwd`.

The installer also sets up Odio, the player behind Radio (about 15 minutes more the first time; `--no-odio` skips it). It checks the release's checksum, ends with a ready check, and is safe to re-run: an interrupted install picks up where it stopped, and existing data and settings are kept. Everything comes back after a reboot.

Something broken on an existing Pi? **[stonepi-install.vercel.app/recover](https://stonepi-install.vercel.app/recover)**. Full guide and troubleshooting: **[deploy/INSTALL.md](deploy/INSTALL.md)**.

**From a local copy** (development or offline): copy this folder onto the SD card's boot partition (`scripts\copy-to-sd.bat E:\` skips `.venv`, `data` and `.git`), then on the Pi run `sudo bash /boot/firmware/stonePi/deploy/install.sh --hostname stonepi`.

## Running it

- **Addresses:** every path above works on `http://stonepi.local/`, the Pi's LAN IP, or a router name such as `http://stonepi.home/` (use that when `.local` is unreliable).
- **Security:** a fresh install trusts the home network. Switch to **Internet-facing** under Settings → Network before exposing it beyond your LAN. Checklist: [deploy/SECURITY.md](deploy/SECURITY.md).
- **Backup:** plug in a USB stick labelled **STONEPI-BACKUP** and backup starts automatically, or schedule local backups under Settings → Backup, which can also send each one to a network share. **Keep a copy of `/etc/stonepi/backup.key` somewhere off the Pi:** without it, the passwords and keys in a backup can't be opened on a new card. A restore checks the backup first, keeps a safety copy of what it replaces, and puts everything back if it fails. Restore: [deploy/backup/RESTORE.md](deploy/backup/RESTORE.md).
- **Updates:** Settings → Updates lists the platform and every app. App updates are checked against the release's `SHA256SUMS`, installed by a root helper, and rolled back if the app doesn't come back healthy. Platform updates re-run the installer: `curl -fsSL https://stonepi-install.vercel.app/install.sh | sudo bash -s -- --reinstall`.
- **On the Pi:** `stonepi status`, `stonepi restart`, `stonepi logs`, `stonepi urls`.

## Development

On Windows, `scripts\run-dev.bat` creates per-app virtualenvs and starts everything on `127.0.0.1` with shared sign-in:

| | Port | App | Notes |
|-|------|-----|-------|
| **System** | 8010 | Dashboard | |
| | 8011 | Auth | |
| | 8012 | Notify | Car Thing editor at `/notify/displays/carthing` |
| | 8013 | Car Thing panel | Preview; with `adb` on PATH it also drives a plugged-in Car Thing |
| | 8015 | AgentLink | Listens on all interfaces with faked speech, so a Pebble on the LAN can pair with the PC |
| **Home apps** | 8001 | NewsCast | |
| | 8002 | FileServe | |
| | 8003 | EventTrakr | |
| | 8004 | Pinboard | |
| | 8005 | Studio | |
| | 8006 | PriceScout | |
| | 8007 | SportGuide | |
| | 8008 | PriceWatch | |
| | 8009 | Library | No Kiwix on Windows |
| | 8016 | Radio | Playback is simulated (`RADIO_MOCK=1`); no Odio on Windows |
| | 8017 | Ripple | The family display page is `/display` |

Recover (`:8099` on the Pi) isn't started in dev.

Each app and package has a `tests/` folder (`python -m pytest -q` with the `packages/*` folders on `PYTHONPATH`). Releases: build with `python scripts/build_release_zips.py --all` and follow [deploy/RELEASE.md](deploy/RELEASE.md); versions and notes are in [CHANGELOG.md](CHANGELOG.md). System apps, the Car Thing and AgentLink share the platform version; Home apps have their own.

```text
apps/            dashboard, auth, notify, recover, carthing, agentlink (platform)
                 newscast, eventtrakr, sportguide, pricescout, pricewatch,
                 library, fileserve, studio, pinboard, ripple, radio (Home apps)
packages/        stonepi_auth      sign-in, app catalog and permissions, Auth roster, platform lock
                 stonepi_vault     encrypted secrets, shared Bright Data and AI request limits
                 stonepi_display   display widgets, Car Thing config and IR remote keys, Spotify sign-in, web page captures,
                                   e-ink greys, weather labels
                 stonepi_browser   shared headless Chromium (lock, page capture)
                 stonepi_ai        platform AI: providers (incl. a shared local server), model tiers, fallback,
                                   shared health
                 stonepi_notify    Notify routing and delivery
                 stonepi_contracts event, widget and agent-tool contracts
                 stonepi_audit     audit log (AgentLink: who used what, never what was said)
                 stonepi_update    app updates
                 stonepi_brand     design system: tokens, fonts, logos, app icons
                 stonepi_automations, stonepi_watch
deploy/          install.sh, systemd units, nginx, firewall, backup, helpers,
                 INSTALL.md, SECURITY.md, RELEASE.md
scripts/         run-dev, build_release_zips.py, copy-to-sd, migrations
docs/            screenshots
```

Responsive contract and QA viewports: [deploy/responsive-audit.md](deploy/responsive-audit.md).

## Credits

The Car Thing's Pocket Tank is **[Pocket Tank](https://pocketank.com)** by StratoBuilds, included under the [PolyForm Noncommercial License 1.0.0](apps/carthing/pocket-tank/LICENSE) with its [notices](apps/carthing/pocket-tank/NOTICE). That covers everything in `apps/carthing/pocket-tank/`: you may use, change and share it for any noncommercial purpose; selling it, or something built on it, needs StratoBuilds' written permission.

The Radio skins' authors and sources are in the [Car Thing README](apps/carthing/README.md).

## Licence

StonePi is free software under the [GNU General Public License v3.0](LICENSE): use it, change it and share it, and if you share a changed version, share its source too. It comes with no warranty.

Copyright (C) 2026 Adam Stone.

Parts made by others keep their own terms, listed in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). In particular, **Pocket Tank is for noncommercial use only**.
