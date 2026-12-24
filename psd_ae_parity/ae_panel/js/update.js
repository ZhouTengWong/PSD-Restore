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
        hostname: 'api.github.com',
        path: '/repos/' + repo + '/releases/latest',
        headers: { 'User-Agent': 'PSD-Restore', Accept: 'application/vnd.github+json' }
      }, function (response) {
        if (response.statusCode !== 200) {
          response.resume();
          finish('GitHub 暂时无法查询，稍后重试。');
          return;
        }
        var body = '';
        response.setEncoding('utf8');
        response.on('data', function (chunk) {
          body += chunk;
          if (body.length > 262144) { request.destroy(new Error('response too large')); }
        });
        response.on('error', function () { finish('检查更新失败，请稍后重试。'); });
        response.on('end', function () {
          try {
            var release = JSON.parse(body), next = version(release.tag_name);
            if (!next || release.draft || release.prerelease) { throw new Error('release'); }
            if (!newer(next, installed)) { finish('已是最新版 ' + current); return; }
            var name = 'PSD-Restore-v' + next.join('.') + '-Windows.zip';
            var url = 'https://github.com/' + repo + '/releases/download/v' + next.join('.') + '/' + name;
            var file = release.assets.some(function (asset) {
              return asset.name === name && asset.browser_download_url === url;
            });
            if (!file || !cep || !cep.openURLInDefaultBrowser) { throw new Error('download'); }
            finish('发现新版 ' + next.join('.') + ' · 当前 ' + current);
            download.hidden = false;
            download.onclick = function () { cep.openURLInDefaultBrowser(url); };
          } catch (e) { finish('未找到可下载的 Windows 版本。'); }
        });
      });
      request.setTimeout(12000, function () { request.destroy(new Error('timeout')); });
      request.on('error', function () { finish('无法连接 GitHub，请检查网络后重试。'); });
    } catch (e) { finish('无法检查更新，请重新安装面板。'); }
  };
})();
