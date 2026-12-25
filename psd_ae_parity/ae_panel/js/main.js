/* PSD 还原 - CEP panel controller.
 *
 * The panel lives INSIDE After Effects, but does no rendering here.
 * It spawns an external session worker and reads a flat KEY=VALUE state
 * file. The worker owns the CLI, which owns an isolated AfterFX -m -noui
 * instance that only WRITES a new .aep. The explicit import and composition
 * tools operate in the already-open GUI project through CEP.
 *
 * No CSInterface.js / no third-party code: CEP's --mixed-context exposes
 * Node's require() directly in the page.
 */
(function () {
  'use strict';
  var cfg = window.PSP || {};
  var fs = null, cp = null;
  try {
    if (typeof require === 'function') {
      fs = require('fs');
      cp = require('child_process');
    } else if (window.cep_node && window.cep_node.require) {
      fs = window.cep_node.require('fs');
      cp = window.cep_node.require('child_process');
    }
  } catch (e) { fs = null; cp = null; }

  function $(id) { return document.getElementById(id); }
  var psdPath = null, running = false, importing = false, syncing = false;
  var fittingActive = false, labeling = false, imported = false;
  var timer = null, worker = null;
  var depth16 = false;
  var lastAep = '', lastReport = '', lastLog = '';

  // Read only the CEP host theme. Opening the panel never calls AE scripting.
  function followPanelColor() {
    var cep = window.__adobe_cep__;
    if (!cep || !cep.getHostEnvironment) { return; }
    try {
      var skin = JSON.parse(cep.getHostEnvironment()).appSkinInfo;
      var c = skin.panelBackgroundColor.color;
      var value = Math.round((c.red + c.green + c.blue) / 3);
      if (value >= 12 && value <= 68) {
        var style = document.documentElement.style;
        function shade(name, level) {
          style.setProperty(name, 'rgb(' + [level, level, level].join(',') + ')');
        }
        shade('--panel', value);
        shade('--well', Math.max(8, value - 10));
        shade('--control', value + 20);
        shade('--line', value + 34);
        shade('--hover', value + 36);
      }
    } catch (ignored) {}
  }
  followPanelColor();
  try {
    if (window.__adobe_cep__ && window.__adobe_cep__.addEventListener) {
      window.__adobe_cep__.addEventListener('com.adobe.csxs.events.ThemeColorChanged', followPanelColor);
    }
  } catch (ignored) {}

  function say(text, kind) {
    $('progress').textContent = text || '';
    $('progress').setAttribute('data-kind', kind || '');
  }

  function readState() {
    if (!fs || !cfg.statePath) { return {}; }
    try {
      var out = {};
      fs.readFileSync(cfg.statePath, 'utf8').split(/\r?\n/).forEach(function (line) {
        var p = line.indexOf('=');
        if (p > 0) { out[line.slice(0, p)] = line.slice(p + 1); }
      });
      return out;
    } catch (e) { return {}; }
  }

  function openLocal(p) {
    if (!p || !cp) { return; }
    try {
      var child = cp.spawn('notepad.exe', [p],
                           { detached: true, stdio: 'ignore', shell: false });
      child.on('error', function () { $('next').textContent = '无法打开报告，请检查文件位置。'; });
      if (child && child.unref) { child.unref(); }
    } catch (e) {}
  }

  /* ---- 导入工程：把做好的 .aep 放进用户此刻已打开的 AE 工程 -------------
   * 16 位源在导入前核对工程位深，不新建、不打开、不保存、不关闭任何工程。 */
  function stripExt(name) { return String(name || '').replace(/\.[^.\\\/]*$/, ''); }

  /* 只放 ASCII，其余转成 \uXXXX，传给 AE 时不会被编码搞坏 */
  function jsxString(v) {
    var s = JSON.stringify(String(v == null ? '' : v));
    return s.replace(/[\u007f-\uffff]/g, function (c) {
      return '\\u' + ('0000' + c.charCodeAt(0).toString(16)).slice(-4);
    });
  }

  function jsxPath() {
    var p = decodeURI(String(window.location.pathname || ''));
    if (/^\/[A-Za-z]:/.test(p)) { p = p.slice(1); }
    return cutDir(p, true) + 'jsx/import_aep.jsx';
  }

  function importMessage(r) {
    var parts = String(r || '').split('|');
    var code = parts[0];
    if (code === 'OK') {
      return { ok: true,
               say: '已导入当前工程',
               next: '在 AE 项目面板根目录打开主合成，素材位于「' + parts[1] + '」。' };
    }
    if (code === 'OK_UNNAMED') {
      return { ok: true,
               say: '已导入当前工程',
               next: '请在 AE 项目面板根目录或导入文件夹内查看主合成。' };
    }
    if (code === 'ERR_NO_PROJECT') {
      return { ok: false, say: '当前没有打开的 AE 工程',
               next: '请新建或打开一个工程，再点「导入工程」。' };
    }
    if (code === 'ERR_NO_FILE') {
      return { ok: false, say: '找不到转换生成的工程',
               next: '请重新转换。' };
    }
    return { ok: false, say: 'AE 导入失败',
             next: '确认 AE 没有弹着对话框，再点一次「导入工程」。' +
                   (parts[1] ? '（AE 说：' + parts.slice(1).join('|') + '）' : '') };
  }

  function importIntoCurrentProject() {
    try {
      if (!lastAep || running || importing || imported) { return; }
      var host = window.__adobe_cep__;
      if (!host || typeof host.evalScript !== 'function') {
        say('未连接到 AE', 'error');
        $('next').textContent = '请在 AE 的「PSD 还原」面板中导入。';
        return;
      }
      var code;
      try { code = fs.readFileSync(jsxPath(), 'utf8'); }
      catch (e) {
        say('找不到导入脚本', 'error');
        $('next').textContent = '重新运行「装在AE面板.bat」安装一次，再重启 AE。';
        return;
      }
      var stem = stripExt(String(psdPath || lastAep).replace(/^.*[\\/]/, ''));
      var marker = cutDir(cfg.statePath, true) + 'import.json';
      var at, snapshot, notice;
      var call = code + '\npsdImportTracked(' + jsxString(lastAep) + ',' + jsxString(stem) + ');';
      importing = true;
      refreshConversionControls();
      $('next').textContent = '';
      function stop(message) {
        importing = false;
        refreshConversionControls();
        say(message);
      }
      function submit(change) {
        try {
          if (snapshot) {
            $('depthChoice').hidden = true;
            $('working').hidden = false;
            call = code + '\npsdDepthImport(' + jsxString(lastAep) + ',' + jsxString(stem) +
              ',' + jsxString(snapshot) + ',' + (change ? 'true' : 'false') + ');';
          }
          at = Date.now();
          fs.writeFileSync(marker, JSON.stringify({ status: 'pending', at: at }), 'utf8');
          say('正在导入当前工程…');
          host.evalScript(call, finishImport);
        } catch (e) { stop('未能完成导入，请检查当前工程。'); }
      }
      function selectDepth(value) {
        snapshot = String(value || '');
        var parts = snapshot.split('|');
        if (!/^DEPTH\|(8|16|32)\|(empty|busy)\|/.test(snapshot)) {
          stop('无法读取工程位深，请检查当前工程后重试。');
          return;
        }
        if (parts[1] !== '8' || parts[2] === 'empty') {
          submit(parts[1] === '8');
          return;
        }
        say('请选择导入位深');
        $('working').hidden = true;
        $('depthChoice').hidden = false;
        $('depthSwitch').onclick = function () { submit(true); };
        $('depthKeep').onclick = function () { submit(false); };
        $('depthCancel').onclick = function () {
          $('depthChoice').hidden = true;
          stop('已取消导入，当前工程未改动。');
        };
      }
      function finishImport(r) {
        if (snapshot) {
          var fields = String(r || '').split('|');
          notice = fields.shift();
          r = fields.join('|');
        }
        var reply = String(r || ''), split = reply.indexOf('|');
        var prefix = split < 0 ? '?' : reply.slice(0, split);
        var m = importMessage(reply.slice(split + 1));
        imported = m.ok;
        try {
          if (m.ok && prefix !== '?') {
            fs.writeFileSync(marker, JSON.stringify({ status: 'imported', at: at, file: decodeURIComponent(prefix) }), 'utf8');
          } else if (/^ERR_/.test(reply.slice(split + 1))) {
            fs.unlinkSync(marker);
          }
        } catch (ignored) {} // Unknown import state keeps the whole folder.
        say(m.say, m.ok ? 'success' : 'error');
        var notes = {
          switched: '当前工程已切换到 16 位深度（16 bpc）。',
          '32': '当前工程为更高精度的 32 位，已保留。',
          '8': '当前工程仍为 8 位。',
          changed: '当前工程已变化，请重新导入。',
          rollback_failed: '位深未能恢复，请检查当前工程设置。'
        };
        $('next').textContent = (notes[notice] || '') + m.next;
        importing = false;
        refreshConversionControls();
      }
      if (depth16) {
        say('正在检查当前工程位深…');
        host.evalScript(code + '\npsdDepthSnapshot();', selectDepth);
      }
      else { submit(false); }
    } catch (e) {
      say('未能完成导入', 'error');
      importing = false;
      refreshConversionControls();
    }
  }

  /* ---- 同步子合成：把选中合成下面的子合成改成和它一样 -------------------
   * 只执行 jsx/sync_subcomps.jsx 的 psdSyncSubComps()：只改尺寸 / 帧率 /
   * 持续时间+起始时间，不新建、不打开、不保存、不关闭任何工程。
   * 三项分别勾选，勾哪项改哪项；一项不勾时按钮就是灰的。 */
  function anySyncFlag() {
    try {
      return !!($('syncSize').checked || $('syncFps').checked ||
                $('syncTime').checked);
    } catch (e) { return false; }
  }

  function refreshSyncButton() {
    try {
      $('syncSub').disabled = syncing || fittingActive || labeling || !anySyncFlag();
      $('labelLinks').disabled = syncing || fittingActive || labeling || importing;
      $('fitActive').disabled = syncing || fittingActive || labeling;
      $('activeFitPadding').disabled = fittingActive;
    } catch (e) {}
    try {
      /* the crop options only matter when the size box is ticked */
      var sizeOn = !!$('syncSize').checked, fit = !!$('sizeFit').checked;
      $('sizeMatch').disabled = !sizeOn;
      $('sizeFit').disabled = !sizeOn;
      $('syncMargin').disabled = !(sizeOn && fit);
      $('sizeOpts').hidden = !sizeOn;
      $('syncMarginRow').hidden = !(sizeOn && fit);
    } catch (e2) {}
  }

  /* "fit" or "match"; anything else counts as the old behaviour */
  function sizeModeNow() {
    try { return $('sizeFit').checked ? 'fit' : 'match'; } catch (e) { return 'match'; }
  }
  /* 0..200, whole pixels; empty / junk / negative -> 0 */
  function marginNow() {
    var v = 0;
    try { v = parseInt($('syncMargin').value, 10); } catch (e) { v = 0; }
    if (!(v >= 0)) { v = 0; }
    if (v > 200) { v = 200; }
    return v;
  }
  /* a JS string literal that is safe inside evalScript (ASCII only) */
  function jsLit(text) {
    var s = JSON.stringify(String(text)), out = '', i, c;
    for (i = 0; i < s.length; i++) {
      c = s.charCodeAt(i);
      out += c < 128 ? s.charAt(i) : '\\u' + ('0000' + c.toString(16)).slice(-4);
    }
    return out;
  }
  /* "path>w,h,l,t,r,b|..." for the PNG files the sub-comps use (opaque pixel
     box, measured here because AE scripts cannot read pixels) */
  function pngHints(paths) {
    var rows = [], i, buf, box;
    if (!fs || typeof window.psdPngAlphaBox !== 'function') { return ''; }
    for (i = 0; i < paths.length && i < 400; i++) {
      try {
        buf = fs.readFileSync(paths[i]);
        box = window.psdPngAlphaBox(buf);
        if (box) { rows.push(paths[i] + '>' + [box.w, box.h, box.l, box.t, box.r, box.b].join(',')); }
      } catch (e) {}
    }
    return rows.join('|');
  }

  function syncPath() {
    var p = decodeURI(String(window.location.pathname || ''));
    if (/^\/[A-Za-z]:/.test(p)) { p = p.slice(1); }
    return cutDir(p, true) + 'jsx/sync_subcomps.jsx';
  }

  function labelCurrentComp() {
    if (syncing || fittingActive || labeling || importing) { return; }
    var out = $('labelResult'), host = window.__adobe_cep__;
    function finish(reply) {
      labeling = false;
      refreshSyncButton();
      var fields = String(reply || '').split('|'), msg;
      if (fields[0] === 'NO_COMP') { msg = '请先打开一个合成。'; }
      else if (fields[0] !== 'OK' || fields.length !== 6) { msg = '未能标记，请检查 AE 连接。'; }
      else {
        msg = +fields[1] ? fields[1] + ' 组 · ' + fields[2] + ' 层' : '当前合成没有可标记的关联组';
        if (+fields[1] && !+fields[3]) { msg += '，已同色'; }
        if (+fields[4]) { msg += '，跳过 ' + fields[4] + ' 组'; }
        if (+fields[5]) { msg += '，部分组共用颜色'; }
        msg += +fields[3] ? '。Ctrl+Z 撤销。' : '。';
      }
      out.textContent = msg;
    }
    try {
      labeling = true;
      refreshSyncButton();
      var code = fs.readFileSync(siblingOf(syncPath(), 'label_links.jsx'), 'utf8');
      host.evalScript(code + '\npsdLabelActiveComp();', finish);
    } catch (e) { finish('ERROR'); }
  }

  function activeFitOut(text, kind) {
    $('activeFitResult').textContent = text;
    $('activeFitResult').setAttribute('data-kind', kind || '');
  }

  function finishActiveFit(result) {
    fittingActive = false;
    refreshSyncButton();
    var parts = String(result || '').split('|');
    var code = parts[0];
    var dimensions = /^OK(?:_SAME)?\|width=(\d+)\|height=(\d+)(?:\||$)/.exec(result);
    if (dimensions) {
      var size = dimensions[1] + ' × ' + dimensions[2] + ' px';
      activeFitOut(code === 'OK' ? '当前合成已调整为 ' + size + '。按 Ctrl+Z 可撤销。'
                                 : '当前合成已符合目标尺寸 ' + size + '。', 'success');
      return;
    }
    var messages = {
      ERR_NO_PROJECT: '请先在 AE 中打开一个工程。',
      ERR_NO_ACTIVE_COMP: '请在 AE 中打开要调整的合成后重试。',
      ERR_BAD_ARG: '四边留白请填 0 到 10000 之间的整数。',
      ERR_EMPTY: '当前合成没有可用于计算尺寸的可见内容。',
      ERR_UNSUPPORTED: '无法安全调整当前合成的尺寸或它在其他合成中的位置。',
      ERR_ROLLBACK: 'AE 未能恢复所有改动。请按 Ctrl+Z 撤销这次调整。'
    };
    var reasons = {
      clipped: '部分内容超出当前合成边界，调整尺寸可能会露出原来被裁掉的内容。',
      locked: '需要调整的图层已锁定。',
      '3d': '合成或父级引用含 3D 图层，无法安全补偿位置。',
      expr: '有图层的变换受表达式控制，无法安全补偿位置。',
      anim: '动画范围过大或包含不支持的关键帧，无法确定内容边界。',
      edgefx: '父级引用的效果可能随画幅变化，已保留原尺寸。',
      fx: '有影响内容范围的效果无法测量，已保留原尺寸。',
      mask: '无法安全移动父级引用上的蒙版，已保留原尺寸。',
      collapse: '折叠变换的子合成含复杂蒙版或覆盖属性，无法安全测量。',
      'pixel-aspect': '合成与素材的像素长宽比不支持安全补偿。',
      'size-limit': '加上留白后的尺寸超出 AE 支持的范围。'
    };
    if (code === 'ERR_UNSUPPORTED' && reasons[parts[1]]) {
      activeFitOut(reasons[parts[1]], 'error');
      return;
    }
    activeFitOut(messages[code] || 'AE 未能完成当前合成自适应。', 'error');
  }

  function fitActiveComp() {
    if (fittingActive || syncing) { return; }
    var padding = $('activeFitPadding');
    if (!padding.validity.valid || !/^\d+$/.test(padding.value)) {
      activeFitOut('四边留白请填 0 到 10000 之间的整数。', 'error');
      padding.focus();
      return;
    }
    var host = window.__adobe_cep__;
    if (!host || typeof host.evalScript !== 'function') {
      activeFitOut('未连接到 AE。', 'error');
      return;
    }
    var code;
    try { code = fs.readFileSync(syncPath(), 'utf8') + '\n'; }
    catch (e) {
      activeFitOut('找不到自适应脚本。请重新安装面板并重启 AE。', 'error');
      return;
    }
    var amount = Number(padding.value);
    fittingActive = true;
    refreshSyncButton();
    activeFitOut('正在计算当前合成的内容范围…');
    try {
      host.evalScript(code + 'psdListActiveFitFootage();', function (result) {
        var parts = String(result || '').split('|');
        if (parts[0] !== 'OK_LIST' || !/^\d+$/.test(parts[1] || '')) {
          finishActiveFit(result);
          return;
        }
        var hints = pngHints(parts.slice(2).filter(function (path) { return path; }));
        try {
          host.evalScript(code + 'psdFitActiveComp(' + amount + ',' + jsLit(hints) + ',' +
                          Number(parts[1]) + ');', finishActiveFit);
        } catch (e1) { finishActiveFit('ERR'); }
      });
    } catch (e2) { finishActiveFit('ERR'); }
  }

  function syncMessage(r, on) {
    var parts = String(r || '').split('|');
    var code = parts[0];
    if (code === 'OK') {
      var k = {};
      for (var i = 1; i < parts.length; i++) {
        var eq = parts[i].indexOf('=');
        if (eq > 0) { k[parts[i].slice(0, eq)] = parts[i].slice(eq + 1); }
      }
      var done = [], fitMode = !!(on && on.size && on.mode === 'fit');
      if (fitMode) {
        var crop = parseInt(k.crop || '0', 10);
        if (crop > 0) { done.push('裁剪了 ' + crop + ' 个子合成（平均缩小 ' + (k.shrink || '0') + '%）'); }
      } else if (k.size && k.size !== '0') { done.push('尺寸 ' + k.size + ' 个'); }
      if (k.fps && k.fps !== '0') { done.push('帧率 ' + k.fps + ' 个'); }
      if (k.time && k.time !== '0') { done.push('时间 ' + k.time + ' 个'); }
      var total = parseInt(k.comps || '0', 10);
      var text = done.length ? done.join('，') : '已检查 ' + total + ' 个子合成，未改动。';
      var next = '';
      if (fitMode) {
        var sk = parseInt(k.skipped || '0', 10), se = parseInt(k.skexpr || '0', 10), sm = parseInt(k.same || '0', 10);
        if (se > 0) { next += '有 ' + se + ' 个合成含表达式，没有裁。'; }
        if (sk - se > 0) { next += '有 ' + (sk - se) + ' 个合成没裁，无法确认内容范围。'; }
        if (sm > 0 && done.length) { next += sm + ' 个已符合尺寸。'; }
      }
      if (parseInt(k.nofit || '0', 10) > 0) {
        next += '有 ' + k.nofit + ' 处位置或锚点未对齐，请检查画面。';
      }
      if (done.length || parseInt(k.nofit || '0', 10)) { next += '按 Ctrl+Z 可撤销。'; }
      var warn = '';
      var ext = parseInt(k.ext || '0', 10);
      if (on && (on.fps || on.time) && ext > 0) {
        warn = '所选范围外有 ' + ext + ' 处也引用了这些子合成，帧率或时间变化会影响它们。';
      }
      return { ok: true, say: text, next: next, warn: warn };
    }
    if (code === 'ERR_NO_SELECTION') {
      return { ok: false, say: '请先在 AE 项目面板或时间轴中选一个合成。', next: '' };
    }
    if (code === 'ERR_NOT_COMP') {
      return { ok: false, say: '你选中的东西不是合成，我没动',
               next: '先选中一个合成（不是素材、不是文件夹）当样板，再点一次。' };
    }
    if (code === 'ERR_NOTHING_TO_SYNC') {
      return { ok: false, say: '这个合成下面没有子合成，没什么可同步的',
               next: '换成那个套着别的合成的外层合成，再点一次。' };
    }
    if (code === 'ERR_NO_FLAG') {
      return { ok: false, say: '三项都没勾，我没动',
               next: '勾上「尺寸」「帧率」「时间」里的至少一项，再点。' };
    }
    if (code === 'ERR_BAD_ARG') {
      return { ok: false, say: '尺寸方式或边距填得不对，我没动',
               next: '边距请填 0 到 200 之间的整数，再点一次。' };
    }
    if (code === 'ERR_NO_PROJECT') {
      return { ok: false, say: '现在 AE 里没有打开的工程，我没动',
               next: '先在 AE 里打开一个工程，再点。' };
    }
    return { ok: false, say: 'AE 没能改完，你的工程可能只改了一部分',
             next: '按 Ctrl+Z 撤销这一步，然后确认 AE 没有弹着对话框再点一次。' +
                   (parts[1] ? '（AE 说：' + parts.slice(1).join('|') + '）' : '') };
  }

  /* Sync output belongs to the current-project tool. */
  function syncOut(text, next, warn) {
    try {
      $('syncWarn').textContent = warn || '';
      $('syncResult').textContent = (text || '') + (next ? '\n' + next : '');
    } catch (e) {}
  }

  function syncSubComps() {
    if (syncing || fittingActive) { return; }
    try {
      if (!anySyncFlag()) {
        syncOut('请至少勾选一项。');
        refreshSyncButton();
        return;
      }
      var on = { size: false, fps: false, time: false, mode: 'match', margin: 0 };
      try {
        on.size = !!$('syncSize').checked;
        on.fps = !!$('syncFps').checked;
        on.time = !!$('syncTime').checked;
      } catch (e0) {}
      on.mode = sizeModeNow();
      on.margin = marginNow();
      var host = window.__adobe_cep__;
      if (!host || typeof host.evalScript !== 'function') {
        syncOut('未连接到 AE。');
        return;
      }
      var code;
      try { code = fs.readFileSync(syncPath(), 'utf8'); }
      catch (e1) {
        syncOut('找不到同步脚本。', '请重新安装面板并重启 AE。');
        return;
      }
      var flags = (on.size ? 'true' : 'false') + ',' + (on.fps ? 'true' : 'false') + ',' +
                  (on.time ? 'true' : 'false');
      var finish = function (r) {
        var m = syncMessage(r, on);
        syncOut(m.say, m.next, m.warn);
        syncing = false;
        refreshSyncButton();
      };
      syncing = true;
      refreshSyncButton();
      syncOut('正在同步子合成…');
      if (on.size && on.mode === 'fit') {
        /* step 1 (read only): which PNG files do the sub-comps use? measure them here */
        host.evalScript(code + '\npsdSyncSubComps(false,false,false,"list",0,"");', function (lr) {
          var hints = '', parts = String(lr || '').split('|');
          if (parts[0] === 'OK_LIST') { hints = pngHints(parts.slice(1).filter(function (x) { return x; })); }
          else if (String(lr || '').indexOf('ERR') === 0) { finish(lr); return; }
          host.evalScript(code + '\npsdSyncSubComps(' + flags + ',"fit",' + on.margin + ',' + jsLit(hints) + ');', finish);
        });
        return;
      }
      host.evalScript(code + '\npsdSyncSubComps(' + flags + ',"match",0,"");', finish);
    } catch (e) {
      syncOut('未能完成同步。', '工程可能已经部分修改。按 Ctrl+Z 撤销。');
      syncing = false;
      refreshSyncButton();
    }
  }

  function refreshConversionControls() {
    var busy = running || importing;
    var ready = !busy && !!lastAep && !imported;
    $('labelLinks').disabled = syncing || fittingActive || labeling || importing;
    $('working').hidden = !busy;
    ['modeEnhance', 'modeRebuild', 'modeNative'].forEach(function (id) { $(id).disabled = busy; });
    $('prepareAB').disabled = busy;
    $('buildSizeOpts').disabled = busy || pickMode() !== 'enhance';
    $('drop').disabled = busy;
    $('go').disabled = busy || !psdPath;
    $('go').className = ready ? '' : 'primary';
    $('importAep').disabled = !ready;
    $('importAep').textContent = imported ? '已导入' : '导入工程';
    $('importAep').className = ready ? 'primary' : '';
    $('openReport').hidden = !lastReport;
    $('openLog').hidden = !lastLog;
    $('resultActions').hidden = !(lastReport || lastLog || lastAep);
  }

  function stopConversion() {
    running = false;
    worker = null;
    if (timer) { clearInterval(timer); timer = null; }
    refreshConversionControls();
  }

  function clearConversionResult() {
    if (window.psdCompare) { window.psdCompare.reset(); }
    imported = false;
    depth16 = false;
    lastAep = '';
    lastReport = '';
    lastLog = '';
    $('structure').textContent = '';
    $('next').textContent = '';
    say('');
  }

  function poll() {
    if (!running) { return; }
    var s = readState();
    if (!s.PHASE) { return; }
    if (s.FINISHED === '1') {
      var failed = s.PHASE !== 'result' || s.LAMP === 'red';
      lastAep = failed ? '' : (s.AEP || '');
      depth16 = s.PROJECT_BPC === '16' && s.SOURCE_DEPTH === '16';
      lastReport = s.REPORT || '';
      lastLog = failed ? (s.LOG || '') : '';
      $('structure').textContent = s.STRUCTURE || '';
      $('next').textContent = lastAep ? '' : (s.NEXT || '');
      say(s.SAY || (failed ? '转换未完成' : '转换完成'), failed ? 'error' : 'success');
      stopConversion();
      if (lastAep && window.psdCompare) {
        try { window.psdCompare.bind(psdPath, lastAep, cfg, fs, cp); }
        catch (err) { $('next').textContent = '对照未能打开，仍可导入工程。'; }
      }
      return;
    }
    var line = s.SAY || '';
    if (s.STAGE && parseInt(s.STAGE, 10) > 0) {
      line += ' · ' + s.STAGE + '/' + (s.TOTAL || '4');
    }
    say(line);
  }

  function setPsd(p) {
    if (running || importing || !p) { return; }
    if (!/\.psd$/i.test(p)) {
      say('请选择 .psd 文件。', 'error');
      return;
    }
    psdPath = p;
    var name = String(p).replace(/^.*[\\/]/, '');
    $('file').textContent = name;
    $('file').title = p;
    $('drop').title = '更换 PSD · ' + p;
    clearConversionResult();
    refreshConversionControls();
  }

  var lastSpawnReason = '';

  function humanSpawnError(e) {
    var code = (e && (e.code || e.errno)) ? String(e.code || e.errno) : '';
    var msg = String((e && e.message) || '');
    if (code === 'ENOENT' || /\bENOENT\b/.test(msg)) {
      return '找不到后台脚本，请在「运行诊断」查看路径。';
    }
    if (code === 'EACCES' || /\b(EACCES|EPERM)\b/.test(msg)) {
      return '无法启动转换后台，请重新安装面板或重启 AE。';
    }
    return '请在「运行诊断」查看面板和运行环境。';
  }

  function showSpawnError(e) {
    lastSpawnReason = humanSpawnError(e);
    say('转换后台未能启动', 'error');
    $('next').textContent = lastSpawnReason;
    stopConversion();
  }

  function undoReservation(root) {
    // rmdir only succeeds for an empty directory. Never touch a populated run.
    try { if (root) { fs.rmdirSync(root); } } catch (ignored) {}
  }

  function watchChild(child, root) {
    if (!child || typeof child.on !== 'function') { return; }
    child.on('error', function (e) {
      undoReservation(root);
      if (worker === child && running) { showSpawnError(e); }
    });
    child.on('close', function () {
      if (worker !== child || !running) { return; }
      poll();
      if (!running) { return; }
      say('转换后台已退出', 'error');
      $('next').textContent = '请检查「运行诊断」后重试。';
      stopConversion();
    });
  }

  // Reserve a new sibling atomically, even if two panels convert the same PSD.
  function reserveProject() {
    var base = psdPath.slice(0, -4) + '_AE';
    for (var n = 1; n <= 9999; n++) {
      var dir = base + (n === 1 ? '' : ' (' + n + ')');
      try { fs.mkdirSync(dir); return dir; }
      catch (err) { if (err.code !== 'EEXIST') { throw err; } }
    }
    throw new Error('无法创建新的工程目录');
  }

  function pickMode() {
    if ($('modeRebuild').checked) { return 'rebuild'; }
    if ($('modeNative').checked) { return 'native'; }
    return 'enhance';
  }

  function refreshBuildSizeOptions() {
    var mode = pickMode();
    var enhance = mode === 'enhance';
    $('modeLabel').textContent = enhance ? 'V3 还原' : (mode === 'rebuild' ? 'PNG 分层导入' : 'AE 原生导入并修边');
    var fit = enhance && $('buildSizeFit').checked;
    $('prepareABRow').hidden = !enhance;
    $('buildSizeOpts').hidden = !enhance;
    $('buildSizeOpts').disabled = !enhance;
    $('fitPaddingRow').hidden = !fit;
    $('fitPadding').disabled = !fit;
  }

  function startWorker(mode, fitPadding) {
    lastSpawnReason = '';
    try {
      var python = fs.readFileSync(cfg.pkgRoot + '/psd_ae_parity/runtime_python.txt', 'utf8').replace(/^\uFEFF/, '').trim();
      if (!python || (fs.existsSync && !fs.existsSync(python))) { throw new Error('ENOENT'); }
      var pythonw = siblingOf(python, 'pythonw.exe');
      if (fs.existsSync && fs.existsSync(pythonw)) { python = pythonw; }
      var root = reserveProject();
      cfg.statePath = root + '/05_Work/panel_state.txt';
      var args = ['-X', 'utf8', '-B', '-m', 'psd_ae_parity.panel_session', root, psdPath, '--mode', mode];
      if (fitPadding !== null) { args.push('--fit-padding', String(fitPadding)); }
      if (mode === 'enhance' && $('prepareAB').checked) { args.push('--prepare-ab'); }
      worker = cp.spawn(python, args, { cwd: cfg.pkgRoot, detached: true, stdio: 'ignore', windowsHide: true, shell: false });
      watchChild(worker, root);
      if (worker.unref) { worker.unref(); }
      return true;
    } catch (err) {
      undoReservation(root);
      lastSpawnReason = err.code === 'EACCES' || err.code === 'EPERM' ?
        '请检查 PSD 所在文件夹能否写入。' : humanSpawnError(err);
      return false;
    }
  }

  /* 自检：把「为什么没动静」摊开给用户看，下面这些全是只读检查 */
  function diagLine(ok, title, detail) {
    var box = $('diagBody');
    if (!box) { return; }
    var row = document.createElement('div');
    row.className = 'line ' + (ok ? 'ok' : 'bad');
    row.textContent = (ok ? '✔ ' : '✘ ') + title + '：' + (detail || '');
    box.appendChild(row);
  }

  function diagCheck(title, fn) {
    try {
      var r = fn() || {};
      diagLine(!!r.ok, title, r.detail || '没查到更细的情况');
    } catch (e) {
      diagLine(false, title, '这一项没查成，先看看别的行');
    }
  }

  /* 用字符串切出目录，不引入 path 模块 */
  function cutDir(p, keepSep) {
    var s = String(p || '');
    var i = Math.max(s.lastIndexOf('/'), s.lastIndexOf('\\'));
    if (i < 0) { return ''; }
    return keepSep ? s.slice(0, i + 1) : s.slice(0, i);
  }

  function siblingOf(p, name) {
    var dir = cutDir(p, true);
    return dir ? dir + name : name;
  }

  /* 只读地探一个文件在不在；后台能力没起来时用面板自带的文件能力兜底 */
  function probeFile(p) {
    if (!p) { return 'unknown'; }
    try {
      if (fs && typeof fs.existsSync === 'function') {
        return fs.existsSync(p) ? 'yes' : 'no';
      }
    } catch (e) { /* 落到下面的兜底 */ }
    try {
      var cepfs = (window.cep && window.cep.fs) ? window.cep.fs : null;
      if (cepfs && typeof cepfs.stat === 'function') {
        var r = cepfs.stat(p);
        return (r && r.err === 0) ? 'yes' : 'no';
      }
      if (cepfs && typeof cepfs.readFile === 'function') {
        var r2 = cepfs.readFile(p);
        return (r2 && r2.err === 0) ? 'yes' : 'no';
      }
    } catch (e2) { return 'unknown'; }
    return 'unknown';
  }

  /* 只读检查父目录能不能写：绝不建目录、绝不写文件 */
  function dirWritable(dir) {
    try {
      if (!fs || typeof fs.accessSync !== 'function' ||
          typeof fs.existsSync !== 'function') { return 'unknown'; }
      var wok = (fs.constants && fs.constants.W_OK) || fs.W_OK || 2;
      var cur = String(dir || '');
      var guard = 0;
      while (cur && guard < 64) {
        guard += 1;
        if (fs.existsSync(cur)) {
          try {
            fs.accessSync(cur, wok);
            return 'yes';
          } catch (e) { return 'no'; }
        }
        var i = Math.max(cur.lastIndexOf('/'), cur.lastIndexOf('\\'));
        if (i <= 0) { break; }
        cur = cur.slice(0, i);
      }
      return 'unknown';
    } catch (e2) { return 'unknown'; }
  }

  function fileLine(p, missingText) {
    var v = probeFile(p);
    var detail = (v === 'yes' ? '在：'
                  : v === 'no' ? (missingText || '不在') + '：'
                  : '没法查，后台能力没起来：') + (p || '没记下位置');
    return { ok: v === 'yes', detail: detail };
  }

  function runDiag() {
    try {
      var box = $('diagBody');
      if (box) { box.textContent = ''; }

      /* 1. 后台能力 */
      diagCheck('后台能力', function () {
        var ok = !!(fs && cp);
        return { ok: ok, detail: ok ? '在，可以叫起后台'
                                    : '拿不到后台能力，重新装一次面板' };
      });

      /* 2. 后台脚本在不在 */
      diagCheck('后台脚本在不在', function () {
        return fileLine(cfg.pkgRoot + '/psd_ae_parity/panel_session.py', '后台脚本不在');
      });

      /* 3. 运行环境记录在不在（和后台脚本同一个目录） */
      diagCheck('运行环境记录在不在', function () {
        return fileLine(siblingOf(cfg.workerBat, 'runtime_python.txt'),
                        '后台用的运行环境记录不在，重新装一次面板');
      });

      /* 4. 结果文件能不能写（只读） */
      diagCheck('结果文件能不能写', function () {
        var dir = cutDir(psdPath || cfg.statePath, false);
        var w = dirWritable(dir);
        var detail = (w === 'yes' ? '能写，结果放得下：'
                      : w === 'no' ? '不能写，结果放不进去，重新装一次面板：'
                      : '没法确认能不能写，先看看别的行：')
                     + (dir || '没记下结果文件位置');
        return { ok: w === 'yes', detail: detail };
      });

      /* 5. 后台在哪：两个路径摆出来，一眼看出指向哪个文件夹 */
      diagCheck('后台在哪', function () {
        var wb = cfg.pkgRoot + '/psd_ae_parity/panel_session.py', sp = lastAep || (psdPath ? psdPath.slice(0,-4) + '_AE' : '所选 PSD 旁的独立文件夹');
        return { ok: !!(wb && sp),
                 detail: '后台脚本：' + (wb || '没记下') +
                         ' ｜ 结果文件：' + (sp || '没记下') +
                         ' ｜ 这一版：' + (cfg.build || '没记下是哪一版') };
      });
    } catch (e) {
      diagLine(false, '自检没能跑完', '出了点小状况，先重新装一次面板再看');
    }
  }

  /* 仅展开诊断时检查文件，面板启动不探测磁盘。 */
  $('diag').ontoggle = function () { if ($('diag').open) { runDiag(); } };
  $('fitActive').onclick = fitActiveComp;
  $('labelLinks').onclick = labelCurrentComp;

  if (!fs || !cp || !cfg.workerBat) {
    say('这个面板没能拿到后台能力', 'error');
    $('next').textContent = '请在 AE 中打开面板，或查看「运行诊断」。';
    return;
  }

  $('drop').onclick = function () { $('picker').click(); };
  $('drop').ondragover = function (e) { e.preventDefault(); $('drop').setAttribute('data-drag', 'yes'); };
  $('drop').ondragleave = function () { $('drop').setAttribute('data-drag', 'no'); };
  $('drop').ondrop = function (e) {
    $('drop').setAttribute('data-drag', 'no');
    e.preventDefault();
    if (running || importing) { return; }
    var f = e.dataTransfer.files && e.dataTransfer.files[0];
    if (!f) { say('未收到文件，请重新拖入 PSD。', 'error'); return; }
    if (!f.path) { say('无法读取文件路径，请点击「选择 PSD」。', 'error'); return; }
    setPsd(f.path);
  };
  $('picker').onchange = function (e) {
    var f = e.target.files && e.target.files[0];
    if (!f) { return; }
    if (!f.path) { say('无法读取文件路径，请拖入 PSD。', 'error'); return; }
    setPsd(f.path);
    $('picker').value = '';
  };

  function settingsChanged() {
    refreshBuildSizeOptions();
    if (lastAep && !running && !importing) {
      clearConversionResult();
      say('设置已更改，请重新转换。');
      refreshConversionControls();
    }
  }
  ['modeEnhance', 'modeRebuild', 'modeNative',
   'buildSizeOriginal', 'buildSizeFit'].forEach(function (id) {
    $(id).onchange = function () {
      if (id.indexOf('mode') === 0) { $('advanced').open = false; }
      settingsChanged();
    };
  });
  $('fitPadding').oninput = settingsChanged;
  try {
    if (window.localStorage.getItem('psd.prepareAB') === 'off') { $('prepareAB').checked = false; }
  } catch (ignore) {}
  $('prepareAB').onchange = function () {
    try { window.localStorage.setItem('psd.prepareAB', this.checked ? 'on' : 'off'); } catch (ignore) {}
  };
  refreshBuildSizeOptions();

  $('go').onclick = function () {
    if (!psdPath || running || importing) { return; }
    var mode = pickMode(), fitPadding = null;
    if (mode === 'enhance' && $('buildSizeFit').checked) {
      var input = $('fitPadding');
      if (!input.validity.valid || !/^\d+$/.test(input.value)) {
        say('四边留白请填 0 到 10000 之间的整数。', 'error');
        input.focus();
        return;
      }
      fitPadding = Number(input.value);
    }
    running = true;
    clearConversionResult();
    refreshConversionControls();
    say('正在启动转换…');
    if (!startWorker(mode, fitPadding)) {
      say('转换后台未能启动', 'error');
      $('next').textContent = lastSpawnReason;
      stopConversion();
      return;
    }
    timer = setInterval(poll, 600);
  };

  $('importAep').onclick = importIntoCurrentProject;
  try {
    $('syncSub').onclick = syncSubComps;
    $('syncSize').onchange = refreshSyncButton;
    $('syncFps').onchange = refreshSyncButton;
    $('syncTime').onchange = refreshSyncButton;
    $('sizeMatch').onchange = refreshSyncButton;
    $('sizeFit').onchange = refreshSyncButton;
    refreshSyncButton();
  } catch (e) {}
  $('openReport').onclick = function () { openLocal(lastReport); };
  $('openLog').onclick = function () { openLocal(lastLog); };
})();
