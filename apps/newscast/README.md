# NewsCast

**Part of [StonePi](../../README.md)** — daily briefings from the feeds you choose, ready for an e-reader.

| Mode | URL |
|------|-----|
| On the Pi | http://stonepi.local/news/ |
| Windows `run-dev.bat` | http://127.0.0.1:8001/ |

Shared StonePi sign-in (one cookie). On the Pi, **Users** and **Updates** live in the Dashboard; NewsCast Settings keep Publication, Schedule, Filters, Translation, AI, Reader, Notifications, Categories, Catalog and Backup/Restore.

## Why it’s in StonePi

Household “what’s worth reading today” without five news apps — fetch, dedupe, brief, and deliver to **CrossPoint** (Xteink) or **KOReader** (Kobo) over OPDS. Also feeds a **Display / TRMNL** block when enabled.

## Platform notes

- **Grants / capabilities:** `can_add_custom_sources`, `can_view_status` (Dashboard → Users). Phone alerts are a platform permission on the same page.
- **Exposure:** home network vs internet-facing changes OPDS / X3 / sync token behaviour — see [deploy/SECURITY.md](../../deploy/SECURITY.md).
- **Vault keys:** `X3_SYNC_TOKEN`, `NEWSCAST_READER_SSH_PASSWORD`, and related secrets preferred from Settings → Vault. Phone alerts use the shared **Notify** token (`STONEPI_NTFY_TOKEN`, Notify → Phone alerts).
- **Display:** `GET …/api/display` for Notify → TRMNL (denied at nginx edge when public).
- Under StonePi, apps bind loopback; nginx serves `/news/`. Per-app LAN HTTPS is for **solo** runs only.

## What it does

- Fetches RSS on a schedule, or scrapes the homepage when you choose Scrape (dual-mode catalog sources can switch)
- Saves each source as it finishes, so the Briefing fills in during a refresh without reloading
- Deduplicates the same story across outlets (the first source in a refresh keeps it)
- Summarises each story on the Pi (2–3 key sentences), or with AI when you switch it on (Settings → AI; the models are set up for the whole Pi in Dashboard → Settings → AI)
- Optional **translation** per feed (As published / Translate / Translate with Google); whether NewsCast translates with Google or AI is one choice in Settings → AI
- Scores importance; category slotting; per-category OPDS papers
- SQLite store; unfavourited stories drop after retention days
- Mobile-first UI in the shared StonePi design system (light, dark or system theme)
- Per-user feeds, papers, Send library, OPDS catalogs, ntfy topics
- OPDS for CrossPoint / KOReader; JSON / TXT / EPUB downloads
- Send queue for EPUB/PDF as-is; optional ntfy on publish / push

## Web UI

| Tab | What it is for |
| --- | --- |
| **Briefing** | Today / Yesterday / All (publish date), filters, star, bookmark as long-read (`/briefing`) |
| **Front page** | The newspaper button beside search (`/paper`): the day laid out like a broadsheet from Live, Briefing or the published Paper (back issues), side boxes, print A4/A3 |
| **Saved** | Paste a URL; scrape full text into the next briefing |
| **Reader** | Status (delivery health, OPDS, queue), Library and Send (upload EPUB/PDF) |
| **Settings** | Sources (feeds: enable/mute, schedule, scrape vs RSS, keywords) and General (incl. PaywallSkip), Publication, Schedule, Filters, Translation, AI, Reader, Notifications, Categories, Catalog, Backup/Restore — Users/Update when solo |

Search (stories, favourites, Saved long-reads) is in the header.

On the Briefing, tap anywhere on a card to open or close it. Links, the open-article icon and the long-read and Saved buttons keep their own job, and selecting text doesn't toggle the card; the chevron stays for the keyboard. On phones, story titles are smaller so a card shows more than its headline.

## Integrations (this app)

| Integration | Role |
|-------------|------|
| **E-readers** | OPDS catalogs; CrossPoint File Transfer or KOReader SSH/SFTP; optional X3 Sync API |
| **AI** (optional) | Summaries, translation, importance scoring: off by default, models from Dashboard → Settings → AI |
| **Translation** | Feed text into a target language |
| **ntfy** | Phone alerts (capability-gated) |
| **TRMNL** | Overview/status block via Display |

## Household accounts

On StonePi, people are created on **Dashboard → Users** with a NewsCast grant. Each person gets their own feeds, paper, Send files, and `/opds/u/<username>` catalog.

- Catalog approvals and capability flags still apply inside NewsCast Settings where exposed.
- On Status, use **your** catalog URL (`/opds/u/<username>`), not admin `/opds`, for that person’s reader.

## E-reader

The reader talks to **one NewsCast at a time**. Set an **Instance name** so the briefing title shows which copy you pulled.

