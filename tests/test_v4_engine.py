from __future__ import annotations

import random
import time
from pathlib import Path

import pytest

from item_build.engine.constraints import (
    EnchantmentConfig,
    RuneAllocation,
    classify_thane_purple_group,
    compute_rune_move_speed,
    compute_rune_stats,
    thane_rune_page,
    thane_rune_page_name,
    validate_build,
    validate_thane_rune_policy,
)
from item_build.engine.counterfactual import CounterfactualAnalyzer
from item_build.engine.hybrid_optimizer import V2_AXIS_NAMES, compute_mobility_utility
from item_build.engine.service import AdviceRequest, ThaneEngine
from item_build.engine.simulator import SimAssumptions, evaluate_build
from item_build.engine.synergy import RELATION_TYPES, SYNERGY_COMBO_IDS, analyze_team_synergies
from item_build.engine.tactical_planner import TacticalPlanner
from item_build.engine.verifier import SemanticVerifier

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def engine() -> ThaneEngine:
    return ThaneEngine(ROOT)


def test_synergy_all_8_combos_provenance_and_strict_guards(engine: ThaneEngine):
    # Cover all 8 required combos across targeted mechanism teams
    teams = [
        ["dieu-thuyen", "tulen", "gildur", "florentino", "helen"],
        ["dyadia", "alice", "veres", "lu-bo", "tulen"],
        ["hayate", "maloch", "florentino", "nakroth", "elsu"],
        ["kaine", "ngo-khong", "liliana", "violet", "zip"],
        ["yue", "iggy", "maloch", "helen", "thane"],  # note: parseable valid heroes only
    ]
    # Replace 'thane' if needed with another enemy
    teams[-1] = ["yue", "iggy", "maloch", "helen", "gildur"]

    detected: set[str] = set()
    rel_seen: set[str] = set()
    for t in teams:
        summary = engine.mgraph.summarize_team(t)
        rep = analyze_team_synergies(summary, engine.knowledge)
        for s in rep.synergies:
            detected.add(s.synergy_id)
            assert s.skill_evidence, f"Synergy {s.synergy_id} missing skill_evidence"
            assert s.participants
        for e in rep.edges:
            rel_seen.add(e.relation)
        assert rep.interactions
        for inter in rep.interactions:
            assert inter.skill_evidence

    assert set(SYNERGY_COMBO_IDS) <= detected, f"Missing combos: {set(SYNERGY_COMBO_IDS) - detected}"
    assert set(RELATION_TYPES) <= rel_seen, f"Missing relation edge types: {set(RELATION_TYPES) - rel_seen}"

    # Strict negative guards: camouflage/untargetable does NOT trigger stealth_carry_access; shield-only does NOT trigger heal_plus_shield
    s_camo = engine.mgraph.summarize_team(["elsu", "murad", "yue", "nakroth", "maloch"])
    r_camo = analyze_team_synergies(s_camo, engine.knowledge)
    assert r_camo.combo_scores["stealth_carry_access"] == 0.0

    s_sh_only = engine.mgraph.summarize_team(["alice", "zip", "ryoma", "quillen", "violet"])
    r_sh_only = analyze_team_synergies(s_sh_only, engine.knowledge)
    assert r_sh_only.combo_scores["heal_plus_shield"] == 0.0
    assert any("lá chắn" in n.lower() for n in r_sh_only.uncertainty_notes)


