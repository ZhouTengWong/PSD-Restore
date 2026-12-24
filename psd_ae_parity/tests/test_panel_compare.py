"""Contract between the CEP panel and the isolated on-demand worker."""
from pathlib import Path
import shutil
import subprocess
import unittest


JS = Path(__file__).resolve().parents[1] / "ae_panel" / "js" / "compare.js"


@unittest.skipUnless(shutil.which("node"), "node missing")
class PanelCompareTest(unittest.TestCase):
    def test_automatic_single_job_and_stale_results(self):
        script = r"""
const assert = require('node:assert/strict'), vm = require('vm');
const elements = {}, calls = [], notes = [];
function el(id) {
  return elements[id] || (elements[id] = {
    style: {}, hidden:true, items:[], appendChild(child){this.items.push(child)},
    setAttribute(k,v){this[k]=v}, removeAttribute(k){delete this[k]}, focus(){}
  });
}
const window = {};
vm.runInNewContext(require('fs').readFileSync(process.argv[1], 'utf8'),
  {window, document:{getElementById:el, createElement:()=>el('box')}});
const cfg = {pkgRoot:'D:/面板'};
const fs = {readFileSync:()=> 'D:/测试 环境/python.exe\r\n'};
const cp = {spawn(exe, args, options) {
  if (exe === 'notepad.exe') {
    assert.equal(options.shell, false);
    assert.equal(options.stdio, 'ignore');
    notes.push(args);
    return {on(){}, unref(){}};
  }
  assert.equal(exe, 'D:/测试 环境/python.exe');
  assert(options.windowsHide);
  assert(!options.shell);
  const job = {args, on(key, fn){job[key]=fn},
    stdout:{on(key, fn){job[key]=fn},setEncoding(){}}};
  calls.push(job);return job;
}};
const api = window.psdCompare;
api.bind('甲.psd','甲.aep',cfg, fs, cp);
assert.equal(calls.length,1);
assert.equal(el('comparison').hidden, false);
el('closeCompare').onclick();
el('compare').onclick();
assert.equal(calls.length,1);
api.reset();
api.bind('乙.psd','乙.aep',cfg, fs, cp);
assert.equal(calls.length,1);
assert.equal(el('comparison').hidden, false);
calls[0].data('{"error":"old"}\n');
calls[0].close(0);
assert.equal(calls.length,2);
assert.equal(calls[1].args.at(-1),'乙.aep');
assert.equal(el('compareView').hidden, true);
calls[1].data('{"stage":"render"}\n{"res');
calls[1].data('ult":{"url":"file:///fresh","traceUrl":"file:///D:/%E6%97%A5%E5%BF%97%20%23%201.txt","total":100,"changed":2,"width":100,"height":16,"threshold":24,"regions":[{"x":0,"y":0,"w":30,"h":16}]}}\n');
assert.equal(el('visual').src,'file:///fresh/overview.png');
calls[1].close(0);
assert.match(el('compareState').textContent,/2.00%/);
assert.equal(el('openTrace').hidden, false);
el('openTrace').onclick();
assert.deepEqual(Array.from(notes[0]), ['D:\\日志 # 1.txt']);
el('goRegion').onclick();
el('showPSD').onclick();
assert.equal(el('visual').src,'file:///fresh/0-psd.png');
el('showAE').onclick();
assert.equal(el('visual').src,'file:///fresh/0-ae.png');
el('closeCompare').onclick();
el('compare').onclick();
assert.equal(el('visual').src,'file:///fresh/0-ae.png');
assert.equal(calls.length,2);
api.reset();
assert(el('comparison').hidden && el('compare').hidden);
assert.equal(el('visual').src,undefined);
assert(el('openTrace').hidden);
api.bind('丙.psd','丙.aep',cfg, fs, cp);
assert.equal(calls.length,3);
calls[2].data('{"error":"失败"}\n');
calls[2].close(1);
el('closeCompare').onclick();
el('compare').onclick();
assert.equal(calls.length,4);
calls[3].data('{"result":{"url":"file:///fresh","total":100,"changed":0,"width":100,"height":16,"threshold":24,"regions":[]}}\n');
calls[3].close(0);
assert(el('openTrace').hidden);
"""
        subprocess.run(["node", "-e", script, str(JS)], check=True, timeout=10)
