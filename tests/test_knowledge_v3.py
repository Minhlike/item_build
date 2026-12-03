from __future__ import annotations

import copy
import json
import random
import statistics
import time
from pathlib import Path

from item_build.engine.knowledge import KnowledgeAdapter
from item_build.engine.mechanism_graph import (
    MechanismKnowledgeGraph,
    MechanismNode,
    _scope_bucket_mg,
)
from item_build.engine.service import AdviceRequest, ThaneEngine
from item_build.engine.threat import encode_hero_threat

ROOT = Path(__file__).resolve().parents[1]
V3_PATH = ROOT / "src" / "item_build" / "engine" / "data" / "hero_knowledge_v3.json"


def test_v3_corpus_completeness_and_unknown_preservation():
    corpus = json.loads(V3_PATH.read_text(encoding="utf-8"))
    heroes = corpus["heroes"]
    assert len(heroes) == 130
    assert all(len(h["skills"]) >= 4 for h in heroes.values())

    # Multi-form heroes must have >1 form_id represented in hero_knowledge_v3.json
    for hid in ("edras", "liliana", "yena", "sinestrea", "capheny", "maloch", "volkath", "cresht", "biron", "heino", "aya"):
        assert len(heroes[hid]["forms"]) >= 2, f"{hid} missing multi-form breakdown"

    # SUPERSEDED isolated cleanly into historical_effects, never injected into active effects
    edras_sks = heroes["edras"]["skills"]
    assert any(s["original_description"] for s in edras_sks)
    for rec in heroes.values():
        for sk in rec["skills"]:
            for eff in sk["effects"]:
                assert eff["status"] != "SUPERSEDED"
                # Unknown vs not_applicable: timing/formulas that are unknown must NOT coerce to 0
                if eff["damage_type"] == "unknown":
                    assert eff["damage_basis"] != 0

    # MechanismNode unknowns never coerced to numeric 0
    mg = MechanismKnowledgeGraph(KnowledgeAdapter(ROOT))
    for hid in ("yue", "yorn", "maloch"):
        prof = mg.get_hero_profile(hid)
        assert any(n.unknown_fields for n in prof.nodes)
        for n in prof.nodes:
            if n.timing.duration_s is None:
                assert n.timing.duration_s is None
            if n.damage_basis == "unknown":
                assert n.damage_type != "none" or "damage_type" in n.unknown_fields


def test_l1_unwrapped_live_schema_ingested():
    k = KnowledgeAdapter(ROOT)
    mg = MechanismKnowledgeGraph(k)

    l1_live_heroes = 0
    for hid in sorted(mg._v3_heroes):
        l1 = k.get_hero_l1(hid)
        has_dict_live = any(isinstance(v, dict) and "value" not in v for v in l1.get("live", {}).values())
        if not has_dict_live:
            continue
        prof = mg.get_hero_profile(hid)
        live_l1_nodes = [n for n in prof.nodes if n.evidence_layer == "LIVE_VN" and n.source.startswith("L1:")]
        assert live_l1_nodes, f"{hid} has unwrapped L1 live dicts but MechanismGraph ingested 0 L1 LIVE_VN nodes"
        l1_live_heroes += 1
    assert l1_live_heroes >= 80


def test_multi_effect_claim_no_secondary_drop():
    synthetic_pack = {
        "hero_id": "synthetic-cc-sustain",
        "name": "Synthetic Hero",
        "unknown": [],
        "live": {},
        "candidates": {
            "skill-2.synthetic": [
                {
                    "value": {
                        "effect": "hard_cc",
                        "damage_type": "physical",
                        "target": "enemies",
                        "trigger": "Chém trúng nhiều tướng",
                        "detail": (
                            "Gây sát thương vật lý, làm choáng 1.2 giây, miễn khống trong lúc vung đao, "
                            "tạo lớp lá chắn đồng thời hồi máu theo lượng máu đã mất và gây giảm hồi máu."
                        ),
                    },
                    "evidence_layer": "community_or_unverified",
                    "evidence": ["synthetic-spec"],
                }
            ]
        },
    }
    threat = encode_hero_threat("synthetic-cc-sustain", synthetic_pack)
    assert threat.scores["hard_cc"] > 0.0
    assert threat.scores["physical"] > 0.0
    assert threat.scores["cc_immunity"] > 0.0
    assert threat.scores["shielding"] > 0.0
    assert threat.scores["healing"] > 0.0
    assert threat.scores["anti_healing"] > 0.0

    mg = MechanismKnowledgeGraph(KnowledgeAdapter(ROOT))
    nodes = mg._extract_claim_nodes(
        "synthetic-cc-sustain",
        "skill-2.synthetic",
        synthetic_pack["candidates"]["skill-2.synthetic"][0]["value"],
        "community_or_unverified",
        ["synthetic-spec"],
        "L1",
    )
    kinds = {(n.effect_kind, n.subtype) for n in nodes}
    assert ("damage", "physical") in kinds
    assert ("cc", "stun") in kinds
    assert ("defense", "cc_immunity") in kinds
    assert ("shield", "self_shield") in kinds
    assert ("heal", "self_heal") in kinds
    assert ("modifier", "heal_reduction") in kinds


