# -*- coding: utf-8 -*-
"""Headless acceptance for the one-click GUI shell.

No window is shown, no Adobe host is launched, no user file is modified.
Every assertion below must be able to FAIL for a real reason (no tautologies).
"""
from __future__ import annotations

import ast
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(HERE)
PARENT = os.path.dirname(PKG)
if PARENT not in sys.path:
    sys.path.insert(0, PARENT)

from psd_ae_parity import gui_adapter as ga  # noqa: E402

BANNED_WORDS = (
    "descriptor", "MAE", "SSIM", "degraded_px", "track matte",
    "零回归", "fail-closed", "profile", "allow_ae", "gate",
    "阈值", "命令行", "加载中", "处理中", "loading",
)


def _src(name: str) -> str:
    with open(os.path.join(PKG, name), "r", encoding="utf-8") as handle:
        return handle.read()


def _tree(name: str) -> ast.Module:
    return ast.parse(_src(name))


def _chinese_ui_strings(tree: ast.Module):
    """All Chinese string literals, except a test's own banned-word list."""
    skip = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            names = [t.id for t in node.targets if isinstance(t, ast.Name)]
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names = [node.target.id]
        else:
            names = []
        if any(("BANNED" in n.upper() or "FORBIDDEN" in n.upper()
                or "禁用" in n) for n in names):
            skip.update(id(child) for child in ast.walk(node.value))
    out = []
    for node in ast.walk(tree):
        if (id(node) not in skip and isinstance(node, ast.Constant)
                and isinstance(node.value, str)
                and any("\u4e00" <= c <= "\u9fff" for c in node.value)):
            out.append(node.value)
    return out


# 结构结论这一行额外要避开的词：面板可见文案里一律不出现
STRUCTURE_JARGON = BANNED_WORDS + ("PID", "Node", "CEP", "mask", "trackMatte")


def _panel_chinese_copy():
    """面板里含中文的可见文案：引号内字符串 + 标签间文本（与术语用例同思路）。"""
    import re
    blob = "\n".join(_src(n) for n in
                     ("ae_panel/index.html", "ae_panel/js/main.js"))
    # 只去掉 /* */ 注释；不动 // 以免误伤 file:/// 这类字符串
    blob = re.sub(r"/\*.*?\*/", " ", blob, flags=re.S)
    pieces = []
    for a, b in re.findall(r"'([^'\n]*)'|\"([^\"\n]*)\"", blob):
        s = a or b
        if any("\u4e00" <= c <= "\u9fff" for c in s):
            pieces.append(s)
    for text in re.findall(r">([^<>\n]*)", blob):
        if any("\u4e00" <= c <= "\u9fff" for c in text):
            pieces.append(text)
    return pieces


class TestPlainLanguage(unittest.TestCase):
    def test_every_outcome_has_two_nonempty_sentences(self):
        self.assertGreaterEqual(len(ga.PLAIN), 8)
        for key, value in ga.PLAIN.items():
            self.assertIsInstance(value, tuple, key)
            self.assertEqual(len(value), 2, key)
            for sentence in value:
                self.assertIsInstance(sentence, str, key)
                self.assertTrue(sentence.strip(), key)

    def test_unknown_verdict_still_has_a_next_step(self):
        say, nxt = ga.plain_for("SOMETHING_NOT_IN_TABLE")
        self.assertTrue(say.strip())
        self.assertTrue(nxt.strip())

    def test_score_labels_are_plain(self):
        self.assertEqual(ga.score_label(None), "还没比")
        self.assertEqual(ga.score_label(100), "很像")
        self.assertEqual(ga.score_label(90), "有点不一样")
        self.assertEqual(ga.score_label(50), "差得有点多")

    def test_four_concrete_progress_stages(self):
        stages = ga.STAGE_DEFS["run"]
        self.assertEqual(len(stages), 4)
        self.assertEqual([s[0] for s in stages], [1, 2, 3, 4])
        for _, say, _ in stages:
            self.assertTrue(say.strip())
            for vague in ("加载中", "处理中", "loading", "请稍候"):
                self.assertNotIn(vague, say)
        self.assertEqual(len(ga.STAGE_DEFS["inspect"]), 2)

