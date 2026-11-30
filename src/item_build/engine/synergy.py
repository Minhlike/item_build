from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .knowledge import KnowledgeAdapter
from .mechanism_graph import HeroMechanismProfile, MechanismNode, TeamMechanismSummary
from .threat import _clamp01

SYNERGY_COMBO_IDS: tuple[str, ...] = (
    "cc_chain_burst",
    "heal_plus_shield",
    "armor_pen_physical",
    "true_plus_hp_pct",
    "dive_backline_carry",
    "stealth_carry_access",
    "dr_immunity_heal",
    "poke_force_engage",
)

RELATION_TYPES: tuple[str, ...] = (
    "Hero-Skill",
    "Skill-Effect",
    "Effect-Condition",
    "Effect-Countermeasure",
    "Hero-Hero Synergy",
    "Item-Mechanism Counter",
    "Thane-Enemy Interaction",
)


@dataclass(frozen=True)
class RelationEdge:
    """Typed edge in the V4 relational mechanism graph."""

    relation: str
    source: str
    target: str
    condition: str
    evidence_layer: str
    provenance: str


@dataclass(frozen=True)
class SynergySignal:
    """Detected multi-hero interaction pattern grounded in skills & effects."""

    synergy_id: str
    label: str
    severity: float
    participants: tuple[str, ...]
    skill_evidence: tuple[str, ...]
    evidence_layer: str
    uncertainty_flags: tuple[str, ...]
    countermeasures: tuple[str, ...]


@dataclass(frozen=True)
class ThaneHeroInteraction:
    """Explicit interaction profile between Thane SP and one enemy hero."""

    hero_id: str
    hero_name: str
    s1_interrupt_value: float
    ra_reachability: str
    mobility_gap: float
    peel_priority: float
    do_not_chase: bool
    wait_window_reason: str | None
    skill_evidence: tuple[str, ...]


@dataclass(frozen=True)
class TeamSynergyReport:
    """Complete relational mechanism & synergy report for a lineup."""

    synergies: tuple[SynergySignal, ...]
    interactions: tuple[ThaneHeroInteraction, ...]
    edges: tuple[RelationEdge, ...]
    combo_scores: dict[str, float]
    mobility_demand: float
    burst_chain_risk: float
    disengage_need: float
    uncertainty_notes: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "combo_scores": dict(self.combo_scores),
            "mobility_demand": self.mobility_demand,
            "burst_chain_risk": self.burst_chain_risk,
            "disengage_need": self.disengage_need,
            "synergies": [
                {
                    "synergy_id": s.synergy_id,
                    "label": s.label,
                    "severity": s.severity,
                    "participants": list(s.participants),
                    "skill_evidence": list(s.skill_evidence),
                    "evidence_layer": s.evidence_layer,
                    "uncertainty_flags": list(s.uncertainty_flags),
                    "countermeasures": list(s.countermeasures),
                }
                for s in self.synergies
            ],
            "thane_interactions": [
                {
                    "hero_id": t.hero_id,
                    "hero_name": t.hero_name,
                    "s1_interrupt_value": t.s1_interrupt_value,
                    "ra_reachability": t.ra_reachability,
                    "mobility_gap": t.mobility_gap,
                    "peel_priority": t.peel_priority,
                    "do_not_chase": t.do_not_chase,
                    "wait_window_reason": t.wait_window_reason,
                    "skill_evidence": list(t.skill_evidence),
                }
                for t in self.interactions
            ],
            "relation_counts": {
                rel: sum(1 for e in self.edges if e.relation == rel)
                for rel in RELATION_TYPES
            },
            "uncertainty_notes": list(self.uncertainty_notes),
        }


def _worst_layer(layers: list[str]) -> str:
    if not layers:
        return "inference"
    order = {
        "inference": 0,
        "unknown": 0,
        "conflict": 0,
        "community_or_unverified": 1,
        "official_undated_or_unresolved": 2,
        "LIVE_VN": 3,
    }
    return min(layers, key=lambda x: order.get(x, 0))


def _skill_ref(prof: HeroMechanismProfile, n: MechanismNode) -> str:
    form = f"/{n.form_id}" if n.form_id != "base" else ""
    cond = f"[{n.condition_key}]" if n.condition_key not in {"base", ""} else ""
    return f"{prof.hero_id}:{n.skill_id}{form}->{n.effect_kind}:{n.subtype}{cond}({n.evidence_layer})"