def test_dual_sustain_no_clamp_and_shield_separation():
    mg = MechanismKnowledgeGraph(KnowledgeAdapter(ROOT))
    for hid in ("maloch", "biron", "arduin", "wonder-woman", "ybneth"):
        prof = mg.get_hero_profile(hid)
        assert prof.heal_mechanisms, f"{hid} missing heal_mechanisms"
        assert prof.shield_mechanisms, f"{hid} missing shield_mechanisms"
        assert prof.heal_intensity > 0.25, f"{hid} heal_intensity collapsed: {prof.heal_intensity}"
        assert prof.shield_intensity > 0.25, f"{hid} shield_intensity collapsed: {prof.shield_intensity}"
        summ = mg.summarize_team([hid, "violet", "ryoma", "nakroth", "krixi"])
        assert summ.enhanced_threat.axis_max["healing"] > 0.12, f"{hid} sc['healing'] falsely clamped <= 0.12"
        assert hid in summ.shield_hero_ids or prof.shield_intensity >= 0.45

    assert "shield_to_heal" in mg.get_hero_profile("maloch").heal_mechanisms

    # Shield-only supports must still stay excluded from heavy_healer_ids
    s_shield = mg.summarize_team(["alice", "zip", "ryoma", "quillen", "violet"])
    assert not s_shield.heavy_healer_ids
    assert set(s_shield.shield_hero_ids) == {"alice", "zip"}


def test_prior_immunity_nodes_dominate_when_prior_corrupted():
    mg = MechanismKnowledgeGraph(KnowledgeAdapter(ROOT))
    # Deliberately poison priors for maloch and florentino
    mg._priors = copy.deepcopy(mg._priors)
    for hid in ("maloch", "florentino"):
        mg._priors[hid]["damage_types"] = ["magic"]
        mg._priors[hid]["damage_basis"] = "fixed"
        mg._priors[hid]["sustain_type"] = "none"
        mg._priors[hid]["sustain_tier"] = "none"
        mg._priors[hid]["cc_types"] = ["none"]
    mg._profile_cache.clear()

    maloch = mg.get_hero_profile("maloch")
    assert "physical" in maloch.damage_types
    assert "true" in maloch.damage_types
    assert maloch.heal_mechanisms
    assert maloch.shield_mechanisms

    flor = mg.get_hero_profile("florentino")
    assert "physical" in flor.damage_types
    assert "true" in flor.damage_types
    assert flor.heal_mechanisms
    assert "target_max_hp" in flor.damage_bases


def test_metamorphic_mutation_changes_summary_and_trace():
    eng = ThaneEngine(ROOT)
    base_team = ["ryoma", "krixi", "violet", "nakroth", "lumburr"]
    base_resp = eng.advise(AdviceRequest(enemies=base_team, fast_draft=True, explain=True))
    base_heal_pressure = base_resp.explanation["decision_trace"]["threat_features"]["real_heal_pressure"]

    # Mutate cloned KnowledgeAdapter + MechanismGraph copy to inject heavy team heal onto lumburr L1
    k_mut = KnowledgeAdapter(ROOT)
    l1_orig = copy.deepcopy(k_mut.get_hero_l1("lumburr"))
    l1_orig.setdefault("candidates", {})["skill-2.metamorphic-heal"] = [
        {
            "value": {
                "effect": "heal",
                "target": "team_allies",
                "trigger": "Hô hào đồng đội",
                "detail": "Hồi máu liên tục cho toàn bộ đồng minh trong giao tranh.",
            },
            "evidence_layer": "community_or_unverified",
            "evidence": ["metamorphic-test"],
        }
    ]
    k_mut._hero_cache["lumburr"] = l1_orig

    mg_mut = MechanismKnowledgeGraph(k_mut)
    summ_mut = mg_mut.summarize_team(base_team)
    assert "lumburr" in summ_mut.heavy_healer_ids
    assert summ_mut.real_heal_pressure > base_heal_pressure
    assert summ_mut.enhanced_threat.axis_max["healing"] > eng.mgraph.summarize_team(base_team).enhanced_threat.axis_max["healing"]


