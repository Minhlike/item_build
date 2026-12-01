from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from item_build.engine.service import AdviceRequest, ThaneEngine
from item_build.engine.symbolic import RA_ITEM
from item_build.engine.tactical_planner import TacticalAction, tactical_action_issue


@pytest.fixture(scope="module")
def engine():
    return ThaneEngine(Path(__file__).resolve().parents[1])


@pytest.mark.parametrize(
    ("enemies", "suppressor"),
    [
        (("maloch", "nakroth", "aleister", "violet", "lumburr"), "aleister"),  # V4-25
        (("qi", "kriknak", "natalya", "hayate", "arum"), "arum"),  # V4-34
        (("arum", "lumburr", "maloch", "violet", "aleister"), "aleister"),
    ],
)
def test_suppression_and_heal_requirements_on_product_path(engine, enemies, suppressor):
    result = engine.advise(AdviceRequest(enemies=list(enemies), fast_draft=True, explain=True))
    assert not result.constraint_violations
    assert result.explanation["verifier"]["passed"]
    assert result.tactic_fast_draft.startswith("Mid")
    assert len(result.tactic_fast_draft.split()) <= 50
    plan = result.explanation["structured_tactical_plan"]
    actions = {action["kind"]: action for action in plan["actions"]}
    prevention = actions["prevent_suppression"]
    active = actions["peel_active_suppression"]
    assert suppressor in prevention["target_ids"] and suppressor in active["target_ids"]
    assert prevention["trigger_state"] == "before_suppression_cast"
    assert prevention["required_skill"] == "skill-1"
    assert active["trigger_state"] == "suppression_active"
    assert active["required_skill"] is None
    assert "trước khi" in prevention["full_clause"]
    assert "bồi sát thương" in active["full_clause"]
    assert any(
        r["hero_id"] == suppressor and r["skill_id"] == "skill-3" for r in plan["decision_evidence"]
    )
    items = [item.id for item in result.items]
    if RA_ITEM in items:
        assert actions["reduce_heal"]["available_after_slot"] == items.index(RA_ITEM) + 1
        assert not actions["reduce_heal"]["owned_now"]
    else:
        assert "reduce_heal" not in actions
        assert "Hỏa diệm" not in result.tactic_full
    if suppressor == "aleister" and "nakroth" in enemies:
        assert {"giap-gaia", "huan-chuong-troy"} & set(items[2:4])


def test_item_ownership_and_invalid_action_variants(engine):
    summary = engine.mgraph.summarize_team(["maloch", "arum", "natalya", "hayate", "lumburr"])
    report = engine.symbolic.infer(summary, engine.knowledge)
    order = [
        "dai-dia-mo-troi",
        "giay-kien-cuong",
        "huan-chuong-troy",
        "khien-that-truyen",
        RA_ITEM,
        "phu-chu-truong-sinh",
    ]
    for count in (0, 4, 5):
        purchased = order[:count]
        plan = engine.planner.plan(summary, report, order, engine.knowledge, bought_items=purchased)
        actions = {row["kind"]: TacticalAction(**row) for row in plan["actions"]}
        heal = actions["reduce_heal"]
        assert heal.available_after_slot == 5
        assert heal.owned_now is (count == 5)
        assert ("hoàn thành món 5" in heal.full_clause) is (count < 5)
        assert tactical_action_issue(heal, summary, report, order, purchased) is None

    without_ra = [*order[:4], "khien-thanh-quang", order[-1]]
    plan = engine.planner.plan(summary, report, without_ra, engine.knowledge)
    assert all(row["kind"] != "reduce_heal" for row in plan["actions"])
    assert tactical_action_issue(heal, summary, report, without_ra, [])
    assert tactical_action_issue(heal, summary, report, order, order[:4])
    assert tactical_action_issue(
        replace(heal, required_item=None), summary, report, order, purchased
    )
    assert tactical_action_issue(replace(heal, conditions=()), summary, report, order, purchased)
    assert tactical_action_issue(
        replace(heal, target_ids=("hayate",)), summary, report, order, purchased
    )
    before = actions["prevent_suppression"]
    for broken in (
        replace(before, trigger_state="suppression_active"),
        replace(before, required_skill="skill-3"),
        replace(before, target_ids=("aleister",)),
        replace(before, target_ids=("natalya",)),
        replace(before, kind="interrupt_active_suppression"),
    ):
        assert tactical_action_issue(broken, summary, report, order, purchased)

    result = engine.advise(
        AdviceRequest(enemies=list(summary.enemy_ids), bought_items=order[:5], explain=True)
    )
    assert [item.id for item in result.items[:5]] == order[:5]
    action = next(
        row
        for row in result.explanation["structured_tactical_plan"]["actions"]
        if row["kind"] == "reduce_heal"
    )
    assert action["owned_now"] and action["available_after_slot"] == 5
    assert result.explanation["verifier"]["passed"]


