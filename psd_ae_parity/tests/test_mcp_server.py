# -*- coding: utf-8 -*-
"""L0 tests for the zero-dependency MCP stdio server. Never launches AE."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
PACKAGE_PARENT = str(REPO_ROOT)
AE_ROOT = REPO_ROOT / "output" / "ae_parity"
CORPUS_FIXTURE = AE_ROOT / "12_corpus_oos" / "psd" / "photoshop" / "adjustments" / "rgb8" / "baseline-layer-copy.psd"
OUT_ROOT = AE_ROOT / "13_toolchain_runs"


class MCPServer:
    def __init__(self):
        env = dict(os.environ)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env.pop("PSP_MCP_ALLOW_AE", None)
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "psd_ae_parity.mcp_server"],
            cwd=PACKAGE_PARENT, env=env, stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, encoding="utf-8", errors="replace", bufsize=1)

    def rpc(self, method, params=None, mid=1, notification=False):
        msg = {"jsonrpc": "2.0", "method": method}
        if not notification:
            msg["id"] = mid
        if params is not None:
            msg["params"] = params
        self.proc.stdin.write(json.dumps(msg, ensure_ascii=False) + "\n")
        self.proc.stdin.flush()
        if notification:
            return None
        line = self.proc.stdout.readline()
        if not line:
            raise RuntimeError("MCP server closed stdout; stderr=" +
                               (self.proc.stderr.read() or "")[:500])
        return json.loads(line)

    def close(self):
        try:
            self.proc.stdin.close()
            self.proc.terminate()
            self.proc.wait(timeout=10)
        except Exception:
            try:
                self.proc.kill()
            except Exception:
                pass


class MCPL0Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = MCPServer()

    @classmethod
    def tearDownClass(cls):
        cls.srv.close()

    def test_initialize(self):
        r = self.srv.rpc("initialize", {
            "protocolVersion": "2024-11-05", "capabilities": {},
            "clientInfo": {"name": "l0-test", "version": "1.0"}}, mid=1)
        self.assertEqual(r["result"]["protocolVersion"], "2024-11-05")
        self.assertEqual(r["result"]["serverInfo"]["name"], "psd-ae-parity")
        self.assertIn("tools", r["result"]["capabilities"])

    def test_tools_list(self):
        r = self.srv.rpc("tools/list", {}, mid=2)
        names = [t["name"] for t in r["result"]["tools"]]
        self.assertEqual(names, ["psd_ae_status", "psd_ae_inspect",
                                 "psd_ae_run", "psd_ae_verify",
                                 "psd_ae_manifest"])
        for tool in r["result"]["tools"]:
            with self.subTest(tool=tool["name"]):
                self.assertEqual(tool["inputSchema"]["type"], "object")

    def test_status_reports_ae_blocked(self):
        r = self.srv.rpc("tools/call", {"name": "psd_ae_status", "arguments": {}}, mid=3)
        payload = json.loads(r["result"]["content"][0]["text"])
        self.assertFalse(payload["ae_launch_enabled"])
        self.assertEqual(payload["kernel"], "python -m psd_ae_parity.psd_ae_parity")
        self.assertIn("psd_ae_run", payload["tools"])

    def test_run_with_allow_ae_is_blocked_by_default(self):
        r = self.srv.rpc("tools/call", {
            "name": "psd_ae_run",
            "arguments": {"psd": str(CORPUS_FIXTURE), "out": str(OUT_ROOT),
                          "allow_ae": True}}, mid=4)
        self.assertTrue(r["result"]["isError"])
        payload = json.loads(r["result"]["content"][0]["text"])
        self.assertEqual(payload["error"], "AE_LAUNCH_BLOCKED")
        self.assertIn("safe_alternative", payload)

    def test_inspect_tool_roundtrip_without_ae(self):
        if not CORPUS_FIXTURE.is_file():
            self.skipTest("corpus fixture missing: " + str(CORPUS_FIXTURE))
        r = self.srv.rpc("tools/call", {
            "name": "psd_ae_inspect",
            "arguments": {"psd": str(CORPUS_FIXTURE), "out": str(OUT_ROOT),
                          "profile": "detect"}}, mid=5)
        self.assertFalse(r["result"]["isError"])
        payload = json.loads(r["result"]["content"][0]["text"])
        self.assertEqual(payload["returncode"], 0)
        self.assertIn('"status": "OK"', payload["stdout"])
        self.assertIn('"ae_launched": false', payload["stdout"])

    def test_notification_has_no_reply(self):
        self.srv.rpc("notifications/initialized", {}, notification=True)
        r = self.srv.rpc("ping", {}, mid=6)
        self.assertEqual(r["result"], {})


if __name__ == "__main__":
    unittest.main()