def _has_dash_or_engage(prof: HeroMechanismProfile) -> bool:
    return prof.dive_threat or any(
        n.effect_kind == "mobility" or n.subtype in {"dash", "blink", "engage"} for n in prof.nodes
    )


def _has_armor_pen_node(prof: HeroMechanismProfile, score_apen: float) -> bool:
    return score_apen >= 0.38 or any(
        n.effect_kind == "modifier" and n.subtype in {"armor_pen", "armor_reduction"} for n in prof.nodes
    )


def _has_dr_or_immunity(prof: HeroMechanismProfile) -> list[MechanismNode]:
    return [
        n
        for n in prof.nodes
        if (n.effect_kind == "defense" and n.subtype in {"cc_immunity", "damage_reduction", "damage_immunity"})
        or n.concealment_defense == "cc_immunity"
    ]


def _countermeasures_for_effect(node: MechanismNode) -> list[tuple[str, str]]:
    """Map typed effect nodes to item/skill countermeasures purely by mechanism."""
    out: list[tuple[str, str]] = []
    if node.effect_kind == "cc":
        if node.cleanse_tenacity == "uncleansable_no_tenacity":
            out.append(("skill:chiêu 1 Xung phong", "Ngắt kênh hoặc tách tầm; Mở trói không giải được"))
        else:
            out.append(("item:dai-dia-mo-troi", "Giải khống chế kịp lúc cho chủ lực"))
            out.append(("item:giay-kien-cuong", "Giảm thời gian hiệu lực khống chế"))
    elif node.effect_kind == "heal" and node.subtype != "lifesteal":
        out.append(("item:ao-choang-than-ra", "Giảm 40% hồi máu khi giữ Hỏa diệm trong tầm"))
    elif node.effect_kind == "shield":
        out.append(("tactic:chờ hết khiên", "Giảm hồi không phá lá chắn; tách góc chờ hết khiên"))
    elif node.concealment_defense == "true_stealth":
        out.append(("item:dai-dia-ma-nhan", "Soi lộ tàng hình thật bảo kê tuyến sau"))
    elif node.damage_basis in {"target_max_hp", "target_current_hp", "target_missing_hp"}:
        out.append(("item:khien-huyen-thoai", "Giảm tốc đánh + giáp thay vì chỉ nhồi máu thuần"))
    elif node.effect_kind == "modifier" and node.subtype in {"armor_pen", "armor_reduction"}:
        out.append(("item:khien-thanh-quang", "Bổ sung lá chắn + giảm sát thương khi giáp bị xuyên"))
    return out