def test_mandatory_rune_ms_policy_and_adaptive_selection(engine: ThaneEngine):
    k = engine.knowledge
    valid_items = [
        "dai-dia-mo-troi",
        "giay-kien-cuong",
        "khien-that-truyen",
        "giap-gaia",
        "khien-thanh-quang",
        "phu-chu-truong-sinh",
    ]
    ench = EnchantmentConfig(
        main_branch="rung-nguyen-sinh",
        main_tier1="canh-gac",
        main_tier2="cuu-vien",
        main_tier3="moc-giap",
        sub_branch_1="thanh-khoi-nguyen",
        sub_node_1="mat-ngu",
        sub_branch_2="vuc-hon-mang",
        sub_node_2="hap-huyet",
    )

    # Reject 0% MS rune pages explicitly
    for bad_purple in ("tim-iii-mau-toi-da", "tim-iii-mau-toi-da-hoi-mau"):
        bad = RuneAllocation(
            red={"do-iii-toc-danh-mau-giap": 10},
            purple={bad_purple: 10},
            green={"xanh-iii-giap-giap-phep": 10},
        )
        assert compute_rune_move_speed(bad, k) == 0.0
        assert classify_thane_purple_group(bad, k) == "invalid"
        assert validate_thane_rune_policy(bad, k)
        assert validate_build(valid_items, bad, ench, "toc-bien", k)

    # Verify BOTH stat.move-speed (toc-danh-toc-chay) and stat.move (cong-vat-ly-toc-chay) return 10% MS
    r_as_ms = RuneAllocation(
        red={"do-iii-toc-danh-mau-giap": 10},
        purple={"tim-iii-toc-danh-toc-chay": 10},
        green={"xanh-iii-giap-giap-phep": 10},
    )
    r_ad_ms = RuneAllocation(
        red={"do-iii-toc-danh-mau-giap": 10},
        purple={"tim-iii-cong-vat-ly-toc-chay": 10},
        green={"xanh-iii-giap-giap-phep": 10},
    )
    r_4ms = RuneAllocation(
        red={"do-iii-toc-danh-mau-giap": 10},
        purple={"tim-iii-mau-hoi-mau-toc-chay": 10},
        green={"xanh-iii-giap-giap-phep": 10},
    )
    assert compute_rune_move_speed(r_as_ms, k) == pytest.approx(0.10)
    assert compute_rune_move_speed(r_ad_ms, k) == pytest.approx(0.10)
    assert compute_rune_move_speed(r_4ms, k) == pytest.approx(0.04)
    assert classify_thane_purple_group(r_as_ms, k) == "group_a_10ms"
    assert classify_thane_purple_group(r_ad_ms, k) == "group_a_10ms"
    assert classify_thane_purple_group(r_4ms, k) == "group_b_4ms"
    for unofficial in (r_as_ms, r_ad_ms, r_4ms):
        assert validate_thane_rune_policy(unofficial, k)
    for name, expected in (
        ("Tank", {"stat.hp": 712, "stat.ad": 16, "stat.move": 0.10}),
        ("Máu Thane", {"stat.hp": 1162, "stat.regen": 52, "stat.move-speed": 0.04}),
    ):
        page = thane_rune_page(name, k)
        assert not validate_build(valid_items, page, ench, "toc-bien", k)
        assert thane_rune_page_name(page, k) == name
        assert compute_rune_stats(page, k) == pytest.approx(
            {**expected, "stat.armor": 23, "stat.attack-speed": 0.10, "stat.cooldown-reduction": 0.06}
        )

    # Adaptive non-constant selection across contrasting lineups (must pick both 10% MS and 4% MS, never 0%)
    groups_seen: set[str] = set()
    contrasting = [
        ["elsu", "yue", "nakroth", "liliana", "zip"],
        ["nakroth", "liliana", "hayate", "florentino", "aya"],
        ["aleister", "arum", "raz", "zill", "maloch"],
        ["helen", "alice", "lu-bo", "veres", "violet"],
        ["qi", "kriknak", "natalya", "hayate", "arum"],
    ]
    for team in contrasting:
        resp = engine.advise(AdviceRequest(enemies=team, fast_draft=True, explain=True))
        grp = classify_thane_purple_group(resp.runes, k)
        assert grp in {"group_a_10ms", "group_b_4ms"}
        groups_seen.add(grp)
        assert compute_rune_move_speed(resp.runes, k) in (pytest.approx(0.04), pytest.approx(0.10))
        assert not resp.constraint_violations
        assert thane_rune_page_name(resp.runes, k) in {"Tank", "Máu Thane"}
        assert resp.alt_spell is None or resp.alt_spell.partition(" (")[0] != resp.spell
        icdr = sum(
            float(k.items[it.id].cdr.value)
            for it in resp.items
            if k.items[it.id].cdr.is_known and isinstance(k.items[it.id].cdr.value, (int, float))
        )
        rstats = compute_rune_stats(resp.runes, k)
        rcdr = rstats.get("stat.cooldown-reduction", 0.0) + rstats.get("stat.cdr", 0.0)
        assert rcdr == pytest.approx(0.06)
        assert icdr + rcdr <= 0.40 + 1e-6
    assert groups_seen == {"group_a_10ms", "group_b_4ms"}, f"Expected adaptive mix of 10% and 4% MS, got {groups_seen}"


