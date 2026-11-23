"""One-shot: build apps/carthing/app/static/js/world-town.js from Dashboard world.js."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
src = (ROOT / "apps/dashboard/app/static/js/world.js").read_text(encoding="utf-8")

start = src.find("  var KEYS = [")
if start < 0:
    raise SystemExit("KEYS not found")
core = src[start:]
boot = core.find('  document.addEventListener("visibilitychange"')
if boot < 0:
    raise SystemExit("boot marker missing")
core_body = core[:boot]
idx = core_body.find("  function loadImage(url)")
if idx < 0:
    raise SystemExit("loadImage missing")
helpers = core_body[idx:]
cut = helpers.find("  function layoutMode(")
if cut < 0:
    raise SystemExit("layoutMode missing")
helpers = helpers[:cut]

header = r'''/* Pixel World town compositor for Car Thing (F19). Chromium ~69 / ES2017.
   Shared by Idle saver style "pixelworld" and the full-page widget. */
(function (global) {
  "use strict";

  var FRAME_NAMES = {
    off: 0, on: 1, fault: 2, none: 0, ready: 1, still: 0, ringing: 1, raised: 1,
    idle: 0, busy: 1, live: 1, spin: 1, night: 0, dawn: 1, day: 2, dusk: 3
  };

  function create(opts) {
    opts = opts || {};
    var canvas = opts.canvas;
    if (!canvas) throw new Error("StonePiWorld: canvas required");
    var ctx = canvas.getContext("2d");
    var offEl = opts.offEl || null;
    var summaryEl = opts.summaryEl || null;
    var ASSET_BASE = opts.assetBase || "static/world/";
    var sceneUrl = opts.sceneUrl || "static/js/world-scene.json";
    var statePath = opts.stateUrl || "world/state";
    var pollMs = opts.pollMs || 15000;
    var reducedMotion = !!opts.reducedMotion;
    var enabled = opts.enabled !== false;
    var kiosk = true;
    var scene = null;
    var state = null;
    var sheets = null;
    var hitPlots = [];
    var raf = 0;
    var lastFrame = 0;
    var tickT = 0;
    var visible = true;
    var FRAME_MS = 100;
    var reactStarts = {};
    var bufCanvas = document.createElement("canvas");
    var bufCtx = bufCanvas.getContext("2d");
    var tmpCanvas = document.createElement("canvas");
    var tmpCtx = tmpCanvas.getContext("2d");
    var pollTimer = 0;
    var destroyed = false;

'''

footer = r'''
    function paint() {
      if (destroyed) return;
      var native = (scene && scene.native && scene.native.tall) || [800, 480];
      var nw = native[0];
      var nh = native[1];
      var cssW = (opts.stage && opts.stage.clientWidth) || canvas.clientWidth || 800;
      var cssH = (opts.stage && opts.stage.clientHeight) || canvas.clientHeight || 480;
      var scale = Math.max(1, Math.floor(Math.min(cssW / nw, cssH / nh)));
      var bufW = nw * scale;
      var bufH = nh * scale;
      if (canvas.width !== bufW || canvas.height !== bufH) {
        canvas.width = bufW;
        canvas.height = bufH;
      }
      ctx.imageSmoothingEnabled = false;
      ctx.setTransform(1, 0, 0, 1, 0, 0);
      ctx.clearRect(0, 0, bufW, bufH);
      if (!sheets || !enabled) {
        ctx.fillStyle = "#1a1625";
        ctx.fillRect(0, 0, bufW, bufH);
        ctx.fillStyle = "#C4A574";
        ctx.font = Math.max(14, Math.floor(18 * scale)) + "px sans-serif";
        ctx.textAlign = "center";
        ctx.fillText((state && state.summary) || "Pixel World is off", bufW / 2, bufH / 2);
        return;
      }
      var town = renderTown(nw, nh, "tall", tickT);
      ctx.drawImage(town, 0, 0, nw, nh, 0, 0, bufW, bufH);
    }

    function tick(ts) {
      if (destroyed || !visible) { raf = 0; return; }
      if (!lastFrame || ts - lastFrame >= FRAME_MS) {
        lastFrame = ts;
        if (!reducedMotion && enabled) tickT += 1;
        paint();
      }
      raf = requestAnimationFrame(tick);
    }

    function startLoop() {
      if (!raf && !destroyed) raf = requestAnimationFrame(tick);
    }

    function stopLoop() {
      if (raf) { cancelAnimationFrame(raf); raf = 0; }
    }

    function loadScene() {
      var join = sceneUrl.indexOf("?") >= 0 ? "&" : "?";
      return fetch(sceneUrl + join + "v=" + Date.now())
        .then(function (r) { return r.json(); })
        .then(function (data) { scene = data; });
    }

    function pollState() {
      return fetch(statePath, { credentials: "same-origin" })
        .then(function (r) {
          if (!r.ok) {
            return r.json().catch(function () { return {}; }).then(function (body) {
              throw { status: r.status, body: body };
            });
          }
          return r.json();
        })
        .then(function (data) {
          state = data;
          enabled = data.enabled !== false;
          reducedMotion = !!data.reduced_motion;
          if (summaryEl) summaryEl.textContent = data.summary || "";
          if (offEl) offEl.hidden = enabled;
          canvas.style.opacity = enabled ? "1" : "0.85";
        })
        .catch(function () {
          if (summaryEl) summaryEl.textContent = "Could not load the town";
          if (!state) {
            state = { enabled: false, summary: "Could not load the town", plots: [] };
            enabled = false;
          }
        });
    }

    function loadSheets() {
      var plotIds = [
        "hub", "newscast", "eventtrakr", "pricescout", "pricewatch", "pinboard",
        "sportguide", "fileserve", "studio", "library", "ripple", "radio"
      ];
      var shared = new Sheet("shared");
      var plots = {};
      var pieces = {};
      var jobs = [shared.load()];
      plotIds.forEach(function (id) {
        plots[id] = new Sheet("plot-" + id);
        pieces[id] = new Sheet("pieces-" + id);
        jobs.push(plots[id].load());
        jobs.push(pieces[id].load());
      });
      return Promise.all(jobs).then(function () {
        sheets = { shared: shared, plots: plots, pieces: pieces };
      });
    }

    var ready = loadScene()
      .then(loadSheets)
      .then(pollState)
      .then(function () {
        if (destroyed) return;
        paint();
        startLoop();
        pollTimer = setInterval(function () {
          if (!destroyed && visible) pollState().then(paint);
        }, pollMs);
      })
      .catch(function (err) {
        console.error("Pixel World load failed", err);
        return pollState().then(function () {
          if (!destroyed) { paint(); startLoop(); }
        });
      });

    return {
      ready: ready,
      start: function () { visible = true; startLoop(); },
      stop: function () { visible = false; stopLoop(); },
      destroy: function () {
        destroyed = true;
        visible = false;
        stopLoop();
        if (pollTimer) { clearInterval(pollTimer); pollTimer = 0; }
      },
      paint: paint
    };
  }

  global.StonePiWorld = { create: create };
})(typeof window !== "undefined" ? window : this);
'''

# Drop unused KEYS preamble that sat before loadImage — KEYS is still needed inside create
keys_block = core_body[:idx]
# keys_block is "  var KEYS = [...];\n  // Fallback...\n  var FRAME_NAMES = {...};\n  var scene..."
# We already define FRAME_NAMES in header; keep only KEYS from keys_block
keys_only = keys_block.split("  // Fallback")[0]
if "var KEYS" not in keys_only:
    raise SystemExit("KEYS block truncated")

out = header + keys_only + helpers + footer
dest = ROOT / "apps/carthing/app/static/js/world-town.js"
dest.write_text(out, encoding="utf-8", newline="\n")
print(f"wrote {dest} ({len(out)} chars, {out.count(chr(10)) + 1} lines)")
