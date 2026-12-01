from __future__ import annotations

import json
import random
from pathlib import Path

import pytest

from item_build.engine.constraints import (
    EnchantmentConfig,
    RuneAllocation,
    thane_rune_page,
    validate_build,
    validate_items,
)
from item_build.engine.gui import GuiController
from item_build.engine.knowledge import KnowledgeAdapter
from item_build.engine.ml_pipeline import GOLDEN_CASES, HELDOUT_HEROES
from item_build.engine.optimizer import (
    SAVED_PRESETS,
    build_enchantment_page,
    get_validated_preset,
)
from item_build.engine.service import AdviceRequest, ThaneEngine
from item_build.engine.simulator import CombatState, SimEvent, simulate_timeline
from item_build.engine.threat import encode_team_threat
from item_build.retrieval import HeroLookupError

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def knowledge() -> KnowledgeAdapter:
    return KnowledgeAdapter(ROOT)


@pytest.fixture(scope="module")
def engine() -> ThaneEngine:
    return ThaneEngine(ROOT)


def test_hard_constraints_reject_all_forbidden_patterns(knowledge: KnowledgeAdapter):
    runes = thane_rune_page("Máu Thane", knowledge)
    ench = build_enchantment_page("forest_ward_cdr")

    # Valid baseline
    valid = [
        "dai-dia-mo-troi",
        "giay-kien-cuong",
        "khien-that-truyen",
        "giap-gaia",
        "khien-thanh-quang",
        "phu-chu-truong-sinh",
    ]
    assert validate_build(valid, runes, ench, "toc-bien", knowledge) == []

    # 1. Forbid Giap thong kho
    bad_tk = [*valid[:5], "giap-thong-kho"]
    assert any("Giáp thống khổ" in v for v in validate_items(bad_tk, knowledge))
    assert any(
        "khien-huyen-thoai" in knowledge.preference["excluded_items"] and "huyền thoại" in v.lower()
        for v in validate_items([*valid[:5], "khien-huyen-thoai"], knowledge)
    )

    # 2. Forbid manual item outside support (Nham thuan)
    bad_manual = [*valid[:5], "nham-thuan"]
    assert any("thủ công" in v for v in validate_items(bad_manual, knowledge))

    # 3. Forbid Gaia + Troy simultaneously
    bad_gt = [*valid[:4], "huan-chuong-troy", "phu-chu-truong-sinh"]
    assert any("Gaia và Huân chương Troy" in v for v in validate_items(bad_gt, knowledge))

    # 4. Equipment at 35% is legal on its own and exceeds the cap with the fixed rune page.
    bad_cdr = [
        "dai-dia-mo-troi",
        "giay-thuat-si",
        "huan-chuong-troy",
        "khien-thanh-quang",
        "khien-that-truyen",
        "phu-chu-truong-sinh",
    ]
    assert not validate_items(bad_cdr, knowledge, rune_cdr=0)
    assert any("trần giảm hồi chiêu" in v for v in validate_items(bad_cdr, knowledge))

    # 5. Forbid duplicate unique_group (Khien that truyen + Giap hiep si share 'linh-gac') and component in final slot
    bad_ug = [
        "dai-dia-mo-troi",
        "giay-kien-cuong",
        "khien-that-truyen",
        "giap-hiep-si",
        "giap-gaia",
        "phu-chu-truong-sinh",
    ]
    ug_violations = validate_items(bad_ug, knowledge)
    assert any("linh-gac" in v for v in ug_violations)
    assert any("thành phần" in v for v in ug_violations)

    # 6. Forbid wrong rune count or invalid rune
    bad_runes = RuneAllocation(
        red={"do-iii-toc-danh-mau-giap": 9},
        purple=runes.purple,
        green=runes.green,
    )
    assert any("10 viên" in v for v in validate_build(valid, bad_runes, ench, "toc-bien", knowledge))

    # 7. Forbid duplicate enchantment branch
    bad_ench = EnchantmentConfig(
        main_branch="rung-nguyen-sinh",
        main_tier1="canh-gac",
        main_tier2="cuu-vien",
        main_tier3="moc-giap",
        sub_branch_1="rung-nguyen-sinh",
        sub_node_1="am-kich",
        sub_branch_2="vuc-hon-mang",
        sub_node_2="hap-huyet",
    )
    assert any("khác nhau" in v for v in validate_build(valid, runes, bad_ench, "toc-bien", knowledge))


