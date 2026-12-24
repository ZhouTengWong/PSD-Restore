# -*- coding: utf-8 -*-
"""Zero-dependency MCP server (stdio JSON-RPC 2.0) for psd_ae_parity.

Product form decision (see plan.json::final_form):
    CLI / Python package = authoritative kernel (rules, gates, guards)
    MCP server           = product-facing access layer for AI agents
    AE UXP / CEP panel   = NOT built (interaction shell only, no parity gain)

Safety rails:
  * The server NEVER launches After Effects on its own.
  * psd_ae_run is INSPECT-ONLY unless BOTH the caller passes allow_ae=true
    AND the server was started with PSP_MCP_ALLOW_AE=1.
  * All CLI output is captured in a subprocess so the tool's stdout never
    pollutes the MCP stdio protocol channel.
  * No third-party package is imported. MCP is JSON-RPC 2.0 over stdio.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import traceback
from typing import Any, Dict, List

PACKAGE_PARENT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROTOCOL_VERSION = "2024-11-05"
SERVER_NAME = "psd-ae-parity"
SERVER_VERSION = "1.0.0"
AE_ALLOWED = os.environ.get("PSP_MCP_ALLOW_AE", "0") == "1"


def _str(value: Any, default: str = "") -> str:
    return str(value) if value is not None else default


def _run_cli(args: List[str], timeout: int = 900) -> Dict[str, Any]:
    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    try:
        proc = subprocess.run(
            [sys.executable, "-m", "psd_ae_parity.psd_ae_parity"] + args,
            cwd=PACKAGE_PARENT, env=env, capture_output=True,
            timeout=timeout, text=True, encoding="utf-8", errors="replace")
        return {"returncode": proc.returncode,
                "stdout": proc.stdout or "", "stderr": proc.stderr or ""}
    except subprocess.TimeoutExpired:
        return {"returncode": -1, "stdout": "", "stderr": "CLI_TIMEOUT"}
    except Exception as exc:
        return {"returncode": -1, "stdout": "", "stderr": str(exc)}


def _tool_result(payload: Any, is_error: bool = False) -> Dict[str, Any]:
    return {"content": [{"type": "text",
                         "text": json.dumps(payload, ensure_ascii=False, indent=1)}],
            "isError": bool(is_error)}


TOOLS: List[Dict[str, Any]] = [
    {
        "name": "psd_ae_status",
        "description": "Report toolkit version, guardrail state and whether AE launches are enabled. Read-only, no files, no After Effects.",
        "inputSchema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "psd_ae_inspect",
        "description": "Read-only PSD descriptor + rule probe. Never launches After Effects. Returns structure, rule hits, oracle availability and fail-closed reasons.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "psd": {"type": "string", "description": "Absolute path to a .psd file"},
                "out": {"type": "string", "description": "Output ROOT directory (a run_id subdir is created)"},
                "ae_tsv": {"type": "string", "description": "Optional existing AE C/L/M structure dump for the geometry gate"},
                "profile": {"type": "string", "description": "detect | safe | strict"},
            },
            "required": ["psd", "out"],
        },
    },
    {
        "name": "psd_ae_run",
        "description": "Full PSD -> AEP parity pipeline. INSPECT-ONLY by default. Launching After Effects requires allow_ae=true AND server env PSP_MCP_ALLOW_AE=1.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "psd": {"type": "string"},
                "out": {"type": "string"},
                "allow_ae": {"type": "boolean", "default": False},
                "comp": {"type": "string", "description": "Top comp name; default is the PSD filename stem"},
                "profile": {"type": "string"},
                "skip_render": {"type": "boolean", "default": False},
            },
            "required": ["psd", "out"],
        },
    },
    {
        "name": "psd_ae_verify",
        "description": "Zero-regression A/B on existing frames: MAE, SSIM, degraded_px, pass. Read-only except the report JSON.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "truth": {"type": "string"},
                "ref_frame": {"type": "string"},
                "new_frame": {"type": "string"},
                "out": {"type": "string"},
            },
            "required": ["truth", "ref_frame", "new_frame"],
        },
    },
    {
        "name": "psd_ae_manifest",
        "description": "Classify every .aep under an experiment root into recommended / stage_recommended / rejected / diagnostic / intermediate, with sha256.",
        "inputSchema": {
            "type": "object",
            "properties": {"ae_root": {"type": "string"}, "out": {"type": "string"}},
            "required": ["ae_root", "out"],
        },
    },
]


def _status() -> Dict[str, Any]:
    plan_path = os.path.join(PACKAGE_PARENT, "psd_ae_parity", "plan.json")
    plan = {}
    try:
        with open(plan_path, "r", encoding="utf-8") as handle:
            plan = json.load(handle)
    except Exception:
        pass
    incident = plan.get("p0_incident", {})
    return {
        "server": SERVER_NAME, "version": SERVER_VERSION,
        "protocol_version": PROTOCOL_VERSION,
        "kernel": "python -m psd_ae_parity.psd_ae_parity",
        "tools": [t["name"] for t in TOOLS],
        "ae_launch_enabled": AE_ALLOWED,
        "ae_launch_gate": "allow_ae=true AND PSP_MCP_ALLOW_AE=1",
        "guardrails": {"pid_protection": True, "kill_only_new_windowless": True,
                       "isolation_abort_required": True},
        "last_incident": {"status": incident.get("status"),
                          "severity": incident.get("severity")},
        "plan_final_form": plan.get("final_form", {}).get("decision"),
        "note": "MCP is an access layer only. It does not replace the AE execution channel (ae_headless + JSX).",
    }


def _call_tool(name: str, args: Dict[str, Any]) -> Dict[str, Any]:
    if name == "psd_ae_status":
        return _tool_result(_status())
    common: List[str] = []
    if args.get("profile"):
        common += ["--profile", _str(args["profile"])]
    if name == "psd_ae_inspect":
        cli = ["inspect", "--psd", _str(args["psd"]), "--out", _str(args["out"])]
        if args.get("ae_tsv"):
            cli += ["--ae-tsv", _str(args["ae_tsv"])]
        res = _run_cli(common + cli)
    elif name == "psd_ae_run":
        want_ae = bool(args.get("allow_ae", False))
        if want_ae and not AE_ALLOWED:
            return _tool_result({
                "error": "AE_LAUNCH_BLOCKED",
                "reason": "allow_ae=true requires the server to be started with PSP_MCP_ALLOW_AE=1",
                "safe_alternative": "call psd_ae_inspect, or rerun without allow_ae for INSPECT_ONLY",
            }, True)
        cli = ["run", "--psd", _str(args["psd"]), "--out", _str(args["out"])]
        if want_ae:
            cli.append("--allow-ae")
        if args.get("comp"):
            cli += ["--comp", _str(args["comp"])]
        if args.get("skip_render"):
            cli.append("--skip-render")
        res = _run_cli(common + cli, timeout=1800)
        res["ae_launch_enabled"] = AE_ALLOWED
        if want_ae:
            res["warning"] = ("After Effects will be launched with PID protection; "
                              "verify the GUI snapshot in the run report.")
    elif name == "psd_ae_verify":
        cli = ["verify", "--truth", _str(args["truth"]),
               "--ref-frame", _str(args["ref_frame"]),
               "--new-frame", _str(args["new_frame"])]
        if args.get("out"):
            cli += ["--out", _str(args["out"])]
        res = _run_cli(cli)
    elif name == "psd_ae_manifest":
        res = _run_cli(["manifest", "--ae-root", _str(args["ae_root"]),
                        "--out", _str(args["out"])])
    else:
        return _tool_result({"error": "UNKNOWN_TOOL", "name": name}, True)
    return _tool_result(res, is_error=(res.get("returncode", -1) not in (0, 2)))


def _handle(msg: Dict[str, Any]):
    method = msg.get("method")
    mid = msg.get("id")
    if mid is None and isinstance(method, str) and method.startswith("notifications/"):
        return None
    params = msg.get("params") or {}
    if method == "initialize":
        result = {"protocolVersion": PROTOCOL_VERSION,
                  "capabilities": {"tools": {"listChanged": False}},
                  "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION}}
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": TOOLS}
    elif method == "tools/call":
        name = _str(params.get("name"))
        args = params.get("arguments") or {}
        return {"jsonrpc": "2.0", "id": mid,
                "result": _call_tool(name, args)}
    elif method == "resources/list":
        result = {"resources": []}
    elif method == "prompts/list":
        result = {"prompts": []}
    else:
        return {"jsonrpc": "2.0", "id": mid,
                "error": {"code": -32601, "message": "Method not found: " + _str(method)}}
    return {"jsonrpc": "2.0", "id": mid, "result": result}


def main() -> int:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            sys.stderr.write("BAD_JSON\n")
            sys.stderr.flush()
            continue
        try:
            reply = _handle(msg)
        except Exception:
            reply = {"jsonrpc": "2.0", "id": msg.get("id"),
                     "error": {"code": -32603,
                               "message": traceback.format_exc(limit=2)}}
        if reply is not None:
            sys.stdout.write(json.dumps(reply, ensure_ascii=False) + "\n")
            sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