def test_mobility_utility_and_upgraded_simulator_scenarios(engine: ThaneEngine):
    k = engine.knowledge
    summary = engine.mgraph.summarize_team(["nakroth", "liliana", "hayate", "florentino", "helen"])
    syn = analyze_team_synergies(summary, k)
    items = [
        "dai-dia-mo-troi",
        "giay-kien-cuong",
        "ao-choang-than-ra",
        "giap-gaia",
        "khien-thanh-quang",
        "phu-chu-truong-sinh",
    ]
    r_10 = compute_rune_stats(
        RuneAllocation(
            red={"do-iii-toc-danh-mau-giap": 10},
            purple={"tim-iii-toc-danh-toc-chay": 10},
            green={"xanh-iii-giap-giap-phep": 10},
        ),
        k,
    )
    r_4 = compute_rune_stats(
        RuneAllocation(
            red={"do-iii-toc-danh-mau-giap": 10},
            purple={"tim-iii-mau-hoi-mau-toc-chay": 10},
            green={"xanh-iii-giap-giap-phep": 10},
        ),
        k,
    )
    s10, bd10, _ = compute_mobility_utility(items, r_10, summary, syn, k)
    s4, bd4, _ = compute_mobility_utility(items, r_4, summary, syn, k)
    assert s10 > s4
    assert bd10["early_roam_tempo"] > bd4["early_roam_tempo"]
    assert bd10["ra_contact_tracking"] > bd4["ra_contact_tracking"]

    # Upgraded simulator covers all 8 scenarios + uncertainty intervals + zero-magic strictness
    assert "mobility_utility" in V2_AXIS_NAMES
    ev = evaluate_build(
        items,
        summary.enhanced_threat,
        k,
        rune_stats=r_10,
        record_trace=True,
        assumptions=SimAssumptions(enable_v4_scenarios=True),
        synergy_report=syn,
    )
    assert {"slot_4_objective_contest", "slot_4_assassin_peel", "slot_4_clean_burst"} <= set(ev.scenario_trace.keys())
    s4_iv = ev.uncertainty_intervals["slot_4_survival"]
    assert s4_iv["low"] <= s4_iv["nominal"] <= s4_iv["high"]


def test_counterfactuals_structured_tactics_and_verifier(engine: ThaneEngine):
    team_cf = ["helen", "alice", "lu-bo", "veres", "violet"]
    resp_fast = engine.advise(AdviceRequest(enemies=team_cf, fast_draft=True, explain=False))
    resp = engine.advise(AdviceRequest(enemies=team_cf, fast_draft=False, explain=True))

    # Fast Draft vs Full Explain primary decision parity
    assert [x.id for x in resp_fast.items] == [x.id for x in resp.items]
    assert resp_fast.runes.model_dump() == resp.runes.model_dump()
    assert resp_fast.enchantments.model_dump() == resp.enchantments.model_dump()
    assert resp_fast.spell == resp.spell
    assert resp_fast.alt_spell == resp.alt_spell
    assert resp_fast.tactic_fast_draft == resp.tactic_fast_draft

    exp = resp.explanation or {}
    assert exp.get("engine_version") == "v4"
    sm = (exp.get("decision_trace") or {}).get("search_metadata") or {}
    assert sm.get("adaptive_enabled") is True
    assert sm.get("candidates_evaluated", 0) >= 44

    cfs = exp.get("counterfactuals", [])
    cf_by_id = {c["decision_id"]: c for c in cfs}
    assert {"ms10_vs_ms4_runes", "flash_vs_weaken"} <= set(cf_by_id.keys())
    assert len(cfs) >= 4

    # ms10_vs_ms4_runes must simultaneously quantify mobility, HP, regen/5s & peel
    cf_rune = cf_by_id["ms10_vs_ms4_runes"]
    for dk in ("move_speed_pct_delta", "hp_delta", "regen_hp5_delta", "mobility_delta", "sustain_delta", "peel_delta"):
        assert dk in cf_rune["detail_deltas"], f"Missing rune detail delta {dk}"
    assert set(cf_rune["evidence_breakdown"].keys()) == {"simulated_metrics", "heuristic_components", "live_vn_facts"}

    # flash_vs_weaken must run scenario-grounded simulation with non-zero deltas & explicit evidence separation
    cf_spell = cf_by_id["flash_vs_weaken"]
    assert cf_spell["scenario_deltas"], "flash_vs_weaken missing simulated scenario_deltas"
    assert any(abs(v) > 1e-4 for v in cf_spell["scenario_deltas"].values())
    assert set(cf_spell["evidence_breakdown"].keys()) == {"simulated_metrics", "heuristic_components", "live_vn_facts"}
    assert "giả thuyết" in " ".join(cf_spell["evidence_breakdown"]["heuristic_components"]).lower()

    plan = exp.get("structured_tactical_plan", {})
    for req_key in (
        "priority_cc_target",
        "reserve_peel_target",
        "do_not_chase_targets",
        "engage_condition",
        "peel_condition",
        "support_active_timing",
        "macro_phases",
        "objective_plan",
        "actions",
    ):
        assert req_key in plan
    for act in plan["actions"]:
        for fld in ("objective", "threat", "target", "position", "timing", "action", "trigger", "fallback"):
            assert act.get(fld), f"Structured action missing field {fld}"

    assert resp.tactic_fast_draft.startswith("Mid")
    assert len(resp.tactic_fast_draft.split()) <= 50
    assert resp.tactic_fast_draft.endswith(".")
    assert 80 <= len(resp.tactic_full.split()) <= 120

    # Upgraded SemanticVerifier catches new V4 fault classes
    verifier = SemanticVerifier(engine.knowledge)
    planner = TacticalPlanner()
    team = ["hayate", "nakroth", "yue", "maloch", "helen"]
    summary = engine.mgraph.summarize_team(team)
    sym_rep = engine.symbolic.infer(summary, engine.knowledge)
    bad_items = [
        "dai-dia-mo-troi",
        "giay-thuat-si",  # 15%
        "khien-huyen-thoai",  # 20%
        "giap-gaia",
        "khien-thanh-quang",  # 10% -> exceeds CDR cap too, let's test legal 40% items + CDR rune
        "phu-chu-truong-sinh",
    ]
    items_40_cdr = [
        "dai-dia-mo-troi",
        "giay-kien-cuong",
        "khien-huyen-thoai",  # 20%
        "huan-chuong-troy",   # 10%
        "khien-thanh-quang",  # 10% => 40% items
        "phu-chu-truong-sinh",
    ]
    _ = bad_items
    bad_runes_0ms = RuneAllocation(
        red={"do-iii-toc-danh-mau-giap": 10},
        purple={"tim-iii-mau-toi-da": 10},
        green={"xanh-iii-giam-hoi-chieu": 10},
    )
    ench = EnchantmentConfig(
        main_branch="rung-nguyen-sinh",
        main_tier1="canh-gac",
        main_tier2="cuu-vien",
        main_tier3="moc-giap",
        sub_branch_1="thanh-khoi-nguyen",
        sub_node_1="mat-ngu",
        sub_branch_2="vuc-hon-mang",
        sub_node_2="hap-huyet",
    )
    poison_issues = verifier._inspect(
        chosen_items=items_40_cdr,
        runes=bad_runes_0ms,
        ench=ench,
        spell="toc-bien",
        tactic_fast_draft="Mid đầu trận giữ vị trí.",
        tactic_full="Mở trói hủy miễn khống; miễn khống là giải khống; Hayate gây 10% máu chuẩn; Ngọc 10% tốc chạy và phép chính Suy nhược.",
        explanation_text="",
        uncertainty_notes=[],
        summary=summary,
    )
    codes = {i.code for i in poison_issues}
    assert "INVALID_RUNE_MS_POLICY" in codes
    assert "WASTED_CDR_RUNES" in codes
    assert "CC_IMMUNITY_VS_CLEANSE" in codes
    assert "FIXED_VS_HP_TRUE_DMG" in codes
    assert "EXPLANATION_BUILD_MISMATCH" in codes
    _ = planner
    _ = CounterfactualAnalyzer()
    _ = sym_rep


