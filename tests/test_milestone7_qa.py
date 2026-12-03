from __future__ import annotations

import json
import random
import statistics
import time
from pathlib import Path

from item_build.engine.constraints import validate_build
from item_build.engine.service import AdviceRequest, ThaneEngine
from item_build.engine.v2_eval import _check_internal_rule_compliance, _load_dev_cases

ROOT = Path(__file__).resolve().parents[1]


def test_provenance_audit_honest_confidence():
    hm = json.loads((ROOT / "src" / "item_build" / "engine" / "data" / "hero_mechanisms_v2.json").read_text(encoding="utf-8"))
    for hid, rec in hm["heroes"].items():
        layer = rec["supplement_evidence_layer"]
        conf = rec["base_confidence"]
        assert layer != "LIVE_VN", f"{hid} supplement illegally labeled LIVE_VN"
        assert rec.get("inferred_fields"), f"{hid} missing inferred_fields provenance"
        if layer == "inference":
            assert conf <= 0.55, f"{hid} inferred confidence too high: {conf}"
        elif layer == "community_or_unverified":
            assert conf <= 0.65, f"{hid} community confidence too high: {conf}"
        else:
            assert conf <= 0.80

    eng = ThaneEngine(ROOT)
    # Zero-threat L1 hero must reflect honest inferred/unverified confidence in symbolic rules
    s = eng.mgraph.summarize_team(["yue", "dirak", "yorn", "florentino", "lumburr"])
    rep = eng.symbolic.infer(s, eng.knowledge)
    a2 = next(inf for inf in rep.inferences if inf.rule_id == "A2-magic-pressure")
    assert a2.confidence <= 0.60
    assert a2.evidence_layer in {"inference", "community_or_unverified"}


def test_principled_mr_by_slot4_rejects_low_dps_supports():
    eng = ThaneEngine(ROOT)
    # 2 low-damage magic supports (Helen + Zip or Alice + Zip) -> must NOT blindly force slot3-4 MR!
    for support_magic_team in (
        ["helen", "zip", "quillen", "ryoma", "violet"],
        ["krizzix", "nakroth", "violet", "zuka", "biron"],
        ["alice", "lumburr", "nakroth", "violet", "ryoma"],
    ):
        s = eng.mgraph.summarize_team(support_magic_team)
        rep = eng.symbolic.infer(s, eng.knowledge)
        assert rep.require_mr_by_slot4 is False, f"False MR trigger on {support_magic_team}: {rep.mr_rationale}"

    # Real AP carries (Yue, Dirak, Raz, Lauriel) with meaningful magic share -> must require slot 3-4 MR
    for ap_team in (
        ["elsu", "yue", "nakroth", "maloch", "lumburr"],
        ["dirak", "gildur", "zill", "wisp", "arthur"],
        ["ryoma", "nakroth", "violet", "raz", "lumburr"],
    ):
        s = eng.mgraph.summarize_team(ap_team)
        rep = eng.symbolic.infer(s, eng.knowledge)
        assert rep.require_mr_by_slot4 is True, f"Missed MR on {ap_team}: {rep.mr_rationale}"


def test_joint_optimization_topk_consistent_rerank():
    eng = ThaneEngine(ROOT)
    s = eng.mgraph.summarize_team(["dyadia", "iggy", "kilgroth", "slimz", "veres"])
    rep = eng.symbolic.infer(s, eng.knowledge)
    ret = eng.cbr.retrieve(s, top_k=4, exclude_enemy_sets={frozenset(s.enemy_ids)})
    cbr_c = eng.cbr.reuse_and_revise(ret, s, rep, eng.knowledge)

    out = eng.hybrid_opt.optimize(s, rep, cbr_c, eng.knowledge, max_candidates=52, joint_top_k=5)
    ranked = out["all_ranked"]
    assert len(ranked) >= 5
    # Verify ranked order strictly matches (not pareto_optimal, regret, -scalar_utility, items)
    for i in range(len(ranked) - 1):
        a, b = ranked[i], ranked[i + 1]
        assert (not a.pareto_optimal, a.regret, -a.scalar_utility, a.items) <= (
            not b.pareto_optimal,
            b.regret,
            -b.scalar_utility,
            b.items,
        )
    # Selected best build must match final runes/ench/spell legally
    assert not validate_build(list(out["best"].items), out["runes"], out["enchantments"], out["spell"], eng.knowledge)


def test_m7_randomized_50_lineups_fuzz_and_p95_under_1s():
    eng = ThaneEngine(ROOT)
    all_heroes = sorted(h for h in eng.knowledge.repo.groups["heroes"].keys() if h != "flowborn")
    rng = random.Random(20261130)

    # Warmup once
    _ = eng.advise(AdviceRequest(enemies=all_heroes[:5], fast_draft=True, explain=True))

    latencies: list[float] = []
    for idx in range(50):
        k_size = rng.choice([1, 2, 3, 4, 5, 5, 5])
        team = rng.sample(all_heroes, k_size)
        t0 = time.perf_counter()
        resp = eng.advise(AdviceRequest(enemies=team, fast_draft=True, explain=True))
        latencies.append((time.perf_counter() - t0) * 1000.0)

        items = [it.id for it in resp.items]
        assert not resp.constraint_violations, f"Fuzz #{idx} {team}: {resp.constraint_violations}"
        assert len(resp.tactic_fast_draft.split()) <= 50, f"Fuzz #{idx} >50 words"
        assert resp.tactic_fast_draft.endswith("."), f"Fuzz #{idx} truncated"
        exp = resp.explanation or {}
        assert exp.get("verifier", {}).get("passed") is True, f"Fuzz #{idx} verifier failed: {exp.get('verifier')}"
        if resp.missing_enemy_slots > 0:
            assert any(f"thiếu {resp.missing_enemy_slots}" in u.lower() for u in exp.get("uncertainty_notes", []))
            assert f"thiếu {resp.missing_enemy_slots}" in exp.get("explanation_text", "").lower()
        assert len(items) == 6

    latencies.sort()
    p95 = latencies[int(0.95 * len(latencies))]
    assert p95 < 1000.0, f"Randomized 50-case p95 exceeded 1s: {p95:.2f} ms (median={statistics.median(latencies):.2f} ms)"


def test_v2_eval_naming_clean_no_mechanism_accuracy_claim():
    # Ensure v2_eval module exposes internal rule compliance naming transparently
    cases = _load_dev_cases(ROOT)
    assert len(cases) == 66
    assert callable(_check_internal_rule_compliance)
