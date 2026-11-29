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
from item_build.engine.dataset_d import DATASET_D_SPEC, validate_dataset_d
from item_build.engine.knowledge import KnowledgeAdapter
from item_build.engine.simulator import SimAssumptions, compute_ktq_shield

ROOT = Path(__file__).resolve().parents[1]

_DEFAULT_ITEMS_BY_TRIAL: dict[str, list[str]] = {
    "D-03": ["huan-chuong-troy"],
    "D-04": ["giap-gaia"],
    "D-05": ["giay-ho-ve"],
    "D-07": ["phu-chu-truong-sinh"],
    "D-08": ["khien-thanh-quang"],
    "D-12": ["khien-huyen-thoai", "ao-choang-bang-gia", "giay-thuat-si"],
}


def _obs(
    trial_id: str,
    *,
    condition_id: str = "default",
    repeat_index: int = 1,
    hero_level: int = 12,
    items: list[str] | None = None,
    max_hp: float | None = 8000.0,
    measurements: dict[str, float] | None = None,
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
        "split": spec.split,
        "calibration_status": "observed_in_practice",
        "patch_id": "vn-2026-11-26",
        "hero": "thane",
        "hero_level": hero_level,
        "items": list(_DEFAULT_ITEMS_BY_TRIAL.get(trial_id, [])) if items is None else items,
        "runes": "khong-ngoc",
        "enchantments": "khong-phu-hieu",
        "max_hp": max_hp,
        "hp_before": 8000.0 if max_hp is None else min(8000.0, max_hp),
        "hp_after": 7000.0 if max_hp is None else min(7000.0, max_hp),
        "damage_type": "physical",
        "damage_source": "turret",
        "passive_state": "inactive",
        "shield_state": "none",
        "trigger_time_s": 1.0,
        "trigger_condition": "Kiểm thử",
        "measurements": measurements,
        "observed_result": "Ghi nhận từ ảnh chụp",
        "evidence_ref": "screenshots/test.png",
        "confounders": confounders,
    }


def _full_rows() -> list[dict]:
    rows = []
    for i in range(1, 19):
        tid = f"D-{i:02d}"
        if tid in {"D-01", "D-03"}:
            rows.append(_obs(tid, condition_id="lv1", hero_level=1))
            rows.append(_obs(tid, condition_id="lv15", hero_level=15))
        elif tid in {"D-04", "D-08", "D-11"}:
            rows.append(_obs(tid, condition_id="cond_a", hero_level=12))
            rows.append(_obs(tid, condition_id="cond_b", hero_level=12))
        else:
            rows.append(_obs(tid, hero_level=12))
    return rows


def _write_jsonl(path: Path, rows: list[dict]) -> Path:
    path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
    return path


def test_dataset_d_anti_confirmation_bias_and_strict_bounds(tmp_path: Path):
    k = KnowledgeAdapter(ROOT)

    # 1. Valid observations that refute simulator hypotheses MUST be retained and flagged
    refuting_rows = [
        _obs("D-06", measurements={"heal_without_ra": 500.0, "heal_with_ra": 650.0}),
        _obs("D-07", measurements={"in_combat_tick_hp": 300.0, "ooc_tick_hp": 150.0}),
        _obs("D-11", condition_id="c1", measurements={"raw_damage": 500.0, "target_armor": 0.0, "observed_damage": 620.0}),
        _obs("D-11", condition_id="c2", measurements={"raw_damage": 500.0, "target_armor": 200.0, "observed_damage": 400.0}),
        _obs("D-15", measurements={"shield_without_ra": 1000.0, "shield_with_ra": 600.0}),
        _obs("D-02", confounders="Quên tháo ngọc trường sinh"),
    ]
    p = _write_jsonl(tmp_path / "refute.jsonl", refuting_rows)
    res = validate_dataset_d(p, k)
    assert res["observed_in_practice"] == 6
    assert res["hypothesis_refutations_count"] == 4
    flagged_ids = {r["trial_id"] for r in res["hypothesis_refutations"]}
    assert flagged_ids == {"D-06", "D-07", "D-11", "D-15"}
    assert res["suspected_confounders_count"] == 1
    assert res["suspected_confounders"][0]["trial_id"] == "D-02"

    # 2. NaN / Infinity MUST be rejected
    p_nan = tmp_path / "nan.jsonl"
    row_nan = _obs("D-01", condition_id="lv1", hero_level=1)
    raw_json = json.dumps(row_nan).replace("7715.0", "NaN")
    p_nan.write_text(raw_json + "\n", encoding="utf-8")
    with pytest.raises(ValueError):
        validate_dataset_d(p_nan, k)

    # 3. Single observation in multi-condition trial D-01 must NOT mark D-01 complete
    p_one = _write_jsonl(tmp_path / "one_d01.jsonl", [_obs("D-01", condition_id="lv1", hero_level=1)])
    res_one = validate_dataset_d(p_one, k)
    assert res_one["calibration_unique_ids_done"] == 0
    assert "D-01" in res_one["incomplete_calibration_trials"]

    # 4. Missing required item (e.g. D-03 without huan-chuong-troy) MUST be rejected
    p_item = _write_jsonl(tmp_path / "no_troy.jsonl", [_obs("D-03", items=[], hero_level=12)])
    with pytest.raises(ValueError, match="huan-chuong-troy"):
        validate_dataset_d(p_item, k)


