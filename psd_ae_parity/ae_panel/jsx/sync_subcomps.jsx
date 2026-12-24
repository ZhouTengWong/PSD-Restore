/* PSD panel - sync the size / frame rate / time settings of every DESCENDANT
 * sub-composition of the composition the user has selected in the project
 * panel or is showing in the timeline. ES3 only, ASCII only (loaded through
 * evalScript).
 *
 * Contract: psdSyncSubComps(sizeFlag, fpsFlag, timeFlag, sizeMode, margin, hints)
 *   sizeMode "match" (default): every sub-comp gets the reference comp's size.
 *   sizeMode "fit": every sub-comp is cropped to the box that just holds its
 *     own visible content (all layers, over the whole time range, layer
 *     styles / blur effects included) + margin px; the position of every
 *     instance is compensated so the picture one level up does not change.
 *   sizeMode "list": read only, returns OK_LIST|<png path>|... (the PNG files
 *     the panel should measure for hints); margin 0..200 only used by "fit".
 *   hints: "path>w,h,l,t,r,b|..." = opaque pixel box of PNG footage files.
 * Result, one line:
 *   OK|comps=<n>|size=<n>|fps=<n>|time=<n>|skipped=<n>|nofit=<n>|ext=<n>
 *   fit mode appends |crop=<n>|same=<n>|skexpr=<n>|shrink=<percent>
 *   ext = layer instances of the synced sub-comps that sit in a comp OUTSIDE
 *   this sync set (reference comp + its descendants): fps/time changes reach them too.
 *   skipped (fit) = comps left alone: empty, expression driven transform, 3D
 *   layers / camera / light, unknown effect, masked or expression driven
 *   instance layer, edge-reading effect on the instance, collapsed layer. skexpr = the expression part of those.
 *   crop = comps whose frame really got smaller. same = already tight.
 *   ERR_NO_SELECTION|               nothing selected in project/timeline
 *   ERR_NOT_COMP|<name>             the selected item is not a composition
 *   ERR_NO_PROJECT|                 no project object in this AE
 *   ERR_NOTHING_TO_SYNC|            selected comp has no sub-comps at all
 *   ERR_NO_FLAG|                    no checkbox was ticked
 *   ERR_BAD_ARG|<what>              sizeMode or margin is not usable
 *   ERR|<message>                   AE refused a write
 *
 * "time" means duration AND start time both follow the reference comp.
 * It only changes comp properties: no open / new / save / close / render.
 * All writes sit in ONE undo group; beginUndoGroup and endUndoGroup are
 * always paired, including on every early return (single try/finally).
 */

/* ---- fit: pure helpers (global so they can be unit tested) ---------------
 * Affine matrix = [a, b, c, d, e, f]:  x' = a*x + c*y + e,  y' = b*x + d*y + f */
function psdFitMul(m, n) {
  return [m[0] * n[0] + m[2] * n[1], m[1] * n[0] + m[3] * n[1],
          m[0] * n[2] + m[2] * n[3], m[1] * n[2] + m[3] * n[3],
          m[0] * n[4] + m[2] * n[5] + m[4], m[1] * n[4] + m[3] * n[5] + m[5]];
}
/* layer -> parent space: T(pos) * R(rot) * S(scale%) * T(-anchor). MEASURED in AE
   (toComp): a child's matrix is multiplied onto its parent's FULL matrix. */
function psdFitLocal(anchor, pos, scale, rotDeg) {
  var r = rotDeg * Math.PI / 180, c = Math.cos(r), s = Math.sin(r);
  var sx = scale[0] / 100, sy = scale[1] / 100;
  var a = c * sx, b = s * sx, cc = -s * sy, d = c * sy;
  return [a, b, cc, d, pos[0] - (a * anchor[0] + cc * anchor[1]),
          pos[1] - (b * anchor[0] + d * anchor[1])];
}
/* box [x0, y0, x1, y1] of the rectangle (l, t, w, h) after matrix m */
function psdFitAabb(m, l, t, w, h) {
  var xs = [l, l + w, l, l + w], ys = [t, t, t + h, t + h], k, x, y;
  var x0 = 1e30, y0 = 1e30, x1 = -1e30, y1 = -1e30;
  for (k = 0; k < 4; k++) {
    x = m[0] * xs[k] + m[2] * ys[k] + m[4];
    y = m[1] * xs[k] + m[3] * ys[k] + m[5];
    if (x < x0) { x0 = x; }
    if (x > x1) { x1 = x; }
    if (y < y0) { y0 = y; }
    if (y > y1) { y1 = y; }
  }
  return [x0, y0, x1, y1];
}
/* extra px the resampling filter needs around a layer: none for a whole-pixel move */
function psdFitPad(m) {
  var e = 1e-6;
  if (Math.abs(m[0] - 1) < e && Math.abs(m[3] - 1) < e && Math.abs(m[1]) < e &&
      Math.abs(m[2]) < e && Math.abs(m[4] - Math.round(m[4])) < e &&
      Math.abs(m[5] - Math.round(m[5])) < e) { return 0; }
  return 2;
}
/* Resampling pad that also grows with an upscale: a hard edge scaled up by s is smeared
   over about s/2 px (MEASURED: solid 60x60 at 800% -> alpha > 0 up to 4 px beyond the
   geometric edge; pad 2 cut 3884 px). Pad = old pad + ceil(stretch) when stretch > 1. */
function psdFitResamplePad(m) {
  var p = psdFitPad(m), sx = Math.sqrt(m[0] * m[0] + m[1] * m[1]), sy = Math.sqrt(m[2] * m[2] + m[3] * m[3]);
  var st = sx > sy ? sx : sy;
  if (st > 1.0001) { p += Math.ceil(st); }
  return p;
}
/* biggest stretch the matrix applies (layer styles may scale with the layer) */
function psdFitStretch(m) {
  var sx = Math.sqrt(m[0] * m[0] + m[1] * m[1]), sy = Math.sqrt(m[2] * m[2] + m[3] * m[3]);
  return sx > sy ? sx : sy;
}
/* How far (px, every direction) one layer style paints beyond the layer's own
   alpha. MEASURED in AE 2027 (output/rebuild/w7, 400x400 comp, 40x40 white block,
   alpha > 0 counted): dropShadow blur 20 -> 19, blur 100 -> 90, distance 30 + blur 10
   -> 39 toward the shadow; outerGlow blur 60 precise -> 60; stroke outside size 10 -> 11,
   centre -> 5, inside -> 0; outer bevel blur 10 -> 10, soften 10 -> 19; emboss/pillow
   -> 5; inner shadow / inner glow / satin / overlays -> 0. Returns -1 when the style
   kind is unknown or a value is missing (caller must then not crop). */
function psdFitStyleExtent(kind, v) {
  function num(x) { return (typeof x === "number" && x === x) ? x : NaN; }
  var size, dist, st, soft, e;
  if (kind === "innerShadow" || kind === "innerGlow" || kind === "chromeFX" ||
      kind === "solidFill" || kind === "gradientFill" || kind === "patternOverlay") { return 0; }
  if (kind === "dropShadow") {
    dist = num(v.distance); size = num(v.blur);
    if (dist !== dist || size !== size) { return -1; }
    return Math.ceil(Math.abs(dist) + size) + 2;
  }
  if (kind === "outerGlow") {
    size = num(v.blur);
    if (size !== size) { return -1; }
    return Math.ceil(size) + 2;
  }
  if (kind === "frameFX") {
    size = num(v.size); st = num(v.style);
    if (size !== size || st !== st) { return -1; }
    if (st === 2) { return 0; }
    if (st === 3) { return Math.ceil(size / 2) + 2; }
    return Math.ceil(size) + 2;
  }
  if (kind === "bevelEmboss") {
    size = num(v.blur); st = num(v.bevelStyle); soft = num(v.softness);
    if (size !== size || st !== st) { return -1; }
    if (soft !== soft) { soft = 0; }
    if (st === 2) { return 0; }
    e = Math.ceil(size + soft) + 2;
    return e;
  }
  return -1;
}
/* Same for an effect (v[i] = the effect's i-th parameter, number). MEASURED:
   Gaussian Blur blurriness 5/20/50/100 -> 3/14/35/73 px (rule: blurriness + 2); Drop Shadow effect
   distance 20 + softness 30 -> 35 toward the shadow, softness 60 -> 29.
   Colour-only effects add nothing. Unknown effect -> -1 (caller must not crop). */
