# Bundled fonts

StonePi ships these fonts as files so pages never call a font CDN. All three families are
licensed under the **SIL Open Font License 1.1**. That allows using, bundling and redistributing
them with software, including commercial software, as long as the licence and copyright notice
travel with the font files and the fonts are not sold on their own.

| Family | Files | Copyright | Licence file | Source |
|---|---|---|---|---|
| IBM Plex Sans, IBM Plex Mono | `ibm-plex-*.woff2` (this folder) | © 2017 IBM Corp., Reserved Font Name "Plex" | [`OFL-IBM-Plex.txt`](OFL-IBM-Plex.txt) | https://github.com/IBM/plex |
| Sora | `sora-*.woff2` (this folder) | © 2019 The Sora Project Authors | [`OFL-Sora.txt`](OFL-Sora.txt) | https://github.com/sora-xor/sora-font |
| Pixelify Sans | `pixelify-sans-*.woff2` in `apps/dashboard/app/static/fonts/` and `apps/carthing/app/static/world/` | © 2021 The Pixelify Sans Project Authors | `OFL-Pixelify-Sans.txt` beside each copy | https://github.com/eifetx/Pixelify-Sans |

The `.woff2` files are Latin subsets, named the way [Fontsource](https://fontsource.org/)
publishes them. Keep them as published. Do not edit, re-subset or convert them in this repo: under the OFL a modified copy of
IBM Plex could not keep the name "Plex". If a new weight or script is needed, take it from
Fontsource or the upstream release and add the family's licence file next to it.
