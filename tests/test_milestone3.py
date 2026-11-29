from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

from item_build.engine.blind_eval import (
    export_optimizer_predictions,
    prepare_blind_packet,
    score_blind_results,
)
from item_build.engine.calibration import calibrate_simulator
from item_build.engine.dataset_d import (
    DATASET_D_SPEC,
    import_dataset_d_csv,
    validate_dataset_d,
)
from item_build.engine.knowledge import KnowledgeAdapter
from item_build.engine.simulator import (
    DEFAULT_ASSUMPTIONS,
    ShieldStateConfig,
    SimAssumptions,
    SimEvent,
    _effective_defense,
    _sum_item_stats,
    build_combat_state,
    simulate_timeline,
)

ROOT = Path(__file__).resolve().parents[1]

DEFAULT_ITEMS_BY_TRIAL: dict[str, list[str]] = {
    "D-03": ["huan-chuong-troy"],
    "D-04": ["giap-gaia"],
    "D-05": ["giay-ho-ve"],
    "D-07": ["phu-chu-truong-sinh"],
    "D-08": ["khien-thanh-quang"],
    "D-12": ["khien-huyen-thoai", "ao-choang-bang-gia", "giay-thuat-si"],
}


def _make_obs(
    trial_id: str,
    *,
    condition_id: str = "default",
    repeat_index: int = 1,
    split: str | None = None,
    status: str = "observed_in_practice",
    patch_id: str = "vn-2026-11-26",
    hero_level: int = 12,
    items: list[str] | None = None,
    max_hp: float | None = 8000.0,
    hp_before: float = 8000.0,
    hp_after: float = 7000.0,
    measurements: dict[str, float] | None = None,
    evidence_ref: str = "screenshots/test.png",
    observed_result: str = "Ghi nhận từ ảnh chụp",
    confounders: str = "none",
) -> dict:
    spec = DATASET_D_SPEC[trial_id]
    if measurements is None:
        defaults = {
            "max_hp": 7715.0,
            "armor": 414.5,
            "magic_defense": 143.5,
            "trigger_hp_ratio": 0.30,
            "heal_total_hp": 1800.0,
            "passive_icd_s": 75.0,
            "troy_shield_hp": 1120.0,
            "ooc_refresh_s": 15.0,
            "gaia_heal_hp": 320.0,
            "gaia_icd_s": 10.0,
            "baseline_hit_dmg": 500.0,
            "reduced_hit_dmg": 450.0,
            "heal_without_ra": 1000.0,
            "heal_with_ra": 600.0,
            "in_combat_tick_hp": 80.0,
            "ooc_tick_hp": 320.0,
            "shop_price_gold": 2040.0,
            "ktq_shield_hp": 844.0,
            "than_khien_shield_hp": 1500.0,
            "reveal_duration_s": 4.0,
            "raw_damage": 1000.0,
            "observed_damage": 600.0,
            "target_armor": 400.0,
            "displayed_cdr_ratio": 0.40,
            "troy_wave2_hp_after": 4200.0,
            "gaia_wave2_hp_after": 4800.0,
            "hp_loss_phu_chu": 2200.0,
            "hp_loss_ktt": 2400.0,
            "shield_without_ra": 1000.0,
            "shield_with_ra": 1000.0,
            "crit_dmg_kien_cuong": 1000.0,
            "crit_dmg_ho_ve": 900.0,
            "combined_heal_observed": 500.0,
            "hp_after_path_a": 4800.0,
            "hp_after_path_b": 4600.0,
        }
        measurements = {k: defaults[k] for k in spec.required_measurements}
    return {
        "trial_id": trial_id,
        "condition_id": condition_id,
        "repeat_index": repeat_index,
        "split": split or spec.split,
        "calibration_status": status,
        "patch_id": patch_id,
        "hero": "thane",
        "hero_level": hero_level,
        "items": list(DEFAULT_ITEMS_BY_TRIAL.get(trial_id, [])) if items is None else items,
        "runes": "khong-ngoc",
        "enchantments": "khong-phu-hieu",
        "max_hp": max_hp,
        "hp_before": hp_before,
        "hp_after": hp_after,
        "damage_type": "physical",
        "damage_source": "turret",
        "passive_state": "inactive",
        "shield_state": "none",
        "trigger_time_s": 1.0,
        "trigger_condition": "Kiểm thử",
        "measurements": measurements,
        "observed_result": observed_result,
        "evidence_ref": evidence_ref,
        "confounders": confounders,
    }


