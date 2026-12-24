# -*- coding: utf-8 -*-
"""PSD -> AE parity AEP artifact manifest (DELIVERABLE 5).

Purpose
-------
Scan an existing ``output/ae_parity`` tree read-only and produce a machine
readable list of every ``.aep`` classified as recommended / stage_recommended /
rejected / intermediate / diagnostic, with streamed SHA256, byte size, stage,
source PSD and the JSON evidence behind every recommendation mark.

Recommendation evidence (all read from summary JSON, never hardcoded AEP names)
------------------------------------------------------------------------------
FINAL_RECOMMENDED
  * ``10_oos_junei/summary_oos.json :: final_deliverable.aep``
    (plus ``final_deliverable.metrics``: mae / ssim_lum_global / degraded_px /
    census_delta ...).
  * ``09_error_budget/summary_v19a.json`` -- every dict carrying
    ``"recommended": true``; the version token from its ``tag`` is mapped to a
    real AEP via the JSON's ``recommended_project`` field, with a
    ``*<token>*.aep`` glob fallback (rejected/ and diag/ excluded).
STAGE_RECOMMENDED (historical / superseded, explicitly NOT final)
  * ``05_fillfix/summary.json :: recommended_aep`` / ``recommended_project``,
    ``08_inner_styles/summary.json``, ``09_error_budget/summary.json``.
  * Any other ``summary*.json`` key containing ``recommend`` whose value ends
    in ``.aep`` (e.g. 06_pattern_phase's ``recommended_project_still``).
  * ``10_oos_junei/summary_oos.json :: artifacts`` strings ending in
    ``"(RECOMMENDED)"`` (wildcard patterns are ignored, not guessed).

Classification priority (first match wins)
------------------------------------------
  1. path contains ``/rejected/``              -> rejected
  2. path contains ``/diag/``                  -> diagnostic
  3. basename in FINAL_RECOMMENDED             -> recommended
  4. basename in STAGE_RECOMMENDED             -> stage_recommended
  5. otherwise                                 -> intermediate

``source_psd``: ``10_oos_junei`` -> ``局内.psd``; other numbered primary
stages (``02_ae`` / ``09_error_budget`` / ...) -> ``标点.psd``; anything else
-> ``unknown``.

Implementation: pure stdlib, streamed 1 MiB SHA256 blocks, all paths use
forward slashes, JSON is UTF-8 / ensure_ascii=False. ``build_manifest`` does
NOT write anything when ``out_path`` is None; unreadable JSON, missing fields,
ambiguous marks and hash failures are reported in ``summary.notes`` /
``summary.sha256_failures`` instead of raising.
"""

import os
import json
import hashlib
import glob
import re
import argparse
import datetime

# Derived from this file's location; never a hardcoded machine path. The CLI
# and build_manifest() always take ae_root from their caller.
ROOT_DEFAULT = os.path.normpath(
    os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir, "output", "ae_parity")
)

FINAL_OOS_SUMMARY = "10_oos_junei/summary_oos.json"
FINAL_V19A_SUMMARY = "09_error_budget/summary_v19a.json"
STAGE_SUMMARY_RELS = (
    "05_fillfix/summary.json",
    "08_inner_styles/summary.json",
    "09_error_budget/summary.json",
)
STATUS_KEYS = ("recommended", "stage_recommended", "rejected", "intermediate", "diagnostic")
_RANK = {"STAGE_RECOMMENDED": 1, "FINAL_RECOMMENDED": 2}
_GLOB_CHARS = set("*?{}[]")
_METRIC_KEY_RE = re.compile(r"mae|ssim|degraded|improved|le\d|gt\d|census|delta", re.I)


# --------------------------------------------------------------------------- #
# small helpers
# --------------------------------------------------------------------------- #
def _slashes(path):
    return str(path).replace("\\", "/")


def _rel(root, path):
    return _slashes(os.path.relpath(path, root))


def _join(root, rel):
    return os.path.join(root, *[p for p in _slashes(rel).split("/") if p])


def _guard(rel):
    return "/" + _slashes(rel)


def _iter_dicts(obj):
    if isinstance(obj, dict):
        yield obj
        for v in obj.values():
            for d in _iter_dicts(v):
                yield d
    elif isinstance(obj, list):
        for v in obj:
            for d in _iter_dicts(v):
                yield d