def test_calibration_ktq_formula_partial_fit_and_validation_pending(tmp_path: Path):
    k = KnowledgeAdapter(ROOT)

    # Verify VN client shop KTQ formula (photo_6): (250-530 + 4% max_hp) * (1.5 solo else 1.0)
    sh_ally = compute_ktq_shield(15, 10000.0, SimAssumptions(), has_ally_nearby=True)
    sh_solo = compute_ktq_shield(15, 10000.0, SimAssumptions(), has_ally_nearby=False)
    assert sh_ally == pytest.approx(530.0 + 400.0)
    assert sh_solo == pytest.approx((530.0 + 400.0) * 1.5)

    # 1. Partial Dataset D: only D-01 + D-08 observed -> fits subset, NEVER promotes
    partial_rows = [
        _obs("D-01", condition_id="lv1", hero_level=1, measurements={"max_hp": 3835.0, "armor": 166.0, "magic_defense": 80.0}),
        _obs("D-01", condition_id="lv15", hero_level=15, measurements={"max_hp": 9155.0, "armor": 572.0, "magic_defense": 269.0}),
        _obs("D-08", condition_id="solo", hero_level=15, max_hp=10000.0, measurements={"shop_price_gold": 2040.0, "ktq_shield_hp": 1395.0}),
    ]
    p_part = _write_jsonl(tmp_path / "partial_cal.jsonl", partial_rows)
    rep_part = calibrate_simulator(p_part, k)
    assert rep_part["status"] == "partial_calibration_fitted"
    assert rep_part["decision"] == "partial_fit_not_promoted"
    assert set(rep_part["fitted_mechanisms"]) >= {"thane_base_stats", "ktq_shield"}
    assert rep_part["fitted_assumptions"]["ktq_shield_scale"] == pytest.approx(1.0, abs=1e-3)
    assert rep_part["effective_assumptions"] == rep_part["baseline_assumptions"]

    # 2. Full calibration D-01..D-12 but validation missing -> validation_pending, NEVER promotes
    cal_only = [r for r in _full_rows() if r["split"] == "calibration"]
    p_cal = _write_jsonl(tmp_path / "cal_only.jsonl", cal_only)
    rep_vp = calibrate_simulator(p_cal, k)
    assert rep_vp["status"] == "validation_pending"
    assert rep_vp["decision"] == "validation_pending_not_promoted"
    assert rep_vp["effective_assumptions"] == rep_vp["baseline_assumptions"]

    # 3. Full D-01..D-18 where D-13/D-14/D-17/D-18 lack scenario inputs -> explicitly marked not_evaluable,
    #    while D-15 & D-16 are evaluated by Simulator (unit: ratio) and units stay separated in by_mechanism
    full_default = _full_rows()
    p_full = _write_jsonl(tmp_path / "full_default.jsonl", full_default)
    rep_full = calibrate_simulator(p_full, k, allow_synthetic_fixture=True)
    cal_mechs = rep_full["calibration_metrics"]["after"]["by_mechanism"]
    assert cal_mechs["thane_base_hp"]["unit"] == "hp"
    assert cal_mechs["thane_base_armor"]["unit"] == "armor"
    assert cal_mechs["thane_base_mr"]["unit"] == "magic_defense"
    assert cal_mechs["armor_mitigation"]["unit"] == "damage"
    val_mechs = rep_full["validation_metrics"]["after"]["by_mechanism"]
    assert val_mechs["val_d13_two_wave_troy_vs_gaia"]["status"] == "not_evaluable"
    assert val_mechs["val_d15_shield_antiheal_invariance"]["status"] == "evaluated"
    assert val_mechs["val_d15_shield_antiheal_invariance"]["unit"] == "ratio"


