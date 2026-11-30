from __future__ import annotations

import json
import socket
import statistics
import time
from pathlib import Path
from typing import Any

from .constraints import compute_rune_stats, validate_build
from .mechanism_graph import MechanismKnowledgeGraph
from .service import AdviceRequest, ThaneEngine
from .simulator import evaluate_build
from .symbolic import SymbolicReasoner


def _load_dev_cases(root: Path) -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []
    indep = json.loads((root / "evaluations" / "independent_benchmark_v1.json").read_text(encoding="utf-8"))
    idx = 0
    for cat, teams in indep["categories"].items():
        for team in teams:
            idx += 1
            cases.append(
                {
                    "case_id": f"V1-{idx:02d}",
                    "dataset": "independent_benchmark_v1",
                    "category": cat,
                    "enemies": list(team),
                }
            )
    holdout = json.loads((root / "evaluations" / "thane_holdout.json").read_text(encoding="utf-8"))
    for c in holdout["cases"]:
        cases.append(
            {
                "case_id": c["case_id"],
                "dataset": "retired_m5_dev",
                "category": c.get("category", "general"),
                "enemies": list(c["enemies"]),
            }
        )
    return cases


def _check_internal_rule_compliance(
    items: list[str],
    summary: Any,
    sym_report: Any,
) -> list[str]:
    """Check build adherence to V2 internal symbolic rules (NOT external empirical accuracy)."""
    deviations: list[str] = []
    item_set = set(items)
    slot34 = set(items[2:4])
    if sym_report.require_mr_by_slot4 and not (slot34 & {"giap-gaia", "huan-chuong-troy"}):
        deviations.append("missing_mr_by_slot4")
    if sym_report.need_anti_heal_early and "ao-choang-than-ra" not in slot34:
        deviations.append("missing_ra_on_heavy_heal")
    if not sym_report.need_anti_heal and summary.shield_pressure >= 0.65 and "ao-choang-than-ra" in slot34:
        deviations.append("unnecessary_ra_on_shield_team")
    if summary.true_stealth_heroes and "ma-nhan" not in items[0]:
        deviations.append("missing_ma_nhan_on_true_stealth")
    if not summary.true_stealth_heroes and summary.camouflage_heroes and "ma-nhan" in items[0]:
        deviations.append("false_ma_nhan_on_camouflage")
    if (len(summary.cleansable_cc_heroes) >= 2 or summary.cleansable_cc_pressure >= 0.90) and not summary.true_stealth_heroes:
        if items[0] != "dai-dia-mo-troi":
            deviations.append("missing_mo_troi_on_cleansable_cc_chain")
    if len(summary.as_dependent_carries) >= 2 and summary.physical_pressure >= 1.1:
        if not (item_set & {"khien-huyen-thoai", "khien-that-truyen"}):
            deviations.append("missing_as_slow_armor")
    return deviations


