from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Literal

from .knowledge import LAYER_CONFIDENCE_WEIGHT, KnowledgeAdapter, resolve_engine_data_path
from .threat import THREAT_AXES, TeamThreatEncoding, _clamp01, encode_team_threat

DamageType = Literal["physical", "magic", "true", "none", "unknown"]
DamageBasis = Literal[
    "fixed",
    "attack_scaled",
    "caster_hp",
    "target_max_hp",
    "target_current_hp",
    "target_missing_hp",
    "mixed",
    "none",
    "unknown",
]
CCType = Literal[
    "none",
    "soft_cc",
    "stun",
    "freeze",
    "taunt",
    "displacement_knockup",
    "suppression",
    "trap_unverified",
    "unknown",
]
CleansePolicy = Literal[
    "cleansable_and_tenacity",
    "tenacity_partial",
    "uncleansable_no_tenacity",
    "unverified",
    "not_applicable",
]
ConcealmentType = Literal[
    "none",
    "true_stealth",
    "camouflage",
    "untargetable",
    "cc_immunity",
    "mixed",
    "unknown",
]
SustainType = Literal[
    "none",
    "minor_heal",
    "self_heal",
    "ally_heal",
    "team_heal",
    "self_shield",
    "ally_shield",
    "team_shield",
    "mana_shield",
    "mixed",
]

_SUPPRESSION_HEROES = {"aleister", "arum"}
_CAMOUFLAGE_HEROES = {"elsu", "krizzix"}
_TRUE_STEALTH_HEROES = {"kaine", "ngo-khong", "quillen", "sinestrea"}


@dataclass(frozen=True)
class MechanismTiming:
    duration_s: float | None = None
    cooldown_s: float | None = None
    interval_s: float | None = None
    notes: str | None = None


@dataclass(frozen=True)
class MechanismNode:
    """Typed skill/passive mechanism node (never coerces unknown values to zero)."""

    hero_id: str
    skill_id: str
    mechanism_id: str
    damage_type: DamageType = "unknown"
    damage_basis: DamageBasis = "unknown"
    trigger: str = "unknown"
    target_scope: str = "unknown"
    timing: MechanismTiming = field(default_factory=MechanismTiming)
    cc_type: CCType = "none"
    cleanse_tenacity: CleansePolicy = "not_applicable"
    concealment_defense: ConcealmentType = "none"
    sustain_type: SustainType = "none"
    power_phase: str = "unknown"
    source: str = ""
    version_tag: str = "vn-2026-11-26"
    evidence_layer: str = "unknown"
    confidence: float = 0.0
    unknown_fields: tuple[str, ...] = ()
    detail: str = ""


@dataclass(frozen=True)
class HeroMechanismProfile:
    hero_id: str
    name: str
    nodes: tuple[MechanismNode, ...]
    damage_types: tuple[str, ...]
    damage_basis: str
    combat_style: str
    cc_types: tuple[str, ...]
    cleanse_tenacity: str
    concealment_defense: str
    sustain_type: str
    sustain_tier: str
    ra_reachable: str
    attack_speed_dependent: str
    crit_user: bool
    dive_threat: bool
    anti_heal_user: bool
    power_phase: str
    counterplay_hint: str
    escalated_layers: tuple[str, ...]
    unknown_fields: tuple[str, ...]
    evidence_layer: str
    confidence: float
    is_magic_carry: bool = False
    supplement_layer: str = "inference"
    note: str | None = None


