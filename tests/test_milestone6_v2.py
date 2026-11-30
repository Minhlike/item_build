from __future__ import annotations

import json
import random
import socket
import statistics
import time
from pathlib import Path

from item_build.engine.cbr import CaseBasedReasoner, extract_mechanism_signature
from item_build.engine.constraints import (
    EnchantmentConfig,
    RuneAllocation,
    compute_rune_stats,
    validate_build,
)
from item_build.engine.knowledge import KnowledgeAdapter
from item_build.engine.mechanism_graph import MechanismKnowledgeGraph
from item_build.engine.service import AdviceRequest, ThaneEngine
from item_build.engine.simulator import evaluate_build
from item_build.engine.symbolic import SymbolicReasoner
from item_build.engine.tactical_planner import TacticalPlanner
from item_build.engine.threat import encode_team_threat
from item_build.engine.verifier import SemanticVerifier

ROOT = Path(__file__).resolve().parents[1]


def test_mechanism_graph_escalation_and_strict_typing():
    k = KnowledgeAdapter(ROOT)
    mg = MechanismKnowledgeGraph(k)

    # Zero-threat L1 heroes recover typed magic/physical/true damage cleanly without faking LIVE_VN
    for hid, exp_dt in (("yue", "magic"), ("dirak", "magic"), ("yorn", "true")):
        prof = mg.get_hero_profile(hid)
        assert exp_dt in prof.damage_types
        assert prof.evidence_layer != "LIVE_VN"
        assert "L1" in prof.escalated_layers
        assert any(n.unknown_fields for n in prof.nodes)  # preserves unknown rather than faking

    # Suppression != cleansable CC; Camouflage != true stealth; Untargetable != stealth
    s_supp = mg.summarize_team(["aleister", "arum", "elsu", "murad", "hayate"])
    assert set(s_supp.suppression_heroes) == {"aleister", "arum"}
    assert "elsu" in s_supp.camouflage_heroes
    assert not s_supp.true_stealth_heroes
    assert "murad" in s_supp.untargetable_heroes
    assert s_supp.enhanced_threat.interactions["stealth_ambush_pressure"] == 0.0

    # H-17 healers recovered accurately while minor-sustain heroes do not inflate
    s_h17 = mg.summarize_team(["dyadia", "iggy", "kilgroth", "slimz", "veres"])
    assert set(s_h17.heavy_healer_ids) == {"dyadia", "kilgroth", "veres"}
    assert s_h17.real_heal_pressure >= 1.5
    assert s_h17.ra_applicability >= 0.45

    s_shield = mg.summarize_team(["alice", "zip", "ryoma", "quillen", "violet"])
    assert not s_shield.heavy_healer_ids
    assert set(s_shield.shield_hero_ids) == {"alice", "zip"}


def test_symbolic_all_groups_and_h17_fix():
    k = KnowledgeAdapter(ROOT)
    mg = MechanismKnowledgeGraph(k)
    sym = SymbolicReasoner()

    s = mg.summarize_team(["dyadia", "iggy", "kilgroth", "slimz", "veres"])
    rep = sym.infer(s, k)
    groups = {inf.group for inf in rep.inferences}
    assert {"A", "B", "E", "F"} <= groups
    assert rep.need_anti_heal_early is True
    assert rep.require_mr_by_slot4 is True

    # Partial lineup emits Group G warning with exact unknown slot count
    s_part = mg.summarize_team(["hayate"])
    rep_part = sym.infer(s_part, k)
    assert any(inf.group == "G" for inf in rep_part.inferences)
    assert rep_part.partial_lineup_warning is not None
    assert "thiếu 4" in rep_part.partial_lineup_warning.lower()