def run_v2_ablation(root: Path, *, out_path: Path | None = None) -> dict[str, Any]:
    """Run controlled A->B->C->D->E ablation across all 66 development cases (with LOO CBR)."""
    engine = ThaneEngine(root)
    mgraph = MechanismKnowledgeGraph(engine.knowledge)
    sym_reasoner = SymbolicReasoner()
    dev_cases = _load_dev_cases(root)

    # Precompute oracle-free ground mechanism summary per case
    summaries = {}
    reports = {}
    for c in dev_cases:
        s = mgraph.summarize_team(c["enemies"])
        summaries[c["case_id"]] = s
        reports[c["case_id"]] = sym_reasoner.infer(s, engine.knowledge)

    # Optional offline dev reference comparison on unblinded 33 M5 cases (never treated as ground truth!)
    gpt_ref_path = root / ".local" / "blind_eval" / "chatgpt_preds.json"
    gpt_by_cid: dict[str, list[str]] = {}
    if gpt_ref_path.exists():
        gpt_data = json.loads(gpt_ref_path.read_text(encoding="utf-8"))
        gpt_by_cid = {x["case_id"]: list(x["items"]) for x in gpt_data["cases"]}

    modes = ("A", "B", "C", "D", "E")
    results_by_mode: dict[str, Any] = {}

    for mode in modes:
        latencies: list[float] = []
        constraint_viols = 0
        wrong_hero_cases = 0
        unowned_item_cases = 0
        other_logic_cases = 0
        missing_cases = 0
        missing_warned = 0
        le50_count = 0
        non_trunc_count = 0
        grounded_tactic_count = 0

        mech_err_cases = 0
        mech_err_total = 0
        kht_or_bg_count = 0
        mr_s34_req = 0
        mr_s34_hit = 0
        ra_req = 0
        ra_hit = 0
        sup_boot_req = len(dev_cases)
        sup_boot_hit = 0
        dev_ref_slot34_overlap: list[float] = []

        mid_vals: list[float] = []
        late_vals: list[float] = []
        peel_vals: list[float] = []
        robust_vals: list[float] = []

        # Warmup once per mode so cold compile overhead doesn't bias warm p95
        _ = engine.advise(
            AdviceRequest(
                enemies=dev_cases[0]["enemies"],
                fast_draft=True,
                explain=True,
                ablation_mode=mode,  # type: ignore[arg-type]
                cbr_exclude_exact=True,
            )
        )

        for c in dev_cases:
            cid = c["case_id"]
            s = summaries[cid]
            rep = reports[cid]

            t0 = time.perf_counter()
            resp = engine.advise(
                AdviceRequest(
                    enemies=c["enemies"],
                    fast_draft=True,
                    explain=True,
                    ablation_mode=mode,  # type: ignore[arg-type]
                    cbr_exclude_exact=True,
                )
            )
            latencies.append((time.perf_counter() - t0) * 1000.0)

            items = [it.id for it in resp.items]
            item_set = set(items)
            exp = resp.explanation or {}
            unc_notes = list(exp.get("uncertainty_notes", []))
            expl_txt = str(exp.get("explanation_text", ""))

            # Legal constraint check
            viols = validate_build(items, resp.runes, resp.enchantments, resp.spell, engine.knowledge)
            if viols:
                constraint_viols += 1

            # Semantic & logic checks via SemanticVerifier._inspect on ALL modes
            issues = engine.verifier._inspect(
                chosen_items=items,
                runes=resp.runes,
                ench=resp.enchantments,
                spell=resp.spell,
                tactic_fast_draft=resp.tactic_fast_draft,
                tactic_full=resp.tactic_full,
                explanation_text=expl_txt,
                uncertainty_notes=unc_notes,
                summary=s,
            )
            issue_codes = {i.code for i in issues}
            if "WRONG_HERO_MENTION" in issue_codes:
                wrong_hero_cases += 1
            if "UNOWNED_ITEM_INSTRUCTION" in issue_codes:
                unowned_item_cases += 1
            if issue_codes & {"STEALTH_VS_UNTARGETABLE", "ANTIHEAL_VS_SHIELD", "CLEANSE_ALL_CC", "TRUE_DMG_CONFLATION", "UNVERIFIED_AS_LIVE_VN"}:
                other_logic_cases += 1

            if s.missing_enemy_slots > 0:
                missing_cases += 1
                pat = f"thiếu {s.missing_enemy_slots}"
                has_note = any(pat in u.lower() for u in unc_notes)
                has_txt = pat in (expl_txt + " " + resp.tactic_fast_draft + " " + resp.tactic_full).lower()
                if has_note or (mode == "E" and has_note and has_txt):
                    if mode == "E":
                        if has_note and has_txt:
                            missing_warned += 1
                    elif has_note and "MISSING_ENEMY_WARNING" not in issue_codes:
                        missing_warned += 1

            # Tactical quality
            if len(resp.tactic_fast_draft.split()) <= 50:
                le50_count += 1
            if resp.tactic_fast_draft.strip().endswith(".") and "TRUNCATED_SENTENCE" not in issue_codes:
                non_trunc_count += 1
            if (
                ("ma nhãn" in resp.tactic_fast_draft.lower() and "ma-nhan" in items[0])
                or ("mở trói" in resp.tactic_fast_draft.lower() and "mo-troi" in items[0])
                or ("thần khiên" in resp.tactic_fast_draft.lower() and "than-khien" in items[0])
                or ("áo choàng thần ra" in resp.tactic_fast_draft.lower() or "hỏa diệm" in resp.tactic_fast_draft.lower() or "giảm hồi" in resp.tactic_fast_draft.lower())
                or any(h.name.lower() in resp.tactic_fast_draft.lower() for h in s.heroes)
            ):
                grounded_tactic_count += 1

            # Internal symbolic rule compliance (explicitly NOT external mechanism accuracy)
            r_devs = _check_internal_rule_compliance(items, s, rep)
            if r_devs:
                mech_err_cases += 1
                mech_err_total += len(r_devs)

            # Equipment metrics
            if item_set & {"khien-huyen-thoai", "ao-choang-bang-gia"}:
                kht_or_bg_count += 1
            if rep.require_mr_by_slot4:
                mr_s34_req += 1
                if set(items[2:4]) & {"giap-gaia", "huan-chuong-troy"}:
                    mr_s34_hit += 1
            if rep.need_anti_heal_early:
                ra_req += 1
                if "ao-choang-than-ra" in items[2:4]:
                    ra_hit += 1

            sup_ok = True
            if s.true_stealth_heroes and "ma-nhan" not in items[0]:
                sup_ok = False
            elif not s.true_stealth_heroes and s.camouflage_heroes and "ma-nhan" in items[0]:
                sup_ok = False
            elif (len(s.cleansable_cc_heroes) >= 2 or s.cleansable_cc_pressure >= 0.90) and not s.true_stealth_heroes and "mo-troi" not in items[0]:
                sup_ok = False
            if sup_ok:
                sup_boot_hit += 1

            if cid in gpt_by_cid:
                g_items = gpt_by_cid[cid]
                overlap = len(set(items[2:4]) & set(g_items[2:4])) / 2.0
                dev_ref_slot34_overlap.append(overlap)

            # Evaluate every mode's chosen build apples-to-apples on the SAME calibrated enhanced threat
            common_rstats = compute_rune_stats(resp.runes, engine.knowledge)
            common_ev = evaluate_build(
                items,
                s.enhanced_threat,
                engine.knowledge,
                rune_stats=common_rstats,
                ra_applicability=s.ra_applicability,
            )
            obj = common_ev.objectives
            mid_vals.append(float(obj.get("midgame_survival", 0.0)))
            late_vals.append(float(obj.get("burst_survival", 0.0)) * 0.5 + float(obj.get("sustained_survival", 0.0)) * 0.5)
            peel_vals.append(float(obj.get("peel_utility", 0.0)))
            robust_vals.append(float(obj.get("worst_case_survival", 0.0)))

        # Offline network socket check
        orig_socket = socket.socket

        def _blocked(*_a: Any, **_k: Any) -> Any:
            raise OSError("Network blocked")

        socket.socket = _blocked  # type: ignore[misc]
        try:
            r_off = engine.advise(
                AdviceRequest(
                    enemies=dev_cases[0]["enemies"],
                    fast_draft=True,
                    ablation_mode=mode,  # type: ignore[arg-type]
                )
            )
            offline_ok = len(r_off.items) == 6 and not r_off.constraint_violations
        finally:
            socket.socket = orig_socket  # type: ignore[misc]

        lat_sorted = sorted(latencies)
        p95_idx = min(len(lat_sorted) - 1, int(0.95 * len(lat_sorted)))
        n = len(dev_cases)
        results_by_mode[mode] = {
            "cases": n,
            "equipment_quality": {
                "mr_by_slot4_on_high_magic": f"{mr_s34_hit}/{mr_s34_req}",
                "mr_by_slot4_rate": round(mr_s34_hit / max(mr_s34_req, 1), 4),
                "ra_early_on_heavy_heal": f"{ra_hit}/{ra_req}",
                "ra_early_rate": round(ra_hit / max(ra_req, 1), 4),
                "support_rule_compliance": round(sup_boot_hit / sup_boot_req, 4),
                "expanded_pool_kht_or_bg_cases": kht_or_bg_count,
                "mean_midgame_survival": round(statistics.mean(mid_vals), 4),
                "mean_lategame_survival": round(statistics.mean(late_vals), 4),
                "mean_peel_utility": round(statistics.mean(peel_vals), 4),
                "mean_worst_case_survival": round(statistics.mean(robust_vals), 4),
                "dev_m5_slot34_overlap_not_acceptance": round(statistics.mean(dev_ref_slot34_overlap), 4)
                if dev_ref_slot34_overlap
                else None,
            },
            "tactical_quality": {
                "within_50_words_rate": round(le50_count / n, 4),
                "non_truncated_rate": round(non_trunc_count / n, 4),
                "mechanism_grounded_rate": round(grounded_tactic_count / n, 4),
            },
            "internal_rule_compliance": {
                "rule_compliance_rate": round(1.0 - (mech_err_cases / n), 4),
                "cases_with_deviation": mech_err_cases,
                "deviation_rate": round(mech_err_cases / n, 4),
                "total_deviations": mech_err_total,
                "note": "Internal symbolic rule adherence only; NEVER interpret as external empirical mechanism accuracy.",
            },
            "logic_violations": {
                "constraint_violations": constraint_viols,
                "wrong_hero_mentions": wrong_hero_cases,
                "unowned_item_instructions": unowned_item_cases,
                "other_semantic_conflations": other_logic_cases,
                "missing_enemy_warning_coverage": round(missing_warned / max(missing_cases, 1), 4),
                "missing_enemy_cases": missing_cases,
                "missing_enemy_warned": missing_warned,
            },
            "performance": {
                "warm_p50_ms": round(statistics.median(lat_sorted), 2),
                "warm_p95_ms": round(lat_sorted[p95_idx], 2),
                "warm_max_ms": round(lat_sorted[-1], 2),
                "offline_ok": offline_ok,
            },
        }

    report = {
        "milestone": "Milestone 6 — Hybrid Thane Intelligence Engine V2",
        "dataset_scope": "66 development cases (33 independent_benchmark_v1 + 33 retired_m5_dev, strict leave-one-out CBR); NEVER use to claim surpassing ChatGPT without a fresh untouched holdout V2.",
        "ablation_modes": {
            "A": "Pure Optimizer M4.3",
            "B": "A + Mechanism Knowledge Graph + Symbolic Reasoner",
            "C": "B + Case-Based Reasoning (Leave-One-Out)",
            "D": "C + Joint Multi-Objective & Rune/Enchantment/Spell Optimization",
            "E": "D + Structured Tactical Planner + Semantic Verifier (Full V2)",
        },
        "results": results_by_mode,
    }
    target_out = out_path or (root / "reports" / "m6-v2-ablation.json")
    target_out.parent.mkdir(parents=True, exist_ok=True)
    target_out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


