# Third-party notices

StonePi's own code is licensed under the [GNU General Public License v3.0](LICENSE). The parts below
come from others and **keep their own terms**; the GPL doesn't apply to them.

| Part | Where | By | Terms |
|---|---|---|---|
| Pocket Tank | `apps/carthing/pocket-tank/` (everything in that folder) | StratoBuilds | [PolyForm Noncommercial 1.0.0](apps/carthing/pocket-tank/LICENSE), [notices](apps/carthing/pocket-tank/NOTICE) |
| Radio skins | `apps/carthing/app/static/skins/` | See the [Car Thing README](apps/carthing/README.md#radio-skins-where-they-come-from) | No licence given: freeware fan art, credited there |
| Car Thing connection method | `apps/carthing/app/connector.py` | Trey, [pything](https://github.com/trwy7/pything) | MIT, below |
| hls.js | `apps/radio/app/static/vendor/hls/` | Dailymotion | [Apache 2.0](apps/radio/app/static/vendor/hls/LICENSE) |
| Leaflet | `apps/eventtrakr/app/static/vendor/leaflet/` | Volodymyr Agafonkin, CloudMade | [BSD 2-Clause](apps/eventtrakr/app/static/vendor/leaflet/LICENSE) |
| Material Symbols | `apps/newscast/app/assets/category_icons/` | Google | [Apache 2.0](apps/newscast/app/assets/category_icons/LICENSE-material-symbols.txt) |
| NLTK language data | `apps/newscast/app/nltk_data/` | The NLTK project | See its [README](apps/newscast/app/nltk_data/tokenizers/punkt_tab/README) and [nltk.org](https://www.nltk.org) |
| Sora, IBM Plex | `packages/stonepi_brand/fonts/` | Their authors | SIL Open Font License: [Sora](packages/stonepi_brand/fonts/OFL-Sora.txt), [IBM Plex](packages/stonepi_brand/fonts/OFL-IBM-Plex.txt) |
| Pixelify Sans | `apps/dashboard/app/static/fonts/`, `apps/carthing/app/static/world/` | Its authors | [SIL Open Font License](apps/dashboard/app/static/fonts/OFL-Pixelify-Sans.txt) |

Pocket Tank is a separate program: the installer builds it from its own folder, and StonePi talks to it
over a local connection. StonePi works without it. **It may not be used commercially** without
StratoBuilds' written permission, whatever the GPL allows for the rest.

News sites' favicons, and product and company names and logos, belong to their owners. Python packages,
Odio, Kiwix and the other tools the installer downloads aren't part of this repository and come under
their own licences.

## pything (MIT)

MIT License

Copyright (c) 2026 Trey

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