@dataclass(frozen=True)
class TeamMechanismSummary:
    enemy_ids: tuple[str, ...]
    ally_ids: tuple[str, ...]
    fed_enemies: tuple[str, ...]
    missing_enemy_slots: int
    game_phase: str | None
    match_state: str | None
    heroes: tuple[HeroMechanismProfile, ...]
    base_threat: TeamThreatEncoding
    enhanced_threat: TeamThreatEncoding
    # Structured mechanism aggregates for Symbolic Inference & Optimizer
    physical_pressure: float
    magic_pressure: float
    magic_damage_share: float
    magic_carry_ids: tuple[str, ...]
    magic_burst_pressure: float
    magic_poke_pressure: float
    fixed_true_pressure: float
    hp_true_pressure: float
    real_heal_pressure: float
    heavy_healer_ids: tuple[str, ...]
    shield_pressure: float
    shield_hero_ids: tuple[str, ...]
    ra_applicability: float
    cleansable_cc_pressure: float
    cleansable_cc_heroes: tuple[str, ...]
    suppression_heroes: tuple[str, ...]
    displacement_heroes: tuple[str, ...]
    true_stealth_heroes: tuple[str, ...]
    camouflage_heroes: tuple[str, ...]
    untargetable_heroes: tuple[str, ...]
    as_dependent_carries: tuple[str, ...]
    ability_caster_carries: tuple[str, ...]
    crit_pressure: float
    early_pressure: float
    late_pressure: float


def _normalize_scope(raw_target: str | None) -> str:
    if not raw_target:
        return "unknown"
    t = raw_target.lower()
    if "ally" in t or "allies" in t or "teammate" in t:
        return "team_allies" if "nearby" in t or "all" in t else "ally"
    if "self" in t:
        return "self"
    if "affected" in t or "nearby" in t or "area" in t:
        return "aoe_enemies"
    if "target" in t or "enemy" in t or "enemies" in t:
        return "single_enemy"
    return raw_target


def _infer_damage_basis_from_claim(val: dict[str, Any], detail: str) -> DamageBasis:
    basis = str(val.get("basis", ""))
    formula = val.get("formula") if isinstance(val.get("formula"), dict) else {}
    terms = formula.get("terms", []) if isinstance(formula, dict) else []
    term_bases = {str(t.get("basis", "")) for t in terms if isinstance(t, dict)}
    combined = f"{basis} {' '.join(term_bases)} {detail}".lower()
    if "target_max_hp" in combined or "máu tối đa" in combined:
        return "target_max_hp"
    if "target_missing_hp" in combined or "máu đã mất" in combined:
        return "target_missing_hp"
    if "target_current_hp" in combined or "máu hiện tại" in combined:
        return "target_current_hp"
    if "caster_max_hp" in combined or "máu bản thân" in combined:
        return "caster_hp"
    if "cố định" in combined:
        return "fixed"
    if term_bases & {"ad", "bonus_ad", "unspecified_ad", "ap"}:
        return "attack_scaled"
    return "unknown"