def run_candidate_pool_sensitivity(
    root: Path,
    *,
    caps: tuple[int, ...] = (26, 52, 104, 0),
    sample_size: int = 33,
) -> dict[str, Any]:
    """Compare HybridThaneOptimizer candidate cap sensitivity (26 vs 52 vs 104 vs unlimited)."""
    engine = ThaneEngine(root)
    dev_cases = _load_dev_cases(root)[33 : 33 + sample_size]  # 33 M5 dev cases
    prepared: list[tuple[str, Any, Any, list[list[str]]]] = []
    for c in dev_cases:
        s = engine.mgraph.summarize_team(c["enemies"])
        rep = engine.symbolic.infer(s, engine.knowledge)
        ret = engine.cbr.retrieve(s, top_k=5, exclude_enemy_sets={frozenset(c["enemies"])})
        cbr_c = engine.cbr.reuse_and_revise(ret, s, rep, engine.knowledge)
        prepared.append((c["case_id"], s, rep, cbr_c))

    # Warmup
    _, ws, wr, wc = prepared[0]
    _ = engine.hybrid_opt.optimize(ws, wr, wc, engine.knowledge, max_candidates=52)

    by_cap: dict[str, Any] = {}
    ref_out: dict[str, dict[str, Any]] = {}
    for cap in (*[x for x in caps if x == 0], *[x for x in caps if x != 0]):
        label = "unlimited" if cap <= 0 else str(cap)
        times: list[float] = []
        eval_counts: list[int] = []
        chosen: dict[str, dict[str, Any]] = {}
        for cid, s, rep, cbr_c in prepared:
            t0 = time.perf_counter()
            opt = engine.hybrid_opt.optimize(
                s,
                rep,
                cbr_c,
                engine.knowledge,
                max_candidates=cap,
                pure_beam_width=8 if cap == 0 or cap >= 104 else 6,
                joint_top_k=5,
            )
            times.append((time.perf_counter() - t0) * 1000.0)
            eval_counts.append(int(opt["candidates_evaluated"]))
            best = opt["best"]
            chosen[cid] = {
                "items": list(best.items),
                "scalar_utility": best.scalar_utility,
                "regret": best.regret,
            }
        if cap == 0:
            ref_out = chosen
        times.sort()
        p95_idx = min(len(times) - 1, int(0.95 * len(times)))
        by_cap[label] = {
            "cases": len(prepared),
            "mean_candidates_evaluated": round(statistics.mean(eval_counts), 2),
            "warm_p50_ms": round(statistics.median(times), 2),
            "warm_p95_ms": round(times[p95_idx], 2),
            "warm_max_ms": round(times[-1], 2),
            "chosen": chosen,
        }

    summary: dict[str, Any] = {}
    for label, row in by_cap.items():
        flips = 0
        util_gaps: list[float] = []
        for cid, ch in row["chosen"].items():
            ref = ref_out[cid]
            if ch["items"] != ref["items"]:
                flips += 1
            util_gaps.append(round(ref["scalar_utility"] - ch["scalar_utility"], 5))
        summary[label] = {
            "mean_candidates_evaluated": row["mean_candidates_evaluated"],
            "flips_vs_unlimited": flips,
            "flip_rate_vs_unlimited": round(flips / max(len(prepared), 1), 4),
            "mean_utility_gap_vs_unlimited": round(statistics.mean(util_gaps), 5),
            "max_utility_gap_vs_unlimited": round(max(util_gaps), 5),
            "warm_p50_ms": row["warm_p50_ms"],
            "warm_p95_ms": row["warm_p95_ms"],
            "warm_max_ms": row["warm_max_ms"],
        }
    return {"cases": len(prepared), "by_cap": summary}