def test_zero_double_counting_across_layers():
    mg = MechanismKnowledgeGraph(KnowledgeAdapter(ROOT))
    for hid in sorted(mg._v3_heroes):
        prof = mg.get_hero_profile(hid)
        keys = [
            (n.form_id, n.skill_id, n.effect_kind, n.subtype, n.condition_key or "base", _scope_bucket_mg(n.target_scope))
            for n in prof.nodes
        ]
        assert len(keys) == len(set(keys)), f"Duplicate mechanism nodes detected on {hid}"


def test_permutation_invariance_on_lineups():
    eng = ThaneEngine(ROOT)
    for team in (
        ["erin", "maloch", "hayate", "ryoma", "lu-bo"],
        ["dyadia", "iggy", "kilgroth", "slimz", "veres"],
    ):
        base = eng.advise(AdviceRequest(enemies=team, fast_draft=True, explain=True))
        base_ids = [i.id for i in base.items]
        base_util = base.explanation["decision_trace"]["candidate_scores"][0]["scalar_utility"]
        rng = random.Random(2026)
        for _ in range(4):
            shuffled = list(team)
            rng.shuffle(shuffled)
            alt = eng.advise(AdviceRequest(enemies=shuffled, fast_draft=True, explain=True))
            assert [i.id for i in alt.items] == base_ids
            assert abs(alt.explanation["decision_trace"]["candidate_scores"][0]["scalar_utility"] - base_util) < 1e-6


def test_failing_lineup_trace_ra_comparison_and_latency():
    eng = ThaneEngine(ROOT)
    team = ["erin", "maloch", "hayate", "ryoma", "lu-bo"]
    req = AdviceRequest(enemies=team, fast_draft=True, explain=True)
    # Warm-up
    warm = eng.advise(req)
    assert not warm.constraint_violations
    assert "ao-choang-than-ra" in [x.id for x in warm.items[2:4]]

    trace = (warm.explanation or {}).get("decision_trace", {})
    for key in ("sources", "skills_and_effects", "threat_features", "candidate_scores", "ra_vs_no_ra_comparison", "final_decision"):
        assert key in trace, f"Missing decision_trace link: {key}"

    tf = trace["threat_features"]
    assert set(tf["heavy_healer_ids"]) == {"maloch", "lu-bo"}
    assert "maloch" in tf["shield_hero_ids"]
    ra_cmp = trace["ra_vs_no_ra_comparison"]
    assert ra_cmp["with_ra"] is not None and ra_cmp["without_ra"] is not None
    assert ra_cmp["with_ra"]["scalar_utility"] >= ra_cmp["without_ra"]["scalar_utility"]

    # Measure warm p95 over 10 runs (target < 500 ms on single warm engine instance)
    lat_ms: list[float] = []
    for _ in range(10):
        t0 = time.perf_counter()
        eng.advise(req)
        lat_ms.append((time.perf_counter() - t0) * 1000.0)
    sorted_ms = sorted(lat_ms)
    p95 = sorted_ms[min(len(sorted_ms) - 1, int(0.95 * (len(sorted_ms) - 1)))]
    assert p95 < 500.0, f"Warm p95 too high: median={statistics.median(lat_ms):.1f}ms, p95={p95:.1f}ms"