def _iter_kv(obj):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield (str(k), v)
            for kv in _iter_kv(v):
                yield kv
    elif isinstance(obj, list):
        for v in obj:
            for kv in _iter_kv(v):
                yield kv


def _basename(value):
    bn = _slashes(str(value).strip()).split("/")[-1]
    if not bn.lower().endswith(".aep") or any(c in bn for c in _GLOB_CHARS):
        return ""
    return bn


def _clean_aep_hits(root, token):
    """Glob fallback for a version tag; never looks inside rejected/ or diag/."""
    pat = os.path.join(root, "**", "*" + token + "*.aep")
    out = []
    for p in glob.glob(pat, recursive=True):
        if not os.path.isfile(p):
            continue
        rel = _rel(root, p)
        g = _guard(rel)
        if "/rejected/" in g or "/diag/" in g:
            continue
        out.append(rel)
    return sorted(set(out))


def _summary_rels(root):
    pat = os.path.join(root, "**", "summary*.json")
    rels = set()
    for p in glob.glob(pat, recursive=True):
        if os.path.isfile(p):
            rels.add(_rel(root, p))
    for r in STAGE_SUMMARY_RELS:
        rels.add(r)
    return sorted(rels)


# --------------------------------------------------------------------------- #
# public API
# --------------------------------------------------------------------------- #
def sha256_file(path, block=1 << 20):
    """Return the hex SHA256 of a file, read in 1 MiB streaming blocks."""
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            chunk = fh.read(block)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def load_json(path):
    """Return a JSON object as dict; {} for missing / corrupt / non-object."""
    try:
        with open(path, "r", encoding="utf-8-sig") as fh:
            data = json.load(fh)
    except (OSError, ValueError, UnicodeError, TypeError):
        return {}
    return data if isinstance(data, dict) else {}


def _resolve_recommended_true(root, entry, doc, notes, source_rel):
    """Map a {"recommended": true, "tag": ...} entry to a real AEP basename."""
    for v in entry.values():
        if isinstance(v, str):
            bn = _basename(v)
            if bn:
                return bn
    tag = ""
    for k in ("tag", "name", "label", "version", "id"):
        v = entry.get(k)
        if isinstance(v, str) and v.strip():
            tag = v
            break
    m = re.search(r"v\d+[a-z]*", tag, re.I)
    token = m.group(0) if m else ""
    rp = doc.get("recommended_project")
    if isinstance(rp, str):
        bn = _basename(rp)
        if bn and (not token or token.lower() in bn.lower()):
            return bn
    if token:
        hits = _clean_aep_hits(root, token)
        if hits:
            if len(hits) > 1:
                notes.append("ambiguous_version_glob: %s -> %s" % (source_rel, ";".join(hits)))
            return hits[0].split("/")[-1]
    notes.append("unresolved_recommended_true: %s (tag=%r)" % (source_rel, tag))
    return ""