def compare_m43_vs_v2_same_simulator(root: Path) -> dict[str, Any]:
    """Compare M4.3 (Mode A) vs V2 (Mode E, LOO CBR) on the exact same enhanced threat & simulator."""
    engine = ThaneEngine(root)
    dev_cases = _load_dev_cases(root)
    deltas_mid: list[float] = []
    deltas_late: list[float] = []
    deltas_worst: list[float] = []
    deltas_peel: list[float] = []
    deltas_ah: list[float] = []

    tk_to_mt_cases: list[dict[str, float]] = []
    ra_shift_cases: list[dict[str, float]] = []
    kht_cases: list[dict[str, float]] = []

    for c in dev_cases:
        s = engine.mgraph.summarize_team(c["enemies"])
        ra = engine.advise(AdviceRequest(enemies=c["enemies"], fast_draft=True, explain=True, ablation_mode="A"))
        re = engine.advise(AdviceRequest(enemies=c["enemies"], fast_draft=True, explain=True, ablation_mode="E", cbr_exclude_exact=True))
        ia, ie = [x.id for x in ra.items], [x.id for x in re.items]
        eva = evaluate_build(
            ia, s.enhanced_threat, engine.knowledge, rune_stats=compute_rune_stats(ra.runes, engine.knowledge), ra_applicability=s.ra_applicability
        )
        eve = evaluate_build(
            ie, s.enhanced_threat, engine.knowledge, rune_stats=compute_rune_stats(re.runes, engine.knowledge), ra_applicability=s.ra_applicability
        )
        dm = eve.objectives["midgame_survival"] - eva.objectives["midgame_survival"]
        dl = 0.5 * (eve.objectives["burst_survival"] + eve.objectives["sustained_survival"]) - 0.5 * (
            eva.objectives["burst_survival"] + eva.objectives["sustained_survival"]
        )
        dw = eve.objectives["worst_case_survival"] - eva.objectives["worst_case_survival"]
        dp = eve.objectives["peel_utility"] - eva.objectives["peel_utility"]
        da = eve.objectives["anti_heal_impact"] - eva.objectives["anti_heal_impact"]
        deltas_mid.append(dm)
        deltas_late.append(dl)
        deltas_worst.append(dw)
        deltas_peel.append(dp)
        deltas_ah.append(da)

        if "than-khien" in ia[0] and "mo-troi" in ie[0]:
            tk_to_mt_cases.append({"mid": dm, "peel": dp})
        if "ao-choang-than-ra" in ie[2:4] and "ao-choang-than-ra" not in ia[2:4]:
            ra_shift_cases.append({"mid": dm, "antiheal": da, "peel": dp})
        if "khien-huyen-thoai" in ie and "khien-huyen-thoai" not in ia:
            kht_cases.append({"mid": dm, "late": dl, "peel": dp})

    return {
        "cases": len(dev_cases),
        "mean_deltas_v2_minus_m43": {
            "midgame_survival": round(statistics.mean(deltas_mid), 4),
            "lategame_survival": round(statistics.mean(deltas_late), 4),
            "worst_case_survival": round(statistics.mean(deltas_worst), 4),
            "peel_utility": round(statistics.mean(deltas_peel), 4),
            "anti_heal_impact": round(statistics.mean(deltas_ah), 4),
        },
        "tradeoff_decomposition": {
            "than_khien_to_mo_troi": {
                "count": len(tk_to_mt_cases),
                "mean_midgame_survival_delta": round(statistics.mean(x["mid"] for x in tk_to_mt_cases), 4) if tk_to_mt_cases else 0.0,
                "mean_peel_utility_delta": round(statistics.mean(x["peel"] for x in tk_to_mt_cases), 4) if tk_to_mt_cases else 0.0,
                "reason": "Trong Simulator, Thần khiên cộng sẵn 680–1800 khiên cá nhân ở t=0 còn Mở trói có 0 khiên cá nhân nhưng tăng mạnh giải khống chế bảo kê.",
            },
            "v2_added_early_ra_slot34": {
                "count": len(ra_shift_cases),
                "mean_midgame_survival_delta": round(statistics.mean(x["mid"] for x in ra_shift_cases), 4) if ra_shift_cases else 0.0,
                "mean_anti_heal_delta": round(statistics.mean(x["antiheal"] for x in ra_shift_cases), 4) if ra_shift_cases else 0.0,
                "reason": "Đổi slot 3–4 từ Phù chú/Khiên Thánh Quang sang Ra hoặc Gaia/Troy làm giảm HP thô cá nhân ở t=0 để đổi lấy Tróc nã 40% và kháng phép đúng nhịp.",
            },
            "v2_adopted_khien_huyen_thoai": {
                "count": len(kht_cases),
                "mean_midgame_survival_delta": round(statistics.mean(x["mid"] for x in kht_cases), 4) if kht_cases else 0.0,
                "mean_peel_utility_delta": round(statistics.mean(x["peel"] for x in kht_cases), 4) if kht_cases else 0.0,
                "reason": "Khiên huyền thoại đổi HP phẳng lấy 360 giáp + 20% CDR (hồi chiêu bảo kê nhanh hơn và tránh bơm HP thô trước chuẩn %HP).",
            },
        },
    }


def run_m7_qa(root: Path, *, out_path: Path | None = None) -> dict[str, Any]:
    """Run Milestone 7 QA validation: candidate cap sensitivity + M4.3 vs V2 same-simulator audit."""
    ablation = run_v2_ablation(root)
    cap_sens = run_candidate_pool_sensitivity(root)
    sim_cmp = compare_m43_vs_v2_same_simulator(root)
    payload = {
        "milestone": "Milestone 7 — Final Hybrid V2 Quality Assurance",
        "candidate_pool_sensitivity": cap_sens,
        "m43_vs_v2_same_simulator": sim_cmp,
        "v2_ablation_summary": ablation["results"],
    }
    target = out_path or (root / "reports" / "m7-qa-validation.json")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return payload