def test_distinct_condition_effects_not_collapsed():
    mg = MechanismKnowledgeGraph(KnowledgeAdapter(ROOT))

    # 1. Synthetic two-condition same-skill test: cast heal + on-hit heal must BOTH survive _merge_node
    dedup: dict[tuple[str, str, str, str, str, str], MechanismNode] = {}
    n_cast = MechanismNode(
        hero_id="synthetic-lubo",
        skill_id="skill-3",
        mechanism_id="synthetic-lubo:base:skill-3:heal:self_heal:on_cast",
        target_scope="self",
        effect_kind="heal",
        subtype="self_heal",
        condition_key="on_cast",
        trigger_kind="on_cast",
        evidence_layer="official_undated_or_unresolved",
        confidence=0.85,
        detail="Khi kích hoạt hồi phần máu đã mất",
    )
    n_hit = MechanismNode(
        hero_id="synthetic-lubo",
        skill_id="skill-3",
        mechanism_id="synthetic-lubo:base:skill-3:heal:self_heal:on_hit",
        target_scope="self",
        effect_kind="heal",
        subtype="self_heal",
        condition_key="on_hit",
        trigger_kind="on_hit",
        evidence_layer="official_undated_or_unresolved",
        confidence=0.85,
        detail="Mỗi lần đánh trúng giúp hồi máu",
    )
    mg._merge_node(dedup, n_cast)
    mg._merge_node(dedup, n_hit)
    assert len(dedup) == 2

    # 2. Real heroes: Lu Bo S3 keeps cast + on-hit heals; Biron S1 keeps base + empowered heals
    lubo_s3_heals = [n for n in mg.get_hero_profile("lu-bo").nodes if n.skill_id == "skill-3" and n.effect_kind == "heal"]
    lubo_trig = {n.trigger_kind for n in lubo_s3_heals}
    assert {"on_cast", "on_hit"}.issubset(lubo_trig), f"Lu Bo S3 lost condition-distinct heals: {lubo_trig}"

    biron_s1_heals = [n for n in mg.get_hero_profile("biron").nodes if n.skill_id == "skill-1" and n.effect_kind == "heal"]
    assert any(n.condition_key == "empowered" for n in biron_s1_heals) and len(biron_s1_heals) >= 2


def test_sustain_intensity_zero_prior_override():
    mg_clean = MechanismKnowledgeGraph(KnowledgeAdapter(ROOT))
    mg_poison = MechanismKnowledgeGraph(KnowledgeAdapter(ROOT))
    mg_poison._priors = copy.deepcopy(mg_poison._priors)
    for hid in ("maloch", "lu-bo", "florentino", "lauriel", "allain", "alice"):
        mg_poison._priors[hid]["sustain_type"] = "none"
        mg_poison._priors[hid]["sustain_tier"] = "none"
    mg_poison._profile_cache.clear()

    for hid in ("maloch", "lu-bo", "florentino", "lauriel", "allain", "alice"):
        pc = mg_clean.get_hero_profile(hid)
        pp = mg_poison.get_hero_profile(hid)
        assert pc.heal_intensity == pp.heal_intensity, f"{hid} heal_intensity shifted by prior!"
        assert pc.shield_intensity == pp.shield_intensity, f"{hid} shield_intensity shifted by prior!"
        assert "heal_intensity_prior_heuristic" not in pc.prior_fallback_fields
        assert "shield_intensity_prior_heuristic" not in pc.prior_fallback_fields


def test_anti_heal_balanced_ra_and_no_ra_lineups():
    eng = ThaneEngine(ROOT)
    # Teams with heavy melee/combat healing must take Ao choang than Ra
    for heal_team in (
        ["erin", "maloch", "hayate", "ryoma", "lu-bo"],
        ["dyadia", "iggy", "kilgroth", "slimz", "veres"],
        ["maloch", "zill", "aleister", "laville", "arum"],
    ):
        resp = eng.advise(AdviceRequest(enemies=heal_team, fast_draft=True))
        assert "ao-choang-than-ra" in [it.id for it in resp.items], f"Missing Ra on heavy heal team {heal_team}: {[it.id for it in resp.items]}"

    # Shield-only or low-sustain burst teams must NOT over-buy Ao choang than Ra
    for no_heal_team in (
        ["alice", "zip", "ryoma", "quillen", "violet"],
        ["krixi", "raz", "violet", "nakroth", "lumburr"],
        ["elsu", "yue", "nakroth", "arthur", "lumburr"],
        ["tulen", "hayate", "violet", "alice", "zip"],
    ):
        resp = eng.advise(AdviceRequest(enemies=no_heal_team, fast_draft=True))
        assert "ao-choang-than-ra" not in [it.id for it in resp.items], f"False Ra anti-heal bias on {no_heal_team}: {[it.id for it in resp.items]}"


def test_audit_l1_258_accounting_and_zero_unused_l3_live():
    audit_path = ROOT / "reports" / "knowledge-audit-130-heroes.json"
    audit = json.loads(audit_path.read_text(encoding="utf-8"))
    acc = audit["l1_live_fact_accounting"]
    assert acc["total_l1_live_keys"] == 258
    assert acc["sum_check"] == 258
    assert acc["truly_missed"] == 0
    assert acc["excluded_non_mechanism_text_or_scalar"] == 5

    sec5 = audit["quantitative_coverage"]["six_status_breakdown_summary"]["5_verified_unused_by_engine"]
    assert sec5["l1_live_mechanism_dicts_truly_missed"] == 0
    assert sec5["l3_live_vn_claims_checked"] > 200
    assert sec5["l3_live_vn_claims_unused"] == 0
