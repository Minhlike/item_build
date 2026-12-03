from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path
from typing import Any

from .constraints import validate_items
from .dataset_d import (
    DatasetDObservation,
    load_calibration_observations,
    load_validation_observations,
    measurement_source,
    validate_dataset_d,
)
from .knowledge import KnowledgeAdapter
from .ml_pipeline import GOLDEN_CASES
from .optimizer import ThaneBuildOptimizer
from .simulator import (
    DEFAULT_ASSUMPTIONS,
    ShieldStateConfig,
    SimAssumptions,
    SimEvent,
    _def_mitigation,
    _effective_defense,
    _resolve_bound,
    _sum_item_stats,
    build_combat_state,
    compute_ktq_shield,
    simulate_timeline,
)
from .threat import encode_team_threat


def _clamp(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, val))


def _fit_linear_bounded(
    levels: list[int],
    values: list[float],
    default_b0: float,
    default_slope: float,
    b0_bounds: tuple[float, float],
    slope_bounds: tuple[float, float],
) -> tuple[float, float, bool]:
    """Fit value = b0 + slope*(level - 1); return (b0, slope, underdetermined)."""
    if len(set(levels)) < 2:
        return default_b0, default_slope, True
    xs = [float(lvl - 1) for lvl in levels]
    mx = sum(xs) / len(xs)
    my = sum(values) / len(values)
    denom = sum((x - mx) ** 2 for x in xs)
    if denom <= 1e-9:
        return default_b0, default_slope, True
    slope = sum((x - mx) * (y - my) for x, y in zip(xs, values, strict=True)) / denom
    b0 = my - slope * mx
    return (
        round(_clamp(b0, *b0_bounds), 2),
        round(_clamp(slope, *slope_bounds), 3),
        False,
    )


def _is_solo_ktq_obs(r: DatasetDObservation) -> bool:
    txt = f"{r.condition_id} {r.shield_state} {r.trigger_condition}".lower()
    return any(tok in txt for tok in ("solo", "alone", "no_ally", "khong_dong_minh", "mot_minh"))


def _ktq_max_hp_for_row(r: DatasetDObservation, assumptions: SimAssumptions) -> float:
    if r.max_hp is not None and r.max_hp > 0:
        return float(r.max_hp)
    lvl = r.hero_level - 1
    return (assumptions.base_hp_lv1 + assumptions.hp_per_lvl * lvl) * assumptions.thane_base_scale + 1000.0


