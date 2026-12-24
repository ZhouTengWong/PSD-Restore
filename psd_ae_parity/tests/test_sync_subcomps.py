# -*- coding: utf-8 -*-
"""W6: sync size / frame rate / time settings of descendant sub-compositions.

Static checks only (no Adobe host needed). The AE-side semantics and the
"0 pixel difference in the parent" invariant are proven by the W6 evidence
run recorded in output/rebuild/build/report_W6.md.

Markers inside sync_subcomps.jsx are part of the contract with the panel:
  // @sync:flag size      -> comp.width / comp.height writes
  // @sync:flag fps       -> comp.frameRate write
  // @sync:flag time      -> comp.duration / comp.displayStartTime writes
  // @sync:guard          -> try/finally that pairs begin/endUndoGroup
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(HERE)
PARENT = os.path.dirname(PKG)
if PARENT not in sys.path:
    sys.path.insert(0, PARENT)

JSX_REL = "ae_panel/jsx/sync_subcomps.jsx"
MARKER = "@sync:"  # contract markers live in the jsx comments
PANEL_HTML = "ae_panel/index.html"
PANEL_MAIN = "ae_panel/js/main.js"
ACORN_DIR = os.path.join(PARENT, "output", "rebuild", "w6", "tools")
# Files whose ES5+ syntax must be ignored: this test's own pattern list.
ES3_SKIP = {"test_sync_subcomps.py"}


def _src(name: str) -> str:
    with open(os.path.join(PKG, name), "r", encoding="utf-8") as handle:
        return handle.read()


def _jsx() -> str:
    return _src(JSX_REL)


# --- ES5+/ES6 syntax that ExtendScript (ES3) cannot parse --------------------
ES3_FORBIDDEN = (
    r"(?<![\w$.])let\s+[A-Za-z_$]",          # let x
    r"(?<![\w$.])const\s+[A-Za-z_$]",        # const x
    r"=>",                                    # arrow
    r"`",                                     # template literal
    r"(?<![\w$.])class\s+[A-Za-z_$]",        # class
    r"\.\.\.",                                # spread / rest
    r"(?<![\w$.])of\s+[A-Za-z_$]",           # for..of  (heuristic)
    r"\?\.",                                  # optional chaining
    r"\?\?",                                  # nullish coalescing
    r"JSON\.(parse|stringify)",               # not in ExtendScript
    r"Object\.(keys|assign|freeze|defineProperty)",
    r"Array\.isArray",
    r"\.forEach\(", r"\.map\(", r"\.filter\(", r"\.trim\(",
    r"\bPromise\b",
)


def es3_violations(text: str) -> list:
    """Return [(line_no, pattern, line)] for ES5+ constructs (comments ignored)."""
    body = re.sub(r"/\*.*?\*/", lambda m: "\n" * m.group(0).count("\n"),
                  text, flags=re.S)
    out = []
    for no, line in enumerate(body.splitlines(), 1):
        code = line.split("//", 1)[0]
        for pattern in ES3_FORBIDDEN:
            if re.search(pattern, code):
                out.append((no, pattern, line.strip()))
                break
    return out


class TestJsxContract(unittest.TestCase):
    def test_file_is_ascii_and_single_global_function(self):
        text = _jsx()
        self.assertTrue(text.isascii(), "jsx goes through evalScript: ASCII only")
        self.assertEqual(
            len(re.findall(r"^function psdSyncSubComps\(", text, flags=re.M)), 1)
        self.assertIn("psdSyncSubComps(sizeFlag, fpsFlag, timeFlag, sizeMode, margin, hints)", text)

    def test_one_line_result_codes(self):
        text = _jsx()
        for code in ("ERR_NO_PROJECT", "ERR_NO_SELECTION", "ERR_NOT_COMP",
                     "ERR_NOTHING_TO_SYNC", "ERR_NO_FLAG", "ERR|"):
            self.assertIn('"' + code, text, code)
        self.assertIn('return "OK|comps=" + n', text)
        self.assertIn('"|size=" + nSize', text)
        self.assertIn('"|fps=" + nFps', text)
        self.assertIn('"|time=" + nTime', text)
        # one line, no embedded newline in the reply
        for line in text.splitlines():
            if "return \"OK|" in line or "return \"ERR" in line:
                self.assertNotIn("\\n", line)

    def test_flags_are_independent(self):
        text = _jsx()
        self.assertIn("var wantSize = !!sizeFlag, wantFps = !!fpsFlag, "
                      "wantTime = !!timeFlag;", text)
        # each branch guarded by its own flag
        self.assertRegex(text, r"if \(wantSize && !fitMode\) \{")
        self.assertRegex(text, r"if \(wantFps\) \{")
        self.assertRegex(text, r"if \(wantTime\) \{")
        # nothing ticked -> readable error, before any write
        self.assertIn("if (!listMode && !wantSize && !wantFps && !wantTime) { return \"ERR_NO_FLAG|\"; }",
                      text)
        no_flag = text.index("ERR_NO_FLAG")
        self.assertLess(no_flag, text.index("beginUndoGroup"),
                        "must refuse before opening the undo group")

    def test_size_flag_sets_frame_and_keeps_content_put(self):
        text = _jsx()
        start = text.index("/* " + MARKER + "flag size")
        end = text.index("/* " + MARKER + "flag fps")
        body = text[start:end]
        self.assertIn("comp.width = base.width;", body)
        self.assertIn("comp.height = base.height;", body)
        # the measured fix: layers INSIDE the resized comp keep their place in
        # the picture, and EVERY instance's anchor is re-set from values read
        # before the resize (never only one instance, never position math)
        self.assertIn("instancesOf(comp)", body)
        self.assertIn("fitContents(comp, sdx, sdy)", body)
        self.assertLess(body.index("instancesOf(comp)"), body.index("comp.width ="),
                        "instances must be read BEFORE the frame changes")
        self.assertIn("shiftBy(insts[q].prop, insts[q].cap, sdx, sdy)", body)
        # it never scales a layer instead of resizing (that would distort)
        for bad in (".scale =", ".resolutionFactor", "layers.add", ".remove("):
            self.assertNotIn(bad, body, "size branch: " + bad)

    def test_size_only_writes_shifts_computed_from_captured_values(self):
        text = _jsx()
        # all transform writes go through shiftBy() (one setValue, one
        # setValueAtKey); no hand-made position math on the parent layer
        writes = re.findall(r"([\w.]+)\.setValue\(", text)
        self.assertEqual(writes, ["prop", "m.prop", "pat.prop"])
        self.assertEqual(text.count(".setValueAtKey("), 1)
        self.assertNotIn("where[", text)
        # layers with a layer parent follow it; no scale factor on the shift
        self.assertIn("if (hasParent) {", text)
        self.assertIn("continue;", text)
        # 3D layers / cameras / lights are re-centred by AE itself (measured:
        # shifting them too moves them twice) -> they are skipped
        self.assertIn("lyr instanceof CameraLayer || lyr instanceof LightLayer", text)
        self.assertIn("lyr.threeDLayer === true", text)
        self.assertNotIn("sc0", text)
        # base comp is never resized, so its own layers are never touched
        self.assertIn("seen[String(base.id)] = true;", text)

    def test_time_flag_covers_duration_and_start(self):
        text = _jsx()
        start = text.index("/* " + MARKER + "flag time")
        body = text[start:text.index("return \"OK|comps=\"")]
        self.assertIn("comp.duration = target;", body)
        self.assertIn("comp.displayStartTime = start;", body)
        self.assertIn("base.duration", text)
        self.assertIn("base.displayStartTime", text)

    def test_never_opens_creates_saves_or_closes_anything(self):
        text = _jsx()
        for bad in ("app.open", "app.newProject", "app.project.save",
                    ".saveWithDialog", ".close(", "renderQueue", "app.quit",
                    "aerender", "system.callSystem", "app.executeCommand"):
            self.assertNotIn(bad, text, "sync_subcomps.jsx: " + bad)
        # only comp properties are written
        writes = re.findall(r"\bcomp\.([A-Za-z]+)\s*=", text)
        self.assertEqual(sorted(set(writes)),
                         ["displayStartTime", "duration", "frameRate",
                          "height", "width"])

    def test_undo_group_is_paired_through_try_finally(self):
        text = _jsx()
        self.assertEqual(text.count("app.beginUndoGroup"), 1)
        self.assertEqual(text.count("app.endUndoGroup"), 1)
        guard = text[text.index("/* " + MARKER + "guard "):]
        self.assertIn("try { app.beginUndoGroup(", guard)
        self.assertIn("undoOpen = true;", guard)
        self.assertIn("} finally {", guard)
        finish = guard[guard.index("} finally {"):]
        self.assertIn("if (undoOpen) {", finish)
        self.assertIn("try { app.endUndoGroup(); } catch", finish)
        # every early return happens before the group opens
        pre = text[:text.index("/* " + MARKER + "guard ")]
        for snippet in ("ERR_NO_PROJECT", "ERR_NO_SELECTION", "ERR_NOT_COMP",
                        "ERR_NOTHING_TO_SYNC", "ERR_NO_FLAG"):
            self.assertIn('"' + snippet, pre, snippet)

    def test_walk_is_recursive_deduplicated_and_cycle_safe(self):
        text = _jsx()
        self.assertIn("queue.push(base);", text)
        self.assertIn("queue.shift()", text)
        self.assertIn("if (seen[kid]) { continue; }", text)
        self.assertIn("seen[kid] = true;", text)
        self.assertIn("src instanceof CompItem", text)
        # the reference comp itself is never a target
        self.assertIn("seen[String(base.id)] = true;", text)

    def test_es3_syntax_subset(self):
        violations = es3_violations(_jsx())
        self.assertEqual(violations, [], "ES5+ syntax in jsx: %r" % (violations,))

    def test_es3_checker_rejects_known_es5_lines(self):
        """The checker must be able to FAIL, otherwise it proves nothing."""
        bad = ("var a = 1;\nlet b = 2;\nconst c = 3;\n"
               "var f = function () { return 1; };\nvar g = () => 1;\n"
               "var s = `x`;\nJSON.parse('{}');\n")
        lines = [no for no, _, _ in es3_violations(bad)]
        self.assertEqual(lines, [2, 3, 5, 6, 7])

    @unittest.skipUnless(
        os.path.isfile(os.path.join(ACORN_DIR, "node_modules", "acorn", "package.json"))
        and shutil.which("node"), "acorn (output/rebuild/w6/tools) or node missing")
    def test_es3_parses_with_acorn(self):
        script = os.path.join(ACORN_DIR, "es3check.js")
        env = dict(os.environ, ACORN_DIR=ACORN_DIR.replace("\\", "/"))
        done = subprocess.run(
            ["node", script, os.path.join(PKG, JSX_REL),
             os.path.join(PKG, "ae_panel", "jsx", "import_aep.jsx")],
            capture_output=True, text=True, timeout=120, env=env)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("ES3_OK", done.stdout)


class TestPanelWiring(unittest.TestCase):
    def test_three_checkboxes_and_one_button(self):
        html = _src(PANEL_HTML)
        for cid in ('id="syncSize"', 'id="syncFps"', 'id="syncTime"',
                    'id="syncSub"'):
            self.assertIn(cid, html, cid)
        sync = html.split('<details id="sync"', 1)[1].split('</details>', 1)[0]
        self.assertEqual(sync.count('<input type="checkbox"'), 3)
        self.assertIn("同步子合成", html)
        self.assertIn("在 AE 中选定上一级合成", html)
        self.assertRegex(html, r'<details id="sync"[^>]*>')
        for cid in ("syncSize", "syncFps", "syncTime"):
            self.assertNotIn(f'id="{cid}" checked', html)

    def test_panel_calls_the_jsx_and_shows_the_result(self):
        main = _src(PANEL_MAIN)
        self.assertIn("jsx/sync_subcomps.jsx", main)
        self.assertIn("function syncSubComps", main)
        self.assertIn("psdSyncSubComps(", main)
        start = main.index("function syncSubComps")
        body = main[start:main.index("function refreshConversionControls", start)]
        for token in ("host.evalScript", "syncSize", "syncFps", "syncTime",
                      "syncMessage", "syncOut("):
            self.assertIn(token, body, token)
        # the sync result must NOT overwrite the last conversion's lines
        self.assertNotIn("say(", body)
        self.assertNotIn("$('next')", body)
        self.assertIn('id="syncResult"', _src(PANEL_HTML))
        imp_start = main.index("function importIntoCurrentProject")
        imp_end = main.index("function syncSubComps")
        sync_end = main.index("function poll", start)
        self.assertEqual(main.count("evalScript"),
                         main[imp_start:imp_end].count("evalScript")
                         + main[start:sync_end].count("evalScript"),
                         "evalScript only inside the two explicit actions")
        for code in ("ERR_NO_SELECTION", "ERR_NOT_COMP", "ERR_NOTHING_TO_SYNC",
                     "ERR_NO_FLAG", "ERR_NO_PROJECT"):
            self.assertIn(code, main, code)

    def test_button_is_gated_on_at_least_one_flag(self):
        main = _src(PANEL_MAIN)
        self.assertIn("function anySyncFlag", main)
        self.assertIn("$('syncSub').disabled", main)
        for cid in ("syncSize", "syncFps", "syncTime"):
            self.assertIn("'" + cid + "'", main, cid)
        self.assertIn("ERR_NO_FLAG", main)

    def test_panel_copy_stays_plain(self):
        blob = _src(PANEL_HTML) + "\n" + _src(PANEL_MAIN)
        blob = re.sub(r"/\*.*?\*/", " ", blob, flags=re.S)
        pieces = []
        for a, b in re.findall(r"'([^'\n]*)'|\"([^\"\n]*)\"", blob):
            s = a or b
            if any("\u4e00" <= c <= "\u9fff" for c in s):
                pieces.append(s)
        for text in re.findall(r">([^<>\n]*)", blob):
            if any("\u4e00" <= c <= "\u9fff" for c in text):
                pieces.append(text)
        self.assertTrue(pieces)
        for word in ("Item", "CompItem", "duration", "frameRate", "evalScript",
                     "undefined", "null"):
            for text in pieces:
                self.assertNotIn(word, text, "面板文案「%s」混进了 %s" % (text, word))


class TestInstaller(unittest.TestCase):
    def test_installer_manifest_includes_the_new_jsx(self):
        src = _src("panel_installer.py")
        self.assertIn("os.walk(SRC)", src)
        self.assertTrue(os.path.isfile(os.path.join(PKG, JSX_REL)))

    def test_dry_run_lists_the_new_jsx(self):
        done = subprocess.run(
            [sys.executable, "-m", "psd_ae_parity.panel_installer", "--dry-run"],
            cwd=PARENT, capture_output=True, text=True, timeout=120,
            encoding="utf-8", errors="replace")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("jsx/sync_subcomps.jsx", done.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