class TestSafetyContract(unittest.TestCase):
    def test_no_adobe_process_kill_in_gui_layer(self):
        src = _src("gui_adapter.py")
        for forbidden in ("taskkill", "psutil", "os.kill", "AfterFX.exe",
                          "aerender.exe", "Stop-Process", "wmic"):
            self.assertNotIn(forbidden, src, forbidden)

    def test_terminate_exists_once_and_only_in_cancel(self):
        tree = _tree("gui_adapter.py")
        all_calls = [n for n in ast.walk(tree)
                     if isinstance(n, ast.Call)
                     and isinstance(n.func, ast.Attribute)
                     and n.func.attr == "terminate"]
        self.assertEqual(len(all_calls), 1,
                         "GUI layer must terminate exactly one owned process")
        klass = next(n for n in tree.body
                     if isinstance(n, ast.ClassDef) and n.name == "GuiAdapter")
        cancel = next(n for n in klass.body
                      if isinstance(n, ast.FunctionDef) and n.name == "cancel")
        inside = [n for n in ast.walk(cancel)
                  if isinstance(n, ast.Call)
                  and isinstance(n.func, ast.Attribute)
                  and n.func.attr == "terminate"]
        self.assertEqual(len(inside), 1)

    def test_progress_never_parses_intermediate_stdout(self):
        src = _src("gui_adapter.py")
        for forbidden in ("readline(", "stdout.readline", "for line in",
                          "for ln in", "for raw_line in"):
            self.assertNotIn(forbidden, src, forbidden)
        self.assertIn("STAGE_DEFS", src)
        self.assertIn("def _watch", src)
        self.assertIn("communicate()", src)

    def test_only_ae_modes_can_launch_ae(self):
        """W5: rebuild (default) and native pass --allow-ae; inspect never does."""
        import queue
        adapter = ga.GuiAdapter(ga.default_pkg_parent(),
                                ga.default_out_root(), queue.Queue())
        look = adapter.cli_command("inspect", "x.psd")
        self.assertNotIn("--allow-ae", look)
        self.assertIn("inspect", look)
        native = adapter.cli_command("native", "x.psd")
        self.assertIn("run", native)
        self.assertIn("--allow-ae", native)
        rebuild = adapter.cli_command("rebuild", "x.psd")
        self.assertIn("rebuild", rebuild)
        self.assertIn("--allow-ae", rebuild)
        self.assertEqual(rebuild[rebuild.index("--passthrough") + 1], "auto")
        self.assertEqual(ga.DEFAULT_MODE, "rebuild")
        self.assertEqual(set(ga.AE_MODES), {"rebuild", "native"})
        # the flag is added inside an `if mode in AE_MODES` branch
        tree = _tree("gui_adapter.py")
        klass = next(n for n in tree.body
                     if isinstance(n, ast.ClassDef) and n.name == "GuiAdapter")
        fn = next(n for n in klass.body
                  if isinstance(n, ast.FunctionDef) and n.name == "cli_command")
        ifs = [n for n in ast.walk(fn) if isinstance(n, ast.If)]
        self.assertTrue(any("AE_MODES" in ast.dump(n.test) and
                            "allow-ae" in ast.dump(n) for n in ifs))

    def test_default_paths_stay_inside_the_workspace(self):
        self.assertTrue(os.path.isdir(ga.default_pkg_parent()))
        self.assertTrue(ga.default_out_root().replace("\\", "/")
                        .startswith(ga.default_pkg_parent()))