def _eval_mechanism_errors(
    rows: list[DatasetDObservation],
    assumptions: SimAssumptions,
    knowledge: KnowledgeAdapter,
) -> dict[str, Any]:
    """Evaluate per-mechanism errors strictly separated by unit, aggregated via dimensionless normalization."""
    errors_by_mech: dict[str, dict[str, Any]] = {}

    def _rec(mech: str, unit: str, abs_err: float, norm_err: float) -> None:
        entry = errors_by_mech.setdefault(mech, {"status": "evaluated", "unit": unit, "pairs": []})
        entry["pairs"].append((abs_err, norm_err))

    def _not_eval(mech: str, unit: str, reason: str) -> None:
        if mech not in errors_by_mech:
            errors_by_mech[mech] = {"status": "not_evaluable", "unit": unit, "reason": reason, "pairs": []}

    for r in rows:
        m = r.measurements
        if r.trial_id == "D-01":
            lvl = r.hero_level - 1
            pred_hp = (assumptions.base_hp_lv1 + assumptions.hp_per_lvl * lvl) * assumptions.thane_base_scale
            pred_ar = (assumptions.base_armor_lv1 + assumptions.armor_per_lvl * lvl) * assumptions.thane_base_scale
            pred_mr = (assumptions.base_mr_lv1 + assumptions.mr_per_lvl * lvl) * assumptions.thane_base_scale
            for mech_name, unit, key, pred in (
                ("thane_base_hp", "hp", "max_hp", pred_hp),
                ("thane_base_armor", "armor", "armor", pred_ar),
                ("thane_base_mr", "magic_defense", "magic_defense", pred_mr),
            ):
                if measurement_source(r, key) != "direct_observation":
                    _not_eval(mech_name, unit, "formula_derived_excluded_from_validation")
                    continue
                obs = m[key]
                err = abs(pred - obs)
                _rec(mech_name, unit, err, err / max(obs, 1.0))

        elif r.trial_id == "D-03":
            if measurement_source(r, "troy_shield_hp") != "direct_observation":
                _not_eval("troy_shield", "hp", "formula_derived_excluded_from_validation")
                continue
            pred_sh = (
                _resolve_bound(460.0, 1300.0, r.hero_level, assumptions.troy_shield_mode)
                * assumptions.troy_shield_scale
            )
            obs = m["troy_shield_hp"]
            err = abs(pred_sh - obs)
            _rec("troy_shield", "hp", err, err / max(obs, 1.0))

        elif r.trial_id == "D-08":
            if measurement_source(r, "ktq_shield_hp") != "direct_observation":
                _not_eval("ktq_shield", "hp", "formula_derived_excluded_from_validation")
                continue
            has_ally = not _is_solo_ktq_obs(r)
            max_hp_used = _ktq_max_hp_for_row(r, assumptions)
            pred_sh = compute_ktq_shield(r.hero_level, max_hp_used, assumptions, has_ally_nearby=has_ally)
            obs = m["ktq_shield_hp"]
            err = abs(pred_sh - obs)
            _rec("ktq_shield", "hp", err, err / max(obs, 1.0))

        elif r.trial_id == "D-11":
            if measurement_source(r, "observed_damage") != "direct_observation":
                _not_eval("armor_mitigation", "damage", "formula_derived_excluded_from_validation")
                continue
            raw = m["raw_damage"]
            armor = m["target_armor"]
            obs_dmg = m["observed_damage"]
            eff = _effective_defense(
                armor,
                float(m.get("armor_red", 0.0)),
                float(m.get("pct_pen", 0.0)),
                float(m.get("flat_pen", 0.0)),
                assumptions.pen_order,
                float(m.get("flat_red", 0.0)),
            )
            pred_dmg = raw * (1.0 - _def_mitigation(eff, assumptions.armor_k))
            err = abs(pred_dmg - obs_dmg)
            _rec("armor_mitigation", "damage", err, err / max(obs_dmg, 1.0))

        elif r.trial_id == "D-13":
            if "wave1_magic_dmg" not in m or "wave2_magic_dmg" not in m:
                _not_eval("val_d13_two_wave_troy_vs_gaia", "hp", "missing_wave_damage_inputs")
                continue
            w1, w2 = m["wave1_magic_dmg"], m["wave2_magic_dmg"]
            events_troy = [
                SimEvent(1.0, "damage", {"damage_kind": "magic", "flat": w1}),
                SimEvent(5.5, "troy_state_set", {"state": "broken"}),
                SimEvent(6.0, "damage", {"damage_kind": "magic", "flat": w2}),
            ]
            events_gaia = [
                SimEvent(1.0, "damage", {"damage_kind": "magic", "flat": w1}),
                SimEvent(6.0, "damage", {"damage_kind": "magic", "flat": w2}),
            ]
            st_t, _, _, _ = _sum_item_stats(["huan-chuong-troy"], knowledge, hero_level=r.hero_level, rune_stats={}, assumptions=assumptions)
            st_g, _, _, _ = _sum_item_stats(["giap-gaia"], knowledge, hero_level=r.hero_level, rune_stats={}, assumptions=assumptions)
            sim_t = simulate_timeline(
                build_combat_state(["huan-chuong-troy"], st_t, hero_level=r.hero_level, shield_cfg=ShieldStateConfig(troy_state="full"), assumptions=assumptions),
                events_troy,
                duration_s=8.5,
            )
            sim_g = simulate_timeline(
                build_combat_state(["giap-gaia"], st_g, hero_level=r.hero_level, shield_cfg=ShieldStateConfig(gaia_state="ready"), assumptions=assumptions),
                events_gaia,
                duration_s=8.5,
            )
            pred_diff = sim_g.hp - sim_t.hp
            obs_diff = m["gaia_wave2_hp_after"] - m["troy_wave2_hp_after"]
            err = abs(pred_diff - obs_diff)
            _rec("val_d13_two_wave_troy_vs_gaia", "hp", err, err / max(abs(obs_diff), 100.0))

        elif r.trial_id == "D-14":
            if "incoming_true_dmg" not in m and "incoming_phys_dmg" not in m:
                _not_eval("val_d14_phu_chu_vs_ktt", "hp", "missing_scenario_damage_inputs")
                continue
            raw_true = m.get("incoming_true_dmg", 0.0)
            raw_phys = m.get("incoming_phys_dmg", 0.0)
            dur = m.get("duration_s", 8.0)
            evs = []
            if raw_phys > 0:
                evs.append(SimEvent(0.5, "damage", {"damage_kind": "physical", "flat": raw_phys}))
            if raw_true > 0:
                evs.append(SimEvent(1.0, "damage", {"damage_kind": "true", "flat": raw_true}))
            st_pc, _, _, _ = _sum_item_stats(["phu-chu-truong-sinh"], knowledge, hero_level=r.hero_level, rune_stats={}, assumptions=assumptions)
            st_ktt, _, _, _ = _sum_item_stats(["khien-that-truyen"], knowledge, hero_level=r.hero_level, rune_stats={}, assumptions=assumptions)
            sim_pc = simulate_timeline(build_combat_state(["phu-chu-truong-sinh"], st_pc, hero_level=r.hero_level, assumptions=assumptions), evs, duration_s=dur)
            sim_ktt = simulate_timeline(build_combat_state(["khien-that-truyen"], st_ktt, hero_level=r.hero_level, assumptions=assumptions), evs, duration_s=dur)
            pred_pc_loss = st_pc["hp"] - sim_pc.hp
            pred_ktt_loss = st_ktt["hp"] - sim_ktt.hp
            pred_diff = pred_ktt_loss - pred_pc_loss
            obs_diff = m["hp_loss_ktt"] - m["hp_loss_phu_chu"]
            err = abs(pred_diff - obs_diff)
            _rec("val_d14_phu_chu_vs_ktt", "hp", err, err / max(abs(obs_diff), 100.0))

        elif r.trial_id == "D-15":
            sh_no_ra = m["shield_without_ra"]
            sh_with_ra = m["shield_with_ra"]
            st_base, _, _, _ = _sum_item_stats([], knowledge, hero_level=r.hero_level, rune_stats={}, assumptions=assumptions)
            cs_no = build_combat_state([], st_base, hero_level=r.hero_level, assumptions=assumptions)
            cs_ra = build_combat_state([], st_base, hero_level=r.hero_level, assumptions=assumptions)
            sim_no = simulate_timeline(cs_no, [SimEvent(0.0, "shield", {"amount": sh_no_ra, "duration_s": 5.0, "shield_type": "general"}), SimEvent(1.0, "damage", {"damage_kind": "physical", "flat": 50.0})], duration_s=2.0)
            sim_ra = simulate_timeline(cs_ra, [SimEvent(0.0, "anti_heal_window", {"start_s": 0.0, "end_s": 5.0, "reduction": 0.4}), SimEvent(0.0, "shield", {"amount": sh_no_ra, "duration_s": 5.0, "shield_type": "general"}), SimEvent(1.0, "damage", {"damage_kind": "physical", "flat": 50.0})], duration_s=2.0)
            pred_ratio = sim_ra.total_shield_absorbed / max(sim_no.total_shield_absorbed, 1e-6)
            obs_ratio = sh_with_ra / max(sh_no_ra, 1.0)
            err = abs(pred_ratio - obs_ratio)
            _rec("val_d15_shield_antiheal_invariance", "ratio", err, err / max(obs_ratio, 1e-6))

        elif r.trial_id == "D-16":
            c_kc = m["crit_dmg_kien_cuong"]
            c_hv = m["crit_dmg_ho_ve"]
            st_kc, _, _, _ = _sum_item_stats(["giay-kien-cuong"], knowledge, hero_level=r.hero_level, rune_stats={}, assumptions=assumptions)
            st_hv, _, _, _ = _sum_item_stats(["giay-ho-ve"], knowledge, hero_level=r.hero_level, rune_stats={}, assumptions=assumptions)
            if m.get("same_armor", 0.0) >= 0.5 or "same_armor" in r.condition_id.lower():
                st_hv["armor"] = st_kc["armor"]
            mit_kc = _def_mitigation(st_kc["armor"], assumptions.armor_k)
            raw_crit = c_kc / max(1.0 - mit_kc, 1e-6)
            sim_kc = simulate_timeline(build_combat_state(["giay-kien-cuong"], st_kc, hero_level=r.hero_level, assumptions=assumptions), [SimEvent(0.5, "damage", {"damage_kind": "physical", "flat": raw_crit})], duration_s=2.0)
            sim_hv = simulate_timeline(build_combat_state(["giay-ho-ve"], st_hv, hero_level=r.hero_level, assumptions=assumptions), [SimEvent(0.5, "damage", {"damage_kind": "physical", "flat": raw_crit})], duration_s=2.0)
            pred_ratio = sim_hv.total_damage_taken / max(sim_kc.total_damage_taken, 1e-6)
            obs_ratio = c_hv / max(c_kc, 1e-6)
            err = abs(pred_ratio - obs_ratio)
            _rec("val_d16_giay_ho_ve_mitigation", "ratio", err, err / max(obs_ratio, 1e-6))

        elif r.trial_id == "D-17":
            if "raw_incoming_dmg" not in m:
                _not_eval("val_d17_gaia_passive_antiheal", "hp", "missing_scenario_damage_inputs")
                continue
            raw_dmg = m["raw_incoming_dmg"]
            dur = m.get("duration_s", 6.0)
            ah = m.get("anti_heal", 0.4)
            st_g, _, _, _ = _sum_item_stats(["giap-gaia"], knowledge, hero_level=r.hero_level, rune_stats={}, assumptions=assumptions)
            evs = [
                SimEvent(0.0, "anti_heal_window", {"start_s": 0.0, "end_s": dur, "reduction": ah}),
                SimEvent(0.5, "damage", {"damage_kind": "physical", "flat": raw_dmg}),
            ]
            sim_g = simulate_timeline(build_combat_state(["giap-gaia"], st_g, hero_level=r.hero_level, assumptions=assumptions), evs, duration_s=dur)
            obs_heal = m["combined_heal_observed"]
            err = abs(sim_g.total_healed - obs_heal)
            _rec("val_d17_gaia_passive_antiheal", "hp", err, err / max(obs_heal, 1.0))

        elif r.trial_id == "D-18":
            if "incoming_phys_dmg" not in m and "incoming_magic_dmg" not in m:
                _not_eval("val_d18_slot3_4_gold_path", "hp", "missing_scenario_damage_inputs")
                continue
            phys_d = m.get("incoming_phys_dmg", 0.0)
            mag_d = m.get("incoming_magic_dmg", 0.0)
            dur = m.get("duration_s", 6.0)
            path_a = r.items if len(r.items) >= 2 else ["dai-dia-mo-troi", "giay-kien-cuong", "khien-that-truyen", "giap-gaia"]
            path_b = ["dai-dia-mo-troi", "giay-kien-cuong", "ao-choang-than-ra", "khien-thanh-quang"]
            evs = []
            if phys_d > 0:
                evs.append(SimEvent(0.5, "damage", {"damage_kind": "physical", "flat": phys_d}))
            if mag_d > 0:
                evs.append(SimEvent(0.7, "damage", {"damage_kind": "magic", "flat": mag_d}))
            st_a, _, _, _ = _sum_item_stats(path_a, knowledge, hero_level=r.hero_level, rune_stats={}, assumptions=assumptions)
            st_b, _, _, _ = _sum_item_stats(path_b, knowledge, hero_level=r.hero_level, rune_stats={}, assumptions=assumptions)
            sim_a = simulate_timeline(build_combat_state(path_a, st_a, hero_level=r.hero_level, assumptions=assumptions), evs, duration_s=dur)
            sim_b = simulate_timeline(build_combat_state(path_b, st_b, hero_level=r.hero_level, assumptions=assumptions), evs, duration_s=dur)
            pred_diff = sim_a.hp - sim_b.hp
            obs_diff = m["hp_after_path_a"] - m["hp_after_path_b"]
            err = abs(pred_diff - obs_diff)
            _rec("val_d18_slot3_4_gold_path", "hp", err, err / max(abs(obs_diff), 100.0))

    summary: dict[str, Any] = {}
    mech_norms: list[float] = []
    n_eval = 0
    n_not_eval = 0
    for mech, info in errors_by_mech.items():
        if info["status"] == "not_evaluable":
            n_not_eval += 1
            st = (
                "skipped_circular_formula_derived"
                if info["reason"] == "formula_derived_excluded_from_validation"
                else "not_evaluable"
            )
            summary[mech] = {
                "status": st,
                "unit": info["unit"],
                "reason": info["reason"],
                "n": 0,
                "mae": None,
                "normalized_error": None,
            }
            continue
        n_eval += 1
        pairs = info["pairs"]
        mae = sum(p[0] for p in pairs) / len(pairs)
        norm_err = sum(p[1] for p in pairs) / len(pairs)
        mech_norms.append(norm_err)
        summary[mech] = {
            "status": "evaluated",
            "unit": info["unit"],
            "n": len(pairs),
            "mae": round(mae, 3),
            "normalized_error": round(norm_err, 4),
        }

    mean_norm = round(sum(mech_norms) / len(mech_norms), 4) if mech_norms else None
    return {
        "mean_normalized_error": mean_norm,
        "evaluated_mechanisms_count": n_eval,
        "not_evaluable_mechanisms_count": n_not_eval,
        "by_mechanism": summary,
    }


