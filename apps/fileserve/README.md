# FileServe

**Part of [StonePi](../../README.md)** — host and share pages and files on your home network.

| Mode | URL |
|------|-----|
| On the Pi | http://stonepi.local/files/ |
| Windows `run-dev.bat` | http://127.0.0.1:8002/ |

Shared StonePi sign-in. On the Pi, **Users**, **Updates**, and **Backup** live under Dashboard Settings. Hosted page URLs stay public unless you require a password on that page.

## Why it’s in StonePi

Household “put it on a URL” without cloud hosting — HTML, PDF, Word, or multi-file zip sites (games, tools, guides). **Studio** publishes here with the same keep-until and password options as Hosted Pages.

## Platform notes

- Paths are under the FileServe prefix: admin pages at `/files/<slug>`, household users at `/files/u/<username>/<slug>` (exact prefix depends on nginx; Status/QR copy the live URL).
- **Studio** posts zips to `POST /api/studio/publish` (same session + CSRF).
- Under StonePi, bind is loopback; nginx serves `/files/` without the platform CSP (hosted pages keep FileServe's own sandbox CSP). Per-app HTTPS is for **solo** runs only.
- `stonepi-fileserve.service` runs in a systemd sandbox; `NoNewPrivileges` stays off only so the upload-size helper can run over sudo.

## What it does

- Hosts one HTML, PDF, Word, or zip site per public path
- Zip uploads unpack as one **Site** card (`index.html` required); remove deletes the whole folder
- Optional **username + password** per page (off by default). In a browser it asks on a StonePi-styled **Open** page (`/page-login`) and remembers the page for the session; games and other non-browser clients still get HTTP Basic
- **Share a page with the household:** owners and admins pick other FileServe people on a Pages card. They find it in **Shared with me** on their Pages tab (open only: no edit, replace or delete) and skip its password while signed in
- Optional **Keep until** (1 week, 1 month, 3 months, 6 months, or custom date; default = until you delete)
- Disable a page to hide the URL without deleting files
- Replace the file later without changing the path
- Label, description, and path on Add / Edit; path defaults from the label
- Public `/browse` listing of enabled, non-expired titles
- From the iPhone home-screen app, Pages → **Open** and the Browse list open the page in a viewer (`/hosted/view`): the page in a frame under a thin bar with **Back** and its title. The bar slides away after 3 s; the small tab at the top brings it back. The framed page keeps its sandbox and password prompt. In a normal browser, links open the page directly.
- Shared StonePi design system (light, dark or system theme)

## Web UI

| Tab | What it is for |
| --- | --- |
| **Pages** | Labels, paths, QR, search/sort, Enable/Disable, Open, Edit, download/print, Remove. The floating **+** opens Add: upload `.html` / `.pdf` / `.docx` / `.zip`, or **Add from URL** (pack into a Site zip) |
| **Settings** | Password; **Network**: largest upload (10–512 MB, default 100) and **Allow access outside the private LAN** (on by default; off refuses FileServe and hosted pages to anyone not on the home network, Tailscale and Tailscale Serve included, so don't switch it off while you're away); Users/Backup/Update when solo (theme is in the avatar menu). A Network save is all or nothing |

The header carries the shared StonePi tools: notifications bell, app switcher (replaces the old Home tab) and the avatar menu (appearance, account, Log out).

## Paths

| Path | Who it belongs to |
| --- | --- |
| `/slug` (under `/files` on StonePi) | Admin / household-root pages |
| `/u/<username>/slug` | That user’s pages |
| `/browse` | Public list of live titles |
| `/hosted/view?p=<path>` | Viewer used by the iPhone home-screen app (page in a frame with Back) |

## Zip sites

- `index.html` at the zip root, or inside one top-level folder (unwrapped).
- One Hosted Pages card per Site — not one card per file.
- Relative asset paths only; opening `/slug` redirects to `/slug/`.
- Upload limits and unsafe-path rejection apply (see app Settings / errors). Request body limit
  defaults to 100 MB and is configurable in Settings → Network (10–512 MB); Site zip unpack uses
  the same cap (hard ceiling 512 MB). On the Pi the nginx side lives in
  `/etc/nginx/snippets/stonepi-fileserve-body.conf`, written only by
  `stonepi-fileserve-upload-helper apply <MB>` (FileServe's one sudo rule), so updates keep it.
- Hosted responses (including page Basic-auth 401s) keep the opaque CSP sandbox and send CORS: `Access-Control-Allow-Origin` is `null` when `Origin` is `null`, otherwise `*`, plus `Cross-Origin-Resource-Policy: cross-origin`, so games can fetch sibling WAD/WASM/data files without gaining StonePi cookies.
- Sample HTML games: `games/` + `games/README.md`; pack with `python games/pack.py <name>`.

## Studio publish

Studio builds phone-first SPA / Guide / Game projects and publishes a zip with:

- Label, description, path
- Keep until (including custom date)
- Require a password (username + password)

Republish updates the same FileServe page id when linked.

## Household accounts

On StonePi, create people on **Dashboard → Users** with a FileServe grant. Each person gets storage under their user tree; admins can filter by owner on Pages.

## Solo / standalone run (optional)

Without platform session secret, `run-local.bat` serves FileServe alone (default port **8081**). Solo Pi export/install remains available; prefer StonePi for the full portal.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
.\run-local.bat
```