class TestCepPanel(unittest.TestCase):
    """The in-AE panel is a real dockable CEP Panel, not a launcher button."""

    def test_manifest_is_a_dockable_ae_panel(self):
        import xml.etree.ElementTree as ET
        root = ET.parse(os.path.join(PKG, "ae_panel", "CSXS",
                                     "manifest.xml")).getroot()
        self.assertEqual(root.get("ExtensionBundleId"), "com.psdparity.panel")
        self.assertIn("AEFT", [h.get("Name") for h in root.iter("Host")])
        self.assertIn("Panel", [t.text for t in root.iter("Type")])
        self.assertIn("true", [a.text for a in root.iter("AutoVisible")])
        params = [p.text for p in root.iter("Parameter")]
        self.assertIn("--enable-nodejs", params)
        self.assertIn("--mixed-context", params)
        self.assertIn("--allow-file-access-from-files", params)

    def test_panel_only_imports_into_current_project(self):
        # The panel page never reaches into the project itself. The in-AE
        # actions are jsx files: import_aep.jsx (importFile only) and, since
        # W6, sync_subcomps.jsx (comp properties only).
        for name in ("ae_panel/index.html", "ae_panel/js/main.js",
                     "ae_panel/js/config.js"):
            src = _src(name)
            for bad in ("app.project", "renderQueue", "app.newProject",
                        "track matte"):
                self.assertNotIn(bad, src, name + ": " + bad)
        main = _src("ae_panel/js/main.js")
        self.assertIn("child_process", main)
        self.assertIn("readFileSync", main)
        imp = main.index("function importIntoCurrentProject")
        sync = main.index("function syncSubComps", imp)
        pos = [main.index("host.evalScript(", imp), main.index("host.evalScript(", sync)]
        self.assertEqual(main.count("evalScript"),
                         main[imp:sync].count("evalScript") +
                         main[sync:main.index("function poll", sync)].count("evalScript"),
                         "evalScript only inside the two explicit in-AE actions")
        self.assertEqual(sorted(pos), sorted(set(pos)))
        self.assertIn("jsx/import_aep.jsx", main)
        self.assertIn("jsx/sync_subcomps.jsx", main)
        jsx = _src("ae_panel/jsx/import_aep.jsx")
        self.assertIn("importFile", jsx)
        self.assertIn("ERR_NO_PROJECT", jsx)
        self.assertIn("rootFolder", jsx)          # name-clash handling at top level
        for bad in ("app.open", "app.newProject", "app.quit", "renderQueue",
                    ".save(", ".saveWithDialog", ".close(", "app.executeCommand",
                    "app.exitAfterLaunchAndEval", "system.callSystem"):
            self.assertNotIn(bad, jsx, "import_aep.jsx: " + bad)
        non_ascii = [c for c in jsx if ord(c) > 127]
        self.assertEqual(non_ascii, [], "jsx is sent through evalScript: ASCII only")

    def test_import_replaces_open_wording_and_preview_is_gone(self):
        html = _src("ae_panel/index.html")
        main = _src("ae_panel/js/main.js")
        self.assertIn('id="importAep"', html)
        self.assertIn("导入工程", html)
        for name in ("ae_panel/index.html", "ae_panel/js/main.js",
                     "gui_adapter.py", "gui_worker.py", "rebuild/pipeline.py"):
            self.assertNotIn("打开工程", _src(name), name)
        for name in ("ae_panel/index.html", "ae_panel/js/main.js"):
            src = _src(name)
            for gone in ('id="img1"', 'id="img2"', 'id="img3"', "class=\"pics\"",
                         ".pics", "IMG1", "IMG2", "IMG3", "fileUrl", "openAep"):
                self.assertNotIn(gone, src, name + ": " + gone)
        for name in ("gui_adapter.py", "gui_worker.py", "rebuild/pipeline.py"):
            src = _src(name)
            for gone in ("_diff_preview", "_panel_images", "write_previews",
                         "diff_preview", "image_paths", "IMG1"):
                self.assertNotIn(gone, src, name + ": " + gone)
        from psd_ae_parity import gui_worker
        for key in ("IMG1", "IMG2", "IMG3"):
            self.assertNotIn(key, gui_worker.KEYS)

    def test_jsx_file_is_installed_with_the_panel(self):
        src = _src("panel_installer.py")
        self.assertIn("os.walk(SRC)", src)       # copies every file under ae_panel
        for name in ("import_aep.jsx", "sync_subcomps.jsx"):
            self.assertTrue(os.path.isfile(
                os.path.join(PKG, "ae_panel", "jsx", name)), name)

    def test_installer_never_overwrites_or_writes_registry(self):
        src = _src("panel_installer.py")
        self.assertIn("os.path.exists(target)", src)
        self.assertIn("QueryValueEx", src)
        self.assertNotIn("SetValue", src)
        self.assertNotIn("CreateKey", src)
        self.assertIn("--dry-run", src)

    def test_config_placeholders_all_present(self):
        src = _src("ae_panel/js/config.js")
        for token in ("@@WORKER_BAT@@", "@@STATE@@",
                      "@@BUILD@@", "@@PKGROOT@@"):
            self.assertIn(token, src)
        self.assertNotIn("MAIN_BAT", src)

    def test_installer_is_reentrant_and_only_refreshes_its_own_id(self):
        src = _src("panel_installer.py")
        for token in ("UPGRADED", "shutil.copy2", "overwrote",
                      "source_root", "os.path.exists(target)"):
            self.assertIn(token, src, token)
        for forbidden in ("已经装过了，没有覆盖", "shutil.rmtree",
                          "os.walk(base)"):
            self.assertNotIn(forbidden, src, forbidden)

    def test_receipt_fields_match_config_template_fields(self):
        installer = _src("panel_installer.py")
        for token in ("_fill_config(target, build)", "@@BUILD@@",
                      "@@PKGROOT@@"):
            self.assertIn(token, installer, token)
        cfg = _src("ae_panel/js/config.js")
        self.assertIn("window.PSP", cfg)
        for token in ("@@BUILD@@", "@@PKGROOT@@"):
            self.assertIn(token, cfg, token)

    def test_panel_delivery_files_exist(self):
        for name in ("panel_worker.bat", "panel_installer.py", "装在AE面板.bat",
                     "ae_panel/index.html", "ae_panel/CSXS/manifest.xml",
                     "ae_panel/js/main.js", "ae_panel/js/config.js",
                     "gui_worker.py"):
            self.assertTrue(os.path.isfile(os.path.join(PKG, name)), name)

    def test_diag_runs_before_capability_early_return(self):
        html = _src("ae_panel/index.html")
        for token in ('id="diag"', 'id="diagBody"', "运行诊断"):
            self.assertIn(token, html, token)
        main = _src("ae_panel/js/main.js")
        for token in ("runDiag", "diagBody", "runtime_python.txt",
                      "child.on('error'", "child.on('close'",
                      "fs.constants"):
            self.assertIn(token, main, token)
        self.assertIn("runDiag();", main)
        self.assertLess(main.index("runDiag();"),
                        main.index("这个面板没能拿到后台能力"),
                        "自检必须跑在后台能力早退之前，否则能力缺失时细节区是空的")

    def test_drop_failure_shows_visible_hint(self):
        main = _src("ae_panel/js/main.js")
        start = main.index("$('drop').ondrop = function")
        # ondragover 在 ondrop 之前，onchange 在之后；取 ondrop 之后最近的绑定作边界
        ends = [main.find(tok, start) for tok in
                ("$('drop').ondragover", "$('picker').onchange",
                 "$('go').onclick")]
        ends = [p for p in ends if p > start]
        self.assertTrue(ends, "找不到 ondrop 片段的结束边界")
        segment = main[start:min(ends)]
        self.assertIn("if (!f)", segment)
        branch = segment.split("if (!f)", 1)[1].split("if (!f.path)", 1)[0]
        self.assertIn("say(", branch, "!f 分支必须给出可见提示")
        hint = branch.split("say(", 1)[1].split(";", 1)[0]
        self.assertTrue(any("\u4e00" <= c <= "\u9fff" for c in hint),
                        "!f 分支的提示要说人话（含中文）")

    def test_panel_visible_copy_has_no_jargon(self):
        import re
        blob = "\n".join(_src(n) for n in
                         ("ae_panel/index.html", "ae_panel/js/main.js"))
        # 只去掉 /* */ 注释；不动 // 以免误伤 file:/// 这类字符串
        blob = re.sub(r"/\*.*?\*/", " ", blob, flags=re.S)
        pieces = []
        for a, b in re.findall(r"'([^'\n]*)'|\"([^\"\n]*)\"", blob):
            s = a or b
            if any("\u4e00" <= c <= "\u9fff" for c in s):
                pieces.append(s)
        for text in re.findall(r">([^<>\n]*)", blob):
            if any("\u4e00" <= c <= "\u9fff" for c in text):
                pieces.append(text)
        self.assertTrue(pieces, "没抽到中文文案，检查抽取方式")
        # 测试自己的 BANNED_WORDS 定义在测试模块里，不在被扫描的两个面板文件中
        for text in pieces:
            for word in BANNED_WORDS:
                self.assertNotIn(word, text,
                                 "面板文案「%s」含术语 %s" % (text, word))

    def test_structure_row_is_wired_in_result_and_reset_branches(self):
        html = _src("ae_panel/index.html")
        self.assertIn('id="structure"', html)
        self.assertIn('<div id="structure" class="hint"></div>', html)
        main = _src("ae_panel/js/main.js")
        self.assertIn("STRUCTURE", main)
        self.assertIn("s.STRUCTURE", main)
        result_start = main.index("if (s.FINISHED === '1') {")
        result = main[result_start:main.index("function setPsd", result_start)]
        reset = main[main.index("function clearConversionResult"):
                     main.index("function poll")]
        self.assertIn("$('structure').textContent", result,
                      "出结果时要把结构结论写进结构行")
        self.assertIn("s.STRUCTURE || ''", result,
                      "状态文件没给这一项时要留空")
        self.assertIn("$('structure').textContent = ''", reset,
                      "选了新文件时要清空结构行")

    def test_main_flow_order_and_secondary_tools(self):
        html = _src("ae_panel/index.html")
        main = _src("ae_panel/js/main.js")
        flow = [html.index(f'id="{item}"') for item in
                ("drop", "buildSizeOpts", "go", "importAep", "openReport")]
        self.assertEqual(flow, sorted(flow))
        self.assertRegex(html, r'id="fitPadding"[^>]*value="50"')
        self.assertLess(html.index('id="advanced"'), html.index('id="modeRebuild"'))
        self.assertLess(html.index('id="activeFit"'), html.index('id="comparison"'))
        self.assertIn('<details id="activeFit" class="tool" open>', html)
        self.assertIn('value="rebuild" aria-describedby="modeRebuildHint"> PNG 分层导入', html)
        self.assertIn('<details id="sync" class="tool">', html)
        for item in ("modeInspect", "score", "refresh", "again"):
            self.assertNotIn(f'id="{item}"', html)
            self.assertNotIn(f"$('{item}')", main)

    @unittest.skipUnless(shutil.which("node"), "node missing")
    def test_conversion_result_is_for_the_selected_psd(self):
        harness = r"""
const assert = require("node:assert/strict");
const vm = require("node:vm");
const elements = {}, calls = [], childHandlers = {};
let state = "", tick, imports = 0, comparisons = 0;
const directories = new Set(), markers = {};
function element(id) {
  if (!elements[id]) {
    elements[id] = {
      appendChild() {}, setAttribute() {},
      validity: { valid: true }, textContent: "", value: ""
    };
  }
  return elements[id];
}
const host = { evalScript(code, done) {
  assert.match(code, /psdImportTracked\("out\.aep","first"\)/);
  imports++;
  done(imports === 1 ? "|ERR_NO_PROJECT|" : "|OK|first|1");
} };
const source = require("node:fs").readFileSync(process.argv[1], "utf8");
vm.runInNewContext(source, {
  window: { PSP: { pkgRoot: "D:/tool", workerBat: "worker.bat", statePath: "state.txt" },
            psdCompare: {reset(){}, bind(psd, aep) {
              assert.equal(psd, "first.psd"); assert.equal(aep, "out.aep"); comparisons++;
            }},
            location: { pathname: "/index.html" }, __adobe_cep__: host },
  document: { getElementById: element, createElement: () => ({}) },
  require: name => name === "fs"
    ? { readFileSync: path => path.endsWith("panel_state.txt") ? state : "python.exe",
        mkdirSync(path){
          if (directories.has(path)) throw Object.assign(new Error(),{code:"EEXIST"});
          directories.add(path);
        }, writeFileSync(path,data){markers[path]=JSON.parse(data)}, unlinkSync(path){delete markers[path]} }
    : { spawn: (cmd, argv) => {
      calls.push([cmd, ...argv]);
      return { on: (event, cb) => { childHandlers[event] = cb; } };
    } },
  setInterval: fn => { tick = fn; return 1; },
  clearInterval() {}
});
function choose(path) {
  element("picker").onchange({ target: { files: [{ path }] } });
}
choose("first.psd");
element("prepareAB").checked = true;
element("go").onclick();
assert.deepEqual(calls[0], ["python.exe", "-X", "utf8", "-B", "-m", "psd_ae_parity.panel_session", "first_AE", "first.psd", "--mode", "enhance", "--prepare-ab"]);
assert.equal(element("drop").disabled, true);
assert.equal(element("modeNative").disabled, true);
assert.equal(element("buildSizeOpts").disabled, true);
state = "PHASE=working";
tick();
state = "PHASE=result\nMODE=enhance\nFINISHED=1\nAEP=out.aep\nREPORT=report.txt";
childHandlers.close();
assert.equal(element("importAep").disabled, false);
assert.equal(element("openReport").hidden, false);
element("importAep").onclick();
assert.equal(comparisons, 1);
assert.equal(element("importAep").disabled, false);
element("importAep").onclick();
assert.match(element("progress").textContent, /已导入/);
assert.equal(element("importAep").disabled, true);
assert.equal(element("importAep").textContent, "已导入");
element("importAep").onclick();
assert.equal(imports, 2);
assert.equal(markers["first_AE/05_Work/import.json"].status,"imported");
assert.equal(markers["first_AE/05_Work/import.json"].file,"");
element("buildSizeFit").checked = true;
element("buildSizeFit").onchange();
assert.equal(element("importAep").disabled, true);
assert.match(element("progress").textContent, /重新转换/);
choose("second.psd");
assert.equal(element("importAep").textContent, "导入工程");
assert.equal(element("importAep").disabled, true);
assert.equal(element("openReport").hidden, true);
assert.equal(element("progress").textContent, "");
element("buildSizeFit").checked = true;
element("fitPadding").value = "0";
element("go").onclick();
assert.deepEqual(calls[1], ["python.exe", "-X", "utf8", "-B", "-m", "psd_ae_parity.panel_session", "second_AE", "second.psd", "--mode", "enhance", "--fit-padding", "0", "--prepare-ab"]);
state = "PHASE=result\nMODE=enhance\nFINISHED=1\nLAMP=red\nAEP=error.aep\nREPORT=error.txt";
childHandlers.close();
assert.equal(element("go").disabled, false);
assert.equal(comparisons, 1);
assert.equal(element("importAep").disabled, true);
element("modeRebuild").checked = true;
element("modeRebuild").onchange();
assert.equal(element("modeLabel").textContent, "PNG 分层导入");
element("go").onclick();
assert.deepEqual(calls[2], ["python.exe", "-X", "utf8", "-B", "-m", "psd_ae_parity.panel_session", "second_AE (2)", "second.psd", "--mode", "rebuild"]);
"""
        done = subprocess.run(
            ["node", "-e", harness, os.path.join(PKG, "ae_panel", "js", "main.js")],
            capture_output=True, encoding="utf-8", timeout=20)
        self.assertEqual(done.returncode, 0, done.stderr)

    @unittest.skipUnless(shutil.which("node"), "node missing")
    def test_active_fit_operates_without_psd_or_worker(self):
        harness = r"""
const assert = require("node:assert/strict");
const vm = require("node:vm");
const elements = {}, calls = [];
let focused = false;
function element(id) {
  if (!elements[id]) {
    elements[id] = {
      appendChild() {}, setAttribute(name, value) { this[name] = value; },
      focus() { focused = true; }, validity: { valid: true }, value: ""
    };
  }
  return elements[id];
}
const source = require("node:fs").readFileSync(process.argv[1], "utf8");
vm.runInNewContext(source, {
  window: {
    location: { pathname: "/D:/PSD%20Panel/index.html" },
    __adobe_cep__: { evalScript(code, done) { calls.push({ code, done }); } },
    psdPngAlphaBox: () => ({ w: 500, h: 200, l: 14, t: 6, r: 155, b: 51 })
  },
  document: { getElementById: element, createElement: () => ({}) },
  require: name => {
    if (name === "child_process") { return {}; }
    assert.equal(name, "fs");
    return { readFileSync(path) {
      assert.ok(["D:/PSD Panel/jsx/sync_subcomps.jsx", "D:/PSD Panel/jsx/label_links.jsx", "art.png"].includes(path), path);
      return "stub";
    } };
  }
});
const button = element("fitActive"), padding = element("activeFitPadding");
const status = element("activeFitResult");
padding.value = "1.5";
button.onclick();
assert.equal(focused, true);
assert.equal(calls.length, 0);
assert.equal(status["data-kind"], "error");
padding.value = "24";
button.onclick();
assert.equal(button.disabled, true);
assert.equal(padding.disabled, true);
assert.equal(element("syncSub").disabled, true);
assert.equal(calls[0].code, "stub\npsdListActiveFitFootage();");
button.onclick();
assert.equal(calls.length, 1);
calls[0].done("OK_LIST|41|art.png");
assert.equal(calls[1].code, 'stub\npsdFitActiveComp(24,"art.png>500,200,14,6,155,51",41);');
calls[1].done("OK|width=186|height=92|instances=2");
assert.equal(button.disabled, false);
assert.equal(padding.disabled, false);
assert.equal(status["data-kind"], "success");
assert.match(status.textContent, /186 × 92 px/);
button.onclick();
calls[2].done("ERR_NO_ACTIVE_COMP|");
assert.equal(calls.length, 3);
assert.equal(button.disabled, false);
assert.equal(status["data-kind"], "error");
assert.match(status.textContent, /打开要调整的合成/);
const labels=element("labelLinks");
labels.onclick();
assert.equal(calls[3].code, "stub\npsdLabelActiveComp();");
assert.equal(labels.disabled,true);
assert.equal(button.disabled,true);
calls[3].done("OK|2|6|5|0|0");
assert.match(element("labelResult").textContent,/2 组 · 6 层/);
assert.equal(labels.disabled,false);
labels.onclick();
calls[4].done("NO_COMP");
assert.match(element("labelResult").textContent,/请先打开一个合成/);
"""
        done = subprocess.run(
            ["node", "-e", harness, os.path.join(PKG, "ae_panel", "js", "main.js")],
            capture_output=True, encoding="utf-8", timeout=20)
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_structure_channel_copy_has_no_jargon(self):
        import re
        html = _src("ae_panel/index.html")
        main = _src("ae_panel/js/main.js")
        # 结构行默认空，结论只从状态文件通道来，不写死在面板里
        self.assertIn('<div id="structure" class="hint"></div>', html)
        for line in main.splitlines():
            if "STRUCTURE" in line:
                self.assertFalse(any("\u4e00" <= c <= "\u9fff" for c in line),
                                 "结构结论不能写死在面板代码里：" + line)
        extra = []
        for line in (html + "\n" + main).splitlines():
            if "structure" not in line.lower():
                continue
            for a, b in re.findall(r"'([^'\n]*)'|\"([^\"\n]*)\"", line):
                s = a or b
                if any("\u4e00" <= c <= "\u9fff" for c in s):
                    extra.append(s)
            for text in re.findall(r">([^<>\n]*)", line):
                if any("\u4e00" <= c <= "\u9fff" for c in text):
                    extra.append(text)
        pieces = _panel_chinese_copy() + extra
        self.assertTrue(pieces, "没抽到中文文案，检查抽取方式")
        for text in pieces:
            for word in STRUCTURE_JARGON:
                self.assertNotIn(word, text,
                                 "面板文案「%s」含术语 %s" % (text, word))