def test_preventable_heal_depends_on_hp_contact_and_reachable_recipient(engine):
    graph = engine.mgraph
    single = graph.summarize_team(["taara"])
    lone = engine.symbolic.infer(single, engine.knowledge)
    assert lone.need_anti_heal_early
    assert lone.prevented_heal_hp >= 240
    distant = replace(single, heroes=(replace(single.heroes[0], ra_reachable="low"),))
    assert not engine.symbolic.infer(distant, engine.knowledge).need_anti_heal

    low = graph.summarize_team(["alice", "lumburr", "toro"])
    assert not engine.symbolic.infer(low, engine.knowledge).preventable_heals
    minor = graph.summarize_team(["ryoma", "butterfly"])
    minor_heroes = tuple(
        replace(
            hero,
            nodes=tuple(
                replace(node, formula={"unit": "hp", "base": 50})
                if node.effect_kind == "heal"
                else node
                for node in hero.nodes
            ),
        )
        for hero in minor.heroes
    )
    assert not engine.symbolic.infer(
        replace(minor, heroes=minor_heroes), engine.knowledge
    ).need_anti_heal
    recipients = graph.summarize_team(["helen", "taara"])
    team_heals = [
        h
        for h in engine.symbolic.infer(recipients, engine.knowledge).preventable_heals
        if h.node.hero_id == "helen" and h.node.subtype == "team_heal"
    ]
    assert team_heals
    assert {h.recipient_id for h in team_heals} == {"taara"}
    assert all(0 < h.prevented_hp < h.effective_heal_hp for h in team_heals)


def test_zone_lock_is_separate_from_cleanse_and_suppression(engine):
    summary = engine.mgraph.summarize_team(["omen", "roxie", "violet", "lumburr"])
    profiles = {hero.hero_id: hero for hero in summary.heroes}
    for hero, kind in (("omen", "zone_lock"), ("roxie", "forced_drag")):
        node = next(
            n for n in profiles[hero].nodes if n.skill_id == "skill-3" and n.cc_type == kind
        )
        assert node.cleanse_tenacity == "uncleansable_no_tenacity"
        assert hero not in summary.suppression_heroes
        assert hero not in summary.cleansable_cc_heroes


def test_paine_magic_damage_heal_keeps_trigger_and_candidate_evidence(engine):
    summary = engine.mgraph.summarize_team(["paine", "lumburr"])
    report = engine.symbolic.infer(summary, engine.knowledge)
    (heal,) = report.preventable_heals
    assert heal.node.skill_id == "skill-2"
    assert heal.node.trigger == "Paine nhận sát thương phép"
    assert heal.node.timing.duration_s == 5
    assert heal.node.evidence_layer != "LIVE_VN"
    assert heal.used_candidate_amount


def test_damage_bases_and_immunity_need_positive_skill_evidence(engine):
    graph = engine.mgraph
    violet_round = graph.get_hero_profile("thorne")
    purple = next(n for n in violet_round.nodes if n.raw_prop == "skill-2.empowered-purple-true")
    assert (purple.damage_type, purple.damage_basis) == ("true", "target_missing_hp")
    assert purple.evidence_layer != "LIVE_VN"
    assert "target_missing_hp" in violet_round.damage_bases
    assert graph.get_hero_profile("kriknak").damage_basis != "attack_scaled"
    assert "damage_immunity" not in graph.get_hero_profile("ngo-khong").defense_states
    assert "damage_immunity" in graph.get_hero_profile("richter").defense_states


@pytest.mark.parametrize("item", ["khien-huyen-thoai", "giap-thong-kho"])
def test_personal_item_ban_rejects_purchased_prefix(engine, item):
    with pytest.raises(ValueError, match="danh sách cấm"):
        engine.advise(
            AdviceRequest(
                enemies=["hayate"],
                bought_items=["dai-dia-mo-troi", "giay-kien-cuong", item],
            )
        )