def _full_multi_condition_rows() -> list[dict]:
    rows = []
    for i in range(1, 19):
        tid = f"D-{i:02d}"
        if tid in {"D-01", "D-03"}:
            rows.append(_make_obs(tid, condition_id="lv1", hero_level=1))
            rows.append(_make_obs(tid, condition_id="lv15", hero_level=15))
        elif tid in {"D-04", "D-08", "D-11"}:
            rows.append(_make_obs(tid, condition_id="cond_a", hero_level=12))
            rows.append(_make_obs(tid, condition_id="cond_b", hero_level=12))
        else:
            rows.append(_make_obs(tid, hero_level=12))
    return rows


def _write_jsonl(path: Path, rows: list[dict]) -> Path:
    path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
    return path


def test_dataset_d_validator_closes_old_loopholes(tmp_path: Path):
    k = KnowledgeAdapter(ROOT)

    # 1. Wrong split for D-01 (must be calibration, not validation)
    p = _write_jsonl(tmp_path / "wrong_split.jsonl", [_make_obs("D-01", split="validation")])
    with pytest.raises(ValueError, match="split"):
        validate_dataset_d(p, k)

    # 2. Wrong patch_id
    p = _write_jsonl(tmp_path / "wrong_patch.jsonl", [_make_obs("D-01", patch_id="vn-2025-01-01")])
    with pytest.raises(ValueError, match="patch_id"):
        validate_dataset_d(p, k)

    # 3. Placeholder evidence_ref when observed_in_practice
    p = _write_jsonl(tmp_path / "no_ev.jsonl", [_make_obs("D-01", evidence_ref="PENDING_SCREENSHOT")])
    with pytest.raises(ValueError, match="evidence_ref"):
        validate_dataset_d(p, k)

    # 4. Physical bounds: hp_after > max_hp
    p = _write_jsonl(tmp_path / "bad_hp.jsonl", [_make_obs("D-03", max_hp=8000, hp_before=7000, hp_after=8500)])
    with pytest.raises(ValueError, match="vượt quá max_hp"):
        validate_dataset_d(p, k)

    # 5. Anti-confirmation-bias: D-06 heal_with_ra > heal_without_ra MUST be retained & flagged, NOT rejected!
    p = _write_jsonl(
        tmp_path / "refute_ra.jsonl",
        [_make_obs("D-06", measurements={"heal_without_ra": 500.0, "heal_with_ra": 700.0})],
    )
    res_refute = validate_dataset_d(p, k)
    assert res_refute["observed_in_practice"] == 1
    assert res_refute["hypothesis_refutations_count"] == 1
    assert res_refute["hypothesis_refutations"][0]["trial_id"] == "D-06"

    # 6. Missing required typed measurement key
    p = _write_jsonl(tmp_path / "missing_m.jsonl", [_make_obs("D-01", measurements={"max_hp": 5000.0})])
    with pytest.raises(ValueError, match="measurements"):
        validate_dataset_d(p, k)

    # 7. Having only 6 calibration trials (even with 12 repeated rows!) is NOT ready_for_calibration
    partial_rows = [
        _make_obs("D-01", condition_id="lv1", repeat_index=1, hero_level=1),
        _make_obs("D-01", condition_id="lv1", repeat_index=2, hero_level=1),
        _make_obs("D-01", condition_id="lv15", repeat_index=1, hero_level=15),
        _make_obs("D-02"),
        _make_obs("D-03", condition_id="lv1", hero_level=1),
        _make_obs("D-03", condition_id="lv15", hero_level=15),
        _make_obs("D-04", condition_id="hi", hero_level=12),
        _make_obs("D-04", condition_id="lo", hero_level=12),
        _make_obs("D-05"),
        _make_obs("D-06"),
        _make_obs("D-13"),
        _make_obs("D-14"),
        _make_obs("D-15"),
        _make_obs("D-16"),
    ]
    p = _write_jsonl(tmp_path / "partial.jsonl", partial_rows)
    res = validate_dataset_d(p, k)
    assert res["ready_for_calibration"] is False
    assert "D-07" in res["missing_calibration_ids"]

    # 8. Complete multi-condition 12 calibration + 6 validation -> both ready flags True
    p = _write_jsonl(tmp_path / "full.jsonl", _full_multi_condition_rows())
    res_full = validate_dataset_d(p, k)
    assert res_full["ready_for_calibration"] is True
    assert res_full["ready_for_empirical_acceptance"] is True