function psdFitEffectExtent(matchName, v) {
  var k, safe = ["ADBE HUE SATURATION", "ADBE Brightness & Contrast 2", "ADBE Fill",
                 "ADBE Tint", "ADBE Tritone", "ADBE Color Balance (HLS)"];
  for (k = 0; k < safe.length; k++) { if (safe[k] === matchName) { return 0; } }
  /* Channel-aware (MEASURED, verify_w7): Invert with channel 16 = Alpha turned a 128x88 blob
     layer into a full-frame opaque layer. Levels / Curves menus end with Alpha too (5), so only
     the colour channels count as safe. Simple Choker with a negative value SPREADS the alpha
     (7000+ px painted outside the opaque box), so it is not in the safe list at all. */
  if (matchName === "ADBE Invert") {
    return (typeof v[1] === "number" && v[1] >= 1 && v[1] <= 15) ? 0 : -1;
  }
  if (matchName === "ADBE Easy Levels2" || matchName === "ADBE CurvesCustom") {
    return (typeof v[1] === "number" && v[1] >= 1 && v[1] <= 4) ? 0 : -1;
  }
  if (matchName === "ADBE Gaussian Blur 2") {
    if (typeof v[1] !== "number" || v[1] !== v[1]) { return -1; }
    return Math.ceil(Math.abs(v[1])) + 2;
  }
  if (matchName === "ADBE Drop Shadow") {
    if (typeof v[4] !== "number" || v[4] !== v[4] || typeof v[5] !== "number" || v[5] !== v[5]) { return -1; }
    return Math.ceil(Math.abs(v[4]) + Math.abs(v[5]) * 0.6) + 2;
  }
  return -1;
}
/* union box [x0,y0,x1,y1] (or null) + margin, clipped to the old frame, whole
   pixels (left/top down, right/bottom up, 1e-4 tolerance against float noise),
   at least 4x4 (AE minimum). Returns [l, t, r, b] or null. */
function psdFitFinalRect(box, margin, W, H) {
  var l, t, r, b, eps = 1e-4;
  if (!box) { return null; }
  l = Math.max(0, Math.floor(box[0] - margin + eps));
  t = Math.max(0, Math.floor(box[1] - margin + eps));
  r = Math.min(W, Math.ceil(box[2] + margin - eps));
  b = Math.min(H, Math.ceil(box[3] + margin - eps));
  if (r <= l || b <= t) { return null; }
  if (r - l < 4) { if (l + 4 <= W) { r = l + 4; } else { l = Math.max(0, W - 4); r = W; } }
  if (b - t < 4) { if (t + 4 <= H) { b = t + 4; } else { t = Math.max(0, H - 4); b = H; } }
  return [l, t, r, b];
}
function psdFitErr(e) {
  try { return String(e.message).replace(/[\r\n|]/g, " ") || "error"; } catch (e1) { return "error"; }
}

/* Native builds pass an explicit root as argument 7. Only these fresh static
   imports can expand past the old frame. Never move the reference comp. */
function psdFitNativeRect(box, pad, W, H, passThrough) {
  if (!box) { return null; }
  var l = Math.floor(box[0]+0.0001), t = Math.floor(box[1]+0.0001);
  var r = Math.ceil(box[2]-0.0001), b = Math.ceil(box[3]-0.0001);
  if (r <= l || b <= t) { return null; }
  if (passThrough) {
    // An unfiltered collapsed 2D group already renders beyond its frame.
    // Fit that paint as well, without exposing hidden pixels on flat layers.
    l-=pad; t-=pad; r+=pad; b+=pad;
  } else {
    if (l >= W || t >= H || r <= 0 || b <= 0) { return null; }
    l = l < 0 ? 0 : l-pad; t = t < 0 ? 0 : t-pad;
    r = r > W ? W : r+pad; b = b > H ? H : b+pad;
  }
  if (r-l < 4) { if (!passThrough) { l = Math.min(l,W-4); } r = l+4; }
  if (b-t < 4) { if (!passThrough) { t = Math.min(t,H-4); } b = t+4; }
  return [l,t,r,b];
}

/* Viewer focus distinguishes an open comp from a project-panel selection. */
function psdActiveFitRequest(padding, hints, expectedCompId, list) {
  try {
    if (typeof app === "undefined" || !app.project) { return "ERR_NO_PROJECT|"; }
    var viewer = app.activeViewer;
    if (!viewer || viewer.type !== ViewerType.VIEWER_COMPOSITION || !viewer.setActive()) {
      return "ERR_NO_ACTIVE_COMP|";
    }
    var comp = app.project.activeItem;
    if (!(comp instanceof CompItem) ||
        (expectedCompId !== undefined && String(expectedCompId) !== String(comp.id))) {
      return "ERR_NO_ACTIVE_COMP|";
    }
    return psdSyncSubComps(true, false, false, list ? "list" : "fit", padding, hints,
                          null, null, comp);
  } catch (e) {
    return "ERR|" + psdFitErr(e);
  }
}

/* OK_LIST|compId|path... ; pass the id back to guard the async PNG scan. */
function psdListActiveFitFootage() {
  return psdActiveFitRequest(0, "", undefined, true);
}

/* OK|width=n|height=n|instances=n, OK_SAME|width=n|height=n, or ERR_*|reason. */
function psdFitActiveComp(padding, hints, expectedCompId) {
  return psdActiveFitRequest(padding, hints, expectedCompId, false);
}