def collect_recommendations(ae_root, notes=None, sources=None):
    """Return ``{aep_basename: {'status','source','metrics'}}`` from summary JSONs.

    ``status`` is ``FINAL_RECOMMENDED`` or ``STAGE_RECOMMENDED``. ``source`` is
    one JSON path relative to ``ae_root``; ``metrics`` is a dict (possibly {}).
    Optional ``notes`` / ``sources`` lists receive diagnostics and the full
    parsed-source log. Never raises on missing or broken input.
    """
    root = os.path.abspath(ae_root)
    notes = [] if notes is None else notes
    sources = [] if sources is None else sources
    recs = {}

    def add(bn, status, source, metrics=None):
        metrics = dict(metrics) if isinstance(metrics, dict) else {}
        # Full parsed-source log lives in summary.recommendation_sources;
        # summary.notes is reserved for diagnostics (missing/broken input).
        sources.append({"aep": bn, "status": status, "source": source,
                        "has_metrics": bool(metrics)})
        cur = recs.get(bn)
        if cur is None:
            recs[bn] = {"status": status, "source": source, "metrics": metrics}
        elif _RANK.get(status, 0) > _RANK.get(cur["status"], 0):
            recs[bn] = {"status": status, "source": source, "metrics": metrics}
        elif metrics and not cur["metrics"]:
            # Prefer the source that actually carries metrics.
            cur["metrics"] = metrics
            cur["source"] = source

    # -- FINAL 1: out-of-sample final_deliverable --------------------------- #
    oos = load_json(_join(root, FINAL_OOS_SUMMARY))
    if not oos:
        notes.append("missing_or_invalid_json: " + FINAL_OOS_SUMMARY)
    else:
        fd = oos.get("final_deliverable")
        if isinstance(fd, dict) and isinstance(fd.get("aep"), str):
            bn = _basename(fd["aep"])
            if bn:
                add(bn, "FINAL_RECOMMENDED", FINAL_OOS_SUMMARY,
                    fd.get("metrics") if isinstance(fd.get("metrics"), dict) else None)
            else:
                notes.append("unparsable_final_deliverable_aep: " + FINAL_OOS_SUMMARY)
        else:
            notes.append("missing_field: " + FINAL_OOS_SUMMARY + "::final_deliverable.aep")
        arts = oos.get("artifacts")
        if isinstance(arts, list):
            for item in arts:
                if isinstance(item, str) and item.rstrip().endswith("(RECOMMENDED)"):
                    raw = item.rstrip()[: -len("(RECOMMENDED)")].strip()
                    bn = _basename(raw)
                    if bn:
                        add(bn, "STAGE_RECOMMENDED", FINAL_OOS_SUMMARY)
                    else:
                        notes.append("ambiguous_recommended_artifact: %s -> %s"
                                     % (FINAL_OOS_SUMMARY, item))
        else:
            notes.append("missing_field: " + FINAL_OOS_SUMMARY + "::artifacts")

    # -- FINAL 2: every "recommended": true entry in summary_v19a.json ------ #
    v19 = load_json(_join(root, FINAL_V19A_SUMMARY))
    if not v19:
        notes.append("missing_or_invalid_json: " + FINAL_V19A_SUMMARY)
    else:
        n_true = 0
        for d in _iter_dicts(v19):
            if d.get("recommended") is not True:
                continue
            n_true += 1
            bn = _resolve_recommended_true(root, d, v19, notes, FINAL_V19A_SUMMARY)
            if bn:
                metrics = {}
                for k, v in d.items():
                    if (isinstance(k, str) and _METRIC_KEY_RE.search(k)
                            and isinstance(v, (int, float, str, dict, list))):
                        metrics[k] = v
                add(bn, "FINAL_RECOMMENDED", FINAL_V19A_SUMMARY, metrics)
        if n_true == 0:
            notes.append("no_recommended_true_entries: " + FINAL_V19A_SUMMARY)

    # -- STAGE: historical recommendations from the other summaries --------- #
    for rel in _summary_rels(root):
        if rel in (FINAL_OOS_SUMMARY, FINAL_V19A_SUMMARY):
            continue
        doc = load_json(_join(root, rel))
        if not doc:
            if os.path.isfile(_join(root, rel)):
                notes.append("empty_or_invalid_json: " + rel)
            else:
                notes.append("missing_json: " + rel)
            continue
        hits = 0
        for key, val in _iter_kv(doc):
            if "recommend" not in key.lower() or not isinstance(val, str):
                continue
            bn = _basename(val)
            if bn:
                add(bn, "STAGE_RECOMMENDED", rel)
                hits += 1
        if hits == 0 and rel in STAGE_SUMMARY_RELS:
            notes.append("missing_recommended_aep_field: " + rel)

    return recs


def classify_aep(path, ae_root, recs):
    """Build one artifact record for a single AEP following the priority rules."""
    root = os.path.abspath(ae_root)
    abs_path = os.path.abspath(path)
    rel = _rel(root, abs_path)
    guard = _guard(rel)
    base = os.path.basename(abs_path)
    rec = recs.get(base) if isinstance(recs, dict) else None

    # 1..5: first match wins; path rules override any recommendation mark.
    if "/rejected/" in guard:
        status = "rejected"
    elif "/diag/" in guard:
        status = "diagnostic"
    elif rec and rec.get("status") == "FINAL_RECOMMENDED":
        status = "recommended"
    elif rec and rec.get("status") == "STAGE_RECOMMENDED":
        status = "stage_recommended"
    else:
        status = "intermediate"

    parts = [p for p in rel.split("/") if p]
    stage = parts[0] if len(parts) > 1 else "unknown"
    if "10_oos_junei" in parts:
        source_psd = "局内.psd"
    elif (parts and re.match(r"^\d{2}_", parts[0])
          and "corpus" not in parts[0].lower() and "oos" not in parts[0].lower()):
        source_psd = "标点.psd"
    else:
        source_psd = "unknown"

    recommended_source = ""
    metrics_ref = ""
    note_bits = []
    if rec and status in ("recommended", "stage_recommended"):
        recommended_source = rec.get("source", "") or ""
        if rec.get("metrics"):
            metrics_ref = recommended_source.split(";")[0]
    if rec and status in ("rejected", "diagnostic"):
        note_bits.append("recommendation_overridden_by_path_rule")

    try:
        size = os.path.getsize(abs_path)
    except OSError as exc:
        size = 0
        note_bits.append("stat_failed: %s" % exc)
    try:
        digest = sha256_file(abs_path)
    except OSError as exc:
        digest = ""
        note_bits.append("sha256_failed: %s" % exc)

    return {
        "path": rel,
        "abs_path": _slashes(abs_path),
        "bytes": size,
        "sha256": digest,
        "status": status,
        "stage": stage,
        "source_psd": source_psd,
        "recommended_source": recommended_source,
        "metrics_ref": metrics_ref,
        "notes": "; ".join(note_bits),
    }


