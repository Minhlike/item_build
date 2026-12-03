from __future__ import annotations

from pathlib import Path

import pytest

from item_build.engine.calibration import calibrate_simulator
from item_build.engine.constraints import RuneAllocation, compute_rune_stats
from item_build.engine.dataset_d import validate_dataset_d
from item_build.engine.knowledge import KnowledgeAdapter
from item_build.engine.sensitivity import run_sensitivity_analysis
from item_build.engine.service import AdviceRequest, ThaneEngine
from item_build.engine.simulator import (
    DEFAULT_ASSUMPTIONS,
    SimAssumptions,
    _def_mitigation,
    _generate_scenario_events,
    _sum_item_stats,
    build_combat_state,
    compute_ktq_shield,
    evaluate_build,
    simulate_timeline,
)
from item_build.engine.threat import encode_team_threat

ROOT = Path(__file__).resolve().parents[1]


def test_vn_client_observations_m4_2_validates_and_partial_calibrates():
    k = KnowledgeAdapter(ROOT)
    ds_path = ROOT / "evaluations" / "dataset_d" / "vn_client_observations_m4_2.jsonl"
    assert ds_path.exists()

    val = validate_dataset_d(ds_path, k)
    assert val["observed_in_practice"] == 15
    assert val["calibration_unique_ids_done"] == 8
    assert val["hypothesis_refutations_count"] == 0
    assert val["ready_for_calibration"] is False
    assert val["non_circular_evaluable_mechanisms"] == ["armor_mitigation", "thane_base_stats"]
    assert val["measurement_provenance_counts"]["direct_observation"] >= 18
    assert val["measurement_provenance_counts"]["formula_derived"] >= 8

    rep = calibrate_simulator(ds_path, k)
    assert rep["status"] == "partial_calibration_fitted"
    assert rep["decision"] == "partial_fit_not_promoted"
    assert set(rep["fitted_mechanisms"]) >= {"thane_base_stats", "armor_mitigation"}
    assert set(rep["skipped_circular_mechanisms"]) >= {"troy_shield", "ktq_shield"}
    cal_by_mech = rep["calibration_metrics"]["after"]["by_mechanism"]
    assert cal_by_mech["troy_shield"]["status"] == "skipped_circular_formula_derived"
    assert cal_by_mech["ktq_shield"]["status"] == "skipped_circular_formula_derived"
    assert rep["fitted_assumptions"]["base_hp_lv1"] == pytest.approx(3835.0)
    assert rep["fitted_assumptions"]["base_armor_lv1"] == pytest.approx(166.0)
    assert rep["fitted_assumptions"]["ktq_price_override"] == 2040
    assert rep["fitted_assumptions"]["ktq_shield_scale"] == pytest.approx(1.0, abs=0.01)


def test_calibrated_thane_stats_and_no_rune_double_count():
    k = KnowledgeAdapter(ROOT)
    for lvl, exp_hp, exp_ar, exp_mr, hud_ar_pct, hud_mr_pct in (
        (1, 3835.0, 166.0, 80.0, 0.216, 0.117),
        (12, 8015.0, 485.0, 228.5, 0.447, 0.275),
        (15, 9155.0, 572.0, 269.0, 0.488, 0.309),
    ):
        stats, _, _, _ = _sum_item_stats([], k, hero_level=lvl, rune_stats={}, assumptions=DEFAULT_ASSUMPTIONS)
        assert stats["hp"] == pytest.approx(exp_hp, abs=1.0)
        assert stats["armor"] == pytest.approx(exp_ar, abs=1.0)
        assert stats["mr"] == pytest.approx(exp_mr, abs=1.0)
        assert _def_mitigation(stats["armor"], DEFAULT_ASSUMPTIONS.armor_k) == pytest.approx(hud_ar_pct, abs=0.002)
        assert _def_mitigation(stats["mr"], DEFAULT_ASSUMPTIONS.armor_k) == pytest.approx(hud_mr_pct, abs=0.002)

    # Balanced tank runes add cleanly on top of raw D-01 base stats without double-counting
    bal_runes = compute_rune_stats(
        RuneAllocation(
            red={"do-iii-toc-danh-mau-giap": 10},
            purple={"tim-iii-mau-hoi-mau-toc-chay": 10},
            green={"xanh-iii-giap-giap-phep-hoi-chieu": 10},
        ),
        k,
    )
    with_runes, _, _, _ = _sum_item_stats([], k, hero_level=1, rune_stats=bal_runes, assumptions=DEFAULT_ASSUMPTIONS)
    assert with_runes["hp"] == pytest.approx(3835.0 + 787.0, abs=1.0)
    assert with_runes["armor"] == pytest.approx(166.0 + 50.0, abs=1.0)
    assert with_runes["mr"] == pytest.approx(80.0 + 27.0, abs=1.0)

    # KTQ live VN shop (photo_6): 250-530 + 4% max HP (+50% solo)
    assert compute_ktq_shield(15, 10155.0, DEFAULT_ASSUMPTIONS, has_ally_nearby=False) == pytest.approx(
        (530.0 + 0.04 * 10155.0) * 1.5
    )