function psdSyncSubComps(sizeFlag, fpsFlag, timeFlag, sizeMode, margin, hints) {
  var nativeRoot = arguments[6], contentBoxes = {}, collapsedBoxes = {};
  var builtTiles = arguments[7] || {}, tileCount = 0;
  var activeTarget = arguments[8], activePlan = null, measuredBoxes = {};
  var wantSize = !!sizeFlag, wantFps = !!fpsFlag, wantTime = !!timeFlag;
  var undoOpen = false, proj = null, base = null, queue = [], seen = {};
  var found = [], holders = {}, kids = {}, i, n, it, layer, src, kid, comp;
  var nSize = 0, nFps = 0, nTime = 0, skipped = 0, nofit = 0, ext = 0;
  var mode = (sizeMode === undefined || sizeMode === null || sizeMode === "") ? "match" : String(sizeMode);
  var pad = (margin === undefined || margin === null || margin === "") ? 0 : Number(margin);
  var fitMode = (mode === "fit"), listMode = (mode === "list");
  var nCrop = 0, nSame = 0, nSkExpr = 0, shrinkSum = 0, hintMap = {}, fitLog = [];

  function selectedComp() {
    /* A comp wins wherever it is in the selection (timeline first, that is
       what the user is looking at). A non-comp is only reported when NOT ONE
       selected item is a composition. Never falls back to project.item(1). */
    var sel = null, k, cand, firstOther = null, tryList = [];
    try { sel = proj.selection; } catch (e0) { sel = null; }
    if (sel && sel.length > 0) {
      for (k = 0; k < sel.length; k++) { tryList.push(sel[k]); }
    }
    try { if (proj.activeItem) { tryList.push(proj.activeItem); } } catch (e1) {}
    for (k = 0; k < tryList.length; k++) {
      cand = tryList[k];
      if (!cand) { continue; }
      if (cand instanceof CompItem) { return { comp: cand, other: null }; }
      if (!firstOther) { firstOther = cand; }
    }
    return { comp: null, other: firstOther };
  }

  /* Resizing a comp does NOT move the layers inside it: AE keeps their
     position values, so content that used to sit at the old centre drifts to
     the top-left of the bigger frame by (dW/2, dH/2). Two things are put back
     by hand (both MEASURED, see tests and report_W6.md):
       1) every 2D layer INSIDE the resized comp that has no layer parent is moved
          by (dW/2, dH/2) rounded down to whole pixels - no scale factor, a translation is a
          translation. Layers with a layer parent follow their parent. Keyframed
          or separated positions are moved key by key. Anything AE refuses is
          counted as nofit.
       2) EVERY layer in the project that uses the resized comp (comp.usedIn,
          not just one of them): AE re-computes its anchor point itself, and
          that is only right when the anchor sat at the centre. The anchor is
          set to (old anchor + (dW/2, dH/2)), keys included, position untouched,
          so each instance keeps showing exactly the same picture whatever its
          scale / rotation / parent. */
  function capture(prop) {
    var cap = { keyed: false, vals: [] }, k, nk = 0;
    try { nk = prop.numKeys; } catch (eK) { nk = 0; }
    if (nk > 0) {
      cap.keyed = true;
      for (k = 1; k <= nk; k++) { cap.vals.push(prop.keyValue(k)); }
    } else {
      cap.vals.push(prop.value);
    }
    return cap;
  }
  function sameValue(a, b) {
    if (typeof b === "number") { return Math.abs(a - b) < 0.01; }
    if (!a || a.length !== b.length) { return false; }
    var k;
    for (k = 0; k < b.length; k++) {
      if (!(Math.abs(a[k] - b[k]) < 0.01)) { return false; }
    }
    return true;
  }
  function shiftBy(prop, cap, dx, dy) {
    var k, j, v, nv;
    try {
      for (k = 0; k < cap.vals.length; k++) {
        v = cap.vals[k];
        if (typeof v === "number") {
          nv = v + dx;
        } else {
          nv = [];
          for (j = 0; j < v.length; j++) { nv.push(v[j]); }
          nv[0] = nv[0] + dx;
          nv[1] = nv[1] + dy;
        }
        if (cap.keyed) { prop.setValueAtKey(k + 1, nv); } else { prop.setValue(nv); }
        if (cap.verify && !sameValue(cap.keyed ? prop.keyValue(k + 1) : prop.value, nv)) { return false; }
      }
      if (cap.tangents) {
        for (k = 0; k < cap.tangents.length; k++) {
          v = cap.tangents[k];
          if (v && (!sameValue(prop.keyInSpatialTangent(k + 1), v[0]) ||
                    !sameValue(prop.keyOutSpatialTangent(k + 1), v[1]))) {
            prop.setSpatialTangentsAtKey(k + 1, v[0], v[1]);
          }
        }
      }
    } catch (eS) { return false; }
    return true;
  }
  function fitContents(cmp, dx, dy) {
    var k, lyr, lg, posProp, px, py, ok = true, hasParent;
    if (dx === 0 && dy === 0) { return true; }
    for (k = 1; k <= cmp.numLayers; k++) {
      try {
        lyr = cmp.layer(k);
        hasParent = false;
        try { hasParent = !!lyr.parent; } catch (eP) { hasParent = false; }
        if (hasParent) {
          /* a 3D layer under a 2D parent is moved by AE (3D re-centring) AND by
             the parent (shifted below): not exactly fixable, report it */
          try { if (lyr.threeDLayer === true && lyr.parent.threeDLayer !== true) { ok = false; } } catch (eT) {}
          continue;
        }
        /* 3D layers, cameras and lights are re-centred by AE itself when the
           comp is resized (MEASURED: moving them too shifts them twice). */
        if (lyr instanceof CameraLayer || lyr instanceof LightLayer) { continue; }
        if (lyr.threeDLayer === true) { continue; }
        lg = lyr.property("ADBE Transform Group");
        posProp = lg.property("ADBE Position");
        if (posProp.dimensionsSeparated) {
          px = lg.property("ADBE Position_0");
          py = lg.property("ADBE Position_1");
          if (!shiftBy(px, capture(px), dx, 0)) { ok = false; }
          if (!shiftBy(py, capture(py), dy, 0)) { ok = false; }
        } else if (!shiftBy(posProp, capture(posProp), dx, dy)) {
          ok = false;
        }
      } catch (eL) { ok = false; }
    }
    return ok;
  }
  /* A layer whose PARENT is a layer that uses the resized comp: the parent's
     anchor changes by (dx, dy), and a child is placed relative to the parent's
     anchor-shifted matrix, so it would slide by (-dx, -dy). MEASURED on the real
     PSD rebuild (shadow copies are parented to the main instance): 7742 px off.
     Moving the child's position by (dx, dy) cancels it exactly (translation in
     the parent's space, no scale or rotation factor). Read before the resize. */
  function childFixups(insts) {
    var out = [], q, ly, cmp, k, ch, par, lg, pp, px, py;
    for (q = 0; q < insts.length; q++) {
      ly = insts[q].layer;
      if (!ly) { continue; }
      try { cmp = ly.containingComp; } catch (e0) { continue; }
      if (!cmp) { continue; }
      for (k = 1; k <= cmp.numLayers; k++) {
        try {
          ch = cmp.layer(k);
          par = ch.parent;
          if (!par || par.index !== ly.index) { continue; }
          if (is3D(ch)) { nofit += 1; continue; }
          lg = ch.property("ADBE Transform Group");
          pp = lg.property("ADBE Position");
          if (pp.dimensionsSeparated) {
            px = lg.property("ADBE Position_0"); py = lg.property("ADBE Position_1");
            out.push({ prop: px, cap: capture(px), sep: 0 });
            out.push({ prop: py, cap: capture(py), sep: 1 });
          } else {
            out.push({ prop: pp, cap: capture(pp), sep: -1 });
          }
        } catch (eC) { nofit += 1; }
      }
    }
    return out;
  }
  function applyChildFixups(list, dx, dy) {
    var q, okc;
    for (q = 0; q < list.length; q++) {
      if (list[q].sep === 0) { okc = shiftBy(list[q].prop, list[q].cap, dx, 0); }
      else if (list[q].sep === 1) { okc = shiftBy(list[q].prop, list[q].cap, dy, 0); }
      else { okc = shiftBy(list[q].prop, list[q].cap, dx, dy); }
      if (!okc) { nofit += 1; }
    }
  }
  function instancesOf(target) {
    var out = [], users = [], u, k, ly, anc, hit, h;
    try { users = target.usedIn; } catch (eU) { users = []; }
    if (!users) { users = []; }
    for (u = 0; u < users.length; u++) {
      for (k = 1; k <= users[u].numLayers; k++) {
        try {
          ly = users[u].layer(k);
          hit = !!(ly.source && ly.source.id === target.id);
          if (hit) {
            anc = ly.property("ADBE Transform Group").property("ADBE Anchor Point");
            out.push({ prop: anc, cap: capture(anc), layer: ly });
          }
        } catch (eI) { nofit += 1; }
      }
    }
    if (out.length === 0) {
      /* usedIn gave nothing: fall back to the layers the walk below found */
      h = holders[String(target.id)] || [];
      for (k = 0; k < h.length; k++) {
        try {
          anc = h[k].property("ADBE Transform Group").property("ADBE Anchor Point");
          out.push({ prop: anc, cap: capture(anc), layer: h[k] });
        } catch (eH) { nofit += 1; }
      }
    }
    return out;
  }

  /* ---- fit mode (sizeMode "fit"): everything below only READS until fitAll() ---- */
  function hintKey(path) { return String(path).replace(/\\/g, "/").toLowerCase(); }
  function parseHints(text) {
    var rows = text.split("|"), k, p, v;
    for (k = 0; k < rows.length; k++) {
      p = rows[k].lastIndexOf(">");
      if (p <= 0) { continue; }
      v = rows[k].substring(p + 1).split(",");
      if (v.length !== 6) { continue; }
      hintMap[hintKey(rows[k].substring(0, p))] = { w: Number(v[0]), h: Number(v[1]),
        l: Number(v[2]), t: Number(v[3]), r: Number(v[4]), b: Number(v[5]) };
    }
  }
  function listFootage() {
    var out = [], got = {}, queued = {}, comps = found.slice(0), ci, li, c, ly, f, key;
    if (activeTarget) { queued[String(activeTarget.id)] = true; }
    for (ci = 0; ci < comps.length; ci++) {
      c = comps[ci];
      for (li = 1; li <= c.numLayers; li++) {
        try {
          ly = c.layer(li);
          f = ly.source;
          if (!f || ly.enabled !== true) { continue; }
          if (f instanceof CompItem) {
            if (activeTarget && ly.collapseTransformation && !queued[String(f.id)]) {
              queued[String(f.id)] = true;
              comps.push(f);
            }
            continue;
          }
          if (f.mainSource && f.mainSource.file && (!activeTarget || f.mainSource.isStill === true)) {
            key = String(f.mainSource.file.fsName);
            if (/\.png$/i.test(key) && !got[key]) { got[key] = true; out.push(key); }
          }
        } catch (eF) {}
      }
    }
    return "OK_LIST|" + (activeTarget ? String(activeTarget.id) + "|" : "") + out.join("|");
  }
  /* opaque pixel box of a PNG footage layer, from the panel's hints.
     null = no usable hint (use the full source rectangle); "empty" = nothing visible */
  function footageRect(lyr) {
    var f, ms, h, key;
    try {
      f = lyr.source;
      if (!f) { return null; }
      if (f instanceof CompItem) {
        return (lyr.collapseTransformation ? collapsedBoxes : contentBoxes)[String(f.id)] || null;
      }
      ms = f.mainSource;
      if (!ms || !ms.file) { return null; }
      h = hintMap[hintKey(ms.file.fsName)];
      if (!h || h.w !== f.width || h.h !== f.height) { return null; }
      /* a PNG SEQUENCE (or any non-still) has a different picture per frame, the hint
         only describes the first file (MEASURED, verify_w7: content of frame 2 cut) */
      if (ms.isStill !== true) { return null; }
      if (ms.invertAlpha === true) { return null; }
      if (typeof AlphaMode !== "undefined" && ms.alphaMode === AlphaMode.IGNORE) { return null; }
      if (h.r <= h.l || h.b <= h.t) { return "empty"; }
      return [h.l, h.t, h.r - h.l, h.b - h.t];
    } catch (eH) { return null; }
  }
  function tProp(lyr, name) { return lyr.property("ADBE Transform Group").property(name); }
  function is3D(lyr) {
    return lyr.threeDLayer === true ||
           (typeof CameraLayer !== "undefined" && lyr instanceof CameraLayer) ||
           (typeof LightLayer !== "undefined" && lyr instanceof LightLayer);
  }
  var TNAMES = ["ADBE Anchor Point", "ADBE Position", "ADBE Position_0", "ADBE Position_1",
                "ADBE Scale", "ADBE Rotate Z"];
  function hasTransformExpr(lyr) {
    var k, p;
    for (k = 0; k < TNAMES.length; k++) {
      p = null;
      try { p = tProp(lyr, TNAMES[k]); } catch (e0) { p = null; }
      try { if (p && p.expressionEnabled) { return true; } } catch (e1) {}
    }
    return false;
  }
  function vectorAnimation(prop) {
    if (!prop) { return 0; }
    var result = prop.numKeys ? 1 : 0, i;
    if (prop.expressionEnabled) { return 2; }
    for (i = 1; i <= prop.numProperties && result < 2; i++) {
      result = Math.max(result, vectorAnimation(prop.property(i)));
    }
    return result;
  }
  /* biggest |value| of a number property over all its keys; NaN if driven by an expression */
  function maxVal(p) {
    var best = NaN, nk, k, v;
    try {
      if (p.expressionEnabled) { return NaN; }
      nk = p.numKeys;
      if (nk > 0) {
        for (k = 1; k <= nk; k++) {
          v = p.keyValue(k);
          if (typeof v === "number") { v = Math.abs(v); if (best !== best || v > best) { best = v; } }
        }
      } else {
        v = p.value;
        if (typeof v === "number") { best = Math.abs(v); }
      }
    } catch (e0) { return NaN; }
    return best;
  }
  var STYLE_KEYS = { dropShadow: ["distance", "blur"], outerGlow: ["blur"],
                     frameFX: ["size", "style"], bevelEmboss: ["blur", "softness", "bevelStyle"] };
  /* v[i] = biggest |value| of the effect's i-th parameter (NaN when not a number) */
  function effectVals(ef) {
    var vals = [0], pi;
    for (pi = 1; pi <= 6; pi++) {
      try { vals.push(maxVal(ef.property(pi))); } catch (e1) { vals.push(NaN); }
    }
    return vals;
  }
  /* px this layer paints beyond its own source rectangle (effects add up, layer
     styles run side by side so the biggest counts); -1 = something unknown */
  function layerExtent(lyr, patterns, patternMatte) {
    var fxSum = 0, stMax = 0, fxp, ls, j, pi, ef, g, mn, kind, keys, kk, v, vals, e, pr;
    try {
      fxp = lyr.property("ADBE Effect Parade");
      if (fxp) {
        for (j = 1; j <= fxp.numProperties; j++) {
          ef = fxp.property(j);
          try { if (ef.enabled === false) { continue; } } catch (e0) {}
          if (patternMatte && ef.matchName === "ADBE Set Matte3") { continue; }
          vals = effectVals(ef);
          e = psdFitEffectExtent(String(ef.matchName), vals);
          if (e < 0) { return -1; }
          fxSum += e;
        }
      }
      ls = lyr.property("ADBE Layer Styles");
      if (ls) {
        for (j = 1; j <= ls.numProperties; j++) {
          g = ls.property(j);
          mn = String(g.matchName);
          if (mn.length < 9 || mn.substring(mn.length - 8) !== "/enabled") { continue; }
          if (g.enabled !== true) { continue; }
          kind = mn.substring(0, mn.length - 8);
          // Native PSD Pattern Overlay paints only inside the layer alpha.
          if ((nativeRoot || activeTarget) && kind === "patternFill") {
            if (patterns && g.property("patternFill/align").value) {
              pr=g.property("patternFill/phase");
              if (!pr || pr.expressionEnabled || pr.numKeys || lyr.parent) { return -1; }
              patterns.push({prop:pr, value:pr.value, layer:lyr});
            }
            continue;
          }
          keys = STYLE_KEYS[kind] || [];
          v = {};
          for (kk = 0; kk < keys.length; kk++) {
            pr = null;
            try { pr = g.property(kind + "/" + keys[kk]); } catch (e2) { pr = null; }
            v[keys[kk]] = pr ? maxVal(pr) : NaN;
            try { if (keys[kk] === "style" && pr && pr.numKeys > 0) { v[keys[kk]] = 1; } } catch (e3) {}
          }
          e = psdFitStyleExtent(kind, v);
          if (e < 0) { return -1; }
          if (e > stMax) { stMax = e; }
        }
      }
    } catch (e4) { return -1; }
    return fxSum + stMax;
  }
  function localAt(lyr, t) {
    var g = lyr.property("ADBE Transform Group"), pp = g.property("ADBE Position"), pos;
    if (pp.dimensionsSeparated) {
      pos = [g.property("ADBE Position_0").valueAtTime(t, false),
             g.property("ADBE Position_1").valueAtTime(t, false)];
    } else {
      pos = pp.valueAtTime(t, false);
    }
    return psdFitLocal(g.property("ADBE Anchor Point").valueAtTime(t, false), pos,
                       g.property("ADBE Scale").valueAtTime(t, false),
                       g.property("ADBE Rotate Z").valueAtTime(t, false));
  }
  function chainMatrix(chain, t) {
    var m = localAt(chain[chain.length - 1], t), q;
    for (q = chain.length - 2; q >= 0; q--) { m = psdFitMul(m, localAt(chain[q], t)); }
    return m;
  }
  /* sample times for one layer: first and last visible frame, every key time of the
     layer or any parent, then INSIDE every key interval a step of at most half a frame
     (and of at most ~2 degrees for a keyed rotation: the box of a turning rectangle peaks
     between the keys). Shape / text layers also get an even half-frame grid over the whole
     visible range (path or expression driven size). MEASURED (verify_w7): 12 even steps
     missed the 45-degree peak of a square turning 0..360 (224 px cut); a scale key pair
     800% far apart needs the resampling pad (see psdFitResamplePad). Too many samples for
     a keyed layer = "toomany" = the comp is not cropped. */
  function sampleTimes(lyr, chain, cmp, vector) {
    var lo = Math.max(0, lyr.inPoint), hi = Math.min(cmp.duration, lyr.outPoint);
    var last, ts = [], q, k, kk, p, tt, j, a0, b0, ia, ib, steps, dv, st, fd = cmp.frameDuration, nk, isRot, total = 0;
    if (hi <= lo + 1e-9) { return null; }
    last = activeTarget ? (Math.ceil(hi / fd - 1e-8) - 1) * fd : hi - fd;
    if (last < lo) { last = lo; }
    ts.push(lo);
    // PSD imports have no animation. Do not re-evaluate every path hundreds
    // of times. The interactive sync tool still samples animated layers.
    if (nativeRoot) { return ts; }
    if (last > lo) { ts.push(last); }
    for (q = 0; q < chain.length; q++) {
      for (k = 0; k < TNAMES.length; k++) {
        p = null;
        try { p = tProp(chain[q], TNAMES[k]); } catch (e0) { p = null; }
        if (!p) { continue; }
        try {
          nk = p.numKeys;
          if (nk > 0) {
            isRot = (TNAMES[k] === "ADBE Rotate Z");
            for (kk = 1; kk <= nk; kk++) {
              tt = p.keyTime(kk);
              if (tt >= lo && tt <= last) { ts.push(tt); }
              if (kk < nk) {
                a0 = tt; b0 = p.keyTime(kk + 1);
                ia = Math.max(a0, lo); ib = Math.min(b0, last);
                if (ib <= ia + 1e-9) { continue; }
                steps = Math.ceil((ib - ia) / (fd / 2));
                if (isRot) {
                  dv = Math.abs(p.keyValue(kk + 1) - p.keyValue(kk)) * (ib - ia) / (b0 - a0);
                  st = Math.ceil(dv / 2);
                  if (st > steps) { steps = st; }
                }
                if (steps < 2) { steps = 2; }
                total += steps;
                if (total > 6000) { return "toomany"; }
                for (j = 1; j < steps; j++) { ts.push(ia + (ib - ia) * j / steps); }
              }
            }
          }
        } catch (e1) {}
      }
    }
    if (vector && last > lo) {
      if (activeTarget) {
        if ((last - lo) / fd > 6000) { return "toomany"; }
        for (j = Math.ceil(lo / fd - 1e-8); j * fd < last; j++) { ts.push(j * fd); }
        return ts;
      }
      steps = Math.ceil((last - lo) / (fd / 2));
      if (steps < 12) { steps = 12; }
      if (steps > 400) { steps = 400; }
      for (j = 1; j < steps; j++) { ts.push(lo + (last - lo) * j / steps); }
    }
    return ts;
  }
  function instanceLayerList(target) {
    var out = [], users = [], u, k, ly, h;
    try { users = target.usedIn; } catch (eU) { if (activeTarget) { throw eU; } users = []; }
    if (!users) { users = []; }
    for (u = 0; u < users.length; u++) {
      for (k = 1; k <= users[u].numLayers; k++) {
        try {
          ly = users[u].layer(k);
          if (ly.source && ly.source.id === target.id) { out.push(ly); }
        } catch (eI) { if (activeTarget) { throw eI; } }
      }
    }
    if (out.length === 0) { out = (holders[String(target.id)] || []).slice(0); }
    return out;
  }
  /* An effect on the layer that PLACES a sub-comp may read the sub-comp's frame
     edge (Gaussian Blur with "repeat edge pixels", any unknown effect): a tighter
     frame would change the look, so such a sub-comp is not cropped. Colour-only
     effects, Drop Shadow and a non-repeating Gaussian Blur do not care. */
  function instanceEdgeSafe(lyr) {
    var fxp = lyr.property("ADBE Effect Parade"), j, ef, mn, rep;
    if (!fxp) { return true; }
    for (j = 1; j <= fxp.numProperties; j++) {
      ef = fxp.property(j);
      try { if (ef.enabled === false) { continue; } } catch (e0) {}
      mn = String(ef.matchName);
      if (psdFitEffectExtent(mn, effectVals(ef)) === 0 || mn === "ADBE Drop Shadow") { continue; }
      if (mn === "ADBE Gaussian Blur 2") {
        rep = 1;
        try {
          var repeatProp = ef.property(3);
          if (!activeTarget || (!repeatProp.expressionEnabled && !repeatProp.numKeys)) {
            rep = repeatProp.value;
          }
        } catch (e1) { rep = 1; }
        if (rep === 0 || rep === false) { continue; }
      }
      return false;
    }
    return true;
  }
  // A mask on an instance uses coordinates in the precomp being resized.
  // Record the original path before AE updates any layer or anchor.
  function captureMasks(layer, masks, moves) {
    var i, m, path, sh;
    if ((!activeTarget && layer.locked) || layer.threeDLayer) { return false; }
    for (i=1; i<=masks.numProperties; i++) {
      m=masks.property(i); path=m.property("ADBE Mask Shape");
      if (m.locked || m.rotoBezier || !path || path.numKeys || path.expressionEnabled) { return false; }
      sh=path.value;
      if (!sh.vertices || !sh.vertices.length) { return false; }
      moves.push({ prop:path, shape:sh, vertices:sh.vertices, layer:layer });
    }
    return true;
  }
  function moveMasks(moves,dx,dy) {
    if (!activeTarget && !dx && !dy) { return; }
    var i,j,v,m,check;
    for (i=0;i<moves.length;i++) {
      m=moves[i]; v=[];
      for (j=0;j<m.vertices.length;j++) { v[j]=[m.vertices[j][0]+dx,m.vertices[j][1]+dy]; }
      m.shape.vertices=v;
      m.prop.setValue(m.shape);
      check=m.prop.value.vertices;
      if (check.length!==v.length) { throw new Error("Mask topology changed"); }
      for(j=0;j<v.length;j++){
        if(Math.abs(check[j][0]-v[j][0])>0.01 || Math.abs(check[j][1]-v[j][1])>0.01){
          throw new Error("Mask registration failed");
        }
      }
    }
  }
  // A hard, additive mask on PSD footage can bound a full-canvas source.
  // Include both cubic handles, not just vertices, so curved edges survive.
  function maskedFootageRect(lyr) {
    var masks=lyr.property("ADBE Mask Parade"),i,j,k,m,p,sh,v,a,b,point,x,y,f;
    var left=Infinity,top=Infinity,right=-Infinity,bottom=-Infinity;
    if (!masks || !masks.numProperties) { return null; }
    for(i=1;i<=masks.numProperties;i++){
      m=masks.property(i);
      if(m.maskMode!==MaskMode.ADD || m.inverted || m.rotoBezier) { return null; }
      var feather=m.property("ADBE Mask Feather"), offset=m.property("ADBE Mask Offset");
      f=feather.value;
      if(f[0] || f[1] || offset.value!==0) { return null; }
      if(activeTarget && (feather.numKeys || feather.expressionEnabled ||
                         offset.numKeys || offset.expressionEnabled)) { return null; }
      p=m.property("ADBE Mask Shape");
      if(p.numKeys || p.expressionEnabled) { return null; }
      sh=p.value;
      if (!sh.closed) { return null; }
      if (activeTarget && sh.featherRadii && sh.featherRadii.length) { return null; }
      v=sh.vertices; a=sh.inTangents; b=sh.outTangents;
      for(j=0;j<v.length;j++){
        for(k=0;k<3;k++){
          point=k===0?[0,0]:(k===1?a[j]:b[j]);
          x=v[j][0]+point[0]; y=v[j][1]+point[1];
          left=Math.min(left,x); right=Math.max(right,x);
          top=Math.min(top,y); bottom=Math.max(bottom,y);
        }
      }
    }
    return right>left && bottom>top ? [left,top,right-left,bottom-top] : null;
  }
  // The PSD pattern host replaces its source alpha with a same-size PNG.
  // Its final vector track matte, rather than the original PSD masks, bounds
  // the result. Return that rectangle in the host's footage coordinates.
  function patternMatteRect(host, cmp) {
    var effects = host.property("ADBE Effect Parade"), outline = host.trackMatteLayer;
    if (!effects || effects.numProperties !== 2 || !(outline instanceof ShapeLayer) ||
        !host.hasTrackMatte || host.trackMatteType !== TrackMatteType.ALPHA ||
        host.parent || host.collapseTransformation || outline.parent || outline.enabled ||
        outline.hasTrackMatte || outline.motionBlur || outline.adjustmentLayer ||
        outline.property("ADBE Mask Parade").numProperties ||
        outline.property("ADBE Effect Parade").numProperties ||
        layerExtent(outline) !== 0 ||
        vectorAnimation(outline.property("ADBE Root Vectors Group"))) { return null; }
    var paint = host.property("ADBE Layer Styles"), pattern = paint.property("patternFill/enabled");
    var sm = effects.property(1), fill = effects.property(2), source = host.source;
    if (!paint.enabled || !pattern || !pattern.enabled || !source || !source.mainSource ||
        !source.mainSource.isStill || !source.mainSource.file || !/\.psd$/i.test(source.mainSource.file.name) ||
        !sm.enabled || sm.matchName !== "ADBE Set Matte3" ||
        !fill.enabled || fill.matchName !== "ADBE Fill") { return null; }
    var input = sm.property(1), alpha = sm.property(2), stretch = sm.property(4), composite = sm.property(5);
    var index = input.value;
    if (vectorAnimation(input) || vectorAnimation(alpha) || vectorAnimation(stretch) || vectorAnimation(composite) ||
        index < 1 || index > cmp.numLayers || index !== Math.floor(index) || alpha.value !== 4 ||
        Number(stretch.value) !== 0 || Number(composite.value) !== 0) {
      return null;
    }
    var png = cmp.layer(index), footage = png.source, still = footage && footage.mainSource;
    if (png.enabled || !still || !still.isStill || !still.file ||
        !/^matte_\d+\.png$/i.test(still.file.name) || footage.width !== source.width ||
        footage.height !== source.height || footage.pixelAspect !== source.pixelAspect) { return null; }
    for (var i = 0; i < TNAMES.length; i++) {
      if (vectorAnimation(tProp(host, TNAMES[i])) || vectorAnimation(tProp(outline, TNAMES[i]))) { return null; }
    }
    var t = Math.max(0, host.inPoint, outline.inPoint), h = localAt(host, t), m = localAt(outline, t);
    if (h[0] !== 1 || h[1] !== 0 || h[2] !== 0 || h[3] !== 1) { return null; }
    var r = outline.sourceRectAtTime(t, true);
    if (!(r.width > 0 && r.height > 0)) { return null; }
    var b = psdFitAabb(m, r.left, r.top, r.width, r.height), pad = psdFitResamplePad(m);
    return [b[0] - h[4] - pad, b[1] - h[5] - pad, b[2] - b[0] + 2 * pad, b[3] - b[1] + 2 * pad];
  }
  /* Read-only plan. The measuring stack is supplied only for a collapsed
     source whose layers can paint beyond the source frame. */
  function planFit(cmp, measuring) {
    var W = cmp.width, H = cmp.height, nl = cmp.numLayers, k, lyr, box = null, ext, chain, par, g;
    var ts, ti, m, rc, rr, bb, grow, hr, vector, patternRect;
    var res = { ok: false, why: "", rect: null, masks: [], patterns: [] }, il, ii;
    for (k = 1; k <= nl; k++) {
      lyr = cmp.layer(k);
      if (is3D(lyr) || (activeTarget && lyr.threeDPerChar)) { res.why = "3d"; return res; }
      if (hasTransformExpr(lyr)) { res.why = "expr"; return res; }
      try {
        if (lyr.autoOrient !== undefined && lyr.autoOrient !== AutoOrientType.NO_AUTO_ORIENT) { res.why = "orient"; return res; }
      } catch (e5) {}
      try {
        if (!activeTarget && lyr.collapseTransformation === true && lyr.source && (lyr.source instanceof CompItem) &&
            !(nativeRoot && (!lyr.enabled || collapsedBoxes[String(lyr.source.id)]))) {
          res.why = "collapse"; return res;
        }
      } catch (e0) {}
      try { if ((measuring || cmp.motionBlur === true) && lyr.motionBlur === true) { res.why = "motionblur"; return res; } } catch (e1) {}
    }
    for (k = 1; k <= nl; k++) {
      lyr = cmp.layer(k);
      if (lyr.enabled !== true) { continue; }
      if (lyr.adjustmentLayer === true) {
        if (layerExtent(lyr) !== 0) { res.why = "fx"; return res; }
        continue;
      }
      if (lyr.nullLayer === true) { continue; }
      // Preserve Underlying Transparency cannot expand the union below it.
      if (nativeRoot && lyr.preserveTransparency === true) { continue; }
      patternRect = activeTarget && patternMatteRect(lyr, cmp);
      ext = layerExtent(lyr, res.patterns, patternRect);
      if (ext < 0) { res.why = "fx"; return res; }
      if (activeTarget && lyr.source && lyr.source.pixelAspect &&
          lyr.source.pixelAspect !== cmp.pixelAspect) { res.why = "pixel-aspect"; return res; }
      chain = [lyr];
      par = lyr.parent;
      while (par && chain.length < 60) { chain.push(par); par = par.parent; }
      vector = (lyr instanceof TextLayer) || (lyr instanceof ShapeLayer);
      var animateVector = vector;
      if (activeTarget && vector) {
        var textGroup = lyr.property("ADBE Text Properties");
        var animators = textGroup && textGroup.property("ADBE Text Animators");
        if (animators && animators.numProperties) { res.why = "anim"; return res; }
        var animation = vectorAnimation(textGroup || lyr.property("ADBE Root Vectors Group"));
        if (animation === 2) { res.why = "expr"; return res; }
        animateVector = animation === 1;
      }
      ts = sampleTimes(lyr, chain, cmp, animateVector);
      if (ts === "toomany") { res.why = "anim"; return res; }
      if (!ts) { continue; }
      hr = patternRect || (vector ? null : footageRect(lyr));
      if (activeTarget && lyr.collapseTransformation && lyr.source && lyr.source instanceof CompItem) {
        // The union of the source's content over its own timeline remains safe
        // if the placing layer slips or time-remaps that timeline.
        var stack = measuring ? measuring.slice(0) : [cmp.id], source = lyr.source;
        var seenSource = false, mi;
        for (mi = 0; mi < stack.length; mi++) {
          if (stack[mi] === source.id) { seenSource = true; break; }
        }
        if (seenSource || stack.length >= 30 || lyr.hasTrackMatte ||
            (lyr.essentialProperty && lyr.essentialProperty.numProperties)) { res.why = "collapse"; return res; }
        stack.push(source.id);
        var sourceBounds = measuredBoxes[String(source.id)];
        if (!sourceBounds) {
          sourceBounds = planFit(source, stack);
          measuredBoxes[String(source.id)] = sourceBounds;
        }
        if (!sourceBounds.ok) { res.why = sourceBounds.why; return res; }
        var sb = sourceBounds.box;
        hr = sb ? [sb[0], sb[1], sb[2] - sb[0], sb[3] - sb[1]] : "empty";
      }
      if ((nativeRoot || activeTarget) && !hr && !vector && lyr.source && !(lyr.source instanceof CompItem)) {
        hr = maskedFootageRect(lyr);
      }
      if (hr === "empty") { continue; }
      for (ti = 0; ti < ts.length; ti++) {
        m = chainMatrix(chain, ts[ti]);
        if (hr) { rc = hr; }
        else { rr = lyr.sourceRectAtTime(ts[ti], true); rc = [rr.left, rr.top, rr.width, rr.height]; }
        if (!(rc[2] > 0) || !(rc[3] > 0)) { continue; }
        bb = psdFitAabb(m, rc[0], rc[1], rc[2], rc[3]);
        grow = ext * Math.max(1, psdFitStretch(m)) + psdFitResamplePad(m);
        if (!box) { box = [bb[0] - grow, bb[1] - grow, bb[2] + grow, bb[3] + grow]; }
        else {
          if (bb[0] - grow < box[0]) { box[0] = bb[0] - grow; }
          if (bb[1] - grow < box[1]) { box[1] = bb[1] - grow; }
          if (bb[2] + grow > box[2]) { box[2] = bb[2] + grow; }
          if (bb[3] + grow > box[3]) { box[3] = bb[3] + grow; }
        }
      }
    }
    if (measuring) { return { ok: true, box: box }; }
    il = instanceLayerList(cmp);
    res.instances = il;
    var through = nativeRoot && il.length>0;
    for (ii=0; through && ii<il.length; ii++) {
      var host=il[ii], ls=host.property("ADBE Layer Styles");
      through=host.collapseTransformation && !host.threeDLayer && !host.hasTrackMatte &&
        !host.property("ADBE Mask Parade").numProperties && !host.property("ADBE Effect Parade").numProperties &&
        !(ls && ls.enabled);
    }
    if (activeTarget) {
      var clips = il.length > 0 && !allCollapsed(il);
      if (clips && box && (box[0] < -0.0001 || box[1] < -0.0001 || box[2] > W + 0.0001 || box[3] > H + 0.0001)) {
        for (ii = 0; ii < il.length; ii++) {
          if (il[ii].collapseTransformation) { res.why = "clipped"; return res; }
        }
      }
      res.rect = activeRect(box, pad, W, H, clips);
      if (res.rect === "clipped") { res.why = "clipped"; return res; }
    } else {
      res.rect = nativeRoot ? psdFitNativeRect(box, pad, W, H, through) : psdFitFinalRect(box, pad, W, H);
    }
    if (!res.rect) { res.why = "empty"; return res; }
    if (nativeRoot) {
      if (res.rect[2]-res.rect[0] > 30000 || res.rect[3]-res.rect[1] > 30000) {
        res.why = "size-limit"; return res;
      }
      // A parent's union includes the child's paint, never its added border.
      var x0 = Math.max(0,box[0]), y0 = Math.max(0,box[1]);
      contentBoxes[String(cmp.id)] = [x0-res.rect[0],y0-res.rect[1],
        Math.min(W,box[2])-x0,Math.min(H,box[3])-y0];
      // A collapsed 2D precomp passes through pixels outside its frame.
      collapsedBoxes[String(cmp.id)] = [box[0]-res.rect[0],box[1]-res.rect[1],
        box[2]-box[0],box[3]-box[1]];
    }
    /* instances: a mask or an expression on the placing layer would not follow the crop */
    var collapsed=0;
    for (ii = 0; ii < il.length; ii++) {
      try {
        if (il[ii].collapseTransformation) { collapsed++; }
        if (activeTarget) {
          if (is3D(il[ii])) { res.why = "3d"; return res; }
          if (il[ii].essentialProperty && il[ii].essentialProperty.numProperties) {
            res.why = "essential"; return res;
          }
          if (il[ii].adjustmentLayer || !instanceStyleSafe(il[ii])) { res.why = "edgefx"; return res; }
        }
        g = il[ii].property("ADBE Mask Parade");
        if (g && g.numProperties > 0 && !((nativeRoot || activeTarget) && captureMasks(il[ii],g,res.masks))) {
          res.why = "mask"; return res;
        }
        if (hasTransformExpr(il[ii])) { res.why = "expr"; return res; }
        if (!instanceEdgeSafe(il[ii])) { res.why = "edgefx"; return res; }
      } catch (e2) { res.why = "mask"; return res; }
    }
    // Under Collapse Transformations AE samples a linked pattern in the
    // parent frame. A normal precomp renders its pattern in local space.
    if (!collapsed) { res.patterns=[]; }
    else if (res.patterns.length && collapsed!==il.length) { res.why="mixed-pattern"; return res; }
    res.ok = true;
    return res;
  }

  function allCollapsed(instances) {
    var i, ly, masks, effects;
    for (i = 0; i < instances.length; i++) {
      ly = instances[i];
      if (!ly.collapseTransformation || ly.hasTrackMatte) { return false; }
      masks = ly.property("ADBE Mask Parade");
      effects = ly.property("ADBE Effect Parade");
      if ((masks && masks.numProperties) || (effects && effects.numProperties)) { return false; }
    }
    return true;
  }

  function instanceStyleSafe(lyr) {
    var group = lyr.property("ADBE Layer Styles"), i, item, name;
    if (!group) { return true; }
    for (i = 1; i <= group.numProperties; i++) {
      item = group.property(i);
      if (item.enabled !== true) { continue; }
      name = String(item.matchName);
      if (name === "gradientFill/enabled" || name === "patternFill/enabled") { return false; }
    }
    return true;
  }

  function activeRect(box, pad, w, h, clipOldFrame) {
    if (!box) { return null; }
    var l = Math.floor(box[0] + 0.0001), t = Math.floor(box[1] + 0.0001);
    var r = Math.ceil(box[2] - 0.0001), b = Math.ceil(box[3] - 0.0001);
    if (r <= l || b <= t) { return null; }
    if (clipOldFrame && (l >= w || t >= h || r <= 0 || b <= 0)) { return null; }
    var left = (clipOldFrame ? Math.max(0, l) : l) - pad;
    var top = (clipOldFrame ? Math.max(0, t) : t) - pad;
    var right = (clipOldFrame ? Math.min(w, r) : r) + pad;
    var bottom = (clipOldFrame ? Math.min(h, b) : b) + pad;
    right = Math.max(right, left + 4);
    bottom = Math.max(bottom, top + 4);
    // A flat precomp presently hides paint beyond its frame. Added margins
    // must not reveal it in the parent composition.
    if (clipOldFrame && ((left < 0 && l < 0) || (top < 0 && t < 0) ||
                        (right > w && r > w) || (bottom > h && b > h))) { return "clipped"; }
    return [left, top, right, bottom];
  }

  function captureActiveMove(moves, layer, prop, dx, dy) {
    var cap = capture(prop), k;
    if (prop.expressionEnabled) { throw new Error("expr"); }
    cap.verify = true;
    if (cap.keyed && prop.isSpatial) {
      cap.tangents = [];
      for (k = 1; k <= prop.numKeys; k++) {
        cap.tangents.push(prop.keySpatialAutoBezier(k) ? null :
                          [prop.keyInSpatialTangent(k), prop.keyOutSpatialTangent(k)]);
      }
    }
    moves.push({ prop: prop, cap: cap, dx: dx, dy: dy, layer: layer });
  }

  function prepareActiveFit(cmp, plan) {
    var i, ly, g, pos, par, parentId = {}, locks = {}, parts, k;
    plan.oldWidth = cmp.width;
    plan.oldHeight = cmp.height;
    plan.width = plan.rect[2] - plan.rect[0];
    plan.height = plan.rect[3] - plan.rect[1];
    plan.dx = -plan.rect[0];
    plan.dy = -plan.rect[1];
    plan.moves = [];
    plan.locks = [];
    for (i = 0; i < plan.instances.length; i++) {
      ly = plan.instances[i];
      parentId[String(ly.containingComp.id) + ":" + ly.index] = true;
      captureActiveMove(plan.moves, ly, tProp(ly, "ADBE Anchor Point"), plan.dx, plan.dy);
    }
    if (plan.dx || plan.dy) {
      // Within the target, only roots move. In every host, only the direct
      // children of a resized instance need to cancel its anchor change.
      parts = {};
      parts[String(cmp.id)] = cmp;
      for (i = 0; i < plan.instances.length; i++) {
        parts[String(plan.instances[i].containingComp.id)] = plan.instances[i].containingComp;
      }
      for (k in parts) {
        if (!parts.hasOwnProperty(k)) { continue; }
        for (i = 1; i <= parts[k].numLayers; i++) {
          ly = parts[k].layer(i);
          par = ly.parent;
          if (k === String(cmp.id) ? !!par : !(par && parentId[k + ":" + par.index])) { continue; }
          if (is3D(ly)) { throw new Error("3d"); }
          if (hasTransformExpr(ly)) { throw new Error("expr"); }
          g = ly.property("ADBE Transform Group");
          pos = g.property("ADBE Position");
          if (pos.dimensionsSeparated) {
            if (plan.dx) { captureActiveMove(plan.moves, ly, g.property("ADBE Position_0"), plan.dx, 0); }
            if (plan.dy) { captureActiveMove(plan.moves, ly, g.property("ADBE Position_1"), plan.dy, 0); }
          } else { captureActiveMove(plan.moves, ly, pos, plan.dx, plan.dy); }
        }
      }
    }
    for (i = 0; i < plan.patterns.length; i++) {
      var pattern = plan.patterns[i];
      captureActiveMove(plan.moves, pattern.layer, pattern.prop, -plan.dx, -plan.dy);
    }
    parts = plan.moves.concat(plan.masks);
    for (i = 0; i < parts.length; i++) {
      ly = parts[i].layer;
      k = String(ly.containingComp.id) + ":" + ly.index;
      if (ly.locked && !locks[k]) { plan.locks.push(ly); locks[k] = true; }
    }
  }

  function applyActiveFit(cmp, plan) {
    var i, m, failure, restored = true, changed = false;
    try {
      for (i = 0; i < plan.locks.length; i++) { plan.locks[i].locked = false; }
      changed = true;
      if (cmp.width !== plan.width) { cmp.width = plan.width; }
      if (cmp.height !== plan.height) { cmp.height = plan.height; }
      if (cmp.width !== plan.width || cmp.height !== plan.height) { throw new Error("Composition resize failed"); }
      for (i = 0; i < plan.moves.length; i++) {
        m = plan.moves[i];
        if (!shiftBy(m.prop, m.cap, m.dx, m.dy)) { throw new Error("Transform write failed"); }
      }
      moveMasks(plan.masks, plan.dx, plan.dy);
    } catch (e) {
      failure = psdFitErr(e);
      if (changed) {
        try { if (cmp.width !== plan.oldWidth) { cmp.width = plan.oldWidth; } } catch (eW) { restored = false; }
        try { if (cmp.height !== plan.oldHeight) { cmp.height = plan.oldHeight; } } catch (eH) { restored = false; }
        if (cmp.width !== plan.oldWidth || cmp.height !== plan.oldHeight) { restored = false; }
        for (i = 0; i < plan.moves.length; i++) {
          m = plan.moves[i];
          if (!shiftBy(m.prop, m.cap, 0, 0)) { restored = false; }
        }
        for (i = 0; i < plan.masks.length; i++) {
          try { moveMasks([plan.masks[i]], 0, 0); } catch (eM) { restored = false; }
        }
      }
    } finally {
      for (i = 0; i < plan.locks.length; i++) {
        try { plan.locks[i].locked = true; } catch (eL) { restored = false; }
      }
    }
    if (!restored) { return "ERR_ROLLBACK|" + (failure || "Could not restore layer locks"); }
    if (failure) { return "ERR|" + failure; }
    return "OK|width=" + plan.width + "|height=" + plan.height + "|instances=" + plan.instances.length;
  }
  /* deepest first, so an outer comp sees the cropped size of the inner ones */
  function depthOrder() {
    var depth = {}, list = [base].concat(found), pass, c, ch, d0, q, cnt, rows = [], r;
    depth[String(base.id)] = 0;
    for (pass = 0; pass <= found.length; pass++) {
      cnt = 0;
      for (c = 0; c < list.length; c++) {
        d0 = depth[String(list[c].id)];
        if (d0 === undefined) { continue; }
        ch = kids[String(list[c].id)] || [];
        for (q = 0; q < ch.length; q++) {
          if ((depth[ch[q]] === undefined || depth[ch[q]] < d0 + 1) && d0 + 1 <= found.length) {
            depth[ch[q]] = d0 + 1; cnt += 1;
          }
        }
      }
      if (cnt === 0) { break; }
    }
    for (c = 0; c < found.length; c++) {
      rows.push({ c: found[c], d: (depth[String(found[c].id)] === undefined ? 0 : depth[String(found[c].id)]), i: c });
    }
    rows.sort(function (a, b) { return (b.d - a.d) || (a.i - b.i); });
    for (c = 0; c < rows.length; c++) { rows[c] = rows[c].c; }
    return rows;
  }
  function fitAll() {
    var order = depthOrder(), oi, plan, ow, oh, L, T, nw, nh, dx, dy, insts, q, label, kidFix;
    for (oi = 0; oi < order.length; oi++) {
      comp = order[oi];
      ow = comp.width; oh = comp.height;
      try { label = String(comp.name); } catch (e0) { label = "?"; }
      // Only the builder can register a generated and already fitted tile.
      // Unknown user effects still go through instanceEdgeSafe.
      var tile = builtTiles[String(comp.id)];
      if (nativeRoot && tile && ow === tile.side && oh === tile.side) {
        tileCount++;
        fitLog.push(label+"|"+tile.before+"x"+tile.before+"|"+ow+"x"+oh+"|tile pitch="+tile.pitch);
        continue;
      }
      try { plan = planFit(comp); } catch (eP) { plan = { ok: false, why: "error " + psdFitErr(eP) }; }
      if (!plan.ok) {
        delete contentBoxes[String(comp.id)];
        delete collapsedBoxes[String(comp.id)];
        skipped += 1;
        if (plan.why === "expr") { nSkExpr += 1; }
        fitLog.push(label + "|" + ow + "x" + oh + "|skip:" + plan.why);
        continue;
      }
      L = plan.rect[0]; T = plan.rect[1];
      nw = plan.rect[2] - L; nh = plan.rect[3] - T;
      if (nw === ow && nh === oh && L === 0 && T === 0) {
        nSame += 1;
        fitLog.push(label + "|" + ow + "x" + oh + "|same");
        continue;
      }
      dx = -L; dy = -T;
      /* everything that depends on the OLD frame is read before the write */
      insts = instancesOf(comp);
      kidFix = childFixups(insts);
      if (!fitContents(comp, dx, dy)) { nofit += 1; }
      comp.width = nw;
      comp.height = nh;
      for (q = 0; q < insts.length; q++) {
        if (!shiftBy(insts[q].prop, insts[q].cap, dx, dy)) { nofit += 1; }
      }
      moveMasks(plan.masks,dx,dy);
      for (q=0;q<plan.patterns.length;q++) {
        var pat=plan.patterns[q];
        pat.prop.setValue([pat.value[0]+L,pat.value[1]+T]);
      }
      applyChildFixups(kidFix, dx, dy);
      nCrop += 1;
      nSize += 1;
      shrinkSum += (1 - (nw * nh) / (ow * oh)) * 100;
      fitLog.push(label + "|" + ow + "x" + oh + "|" + nw + "x" + nh + "|at " + L + "," + T);
    }
  }

  try {
    if (typeof app === "undefined" || !app.project) { return "ERR_NO_PROJECT|"; }
    proj = app.project;
    if (mode !== "match" && mode !== "fit" && mode !== "list") { return "ERR_BAD_ARG|sizeMode"; }
    if (pad !== pad || pad === Infinity || pad === -Infinity) { return "ERR_BAD_ARG|" + (activeTarget ? "padding" : "margin"); }
    if (activeTarget) {
      if (pad < 0 || pad > 10000 || Math.round(pad) !== pad) { return "ERR_BAD_ARG|padding"; }
    } else {
      pad = Math.round(pad);
      if (pad < 0) { pad = 0; }
      if (nativeRoot && pad > 10000) { return "ERR_BAD_ARG|margin"; }
      if (!nativeRoot && pad > 200) { pad = 200; }
    }
    if (!listMode && !wantSize && !wantFps && !wantTime) { return "ERR_NO_FLAG|"; }
    if (fitMode && typeof hints === "string" && hints.length > 0) { parseHints(hints); }

    if (activeTarget) {
      found = [activeTarget];
      if (listMode) { return listFootage(); }
      if (activeTarget.pixelAspect && activeTarget.pixelAspect !== 1) { return "ERR_UNSUPPORTED|pixel-aspect"; }
      activePlan = planFit(activeTarget);
      if (!activePlan.ok) {
        return activePlan.why === "empty" ? "ERR_EMPTY|" : "ERR_UNSUPPORTED|" + activePlan.why;
      }
      var rect = activePlan.rect;
      var fitWidth = rect[2] - rect[0], fitHeight = rect[3] - rect[1];
      if (fitWidth > 30000 || fitHeight > 30000) { return "ERR_UNSUPPORTED|size-limit"; }
      if (rect[0] === 0 && rect[1] === 0 && fitWidth === activeTarget.width && fitHeight === activeTarget.height) {
        return "OK_SAME|width=" + fitWidth + "|height=" + fitHeight;
      }
      try { prepareActiveFit(activeTarget, activePlan); }
      catch (eA) { return "ERR_UNSUPPORTED|" + psdFitErr(eA); }
    } else {
      it = nativeRoot ? { comp: nativeRoot } : selectedComp();
      if (it.other) {
        try { return "ERR_NOT_COMP|" + String(it.other.name); }
        catch (e2) { return "ERR_NOT_COMP|"; }
      }
      if (!it.comp) { return "ERR_NO_SELECTION|"; }
      base = it.comp;

      /* Descendants only: walk the pre-comp layers, first level first (BFS),
         de-duplicated by id so a comp referenced twice is synced once and a
         cycle back to an ancestor can never loop forever. */
      queue.push(base);
      seen[String(base.id)] = true;   /* the reference comp is never a target */
      found = [];
      while (queue.length > 0) {
        comp = queue.shift();
        n = 0;
        try { n = comp.numLayers; } catch (e4) { n = 0; }
        for (i = 1; i <= n; i++) {
          layer = null;
          try { layer = comp.layer(i); } catch (e5) { layer = null; }
          if (!layer) { continue; }
          src = null;
          try { src = layer.source; } catch (e6) { src = null; }
          if (!src || !(src instanceof CompItem)) { continue; }
          kid = String(src.id);
          if (!holders[kid]) { holders[kid] = []; }
          holders[kid].push(layer);
          if (!kids[String(comp.id)]) { kids[String(comp.id)] = []; }
          kids[String(comp.id)].push(kid);
          if (seen[kid]) { continue; }
          seen[kid] = true;
          found.push(src);
          queue.push(src);
        }
      }
      if (found.length === 0) { return "ERR_NOTHING_TO_SYNC|"; }
      if (listMode) { return listFootage(); }

      /* @sync:ext count references to the synced comps from comps outside the set */
      for (i = 0; i < found.length; i++) {
        var us = [], uu, uk, ul;
        try { us = found[i].usedIn; } catch (eX) { us = []; }
        if (!us) { us = []; }
        for (uu = 0; uu < us.length; uu++) {
          if (seen[String(us[uu].id)]) { continue; }
          for (uk = 1; uk <= us[uu].numLayers; uk++) {
            try {
              ul = us[uu].layer(uk);
              if (ul.source && ul.source.id === found[i].id) { ext += 1; }
            } catch (eY) {}
          }
        }
      }
    }

    /* @sync:guard one try/finally for every write below */
    try { app.beginUndoGroup(activeTarget ? "PSD panel: fit active comp" : "PSD panel: sync sub-comps"); undoOpen = true; }
    catch (e7) { if (activeTarget) { throw e7; } undoOpen = false; }

    if (activeTarget) { return applyActiveFit(activeTarget, activePlan); }

    n = found.length;
    /* @sync:fit crop every descendant, deepest first (outer comps then see the
       already cropped size of the inner ones) */
    if (wantSize && fitMode) { fitAll(); }
    for (i = 0; i < n; i++) {
      comp = found[i];
      /* @sync:flag size */
      if (wantSize && !fitMode) {
        if (comp.width !== base.width || comp.height !== base.height) {
          var ow = comp.width, oh = comp.height;
          /* whole pixels only: a half-pixel shift (odd size change) would make
             AE resample the child's footage (measured: max 15/255 blur) */
          var sdx = Math.floor((base.width - ow) / 2), sdy = Math.floor((base.height - oh) / 2);
          /* everything that depends on the OLD frame is read before the write */
          var insts = instancesOf(comp);
          var kidFix = childFixups(insts);
          if (!fitContents(comp, sdx, sdy)) { nofit += 1; }
          comp.width = base.width;
          comp.height = base.height;
          nSize += 1;
          var q;
          for (q = 0; q < insts.length; q++) {
            if (!shiftBy(insts[q].prop, insts[q].cap, sdx, sdy)) { nofit += 1; }
          }
          applyChildFixups(kidFix, sdx, sdy);
        }
      }
      /* @sync:flag fps */
      if (wantFps) {
        if (comp.frameRate !== base.frameRate) {
          comp.frameRate = base.frameRate;
          nFps += 1;
        }
      }
      /* @sync:flag time */
      if (wantTime) {
        /* Duration first, then start time. AE snaps duration to a whole
           number of frames of the comp's own frame rate, so after a frame
           rate change the value differs from the naive copy - still correct:
           it is the closest legal value. */
        var durChanged = false, startChanged = false;
        var target = base.duration, start = base.displayStartTime;
        try {
          if (Math.abs(comp.duration - target) > 1e-9) { comp.duration = target; durChanged = true; }
        } catch (e8) { skipped += 1; }
        try {
          if (Math.abs(comp.displayStartTime - start) > 1e-9) { comp.displayStartTime = start; startChanged = true; }
        } catch (e9) { skipped += 1; }
        if (durChanged || startChanged) { nTime += 1; }
      }
    }

    psdSyncSubComps.lastLog = fitLog.join("\n");
    return "OK|comps=" + n + "|size=" + nSize + "|fps=" + nFps +
           "|time=" + nTime + "|skipped=" + skipped + "|nofit=" + nofit + "|ext=" + ext +
           (nativeRoot && fitMode ? "|tiles=" + tileCount : "") +
           (fitMode && wantSize ? "|crop=" + nCrop + "|same=" + nSame + "|skexpr=" + nSkExpr +
            "|shrink=" + (nCrop > 0 ? Math.round(shrinkSum / nCrop) : 0) : "");
  } catch (e) {
    return "ERR|" + psdFitErr(e);
  } finally {
    if (undoOpen) {
      try { app.endUndoGroup(); } catch (e10) {}
    }
  }
}