def _fit_subset_mechanisms(
    cal_rows: list[DatasetDObservation],
    baseline: SimAssumptions,
) -> tuple[SimAssumptions, list[str], list[str], list[str], list[str], dict[str, Any]]:
    """Fit non-circular direct mechanisms without requiring the entire 12-trial split."""
    underdetermined: list[str] = []
    fitted_mechs: list[str] = []
    skipped_mechs: list[str] = []
    skipped_circular: list[str] = []

    # 1. D-01 Thane base stats (direct_observation only)
    d01_all = [r for r in cal_rows if r.trial_id == "D-01"]
    d01 = [
        r
        for r in d01_all
        if all(
            measurement_source(r, k) == "direct_observation"
            for k in ("max_hp", "armor", "magic_defense")
        )
    ]
    if d01:
        lvls = [r.hero_level for r in d01]
        hp0, hp_g, hp_und = _fit_linear_bounded(lvls, [r.measurements["max_hp"] for r in d01], baseline.base_hp_lv1, baseline.hp_per_lvl, (2600.0, 4400.0), (240.0, 520.0))
        ar0, ar_g, ar_und = _fit_linear_bounded(lvls, [r.measurements["armor"] for r in d01], baseline.base_armor_lv1, baseline.armor_per_lvl, (80.0, 220.0), (14.0, 42.0))
        mr0, mr_g, mr_und = _fit_linear_bounded(lvls, [r.measurements["magic_defense"] for r in d01], baseline.base_mr_lv1, baseline.mr_per_lvl, (30.0, 100.0), (4.0, 18.0))
        if hp_und or ar_und or mr_und:
            underdetermined.append("thane_per_level_growth (<2 cấp độ khác nhau trong D-01)")
        else:
            fitted_mechs.append("thane_base_stats")
    else:
        hp0, hp_g = baseline.base_hp_lv1, baseline.hp_per_lvl
        ar0, ar_g = baseline.base_armor_lv1, baseline.armor_per_lvl
        mr0, mr_g = baseline.base_mr_lv1, baseline.mr_per_lvl
        if d01_all:
            skipped_circular.append("thane_base_stats")
        else:
            skipped_mechs.append("thane_base_stats")

    # 2. D-11 armor_k in [450, 750] & pen_order hypothesis check (direct_observation only)
    d11_all = [r for r in cal_rows if r.trial_id == "D-11"]
    d11 = [r for r in d11_all if measurement_source(r, "observed_damage") == "direct_observation"]
    best_k = baseline.armor_k
    best_pen_order = baseline.pen_order
    pen_test: dict[str, Any] = {
        "status": "unverified_hypothesis_pending_vn_client_test",
        "active_prior": baseline.pen_order,
    }
    if not d11:
        if d11_all:
            skipped_circular.append("armor_mitigation")
        else:
            skipped_mechs.append("armor_mitigation")
    else:
        armors = [r.measurements["target_armor"] for r in d11]
        if len(d11) < 2 or (max(armors) - min(armors) < 100.0):
            underdetermined.append("armor_k (<2 mốc giáp cách biệt >=100 trong D-11)")
        else:
            fitted_mechs.append("armor_mitigation")
            pen_rows = [r for r in d11 if r.measurements.get("flat_pen", 0.0) > 0 and r.measurements.get("pct_pen", 0.0) > 0]
            orders_to_try = ("aov_flat_then_pct", "pct_then_flat") if pen_rows else (baseline.pen_order,)
            best_mae = float("inf")
            order_errors: dict[str, float] = {}
            for cand_order in orders_to_try:
                cand_best_mae = float("inf")
                cand_best_k = baseline.armor_k
                for cand_k in range(450, 751, 5):
                    mae = sum(
                        abs(
                            r.measurements["raw_damage"]
                            * (
                                1.0
                                - _def_mitigation(
                                    _effective_defense(
                                        r.measurements["target_armor"],
                                        float(r.measurements.get("armor_red", 0.0)),
                                        float(r.measurements.get("pct_pen", 0.0)),
                                        float(r.measurements.get("flat_pen", 0.0)),
                                        cand_order,  # type: ignore[arg-type]
                                        float(r.measurements.get("flat_red", 0.0)),
                                    ),
                                    float(cand_k),
                                )
                            )
                            - r.measurements["observed_damage"]
                        )
                        for r in d11
                    ) / len(d11)
                    if mae < cand_best_mae:
                        cand_best_mae = mae
                        cand_best_k = float(cand_k)
                order_errors[cand_order] = round(cand_best_mae, 4)
                if cand_best_mae < best_mae:
                    best_mae = cand_best_mae
                    best_k = cand_best_k
                    best_pen_order = cand_order  # type: ignore[assignment]
            if pen_rows:
                pen_test = {
                    "status": "tested_on_vn_client",
                    "selected": best_pen_order,
                    "mae_by_order": order_errors,
                }

    # 3. D-03 troy_shield_scale in [0.70, 1.30] (direct_observation only; never circularly fit formula-derived tooltip values)
    d03_all = [r for r in cal_rows if r.trial_id == "D-03"]
    d03 = [r for r in d03_all if measurement_source(r, "troy_shield_hp") == "direct_observation"]
    if d03:
        ratios = [
            r.measurements["troy_shield_hp"] / max(1.0, _resolve_bound(460.0, 1300.0, r.hero_level, "interpolated"))
            for r in d03
        ]
        troy_scale = round(_clamp(sum(ratios) / len(ratios), 0.70, 1.30), 4)
        fitted_mechs.append("troy_shield")
    else:
        troy_scale = baseline.troy_shield_scale
        if d03_all:
            skipped_circular.append("troy_shield")
        else:
            skipped_mechs.append("troy_shield")

    # 4. D-08 ktq price (client_description/direct_observation) & shield scale (direct_observation only)
    d08_all = [r for r in cal_rows if r.trial_id == "D-08"]
    d08_price_rows = [
        r for r in d08_all
        if measurement_source(r, "shop_price_gold") in {"direct_observation", "client_description"}
    ]
    d08_shield = [r for r in d08_all if measurement_source(r, "ktq_shield_hp") == "direct_observation"]
    ktq_price = (
        sorted(int(round(r.measurements["shop_price_gold"])) for r in d08_price_rows)[len(d08_price_rows) // 2]
        if d08_price_rows
        else baseline.ktq_price_override
    )
    if d08_shield:
        tmp_for_ktq = SimAssumptions(
            base_hp_lv1=hp0,
            hp_per_lvl=hp_g,
            base_armor_lv1=ar0,
            armor_per_lvl=ar_g,
            base_mr_lv1=mr0,
            mr_per_lvl=mr_g,
            ktq_shield_scale=1.0,
        )
        k_ratios = []
        for r in d08_shield:
            has_ally = not _is_solo_ktq_obs(r)
            max_hp_used = _ktq_max_hp_for_row(r, tmp_for_ktq)
            base_pred = max(1.0, compute_ktq_shield(r.hero_level, max_hp_used, tmp_for_ktq, has_ally_nearby=has_ally))
            k_ratios.append(r.measurements["ktq_shield_hp"] / base_pred)
        ktq_scale = round(_clamp(sum(k_ratios) / len(k_ratios), 0.70, 1.30), 4)
        fitted_mechs.append("ktq_shield")
    else:
        ktq_scale = baseline.ktq_shield_scale
        if d08_all:
            skipped_circular.append("ktq_shield")
        else:
            skipped_mechs.append("ktq_shield")

    fitted = SimAssumptions(
        base_hp_lv1=hp0,
        hp_per_lvl=hp_g,
        base_armor_lv1=ar0,
        armor_per_lvl=ar_g,
        base_mr_lv1=mr0,
        mr_per_lvl=mr_g,
        armor_k=best_k,
        pen_order=best_pen_order,
        troy_shield_scale=troy_scale,
        ktq_shield_scale=ktq_scale,
        ktq_price_override=ktq_price,
    )
    return fitted, fitted_mechs, skipped_mechs, skipped_circular, underdetermined, pen_test


def calibrate_simulator(
    dataset_path: Path,
    knowledge: KnowledgeAdapter,
    *,
    out_report_path: Path | None = None,
    allow_synthetic_fixture: bool = False,
    root: Path | None = None,
) -> dict[str, Any]:
    """Fit bounded parameters on D-01..D-12, evaluate D-13..D-18 via Simulator, and enforce strict acceptance gates."""
    validation = validate_dataset_d(dataset_path, knowledge)
    cal_rows = load_calibration_observations(dataset_path, knowledge)
    baseline = DEFAULT_ASSUMPTIONS

    if not cal_rows:
        return {
            "status": "calibration_pending",
            "reason": "Chưa có quan sát thực tế hợp lệ trong nhóm calibration (D-01..D-12).",
            "decision": "no_fit_pending_observations",
            "baseline_assumptions": asdict(baseline),
            "effective_assumptions": asdict(baseline),
            "validation_summary": validation,
        }

    fitted, fitted_mechs, skipped_mechs, skipped_circular, underdetermined, pen_test = _fit_subset_mechanisms(cal_rows, baseline)
    cal_before = _eval_mechanism_errors(cal_rows, baseline, knowledge)
    cal_after = _eval_mechanism_errors(cal_rows, fitted, knowledge)

    # Support partial per-mechanism calibration cleanly without full empirical promotion
    if not validation["ready_for_calibration"]:
        report = {
            "status": "partial_calibration_fitted",
            "fixture_only_not_real_calibration": allow_synthetic_fixture,
            "patch_id": knowledge.patch_id,
            "decision": "partial_fit_not_promoted",
            "reason": "Chỉ mới có một phần Dataset D calibration; hệ số vừa khớp chỉ dùng kiểm tra cục bộ, chưa cập nhật mặc định.",
            "fitted_mechanisms": fitted_mechs,
            "skipped_mechanisms": skipped_mechs,
            "skipped_circular_mechanisms": skipped_circular,
            "underdetermined_parameters": underdetermined,
            "pen_order_hypothesis_test": pen_test,
            "baseline_assumptions": asdict(baseline),
            "fitted_assumptions": asdict(fitted),
            "effective_assumptions": asdict(baseline),
            "calibration_metrics": {"before": cal_before, "after": cal_after},
            "validation_metrics": "validation_split_incomplete",
            "validation_summary": validation,
        }
        if out_report_path is not None:
            out_report_path.parent.mkdir(parents=True, exist_ok=True)
            out_report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        return report

    val_rows = load_validation_observations(dataset_path, knowledge)
    val_before = _eval_mechanism_errors(val_rows, baseline, knowledge) if val_rows else None
    val_after = _eval_mechanism_errors(val_rows, fitted, knowledge) if val_rows else None

    opt = ThaneBuildOptimizer()
    build_diffs = []
    constraint_broken = False
    for idx, g in enumerate(GOLDEN_CASES, 1):
        th = encode_team_threat(g, knowledge)
        b_items = list(opt.optimize(th, knowledge, beam_width=6, assumptions=baseline)["best"].items)
        a_items = list(opt.optimize(th, knowledge, beam_width=6, assumptions=fitted)["best"].items)
        if validate_items(a_items, knowledge):
            constraint_broken = True
        if b_items != a_items:
            build_diffs.append({"case_id": idx, "before": b_items, "after": a_items})

    # Never promote if validation split is incomplete OR zero validation mechanisms could be evaluated
    val_evaluable = (
        validation["ready_for_empirical_acceptance"]
        and val_before is not None
        and val_after is not None
        and val_before["mean_normalized_error"] is not None
        and val_after["mean_normalized_error"] is not None
        and val_after["evaluated_mechanisms_count"] > 0
    )

    if not val_evaluable:
        report = {
            "status": "validation_pending",
            "fixture_only_not_real_calibration": allow_synthetic_fixture,
            "patch_id": knowledge.patch_id,
            "decision": "validation_pending_not_promoted",
            "reason": "Đã khớp đủ D-01..D-12 nhưng thiếu hoặc không đánh giá được split validation (D-13..D-18); giữ nguyên baseline.",
            "fitted_mechanisms": fitted_mechs,
            "skipped_mechanisms": skipped_mechs,
            "skipped_circular_mechanisms": skipped_circular,
            "underdetermined_parameters": underdetermined,
            "pen_order_hypothesis_test": pen_test,
            "baseline_assumptions": asdict(baseline),
            "fitted_assumptions": asdict(fitted),
            "effective_assumptions": asdict(baseline),
            "calibration_metrics": {"before": cal_before, "after": cal_after},
            "validation_metrics": {"before": val_before, "after": val_after} if val_before else "validation_split_incomplete",
            "validation_summary": validation,
            "golden_build_diffs_count": len(build_diffs),
            "golden_build_diffs": build_diffs,
        }
        if out_report_path is not None:
            out_report_path.parent.mkdir(parents=True, exist_ok=True)
            out_report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        return report

    assert val_before is not None and val_after is not None
    v_b_err = float(val_before["mean_normalized_error"])
    v_a_err = float(val_after["mean_normalized_error"])
    rollback_reason = None
    if constraint_broken:
        rollback_reason = "Phát hiện vi phạm ràng buộc cứng sau hiệu chỉnh."
    elif v_a_err > v_b_err + 1e-9:
        rollback_reason = (
            f"Validation mean_normalized_error tăng ({v_b_err} -> {v_a_err}); tự động rollback."
        )

    if rollback_reason:
        status = "rollback"
        decision = "rollback_to_baseline"
        effective_assumptions = baseline
    else:
        status = "fixture_verification_only" if allow_synthetic_fixture else "empirically_validated"
        decision = "accepted_candidate_calibration"
        effective_assumptions = fitted

    report = {
        "status": status,
        "fixture_only_not_real_calibration": allow_synthetic_fixture,
        "patch_id": knowledge.patch_id,
        "decision": decision,
        "rollback_reason": rollback_reason,
        "fitted_mechanisms": fitted_mechs,
        "skipped_mechanisms": skipped_mechs,
        "underdetermined_parameters": underdetermined,
        "pen_order_hypothesis_test": pen_test,
        "baseline_assumptions": asdict(baseline),
        "fitted_assumptions": asdict(fitted),
        "effective_assumptions": asdict(effective_assumptions),
        "calibration_metrics": {"before": cal_before, "after": cal_after},
        "validation_metrics": {"before": val_before, "after": val_after},
        "validation_summary": validation,
        "golden_build_diffs_count": len(build_diffs),
        "golden_build_diffs": build_diffs,
    }
    if out_report_path is not None:
        out_report_path.parent.mkdir(parents=True, exist_ok=True)
        out_report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report
