/* One active job. Use a verified preview if the conversion already made it.
 * Full-resolution frames never cross into the panel. */
(function () {
  'use strict';
  function $(id) { return document.getElementById(id); }
  var panel = $('comparison'), status = $('compareState'), image = $('visual');
  var target = null, job = null, data = null, region = -1, mode = 'diff';
  var buttons = {diff: 'showDiff', psd: 'showPSD', ae: 'showAE'};

  function toggle(open) {
    panel.hidden = !open;
    $('compare').setAttribute('aria-expanded', String(open));
  }

  function message(text, kind) {
    status.textContent = text;
    status.title = '';
    $('compareBusy').hidden = kind !== 'busy';
    status.setAttribute('data-kind', kind);
    $('compareNote').textContent = '';
    $('compareView').hidden = !data;
  }

  function tracePath(url) {
    if (typeof url !== 'string' || !/^file:\/\/\/[a-z]:\/[^?#]+$/i.test(url)) { return ''; }
    try { return decodeURIComponent(url.slice(8)).replace(/\//g, '\\'); }
    catch (e) { return ''; }
  }

  function setTrace(url, cp) {
    var button = $('openTrace'), path = tracePath(url);
    button.hidden = !path;
    button.onclick = !path ? null : function () {
      var note = $('compareNote');
      function failed() { note.textContent = '定位日志无法打开。'; }
      note.textContent = '';
      try {
        var child = cp.spawn('notepad.exe', [path], { detached: true, stdio: 'ignore', shell: false });
        child.on('error', failed);
        child.unref();
      } catch (e) { failed(); }
    };
  }

  function show() {
    var local = region >= 0, spots = $('spots');
    var name = local ? region + '-' + mode : (mode === 'diff' ? 'overview' : mode);
    var area = local ? data.regions[region] : { w: data.width, h: data.height };
    $('picture').style.maxWidth = 'min(' + (local ? 720 : 960) + 'px, ' + (area.w * 55 / area.h) + 'vh)';
    image.src = data.url + '/' + name + '.png';
    image.alt = (local ? '局部 ' + (region + 1) : '全图') + ' · ' + $(buttons[mode]).textContent;
    $('whole').hidden = !local;
    spots.hidden = local || mode !== 'diff';
    $('goRegion').hidden = local;
    $('regionPages').hidden = !local;
    $('regionLabel').textContent = local ? (region + 1) + ' / ' + data.regions.length : '';
    Object.keys(buttons).forEach(function (key) {
      $(buttons[key]).setAttribute('aria-pressed', String(key === mode));
    });
  }

  function ready(result, cp) {
    data = result;
    region = -1;
    mode = 'diff';
    var percent = data.changed * 100 / data.total;
    var amount = percent > 0 && percent < 0.01 ? '不足 0.01%' : percent.toFixed(2) + '%';
    message(data.changed ? '明显差异 ' + amount : '未见明显差异', data.changed ? 'ready' : 'clear');
    if (data.profile_note) { status.textContent += ' · ' + data.profile_note; }
    status.title = '统计首帧中差值超过 ' + data.threshold + '/255 的像素比例。';
    setTrace(data.traceUrl, cp);
    var spots = $('spots');
    spots.textContent = '';
    data.regions.forEach(function (r, i) {
      var box = document.createElement('button');
      box.title = '放大局部 ' + (i + 1);
      box.setAttribute('aria-label', box.title);
      box.style.left = r.x * 100 / data.width + '%';
      box.style.top = r.y * 100 / data.height + '%';
      box.style.width = r.w * 100 / data.width + '%';
      box.style.height = r.h * 100 / data.height + '%';
      box.onclick = function () { region = i; show(); };
      spots.appendChild(box);
    });
    $('regions').hidden = !data.regions.length;
    show();
  }

  function fail(reason) {
    data = null;
    setTrace('');
    message(reason, 'error');
    $('compareNote').textContent = '重新打开对照可重试。';
  }

  function start(cfg, fs, cp) {
    if (!target || job) { return; }
    var current = job = { target: target, reply: null };
    setTrace('');
    message('正在准备对照…', 'busy');
    function finish() {
      if (job !== current) { return; }
      job = null;
      if (current.target !== target) {
        if (target && !panel.hidden) { start(cfg, fs, cp); }
        return;
      }
      var reply = current.reply || {};
      if (reply.result && reply.result.url && Array.isArray(reply.result.regions)) { ready(reply.result, cp); }
      else { fail(reply.error || '无法生成对照，请检查后台运行环境。'); }
    }
    try {
      var python = fs.readFileSync(cfg.pkgRoot + '/psd_ae_parity/runtime_python.txt', 'utf8').replace(/^\uFEFF/, '').trim();
      var child = cp.spawn(python, ['-X', 'utf8', '-B', '-m', 'psd_ae_parity.rebuild.compare', target.psd, target.aep],
                           { cwd: cfg.pkgRoot, stdio: ['ignore', 'pipe', 'ignore'], windowsHide: true });
      child.on('error', finish);
      child.on('close', finish);
      var buffer = '';
      child.stdout.setEncoding('utf8');
      child.stdout.on('data', function (part) {
        if (job !== current || target !== current.target) { return; }
        var lines = (buffer + part).split('\n');
        buffer = lines.pop();
        lines.forEach(function (line) {
          var reply;
          try { reply = JSON.parse(line); } catch (ignored) { return; }
          if (reply.stage) {
            status.textContent = reply.stage === 'render' ? '正在渲染首帧…' : '正在比较画面…';
          } else if (reply.result || reply.error) { current.reply = reply; finish(); }
        });
      });
    } catch (e) { finish(); }
  }

  window.psdCompare = {
    reset: function () {
      target = data = null;
      toggle(false);
      image.removeAttribute('src');
      $('spots').textContent = '';
      $('compareView').hidden = true;
      $('compare').hidden = true;
      $('compare').onclick = null;
      setTrace('');
    },
    bind: function (psd, aep, cfg, fs, cp) {
      target = { psd: psd, aep: aep };
      $('compare').hidden = false;
      function openComparison() {
        toggle(true);
        if (data) { return; }
        if (job && job.target !== target) {
          message('正在等待上一次对照完成…', 'busy');
        } else if (!job) { start(cfg, fs, cp); }
      }
      $('compare').onclick = function () {
        if (panel.hidden) { openComparison(); } else { toggle(false); }
      };
      openComparison();
    }
  };
  image.onerror = function () { if (data) { fail('找不到对照图。'); } };
  $('closeCompare').onclick = function () { toggle(false); $('compare').focus(); };
  Object.keys(buttons).forEach(function (key) {
    $(buttons[key]).onclick = function () { mode = key; show(); };
  });
  $('whole').onclick = function () { region = -1; mode = 'diff'; show(); };
  $('goRegion').onclick = function () { region = 0; show(); };
  $('nextRegion').onclick = function () { region = (region + 1) % data.regions.length; show(); };
  $('backRegion').onclick = function () { region = (region > 0 ? region : data.regions.length) - 1; show(); };
})();