def test_knowledge_preserves_unknown_without_coercing_to_zero(knowledge: KnowledgeAdapter):
    # Phu chu truong sinh has no LIVE_VN stat.price (official candidate only)
    pc = knowledge.items["phu-chu-truong-sinh"]
    assert pc.price.evidence_layer == "official_undated_or_unresolved"
    assert pc.price.value == 2190.0

    # Vo anh tien or Nham thuan / missing stats remain unknown or candidate
    nham = knowledge.items["nham-thuan"]
    assert nham.activation == "manual"
    assert nham.price.evidence_layer != "LIVE_VN"


def test_threat_encoder_and_engine_are_permutation_invariant(
    knowledge: KnowledgeAdapter, engine: ThaneEngine
):
    base_team = ["helen", "ngo-khong", "tulen", "valhein", "florentino"]
    base_enc = encode_team_threat(base_team, knowledge)
    base_resp = engine.advise(AdviceRequest(enemies=base_team, fast_draft=True))

    rng = random.Random(123)
    for _ in range(15):
        shuffled = list(base_team)
        rng.shuffle(shuffled)
        enc = encode_team_threat(shuffled, knowledge)
        assert enc.axis_sum == base_enc.axis_sum
        assert enc.axis_max == base_enc.axis_max
        assert enc.interactions == base_enc.interactions
        resp = engine.advise(AdviceRequest(enemies=shuffled, fast_draft=True))
        assert [i.id for i in resp.items] == [i.id for i in base_resp.items]


def test_partial_lineups_and_strict_hero_lookup(engine: ThaneEngine):
    # 1 to 4 enemies work cleanly and report missing_enemy_slots
    resp2 = engine.advise(AdviceRequest(enemies=["TV", "BB"], fast_draft=True))
    assert resp2.missing_enemy_slots == 3
    assert len(resp2.items) == 6
    assert resp2.constraint_violations == []

    # Duplicate input rejected
    with pytest.raises(HeroLookupError, match="trùng"):
        engine.advise(AdviceRequest(enemies="Tulen, Tulen"))

    # Ambiguous Flowborn rejected without silent wrong guess
    with pytest.raises(HeroLookupError, match="nhiều bản"):
        engine.advise(AdviceRequest(enemies="Flowborn, Tulen"))

    # Unknown gibberish rejected
    with pytest.raises(HeroLookupError):
        engine.advise(AdviceRequest(enemies="ZzzzzzUnknownHero"))


def test_simulator_invariants():
    # 1. True damage bypasses armor & Giay ho ve physical mitigation
    st_low_armor = CombatState(max_hp=8000, hp=8000, base_armor=100, base_mr=100, physical_mitigation=0.10)
    st_high_armor = CombatState(max_hp=8000, hp=8000, base_armor=1200, base_mr=100, physical_mitigation=0.10)
    ev_true = [SimEvent(1.0, "damage", {"damage_kind": "true", "flat": 1500})]
    r1 = simulate_timeline(st_low_armor, ev_true, duration_s=2.0)
    r2 = simulate_timeline(st_high_armor, ev_true, duration_s=2.0)
    assert r1.hp == pytest.approx(6500.0)
    assert r2.hp == pytest.approx(6500.0)

    # 2. Anti-heal reduces healing ONLY, NEVER reduces shields; overlapping windows take max
    st_shield = CombatState(max_hp=8000, hp=5000, base_armor=200, base_mr=200)
    evs_sh = [
        SimEvent(0.5, "anti_heal_window", {"start_s": 0.5, "end_s": 5.0, "reduction": 0.40}),
        SimEvent(0.6, "anti_heal_window", {"start_s": 0.6, "end_s": 4.0, "reduction": 0.30}),
        SimEvent(1.0, "shield", {"amount": 1000, "duration_s": 3.0, "shield_type": "general"}),
        SimEvent(1.5, "heal", {"amount": 1000, "condition_met": True}),
    ]
    res_sh = simulate_timeline(st_shield, evs_sh, duration_s=3.0)
    assert res_sh.general_shield == pytest.approx(1000.0)
    assert res_sh.total_healed == pytest.approx(600.0)  # 40% max anti-heal, not 70%!

    # 3. Healing capped at max_hp
    st_cap = CombatState(max_hp=6000, hp=5800, base_armor=200, base_mr=200)
    res_cap = simulate_timeline(st_cap, [SimEvent(1.0, "heal", {"amount": 1000, "condition_met": True})])
    assert res_cap.hp == pytest.approx(6000.0)
    assert res_cap.total_healed == pytest.approx(200.0)

    # 4. Phu chu truong sinh: 1% in-combat (<3s since hit) vs 4% out-of-combat (>=3s since hit), mutually exclusive
    st_pc_in = CombatState(max_hp=10000, hp=5000, base_armor=200, base_mr=200, has_phu_chu=True)
    res_in = simulate_timeline(
        st_pc_in,
        [SimEvent(1.0, "damage", {"damage_kind": "true", "flat": 100})],
        duration_s=2.1,
    )
    # At t=2.0, last_hit_at=1.0 -> dt=1.0 < 3.0 -> 1% = 100 HP
    assert res_in.total_healed == pytest.approx(100.0)

    st_pc_out = CombatState(max_hp=10000, hp=5000, base_armor=200, base_mr=200, has_phu_chu=True)
    res_out = simulate_timeline(st_pc_out, [], duration_s=2.1)
    # At t=2.0, last_hit_at=-99.0 -> dt >= 3.0 -> 4% = 400 HP
    assert res_out.total_healed == pytest.approx(400.0)