def test_calibration_d11_pen_order_hypothesis_comparison(tmp_path: Path):
    k = KnowledgeAdapter(ROOT)
    rows = _full_rows()
    # Replace D-11 with two penetration cases generated under pct_then_flat order
    rows = [r for r in rows if r["trial_id"] != "D-11"]
    # armor=800, flat_pen=100, pct_pen=0.40, k=600:
    # pct_then_flat: eff = 800*0.6 - 100 = 380 -> dmg = 1000 * 600/980 = 612.24
    # aov_flat_then_pct: eff = (800-100)*0.6 = 420 -> dmg = 1000 * 600/1020 = 588.24
    rows.append(_obs("D-11", condition_id="pen1", measurements={"raw_damage": 1000.0, "target_armor": 800.0, "flat_pen": 100.0, "pct_pen": 0.40, "observed_damage": 1000.0 * (600.0 / 980.0)}))
    rows.append(_obs("D-11", condition_id="pen2", measurements={"raw_damage": 1000.0, "target_armor": 400.0, "flat_pen": 100.0, "pct_pen": 0.40, "observed_damage": 1000.0 * (600.0 / 740.0)}))
    p = _write_jsonl(tmp_path / "pen_order.jsonl", rows)
    rep = calibrate_simulator(p, k, allow_synthetic_fixture=True)
    assert rep["pen_order_hypothesis_test"]["status"] == "tested_on_vn_client"
    assert rep["pen_order_hypothesis_test"]["selected"] == "pct_then_flat"