class MechanismKnowledgeGraph:
    """Typed skill/passive knowledge graph with L1 -> L2 -> L3 escalation."""

    def __init__(self, knowledge: KnowledgeAdapter):
        self.knowledge = knowledge
        raw = json.loads(resolve_engine_data_path("hero_mechanisms_v2.json").read_text(encoding="utf-8"))
        self._priors: dict[str, dict[str, Any]] = raw.get("heroes", {})
        self._profile_cache: dict[str, HeroMechanismProfile] = {}

    def _extract_claim_nodes(
        self,
        hero_id: str,
        prop: str,
        val: dict[str, Any],
        layer: str,
        sources: list[str],
        source_tier: str,
    ) -> MechanismNode:
        skill_id = prop.split(".", 1)[0]
        effect = str(val.get("effect", ""))
        dtype_raw = val.get("damage_type")
        dtype: DamageType = dtype_raw if dtype_raw in {"physical", "magic", "true"} else "unknown"
        detail = f"{val.get('trigger', '')} {val.get('detail', '')}".strip()
        dmg_basis = _infer_damage_basis_from_claim(val, detail) if dtype != "unknown" else "unknown"

        timing_raw = val.get("timing") if isinstance(val.get("timing"), dict) else {}
        cd_raw = timing_raw.get("cooldown_s")
        cd_val = cd_raw.get("base") if isinstance(cd_raw, dict) else cd_raw
        timing = MechanismTiming(
            duration_s=float(timing_raw["duration_s"]) if isinstance(timing_raw.get("duration_s"), (int, float)) else None,
            cooldown_s=float(cd_val) if isinstance(cd_val, (int, float)) else None,
            interval_s=float(timing_raw["interval_s"]) if isinstance(timing_raw.get("interval_s"), (int, float)) else None,
        )

        # Typed CC classification
        cc_type: CCType = "none"
        cleanse: CleansePolicy = "not_applicable"
        low_detail = detail.lower()
        if effect == "hard_cc":
            if hero_id in _SUPPRESSION_HEROES and skill_id == "skill-3":
                cc_type = "suppression"
                cleanse = "uncleansable_no_tenacity"
            elif re.search(r"giam|không thể chọn", low_detail) and hero_id == "baldum":
                cc_type = "trap_unverified"
                cleanse = "unverified"
            elif re.search(r"hất|đẩy|kéo", low_detail):
                cc_type = "displacement_knockup"
                cleanse = "tenacity_partial"
            elif re.search(r"đóng băng", low_detail):
                cc_type = "freeze"
                cleanse = "cleansable_and_tenacity"
            elif re.search(r"khiêu khích", low_detail):
                cc_type = "taunt"
                cleanse = "cleansable_and_tenacity"
            else:
                cc_type = "stun"
                cleanse = "cleansable_and_tenacity"
        elif effect == "soft_cc":
            cc_type = "soft_cc"
            cleanse = "cleansable_and_tenacity"

        # Strict separation: true_stealth vs camouflage vs untargetable vs cc_immunity
        conceal: ConcealmentType = "none"
        if effect == "camouflage" or (hero_id in _CAMOUFLAGE_HEROES and "ngụy trang" in low_detail):
            conceal = "camouflage"
        elif effect == "stealth" or (hero_id in _TRUE_STEALTH_HEROES and "tàng hình" in low_detail):
            conceal = "true_stealth"
        elif effect == "untargetable":
            conceal = "untargetable"
        elif effect == "cc_immunity":
            conceal = "cc_immunity"

        # Strict separation: heal (self vs ally/team) vs shield
        sustain: SustainType = "none"
        scope = _normalize_scope(val.get("target"))
        if effect == "heal":
            if scope in {"ally", "team_allies"} or "đồng minh" in low_detail:
                sustain = "team_heal" if "nhiều" in low_detail or "cả hai" in low_detail or "vùng" in low_detail else "ally_heal"
            else:
                sustain = "self_heal"
        elif effect == "shield":
            sustain = "team_shield" if scope == "team_allies" else ("ally_shield" if scope == "ally" else "self_shield")
        elif effect == "resource" and "năng lượng chặn" in low_detail:
            sustain = "mana_shield"

        unknowns: list[str] = []
        if dtype == "unknown" and effect in {"damage", "empowered_attack", "special"}:
            unknowns.append("damage_type")
        if timing.duration_s is None and cc_type != "none":
            unknowns.append("cc_duration_s")
        if timing.cooldown_s is None:
            unknowns.append("cooldown_s")

        return MechanismNode(
            hero_id=hero_id,
            skill_id=skill_id,
            mechanism_id=f"{hero_id}:{prop}",
            damage_type=dtype,
            damage_basis=dmg_basis,
            trigger=str(val.get("trigger") or "unknown"),
            target_scope=scope,
            timing=timing,
            cc_type=cc_type,
            cleanse_tenacity=cleanse,
            concealment_defense=conceal,
            sustain_type=sustain,
            power_phase="unknown",
            source=f"{source_tier}:{','.join(sources) if sources else prop}",
            version_tag=self.knowledge.patch_id,
            evidence_layer=layer,
            confidence=LAYER_CONFIDENCE_WEIGHT.get(layer, 0.55),
            unknown_fields=tuple(unknowns),
            detail=detail,
        )

    def get_hero_profile(self, hero_id: str) -> HeroMechanismProfile:
        if hero_id in self._profile_cache:
            return self._profile_cache[hero_id]

        l1 = self.knowledge.get_hero_l1(hero_id)
        prior = self._priors.get(hero_id, {})
        escalated_layers: list[str] = ["L1"]

        nodes_by_id: dict[str, MechanismNode] = {}
        counterplay_hint = ""

        def _ingest_pack(pack: dict[str, Any], tier_label: str) -> None:
            nonlocal counterplay_hint
            for prop, fact in pack.get("live", {}).items():
                val = fact.get("value") if isinstance(fact, dict) else None
                if isinstance(val, dict):
                    node = self._extract_claim_nodes(
                        hero_id, prop, val, "LIVE_VN", list(fact.get("evidence", [])), tier_label
                    )
                    nodes_by_id[node.mechanism_id] = node
            for prop, claims in pack.get("candidates", {}).items():
                if not isinstance(claims, list):
                    continue
                for cl in claims:
                    val = cl.get("value")
                    if prop.startswith("tactics.counterplay") and isinstance(val, str) and not counterplay_hint:
                        counterplay_hint = val
                    elif isinstance(val, dict):
                        mid = f"{hero_id}:{prop}"
                        if mid not in nodes_by_id:
                            nodes_by_id[mid] = self._extract_claim_nodes(
                                hero_id,
                                prop,
                                val,
                                cl.get("evidence_layer", "community_or_unverified"),
                                list(cl.get("evidence", [])),
                                tier_label,
                            )

        _ingest_pack(l1, "L1")

        # Escalate to L2/L3 when L1 lacks live stats, damage types, or uses opaque "special" nodes
        needs_escalation = (
            not l1.get("live")
            or all(n.damage_type == "unknown" for n in nodes_by_id.values())
            or any(n.unknown_fields for n in nodes_by_id.values())
        )
        if needs_escalation:
            l2 = self.knowledge.get_hero_l2(hero_id)
            if l2 is not None:
                escalated_layers.append("L2")
                _ingest_pack(l2, "L2")
            still_missing_dt = not any(n.damage_type in {"physical", "magic", "true"} for n in nodes_by_id.values())
            if still_missing_dt:
                l3 = self.knowledge.get_hero_canonical(hero_id)
                if l3 is not None:
                    escalated_layers.append("L3")
                    for prop, claims in l3.get("facts", {}).items():
                        if not isinstance(claims, list):
                            continue
                        for cl in claims:
                            val = cl.get("value")
                            if prop.startswith("tactics.counterplay") and isinstance(val, str) and not counterplay_hint:
                                counterplay_hint = val
                            elif isinstance(val, dict):
                                mid = f"{hero_id}:{prop}"
                                if mid not in nodes_by_id:
                                    nodes_by_id[mid] = self._extract_claim_nodes(
                                        hero_id,
                                        prop,
                                        val,
                                        "community_or_unverified",
                                        list(cl.get("evidence", [])),
                                        "L3",
                                    )

        # Add structured V2 mechanism supplement node with honest audited provenance/confidence
        if prior:
            escalated_layers.append("MG_V2")
            cc_list = tuple(prior.get("cc_types", ["none"]))
            primary_cc = cc_list[0] if cc_list else "none"
            supp_layer = str(prior.get("supplement_evidence_layer", prior.get("evidence_layer", "inference")))
            supp_conf = float(prior.get("base_confidence", LAYER_CONFIDENCE_WEIGHT.get(supp_layer, 0.52)))
            nodes_by_id[f"{hero_id}:v2.core-profile"] = MechanismNode(
                hero_id=hero_id,
                skill_id="kit",
                mechanism_id=f"{hero_id}:v2.core-profile",
                damage_type=prior.get("damage_types", ["unknown"])[0],
                damage_basis=prior.get("damage_basis", "unknown"),
                trigger="Hoạt động bộ chiêu chuẩn theo hồ sơ kỹ năng",
                target_scope="aoe_enemies",
                timing=MechanismTiming(notes=prior.get("note")),
                cc_type=primary_cc,  # type: ignore[arg-type]
                cleanse_tenacity=prior.get("cleanse_tenacity", "not_applicable"),  # type: ignore[arg-type]
                concealment_defense=prior.get("concealment_defense", "none"),  # type: ignore[arg-type]
                sustain_type=prior.get("sustain_type", "none"),  # type: ignore[arg-type]
                power_phase=prior.get("power_phase", "unknown"),
                source=prior.get("source", f"packs/heroes/{hero_id}.json"),
                version_tag=self.knowledge.patch_id,
                evidence_layer=supp_layer,
                confidence=round(supp_conf, 3),
                unknown_fields=tuple(prior.get("unknown_fields", [])),
                detail=prior.get("note", ""),
            )

        nodes = tuple(sorted(nodes_by_id.values(), key=lambda n: n.mechanism_id))
        # Aggregate conservative confidence (weighted toward supplement provenance rather than inflated L2 heuristics)
        supp_layer = str(prior.get("supplement_evidence_layer", prior.get("evidence_layer", "inference"))) if prior else "unknown"
        avg_conf = round(sum(n.confidence for n in nodes) / max(len(nodes), 1), 3)
        if prior and "base_confidence" in prior:
            avg_conf = round(min(avg_conf, float(prior["base_confidence"]) + 0.08), 3)
        profile = HeroMechanismProfile(
            hero_id=hero_id,
            name=l1["name"],
            nodes=nodes,
            damage_types=tuple(prior.get("damage_types", ["unknown"])),
            damage_basis=str(prior.get("damage_basis", "unknown")),
            combat_style=str(prior.get("combat_style", "unknown")),
            cc_types=tuple(prior.get("cc_types", ["none"])),
            cleanse_tenacity=str(prior.get("cleanse_tenacity", "not_applicable")),
            concealment_defense=str(prior.get("concealment_defense", "none")),
            sustain_type=str(prior.get("sustain_type", "none")),
            sustain_tier=str(prior.get("sustain_tier", "none")),
            ra_reachable=str(prior.get("ra_reachable", "medium")),
            attack_speed_dependent=str(prior.get("attack_speed_dependent", "unknown")),
            crit_user=bool(prior.get("crit_user", False)),
            dive_threat=bool(prior.get("dive_threat", False)),
            anti_heal_user=bool(prior.get("anti_heal_user", False)),
            power_phase=str(prior.get("power_phase", "unknown")),
            counterplay_hint=counterplay_hint,
            escalated_layers=tuple(escalated_layers),
            unknown_fields=tuple(l1.get("unknown", [])),
            evidence_layer=supp_layer,
            confidence=avg_conf,
            is_magic_carry=bool(prior.get("is_magic_carry", False)),
            supplement_layer=supp_layer,
            note=prior.get("note"),
        )
        self._profile_cache[hero_id] = profile
        return profile

    def summarize_team(
        self,
        enemy_ids: list[str],
        *,
        allies: list[str] | None = None,
        fed_enemies: list[str] | None = None,
        game_phase: str | None = None,
        match_state: str | None = None,
    ) -> TeamMechanismSummary:
        base_threat = encode_team_threat(
            enemy_ids,
            self.knowledge,
            fed_enemies=fed_enemies or (),
            allies=allies or (),
            game_phase=game_phase,
            match_state=match_state,
        )
        # Canonicalize order internally for strict permutation invariance, while keeping input IDs clean
        ordered_ids = tuple(sorted(enemy_ids))
        fed_set = set(fed_enemies or [])
        profiles = tuple(self.get_hero_profile(hid) for hid in ordered_ids)

        phys_sum = magic_sum = fixed_true_sum = hp_true_sum = 0.0
        magic_burst = magic_poke = crit_sum = 0.0
        magic_carries: list[str] = []
        real_heal_sum = shield_sum = 0.0
        cleansable_cc_sum = suppress_score = 0.0
        heavy_healers: list[str] = []
        ra_weighted_sum = 0.0
        shield_heroes: list[str] = []
        cleansable_cc_heroes: list[str] = []
        suppression_heroes: list[str] = []
        displacement_heroes: list[str] = []
        true_stealth_heroes: list[str] = []
        camouflage_heroes: list[str] = []
        untargetable_heroes: list[str] = []
        as_carries: list[str] = []
        ability_carries: list[str] = []

        # Build calibrated enhanced V1 threat profiles so Simulator reflects L1->L2->L3 fixes
        enhanced_hero_profiles = []
        base_by_id = {p.hero_id: p for p in base_threat.heroes}
        for prof in profiles:
            w = 1.45 if prof.hero_id in fed_set else 1.0
            base_p = base_by_id[prof.hero_id]
            sc = dict(base_p.scores)

            # 1. Damage types recovery (fixes zero-threat yue, dirak, yorn, bijan, billow, lumburr)
            if "physical" in prof.damage_types:
                floor_p = 0.52 if prof.attack_speed_dependent == "yes" or prof.combat_style == "burst" else 0.34
                sc["physical"] = max(sc["physical"], floor_p)
                phys_sum += max(sc["physical"], 0.45) * w
            if "magic" in prof.damage_types:
                if prof.is_magic_carry:
                    floor_m = 0.65 if prof.combat_style in {"burst", "poke_burst", "poke", "sustained"} else 0.45
                    magic_carries.append(prof.hero_id)
                else:
                    floor_m = 0.28
                if len(prof.damage_types) >= 2 and prof.damage_types[0] != "magic" and not prof.is_magic_carry:
                    floor_m = 0.28
                sc["magic"] = max(sc["magic"], floor_m)
                m_val = (max(sc["magic"], floor_m) if prof.is_magic_carry else min(0.35, max(sc["magic"], floor_m))) * w
                magic_sum += m_val
                if prof.is_magic_carry and prof.combat_style in {"burst", "poke_burst"}:
                    sc["burst"] = max(sc["burst"], 0.68 if prof.combat_style == "burst" else 0.52)
                    magic_burst = max(magic_burst, m_val * (1.0 if prof.combat_style == "burst" else 0.78))
                if prof.is_magic_carry and prof.combat_style in {"poke", "poke_burst"}:
                    sc["poke"] = max(sc["poke"], 0.65 if prof.combat_style == "poke" else 0.50)
                    magic_poke = max(magic_poke, m_val * (1.0 if prof.combat_style == "poke" else 0.80))

            if "true" in prof.damage_types:
                if prof.damage_basis in {"target_max_hp", "target_current_hp", "target_missing_hp"}:
                    sc["true_dmg"] = max(sc["true_dmg"], 0.55)
                    sc["hp_scaled"] = max(sc["hp_scaled"], 0.65)
                    hp_true_sum += 0.65 * w
                else:
                    sc["true_dmg"] = max(sc["true_dmg"], 0.55)
                    sc["fixed_dmg"] = max(sc["fixed_dmg"], 0.55)
                    # Hayate true damage is AD-scaled, NOT target %HP
                    if prof.hero_id == "hayate":
                        sc["hp_scaled"] = 0.0
                    fixed_true_sum += 0.55 * w

            # 2. Heal vs Shield separation (fixes H-17 veres/kilgroth/dyadia AND prevents ryoma/quillen/toro false positives)
            heal_tier_val = {"none": 0.0, "minor": 0.14, "moderate": 0.48, "heavy": 0.78}.get(prof.sustain_tier, 0.0)
            if prof.sustain_type in {"self_heal", "ally_heal", "team_heal", "minor_heal"}:
                if prof.sustain_tier == "minor":
                    sc["healing"] = min(sc["healing"], 0.22)
                else:
                    sc["healing"] = max(sc["healing"], heal_tier_val)
                real_heal_sum += heal_tier_val * w
                if prof.sustain_tier in {"moderate", "heavy"}:
                    heavy_healers.append(prof.hero_id)
                    reach_w = {"high": 1.0, "medium": 0.75, "low": 0.25}.get(prof.ra_reachable, 0.5)
                    ra_weighted_sum += heal_tier_val * reach_w * w
            elif prof.sustain_type in {"self_shield", "ally_shield", "team_shield", "mana_shield"}:
                sc["healing"] = min(sc["healing"], 0.12)  # NEVER treat shields as healable by Ra!
                sh_val = {"none": 0.0, "minor": 0.22, "moderate": 0.52, "heavy": 0.80}.get(prof.sustain_tier, 0.30)
                sc["shielding"] = max(sc["shielding"], sh_val)
                shield_sum += sh_val * w
                if prof.sustain_tier in {"moderate", "heavy"}:
                    shield_heroes.append(prof.hero_id)

            # 3. CC separation: Suppression (uncleansable) vs Cleansable CC vs Displacement
            has_cleansable = any(c in {"stun", "freeze", "taunt"} for c in prof.cc_types)
            has_disp = "displacement_knockup" in prof.cc_types
            has_supp = "suppression" in prof.cc_types
            if has_supp:
                suppression_heroes.append(prof.hero_id)
                suppress_score += 0.85 * w
                sc["hard_cc"] = max(sc["hard_cc"], 0.55)
            elif has_cleansable or has_disp:
                cc_w = 0.52 if has_cleansable else 0.36
                if prof.hero_id in {"grakk", "dieu-thuyen", "gildur", "azzenka", "bonnie", "mina", "qi", "teemee", "veera"}:
                    cc_w = max(cc_w, 0.58)
                sc["hard_cc"] = max(sc["hard_cc"], cc_w)
                cleansable_cc_sum += cc_w * w
                if has_cleansable or prof.hero_id in {"grakk", "ybneth", "baldum"}:
                    cleansable_cc_heroes.append(prof.hero_id)
                if has_disp:
                    displacement_heroes.append(prof.hero_id)

            # 4. Concealment strict separation: true_stealth != camouflage != untargetable != cc_immunity
            if prof.concealment_defense == "true_stealth":
                sc["stealth"] = max(sc["stealth"], 0.80)
                sc["carry_access"] = max(sc["carry_access"], 0.72)
                true_stealth_heroes.append(prof.hero_id)
            elif prof.concealment_defense == "camouflage":
                sc["stealth"] = 0.0  # Elsu/Krizzix camouflage is NOT true-stealth assassination ambush!
                camouflage_heroes.append(prof.hero_id)
            elif prof.concealment_defense == "untargetable":
                sc["stealth"] = 0.0
                untargetable_heroes.append(prof.hero_id)
                sc["dive"] = max(sc["dive"], 0.55)
                sc["cc_immunity"] = max(sc["cc_immunity"], 0.45)

            # 5. AS dependency vs Ability dependency
            if prof.attack_speed_dependent == "yes":
                sc["attack_freq"] = max(sc["attack_freq"], 0.72)
                as_carries.append(prof.hero_id)
            elif prof.combat_style in {"burst", "poke", "poke_burst"} and "magic" in prof.damage_types:
                ability_carries.append(prof.hero_id)
            if prof.crit_user:
                sc["crit"] = max(sc["crit"], 0.45)
                crit_sum += sc["crit"] * w
            if prof.dive_threat:
                sc["dive"] = max(sc["dive"], 0.58)
            if prof.anti_heal_user:
                sc["anti_healing"] = max(sc["anti_healing"], 0.65)

            enhanced_hero_profiles.append(
                type(base_p)(
                    hero_id=base_p.hero_id,
                    name=base_p.name,
                    scores={k: round(_clamp01(v), 4) for k, v in sc.items()},
                    data_uncertainty=base_p.data_uncertainty,
                    evidence_breakdown=base_p.evidence_breakdown,
                    notes=base_p.notes,
                )
            )

        # Aggregate enhanced TeamThreatEncoding cleanly
        axis_sum: dict[str, float] = {a: 0.0 for a in THREAT_AXES}
        axis_max: dict[str, float] = {a: 0.0 for a in THREAT_AXES}
        for ep in enhanced_hero_profiles:
            weight = 1.45 if ep.hero_id in fed_set else 1.0
            for axis, val in ep.scores.items():
                axis_sum[axis] += val * weight
                axis_max[axis] = max(axis_max[axis], min(1.0, val * weight))

        # Recompute key interaction signals accurately from mechanism-typed profiles
        cc_burst = _clamp01(0.55 * min(1.0, axis_max["hard_cc"]) + 0.45 * min(1.0, axis_max["burst"]))
        heal_amp = _clamp01((real_heal_sum - 0.35) / 1.1) if heavy_healers else 0.0
        stealth_pressure = _clamp01(0.85 if true_stealth_heroes else 0.0)
        shield_no_heal = (
            _clamp01(shield_sum / max(shield_sum + real_heal_sum, 0.25))
            if shield_sum > 0.25 and real_heal_sum < 0.45
            else 0.0
        )
        enhanced_interactions = {
            **base_threat.interactions,
            "cc_burst_synergy": round(cc_burst, 4),
            "heal_amp_synergy": round(heal_amp, 4),
            "stealth_ambush_pressure": round(stealth_pressure, 4),
            "shield_without_heal_ratio": round(shield_no_heal, 4),
            "cleansable_cc_chain": round(_clamp01(cleansable_cc_sum / 1.8), 4),
            "suppression_present": 1.0 if suppression_heroes else 0.0,
            "ra_applicability": round(_clamp01(ra_weighted_sum / max(real_heal_sum, 0.25)), 4) if heavy_healers else 0.0,
        }

        axis_top2 = {
            a: round(sum(sorted((ep.scores[a] for ep in enhanced_hero_profiles), reverse=True)[:2]) / max(min(len(enhanced_hero_profiles), 2), 1), 4)
            for a in THREAT_AXES
        }
        enhanced_threat = TeamThreatEncoding(
            enemy_ids=tuple(base_threat.enemy_ids),
            heroes=tuple(enhanced_hero_profiles),
            fed_enemies=tuple(base_threat.fed_enemies),
            allies=tuple(base_threat.allies),
            game_phase=base_threat.game_phase,
            match_state=base_threat.match_state,
            missing_enemy_slots=base_threat.missing_enemy_slots,
            axis_sum={k: round(v, 4) for k, v in axis_sum.items()},
            axis_max={k: round(v, 4) for k, v in axis_max.items()},
            axis_top2_mean=axis_top2,
            interactions=enhanced_interactions,
            matched_team_threats=base_threat.matched_team_threats,
            team_uncertainty=base_threat.team_uncertainty,
            context_flags=base_threat.context_flags,
        )

        early_p = round(_clamp01(sum(1 for p in profiles if "early" in p.power_phase) / max(len(profiles), 1)), 4)
        late_p = round(_clamp01(sum(1 for p in profiles if "late" in p.power_phase) / max(len(profiles), 1)), 4)

        total_dmg_pressure = max(phys_sum + magic_sum + fixed_true_sum + hp_true_sum, 1e-6)
        magic_share = round(magic_sum / total_dmg_pressure, 4)

        return TeamMechanismSummary(
            enemy_ids=tuple(enemy_ids),
            ally_ids=tuple(allies or ()),
            fed_enemies=tuple(fed_enemies or ()),
            missing_enemy_slots=max(0, 5 - len(enemy_ids)),
            game_phase=game_phase,
            match_state=match_state,
            heroes=profiles,
            base_threat=base_threat,
            enhanced_threat=enhanced_threat,
            physical_pressure=round(phys_sum, 4),
            magic_pressure=round(magic_sum, 4),
            magic_damage_share=magic_share,
            magic_carry_ids=tuple(magic_carries),
            magic_burst_pressure=round(magic_burst, 4),
            magic_poke_pressure=round(magic_poke, 4),
            fixed_true_pressure=round(fixed_true_sum, 4),
            hp_true_pressure=round(hp_true_sum, 4),
            real_heal_pressure=round(real_heal_sum, 4),
            heavy_healer_ids=tuple(heavy_healers),
            shield_pressure=round(shield_sum, 4),
            shield_hero_ids=tuple(shield_heroes),
            ra_applicability=round(enhanced_interactions["ra_applicability"], 4),
            cleansable_cc_pressure=round(cleansable_cc_sum, 4),
            cleansable_cc_heroes=tuple(cleansable_cc_heroes),
            suppression_heroes=tuple(suppression_heroes),
            displacement_heroes=tuple(displacement_heroes),
            true_stealth_heroes=tuple(true_stealth_heroes),
            camouflage_heroes=tuple(camouflage_heroes),
            untargetable_heroes=tuple(untargetable_heroes),
            as_dependent_carries=tuple(as_carries),
            ability_caster_carries=tuple(ability_carries),
            crit_pressure=round(crit_sum, 4),
            early_pressure=early_p,
            late_pressure=late_p,
        )
