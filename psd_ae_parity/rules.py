# -*- coding: utf-8 -*-
"""Descriptor-driven rule registry.

Four-stage evaluation for every rule:
    probe -> applicability -> action(plan) -> gain(A/B gate)
Every rule that does not act MUST emit a machine-readable ``skip_reason``.
There are NO case-specific constants: thresholds come from config / evidence.

Honesty boundary (see plan.json::p0_risks P0-3):
    IMPLEMENTED            -> the repair action is reproducible from descriptor
                              alone and has a verified A/B result
    REQUIRES_STAGE_ADAPTER -> probe + applicability are implemented, but the
                              repair action still lives in a stage-specific JSX
                              with AE-version-dependent parameters
    PROBE_ONLY             -> never auto-repaired (evidence insufficient)
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Tuple

Probe = Callable[[Dict[str, Any]], bool]
Gate = Callable[["RuleContext", Dict[str, Any]], Tuple[bool, str]]

# --------------------------------------------------------------------------
# predicates: byte-for-byte the same logic as 12_corpus_oos/verify_oracle.py
# --------------------------------------------------------------------------
def r1_probe(L):
    return bool(L["visible"]) and L["fill_opacity"] == 0


def r2_probe(L):
    return "PatternOverlay" in L["effect_classes"]


def r3_probe(L):
    return L["kind"] == "gradientmap"


def r4_probe(L):
    return bool({"InnerShadow", "Satin"} & set(L["effect_classes"]))


def r5_probe(L):
    return bool(L["is_group"]) and L["has_pixel_mask"]


def r6_probe(L):
    return bool(L["clipping"])


def r7_probe(L):
    # same target family as R5, but with the geometry-only gates applied later
    return bool(L["is_group"]) and L["has_pixel_mask"] and not L["mask_disabled"]


# --------------------------------------------------------------------------
# applicability gates
# --------------------------------------------------------------------------
def gate_has_hits(ctx, res):
    return (bool(res["probe_hits"]),
            "" if res["probe_hits"] else "NO_DESCRIPTOR_HITS")


def gate_stage_adapter(ctx, res):
    ok, reason = gate_has_hits(ctx, res)
    if not ok:
        return ok, reason
    return (False, "ACTION_REQUIRES_STAGE_ADAPTER:" + res["source_stage"])


def gate_probe_only(ctx, res):
    ok, reason = gate_has_hits(ctx, res)
    if not ok:
        return ok, reason
    return (False, "PROBE_ONLY_UNVERIFIABLE_AE_SEMANTICS")


def gate_geometry(ctx, res):
    ok, reason = gate_has_hits(ctx, res)
    if not ok:
        return ok, reason
    plan = ctx.evidence.get("geometry_plan") or {}
    if not plan:
        return False, "GEOMETRY_PLAN_UNAVAILABLE (no AE mask vertex dump supplied)"
    if plan.get("status") != "PASS":
        return False, "GEOMETRY_GATE_NOT_PASS:" + str(plan.get("status"))
    if int(plan.get("unmatched", -1)) != 0:
        return False, "GEOMETRY_INTERSECTION_NOT_EXACT_RECT"
    if not plan.get("geometry_carrier"):
        return False, "NO_AE_VECTOR_MASK_CARRIER"
    return True, ""


def gate_disable(ctx, res):
    ok, reason = gate_has_hits(ctx, res)
    if not ok:
        return ok, reason
    by_id = {L["id"]: L for L in (ctx.probe_result.get("layers") or [])}

    def baked_candidate(hit):
        """Only the stage-05 failure mode may be disabled.

        AE has no Fill Opacity concept. A fill=0 shape is baked as an opaque
        solid ONLY when its visible pixels come from a PatternOverlay inside
        a clipping group (see 05_fillfix/summary.json::root_cause_chain).
        A fill=0 layer with a Stroke, or one without clipping, is ordinary
        visible content: disabling it removes real pixels (verified on the
        primary PSD: 409/矩形2741 produced 2827 degraded vs 1398 improved).
        This is a descriptor SEMANTIC condition, not a per-file id/constant.
        """
        L = by_id.get(hit["id"])
        if not L:
            return False
        return (bool(L.get("clipping"))
                and "PatternOverlay" in (L.get("effect_classes") or []))

    # effective visibility matters: a layer hidden by its parent group must
    # not be treated as a render target (methodology bug fixed in stage 12).
    selected = [h for h in res["probe_hits"]
                if h["effective_visible"] and baked_candidate(h)]
    if not selected:
        return False, "NO_BAKED_FILL0_PATTERN_TARGETS"
    res["action_targets"] = selected
    return True, ""


# --------------------------------------------------------------------------
# gain gate: strict, evidence-driven, no threshold tuning
# --------------------------------------------------------------------------
def evaluate_gain(ctx, res) -> Dict[str, Any]:
    ab = ctx.evidence.get("ab") or {}
    needed = ("mae_before", "mae_after", "ssim_before", "ssim_after",
              "degraded_px", "census_delta")
    missing = [k for k in needed if k not in ab]
    if missing:
        return {"evaluated": False, "pass": None,
                "reason": "AB_EVIDENCE_UNAVAILABLE:" + ",".join(missing)}
    delta = ab["census_delta"] or {}
    structural_ok = all(int(v) == 0 for v in delta.values()) \
        if ctx.config.get("rules.require_census_delta_zero", True) else True
    ok = bool(float(ab["mae_after"]) < float(ab["mae_before"])
              and float(ab["ssim_after"]) > float(ab["ssim_before"])
              and int(ab["degraded_px"]) == 0
              and structural_ok)
    return {"evaluated": True, "pass": ok,
            "reason": "" if ok else "GATE_FAIL: MAE/SSIM/degraded/census",
            "detail": {"mae_before": ab["mae_before"], "mae_after": ab["mae_after"],
                       "ssim_before": ab["ssim_before"], "ssim_after": ab["ssim_after"],
                       "degraded_px": ab["degraded_px"],
                       "census_delta": delta, "structural_ok": structural_ok}}


@dataclass(frozen=True)
class Rule:
    id: str
    label: str
    source_stage: str
    evidence_ref: str
    probe: Probe
    applicability: Gate
    action_status: str
    action_kind: str = "none"


@dataclass
class RuleContext:
    probe_result: Dict[str, Any]
    evidence: Dict[str, Any] = field(default_factory=dict)
    config: Dict[str, Any] = field(default_factory=dict)
    profile: str = "safe"


_RULE_LIST = [
    Rule("R1", "visible fill_opacity==0", "stage05_disable_fill0",
         "05_fillfix/summary.json", r1_probe, gate_disable,
         "IMPLEMENTED", "disable_layers"),
    Rule("R2", "PatternOverlay effect", "stage06_pattern_overlay",
         "06_pattern_phase/summary.json", r2_probe, gate_stage_adapter,
         "REQUIRES_STAGE_ADAPTER", "pattern_phase_overlay"),
    Rule("R3", "GradientMap adjustment layer", "stage05_gradient_map",
         "05_fillfix/summary.json", r3_probe, gate_stage_adapter,
         "REQUIRES_STAGE_ADAPTER", "tritone_compensation"),
    Rule("R4", "InnerShadow / Satin effect", "stage08_inner_style_targets",
         "08_inner_styles/summary.json", r4_probe, gate_stage_adapter,
         "REQUIRES_STAGE_ADAPTER", "inner_style_slot"),
    Rule("R5", "group-level pixel layer mask", "stage11_group_mask_fix",
         "10_oos_junei/summary_oos.json", r5_probe, gate_stage_adapter,
         "REQUIRES_STAGE_ADAPTER", "alpha_track_matte"),
    Rule("R6", "clipping layer", "probe_targets/classify clipping",
         "10_oos_junei/03_report/hotspot_descriptor_check.json",
         r6_probe, gate_probe_only, "PROBE_ONLY", "none"),
    Rule("R7", "geometry-only group mask intersection", "stage13_geometry_v5",
         "10_oos_junei/03_report/geometry_v5_result.json",
         r7_probe, gate_geometry, "IMPLEMENTED", "geometry_mask_intersect"),
]

# Explicit dict registry (a frozen dataclass holds evidence; a decorator would
# not let us carry skip_reason / before-after numbers).
RULES: Dict[str, Rule] = {r.id: r for r in _RULE_LIST}


def rule_hits(layers: List[Dict[str, Any]],
              rule_ids: List[str] = None) -> Dict[str, List[str]]:
    """Descriptor-independent hit list, same order/keys as verify_oracle.py."""
    ids = rule_ids or list(RULES)
    return {rid: [L["path"] for L in layers if RULES[rid].probe(L)]
            for rid in ids}


def evaluate(ctx: RuleContext) -> Dict[str, Any]:
    """Evaluate the whole registry; never raises on a single bad rule."""
    layers = ctx.probe_result.get("layers") or []
    profile_cfg = (ctx.config.get("rules", {}).get("profiles", {})
                   .get(ctx.profile, {}))
    enabled_ids = set(profile_cfg.get("rules", list(RULES))) if profile_cfg else set(RULES)
    actions_allowed = bool(profile_cfg.get("actions_enabled", True)) if profile_cfg else True
    records: List[Dict[str, Any]] = []
    for rid, rule in RULES.items():
        rec: Dict[str, Any] = {
            "id": rid, "label": rule.label, "source_stage": rule.source_stage,
            "evidence_ref": rule.evidence_ref,
            "action_status": rule.action_status, "action_kind": rule.action_kind,
            "in_profile": rid in enabled_ids,
            "action_plan": None, "gain": {"evaluated": False, "pass": None,
                                          "reason": "NOT_EVALUATED"},
            "skip_reason": None,
        }
        try:
            hits = [L for L in layers if rule.probe(L)]
            rec["probe_hits"] = [{"id": L["id"], "path": L["path"],
                                  "effective_visible": L["effective_visible"]}
                                 for L in hits]
            rec["hit_count"] = len(hits)
            if rid not in enabled_ids:
                rec["skip_reason"] = "RULE_NOT_IN_PROFILE:" + ctx.profile
            else:
                applicable, reason = rule.applicability(ctx, rec)
                rec["applicable"] = applicable
                if not applicable:
                    rec["skip_reason"] = reason
                elif not actions_allowed:
                    rec["skip_reason"] = "ACTIONS_DISABLED_BY_PROFILE:detect"
                elif rule.action_status != "IMPLEMENTED":
                    rec["skip_reason"] = "ACTION_NOT_IMPLEMENTED:" + rule.action_status
                else:
                    rec["action_plan"] = {
                        "kind": rule.action_kind,
                        "targets": [h["id"] for h in rec.get("action_targets",
                                                              rec["probe_hits"])],
                        "source_rule": rid,
                    }
                    rec["gain"] = evaluate_gain(ctx, rec)
                    if rec["gain"]["evaluated"] and not rec["gain"]["pass"]:
                        rec["skip_reason"] = "GAIN_GATE_FAIL"
                        rec["action_plan"] = None
        except Exception as exc:  # never let one bad rule break the pipeline
            rec["skip_reason"] = "RULE_ERROR:" + str(exc)
            rec["applicable"] = False
        records.append(rec)
    return {
        "profile": ctx.profile,
        "actions_allowed": actions_allowed,
        "total_rules": len(RULES),
        "implemented_actions": sum(1 for r in RULES.values()
                                   if r.action_status == "IMPLEMENTED"),
        "rules_with_skipped_action": sum(1 for r in records
                                         if r.get("skip_reason")),
        "rules_with_action_plan": sum(1 for r in records
                                      if r.get("action_plan")),
        "records": records,
    }