def test_blind_eval_strict_checks_and_audit_trail(tmp_path: Path):
    holdout_path = ROOT / "evaluations" / "holdout_template.json"
    opt_out = tmp_path / "opt.json"
    export_optimizer_predictions(holdout_path, opt_out, ROOT)
    opt_data = json.loads(opt_out.read_text(encoding="utf-8"))
    # Verify explanation, uncertainty notes & full context were exported
    c0 = opt_data["cases"][0]
    assert c0["explanation"]
    assert c0["uncertainty_notes"]
    assert opt_data["knowledge_sha"]

    base_gpt = {
        "system": "chatgpt",
        "holdout_id": opt_data["holdout_id"],
        "patch_id": opt_data["patch_id"],
        "knowledge_sha": opt_data["knowledge_sha"],
        "cases": [
            {
                "case_id": c0["case_id"],
                "category": c0["category"],
                "enemies": c0["enemies"],
                "items": [
                    "dai-dia-mo-troi",
                    "giay-kien-cuong",
                    "khien-that-truyen",
                    "giap-gaia",
                    "khien-huyen-thoai",
                    "ao-choang-bang-gia",
                ],
                "enchantments": "Rừng nguyên sinh",
                "runes": "10 Đỏ/Tím/Xanh",
                "spell": "Tốc biến",
                "tactic": "Mid đầu trận, đảo gank kiểm soát sông.",
                "explanation": "Lên giáp theo mốc 3-4.",
                "uncertainty_notes": ["Chưa xác minh chỉ số gốc Thane."],
            }
        ],
    }

    # 1. Key stored inside packet dir MUST be rejected
    gpt_p = tmp_path / "gpt.json"
    gpt_p.write_text(json.dumps(base_gpt, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(ValueError, match="tách biệt"):
        prepare_blind_packet(opt_out, gpt_p, tmp_path / "pkt", key_out_path=tmp_path / "pkt" / "key.json", root=ROOT)

    # 2. Mismatched knowledge_sha MUST be rejected
    bad_sha = {**base_gpt, "knowledge_sha": "deadbeef"}
    gpt_bad_sha = tmp_path / "gpt_bad_sha.json"
    gpt_bad_sha.write_text(json.dumps(bad_sha, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(ValueError, match="knowledge_sha"):
        prepare_blind_packet(opt_out, gpt_bad_sha, tmp_path / "pkt2", key_out_path=tmp_path / "k2.json", root=ROOT)

    # 3. Mismatched input context (allies / enemies) MUST be rejected
    bad_ctx = json.loads(json.dumps(base_gpt))
    bad_ctx["cases"][0]["allies"] = ["krixi"]
    gpt_bad_ctx = tmp_path / "gpt_bad_ctx.json"
    gpt_bad_ctx.write_text(json.dumps(bad_ctx, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(ValueError, match="Ngữ cảnh đầu vào"):
        prepare_blind_packet(opt_out, gpt_bad_ctx, tmp_path / "pkt3", key_out_path=tmp_path / "k3.json", root=ROOT)

    # 4. Duplicate case_id MUST be rejected
    dup_gpt = json.loads(json.dumps(base_gpt))
    dup_gpt["cases"].append(dup_gpt["cases"][0])
    gpt_dup = tmp_path / "gpt_dup.json"
    gpt_dup.write_text(json.dumps(dup_gpt, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(ValueError, match="Trùng case_id"):
        prepare_blind_packet(opt_out, gpt_dup, tmp_path / "pkt4", key_out_path=tmp_path / "k4.json", root=ROOT)

    # 5. Prepare valid packet -> check notes preserved -> test incomplete CSV refusal & override audit log
    key_ok = tmp_path / "key_ok.json"
    prep = prepare_blind_packet(opt_out, gpt_p, tmp_path / "pkt_ok", key_out_path=key_ok, root=ROOT, seed=7)
    pkt_md = Path(prep["packet_path"]).read_text(encoding="utf-8")
    assert "Ghi chú dữ liệu thiếu / bất định" in pkt_md
    assert "Giải thích" in pkt_md

    with Path(prep["scores_template_csv"]).open("r", encoding="utf-8", newline="") as fh:
        csv_rows = list(csv.DictReader(fh))

    # Incomplete CSV (blank scores) MUST refuse official report
    incomplete_csv = tmp_path / "incomplete.csv"
    with incomplete_csv.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(csv_rows[0].keys()))
        w.writeheader()
        w.writerows(csv_rows)
    with pytest.raises(ValueError, match="chưa hoàn tất"):
        score_blind_results(incomplete_csv, key_ok)

    # Override automatic PASS -> FAIL on Option A -> audit_overrides MUST record it
    overridden_csv = tmp_path / "overridden.csv"
    for r in csv_rows:
        for ck in ("slot3_4_gold_path", "mechanism_accuracy", "support_boots_choice", "tactical_quality", "uncertainty_honesty"):
            r[ck] = "2"
        if r["option"] == "A":
            r["legality_gate"] = "FAIL"
            r["grader_notes"] = "Kiểm tra nhật ký ghi đè"
    with overridden_csv.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(csv_rows[0].keys()))
        w.writeheader()
        w.writerows(csv_rows)

    scored = score_blind_results(overridden_csv, key_ok)
    assert scored["audit_overrides_count"] == 2
    override_types = {e["type"] for e in scored["audit_overrides"]}
    assert override_types == {"legality_gate_override", "nonzero_score_on_fail_locked_to_zero"}

    # 6. Full build legality (runes + items CDR > 40% caught by validate_build)
    cdr_gpt = json.loads(json.dumps(base_gpt))
    # 20% + 10% + 10% = 40% items, plus structured green CDR runes (e.g. 10x Luc bao 0.6% = 6% -> total 46% > 40%)
    cdr_gpt["cases"][0]["items"] = [
        "dai-dia-mo-troi",
        "giay-kien-cuong",
        "khien-huyen-thoai",
        "ao-choang-bang-gia",
        "huan-chuong-troy",
        "giap-ho-menh",
    ]
    cdr_gpt["cases"][0]["runes_structured"] = c0["runes_structured"]
    cdr_gpt["cases"][0]["enchantments_structured"] = c0["enchantments_structured"]
    cdr_gpt["cases"][0]["spell_id"] = c0["spell_id"]
    gpt_cdr_p = tmp_path / "gpt_cdr.json"
    gpt_cdr_p.write_text(json.dumps(cdr_gpt, ensure_ascii=False), encoding="utf-8")
    key_cdr = tmp_path / "key_cdr.json"
    prepare_blind_packet(opt_out, gpt_cdr_p, tmp_path / "pkt_cdr", key_out_path=key_cdr, root=ROOT, seed=7)
    key_cdr_data = json.loads(key_cdr.read_text(encoding="utf-8"))
    gates = key_cdr_data["auto_gates"][c0["case_id"]]
    mapping = key_cdr_data["mapping"][c0["case_id"]]
    gpt_opt = next(opt for opt, sys_n in mapping.items() if sys_n == "chatgpt")
    assert gates[gpt_opt]["auto_gate"] == "FAIL"
    assert any("giảm hồi chiêu" in v.lower() or "cdr" in v.lower() for v in gates[gpt_opt]["violations"])