class TestPanelWorker(unittest.TestCase):
    """The in-AE panel reads a flat KEY=VALUE file; ES3 has no JSON.parse."""

    def test_state_file_is_flat_complete_and_atomic(self):
        from psd_ae_parity import gui_worker
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "panel_state.txt")
            mirror = gui_worker.StateMirror(path)
            mirror.put_nowait({"type": "stage", "index": 2,
                               "say": "正在让 AE 画一张", "total": 4})
            mirror.put_nowait({"type": "done", "view": {
                "say": "做好啦，没有让任何地方变差",
                "next": "点「导入工程」", "score_0_100": 99,
                "score_label": "很像", "lamp": "green",
                "final_aep_path": None,
                "report_path": None}})
            with open(path, "r", encoding="utf-8") as handle:
                text = handle.read()
            lines = [ln for ln in text.splitlines() if ln]
            self.assertEqual(len(lines), len(gui_worker.KEYS))
            self.assertTrue(all("=" in ln for ln in lines), text)
            self.assertIn("PHASE=result", text)
            self.assertIn("SAY=做好啦，没有让任何地方变差", text)
            self.assertIn("SCORE=99", text)
            self.assertIn("FINISHED=1", text)
            self.assertFalse(os.path.exists(path + ".tmp"),
                             "atomic replace must leave no temp file")

    def test_worker_never_kills_adobe_processes(self):
        src = _src("gui_worker.py")
        for forbidden in ("taskkill", "psutil", "os.kill", "AfterFX.exe",
                          "aerender.exe"):
            self.assertNotIn(forbidden, src, forbidden)
        # AST check, not a text scan: the docstring legitimately says the
        # worker never touches app.project, which would be a false positive.
        project_access = [n for n in ast.walk(_tree("gui_worker.py"))
                          if isinstance(n, ast.Attribute)
                          and n.attr == "project"
                          and isinstance(n.value, ast.Name)
                          and n.value.id == "app"]
        self.assertEqual(project_access, [],
                         "the worker must never touch app.project")
        self.assertIn("GuiAdapter", src)

