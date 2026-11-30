from __future__ import annotations

import json
import shutil
import statistics
import subprocess
import sys
from pathlib import Path
from typing import Any

from item_build.catalog import pareto_front
from item_build.engine.constraints import (
    classify_thane_purple_group,
    compute_rune_stats,
    validate_items,
)
from item_build.engine.hybrid_optimizer import (
    V2_AXIS_NAMES,
    _regime_scores,
    compute_v2_axes,
)
from item_build.engine.service import AdviceRequest, ThaneEngine
from item_build.engine.simulator import evaluate_budget_bridge_survival, evaluate_build
from item_build.engine.synergy import analyze_team_synergies

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.run_v4_ablation import DIAGNOSTIC_CASES, _verify_disjoint_from_m8  # noqa: E402

V2_FROZEN_COMMIT = "5ccf526bb4d173891ad2899665be4dcf7ca94658"
V3_1_COMMIT = "30a92eaeab61046c5035fa600e95324986898ace"

_WT_WORKER_CODE = r"""
import json, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(sys.argv[1]) / "src"))
from item_build.engine.service import AdviceRequest, ThaneEngine

root = Path(sys.argv[1])
cases = json.loads(sys.argv[2])
eng = ThaneEngine(root)
# Warmup
eng.advise(AdviceRequest(enemies=cases[0]["enemies"], cbr_exclude_exact=True, fast_draft=True, explain=True))

out = []
for c in cases:
    r = eng.advise(AdviceRequest(enemies=c["enemies"], cbr_exclude_exact=True, fast_draft=True, explain=True))
    out.append({
        "id": c["id"],
        "items": [x.id for x in r.items],
        "runes": r.runes.model_dump(),
        "enchantments": r.enchantments.model_dump(),
        "spell": r.spell,
        "tactic_fast_draft": r.tactic_fast_draft,
        "tactic_full": r.tactic_full,
        "constraint_violations": r.constraint_violations,
        "latency_ms": r.latency_ms,
        "ra_vs_no_ra": (r.explanation or {}).get("decision_trace", {}).get("ra_vs_no_ra_comparison"),
    })
print(json.dumps(out, ensure_ascii=False))
"""


