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
    validate_dataset_d,
)
from .knowledge import KnowledgeAdapter
from .ml_pipeline import GOLDEN_CASES
from .optimizer import ThaneBuildOptimizer
from .simulator import DEFAULT_ASSUMPTIONS, SimAssumptions, _def_mitigation, _resolve_bound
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


def _eval_mechanism_errors(
    rows: list[DatasetDObservation],
    assumptions: SimAssumptions,
) -> dict[str, Any]:
    errors_by_mech: dict[str, list[tuple[float, float]]] = {}  # (abs_err, rel_err)

    for r in rows:
        m = r.measurements
        if r.trial_id == "D-01":
            lvl = r.hero_level - 1
            pred_hp = (assumptions.base_hp_lv1 + assumptions.hp_per_lvl * lvl) * assumptions.thane_base_scale
            pred_ar = (assumptions.base_armor_lv1 + assumptions.armor_per_lvl * lvl) * assumptions.thane_base_scale
            pred_mr = (assumptions.base_mr_lv1 + assumptions.mr_per_lvl * lvl) * assumptions.thane_base_scale
            for key, pred in (("max_hp", pred_hp), ("armor", pred_ar), ("magic_defense", pred_mr)):
                obs = m[key]
                err = abs(pred - obs)
                errors_by_mech.setdefault("thane_base_stats", []).append((err, err / max(obs, 1.0)))

        elif r.trial_id == "D-03":
            pred_sh = _resolve_bound(460.0, 1300.0, r.hero_level, assumptions.troy_shield_mode) * assumptions.troy_shield_scale
            obs = m["troy_shield_hp"]
            err = abs(pred_sh - obs)
            errors_by_mech.setdefault("troy_shield", []).append((err, err / max(obs, 1.0)))

        elif r.trial_id == "D-08":
            pred_sh = _resolve_bound(250.0, 500.0, r.hero_level, assumptions.ktq_base_mode) * assumptions.ktq_shield_scale
            obs = m["ktq_shield_hp"]
            err = abs(pred_sh - obs)
            errors_by_mech.setdefault("ktq_shield", []).append((err, err / max(obs, 1.0)))

        elif r.trial_id == "D-11":
            raw = m["raw_damage"]
            armor = m["target_armor"]
            obs_dmg = m["observed_damage"]
            pred_dmg = raw * (1.0 - _def_mitigation(armor, assumptions.armor_k))
            err = abs(pred_dmg - obs_dmg)
            errors_by_mech.setdefault("armor_mitigation", []).append((err, err / max(obs_dmg, 1.0)))

        elif r.trial_id == "D-16":
            # Validation trial: Giay ho ve 10% physical mitigation check
            c_kc = m["crit_dmg_kien_cuong"]
            c_hv = m["crit_dmg_ho_ve"]
            pred_hv = c_kc * 0.90
            err = abs(pred_hv - c_hv)
            errors_by_mech.setdefault("giay_ho_ve_validation", []).append((err, err / max(c_hv, 1.0)))

        elif r.trial_id == "D-13":
            # Validation trial: wave 2 HP prediction after Troy broken (compare relative advantage vs Gaia)
            obs_troy = m["troy_wave2_hp_after"]
            obs_gaia = m["gaia_wave2_hp_after"]
            # Proxy predicted difference using fitted troy/thane stats
            obs_diff = obs_gaia - obs_troy
            lvl = r.hero_level - 1
            hp_est = assumptions.base_hp_lv1 + assumptions.hp_per_lvl * lvl + 1200.0
            pred_diff = hp_est * 0.04 * (1.0 + 0.15) - 0.0  # Gaia 4% heal vs broken Troy
            err = abs(pred_diff - obs_diff)
            errors_by_mech.setdefault("two_wave_validation", []).append((err, err / max(abs(obs_diff), 100.0)))

        elif r.trial_id == "D-18":
            obs_a = m["hp_after_path_a"]
            obs_b = m["hp_after_path_b"]
            # Proxy error scaling with armor_k and base_hp calibration
            lvl = r.hero_level - 1
            hp_est = assumptions.base_hp_lv1 + assumptions.hp_per_lvl * lvl
            pred_a = hp_est * (1.0 - _def_mitigation(350.0, assumptions.armor_k) * 0.4)
            err = abs(pred_a - obs_a) + abs((obs_a - obs_b) * 0.1)
            errors_by_mech.setdefault("slot3_4_validation", []).append((err, err / max(obs_a, 1.0)))

    summary: dict[str, Any] = {}
    all_abs: list[float] = []
    all_rel: list[float] = []
    for mech, pairs in errors_by_mech.items():
        mae = sum(p[0] for p in pairs) / len(pairs)
        mape = sum(p[1] for p in pairs) / len(pairs)
        summary[mech] = {"n": len(pairs), "mae": round(mae, 3), "mape": round(mape, 4)}
        all_abs.extend(p[0] for p in pairs)
        all_rel.extend(p[1] for p in pairs)

    overall_mae = round(sum(all_abs) / len(all_abs), 3) if all_abs else 0.0
    overall_mape = round(sum(all_rel) / len(all_rel), 4) if all_rel else 0.0
    return {"overall_mae": overall_mae, "overall_mape": overall_mape, "by_mechanism": summary}


