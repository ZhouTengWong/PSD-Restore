/* Query the published release on demand. Installation stays in the installer. */
(function () {
  'use strict';
  var check = document.getElementById('checkUpdate');
  var download = document.getElementById('downloadUpdate');
  var status = document.getElementById('updateResult');
  var cep = window.__adobe_cep__;
  var repo = 'ZhouTengWong/PSD-Restore';
  var current = (window.PSP || {}).version;

  function version(value) {
    var parts = /^v?(\d+)\.(\d+)\.(\d+)$/.exec(value || '');
    return parts && parts.slice(1).map(Number);
  }

  function newer(candidate, installed) {
    for (var i = 0; i < 3; i++) {
      if (candidate[i] !== installed[i]) { return candidate[i] > installed[i]; }
    }
    return false;
  }

  if (version(current)) { status.textContent = '当前版本 ' + current; }
  check.onclick = function () {
    var installed = version(current);
    if (!installed) { status.textContent = '请重新安装面板以读取当前版本。'; return; }
    download.hidden = true;
    download.onclick = null;
    check.disabled = true;
    status.textContent = '正在检查…';

    function finish(result) {
      status.textContent = result;
      check.disabled = false;
    }

    try {
      var load = typeof require === 'function' ? require : window.cep_node.require.bind(window.cep_node);
      var request = load('https').get({
        hostname: 'github.com',
        path: '/' + repo + '/releases/latest',
        headers: { 'User-Agent': 'PSD-Restore' }
      }, function (response) {
        response.resume();
        var prefix = '/' + repo + '/releases/tag/';
        var location = String(response.headers.location || '').replace(/^https:\/\/github\.com(?=\/)/, '');
        var tag = location.indexOf(prefix) === 0 && location.slice(prefix.length);
        var next = /^v\d+\.\d+\.\d+$/.test(tag) && version(tag);
        if (response.statusCode !== 302 || !next) {
          finish('GitHub 暂时无法查询，稍后重试。');
          return;
        }
        if (!newer(next, installed)) { finish('已是最新版 ' + current); return; }
        var name = 'PSD-Restore-' + tag + '-Windows.zip';
        var url = 'https://github.com/' + repo + '/releases/download/' + tag + '/' + name;
        if (!cep || !cep.openURLInDefaultBrowser) {
          finish('已发现新版，请前往 GitHub 下载。');
          return;
        }
        finish('发现新版 ' + next.join('.') + ' · 当前 ' + current);
        download.hidden = false;
        download.onclick = function () { cep.openURLInDefaultBrowser(url); };
      });
      request.setTimeout(12000, function () { request.destroy(new Error('timeout')); });
      request.on('error', function () { finish('无法连接 GitHub，请检查网络后重试。'); });
    } catch (e) { finish('无法检查更新，请重新安装面板。'); }
  };
})();