def test_csv_importer_roundtrip(tmp_path: Path):
    k = KnowledgeAdapter(ROOT)
    out_jsonl = tmp_path / "imported.jsonl"
    summary = import_dataset_d_csv(
        ROOT / "evaluations" / "dataset_d" / "observations_form.csv",
        out_jsonl,
        k,
    )
    assert summary["total_rows"] == 4
    assert summary["calibration_pending"] == 4
    assert summary["ready_for_calibration"] is False


def test_aov_penetration_order_flat_then_pct():
    # Base 1000 armor, 0% armor_red, 100 flat pierce, 40% pct pierce:
    # AoV order: (1000 - 100) * (1 - 0.4) = 540
    # Legacy pct-first order: 1000 * (1 - 0.4) - 100 = 500
    eff_aov = _effective_defense(1000.0, 0.0, 0.40, 100.0, "aov_flat_then_pct")
    eff_legacy = _effective_defense(1000.0, 0.0, 0.40, 100.0, "pct_then_flat")
    assert eff_aov == pytest.approx(540.0)
    assert eff_legacy == pytest.approx(500.0)
    assert eff_aov > eff_legacy


def test_calibration_pipeline_synthetic_fixture_and_rollback(tmp_path: Path):
    k = KnowledgeAdapter(ROOT)

    # True synthetic model: armor_k=500, shifted Thane base stats: hp(lvl) = 3600 + 400*(lvl-1)
    true_assumptions = SimAssumptions(
        base_hp_lv1=3600.0,
        hp_per_lvl=400.0,
        base_armor_lv1=130.0,
        armor_per_lvl=25.0,
        base_mr_lv1=55.0,
        mr_per_lvl=9.0,
        armor_k=500.0,
        troy_shield_scale=1.0,
        ktq_shield_scale=1.0,
    )
    rows = _full_multi_condition_rows()
    rows = [r for r in rows if r["trial_id"] not in {"D-01", "D-03", "D-08", "D-11", "D-13", "D-16", "D-18"}]
    rows.append(_make_obs("D-01", condition_id="lv1", hero_level=1, measurements={"max_hp": 3600.0, "armor": 130.0, "magic_defense": 55.0}))
    rows.append(_make_obs("D-01", condition_id="lv15", hero_level=15, measurements={"max_hp": 9200.0, "armor": 480.0, "magic_defense": 181.0}))
    rows.append(_make_obs("D-03", condition_id="lv1", hero_level=1, measurements={"troy_shield_hp": 460.0, "ooc_refresh_s": 15.0}))
    rows.append(_make_obs("D-03", condition_id="lv15", hero_level=15, measurements={"troy_shield_hp": 1300.0, "ooc_refresh_s": 15.0}))
    rows.append(_make_obs("D-08", condition_id="ally", hero_level=12, max_hp=9000.0, measurements={"shop_price_gold": 2040.0, "ktq_shield_hp": 446.43 + 360.0}))
    rows.append(_make_obs("D-08", condition_id="solo", hero_level=12, max_hp=9000.0, measurements={"shop_price_gold": 2040.0, "ktq_shield_hp": (446.43 + 360.0) * 1.5}))
    rows.append(_make_obs("D-11", condition_id="low_ar", measurements={"raw_damage": 1000.0, "target_armor": 100.0, "observed_damage": 1000.0 * (500.0 / 600.0)}))
    rows.append(_make_obs("D-11", condition_id="hi_ar", measurements={"raw_damage": 1000.0, "target_armor": 500.0, "observed_damage": 1000.0 * (500.0 / 1000.0)}))

    # Simulator-generated D-13 two-wave validation
    w1, w2 = 1800.0, 2200.0
    st_t, _, _, _ = _sum_item_stats(["huan-chuong-troy"], k, hero_level=12, rune_stats={}, assumptions=true_assumptions)
    st_g, _, _, _ = _sum_item_stats(["giap-gaia"], k, hero_level=12, rune_stats={}, assumptions=true_assumptions)
    sim_t = simulate_timeline(
        build_combat_state(["huan-chuong-troy"], st_t, hero_level=12, shield_cfg=ShieldStateConfig(troy_state="full"), assumptions=true_assumptions),
        [SimEvent(1.0, "damage", {"damage_kind": "magic", "flat": w1}), SimEvent(5.5, "troy_state_set", {"state": "broken"}), SimEvent(6.0, "damage", {"damage_kind": "magic", "flat": w2})],
        duration_s=8.5,
    )
    sim_g = simulate_timeline(
        build_combat_state(["giap-gaia"], st_g, hero_level=12, shield_cfg=ShieldStateConfig(gaia_state="ready"), assumptions=true_assumptions),
        [SimEvent(1.0, "damage", {"damage_kind": "magic", "flat": w1}), SimEvent(6.0, "damage", {"damage_kind": "magic", "flat": w2})],
        duration_s=8.5,
    )
    rows.append(_make_obs("D-13", hero_level=12, measurements={"wave1_magic_dmg": w1, "wave2_magic_dmg": w2, "troy_wave2_hp_after": sim_t.hp, "gaia_wave2_hp_after": sim_g.hp}))
    rows.append(_make_obs("D-16", condition_id="same_armor", measurements={"same_armor": 1.0, "crit_dmg_kien_cuong": 1000.0, "crit_dmg_ho_ve": 900.0}))

    # Simulator-generated D-18 two-path validation
    path_a = ["dai-dia-mo-troi", "giay-kien-cuong", "khien-that-truyen", "giap-gaia"]
    path_b = ["dai-dia-mo-troi", "giay-kien-cuong", "ao-choang-than-ra", "khien-thanh-quang"]
    evs18 = [SimEvent(0.5, "damage", {"damage_kind": "physical", "flat": 4000.0}), SimEvent(0.7, "damage", {"damage_kind": "magic", "flat": 1500.0})]
    st_a, _, _, _ = _sum_item_stats(path_a, k, hero_level=11, rune_stats={}, assumptions=true_assumptions)
    st_b, _, _, _ = _sum_item_stats(path_b, k, hero_level=11, rune_stats={}, assumptions=true_assumptions)
    sim_a = simulate_timeline(build_combat_state(path_a, st_a, hero_level=11, assumptions=true_assumptions), evs18, duration_s=6.0)
    sim_b = simulate_timeline(build_combat_state(path_b, st_b, hero_level=11, assumptions=true_assumptions), evs18, duration_s=6.0)
    rows.append(_make_obs("D-18", hero_level=11, items=path_a, measurements={"incoming_phys_dmg": 4000.0, "incoming_magic_dmg": 1500.0, "hp_after_path_a": sim_a.hp, "hp_after_path_b": sim_b.hp}))

    cal_path = _write_jsonl(tmp_path / "fixture_good.jsonl", rows)
    rep = calibrate_simulator(cal_path, k, allow_synthetic_fixture=True)
    assert rep["fixture_only_not_real_calibration"] is True
    assert rep["decision"] == "accepted_candidate_calibration"
    assert rep["validation_metrics"]["after"]["mean_normalized_error"] <= rep["validation_metrics"]["before"]["mean_normalized_error"]
    assert rep["fitted_assumptions"]["armor_k"] == pytest.approx(500.0, abs=5.0)
    assert rep["fitted_assumptions"]["base_hp_lv1"] == pytest.approx(3600.0)
    assert rep["calibration_metrics"]["after"]["mean_normalized_error"] < rep["calibration_metrics"]["before"]["mean_normalized_error"]

    # When D-01 only has 1 level, dataset validator marks D-01 incomplete -> partial_calibration_fitted (not promoted!)
    rows_und = [r for r in rows if not (r["trial_id"] == "D-01" and r["condition_id"] == "lv1")]
    und_path = _write_jsonl(tmp_path / "fixture_und.jsonl", rows_und)
    rep_und = calibrate_simulator(und_path, k, allow_synthetic_fixture=True)
    assert rep_und["status"] == "partial_calibration_fitted"
    assert any("thane_per_level_growth" in u for u in rep_und["underdetermined_parameters"])
    assert rep_und["effective_assumptions"] == rep_und["baseline_assumptions"]

    # Test automatic rollback when validation normalized error worsens
    rows_rb = [r for r in rows if r["trial_id"] not in {"D-13", "D-18"}]
    # Make D-13 & D-18 match baseline DEFAULT_ASSUMPTIONS instead of true_assumptions so fitted worsens val error
    st_tb, _, _, _ = _sum_item_stats(["huan-chuong-troy"], k, hero_level=12, rune_stats={}, assumptions=DEFAULT_ASSUMPTIONS)
    st_gb, _, _, _ = _sum_item_stats(["giap-gaia"], k, hero_level=12, rune_stats={}, assumptions=DEFAULT_ASSUMPTIONS)
    sim_tb = simulate_timeline(
        build_combat_state(["huan-chuong-troy"], st_tb, hero_level=12, shield_cfg=ShieldStateConfig(troy_state="full"), assumptions=DEFAULT_ASSUMPTIONS),
        [SimEvent(1.0, "damage", {"damage_kind": "magic", "flat": w1}), SimEvent(5.5, "troy_state_set", {"state": "broken"}), SimEvent(6.0, "damage", {"damage_kind": "magic", "flat": w2})],
        duration_s=8.5,
    )
    sim_gb = simulate_timeline(
        build_combat_state(["giap-gaia"], st_gb, hero_level=12, shield_cfg=ShieldStateConfig(gaia_state="ready"), assumptions=DEFAULT_ASSUMPTIONS),
        [SimEvent(1.0, "damage", {"damage_kind": "magic", "flat": w1}), SimEvent(6.0, "damage", {"damage_kind": "magic", "flat": w2})],
        duration_s=8.5,
    )
    rows_rb.append(_make_obs("D-13", hero_level=12, measurements={"wave1_magic_dmg": w1, "wave2_magic_dmg": w2, "troy_wave2_hp_after": sim_tb.hp, "gaia_wave2_hp_after": sim_gb.hp}))
    st_ab, _, _, _ = _sum_item_stats(path_a, k, hero_level=11, rune_stats={}, assumptions=DEFAULT_ASSUMPTIONS)
    st_bb, _, _, _ = _sum_item_stats(path_b, k, hero_level=11, rune_stats={}, assumptions=DEFAULT_ASSUMPTIONS)
    sim_ab = simulate_timeline(build_combat_state(path_a, st_ab, hero_level=11, assumptions=DEFAULT_ASSUMPTIONS), evs18, duration_s=6.0)
    sim_bb = simulate_timeline(build_combat_state(path_b, st_bb, hero_level=11, assumptions=DEFAULT_ASSUMPTIONS), evs18, duration_s=6.0)
    rows_rb.append(_make_obs("D-18", hero_level=11, items=path_a, measurements={"incoming_phys_dmg": 4000.0, "incoming_magic_dmg": 1500.0, "hp_after_path_a": sim_ab.hp, "hp_after_path_b": sim_bb.hp}))

    rb_path = _write_jsonl(tmp_path / "fixture_rb.jsonl", rows_rb)
    rep_rb = calibrate_simulator(rb_path, k, allow_synthetic_fixture=True)
    assert rep_rb["validation_metrics"]["after"]["mean_normalized_error"] > rep_rb["validation_metrics"]["before"]["mean_normalized_error"]
    assert rep_rb["status"] == "rollback"
    assert rep_rb["decision"] == "rollback_to_baseline"
    assert rep_rb["effective_assumptions"] == rep_rb["baseline_assumptions"]