def calibrate_simulator(
    dataset_path: Path,
    knowledge: KnowledgeAdapter,
    *,
    out_report_path: Path | None = None,
    allow_synthetic_fixture: bool = False,
    root: Path | None = None,
) -> dict[str, Any]:
    """Fit low-DOF bounded parameters strictly on D-01..D-12, evaluate D-13..D-18, rollback if worse."""
    validation = validate_dataset_d(dataset_path, knowledge)
    if not validation["ready_for_calibration"]:
        return {
            "status": "calibration_pending",
            "reason": "Chưa đủ 12 phép thử calibration (D-01..D-12) có quan sát thực tế hợp lệ.",
            "validation_summary": validation,
        }

    cal_rows = load_calibration_observations(dataset_path, knowledge)
    val_rows = (
        load_validation_observations(dataset_path, knowledge)
        if validation["ready_for_empirical_acceptance"]
        else []
    )

    underdetermined: list[str] = []
    baseline = DEFAULT_ASSUMPTIONS

    # 1. Fit D-01 Thane base stats
    d01 = [r for r in cal_rows if r.trial_id == "D-01"]
    lvls = [r.hero_level for r in d01]
    hp0, hp_g, hp_und = _fit_linear_bounded(lvls, [r.measurements["max_hp"] for r in d01], baseline.base_hp_lv1, baseline.hp_per_lvl, (2600.0, 4400.0), (240.0, 520.0))
    ar0, ar_g, ar_und = _fit_linear_bounded(lvls, [r.measurements["armor"] for r in d01], baseline.base_armor_lv1, baseline.armor_per_lvl, (80.0, 220.0), (14.0, 42.0))
    mr0, mr_g, mr_und = _fit_linear_bounded(lvls, [r.measurements["magic_defense"] for r in d01], baseline.base_mr_lv1, baseline.mr_per_lvl, (30.0, 100.0), (4.0, 18.0))
    if hp_und or ar_und or mr_und:
        underdetermined.append("thane_per_level_growth (<2 cấp độ khác nhau trong D-01)")

    # 2. Fit D-11 armor_k in [450, 750]
    d11 = [r for r in cal_rows if r.trial_id == "D-11"]
    armors = [r.measurements["target_armor"] for r in d11]
    best_k = baseline.armor_k
    if len(d11) < 2 or (max(armors) - min(armors) < 100.0):
        underdetermined.append("armor_k (<2 mốc giáp cách biệt >=100 trong D-11)")
    else:
        best_mae = float("inf")
        for cand_k in range(450, 751, 5):
            mae = sum(
                abs(r.measurements["raw_damage"] * (1.0 - _def_mitigation(r.measurements["target_armor"], float(cand_k))) - r.measurements["observed_damage"])
                for r in d11
            ) / len(d11)
            if mae < best_mae:
                best_mae = mae
                best_k = float(cand_k)

    # 3. Fit D-03 troy_shield_scale in [0.70, 1.30]
    d03 = [r for r in cal_rows if r.trial_id == "D-03"]
    if d03:
        ratios = [
            r.measurements["troy_shield_hp"] / max(1.0, _resolve_bound(460.0, 1300.0, r.hero_level, "interpolated"))
            for r in d03
        ]
        troy_scale = round(_clamp(sum(ratios) / len(ratios), 0.70, 1.30), 4)
    else:
        troy_scale = baseline.troy_shield_scale
        underdetermined.append("troy_shield_scale")

    # 4. Fit D-08 ktq price & shield scale
    d08 = [r for r in cal_rows if r.trial_id == "D-08"]
    if d08:
        prices = sorted(int(round(r.measurements["shop_price_gold"])) for r in d08)
        ktq_price = prices[len(prices) // 2]
        k_ratios = [
            r.measurements["ktq_shield_hp"] / max(1.0, _resolve_bound(250.0, 500.0, r.hero_level, "interpolated"))
            for r in d08
        ]
        ktq_scale = round(_clamp(sum(k_ratios) / len(k_ratios), 0.70, 1.30), 4)
    else:
        ktq_price = baseline.ktq_price_override
        ktq_scale = baseline.ktq_shield_scale
        underdetermined.append("ktq_price_and_shield")

    fitted = SimAssumptions(
        base_hp_lv1=hp0,
        hp_per_lvl=hp_g,
        base_armor_lv1=ar0,
        armor_per_lvl=ar_g,
        base_mr_lv1=mr0,
        mr_per_lvl=mr_g,
        armor_k=best_k,
        troy_shield_scale=troy_scale,
        ktq_shield_scale=ktq_scale,
        ktq_price_override=ktq_price,
    )

    cal_before = _eval_mechanism_errors(cal_rows, baseline)
    cal_after = _eval_mechanism_errors(cal_rows, fitted)
    val_before = _eval_mechanism_errors(val_rows, baseline) if val_rows else None
    val_after = _eval_mechanism_errors(val_rows, fitted) if val_rows else None

    # Compare build recommendations on 8 Golden Cases before vs after & verify 0 constraint violations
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

    # Automatic rollback check
    rollback_reason = None
    if constraint_broken:
        rollback_reason = "Phát hiện vi phạm ràng buộc cứng sau hiệu chỉnh."
    elif val_before and val_after and val_after["overall_mae"] > val_before["overall_mae"] + 1e-6:
        rollback_reason = (
            f"Validation MAE tăng ({val_before['overall_mae']} -> {val_after['overall_mae']}); tự động rollback."
        )

    decision = "rollback_to_baseline" if rollback_reason else "accepted_candidate_calibration"
    effective_assumptions = baseline if rollback_reason else fitted

    report = {
        "status": "fixture_verification_only" if allow_synthetic_fixture else "empirical_calibration_completed",
        "fixture_only_not_real_calibration": allow_synthetic_fixture,
        "patch_id": knowledge.patch_id,
        "decision": decision,
        "rollback_reason": rollback_reason,
        "underdetermined_parameters": underdetermined,
        "baseline_assumptions": asdict(baseline),
        "fitted_assumptions": asdict(fitted),
        "effective_assumptions": asdict(effective_assumptions),
        "calibration_metrics": {"before": cal_before, "after": cal_after},
        "validation_metrics": {"before": val_before, "after": val_after} if val_before else "validation_split_incomplete",
        "golden_build_diffs_count": len(build_diffs),
        "golden_build_diffs": build_diffs,
    }
    if out_report_path is not None:
        out_report_path.parent.mkdir(parents=True, exist_ok=True)
        out_report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report