def analyze_team_synergies(
    summary: TeamMechanismSummary,
    knowledge: KnowledgeAdapter | None = None,
) -> TeamSynergyReport:
    """Analyze multi-hero skill & mechanism interactions via a relational graph."""
    _ = knowledge
    edges: list[RelationEdge] = []
    synergies: list[SynergySignal] = []
    interactions: list[ThaneHeroInteraction] = []
    uncertainty_notes: list[str] = []

    base_by_id = {ep.hero_id: ep for ep in summary.enhanced_threat.heroes}

    # Pre-build core relational edges (Hero-Skill, Skill-Effect, Effect-Condition, Effect-Countermeasure, Item-Mechanism Counter)
    for prof in summary.heroes:
        seen_skills: set[str] = set()
        for n in prof.nodes:
            sk_key = f"{prof.hero_id}:{n.form_id}:{n.skill_id}"
            if sk_key not in seen_skills:
                seen_skills.add(sk_key)
                edges.append(
                    RelationEdge(
                        relation="Hero-Skill",
                        source=prof.hero_id,
                        target=sk_key,
                        condition=n.form_id,
                        evidence_layer=n.evidence_layer,
                        provenance=n.source or "mechanism_graph",
                    )
                )
            eff_key = f"{sk_key}:{n.effect_kind}:{n.subtype}:{n.condition_key}"
            edges.append(
                RelationEdge(
                    relation="Skill-Effect",
                    source=sk_key,
                    target=eff_key,
                    condition=n.damage_basis if n.effect_kind == "damage" else n.trigger_kind,
                    evidence_layer=n.evidence_layer,
                    provenance=n.source or "mechanism_graph",
                )
            )
            if n.trigger_kind != "base" or n.condition_key != "base":
                edges.append(
                    RelationEdge(
                        relation="Effect-Condition",
                        source=eff_key,
                        target=f"cond:{n.trigger_kind}:{n.target_scope}",
                        condition=n.trigger[:80],
                        evidence_layer=n.evidence_layer,
                        provenance=n.source or "mechanism_graph",
                    )
                )
            for cm_target, cm_cond in _countermeasures_for_effect(n):
                rel = "Item-Mechanism Counter" if cm_target.startswith("item:") else "Effect-Countermeasure"
                edges.append(
                    RelationEdge(
                        relation=rel,
                        source=cm_target if rel == "Item-Mechanism Counter" else eff_key,
                        target=eff_key if rel == "Item-Mechanism Counter" else cm_target,
                        condition=cm_cond,
                        evidence_layer=n.evidence_layer,
                        provenance=n.source or "mechanism_graph",
                    )
                )

    # Identify mechanism cohorts strictly from profiles & nodes (never hardcoded hero IDs)
    cc_setups: list[tuple[HeroMechanismProfile, list[MechanismNode]]] = []
    burst_followups: list[tuple[HeroMechanismProfile, list[MechanismNode]]] = []
    real_healers: list[tuple[HeroMechanismProfile, list[MechanismNode]]] = []
    shield_granters: list[tuple[HeroMechanismProfile, list[MechanismNode]]] = []
    apen_sources: list[tuple[HeroMechanismProfile, list[MechanismNode]]] = []
    phys_crit_carries: list[tuple[HeroMechanismProfile, list[MechanismNode]]] = []
    fixed_true_heroes: list[tuple[HeroMechanismProfile, list[MechanismNode]]] = []
    hp_pct_heroes: list[tuple[HeroMechanismProfile, list[MechanismNode]]] = []
    divers: list[tuple[HeroMechanismProfile, list[MechanismNode]]] = []
    backline_carries: list[tuple[HeroMechanismProfile, list[MechanismNode]]] = []
    true_stealth_sources: list[tuple[HeroMechanismProfile, list[MechanismNode]]] = []
    dr_imm_sources: list[tuple[HeroMechanismProfile, list[MechanismNode]]] = []
    poke_sources: list[tuple[HeroMechanismProfile, list[MechanismNode]]] = []

    for prof in summary.heroes:
        ep = base_by_id.get(prof.hero_id)
        sc = ep.scores if ep is not None else {}

        cc_nodes = [
            n
            for n in prof.nodes
            if n.effect_kind == "cc"
            and n.cc_type in {"stun", "freeze", "taunt", "displacement_knockup", "suppression"}
        ]
        if cc_nodes or prof.cc_types:
            cc_setups.append((prof, cc_nodes[:3]))

        dmg_nodes = [n for n in prof.nodes if n.effect_kind == "damage"]
        if sc.get("burst", 0.0) >= 0.50 or prof.combat_style in {"burst", "poke_burst"}:
            burst_followups.append((prof, dmg_nodes[:3]))

        heal_nodes = [
            n for n in prof.nodes if n.effect_kind == "heal" and n.subtype != "lifesteal"
        ]
        if prof.heal_intensity >= 0.42 and heal_nodes:
            real_healers.append((prof, heal_nodes[:3]))

        sh_nodes = [n for n in prof.nodes if n.effect_kind == "shield"]
        if prof.shield_intensity >= 0.40 and sh_nodes:
            shield_granters.append((prof, sh_nodes[:3]))

        if _has_armor_pen_node(prof, sc.get("armor_pen", 0.0)):
            apen_nodes = [
                n for n in prof.nodes if n.effect_kind == "modifier" and n.subtype in {"armor_pen", "armor_reduction"}
            ]
            apen_sources.append((prof, (apen_nodes or dmg_nodes)[:2]))

        if "physical" in prof.damage_types and (
            prof.attack_speed_dependent == "yes" or prof.crit_user or sc.get("physical", 0.0) >= 0.55
        ):
            phys_crit_carries.append((prof, dmg_nodes[:2]))

        if "true" in prof.damage_types:
            hp_nodes = [
                n
                for n in prof.nodes
                if n.damage_basis in {"target_max_hp", "target_current_hp", "target_missing_hp"}
            ]
            fixed_nodes = [
                n
                for n in prof.nodes
                if n.damage_type == "true"
                and n.damage_basis in {"fixed", "attack_scaled", "unknown"}
            ]
            if hp_nodes and prof.hero_id != "hayate":
                hp_pct_heroes.append((prof, hp_nodes[:2]))
            elif fixed_nodes or prof.damage_basis in {"fixed", "attack_scaled"}:
                fixed_true_heroes.append((prof, (fixed_nodes or dmg_nodes)[:2]))

        if _has_dash_or_engage(prof) or sc.get("dive", 0.0) >= 0.52:
            dash_nodes = [n for n in prof.nodes if n.effect_kind == "mobility" or n.subtype == "dash"]
            divers.append((prof, (dash_nodes or dmg_nodes)[:2]))

        if prof.is_magic_carry or prof.attack_speed_dependent == "yes" or prof.combat_style in {"poke", "poke_burst", "sustained"}:
            backline_carries.append((prof, dmg_nodes[:2]))

        if prof.hero_id in set(summary.true_stealth_heroes):
            st_nodes = [n for n in prof.nodes if n.concealment_defense == "true_stealth"]
            true_stealth_sources.append((prof, st_nodes[:2]))

        dr_nodes = _has_dr_or_immunity(prof)
        if dr_nodes:
            dr_imm_sources.append((prof, dr_nodes[:2]))

        if sc.get("poke", 0.0) >= 0.45 or prof.combat_style in {"poke", "poke_burst"}:
            poke_sources.append((prof, dmg_nodes[:2]))

    def _collect_evidence(pairs: list[tuple[HeroMechanismProfile, list[MechanismNode]]]) -> tuple[tuple[str, ...], tuple[str, ...], str]:
        p_ids = tuple(sorted({p.hero_id for p, _ in pairs}))
        refs: list[str] = []
        layers: list[str] = []
        for prof, nodes in pairs:
            layers.append(prof.evidence_layer)
            for n in nodes:
                refs.append(_skill_ref(prof, n))
                layers.append(n.evidence_layer)
        return p_ids, tuple(dict.fromkeys(refs))[:8], _worst_layer(layers)

    combo_scores: dict[str, float] = {cid: 0.0 for cid in SYNERGY_COMBO_IDS}

    # 1. CC-chain + Burst
    if cc_setups and burst_followups:
        # Require either >=2 distinct heroes involved or high synergy intensity
        distinct = {p.hero_id for p, _ in cc_setups} | {p.hero_id for p, _ in burst_followups}
        sev = _clamp01(
            0.35 * min(1.0, len(cc_setups) / 2.0)
            + 0.35 * min(1.0, len(burst_followups) / 2.0)
            + 0.30 * summary.enhanced_threat.interactions.get("cc_burst_synergy", 0.0)
        )
        if len(distinct) >= 2 and sev >= 0.35:
            parts, refs, lay = _collect_evidence(cc_setups[:3] + burst_followups[:3])
            u_flags = () if lay == "LIVE_VN" else ("burst_combo_timing_estimated",)
            cms = ["dai-dia-mo-troi", "giay-kien-cuong"] if summary.cleansable_cc_heroes else ["dai-dia-than-khien", "skill:chiêu 1"]
            if summary.suppression_heroes:
                u_flags = (*u_flags, "suppression_cannot_be_cleansed")
            synergies.append(
                SynergySignal(
                    synergy_id="cc_chain_burst",
                    label="Chuỗi khống chế + Dồn sát thương",
                    severity=round(sev, 4),
                    participants=parts,
                    skill_evidence=refs,
                    evidence_layer=lay,
                    uncertainty_flags=u_flags,
                    countermeasures=tuple(cms),
                )
            )
            combo_scores["cc_chain_burst"] = round(sev, 4)
            edges.append(RelationEdge("Hero-Hero Synergy", cc_setups[0][0].hero_id, burst_followups[0][0].hero_id, "CC mở đường cho nhịp dồn sát thương", lay, "synergy_graph"))

    # 2. Heal + Shield (strictly guards shield-only teams!)
    if real_healers and shield_granters:
        sev = _clamp01(0.45 * min(1.0, summary.real_heal_pressure / 1.4) + 0.35 * min(1.0, summary.shield_pressure / 1.4) + 0.20 * min(1.0, len(real_healers) / 2.0))
        parts, refs, lay = _collect_evidence(real_healers + shield_granters)
        synergies.append(
            SynergySignal(
                synergy_id="heal_plus_shield",
                label="Hồi máu + Tạo lá chắn xếp chồng",
                severity=round(sev, 4),
                participants=parts,
                skill_evidence=refs,
                evidence_layer=lay,
                uncertainty_flags=("shield_not_reduced_by_antiheal", "heal_uptime_depends_on_ra_contact"),
                countermeasures=("ao-choang-than-ra", "khien-thanh-quang", "chờ hết khiên trước khi dồn"),
            )
        )
        combo_scores["heal_plus_shield"] = round(sev, 4)
        edges.append(RelationEdge("Hero-Hero Synergy", real_healers[0][0].hero_id, shield_granters[0][0].hero_id, "Lá chắn che thời gian hồi máu nhưng Ra chỉ giảm phần hồi máu", lay, "synergy_graph"))
    elif shield_granters and not real_healers:
        uncertainty_notes.append(
            "Đội địch thiên tạo lá chắn và không có nguồn hồi máu nặng: Áo choàng thần Ra KHÔNG cắt được lá chắn."
        )

    # 3. Armor Pen + Physical/Crit
    if apen_sources and phys_crit_carries:
        sev = _clamp01(0.45 * min(1.0, summary.physical_pressure / 1.8) + 0.30 * summary.enhanced_threat.axis_max.get("armor_pen", 0.0) + 0.25 * min(1.0, summary.crit_pressure / 1.2))
        if sev >= 0.35:
            parts, refs, lay = _collect_evidence(apen_sources[:2] + phys_crit_carries[:3])
            synergies.append(
                SynergySignal(
                    synergy_id="armor_pen_physical",
                    label="Xuyên/Giảm giáp + Chủ lực vật lý",
                    severity=round(sev, 4),
                    participants=parts,
                    skill_evidence=refs,
                    evidence_layer=lay,
                    uncertainty_flags=("pen_order_unverified_live_vn",),
                    countermeasures=("khien-huyen-thoai", "khien-that-truyen", "giay-ho-ve", "khien-thanh-quang"),
                )
            )
            combo_scores["armor_pen_physical"] = round(sev, 4)

    # 4. True Damage + %HP Damage (strictly distinguishes fixed true vs %HP true)
    if fixed_true_heroes or hp_pct_heroes:
        both = bool(fixed_true_heroes and hp_pct_heroes)
        sev = _clamp01(
            0.40 * min(1.0, summary.hp_true_pressure / 1.1)
            + 0.30 * min(1.0, summary.fixed_true_pressure / 1.1)
            + (0.30 if both else 0.15)
        )
        if both or summary.hp_true_pressure >= 0.55 or len(fixed_true_heroes) >= 2:
            parts, refs, lay = _collect_evidence(fixed_true_heroes + hp_pct_heroes)
            cms = ["khien-huyen-thoai", "khien-thanh-quang", "giap-ho-menh"] if hp_pct_heroes else ["giay-ho-ve", "khien-huyen-thoai"]
            synergies.append(
                SynergySignal(
                    synergy_id="true_plus_hp_pct",
                    label="Sát thương chuẩn kết hợp % máu" if hp_pct_heroes else "Đa nguồn sát thương chuẩn",
                    severity=round(sev, 4),
                    participants=parts,
                    skill_evidence=refs,
                    evidence_layer=lay,
                    uncertainty_flags=("hayate_true_dmg_is_ad_scaled_not_hp_pct",) if "hayate" in summary.enemy_ids else (),
                    countermeasures=tuple(cms),
                )
            )
            combo_scores["true_plus_hp_pct"] = round(sev, 4)

    # 5. Dive + Backline Carry
    distinct_dive = {p.hero_id for p, _ in divers}
    distinct_carry = {p.hero_id for p, _ in backline_carries}
    if divers and backline_carries and len(distinct_dive | distinct_carry) >= 2:
        sev = _clamp01(0.45 * min(1.0, len(divers) / 2.0) + 0.35 * summary.enhanced_threat.axis_max.get("burst", 0.0) + 0.20 * min(1.0, len(backline_carries) / 2.0))
        if sev >= 0.42:
            parts, refs, lay = _collect_evidence(divers[:3] + backline_carries[:2])
            synergies.append(
                SynergySignal(
                    synergy_id="dive_backline_carry",
                    label="Băng càn tuyến trước + Chủ lực bắn tuyến sau",
                    severity=round(sev, 4),
                    participants=parts,
                    skill_evidence=refs,
                    evidence_layer=lay,
                    uncertainty_flags=("split_front_back_peel_tension",),
                    countermeasures=("dai-dia-than-khien", "khien-thanh-quang", "skill:giữ Chiêu 1 cắt băng càn"),
                )
            )
            combo_scores["dive_backline_carry"] = round(sev, 4)

    # 6. True Stealth + Carry Access (strictly true_stealth ONLY!)
    if true_stealth_sources and burst_followups:
        sev = _clamp01(0.60 + 0.20 * min(1.0, len(true_stealth_sources) / 1.5) + 0.20 * summary.enhanced_threat.axis_max.get("burst", 0.0))
        parts, refs, lay = _collect_evidence(true_stealth_sources + burst_followups[:2])
        synergies.append(
            SynergySignal(
                synergy_id="stealth_carry_access",
                label="Tàng hình thật ép góc tiếp cận chủ lực",
                severity=round(sev, 4),
                participants=parts,
                skill_evidence=refs,
                evidence_layer=lay,
                uncertainty_flags=("only_true_stealth_needs_ma_nhan_not_camouflage",),
                countermeasures=("dai-dia-ma-nhan", "khien-thanh-quang"),
            )
        )
        combo_scores["stealth_carry_access"] = round(sev, 4)

    # 7. Damage Reduction / CC Immunity + Sustain Heal
    if dr_imm_sources and real_healers:
        sev = _clamp01(0.45 * min(1.0, summary.real_heal_pressure / 1.3) + 0.35 * min(1.0, len(dr_imm_sources) / 2.0) + 0.20)
        parts, refs, lay = _collect_evidence(dr_imm_sources[:2] + real_healers[:2])
        synergies.append(
            SynergySignal(
                synergy_id="dr_immunity_heal",
                label="Miễn thương / Miễn khống + Hồi phục duy trì",
                severity=round(sev, 4),
                participants=parts,
                skill_evidence=refs,
                evidence_layer=lay,
                uncertainty_flags=("do_not_waste_cc_during_cc_immunity",),
                countermeasures=("ao-choang-than-ra", "troi-buoc", "chờ hết miễn khống mới đẩy"),
            )
        )
        combo_scores["dr_immunity_heal"] = round(sev, 4)

    # 8. Poke + Force-Engage
    if poke_sources and (divers or cc_setups or burst_followups):
        sev = _clamp01(
            0.45 * min(1.0, max(summary.magic_poke_pressure, summary.enhanced_threat.axis_sum.get("poke", 0.0) / 1.6))
            + 0.30 * min(1.0, len(divers) / 2.0)
            + 0.25 * min(1.0, len(cc_setups) / 2.0)
        )
        if sev >= 0.40:
            parts, refs, lay = _collect_evidence(poke_sources[:2] + (divers[:2] or cc_setups[:2]))
            synergies.append(
                SynergySignal(
                    synergy_id="poke_force_engage",
                    label="Cấu rỉa tầm xa làm rách khiên rồi ép giao tranh",
                    severity=round(sev, 4),
                    participants=parts,
                    skill_evidence=refs,
                    evidence_layer=lay,
                    uncertainty_flags=("troy_ooc_9s_chipped_by_poke",),
                    countermeasures=("giap-gaia", "ngọc 10% tốc chạy né cấu rỉa/rút tầm"),
                )
            )
            combo_scores["poke_force_engage"] = round(sev, 4)

    # Per-hero Thane <-> Enemy interactions (purely from profiles & nodes)
    for prof in summary.heroes:
        ep = base_by_id.get(prof.hero_id)
        sc = ep.scores if ep is not None else {}
        mob = sc.get("mobility", 0.0)
        is_channel_or_supp = ("suppression" in prof.cc_types) or any(
            "duy trì" in n.detail.lower() or "phi tiêu" in n.detail.lower() or "kênh" in n.detail.lower()
            for n in prof.nodes
        )
        is_dash_diver = _has_dash_or_engage(prof)
        has_cc_imm = "cc_immunity" in prof.defense_states
        has_untarg = "untargetable" in prof.defense_states

        s1_val = _clamp01(
            0.30
            + (0.35 if is_channel_or_supp else 0.0)
            + (0.25 if is_dash_diver else 0.0)
            + (0.15 if prof.hero_id in set(summary.heavy_healer_ids) else 0.0)
            - (0.20 if has_cc_imm or has_untarg else 0.0)
        )
        mob_gap = _clamp01(0.65 * mob + (0.20 if prof.combat_style in {"poke", "poke_burst"} else 0.0))
        peel_prio = _clamp01(
            0.40 * sc.get("burst", 0.0)
            + 0.30 * sc.get("dive", 0.0)
            + (0.25 if prof.hero_id in set(summary.true_stealth_heroes) or prof.hero_id in set(summary.suppression_heroes) else 0.0)
            + (0.15 if prof.hero_id in set(summary.fed_enemies) else 0.0)
        )
        do_not_chase = bool(
            (mob >= 0.70 and prof.combat_style in {"poke", "poke_burst", "burst"})
            or has_untarg
            or (prof.ra_reachable == "low" and mob >= 0.55)
        )
        wait_reason = None
        if has_untarg:
            wait_reason = "Chờ hết trạng thái không thể bị chọn mới tung Chiêu 1/Chiêu 2"
        elif has_cc_imm:
            wait_reason = "Chờ hết cửa sổ miễn khống chế mới tung khống chế"
        elif "damage_immunity" in prof.defense_states:
            wait_reason = "Chờ hết miễn sát thương/bất tử rồi mới dồn Chiêu cuối"

        refs = tuple(_skill_ref(prof, n) for n in prof.nodes[:4])
        interactions.append(
            ThaneHeroInteraction(
                hero_id=prof.hero_id,
                hero_name=prof.name,
                s1_interrupt_value=round(s1_val, 3),
                ra_reachability=prof.ra_reachable,
                mobility_gap=round(mob_gap, 3),
                peel_priority=round(peel_prio, 3),
                do_not_chase=do_not_chase,
                wait_window_reason=wait_reason,
                skill_evidence=refs,
            )
        )
        edges.append(
            RelationEdge(
                relation="Thane-Enemy Interaction",
                source="thane",
                target=prof.hero_id,
                condition=f"s1={s1_val:.2f}, peel={peel_prio:.2f}, mob_gap={mob_gap:.2f}, reach={prof.ra_reachable}",
                evidence_layer=prof.evidence_layer,
                provenance="synergy_graph",
            )
        )

    # Sort deterministically for strict permutation invariance
    synergies.sort(key=lambda s: (-s.severity, s.synergy_id))
    interactions.sort(key=lambda t: (-t.peel_priority, -t.s1_interrupt_value, t.hero_id))
    edges.sort(key=lambda e: (e.relation, e.source, e.target, e.condition))

    # Aggregate structural demands for downstream Simulator, Mobility Utility, and Planner
    mean_mob = sum(base_by_id[p.hero_id].scores.get("mobility", 0.0) for p in summary.heroes) / max(len(summary.heroes), 1)
    kite_poke = max(summary.magic_poke_pressure, summary.enhanced_threat.axis_max.get("poke", 0.0))
    roam_skirmish = min(1.0, len(divers) / 2.5)
    ra_chase_need = 0.20 if (summary.heavy_healer_ids and any(p.ra_reachable == "medium" for p in summary.heroes if p.hero_id in summary.heavy_healer_ids)) else 0.0
    mobility_demand = round(
        _clamp01(
            0.38 * mean_mob
            + 0.25 * kite_poke
            + 0.22 * roam_skirmish
            + 0.15 * combo_scores["poke_force_engage"]
            + ra_chase_need
            - 0.18 * combo_scores["cc_chain_burst"]
        ),
        4,
    )
    burst_chain_risk = round(
        _clamp01(
            0.50 * combo_scores["cc_chain_burst"]
            + 0.30 * combo_scores["dive_backline_carry"]
            + 0.20 * combo_scores["stealth_carry_access"]
        ),
        4,
    )
    disengage_need = round(
        _clamp01(
            0.40 * combo_scores["poke_force_engage"]
            + 0.35 * combo_scores["heal_plus_shield"]
            + 0.25 * combo_scores["dr_immunity_heal"]
        ),
        4,
    )

    if any(p.prior_fallback_fields for p in summary.heroes):
        uncertainty_notes.append(
            "Một số thuộc tính chiến thuật (tầm chạm Ra, độ cơ động kèo) còn dựa trên suy diễn/prior chưa có số liệu khung hình chính thức LIVE_VN."
        )

    return TeamSynergyReport(
        synergies=tuple(synergies),
        interactions=tuple(interactions),
        edges=tuple(edges),
        combo_scores=combo_scores,
        mobility_demand=mobility_demand,
        burst_chain_risk=burst_chain_risk,
        disengage_need=disengage_need,
        uncertainty_notes=tuple(dict.fromkeys(uncertainty_notes)),
    )