def test_cbr_leave_one_out_revise_and_retain(tmp_path: Path):
    k = KnowledgeAdapter(ROOT)
    mg = MechanismKnowledgeGraph(k)
    sym = SymbolicReasoner()
    cbr = CaseBasedReasoner(k, extra_store_path=tmp_path / "retained.jsonl")

    h17 = ["dyadia", "iggy", "kilgroth", "slimz", "veres"]
    s17 = mg.summarize_team(h17)
    rep17 = sym.infer(s17, k)

    # Leave-one-out MUST exclude the exact query lineup
    ret = cbr.retrieve(s17, top_k=5, exclude_enemy_sets={frozenset(h17)})
    assert len(ret) >= 3
    assert all(frozenset(r.enemies) != frozenset(h17) for r in ret)

    # Signature permutation invariance
    s17_perm = mg.summarize_team(list(reversed(h17)))
    assert extract_mechanism_signature(s17) == extract_mechanism_signature(s17_perm)

    adapted = cbr.reuse_and_revise(ret, s17, rep17, k)
    assert adapted
    for b in adapted:
        assert not validate_build(b, RuneAllocation(red={"do-iii-toc-danh-mau-giap": 10}, purple={"tim-iii-mau-hoi-mau-toc-chay": 10}, green={"xanh-iii-giap-giap-phep": 10}), EnchantmentConfig(main_branch="rung-nguyen-sinh", main_tier1="canh-gac", main_tier2="cuu-vien", main_tier3="moc-giap", sub_branch_1="thanh-khoi-nguyen", sub_node_1="mat-ngu", sub_branch_2="vuc-hon-mang", sub_node_2="hap-huyet"), "toc-bien", k)

    # Retain persistence roundtrip
    out_p = cbr.retain(["hayate", "tulen", "violet", "maloch", "zip"], adapted[0], s17, k)
    assert out_p is not None and out_p.exists()


def test_hybrid_v2_decisions_and_joint_cdr_compliance():
    eng = ThaneEngine(ROOT)

    # 1. H-17 fixed: Ra early, NO Helen mention, fast draft <= 50 words ending cleanly
    r_h17 = eng.advise(AdviceRequest(enemies=["dyadia", "iggy", "kilgroth", "slimz", "veres"], fast_draft=True, explain=True))
    assert "ao-choang-than-ra" in [x.id for x in r_h17.items[:4]]
    assert "helen" not in r_h17.tactic_fast_draft.lower()
    assert "helen" not in r_h17.tactic_full.lower()
    assert "helen" not in str((r_h17.explanation or {}).get("explanation_text", "")).lower()
    assert len(r_h17.tactic_fast_draft.split()) <= 50
    assert r_h17.tactic_fast_draft.endswith(".")
    assert not r_h17.constraint_violations

    # 2. High-magic zero-L1-threat mages (yue, dirak) get MR by slot 3-4; Elsu does NOT force Ma nhan
    for team in (
        ["elsu", "yue", "nakroth", "maloch", "lumburr"],
        ["dirak", "gildur", "zill", "wisp", "arthur"],
        ["billow", "yorn", "yue", "dieu-thuyen", "zip"],
    ):
        resp = eng.advise(AdviceRequest(enemies=team, fast_draft=True, explain=True))
        slot34 = {x.id for x in resp.items[2:4]}
        assert slot34 & {"giap-gaia", "huan-chuong-troy"}, f"Missing MR slot 3-4 for {team}: {[x.id for x in resp.items]}"
        assert not resp.constraint_violations

    r_elsu = eng.advise(AdviceRequest(enemies=["elsu", "yue", "nakroth", "maloch", "lumburr"], fast_draft=True))
    assert r_elsu.items[0].id != "dai-dia-ma-nhan"

    # 3. Partial lineup H-31 emits explicit missing-enemy count warning
    r_part = eng.advise(AdviceRequest(enemies=["hayate"], fast_draft=True, explain=True))
    assert r_part.missing_enemy_slots == 4
    exp = r_part.explanation or {}
    assert any("thiếu 4" in u.lower() for u in exp.get("uncertainty_notes", []))
    assert "thiếu 4" in exp.get("explanation_text", "").lower()

    # 4. Simulator zeroes Ra credit when ra_applicability=0.0
    th = encode_team_threat(["helen", "veres", "taara", "tulen", "violet"], eng.knowledge)
    ev_zero = evaluate_build(
        ["dai-dia-mo-troi", "giay-kien-cuong", "ao-choang-than-ra", "giap-gaia", "khien-that-truyen", "phu-chu-truong-sinh"],
        th,
        eng.knowledge,
        ra_applicability=0.0,
    )
    assert ev_zero.objectives["anti_heal_impact"] == 0.0

    # 5. Legal CDR compliance (even when KHT + Troy/KTQ in build)
    rstats = compute_rune_stats(r_h17.runes, eng.knowledge)
    assert not validate_build([x.id for x in r_h17.items], r_h17.runes, r_h17.enchantments, r_h17.spell, eng.knowledge)
    assert isinstance(rstats, dict)


