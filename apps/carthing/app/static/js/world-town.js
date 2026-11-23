/* Pixel World town compositor for Car Thing (F19). Chromium ~69 / ES2017.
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
    var autoLoop = opts.autoLoop !== false;
    var showStrip = opts.showStrip !== false; // Idle hides it so the saver clock stays clear
    var insetTop = Math.max(0, opts.insetTop | 0); // room under an HTML title on Idle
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

  var KEYS = [
    [255, 0, 255],
    [192, 0, 192],
    [128, 0, 128],
  ]; // light / mid / dark magenta keys
  function loadImage(url) {
    return new Promise(function (resolve, reject) {
      var img = new Image();
      img.onload = function () {
        resolve(img);
      };
      img.onerror = function () {
        reject(new Error("img " + url));
      };
      img.src = url;
    });
  }

  function hexToRgb(hex) {
    var h = String(hex || "").replace("#", "");
    if (h.length === 3) h = h[0] + h[0] + h[1] + h[1] + h[2] + h[2];
    return [parseInt(h.slice(0, 2), 16) || 0, parseInt(h.slice(2, 4), 16) || 0, parseInt(h.slice(4, 6), 16) || 0];
  }

  function accentsFor(app) {
    var map = (scene && scene.accents) || {};
    var key = app === "hub" ? "hub" : app;
    var a = map[key] || map.library || ["#34506A", "#557A98", "#94B4CC"];
    return [hexToRgb(a[0]), hexToRgb(a[1]), hexToRgb(a[2])];
  }

  /* ---- Sheet (PNG + Aseprite JSON Array) ----
     Car Thing Chromium ~69 has little RAM: keep one atlas image + rects (no per-cel
     canvases). Recolour results are cached. Desktop Dashboard still unpacks cels. */
  var recolourCache = {};

  function Sheet(base) {
    this.base = base;
    this.meta = null;
    this.img = null;
    this.rects = {}; // "layer|frame" -> {x,y,w,h} in atlas pixels
    this.tags = {};
    this.slices = {};
    this.sourceW = 0;
    this.sourceH = 0;
  }

  Sheet.prototype.load = function () {
    var self = this;
    return Promise.all([
      fetch(ASSET_BASE + self.base + ".json").then(function (r) {
        return r.json();
      }),
      loadImage(ASSET_BASE + self.base + ".png"),
    ]).then(function (pair) {
      self.meta = pair[0];
      self.img = pair[1];
      var frames = self.meta.frames || [];
      if (frames[0] && frames[0].sourceSize) {
        self.sourceW = frames[0].sourceSize.w;
        self.sourceH = frames[0].sourceSize.h;
      }
      (self.meta.meta.frameTags || []).forEach(function (t) {
        self.tags[t.name] = [t.from, t.to];
      });
      (self.meta.meta.slices || []).forEach(function (s) {
        var b = s.keys && s.keys[0] && s.keys[0].bounds;
        if (b) self.slices[s.name] = b;
      });
      frames.forEach(function (f) {
        var parts = String(f.filename).split("|");
        var layer = parts[1];
        var fr = parseInt(parts[2], 10);
        var r = f.frame;
        self.rects[layer + "|" + fr] = { x: r.x, y: r.y, w: r.w, h: r.h };
      });
    });
  };

  // Lightweight atlas crop (not a Canvas) — paste/recolour draw from the PNG.
  Sheet.prototype.get = function (layer, frame) {
    var r = this.rects[layer + "|" + frame];
    if (!r || !this.img) return null;
    return {
      img: this.img,
      sx: r.x,
      sy: r.y,
      sw: r.w,
      sh: r.h,
      width: r.w,
      height: r.h,
      key: this.base + "|" + layer + "|" + frame,
    };
  };

  Sheet.prototype.sprite = function (tag, i) {
    var range = this.tags[tag];
    var sl = this.slices[tag];
    if (!range || !sl || !this.img) return null;
    var n = range[1] - range[0] + 1;
    var fr = range[0] + (((i % n) + n) % n);
    var c = this.rects["sprites|" + fr] || this.rects["pieces|" + fr] || null;
    if (!c) return null;
    return {
      img: this.img,
      sx: c.x + sl.x,
      sy: c.y + sl.y,
      sw: sl.w,
      sh: sl.h,
      width: sl.w,
      height: sl.h,
      key: this.base + "|" + tag + "|" + fr,
    };
  };

  function blitSrc(ctx, src, dx, dy) {
    if (src.img) {
      ctx.drawImage(src.img, src.sx, src.sy, src.sw, src.sh, dx, dy, src.sw, src.sh);
    } else {
      ctx.drawImage(src, dx, dy);
    }
  }

  function recolour(src, app) {
    if (!src) return null;
    // town.py maps hub keyed pixels to the library accent ramp
    var appKey = app === "hub" ? "library" : app;
    var cacheKey = (src.key || "") + "|" + appKey;
    if (cacheKey !== "|" + appKey && recolourCache[cacheKey]) return recolourCache[cacheKey];
    var w = src.width || src.sw;
    var h = src.height || src.sh;
    tmpCanvas.width = w;
    tmpCanvas.height = h;
    tmpCtx.clearRect(0, 0, w, h);
    blitSrc(tmpCtx, src, 0, 0);
    var id = tmpCtx.getImageData(0, 0, w, h);
    var d = id.data;
    var ramp = accentsFor(appKey);
    var dark = ramp[0];
    var mid = ramp[1];
    var light = ramp[2];
    var targets = [light, mid, dark];
    for (var p = 0; p < d.length; p += 4) {
      if (d[p + 3] === 0) continue;
      for (var k = 0; k < 3; k++) {
        if (d[p] === KEYS[k][0] && d[p + 1] === KEYS[k][1] && d[p + 2] === KEYS[k][2]) {
          d[p] = targets[k][0];
          d[p + 1] = targets[k][1];
          d[p + 2] = targets[k][2];
          break;
        }
      }
    }
    tmpCtx.putImageData(id, 0, 0);
    var out = document.createElement("canvas");
    out.width = w;
    out.height = h;
    out.getContext("2d").drawImage(tmpCanvas, 0, 0);
    if (cacheKey !== "|" + appKey) recolourCache[cacheKey] = out;
    return out;
  }

  function paste(dst, src, x, y) {
    if (!src) return;
    blitSrc(dst, src, Math.round(x), Math.round(y));
  }

  function plotById(id) {
    if (!state || !state.plots) return null;
    for (var i = 0; i < state.plots.length; i++) {
      if (state.plots[i].id === id) return state.plots[i];
    }
    return null;
  }

  function slotFillCount(arr, holds) {
    if (!Array.isArray(arr) || !arr.length || holds <= 0) return 0;
    if (arr.length === 1 && typeof arr[0].count === "number") {
      return Math.min(holds, Math.max(0, arr[0].count | 0));
    }
    return Math.min(holds, arr.length);
  }

  function resolveFrame(item, variants, k) {
    var fallback = variants[k % variants.length];
    if (!item) return fallback;
    if (item.spin && !reducedMotion) {
      return tickT % Math.max(variants.length, 1);
    }
    var f = item.frame;
    if (typeof f === "number" && isFinite(f)) return Math.max(0, f | 0);
    if (typeof f === "string") {
      var key = f.trim().toLowerCase();
      if (Object.prototype.hasOwnProperty.call(FRAME_NAMES, key)) return FRAME_NAMES[key];
      if (/^\d+$/.test(key)) return parseInt(key, 10);
    }
    return fallback;
  }

  function node(Tx, Ty, i, j) {
    return { x: Tx + 64 * (i - j), y: Ty + 32 * (i + j) };
  }

  function layoutEntries() {
    var layout = (scene && scene.layout) || {};
    var out = [];
    Object.keys(layout).forEach(function (key) {
      var parts = key.split(",");
      out.push({ i: parseInt(parts[0], 10), j: parseInt(parts[1], 10), app: layout[key] });
    });
    return out;
  }

  function fillPlot(dst, app, x, y, plot) {
    var s = sheets.plots[app];
    var pc = sheets.pieces[app];
    var fillRules = (scene.fill && scene.fill[app]) || {};
    if (!s || !pc) return;
    Object.keys(fillRules).forEach(function (slot) {
      var rule = fillRules[slot];
      var sl = s.slices[slot];
      if (!sl || !rule) return;
      var items = (plot && plot.slots && plot.slots[slot]) || [];
      var holds = rule.holds | 0;
      var n = slotFillCount(items, holds);
      var variants = rule.variants || [0];
      for (var k = 0; k < n; k++) {
        var frame = resolveFrame(items[k], variants, k);
        var im = pc.sprite(rule.piece, frame);
        if (!im) continue;
        // town.py: hub keyed art uses the library accent ramp
        im = recolour(im, app === "hub" ? "library" : app);
        var h = im.height;
        var w = im.width;
        var px = sl.x;
        var py = sl.y;
        var surf = rule.surf;
        if (surf === "U") {
          px = sl.x + k * (w + 1);
          py = sl.y;
        } else if (surf === "Ucol") {
          px = sl.x;
          py = sl.y + k * (h + 1);
        } else if (surf === "F") {
          px = sl.x + k * Math.floor(w / 2);
          py = sl.y;
        } else if (surf === "L") {
          px = sl.x + k * w;
          py = sl.y + k * Math.floor(w / 2);
        } else if (surf === "Lcol") {
          px = sl.x;
          py = sl.y + k * (h - Math.floor(w / 2) + 3);
        } else if (surf === "L2") {
          px = sl.x + (k % 2) * (w + 4);
          py = sl.y + (k % 2) * (Math.floor(w / 2) + 2) + Math.floor(k / 2) * (h - Math.floor(w / 2) + 3);
        } else if (surf === "R") {
          px = sl.x + sl.w - (k + 1) * w;
          py = sl.y + k * Math.floor(w / 2);
        } else if (surf === "R2") {
          var c = k % 3;
          var r = Math.floor(k / 3);
          px = sl.x + sl.w - (c + 1) * w;
          py = sl.y + c * Math.floor(w / 2) + r * (h - Math.floor(w / 2) + 2);
        }
        paste(dst, im, x + px, y + py);
      }
    });
  }

  function animTagsFor(plotSheet) {
    var ambient = [];
    var react = [];
    Object.keys(plotSheet.tags).forEach(function (t) {
      if (t.indexOf("ambient") === 0) ambient.push(t);
      else if (t.indexOf("react") === 0) react.push(t);
    });
    return { ambient: ambient, react: react };
  }

  function drawPlotBuilding(dst, app, x, y, t, plot) {
    var s = sheets.plots[app];
    if (!s) return;
    paste(dst, s.get("base", 0), x, y);
    if (plot && !plot.empty_lot) fillPlot(dst, app, x, y, plot);

    var tags = animTagsFor(s);
    tags.ambient.forEach(function (tag) {
      if (reducedMotion) {
        paste(dst, s.get(tag, s.tags[tag][0]), x, y);
        return;
      }
      var a = s.tags[tag][0];
      var b = s.tags[tag][1];
      var n = b - a + 1;
      paste(dst, s.get(tag, a + (t % n)), x, y);
    });

    // One-shot reaction when events fire.
    if (plot && plot.events && plot.events.length && tags.react.length && !reducedMotion) {
      var rs = reactStarts[app];
      if (!rs || rs.eventId !== (plot.events[0].id || plot.events[0].at)) {
        reactStarts[app] = {
          eventId: plot.events[0].id || plot.events[0].at || String(t),
          tag: tags.react[0],
          start: t,
        };
        rs = reactStarts[app];
      }
      if (rs) {
        var range = s.tags[rs.tag];
        if (range) {
          var tt = t - rs.start;
          var n2 = range[1] - range[0] + 1;
          if (tt >= 0 && tt < n2) paste(dst, s.get(rs.tag, range[0] + tt), x, y);
        }
      }
    }

    var beaconSl = s.slices.beacon;
    if (beaconSl) {
      var st = (plot && plot.state) || "idle";
      var btag = ((scene.beaconTag && scene.beaconTag[st]) || "beacon-idle");
      var div = (scene.beaconDiv && scene.beaconDiv[st]) || 10;
      var bim = sheets.shared.sprite(btag, reducedMotion ? 0 : Math.floor(t / div));
      bim = recolour(bim, app === "hub" ? "library" : app);
      paste(dst, bim, x + beaconSl.x, y + beaconSl.y);
    }
  }

  function renderTown(W, H, mode, t) {
    hitPlots = [];
    bufCanvas.width = W;
    bufCanvas.height = H;
    var dst = bufCtx;
    var bg = (scene && scene.bg) || [16, 14, 30];
    dst.fillStyle = "rgb(" + bg[0] + "," + bg[1] + "," + bg[2] + ")";
    dst.fillRect(0, 0, W, H);

    var origin = (scene.origin && scene.origin[mode === "tall" ? "tall" : "wide"]) || [320, 84];
    var Tx = origin[0];
    // Nudge the town down when Idle shows the title (strip is off, so the bottom has room).
    var Ty = origin[1] + insetTop;
    var sh = sheets.shared;
    var entries = layoutEntries();
    var hubCell = (scene && scene.hubCell) || [1, 1];
    var hx = node(Tx, Ty, hubCell[0], hubCell[1]);

    // Stars
    if (!reducedMotion) {
      ((scene && scene.stars) || []).forEach(function (xy, k) {
        var star = sh.sprite("stars", Math.floor(t / 7 + k) % 2);
        paste(dst, star, (xy[0] * W) / 640, xy[1]);
      });
    }

    // Ground under every plot (and fillers)
    entries.forEach(function (e) {
      var p = node(Tx, Ty, e.i, e.j);
      var g = null;
      if (e.app.indexOf("filler") === 0) {
        var fr = sh.tags[e.app] ? sh.tags[e.app][0] : 0;
        g = sh.get("ground", fr);
      } else if (sheets.plots[e.app]) {
        g = sheets.plots[e.app].get("ground", 0);
      }
      paste(dst, g, p.x - 64, p.y - 64);
    });
    paste(dst, sheets.plots.hub.get("ground", 0), hx.x - 128, hx.y - 96);

    // Seam roads
    var k, i;
    for (k = 1; k <= 3; k++) {
      for (i = 0; i < 4; i++) {
        if (k === 2 && (i === 1 || i === 2)) continue;
        var ra = node(Tx, Ty, i, k);
        paste(dst, sh.sprite("road-a"), ra.x, ra.y);
        var rb = node(Tx, Ty, k, i);
        paste(dst, sh.sprite("road-b"), rb.x - 64, rb.y);
      }
    }
    for (i = 1; i <= 3; i++) {
      for (var j = 1; j <= 3; j++) {
        if (i === 2 && j === 2) continue;
        var rn = node(Tx, Ty, i, j);
        paste(dst, sh.sprite("road-node"), rn.x - 8, rn.y - 4);
      }
    }

    // Depth-sorted items: hub, plots, lamps
    var items = [{ z: 3.5, kind: "hub" }];
    entries.forEach(function (e) {
      items.push({ z: e.i + e.j, kind: "plot", i: e.i, j: e.j, app: e.app });
    });
    ((scene && scene.lamps) || []).forEach(function (ij) {
      items.push({ z: ij[0] + ij[1] - 0.6, kind: "lamp", i: ij[0], j: ij[1] });
    });
    items.sort(function (a, b) {
      return a.z - b.z;
    });

    items.forEach(function (it) {
      if (it.kind === "hub") {
        var hubPlot = plotById("hub") || { id: "hub", state: "idle", slots: {}, events: [] };
        drawPlotBuilding(dst, "hub", hx.x - 128, hx.y - 96, t, hubPlot);
        hitPlots.push({
          id: "hub",
          url: hubPlot.url || "/",
          x0: hx.x - 128,
          y0: hx.y - 96,
          x1: hx.x + 128,
          y1: hx.y + 128,
        });
      } else if (it.kind === "plot") {
        var p = node(Tx, Ty, it.i, it.j);
        if (it.app.indexOf("filler") === 0) {
          var ffr = sh.tags[it.app] ? sh.tags[it.app][0] : 0;
          paste(dst, sh.get("sprites", ffr), p.x - 64, p.y - 64);
        } else {
          var plot = plotById(it.app);
          if (plot && plot.empty_lot) {
            var lotFr = sh.tags["filler-lot"] ? sh.tags["filler-lot"][0] : 0;
            paste(dst, sh.get("sprites", lotFr), p.x - 64, p.y - 64);
          } else if (sheets.plots[it.app]) {
            drawPlotBuilding(dst, it.app, p.x - 64, p.y - 64, t, plot || { id: it.app, state: "idle", slots: {}, events: [] });
            hitPlots.push({
              id: it.app,
              url: (plot && plot.url) || "",
              x0: p.x - 64,
              y0: p.y - 64,
              x1: p.x + 64,
              y1: p.y + 64,
            });
          }
        }
      } else if (it.kind === "lamp") {
        if (it.i > 0 && it.i < 4 && it.j > 0 && it.j < 4) {
          var lp = node(Tx, Ty, it.i, it.j);
          var lf = reducedMotion ? 0 : Math.floor(t / 10 + it.i) % 2;
          paste(dst, sh.sprite("street-lamp", lf), lp.x + 6, lp.y - 30);
        }
      }
    });

    // Status strip (skipped on Idle — saver clock sits in that corner)
    if (showStrip) {
      var strip = scene.strip && scene.strip[mode === "tall" ? "tall" : "wide"];
      if (mode === "tall" && strip) {
        var rgb = strip.rgb || [22, 25, 27];
        dst.fillStyle = "rgb(" + rgb[0] + "," + rgb[1] + "," + rgb[2] + ")";
        dst.fillRect(0, strip.y, W, strip.h || 60);
      } else if (mode === "wide") {
        dst.fillStyle = "rgb(22,25,27)";
        dst.fillRect(0, 0, W, 18);
      }
      dst.fillStyle = "#ECEAE6";
      dst.font = "11px monospace";
      var summary = (state && state.summary) || "Pixel World";
      if (mode === "tall" && strip) dst.fillText(summary, 8, strip.y + 22);
      else dst.fillText(summary, 8, 13);
    }

    return bufCanvas;
  }

  function drawCompact(c, W, H) {
    hitPlots = [];
    c.fillStyle = "rgb(16,14,30)";
    c.fillRect(0, 0, W, H);
    var plots = (state && state.plots) || [];
    var rowH = Math.max(22, Math.floor(H / Math.max(plots.length + 1, 8)));
    var y = 8;
    c.fillStyle = "#ECEAE6";
    c.font = "12px monospace";
    c.fillText((state && state.summary) || "", 8, y + 10);
    y += rowH;
    plots.forEach(function (p) {
      if (p.id === "hub" && p.empty_lot) return;
      var accent = p.empty_lot ? "#3A3350" : p.accent || "#4a5568";
      c.fillStyle = accent;
      c.fillRect(8, y, 10, rowH - 6);
      c.fillStyle = "#C4A574";
      c.fillRect(22, y + 2, 6, rowH - 10);
      c.fillStyle = "#ECEAE6";
      c.fillText((p.name || p.id) + (p.empty_lot ? " (empty)" : ""), 34, y + 12);
      hitPlots.push({ id: p.id, url: p.url, x0: 0, y0: y, x1: W, y1: y + rowH });
      y += rowH;
    });
  }


    function sceneBgCss() {
      var bg = (scene && scene.bg) || [16, 14, 30];
      return "rgb(" + bg[0] + "," + bg[1] + "," + bg[2] + ")";
    }

    function paint() {
      if (destroyed) return;
      var native = (scene && scene.native && scene.native.tall) || [800, 480];
      var nw = native[0];
      var nh = native[1];
      var cssW = (opts.stage && opts.stage.clientWidth) || canvas.clientWidth || 800;
      var cssH = (opts.stage && opts.stage.clientHeight) || canvas.clientHeight || 480;
      var bgCss = sceneBgCss();
      // Idle saver is already 800x480: full-bleed 1:1 (no letterbox block).
      // Shorter widget stages letterbox using the same scene bg so margins match.
      var fullBleed = cssW >= nw && cssH >= nh;
      var bufW;
      var bufH;
      var drawW;
      var drawH;
      var ox;
      var oy;
      if (fullBleed) {
        bufW = nw;
        bufH = nh;
        drawW = nw;
        drawH = nh;
        ox = 0;
        oy = 0;
      } else {
        var fit = Math.min(cssW / nw, cssH / nh);
        bufW = Math.max(1, Math.round(cssW));
        bufH = Math.max(1, Math.round(cssH));
        drawW = Math.max(1, Math.floor(nw * fit));
        drawH = Math.max(1, Math.floor(nh * fit));
        ox = Math.floor((bufW - drawW) / 2);
        oy = Math.floor((bufH - drawH) / 2);
      }
      if (canvas.width !== bufW || canvas.height !== bufH) {
        canvas.width = bufW;
        canvas.height = bufH;
      }
      ctx.imageSmoothingEnabled = false;
      ctx.setTransform(1, 0, 0, 1, 0, 0);
      ctx.fillStyle = bgCss;
      ctx.fillRect(0, 0, bufW, bufH);
      if (!sheets || !enabled) {
        ctx.fillStyle = "#C4A574";
        ctx.font = "18px sans-serif";
        ctx.textAlign = "center";
        ctx.fillText((state && state.summary) || "Pixel World is off", bufW / 2, bufH / 2);
        return;
      }
      var town = renderTown(nw, nh, "tall", tickT);
      ctx.drawImage(town, 0, 0, nw, nh, ox, oy, drawW, drawH);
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
      var queue = [shared];
      plotIds.forEach(function (id) {
        plots[id] = new Sheet("plot-" + id);
        pieces[id] = new Sheet("pieces-" + id);
        queue.push(plots[id]);
        queue.push(pieces[id]);
      });
      // Load a few at a time — parallel decode of every atlas OOMs Chromium ~69.
      var i = 0;
      var CONCUR = 3;
      function nextBatch() {
        if (i >= queue.length) {
          sheets = { shared: shared, plots: plots, pieces: pieces };
          return Promise.resolve();
        }
        var batch = [];
        for (var n = 0; n < CONCUR && i < queue.length; n++, i++) {
          batch.push(queue[i].load());
        }
        return Promise.all(batch).then(nextBatch);
      }
      return nextBatch();
    }

    var ready = loadScene()
      .then(loadSheets)
      .then(pollState)
      .then(function () {
        if (destroyed) return;
        paint();
        if (autoLoop) startLoop();
        pollTimer = setInterval(function () {
          if (!destroyed && visible) pollState().then(paint);
        }, pollMs);
      })
      .catch(function (err) {
        console.error("Pixel World load failed", err);
        return pollState().then(function () {
          if (!destroyed) {
            paint();
            if (autoLoop) startLoop();
          }
        });
      });

    return {
      ready: ready,
      start: function () { visible = true; if (autoLoop) startLoop(); },
      stop: function () { visible = false; stopLoop(); },
      tickFrame: function () {
        // Panel anim runs at 15-30 fps; keep town paints near FRAME_MS (~10 fps).
        if (destroyed || !visible) return;
        var now = Date.now();
        if (lastFrame && now - lastFrame < FRAME_MS) return;
        lastFrame = now;
        if (!reducedMotion && enabled) tickT += 1;
        paint();
      },
      destroy: function () {
        destroyed = true;
        visible = false;
        stopLoop();
        if (pollTimer) { clearInterval(pollTimer); pollTimer = 0; }
        for (var k in recolourCache) {
          if (Object.prototype.hasOwnProperty.call(recolourCache, k)) delete recolourCache[k];
        }
        sheets = null;
      },
      paint: paint
    };
  }

  global.StonePiWorld = { create: create };
})(typeof window !== "undefined" ? window : this);