class TestAggregation(unittest.TestCase):
    """Real logic checks on fabricated artifacts - no AE, no real render."""

    def _adapter(self):
        import queue
        adapter = ga.GuiAdapter(ga.default_pkg_parent(),
                                ga.default_out_root(), queue.Queue())
        adapter._run_cli = lambda argv: json.dumps(
            {"mae": 0.3106, "ssim": 0.9915, "degraded_px": 0, "pass": True})
        return adapter

    def test_run_gives_a_plain_score_and_no_preview_images(self):
        from PIL import Image
        adapter = self._adapter()
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = tmp.replace("\\", "/")
            for sub in ("probe", "renders", "report", "aep"):
                os.makedirs(os.path.join(run_dir, sub), exist_ok=True)
            Image.new("RGB", (8, 8), (10, 20, 30)).save(
                os.path.join(run_dir, "probe", "truth_composite.png"))
            Image.new("RGBA", (8, 8), (11, 21, 31, 255)).save(
                os.path.join(run_dir, "renders", "x_baseline00000.tif"))
            stdout = json.dumps({"verdict": "PASS", "run_dir": run_dir,
                                 "final_aep": run_dir + "/aep/x.aep",
                                 "accepted": ["R7"]})
            view = adapter._aggregate("run", stdout, "", 0, run_dir, set())
            self.assertEqual(view["score_0_100"], 99)
            self.assertEqual(view["score_label"], "很像")
            self.assertEqual(view["lamp"], "green")
            self.assertNotIn("image_paths", view)
            self.assertTrue(view["say"].strip() and view["next"].strip())
            self.assertNotIn("MAE", view["say"] + view["next"])

    def test_inspect_is_read_only_and_scoreless(self):
        adapter = self._adapter()
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = tmp.replace("\\", "/")
            stdout = json.dumps({"status": "OK",
                                 "report": run_dir + "/report/inspect.json",
                                 "layers": 660})
            view = adapter._aggregate("inspect", stdout, "", 0, run_dir, set())
            self.assertIsNone(view["score_0_100"])
            self.assertEqual(view["lamp"], "green")
            self.assertIn("660", view["say"])
            self.assertTrue(view["next"].strip())

    def test_every_failure_verdict_has_two_plain_sentences(self):
        adapter = self._adapter()
        for verdict in ("FAIL_CLOSED", "TRUTH_EXPORT_FAILED",
                        "IMPORT_FAILED", "BASELINE_RENDER_FAILED"):
            with tempfile.TemporaryDirectory() as tmp:
                stdout = json.dumps({"verdict": verdict, "run_dir": ""})
                view = adapter._aggregate(
                    "run", stdout, "", 2, os.path.join(tmp, "runs"), set())
                self.assertEqual(view["lamp"], "red", verdict)
                self.assertTrue(view["say"].strip(), verdict)
                self.assertTrue(view["next"].strip(), verdict)