def test_saved_presets_and_optimizer_vs_exhaustive(knowledge: KnowledgeAdapter, engine: ThaneEngine):
    # All 3 saved presets pass hard validation, including ra-slot-3
    assert "ra-slot-3" in SAVED_PRESETS
    for pid in SAVED_PRESETS:
        p = get_validated_preset(pid, knowledge)
        assert len(p["items"]) == 6
    assert get_validated_preset("ra-slot-3", knowledge)["items"][2] == "ao-choang-than-ra"

    # Optimizer optimality gap against exhaustive 360-build search is tiny/zero
    threat = encode_team_threat(GOLDEN_CASES[0], knowledge)
    opt = engine.optimizer.optimize(threat, knowledge)
    best = opt["best"]
    exh = engine.optimizer.exhaustive_reference(
        threat, knowledge, support_id=best.items[0], boots_id=best.items[1]
    )
    assert best.regret <= exh["best"].regret + 0.015


def test_all_8_golden_regression_cases(engine: ThaneEngine):
    for idx, case in enumerate(GOLDEN_CASES, 1):
        resp = engine.advise(AdviceRequest(enemies=case, explain=True))
        assert len(resp.items) == 6, f"Case {idx} missing 6 items"
        assert resp.constraint_violations == [], f"Case {idx} violations: {resp.constraint_violations}"
        assert resp.items[0].slot == 1
        assert resp.items[1].slot == 2
        assert all(it.dot for it in resp.items)
        # Fast draft tactic <= 50 words starting with Mid
        assert resp.tactic_fast_draft.startswith("Mid")
        assert len(resp.tactic_fast_draft.split()) <= 50
        # Full tactic 80-120 words
        full_wc = len(resp.tactic_full.split())
        assert 80 <= full_wc <= 120, f"Case {idx} full tactic {full_wc} words"
        # Repeatability
        resp2 = engine.advise(AdviceRequest(enemies=case, fast_draft=True))
        assert [i.id for i in resp.items] == [i.id for i in resp2.items]


def test_gui_controller_headless():
    ctrl = GuiController(ROOT)
    sugs = ctrl.autocomplete("Helen, Ngo")
    assert any(hid == "ngo-khong" for hid, _ in sugs)
    updated = ctrl.apply_suggestion("Helen, Ngo", "Ngộ Không")
    assert updated == "Helen, Ngộ Không, "
    resp, err = ctrl.submit("TV, BB, Allain, Natalya, Ryoma", fast_draft=True)
    assert err is None and resp is not None
    assert len(resp.items) == 6
    view = ctrl.format_view(resp, fast_draft=True, explain=False)
    assert len(view["build_lines"]) == 6

    # Error handling on duplicate
    bad_resp, bad_err = ctrl.submit("Tulen, Tulen")
    assert bad_resp is None and bad_err is not None


def test_ml_pilot_artifacts_and_zero_leakage_if_present(engine: ThaneEngine):
    ds_manifest = ROOT / ".local" / "datasets" / "pilot_v1_manifest.json"
    ds_path = ROOT / ".local" / "datasets" / "pilot_v1.jsonl"
    if ds_manifest.exists() and ds_path.exists():
        split_groups: dict[str, set[str]] = {}
        with ds_path.open("r", encoding="utf-8") as fh:
            for line in fh:
                r = json.loads(line)
                split_groups.setdefault(r["split"], set()).add(r["group_id"])
                if r["split"] in {"train", "val"}:
                    assert not (set(r["enemies"]) & HELDOUT_HEROES)
        assert not (split_groups["train"] & split_groups["val"])
        assert not (split_groups["train"] & split_groups.get("test_unseen_lineups", set()))