def _run_git_checkpoint(commit_sha: str, wt_name: str, cases: list[dict[str, Any]]) -> list[dict[str, Any]]:
    wt_dir = ROOT / ".local" / wt_name
    if wt_dir.exists():
        subprocess.run(["git", "worktree", "remove", "--force", str(wt_dir)], cwd=ROOT, check=False, capture_output=True)
        shutil.rmtree(wt_dir, ignore_errors=True)
    wt_dir.parent.mkdir(parents=True, exist_ok=True)
    try:
        subprocess.run(["git", "worktree", "add", "--detach", str(wt_dir), commit_sha], cwd=ROOT, check=True, capture_output=True)
        proc = subprocess.run(
            [sys.executable, "-c", _WT_WORKER_CODE, str(wt_dir), json.dumps(cases, ensure_ascii=False)],
            cwd=wt_dir,
            check=True,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        return json.loads(proc.stdout.strip().splitlines()[-1])
    finally:
        subprocess.run(["git", "worktree", "remove", "--force", str(wt_dir)], cwd=ROOT, check=False, capture_output=True)
        if wt_dir.exists():
            shutil.rmtree(wt_dir, ignore_errors=True)


def _eval_build_under_v4(
    engine: ThaneEngine,
    case: dict[str, Any],
    items: list[str],
    runes_dict: dict[str, Any],
    spell: str,
) -> dict[str, Any]:
    from item_build.engine.constraints import RuneAllocation

    runes = RuneAllocation(**runes_dict)
    summary = engine.mgraph.summarize_team(case["enemies"])
    syn = analyze_team_synergies(summary, engine.knowledge)
    rep = engine.symbolic.infer(summary, engine.knowledge)
    rstats = compute_rune_stats(runes, engine.knowledge)
    rcdr = rstats.get("stat.cooldown-reduction", 0.0) + rstats.get("stat.cdr", 0.0)
    ev = evaluate_build(
        items,
        summary.enhanced_threat,
        engine.knowledge,
        rune_stats=rstats,
        ra_applicability=summary.ra_applicability,
        synergy_report=syn,
        spell=spell,
    )
    bridge = evaluate_budget_bridge_survival(
        items,
        summary.enhanced_threat,
        engine.knowledge,
        rune_stats=rstats,
    )
    axes, _ = compute_v2_axes(
        ev,
        bridge,
        summary,
        rep,
        engine.knowledge,
        rune_cdr=rcdr,
        rune_stats=rstats,
        synergy_report=syn,
        enable_mobility_utility=True,
        spell=spell,
    )
    reg = _regime_scores(axes, syn, enable_mobility_utility=True)
    return {
        "axes": axes,
        "regimes": reg,
        "mean_utility": sum(reg.values()) / len(reg),
        "s4_surv": ev.checkpoints["slot_4"].survival_ratio,
        "s6_surv": ev.checkpoints["slot_6"].survival_ratio,
        "s4_gold": ev.checkpoints["slot_4"].gold_cost or 0,
    }


def _calibrate_search_budgets(engine: ThaneEngine) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    # 1. Compute Expanded Reference Envelope (max_candidates=0 -> full deduplicated pool, beam=10, joint_top_k=6)
    ref_records: dict[str, dict[str, Any]] = {}
    ref_latencies: list[float] = []
    for c in DIAGNOSTIC_CASES:
        r = engine.advise(
            AdviceRequest(
                enemies=c["enemies"],
                cbr_exclude_exact=True,
                fast_draft=True,
                explain=True,
                enable_adaptive_search=False,
                max_candidates=0,
                pure_beam_width=10,
                joint_top_k=6,
            )
        )
        ref_latencies.append(r.latency_ms)
        exp = r.explanation or {}
        top_sc = (exp.get("decision_trace") or {}).get("candidate_scores", [{}])[0]
        ref_eval = _eval_build_under_v4(engine, c, [x.id for x in r.items], r.runes.model_dump(), r.spell)
        ref_records[c["id"]] = {
            "items": [x.id for x in r.items],
            "runes": r.runes.model_dump(),
            "spell": r.spell,
            "regimes": ref_eval["regimes"],
            "axes": ref_eval["axes"],
            "mean_utility": ref_eval["mean_utility"],
            "s4_gold": ref_eval["s4_gold"],
            "pool_total": ((exp.get("decision_trace") or {}).get("search_metadata") or {}).get("candidates_evaluated", 0),
            "ref_top": top_sc,
        }

    configs = [
        ("32_4_fixed", {"enable_adaptive_search": False, "max_candidates": 32, "pure_beam_width": 4, "joint_top_k": 3}),
        ("52_6_fixed", {"enable_adaptive_search": False, "max_candidates": 52, "pure_beam_width": 6, "joint_top_k": 3}),
        ("80_8_fixed", {"enable_adaptive_search": False, "max_candidates": 80, "pure_beam_width": 8, "joint_top_k": 3}),
        ("adaptive_44_6", {"enable_adaptive_search": True, "max_candidates": 44, "pure_beam_width": 6, "joint_top_k": 3}),
        ("adaptive_52_6", {"enable_adaptive_search": True, "max_candidates": 52, "pure_beam_width": 6, "joint_top_k": 3}),
    ]

    budget_results: dict[str, Any] = {}
    for label, kw in configs:
        lat_fast: list[float] = []
        lat_explain: list[float] = []
        regrets_vs_ref: list[float] = []
        opp_costs: list[float] = []
        gold_deltas: list[int] = []
        pareto_dom_count = 0
        exact_item_match = 0
        adaptive_triggers = 0

        for c in DIAGNOSTIC_CASES:
            rf = engine.advise(AdviceRequest(enemies=c["enemies"], cbr_exclude_exact=True, fast_draft=True, explain=False, **kw))
            re = engine.advise(AdviceRequest(enemies=c["enemies"], cbr_exclude_exact=True, fast_draft=True, explain=True, **kw))
            lat_fast.append(rf.latency_ms)
            lat_explain.append(re.latency_ms)

            exp = re.explanation or {}
            sm = (exp.get("decision_trace") or {}).get("search_metadata") or {}
            if sm.get("adaptive_triggered"):
                adaptive_triggers += 1

            ids = [x.id for x in re.items]
            ref = ref_records[c["id"]]
            if ids == ref["items"]:
                exact_item_match += 1

            ev = _eval_build_under_v4(engine, c, ids, re.runes.model_dump(), re.spell)
            reg_vs_ref = max(ref["regimes"][rk] - ev["regimes"][rk] for rk in ref["regimes"])
            regrets_vs_ref.append(max(0.0, reg_vs_ref))
            opp_costs.append(round(ref["mean_utility"] - ev["mean_utility"], 5))
            gold_deltas.append(ev["s4_gold"] - ref["s4_gold"])

            # Check Pareto dominance against expanded reference winner vector
            pf = set(
                pareto_front(
                    {
                        "cand": tuple(ev["axes"][k] for k in V2_AXIS_NAMES),
                        "ref": tuple(ref["axes"][k] for k in V2_AXIS_NAMES),
                    }
                )
            )
            if "cand" not in pf:
                pareto_dom_count += 1

        sf = sorted(lat_fast)
        se = sorted(lat_explain)
        sr = sorted(regrets_vs_ref)
        p95_i = min(len(sf) - 1, int(0.95 * (len(sf) - 1)))
        budget_results[label] = {
            **kw,
            "mean_regret_vs_expanded_ref": round(sum(regrets_vs_ref) / len(regrets_vs_ref), 5),
            "p95_regret_vs_expanded_ref": round(sr[p95_i], 5),
            "max_regret_vs_expanded_ref": round(max(regrets_vs_ref), 5),
            "pareto_dominated_vs_ref_rate": round(pareto_dom_count / len(DIAGNOSTIC_CASES), 4),
            "mean_opportunity_cost_utility": round(sum(opp_costs) / len(opp_costs), 5),
            "mean_slot4_gold_delta_vs_ref": round(sum(gold_deltas) / len(gold_deltas), 1),
            "exact_item_match_vs_ref": f"{exact_item_match}/{len(DIAGNOSTIC_CASES)}",
            "adaptive_triggered_cases": f"{adaptive_triggers}/{len(DIAGNOSTIC_CASES)}",
            "fast_draft_p50_ms": round(statistics.median(sf), 2),
            "fast_draft_p95_ms": round(sf[p95_i], 2),
            "fast_draft_max_ms": round(max(sf), 2),
            "explain_p50_ms": round(statistics.median(se), 2),
            "explain_p95_ms": round(se[p95_i], 2),
        }

    s_ref = sorted(ref_latencies)
    p95_ref = s_ref[min(len(s_ref) - 1, int(0.95 * (len(s_ref) - 1)))]
    budget_results["expanded_reference_pool"] = {
        "max_candidates": 0,
        "pure_beam_width": 10,
        "joint_top_k": 6,
        "mean_regret_vs_expanded_ref": 0.0,
        "pareto_dominated_vs_ref_rate": 0.0,
        "explain_p50_ms": round(statistics.median(s_ref), 2),
        "explain_p95_ms": round(p95_ref, 2),
        "explain_max_ms": round(max(s_ref), 2),
    }
    return budget_results, list(ref_records.values())


def _score_system_outcomes(
    engine: ThaneEngine,
    rows: list[dict[str, Any]],
    *,
    label: str,
) -> dict[str, Any]:
    from item_build.engine.constraints import RuneAllocation

    v4_utilities: list[float] = []
    v4_s4_survs: list[float] = []
    v4_mobilities: list[float] = []
    hard_item_legal = 0
    rune_ms_compliant = 0
    ms10_cnt = ms4_cnt = ms0_cnt = 0
    spells: dict[str, int] = {}
    dual_sustain_ra_ok = 0
    dual_sustain_total = 0
    shield_no_false_ra = 0
    shield_only_total = 0
    true_stealth_ma_nhan = 0
    true_stealth_total = 0
    camo_no_ma_nhan = 0
    camo_total = 0
    supp_no_mo_troi = 0
    supp_total = 0
    mr_s34_ok = 0
    mr_s34_total = 0
    latencies: list[float] = []

    for c, r in zip(DIAGNOSTIC_CASES, rows, strict=True):
        items = r["items"]
        spell = r["spell"]
        runes = RuneAllocation(**r["runes"])
        latencies.append(float(r["latency_ms"]))
        spells[spell] = spells.get(spell, 0) + 1

        if not validate_items(items, engine.knowledge, rune_cdr=0.0):
            hard_item_legal += 1
        grp = classify_thane_purple_group(runes, engine.knowledge)
        if grp == "group_a_10ms":
            ms10_cnt += 1
            rune_ms_compliant += 1
        elif grp == "group_b_4ms":
            ms4_cnt += 1
            rune_ms_compliant += 1
        else:
            ms0_cnt += 1

        ev = _eval_build_under_v4(engine, c, items, r["runes"], spell)
        v4_utilities.append(ev["mean_utility"])
        v4_s4_survs.append(ev["s4_surv"])
        v4_mobilities.append(ev["axes"]["mobility_utility"])

        s34 = set(items[2:4])
        sup = items[0]
        if c["group"] in {"heal_heavy", "heal_shield_combo", "dr_immunity_heal"}:
            dual_sustain_total += 1
            if "ao-choang-than-ra" in s34:
                dual_sustain_ra_ok += 1
        if c["group"] == "shield_only_no_heal":
            shield_only_total += 1
            if "ao-choang-than-ra" not in items:
                shield_no_false_ra += 1
        if c["group"] == "true_stealth":
            true_stealth_total += 1
            if "ma-nhan" in sup:
                true_stealth_ma_nhan += 1
        if c["group"] in {"camouflage_not_stealth", "untargetable_not_stealth"}:
            camo_total += 1
            if "ma-nhan" not in sup:
                camo_no_mo = True
                if camo_no_mo:
                    camo_no_ma_nhan += 1
        if c["group"] == "suppression_no_cleanse":
            supp_total += 1
            if "mo-troi" not in sup:
                supp_no_mo_troi += 1
        if c.get("expect_mr_s34"):
            mr_s34_total += 1
            if s34 & {"giap-gaia", "huan-chuong-troy"}:
                mr_s34_ok += 1

    s_lat = sorted(latencies)
    p95_i = min(len(s_lat) - 1, int(0.95 * (len(s_lat) - 1)))
    return {
        "system": label,
        "hard_item_legal": f"{hard_item_legal}/{len(rows)}",
        "rune_ms_4_or_10_compliant": f"{rune_ms_compliant}/{len(rows)}",
        "rune_ms_breakdown_10_4_0": f"{ms10_cnt}/{ms4_cnt}/{ms0_cnt}",
        "spells": spells,
        "mean_v4_utility": round(sum(v4_utilities) / len(v4_utilities), 5),
        "mean_slot4_survival": round(sum(v4_s4_survs) / len(v4_s4_survs), 4),
        "mean_mobility_utility": round(sum(v4_mobilities) / len(v4_mobilities), 4),
        "dual_sustain_ra_early": f"{dual_sustain_ra_ok}/{dual_sustain_total}",
        "shield_only_guard": f"{shield_no_false_ra}/{shield_only_total}",
        "true_stealth_ma_nhan": f"{true_stealth_ma_nhan}/{true_stealth_total}",
        "camouflage_guard": f"{camo_no_ma_nhan}/{camo_total}",
        "suppression_guard": f"{supp_no_mo_troi}/{supp_total}",
        "zero_l1_magic_mr_s34": f"{mr_s34_ok}/{mr_s34_total}",
        "latency_p50_ms": round(statistics.median(s_lat), 2),
        "latency_p95_ms": round(s_lat[p95_i], 2),
    }


def _collect_v4_variant(engine: ThaneEngine, **req_kwargs: Any) -> list[dict[str, Any]]:
    rows = []
    for c in DIAGNOSTIC_CASES:
        r = engine.advise(AdviceRequest(enemies=c["enemies"], cbr_exclude_exact=True, **req_kwargs))
        rows.append(
            {
                "id": c["id"],
                "items": [x.id for x in r.items],
                "runes": r.runes.model_dump(),
                "enchantments": r.enchantments.model_dump(),
                "spell": r.spell,
                "alt_spell": r.alt_spell,
                "tactic_fast_draft": r.tactic_fast_draft,
                "tactic_full": r.tactic_full,
                "constraint_violations": r.constraint_violations,
                "latency_ms": r.latency_ms,
                "counterfactuals": (r.explanation or {}).get("counterfactuals", []),
            }
        )
    return rows


def main() -> None:
    m8_count = _verify_disjoint_from_m8()
    engine = ThaneEngine(ROOT)
    for c in DIAGNOSTIC_CASES[:3]:
        engine.advise(AdviceRequest(enemies=c["enemies"], cbr_exclude_exact=True, fast_draft=True, explain=True))

    print("Running search budget calibration...", flush=True)
    budget_results, _ = _calibrate_search_budgets(engine)

    print("Running real Git V2 Frozen (5ccf526) & V3.1 (30a92ea) checkpoints...", flush=True)
    v2_rows = _run_git_checkpoint(V2_FROZEN_COMMIT, "wt_v2_frozen", DIAGNOSTIC_CASES)
    v31_rows = _run_git_checkpoint(V3_1_COMMIT, "wt_v3_1", DIAGNOSTIC_CASES)

    print("Running V4 ablations & Fast-Draft vs Full-Explain parity check...", flush=True)
    v4_final_fast = _collect_v4_variant(engine, fast_draft=True, explain=False)
    v4_final_explain = _collect_v4_variant(engine, fast_draft=False, explain=True)
    v4_no_syn = _collect_v4_variant(engine, fast_draft=True, explain=False, enable_synergy=False)
    v4_no_sim = _collect_v4_variant(engine, fast_draft=True, explain=False, enable_v4_sim=False)
    v4_no_mob = _collect_v4_variant(engine, fast_draft=True, explain=False, enable_mobility_utility=False)
    v4_no_adapt = _collect_v4_variant(engine, fast_draft=True, explain=False, enable_adaptive_search=False)

    parity_mismatches = []
    for rf, re_row in zip(v4_final_fast, v4_final_explain, strict=True):
        if (
            rf["items"] != re_row["items"]
            or rf["runes"] != re_row["runes"]
            or rf["enchantments"] != re_row["enchantments"]
            or rf["spell"] != re_row["spell"]
            or rf["alt_spell"] != re_row["alt_spell"]
            or rf["tactic_fast_draft"] != re_row["tactic_fast_draft"]
        ):
            parity_mismatches.append(rf["id"])

    # Counterfactual quality stats on V4 Final Full Explain
    cf_total = sum(len(r["counterfactuals"]) for r in v4_final_explain)
    cf_flips = sum(1 for r in v4_final_explain for cf in r["counterfactuals"] if cf.get("uncertainty_flip"))
    cf_close = sum(1 for r in v4_final_explain for cf in r["counterfactuals"] if cf.get("close_call"))
    flash_sim_nonzero = sum(
        1
        for r in v4_final_explain
        for cf in r["counterfactuals"]
        if cf["decision_id"] == "flash_vs_weaken" and any(abs(v) > 1e-4 for v in cf.get("scenario_deltas", {}).values())
    )

    baselines_and_ablations = [
        _score_system_outcomes(engine, v2_rows, label="git_v2_frozen_5ccf526"),
        _score_system_outcomes(engine, v31_rows, label="git_v3_1_30a92ea"),
        _score_system_outcomes(engine, v4_no_syn, label="v4_minus_synergy"),
        _score_system_outcomes(engine, v4_no_sim, label="v4_minus_v4_sim"),
        _score_system_outcomes(engine, v4_no_mob, label="v4_minus_mobility"),
        _score_system_outcomes(engine, v4_no_adapt, label="v4_minus_adaptive_search"),
        _score_system_outcomes(engine, v4_final_fast, label="v4_final_fast_draft"),
        _score_system_outcomes(engine, v4_final_explain, label="v4_final_full_explain"),
    ]

    report = {
        "benchmark": "v4_final_scientific_calibration",
        "m8_holdout_disjoint_verified": m8_count,
        "diagnostic_case_count": len(DIAGNOSTIC_CASES),
        "baseline_commits": {"v2_frozen": V2_FROZEN_COMMIT, "v3_1": V3_1_COMMIT},
        "search_budget_calibration": budget_results,
        "baselines_and_ablations": baselines_and_ablations,
        "fast_draft_vs_full_explain_parity": {
            "total_cases": len(DIAGNOSTIC_CASES),
            "exact_primary_decision_matches": len(DIAGNOSTIC_CASES) - len(parity_mismatches),
            "mismatch_ids": parity_mismatches,
        },
        "counterfactual_diagnostics": {
            "total_comparisons": cf_total,
            "flash_vs_weaken_simulated_scenarios": f"{flash_sim_nonzero}/{len(DIAGNOSTIC_CASES)}",
            "uncertainty_flips_detected": cf_flips,
            "close_calls_flagged": cf_close,
        },
    }

    out_dir = ROOT / "reports"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "v4-final-calibration.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    md = [
        "# THANE INTELLIGENCE ENGINE V4 — FINAL SCIENTIFIC CALIBRATION",
        "",
        f"- **Diagnostic suite**: {len(DIAGNOSTIC_CASES)} cases (**0 overlap** with {m8_count} M8 holdout cases).",
        f"- **Real Git Baselines**: V2 Frozen (`{V2_FROZEN_COMMIT[:7]}`), V3.1 (`{V3_1_COMMIT[:7]}`).",
        f"- **Fast Draft vs Full Explain Parity**: **{len(DIAGNOSTIC_CASES) - len(parity_mismatches)}/{len(DIAGNOSTIC_CASES)}** exact primary decision matches.",
        "",
        "## 1. Search Budget Calibration (Unified Simulator & Objective vs Expanded Ref)",
        "",
        "| Config | Mean Regret vs Ref | Max Regret vs Ref | Pareto Dom Rate | Opp Cost | Exact Match | Adaptive Triggers | Fast p95 (ms) | Explain p95 (ms) |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for k, v in budget_results.items():
        if k == "expanded_reference_pool":
            md.append(
                f"| `{k}` | 0.00000 | 0.00000 | 0.0000 | 0.00000 | 24/24 | — | — | {v['explain_p95_ms']} |"
            )
        else:
            md.append(
                f"| `{k}` | {v['mean_regret_vs_expanded_ref']:.5f} | {v['max_regret_vs_expanded_ref']:.5f} | "
                f"{v['pareto_dominated_vs_ref_rate']:.4f} | {v['mean_opportunity_cost_utility']:.5f} | "
                f"{v['exact_item_match_vs_ref']} | {v['adaptive_triggered_cases']} | "
                f"{v['fast_draft_p95_ms']} | {v['explain_p95_ms']} |"
            )
    md.extend(
        [
            "",
            "## 2. Real Git Baselines & Behavioral Ablation",
            "",
            "| System | Legal Items | Rune MS (10%/4%/0%) | Mean V4 Utility | Slot4 Surv | Mobility | Dual Sustain Ra | Shield Guard | Suppression Guard | p95 (ms) |",
            "|---|---|---|---:|---:|---:|---|---|---|---|",
        ]
    )
    for row in baselines_and_ablations:
        md.append(
            f"| `{row['system']}` | {row['hard_item_legal']} | {row['rune_ms_breakdown_10_4_0']} | "
            f"{row['mean_v4_utility']:.5f} | {row['mean_slot4_survival']:.4f} | {row['mean_mobility_utility']:.4f} | "
            f"{row['dual_sustain_ra_early']} | {row['shield_only_guard']} | {row['suppression_guard']} | {row['latency_p95_ms']} |"
        )
    (out_dir / "v4-final-calibration.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