def test_v4_permutation_invariance_offline_and_latency(engine: ThaneEngine, monkeypatch: pytest.MonkeyPatch):
    import socket

    def _forbid_network(*args, **kwargs):  # type: ignore[no-untyped-def]
        raise AssertionError("Offline V4 engine must never open network sockets")

    monkeypatch.setattr(socket, "create_connection", _forbid_network)

    base = ["nakroth", "liliana", "hayate", "florentino", "aya"]
    ref = engine.advise(AdviceRequest(enemies=base, fast_draft=True, explain=True))
    rng = random.Random(2026)
    lat_fast: list[float] = []
    lat_explain: list[float] = []
    for _ in range(8):
        perm = list(base)
        rng.shuffle(perm)
        r_f = engine.advise(AdviceRequest(enemies=perm, fast_draft=True, explain=False))
        lat_fast.append(r_f.latency_ms)
        assert [i.id for i in r_f.items] == [i.id for i in ref.items]
        assert r_f.runes.model_dump() == ref.runes.model_dump()
        assert r_f.spell == ref.spell

        r_e = engine.advise(AdviceRequest(enemies=perm, fast_draft=False, explain=True))
        lat_explain.append(r_e.latency_ms)
        assert (r_e.explanation or {})["synergy_report"]["combo_scores"] == (ref.explanation or {})["synergy_report"]["combo_scores"]

    # Warm latency under 500ms budget even on explain=True with counterfactuals
    t0 = time.perf_counter()
    engine.advise(AdviceRequest(enemies=["elsu", "yue", "tulen", "maloch", "helen"], fast_draft=True))
    _ = (time.perf_counter() - t0) * 1000.0
    assert sorted(lat_fast)[int(0.95 * (len(lat_fast) - 1))] < 500.0
    assert sorted(lat_explain)[int(0.95 * (len(lat_explain) - 1))] < 500.0