On Settings → Reader, pick **Xteink** or **Kobo**. Both use OPDS for today’s frozen EPUB and Send-tab files. Under StonePi, catalog URLs are typically `http://stonepi.local/news/opds` or `…/opds/u/<username>` (path may include the `/news` prefix depending on reverse-proxy rewrite — copy the URL from Status).

### Xteink (CrossPoint or CrossInk)

Add the OPDS server in CrossPoint or CrossInk. Leave username/password blank unless catalog login is on (Basic can crash CrossPoint). Push uses HTTP File Transfer to the reader host (default `crosspoint.local`; CrossInk keeps that name). File Transfer must be on for **Push now**.

The paper uses one layout that reads the same on both firmwares:
- **Selectors:** simple ones only (`tag`, `.class`, `tag.class`).
- **Page breaks:** only at new chapter files (cover, section page, source).
- **Hierarchy:** bold, italic and spacing, since neither firmware applies font size, colour or borders.

**Reader firmware** (Auto-detect / CrossPoint / CrossInk) only adds optional CrossInk extras. **Keep papers on reader** prunes older NewsCast papers from your folder on each push, and drops queued papers older than that limit that never got there (Send files stay queued). Re-sending an unchanged paper is skipped; a changed one replaces NewsCast's own copy.

### Kobo (KOReader)

Add the OPDS catalog in KOReader. Push uses KOReader’s **SSH server** (default port 2222) and SFTP into `/mnt/onboard/News` (or your chosen folder).

### Reader: Status, Library, and Send

The **Reader** section has one job per tab:

| Tab | Purpose | Actions |
|-----|---------|---------|
| **Status** | Is everything working? (read-only) | Stories stored breakdown, delivery, health, catalog URL + QR code, downloads |
| **Library** | Your own files in the reader's OPDS Library | **Add to Library** (optionally **Also send to reader**); per file **Send to reader** (shows *Waiting to send* once queued) or delete |
| **Send** | Get things onto the reader | **Check reader**, **Push now** (sends everything queued); **Today's paper**: **Generate** and **Send to reader** (the paper alone); the **Queue**, with cancel per item |

Queued items are `crosspoint` sync tasks. Files show as **File · {name}** and never as "Today's paper". Nothing uploads until the reader is online, via **Push now** or push-when-online.

OPDS catalogs already list Daily Briefings and Library. Queue state does not affect OPDS visibility.

### Front page (`/paper`)

| Source | Stories shown |
|------|----------------|
| **Live** | Everything ingested for the day within retention, ranked by importance; keyword filters apply, the Briefing limit, importance floor and category mix don't |
| **Briefing** | The Briefing's list for that day, minus long-reads |
| **Paper** | The issue frozen at publish (`briefings/<user>/news-<date>.json`, written with the EPUB), so back issues survive story expiry |

Placement: lead (on Paper the same story as the X3 cover), rail of importance 4+, a band of the next three 3–4s, then one section per category with importance 1–2 under In brief. Side boxes (Weather, What's on, Sport, Reminders, Price alerts) call the other apps' signed `POST /api/internal/agent` on loopback as the signed-in person, 1.5 s budget, 60 s cache; they need StonePi sign-in. Settings → General → Front page has **NewsCast opens on** (Briefing / Front page) and the boxes. Print sets `@page` A4 or A3 from the page's Print button.

### Briefing days vs frozen paper

| Chip | Stories shown |
|------|----------------|
| **Today** / **Yesterday** | `published_at` on that local calendar day only (favourites and saved long-reads follow the same rule) |
| **All** | Full retention window, including undated items |

Settings → Publication → **Include saved long-reads in today’s paper** (default off) appends active Saved-tab items to the frozen reader EPUB/OPDS edition only — the live Today chip stays publish-date filtered.

### Publications / RSS summarise modes

| Source | Summarise | Briefing text |
|--------|-----------|---------------|
| RSS | On | Title + summary (on device, or AI when it is on) |
| RSS | Off | Title + RSS description/content; full-page extract only when the excerpt is very short |
| Scrape | same flag | Same rules on extracted body |

Sources shows last parse item count, how many were **new**, and a short reason when a refresh adds 0 (duplicates, filters, etc.).

### Xteink Sync (optional)

Patched firmware can poll Sync-style APIs (`/api/v1/device/tasks`, etc.). Prefer Tailscale or a strong catalog token when internet-facing — see SECURITY.md.

## Notifications

Phone alerts go through **StonePi Notify** (Notify → Phone alerts). Non-admins need the **Phone alerts** permission on Dashboard → Users. NewsCast emits on publish and reader push; day-dedupe stays in-app.

## Solo / standalone run (optional)

Without `STONEPI_SESSION_SECRET`, `run-local.bat` runs NewsCast alone (default port **8080** on Windows). Export-pi / solo install scripts remain for a NewsCast-only Pi. Prefer the StonePi installer for the full portal.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
.\run-local.bat
```

## Tests

```powershell
.\.venv\Scripts\python -m pytest -q
```
