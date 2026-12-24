/* PSD panel - opaque pixel box of a PNG file (pure JS + node zlib).
 *
 * psdPngAlphaBox(buffer) -> { w, h, l, t, r, b } where [l,t,r,b) is the box of
 * every pixel whose alpha is above 0 (r <= l means "nothing visible"), or
 * null when the file cannot be measured (interlaced, unknown layout, damaged).
 * null always means "treat the picture as fully opaque", the safe direction.
 * A PNG without any alpha channel is fully opaque: the whole picture. */
(function () {
  'use strict';
  function zlibOf() {
    try {
      if (typeof require === 'function') { return require('zlib'); }
      if (typeof window !== 'undefined' && window.cep_node && window.cep_node.require) {
        return window.cep_node.require('zlib');
      }
    } catch (e) {}
    return null;
  }
  function psdPngAlphaBox(buf) {
    var zlib = zlibOf();
    if (!zlib || !buf || buf.length < 33) { return null; }
    var sig = [137, 80, 78, 71, 13, 10, 26, 10], i;
    for (i = 0; i < 8; i++) { if (buf[i] !== sig[i]) { return null; } }
    var pos = 8, w = 0, h = 0, depth = 0, ctype = -1, inter = 0, idat = [], trns = null, len, type;
    while (pos + 8 <= buf.length) {
      len = buf.readUInt32BE(pos);
      type = buf.toString('latin1', pos + 4, pos + 8);
      if (pos + 12 + len > buf.length) { return null; }
      if (type === 'IHDR') {
        w = buf.readUInt32BE(pos + 8); h = buf.readUInt32BE(pos + 12);
        depth = buf[pos + 16]; ctype = buf[pos + 17]; inter = buf[pos + 20];
      } else if (type === 'tRNS') {
        trns = buf.slice(pos + 8, pos + 8 + len);
      } else if (type === 'IDAT') {
        idat.push(buf.slice(pos + 8, pos + 8 + len));
      } else if (type === 'IEND') { break; }
      pos += 12 + len;
    }
    if (!(w > 0) || !(h > 0) || inter !== 0) { return null; }
    var hasAlpha = (ctype === 4 || ctype === 6);
    if (ctype === 3) {
      if (!trns) { return { w: w, h: h, l: 0, t: 0, r: w, b: h }; }
    } else if (!hasAlpha) {
      if (ctype === 0 || ctype === 2) {
        if (!trns) { return { w: w, h: h, l: 0, t: 0, r: w, b: h }; }
        return null;               /* colour-key transparency: not measured */
      }
      return null;
    }
    var chans = ctype === 6 ? 4 : (ctype === 4 ? 2 : 1);
    var bpp = Math.max(1, (chans * depth) >> 3);   /* bytes per pixel, >= 1 */
    var rowBytes = (w * chans * depth + 7) >> 3;
    var raw;
    try { raw = zlib.inflateSync(Buffer.concat(idat)); } catch (e1) { return null; }
    if (raw.length < (rowBytes + 1) * h) { return null; }
    var prev = Buffer.alloc(rowBytes), cur = Buffer.alloc(rowBytes), y, x, k, f, a, b, c, p, pa, pb, pc;
    var l = w, t = h, r = 0, bt = 0, off = 0, alpha;
    for (y = 0; y < h; y++) {
      f = raw[off++];
      for (x = 0; x < rowBytes; x++) {
        a = x >= bpp ? cur[x - bpp] : 0; b = prev[x]; c = x >= bpp ? prev[x - bpp] : 0;
        k = raw[off + x];
        if (f === 0) { p = 0; }
        else if (f === 1) { p = a; }
        else if (f === 2) { p = b; }
        else if (f === 3) { p = (a + b) >> 1; }
        else if (f === 4) {
          p = a + b - c; pa = Math.abs(p - a); pb = Math.abs(p - b); pc = Math.abs(p - c);
          p = (pa <= pb && pa <= pc) ? a : (pb <= pc ? b : c);
        } else { return null; }
        cur[x] = (k + p) & 255;
      }
      off += rowBytes;
      for (x = 0; x < w; x++) {
        if (ctype === 6) { alpha = depth === 8 ? cur[x * 4 + 3] : (cur[x * 8 + 6] | cur[x * 8 + 7]); }
        else if (ctype === 4) { alpha = depth === 8 ? cur[x * 2 + 1] : (cur[x * 4 + 2] | cur[x * 4 + 3]); }
        else {                                     /* palette + tRNS */
          if (depth === 8) { k = cur[x]; }
          else { k = (cur[(x * depth) >> 3] >> (8 - depth - ((x * depth) & 7))) & ((1 << depth) - 1); }
          alpha = k < trns.length ? trns[k] : 255;
        }
        if (alpha > 0) {
          if (x < l) { l = x; }
          if (x + 1 > r) { r = x + 1; }
          if (y < t) { t = y; }
          bt = y + 1;
        }
      }
      p = prev; prev = cur; cur = p;
    }
    if (r <= l) { return { w: w, h: h, l: 0, t: 0, r: 0, b: 0 }; }
    return { w: w, h: h, l: l, t: t, r: r, b: bt };
  }
  if (typeof module !== 'undefined' && module.exports) { module.exports = psdPngAlphaBox; }
  if (typeof window !== 'undefined') { window.psdPngAlphaBox = psdPngAlphaBox; }
}());