class TestDeliveryFiles(unittest.TestCase):
    """The standalone window was removed by explicit user request (17:04)."""

    def test_only_the_ae_panel_entry_remains(self):
        for name in ("启动工具.bat", "gui_app.py", "装在AE菜单.bat",
                     "ae_launcher.jsx"):
            self.assertFalse(os.path.exists(os.path.join(PKG, name)), name)
        for name in ("装在AE面板.bat", "panel_worker.bat"):
            self.assertTrue(os.path.isfile(os.path.join(PKG, name)), name)

    def test_panel_entry_bat_is_ascii(self):
        src = _src("装在AE面板.bat")
        self.assertTrue(src.isascii())
        self.assertIn("panel_installer", src)
        self.assertNotIn("gui_app", src)

    def test_worker_bat_is_ascii_and_hidden(self):
        src = _src("panel_worker.bat")
        self.assertTrue(src.isascii())
        self.assertIn("pythonw", src)
        self.assertIn("-m psd_ae_parity.gui_worker", src)

    def test_no_standalone_window_reference_in_panel_code(self):
        for name in ("ae_panel/index.html", "ae_panel/js/main.js",
                     "ae_panel/js/config.js", "panel_installer.py",
                     "gui_worker.py", "panel_worker.bat"):
            text = _src(name)
            self.assertNotIn("启动工具.bat", text, name)
            self.assertNotIn("gui_app", text, name)

    def test_no_gui_console_script(self):
        self.assertNotIn("psd-ae-parity-gui", _src("pyproject.toml"))
        self.assertIn("psd-ae-parity-install-panel", _src("pyproject.toml"))

    def test_modules_compile(self):
        for name in ("gui_adapter.py", "gui_worker.py",
                     "panel_installer.py"):
            path = os.path.join(PKG, name)
            done = subprocess.run(
                [sys.executable, "-m", "py_compile", path],
                cwd=PARENT, capture_output=True, text=True, timeout=60)
            self.assertEqual(done.returncode, 0, name + ": " + done.stderr)