def build_manifest(ae_root, out_path=None):
    """Scan ``ae_root`` for ``*.aep`` and return (optionally write) the manifest.

    No file is written when ``out_path`` is None. All existing files are opened
    read-only; failures are recorded, never raised.
    """
    root = os.path.abspath(ae_root)
    notes, sources = [], []
    recs = collect_recommendations(root, notes=notes, sources=sources)

    aeps = []
    try:
        for p in glob.glob(os.path.join(root, "**", "*"), recursive=True):
            if os.path.isfile(p) and p.lower().endswith(".aep"):
                aeps.append(p)
    except OSError as exc:
        notes.append("aep_glob_failed: %s" % exc)

    artifacts = [classify_aep(p, root, recs) for p in aeps]
    artifacts.sort(key=lambda a: a["path"])

    by_status = {k: 0 for k in STATUS_KEYS}
    by_stage = {}
    sha_failures = []
    for a in artifacts:
        by_status[a["status"]] = by_status.get(a["status"], 0) + 1
        by_stage[a["stage"]] = by_stage.get(a["stage"], 0) + 1
        if not a["sha256"]:
            sha_failures.append(a["path"] + ": " + (a["notes"] or "sha256_failed"))

    final = sorted(bn for bn, r in recs.items() if r.get("status") == "FINAL_RECOMMENDED")

    manifest = {
        "generated": datetime.datetime.now(datetime.timezone.utc)
                              .replace(microsecond=0).isoformat(),
        "ae_root": _slashes(root),
        "summary": {
            "total_aep": len(artifacts),
            "by_status": by_status,
            "by_stage": by_stage,
            "final_recommended": final,
            "sha256_failures": sha_failures,
            "recommendation_sources": sources,
            "notes": notes,
        },
        "artifacts": artifacts,
    }

    if out_path:
        try:
            out_abs = os.path.abspath(out_path)
            parent = os.path.dirname(out_abs)
            if parent and not os.path.isdir(parent):
                os.makedirs(parent, exist_ok=True)
            with open(out_abs, "w", encoding="utf-8", newline="\n") as fh:
                json.dump(manifest, fh, ensure_ascii=False, indent=2)
                fh.write("\n")
        except OSError as exc:
            notes.append("manifest_write_failed: %s" % exc)
    return manifest


def _safe_print(text):
    try:
        print(text)
    except UnicodeEncodeError:
        print(text.encode("ascii", "backslashreplace").decode("ascii"))


def main(argv=None):
    """CLI: python manifest.py --ae-root <dir> [--out <json>]."""
    ap = argparse.ArgumentParser(
        description="Scan AE parity projects and emit a machine-readable AEP manifest (stdlib only)."
    )
    ap.add_argument("--ae-root", default=ROOT_DEFAULT,
                    help="root containing 02_ae/, 09_error_budget/, 10_oos_junei/ ...")
    ap.add_argument("--out", default=None,
                    help="optional JSON output path; omit to only return the dict in-process")
    args = ap.parse_args(argv)
    try:
        m = build_manifest(args.ae_root, args.out)
    except Exception as exc:  # keep the CLI non-fatal on unexpected input
        _safe_print("ERROR: %s" % exc)
        return 1
    s = m["summary"]
    _safe_print("total_aep=%d" % s["total_aep"])
    _safe_print("by_status=" + json.dumps(s["by_status"], sort_keys=True))
    _safe_print("final_recommended=" + ",".join(s["final_recommended"]))
    _safe_print("sha256_failures=%d" % len(s["sha256_failures"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