def test_semantic_verifier_catches_and_repairs_faults():
    eng = ThaneEngine(ROOT)
    verifier = SemanticVerifier(eng.knowledge)
    planner = TacticalPlanner()
    team = ["dyadia", "iggy", "kilgroth", "slimz", "veres"]
    summary = eng.mgraph.summarize_team(team)
    sym_rep = eng.symbolic.infer(summary, eng.knowledge)
    # Deliberately choose a build WITHOUT ao-choang-than-ra
    items = ["dai-dia-mo-troi", "giay-kien-cuong", "khien-huyen-thoai", "giap-gaia", "khien-thanh-quang", "phu-chu-truong-sinh"]
    runes = RuneAllocation(red={"do-iii-toc-danh-mau-giap": 10}, purple={"tim-iii-mau-hoi-mau-toc-chay": 10}, green={"xanh-iii-giap-giap-phep": 10})
    ench = EnchantmentConfig(main_branch="rung-nguyen-sinh", main_tier1="canh-gac", main_tier2="cuu-vien", main_tier3="moc-giap", sub_branch_1="thanh-khoi-nguyen", sub_node_1="mat-ngu", sub_branch_2="vuc-hon-mang", sub_node_2="hap-huyet")

    poisoned = {
        "fast_draft": "Mid đầu trận, canh giảm hồi nhịp Helen và giữ Hỏa diệm đốt liên tục.",
        "full": "Mở trói giải được mọi khống chế kể cả Áp chế; tàng hình là không thể bị chọn; giảm hồi cắt lá chắn; 18% HP đã xác minh LIVE_VN.",
        "explanation_text": "Nhắc sai tướng Alice khi địch không có.",
        "uncertainty_notes": [],
    }
    issues = verifier._inspect(
        chosen_items=items,
        runes=runes,
        ench=ench,
        spell="toc-bien",
        tactic_fast_draft=poisoned["fast_draft"],
        tactic_full=poisoned["full"],
        explanation_text=poisoned["explanation_text"],
        uncertainty_notes=poisoned["uncertainty_notes"],
        summary=summary,
    )
    codes = {i.code for i in issues}
    assert "WRONG_HERO_MENTION" in codes
    assert "UNOWNED_ITEM_INSTRUCTION" in codes
    assert "STEALTH_VS_UNTARGETABLE" in codes
    assert "ANTIHEAL_VS_SHIELD" in codes
    assert "CLEANSE_ALL_CC" in codes
    assert "UNVERIFIED_AS_LIVE_VN" in codes

    repaired_bundle, rep = verifier.verify_and_repair(
        chosen_items=items,
        runes=runes,
        ench=ench,
        spell="toc-bien",
        tactical_bundle=poisoned,
        summary=summary,
        report=sym_rep,
        planner=planner,
    )
    assert rep.passed is True
    assert rep.repaired is True
    assert "helen" not in repaired_bundle["fast_draft"].lower()
    assert "alice" not in repaired_bundle["explanation_text"].lower()


def test_v2_permutation_offline_and_warm_p95_latency():
    eng = ThaneEngine(ROOT)
    base_team = ["dyadia", "iggy", "kilgroth", "slimz", "veres"]
    base_resp = eng.advise(AdviceRequest(enemies=base_team, fast_draft=True, explain=True))
    rng = random.Random(123)
    for _ in range(3):
        perm = list(base_team)
        rng.shuffle(perm)
        r = eng.advise(AdviceRequest(enemies=perm, fast_draft=True, explain=True))
        assert [x.id for x in r.items] == [x.id for x in base_resp.items]
        assert r.tactic_fast_draft == base_resp.tactic_fast_draft

    # Offline socket block check
    orig_socket = socket.socket

    def _deny(*_a, **_k):
        raise OSError("Blocked network")

    socket.socket = _deny  # type: ignore[misc]
    try:
        r_off = eng.advise(AdviceRequest(enemies=["aleister", "grakk", "yue", "hayate", "zip"], fast_draft=True))
        assert len(r_off.items) == 6 and not r_off.constraint_violations
    finally:
        socket.socket = orig_socket  # type: ignore[misc]

    # Warm p95 < 1000 ms on holdout dev cases sample
    holdout = json.loads((ROOT / "evaluations" / "thane_holdout.json").read_text(encoding="utf-8"))
    _ = eng.advise(AdviceRequest(enemies=holdout["cases"][0]["enemies"], fast_draft=True, explain=True))
    times = []
    for c in holdout["cases"][:15]:
        t0 = time.perf_counter()
        resp = eng.advise(AdviceRequest(enemies=c["enemies"], fast_draft=True, explain=True))
        times.append((time.perf_counter() - t0) * 1000.0)
        assert not resp.constraint_violations
    times.sort()
    p95 = times[min(len(times) - 1, int(0.95 * len(times)))]
    assert p95 < 1000.0, f"Warm p95 too slow: {p95:.2f} ms (median={statistics.median(times):.2f} ms)"