def test_m4_3_diagnostic_decisions_and_mechanistic_invariants():
    eng = ThaneEngine(ROOT)
    k = eng.knowledge

    # 1. Stealth ambush lineup -> Dai dia ma nhan
    r_stealth = eng.advise(AdviceRequest(enemies=["kaine", "ngo-khong", "quillen", "tulen", "alice"], fast_draft=True))
    assert r_stealth.items[0].id == "dai-dia-ma-nhan"
    assert r_stealth.constraint_violations == []

    # 2. Multi-healer lineup -> Ao choang than Ra early (slot 3 or 4)
    r_heal = eng.advise(AdviceRequest(enemies=["helen", "veres", "taara", "tulen", "violet"], fast_draft=True))
    assert "ao-choang-than-ra" in [x.id for x in r_heal.items[:4]]
    assert r_heal.constraint_violations == []

    # 3. Heavy CC mage lineup -> Dai dia Mo troi + Giay kien cuong
    r_cc = eng.advise(AdviceRequest(enemies=["aleister", "grakk", "dieu-thuyen", "gildur", "violet"], fast_draft=True))
    assert r_cc.items[0].id == "dai-dia-mo-troi"
    assert r_cc.items[1].id == "giay-kien-cuong"
    assert r_cc.constraint_violations == []

    # 4. Heavy true/%HP lineup -> Phu chu truong sinh included
    r_true = eng.advise(AdviceRequest(enemies=["florentino", "hayate", "maloch", "lauriel", "zip"], fast_draft=True))
    assert "phu-chu-truong-sinh" in [x.id for x in r_true.items]
    assert r_true.constraint_violations == []

    # 5. Pure Optimizer regret gap >= 0 against exhaustive reference on same domain
    th = encode_team_threat(["helen", "veres", "taara", "tulen", "violet"], k)
    opt = eng.optimizer.optimize(th, k)
    best = opt["best"]
    cmp = eng.optimizer.compare_optimizer_vs_exhaustive(
        th, k, support_id=best.items[0], boots_id=best.items[1]
    )
    assert cmp["regret_gap"] >= -1e-9

    # 6. Zero-CC peel_counter_engage invariant: Giay kien cuong & Mo troi give 0 fake DR when hard_cc=0
    zero_cc_th = encode_team_threat(["quillen", "hayate", "violet"], k)
    evs_kc, _ = _generate_scenario_events(
        "peel_counter_engage", zero_cc_th, {"dai-dia-mo-troi", "giay-kien-cuong"}, hero_level=12, regime="nominal"
    )
    evs_hv, _ = _generate_scenario_events(
        "peel_counter_engage", zero_cc_th, {"dai-dia-than-khien", "giay-ho-ve"}, hero_level=12, regime="nominal"
    )
    if zero_cc_th.axis_sum["hard_cc"] == 0.0:
        assert sum(e.payload.get("flat", 0.0) for e in evs_kc if e.kind == "damage") == pytest.approx(
            sum(e.payload.get("flat", 0.0) for e in evs_hv if e.kind == "damage")
        )

    # 7. Exact checkpoint cache equals uncached evaluation bit-for-bit
    cache: dict = {}
    items_test = ["dai-dia-mo-troi", "giay-kien-cuong", "khien-thanh-quang", "ao-choang-than-ra", "huan-chuong-troy", "phu-chu-truong-sinh"]
    ev_uncached = evaluate_build(items_test, th, k)
    ev_cached1 = evaluate_build(items_test, th, k, _cache=cache)
    ev_cached2 = evaluate_build(items_test, th, k, _cache=cache)
    assert ev_cached1.objectives == ev_uncached.objectives
    assert ev_cached2.objectives == ev_uncached.objectives
    assert ev_cached2.checkpoints == ev_uncached.checkpoints


def test_thane_passive_hypotheses_exposed_and_sensitivity_safe():
    # Varying unverified passive heal ratio & readiness alters combat survival cleanly
    stats = {"hp": 9155.0, "armor": 572.0, "mr": 269.0, "cdr": 0.10}
    from item_build.engine.simulator import SimEvent

    evs = [SimEvent(0.5, "damage", {"damage_kind": "true", "flat": 7000.0}), SimEvent(4.0, "damage", {"damage_kind": "true", "flat": 100.0})]
    st_heal = build_combat_state([], stats, hero_level=15, assumptions=SimAssumptions(thane_passive_heal_ratio=0.18, thane_passive_ready_at_start=True))
    st_no_heal = build_combat_state([], stats, hero_level=15, assumptions=SimAssumptions(thane_passive_heal_ratio=0.0, thane_passive_ready_at_start=True))
    st_on_cd = build_combat_state([], stats, hero_level=15, assumptions=SimAssumptions(thane_passive_heal_ratio=0.18, thane_passive_ready_at_start=False))

    res_heal = simulate_timeline(st_heal, evs, duration_s=8.0)
    res_no_heal = simulate_timeline(st_no_heal, evs, duration_s=8.0)
    res_on_cd = simulate_timeline(st_on_cd, evs, duration_s=8.0)
    assert res_heal.total_healed > res_no_heal.total_healed
    assert res_on_cd.total_healed == 0.0

    # Sensitivity analysis includes passive & pen_order hypotheses and respects save_report=False
    sens = run_sensitivity_analysis(ROOT, save_report=False)
    param_ids = {r["parameter"] for r in sens["parameters_ranked_by_decision_impact"]}
    assert {"thane_passive_heal_ratio", "thane_passive_icd_s", "thane_passive_availability", "pen_order_hypothesis"} <= param_ids