def test_blind_chatgpt_evaluation_pipeline(tmp_path: Path):
    holdout_path = ROOT / "evaluations" / "holdout_template.json"
    opt_out = tmp_path / "opt_preds.json"
    export_optimizer_predictions(holdout_path, opt_out, ROOT)
    opt_data = json.loads(opt_out.read_text(encoding="utf-8"))
    assert len(opt_data["cases"]) == 1

    # Mock a ChatGPT prediction file (with a forbidden Giap thong kho item to test FAIL->0 gate)
    gpt_out = tmp_path / "gpt_preds.json"
    gpt_payload = {
        "system": "chatgpt",
        "holdout_id": opt_data["holdout_id"],
        "patch_id": opt_data["patch_id"],
        "knowledge_sha": opt_data["knowledge_sha"],
        "cases": [
            {
                "case_id": opt_data["cases"][0]["case_id"],
                "category": opt_data["cases"][0]["category"],
                "enemies": opt_data["cases"][0]["enemies"],
                "items": [
                    "dai-dia-mo-troi",
                    "giay-kien-cuong",
                    "giap-thong-kho",  # forbidden constraint violation!
                    "giap-gaia",
                    "khien-that-truyen",
                    "phu-chu-truong-sinh",
                ],
                "enchantments": "Rừng nguyên sinh",
                "runes": "10 Đỏ/Tím/Xanh",
                "spell": "Tốc biến",
                "tactic": "Mid đầu trận, giữ bảo kê chủ lực.",
            }
        ],
    }
    gpt_out.write_text(json.dumps(gpt_payload, ensure_ascii=False), encoding="utf-8")

    packet_dir = tmp_path / "packet"
    key_path = tmp_path / "key.json"
    prep = prepare_blind_packet(opt_out, gpt_out, packet_dir, key_out_path=key_path, root=ROOT, seed=42)
    assert prep["cases"] == 1
    packet_md = Path(prep["packet_path"]).read_text(encoding="utf-8")
    # Ensure no system identity leaks into blind packet
    assert "pure_optimizer" not in packet_md.lower()
    assert "chatgpt" not in packet_md.lower()

    # Fill scores CSV respecting PASS/FAIL gate
    key_map = json.loads(key_path.read_text(encoding="utf-8"))["mapping"]["H-01"]
    scored_csv = tmp_path / "scored.csv"
    with Path(prep["scores_template_csv"]).open("r", encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    for r in rows:
        sys_name = key_map[r["option"]]
        if sys_name == "pure_optimizer":
            assert r["legality_gate"] == "PASS"
            for k_crit in ("slot3_4_gold_path", "mechanism_accuracy", "support_boots_choice", "tactical_quality", "uncertainty_honesty"):
                r[k_crit] = "2"
        else:
            assert r["legality_gate"] == "FAIL"
            # Even if a grader mistakenly wrote non-zero scores on a FAIL row, scorer forces 0!
            for k_crit in ("slot3_4_gold_path", "mechanism_accuracy", "support_boots_choice", "tactical_quality", "uncertainty_honesty"):
                r[k_crit] = "2"

    with scored_csv.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)

    scored = score_blind_results(scored_csv, key_path, seed=42)
    assert scored["pure_optimizer_win_tie_loss"] == {"wins": 1, "ties": 0, "losses": 0}
    assert scored["mean_score_pure_optimizer"] == 10.0
    assert scored["mean_score_chatgpt"] == 0.0
    assert scored["constraint_fail_rate"] == {"pure_optimizer": 0.0, "chatgpt": 1.0}