class TestRuntimeBootstrap(unittest.TestCase):
    """Regression for the real-machine failure of 2026-12-02.

    Double-clicking the installer resolved `python` to a 0-byte Microsoft
    Store alias, printed "Python was not found", then still printed a success
    message. Every .bat must now use a validated interpreter recorded by the
    installer, and a failed install must never claim success.
    """

    BATS = ("装在AE面板.bat", "panel_worker.bat", "inspect.bat", "repair.bat")

    def test_all_bats_are_ascii(self):
        for name in self.BATS:
            raw = open(os.path.join(PKG, name), "rb").read()
            self.assertTrue(all(c < 128 for c in raw), name)

    def test_no_bat_trusts_bare_python_from_path(self):
        for name in self.BATS:
            src = _src(name)
            self.assertNotIn("python -m psd_ae_parity", src, name)
            self.assertNotIn("pythonw -m psd_ae_parity", src, name)
            self.assertTrue('"%PY%" -m' in src or '"%PW%" -m' in src, name)

    def test_installer_bat_validates_deps_and_rejects_store_alias(self):
        src = _src("装在AE面板.bat")
        self.assertIn("import psd_tools, PIL, numpy", src)
        self.assertIn("WindowsApps", src)
        self.assertIn("System32\\find.exe", src,
                      "跳过假 Python 的检查不能依赖 PATH 里是哪个 find")
        self.assertIn("runtime_python.txt", src)
        self.assertIn("where python", src)

    def test_failed_install_never_prints_success(self):
        src = _src("装在AE面板.bat")
        self.assertIn('if "%RC%"=="0" (', src)
        self.assertIn("INSTALL FAILED", src)
        self.assertIn("Nothing was installed", src)
        self.assertNotIn("standalone launcher", src)
        # the success line must be INSIDE the RC==0 branch, not after it
        branch = src.split('if "%RC%"=="0" (', 1)[1].split(") else (", 1)[0]
        self.assertIn("Restart After Effects", branch)

    def test_worker_bat_uses_recorded_interpreter(self):
        src = _src("panel_worker.bat")
        self.assertIn("runtime_python.txt", src)
        self.assertIn("pythonw.exe", src)
        self.assertIn("%~dpFpythonw.exe", src)
        self.assertIn("The panel runtime is missing", src)

    def test_runtime_file_is_machine_local_and_not_distributed(self):
        self.assertIn("exclude-package-data", _src("pyproject.toml"))
        self.assertIn('"runtime_python.txt"', _src("pyproject.toml"))

    def test_installer_reports_its_interpreter_and_checks_deps(self):
        src = _src("panel_installer.py")
        self.assertIn("_missing_deps", src)
        self.assertIn('obj["python"] = sys.executable', src)
        done = subprocess.run(
            [sys.executable, "-m", "psd_ae_parity.panel_installer", "--dry-run"],
            cwd=PARENT, capture_output=True, text=True, timeout=60,
            encoding="utf-8", errors="replace")
        self.assertEqual(done.returncode, 0, done.stderr)
        payload = json.loads(done.stdout)
        self.assertEqual(payload["python"], sys.executable)
        self.assertEqual(payload["deps_missing"], [], payload["deps_missing"])
        self.assertTrue(payload["player_debug_mode_ready"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
