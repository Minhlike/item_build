from __future__ import annotations

from pathlib import Path

import pytest

from item_build.engine.calibration import calibrate_simulator
from item_build.engine.dataset_d import validate_dataset_d
from item_build.engine.knowledge import KnowledgeAdapter
from item_build.engine.service import AdviceRequest, ThaneEngine
from item_build.engine.simulator import (
    DEFAULT_ASSUMPTIONS,
    _def_mitigation,
    _sum_item_stats,
    compute_ktq_shield,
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

    rep = calibrate_simulator(ds_path, k)
    assert rep["status"] == "partial_calibration_fitted"
    assert rep["decision"] == "partial_fit_not_promoted"
    assert set(rep["fitted_mechanisms"]) >= {"thane_base_stats", "armor_mitigation", "troy_shield", "ktq_shield"}
    assert rep["fitted_assumptions"]["base_hp_lv1"] == pytest.approx(3835.0)
    assert rep["fitted_assumptions"]["base_armor_lv1"] == pytest.approx(166.0)
    assert rep["fitted_assumptions"]["ktq_price_override"] == 2040
    assert rep["fitted_assumptions"]["ktq_shield_scale"] == pytest.approx(1.0, abs=0.01)


def test_calibrated_thane_stats_and_hud_mitigation_match_vn_screenshots():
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

    # KTQ live VN shop (photo_6): 250-530 + 4% max HP (+50% solo)
    assert compute_ktq_shield(15, 10155.0, DEFAULT_ASSUMPTIONS, has_ally_nearby=False) == pytest.approx(
        (530.0 + 0.04 * 10155.0) * 1.5
    )


def test_m4_2_diagnostic_decisions_and_exhaustive_regret_integrity():
    eng = ThaneEngine(ROOT)

    # 1. Stealth ambush lineup -> Dai dia ma nhan
    r_stealth = eng.advise(AdviceRequest(enemies=["kaine", "ngo-khong", "quillen", "tulen", "alice"], fast_draft=True))
    assert r_stealth.items[0].id == "dai-dia-ma-nhan"
    assert r_stealth.constraint_violations == []

    # 2. Multi-healer lineup -> Ao choang than Ra early in slot 3
    r_heal = eng.advise(AdviceRequest(enemies=["helen", "veres", "taara", "tulen", "violet"], fast_draft=True))
    assert r_heal.items[2].id == "ao-choang-than-ra"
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
    th = encode_team_threat(["helen", "veres", "taara", "tulen", "violet"], eng.knowledge)
    opt = eng.optimizer.optimize(th, eng.knowledge)
    best = opt["best"]
    cmp = eng.optimizer.compare_optimizer_vs_exhaustive(
        th, eng.knowledge, support_id=best.items[0], boots_id=best.items[1]
    )
    assert cmp["regret_gap"] >= -1e-9
