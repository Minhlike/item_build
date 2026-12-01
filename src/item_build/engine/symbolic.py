from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .constraints import validate_items
from .knowledge import KnowledgeAdapter
from .mechanism_graph import HeroMechanismProfile, MechanismNode, TeamMechanismSummary

RA_ITEM = "ao-choang-than-ra"
RA_REDUCTION = 0.40
# Explicit planning scenario, in HP. These are neither client measurements nor
# values assigned to a hero skill. The actual missing HP limits every heal.
HEAL_WINDOW_S = 6
MISSING_HP = 2500
RA_CONTACT = {"high": 0.80, "medium": 0.40, "low": 0.15}


@dataclass(frozen=True)
class PreventableHeal:
    node: MechanismNode
    recipient_id: str
    effective_heal_hp: float
    contact_share: float
    prevented_hp: float
    used_candidate_amount: bool


def _heal_amount(node: MechanismNode) -> float | None:
    formula = node.formula
    if not formula or formula.get("unit") != "hp":
        return None
    inputs = {
        "hero_level": 10, "skill_rank": 2, "caster_max_hp": 6500,
        "caster_missing_hp": MISSING_HP, "caster_bonus_hp": 1500,
        "unspecified_ad": 350, "caster_total_ad": 350, "caster_bonus_ad": 100,
        "total_ad": 350, "bonus_ad": 100,
        "target_max_hp": 6500, "target_missing_hp": MISSING_HP,
    }
    amount = float(formula.get("base") or 0)
    for term in formula.get("terms", ()):
        basis = term.get("basis")
        if basis not in inputs:
            return None
        amount += (inputs[basis] - term.get("origin", int(basis == "skill_rank"))) * term["coefficient"]
    return max(0.0, amount)


def estimate_preventable_heal(heroes: tuple[HeroMechanismProfile, ...]) -> tuple[PreventableHeal, ...]:
    # One event sequence per skill and recipient. Form, L1/L3 and trigger
    # variants often describe the same heal, so pick one mechanism per skill.
    sources: dict[tuple[str, str], list[MechanismNode]] = {}
    for hero in heroes:
        for node in hero.nodes:
            if node.effect_kind != "heal" or node.skill_id == "stat":
                continue
            if node.trigger_kind == "out_of_combat" or node.raw_prop.endswith("nonhero-heal-factor"):
                continue
            sources.setdefault((hero.hero_id, node.skill_id), []).append(node)
    by_id = {hero.hero_id: hero for hero in heroes}
    results = []
    healed_by_recipient: dict[str, float] = {}
    for (hero_id, _), nodes in sources.items():
        caster = by_id[hero_id]
        # A team heal matters on the ally it reaches. Allocate a single
        # stressed recipient in this scenario, rather than assume five overlaps.
        team_heal = any(n.subtype in {"team_heal", "ally_heal"} for n in nodes)
        relevant = [n for n in nodes if n.subtype in {"team_heal", "ally_heal"}] if team_heal else nodes
        recipient = max(
            (h for h in heroes if h.hero_id != hero_id),
            key=lambda h: RA_CONTACT.get(h.ra_reachable, 0.15),
            default=caster,
        ) if team_heal else caster
        # Shield conversion can count as healing only when there is a
        # supported conversion amount. An alias from shield prose is insufficient.
        is_conversion = any(n.subtype == "shield_to_heal" for n in relevant)
        if is_conversion:
            relevant = [n for n in relevant if n.subtype == "shield_to_heal" and _heal_amount(n) is not None]
            if not relevant:
                continue
        node = max(relevant, key=lambda n: (n.evidence_layer == "LIVE_VN", _heal_amount(n) is not None, n.confidence, n.trigger not in {"unknown", "none"} and not n.trigger.startswith("Kích hoạt "), len(n.detail)))
        amount = _heal_amount(node)
        amount_is_estimated = amount is None
        triggers = {n.trigger_kind for n in relevant}
        if "periodic" in triggers:
            interval = node.timing.interval_s or 1.5
            window = min(HEAL_WINDOW_S, node.timing.duration_s or HEAL_WINDOW_S)
            times = max(1, min(HEAL_WINDOW_S, int(window / interval)))
        elif any(n.repeats_heal_on_hit for n in relevant):
            times = 3
        else:
            times = 1
        # Use an explicit conservative scenario when no comparable HP formula
        # exists. Keep this assumption distinct from the source's trigger.
        if amount is None:
            amount = 150.0 if node.subtype == "lifesteal" or (node.skill_id == "passive" and "periodic" in triggers) else 350.0
        if "on_kill_assist" in triggers:
            reliability = 0.35
        elif node.raw_prop.endswith(".magic-damage-heal"):
            # Only the team's magic damage can activate this heal.
            reliability = 0.40
        elif any("mang dấu" in n.trigger or "đánh dấu" in n.trigger for n in relevant):
            reliability = 0.45
        else:
            reliability = 0.75
        contact = RA_CONTACT.get(recipient.ra_reachable, 0.15)
        if any(n.heal_requires_stealth for n in relevant):
            contact = min(contact, RA_CONTACT["low"])
        remaining = MISSING_HP - healed_by_recipient.get(recipient.hero_id, 0.0)
        effective = min(remaining, amount * times * reliability)
        healed_by_recipient[recipient.hero_id] = healed_by_recipient.get(recipient.hero_id, 0.0) + effective
        if effective > 0:
            results.append(PreventableHeal(
                node, recipient.hero_id, effective, contact, effective * contact * RA_REDUCTION,
                node.evidence_layer != "LIVE_VN" or amount_is_estimated,
            ))
    return tuple(sorted(results, key=lambda h: (-h.prevented_hp, h.node.hero_id, h.node.skill_id)))


@dataclass(frozen=True)
class SymbolicInference:
    """Typed FACTS + CONDITIONS -> THREAT -> COUNTERMEASURE inference."""

    rule_id: str
    group: str
    trigger_heroes: tuple[str, ...]
    mechanism_summary: str
    threat_label: str
    severity: float
    countermeasure: str
    recommended_items: tuple[str, ...]
    discouraged_items: tuple[str, ...]
    validity_conditions: str
    exceptions: tuple[str, ...]
    confidence: float
    evidence_layer: str
    sources: tuple[str, ...]


@dataclass(frozen=True)
class SymbolicReport:
    inferences: tuple[SymbolicInference, ...]
    preferred_supports: tuple[str, ...]
    preferred_boots: tuple[str, ...]
    require_mr_by_slot4: bool
    mr_urgency: str
    mr_rationale: str
    prefer_troy_over_gaia: bool | None  # True=Troy, False=Gaia, None=neutral
    need_anti_heal: bool
    need_anti_heal_early: bool
    prefer_as_slow: bool
    preferred_as_item: str  # "khien-huyen-thoai" | "khien-that-truyen"
    partial_lineup_warning: str | None
    preventable_heals: tuple[PreventableHeal, ...] = ()
    prevented_heal_hp: float = 0.0


def _evidence_from_heroes(heroes: tuple[str, ...], by_id: dict[str, Any], cap: float = 0.85) -> tuple[float, str]:
    if not heroes:
        return round(min(0.60, cap), 3), "inference"
    confs = [by_id[h].confidence for h in heroes if h in by_id]
    layers = [by_id[h].evidence_layer for h in heroes if h in by_id]
    conf = round(min(cap, sum(confs) / max(len(confs), 1)), 3)
    if "inference" in layers:
        layer = "inference"
        conf = round(min(conf, 0.55), 3)
    elif "community_or_unverified" in layers:
        layer = "community_or_unverified"
        conf = round(min(conf, 0.60), 3)
    elif layers and all(layer == "LIVE_VN" for layer in layers):
        layer = "LIVE_VN"
    else:
        layer = "official_undated_or_unresolved"
    return conf, layer


class SymbolicReasoner:
    """Rule engine applying FACTS + CONDITIONS -> THREAT -> COUNTERMEASURE over typed mechanisms."""

    def infer(self, summary: TeamMechanismSummary, knowledge: KnowledgeAdapter) -> SymbolicReport:
        inferences: list[SymbolicInference] = []
        by_id = {h.hero_id: h for h in summary.heroes}

        # Group A: Typed Damage Profiles (Physical, Magic, Fixed/AD True, %HP True — multi-valued bases)
        phys_heroes = tuple(h.hero_id for h in summary.heroes if "physical" in h.damage_types)
        magic_heroes = tuple(h.hero_id for h in summary.heroes if "magic" in h.damage_types)
        fixed_true_heroes = tuple(
            h.hero_id
            for h in summary.heroes
            if "true" in h.damage_types
            and any(b in {"fixed", "attack_scaled"} for b in h.damage_bases)
            and not any(b in {"target_max_hp", "target_current_hp", "target_missing_hp"} for b in h.damage_bases)
        )
        hp_true_heroes = tuple(
            h.hero_id
            for h in summary.heroes
            if "true" in h.damage_types
            and any(b in {"target_max_hp", "target_current_hp", "target_missing_hp"} for b in h.damage_bases)
        )

        preventable_heals = estimate_preventable_heal(summary.heroes)
        prevented_heal_hp = sum(h.prevented_hp for h in preventable_heals)
        heal_heroes = tuple(dict.fromkeys(h.node.hero_id for h in preventable_heals))
        # Candidate inclusion thresholds, not mandatory purchases.
        need_anti_heal = prevented_heal_hp >= 90
        need_anti_heal_early = prevented_heal_hp >= 240

        # Expected baseline MR from boots (~228.5 base lv12 + ~41 aura + 90 Giay kien cuong if taken)
        expected_kien_cuong = (
            summary.cleansable_cc_pressure >= 0.65
            or len(summary.cleansable_cc_heroes) >= 1
            or summary.magic_pressure >= 1.15
        )
        baseline_mr_lv12 = 359.5 if expected_kien_cuong else 269.5
        magic_share = summary.magic_damage_share
        ap_peak = max(summary.magic_burst_pressure, summary.magic_poke_pressure)
        slot_opportunity_competing = need_anti_heal_early and summary.physical_pressure >= 2.25 and magic_share < 0.24
        share_threshold = 0.165 if baseline_mr_lv12 < 300.0 else 0.175

        require_mr_by_slot4 = (
            (len(summary.magic_carry_ids) >= 2 and magic_share >= 0.24)
            or (
                len(summary.magic_carry_ids) >= 1
                and (ap_peak >= 0.50 or summary.magic_pressure >= 0.65)
                and magic_share >= share_threshold
            )
            or (summary.magic_pressure >= 1.20 and magic_share >= 0.28)
            or (ap_peak >= 0.60 and magic_share >= 0.145 and bool(set(summary.magic_carry_ids) & set(summary.suppression_heroes)))
        )
        if len(summary.magic_carry_ids) >= 2 or magic_share >= 0.36:
            mr_urgency = "high"
        elif require_mr_by_slot4:
            mr_urgency = "moderate"
        else:
            mr_urgency = "low"
        mr_rationale = (
            f"Tỷ trọng phép={magic_share:.0%}, AP chủ lực={len(summary.magic_carry_ids)}, "
            f"GP nền lv12~{baseline_mr_lv12:.0f}, cạnh tranh Ra/Giáp sớm={slot_opportunity_competing}."
        )

        if summary.physical_pressure >= 1.1 or len(phys_heroes) >= 2:
            c_a1, l_a1 = _evidence_from_heroes(phys_heroes, by_id, cap=0.82)
            inferences.append(
                SymbolicInference(
                    rule_id="A1-physical-pressure",
                    group="A",
                    trigger_heroes=phys_heroes,
                    mechanism_summary=f"Áp lực vật lý ({len(phys_heroes)} nguồn sát thương vật lý, crits={summary.crit_pressure:.2f}).",
                    threat_label="Sát thương vật lý chủ lực/đấu sĩ",
                    severity=min(1.0, summary.physical_pressure / 2.2),
                    countermeasure="Ưu tiên Giáp Hộ Vệ khi ít khống chế và ghép Khiên Huyền Thoại hoặc Khiên Thất Truyền đúng mốc.",
                    recommended_items=("khien-huyen-thoai", "khien-that-truyen", "giay-ho-ve"),
                    discouraged_items=(),
                    validity_conditions="Có hiệu lực với sát thương vật lý đánh thường/chí mạng; bị xuyên giáp theo công thức k=600.",
                    exceptions=("Không giảm sát thương chuẩn của Hayate/Maloch/Florentino.",),
                    confidence=c_a1,
                    evidence_layer=l_a1,
                    sources=("packs/catalogs/defense.json", "hero_mechanisms_v2"),
                )
            )

        if require_mr_by_slot4:
            mr_trig = summary.magic_carry_ids or magic_heroes
            c_a2, l_a2 = _evidence_from_heroes(mr_trig, by_id, cap=0.82)
            inferences.append(
                SymbolicInference(
                    rule_id="A2-magic-pressure",
                    group="A",
                    trigger_heroes=magic_heroes,
                    mechanism_summary=f"Địch có áp lực phép thực chất ({', '.join(by_id[h].name for h in magic_heroes)}; {mr_rationale}).",
                    threat_label="Áp lực sát thương phép giữa-cuối trận",
                    severity=min(1.0, max(summary.magic_pressure / 1.8, magic_share * 2.0)),
                    countermeasure="Cân nhắc ghép Giáp Gaia hoặc Huân chương Troy tại slot 3–4 để bù khoảng trống kháng phép giữa trận.",
                    recommended_items=("giap-gaia", "huan-chuong-troy"),
                    discouraged_items=(),
                    validity_conditions="Dựa trên tỷ trọng sát thương phép, số lượng AP carry, GP nền dự kiến và chi phí cơ hội của slot 3–4.",
                    exceptions=("Giáp Gaia và Huân chương Troy loại trừ lẫn nhau theo quy tắc build.",),
                    confidence=c_a2,
                    evidence_layer=l_a2,
                    sources=("hero_mechanisms_v2", "packs/catalogs/defense.json"),
                )
            )

        if fixed_true_heroes:
            c_a3, l_a3 = _evidence_from_heroes(fixed_true_heroes, by_id, cap=0.80)
            inferences.append(
                SymbolicInference(
                    rule_id="A3-fixed-or-ad-true-damage",
                    group="A",
                    trigger_heroes=fixed_true_heroes,
                    mechanism_summary="Sát thương chuẩn cố định hoặc theo AD/công phép bỏ qua giáp và giáp phép.",
                    threat_label="Sát thương chuẩn cố định / theo công",
                    severity=min(1.0, 0.4 + 0.2 * len(fixed_true_heroes)),
                    countermeasure="Tăng bể HP thực (Phù chú trường sinh/Gaia), dùng khiên chung đúng nhịp và giữ đẩy tách góc.",
                    recommended_items=("phu-chu-truong-sinh", "khien-thanh-quang", "dai-dia-than-khien"),
                    discouraged_items=(),
                    validity_conditions="Không bị giảm bởi giáp/giáp phép; khác với chuẩn theo % máu tối đa.",
                    exceptions=("Áo choàng thần Ra hoặc Giáp không chặn được sát thương chuẩn.",),
                    confidence=c_a3,
                    evidence_layer=l_a3,
                    sources=("hero_mechanisms_v2",),
                )
            )

        if hp_true_heroes:
            c_a4, l_a4 = _evidence_from_heroes(hp_true_heroes, by_id, cap=0.80)
            inferences.append(
                SymbolicInference(
                    rule_id="A4-hp-scaled-true-damage",
                    group="A",
                    trigger_heroes=hp_true_heroes,
                    mechanism_summary="Sát thương chuẩn theo % máu mục tiêu (tối đa/hiện tại/đã mất) — càng nhiều HP càng nhận sát thương thô lớn.",
                    threat_label="Sát thương chuẩn theo %HP mục tiêu",
                    severity=min(1.0, 0.45 + 0.22 * len(hp_true_heroes)),
                    countermeasure="Không ỷ nhiều máu đứng solo; giữ Chiêu 1 cắt nhịp combo và ưu tiên đa dụng/hồi sinh thay vì chỉ dồn HP thô.",
                    recommended_items=("giap-ho-menh", "ao-choang-bang-gia", "khien-huyen-thoai"),
                    discouraged_items=(),
                    validity_conditions="Chỉ kích hoạt khi tướng địch thực sự có cơ chế chuẩn theo %HP đích (không đánh đồng với chuẩn cố định).",
                    exceptions=("Chuẩn theo %HP bỏ qua giáp vật lý lẫn giáp phép; chỉ giảm được bằng miễn thương % (nội tại Thane) hoặc né/ngắt combo.",),
                    confidence=c_a4,
                    evidence_layer=l_a4,
                    sources=("hero_mechanisms_v2",),
                )
            )

        # Group B: Heavy Real Healing vs Shielding & Ra Applicability
        if heal_heroes:
            ra_valid = need_anti_heal
            c_b1, l_b1 = _evidence_from_heroes(heal_heroes, by_id, cap=0.88)
            heal_src_notes = tuple(
                sorted(
                    {
                        src
                        for h_id in heal_heroes
                        for src in getattr(by_id[h_id], "node_sources", ())[:3]
                    }
                    | {"packs/catalogs/defense.json"}
                )
            )[:6]
            inferences.append(
                SymbolicInference(
                    rule_id="B1-real-healing-and-ra",
                    group="B",
                    trigger_heroes=heal_heroes,
                    mechanism_summary=(
                        f"Nguồn hồi phục có thể chặn gồm {', '.join(by_id[h].name for h in heal_heroes)}. "
                        f"Ước tính chặn {prevented_heal_hp:.0f} HP trong kịch bản {HEAL_WINDOW_S} giây."
                    ),
                    threat_label="Hồi máu diện rộng / tự hồi giao tranh",
                    severity=min(1.0, prevented_heal_hp / 400),
                    countermeasure=(
                        "So Áo choàng thần Ra với món chống chịu cùng mốc vàng. Ưu tiên Ra nếu chạm được người nhận hồi đúng nhịp."
                        if ra_valid
                        else "Lượng hồi có thể chặn bằng Hỏa diệm thấp trong kịch bản giao tranh, ưu tiên món chống chịu."
                    ),
                    recommended_items=("ao-choang-than-ra",) if ra_valid else (),
                    discouraged_items=("ao-choang-than-ra",) if not ra_valid else (),
                    validity_conditions="Hỏa diệm phải chạm được mục tiêu cần giảm hồi trong cự ly cận chiến (hiệu ứng Tróc nã 40%/3s là LIVE_VN, phần lượng hồi tướng phụ thuộc trạng thái bằng chứng từng tướng).",
                    exceptions=(
                        "Giảm hồi 40% KHÔNG cộng dồn tuyến tính với đồ giảm hồi khác và KHÔNG phá hay giảm lá chắn.",
                    ),
                    confidence=c_b1,
                    evidence_layer=l_b1,
                    sources=heal_src_notes,
                )
            )

        if summary.shield_hero_ids and (summary.shield_pressure >= 0.65 or not summary.heavy_healer_ids):
            c_b2, l_b2 = _evidence_from_heroes(summary.shield_hero_ids, by_id, cap=0.80)
            inferences.append(
                SymbolicInference(
                    rule_id="B2-shield-not-heal",
                    group="B",
                    trigger_heroes=summary.shield_hero_ids,
                    mechanism_summary="Cơ chế tạo lá chắn (khác hồi máu): giảm hồi máu không cắt được lớp lá chắn này.",
                    threat_label="Lá chắn bảo hộ / chống sốc",
                    severity=min(1.0, summary.shield_pressure / 1.4),
                    countermeasure="Không mua Áo choàng thần Ra chỉ để đối phó lá chắn; ưu tiên kéo dãn hoặc ép góc hết thời gian khiên.",
                    recommended_items=("khien-thanh-quang", "giap-gaia"),
                    discouraged_items=("ao-choang-than-ra",) if not summary.heavy_healer_ids else (),
                    validity_conditions="Áp dụng khi địch tạo lá chắn thuần (Alice, Zip, Aya, Lumburr, Cresht, Toro) mà thiếu hồi máu mạnh.",
                    exceptions=("Nếu có hồi máu thực, xét riêng lượng hồi có thể chặn.",),
                    confidence=c_b2,
                    evidence_layer=l_b2,
                    sources=("evaluations/dataset_d/vn_client_observations_m4_2.jsonl", "hero_mechanisms_v2"),
                )
            )

        # Group C: CC Chains vs Suppression
        if summary.suppression_heroes:
            c_c1, l_c1 = _evidence_from_heroes(summary.suppression_heroes, by_id, cap=0.84)
            inferences.append(
                SymbolicInference(
                    rule_id="C1-uncleansable-suppression",
                    group="C",
                    trigger_heroes=summary.suppression_heroes,
                    mechanism_summary="Chiêu cuối áp chế không bị giải trừ bởi Mở trói và không giảm bởi kháng hiệu ứng.",
                    threat_label="Khống chế Áp chế (không giải được)",
                    severity=0.92,
                    countermeasure="Giữ chủ lực ngoài tầm. Dùng Chiêu 1 đẩy đối thủ trước khi họ tung áp chế. Khi áp chế đã khóa, ưu tiên chặn sát thương bồi.",
                    recommended_items=("dai-dia-than-khien", "huan-chuong-troy"),
                    discouraged_items=(),
                    validity_conditions="Chỉ đúng với kỹ năng Áp chế thực thụ (Aleister, Arum); các chiêu làm choáng/trói phụ của chính tướng đó vẫn chịu kháng hiệu ứng.",
                    exceptions=("Nếu đồng đội có thêm chuỗi choáng/hất giải được từ các tướng khác, Mở trói vẫn giữ giá trị cho phần còn lại.",),
                    confidence=c_c1,
                    evidence_layer=l_c1,
                    sources=("hero_mechanisms_v2", "packs/heroes/aleister.json", "packs/heroes/arum.json"),
                )
            )

        if summary.cleansable_cc_heroes or summary.cleansable_cc_pressure >= 0.70:
            c_c2, l_c2 = _evidence_from_heroes(summary.cleansable_cc_heroes, by_id, cap=0.82)
            inferences.append(
                SymbolicInference(
                    rule_id="C2-cleansable-cc-chain",
                    group="C",
                    trigger_heroes=summary.cleansable_cc_heroes,
                    mechanism_summary=f"Chuỗi khống chế giải được từ {len(summary.cleansable_cc_heroes)} tướng (cần phân biệt với hất tung/áp chế).",
                    threat_label="Chuỗi khống chế giải được",
                    severity=min(1.0, summary.cleansable_cc_pressure / 1.6),
                    countermeasure="Ưu tiên Đại địa Mở trói để giải trừ cho chủ lực và Giày Kiên Cường để rút ngắn thời gian khống chế.",
                    recommended_items=("dai-dia-mo-troi", "giay-kien-cuong"),
                    discouraged_items=(),
                    validity_conditions="Mở trói hiệu lực với choáng, trói, đóng băng, khiêu khích.",
                    exceptions=(
                        "Hất tung/đẩy lùi phụ thuộc nhịp hất, kháng hiệu ứng chỉ giảm phần khống chế đi kèm hoặc chưa giảm đồng nhất; không giải được Áp chế.",
                    ),
                    confidence=c_c2,
                    evidence_layer=l_c2,
                    sources=("packs/catalogs/support.json", "hero_mechanisms_v2"),
                )
            )

        # Group D: True Stealth vs Camouflage vs Untargetable
        if summary.true_stealth_heroes:
            c_d1, l_d1 = _evidence_from_heroes(summary.true_stealth_heroes, by_id, cap=0.84)
            inferences.append(
                SymbolicInference(
                    rule_id="D1-true-stealth-ambush",
                    group="D",
                    trigger_heroes=summary.true_stealth_heroes,
                    mechanism_summary="Tướng tàng hình thực sự tiếp cận bất ngờ tuyến sau (cần phân biệt với ngụy trang tầm xa hay không thể chọn).",
                    threat_label="Ám sát tàng hình thật",
                    severity=0.90,
                    countermeasure="Ưu tiên Đại địa Ma nhãn (chủ động mở tầm nhìn khi mất dấu địch) và giữ Chiêu 1 cạnh chủ lực.",
                    recommended_items=("dai-dia-ma-nhan",),
                    discouraged_items=(),
                    validity_conditions="Chỉ bật Ma nhãn ngay trước hoặc khi sát thủ tàng hình tiếp cận khu vực tối.",
                    exceptions=("Ma nhãn phát hiện tàng hình/ngụy trang trong vùng quét, nhưng KHÔNG chặn được trạng thái không thể bị chọn.",),
                    confidence=c_d1,
                    evidence_layer=l_d1,
                    sources=("packs/catalogs/support.json", "hero_mechanisms_v2"),
                )
            )

        if summary.camouflage_heroes:
            c_d2, l_d2 = _evidence_from_heroes(summary.camouflage_heroes, by_id, cap=0.80)
            inferences.append(
                SymbolicInference(
                    rule_id="D2-camouflage-not-stealth-ambush",
                    group="D",
                    trigger_heroes=summary.camouflage_heroes,
                    mechanism_summary="Ngụy trang cạnh địa hình / cấu rỉa tầm xa — khác với sát thủ tàng hình áp sát tuyến sau.",
                    threat_label="Ngụy trang giữ vị trí (không phải tàng hình áp sát)",
                    severity=0.50,
                    countermeasure="Không buộc phải đánh đổi Mở trói/Thần khiên lấy Ma nhãn chỉ vì Elsu ngụy trang; ưu tiên khiên bảo kê hoặc chống cấu rỉa.",
                    recommended_items=("dai-dia-than-khien", "giay-ho-ve"),
                    discouraged_items=("dai-dia-ma-nhan",) if not summary.true_stealth_heroes else (),
                    validity_conditions="Nếu đội địch không có thêm sát thủ tàng hình thực sự.",
                    exceptions=("Krizzix có thể ngụy trang mở giao tranh gần nếu đội hình thiếu Mở trói.",),
                    confidence=c_d2,
                    evidence_layer=l_d2,
                    sources=("packs/heroes/elsu.json", "hero_mechanisms_v2"),
                )
            )

        if summary.untargetable_heroes:
            c_d3, l_d3 = _evidence_from_heroes(summary.untargetable_heroes, by_id, cap=0.80)
            inferences.append(
                SymbolicInference(
                    rule_id="D3-untargetable-frames",
                    group="D",
                    trigger_heroes=summary.untargetable_heroes,
                    mechanism_summary="Có cửa sổ không thể bị chọn (né khống chế, khác tàng hình).",
                    threat_label="Không thể bị chọn khi né chiêu",
                    severity=0.68,
                    countermeasure="Chờ địch hết khung không thể bị chọn rồi mới tung Chiêu 1 hoặc Chiêu cuối; không xả khống chế vô ích.",
                    recommended_items=("giap-gaia", "huan-chuong-troy"),
                    discouraged_items=(),
                    validity_conditions="Áp dụng trong cửa sổ lướt/chiêu cuối không thể chọn.",
                    exceptions=("Ma nhãn không vô hiệu hóa hay phá trạng thái không thể bị chọn.",),
                    confidence=c_d3,
                    evidence_layer=l_d3,
                    sources=("hero_mechanisms_v2",),
                )
            )

        # Group E: Magic Burst vs Sustained Poke -> Troy vs Gaia
        prefer_troy_over_gaia: bool | None = None
        if require_mr_by_slot4:
            e_trig = summary.magic_carry_ids or magic_heroes
            c_e, _ = _evidence_from_heroes(e_trig, by_id, cap=0.78)
            if (
                summary.magic_burst_pressure >= summary.magic_poke_pressure * 1.15
                and summary.magic_burst_pressure >= 0.72
            ):
                prefer_troy_over_gaia = True
                inferences.append(
                    SymbolicInference(
                        rule_id="E1-troy-for-magic-burst",
                        group="E",
                        trigger_heroes=magic_heroes,
                        mechanism_summary="Áp lực dồn sát thương phép tức thì vượt cấu rỉa liên tục.",
                        threat_label="Dồn sát thương phép nhịp đầu",
                        severity=min(1.0, summary.magic_burst_pressure / 1.4),
                        countermeasure="Ưu tiên Huân chương Troy để nhận khiên phép chặn cú dồn đầu + 10% CDR khi đủ khoảng nghỉ giữa đợt.",
                        recommended_items=("huan-chuong-troy",),
                        discouraged_items=("giap-gaia",),
                        validity_conditions="Hiệu quả nhất khi rời giao tranh đủ để tái tạo khiên phép (khoảng 15s theo hồ sơ; M4.2 ghi nhận ~9s OOC).",
                        exceptions=("Nếu địch có cấu rỉa tầm xa làm vỡ khiên trước khi vào giao tranh, Giáp Gaia ổn định hơn.",),
                        confidence=min(c_e, 0.70),
                        evidence_layer="community_or_unverified",
                        sources=("packs/catalogs/defense.json", "evaluations/dataset_d/vn_client_observations_m4_2.jsonl"),
                    )
                )
            elif summary.magic_poke_pressure >= 0.65 or (
                summary.shield_pressure >= 0.65 and not need_anti_heal
            ):
                prefer_troy_over_gaia = False
                inferences.append(
                    SymbolicInference(
                        rule_id="E2-gaia-for-poke-sustained",
                        group="E",
                        trigger_heroes=magic_heroes,
                        mechanism_summary="Cấu rỉa phép/liên tục dễ phá khiên OOC của Troy trước khi áp sát.",
                        threat_label="Cấu rỉa phép / giao tranh nhiều đợt",
                        severity=min(1.0, max(summary.magic_poke_pressure, 0.55)),
                        countermeasure="Ưu tiên Giáp Gaia (1200 HP, 200 GP, hồi theo ICD 10s khi chịu đòn và 5% tốc chạy đảo sông).",
                        recommended_items=("giap-gaia",),
                        discouraged_items=("huan-chuong-troy",),
                        validity_conditions="Giảm hiệu quả hồi máu nếu bị Tróc nã; tối ưu khi cần di chuyển né kỹ năng định hướng.",
                        exceptions=("Trước dồn sát thương phép 1 nhịp quá mạnh (Veera/Raz/Zill/Paine), cân nhắc Huân chương Troy.",),
                        confidence=min(c_e, 0.78),
                        evidence_layer="official_undated_or_unresolved",
                        sources=("packs/catalogs/defense.json", "evaluations/dataset_d/vn_client_observations_m4_2.jsonl"),
                    )
                )

        # Group F: Attack-Speed Slow Limits
        prefer_as_slow = len(summary.as_dependent_carries) >= 1 and summary.physical_pressure >= 0.70
        # Choose KHT vs KTT carefully: KHT brings 360 armor + 20% CDR + 5m aura (great vs sustained AS + when Thane wants CDR/no HP feed to %HP true dmg)
        preferred_as_item = (
            "khien-huyen-thoai"
            if (len(summary.as_dependent_carries) >= 1 or hp_true_heroes)
            else "khien-that-truyen"
        )
        if summary.as_dependent_carries or summary.ability_caster_carries:
            c_f, l_f = _evidence_from_heroes(summary.as_dependent_carries or summary.ability_caster_carries, by_id, cap=0.80)
            inferences.append(
                SymbolicInference(
                    rule_id="F1-attack-speed-scope",
                    group="F",
                    trigger_heroes=summary.as_dependent_carries,
                    mechanism_summary=(
                        f"Nguồn phụ thuộc tốc đánh: {', '.join(by_id[h].name for h in summary.as_dependent_carries) or 'không có'}; "
                        f"nguồn dồn chiêu không phụ thuộc tốc đánh: {', '.join(by_id[h].name for h in summary.ability_caster_carries) or 'ít'}."
                    ),
                    threat_label="Sát thương đánh thường theo tốc đánh vs dồn kỹ năng",
                    severity=0.75 if summary.as_dependent_carries else 0.35,
                    countermeasure="Dùng Khiên Huyền Thoại (360 giáp, 20% CDR, hào quang -30% tốc đánh) hoặc Khiên Thất Truyền khi đối đầu carry đánh thường.",
                    recommended_items=(preferred_as_item,),
                    discouraged_items=(),
                    validity_conditions="Giảm tốc đánh tác động chủ yếu lên đòn đánh thường; không tự động làm giảm sát thương kỹ năng thuần.",
                    exceptions=(
                        "Cả hai món cùng nhóm duy nhất 'linh-gac' không cộng dồn khi mua chung; ảnh hưởng tốc đánh lên số phi tiêu ult Hayate chưa được xác minh LIVE_VN.",
                    ),
                    confidence=c_f,
                    evidence_layer=l_f,
                    sources=("packs/catalogs/defense.json", "hero_mechanisms_v2"),
                )
            )

        # Group G: Partial / Missing Enemy Lineup Warning & Fallback
        partial_warning: str | None = None
        if summary.missing_enemy_slots > 0:
            partial_warning = (
                f"Đội hình địch mới rõ {5 - summary.missing_enemy_slots}/5 vị trí (thiếu {summary.missing_enemy_slots} tướng): "
                "giữ phương án phòng thủ cân bằng hai lớp giáp + kháng phép và tránh dồn 100% vào một loại kháng."
            )
            inferences.append(
                SymbolicInference(
                    rule_id="G1-partial-lineup-hedging",
                    group="G",
                    trigger_heroes=summary.enemy_ids,
                    mechanism_summary=f"Thiếu thông tin {summary.missing_enemy_slots} tướng địch chưa lộ.",
                    threat_label="Bất định đội hình do thiếu dữ liệu",
                    severity=min(1.0, 0.35 + 0.15 * summary.missing_enemy_slots),
                    countermeasure="Ưu tiên bộ khung cân bằng (Thần khiên/Mở trói + Kiên cường/Hộ vệ + Giáp đa dụng và Gaia/Troy dự phòng cho các slot chưa lộ).",
                    recommended_items=("giap-gaia", "phu-chu-truong-sinh", "khien-huyen-thoai"),
                    discouraged_items=(),
                    validity_conditions=f"Áp dụng bất cứ khi nào thiếu từ 1 đến 4 tướng địch (hiện thiếu {summary.missing_enemy_slots}).",
                    exceptions=("Khi đội hình địch lộ đủ 5 tướng, có thể xoay slot 4–5 chuyên biệt hơn.",),
                    confidence=0.95,
                    evidence_layer="inference",
                    sources=("evaluations/blind_chatgpt_protocol.md",),
                )
            )

        # Determine preferred Support & Boots options coherently
        supports: list[str] = []
        if summary.true_stealth_heroes:
            supports.append("dai-dia-ma-nhan")
        if summary.cleansable_cc_heroes or summary.cleansable_cc_pressure >= 0.70:
            supports.append("dai-dia-mo-troi")
        supports.append("dai-dia-than-khien")
        for s in ("dai-dia-mo-troi", "dai-dia-than-khien"):
            if s not in supports:
                supports.append(s)

        boots: list[str] = []
        if summary.cleansable_cc_pressure >= 0.65 or len(summary.cleansable_cc_heroes) >= 1 or summary.magic_pressure >= 1.1:
            boots.append("giay-kien-cuong")
            boots.append("giay-ho-ve")
        elif summary.physical_pressure >= 1.0 and summary.cleansable_cc_pressure < 0.55:
            boots.append("giay-ho-ve")
            boots.append("giay-kien-cuong")
        else:
            boots.extend(("giay-kien-cuong", "giay-ho-ve"))

        return SymbolicReport(
            inferences=tuple(inferences),
            preferred_supports=tuple(supports[:3]),
            preferred_boots=tuple(boots[:2]),
            require_mr_by_slot4=require_mr_by_slot4,
            mr_urgency=mr_urgency,
            mr_rationale=mr_rationale,
            prefer_troy_over_gaia=prefer_troy_over_gaia,
            need_anti_heal=need_anti_heal,
            need_anti_heal_early=need_anti_heal_early,
            prefer_as_slow=prefer_as_slow,
            preferred_as_item=preferred_as_item,
            partial_lineup_warning=partial_warning,
            preventable_heals=preventable_heals,
            prevented_heal_hp=prevented_heal_hp,
        )

    def propose_candidates(
        self,
        report: SymbolicReport,
        summary: TeamMechanismSummary,
        knowledge: KnowledgeAdapter,
        *,
        bought_items: list[str] = (),
        rune_cdr: float = 0.0,
    ) -> list[list[str]]:
        """Synthesize diverse, valid 6-item build templates grounded in SymbolicReport."""
        sup_list = [bought_items[0]] if bought_items and bought_items[0].startswith(("dai-dia-", "liet-hoa-")) else list(report.preferred_supports[:2])
        boot_list = [bought_items[1]] if len(bought_items) >= 2 and bought_items[1].startswith("giay-") else list(report.preferred_boots[:2])

        mr_opts = (
            ["huan-chuong-troy", "giap-gaia"]
            if report.prefer_troy_over_gaia is True
            else ["giap-gaia", "huan-chuong-troy"]
        )
        armor_opts = [report.preferred_as_item, "khien-that-truyen" if report.preferred_as_item == "khien-huyen-thoai" else "khien-huyen-thoai", "khien-thanh-quang"]
        templates: list[tuple[str, str, str, str]] = []

        primary_mr = mr_opts[0]
        alt_mr = mr_opts[1]
        primary_arm = armor_opts[0]
        alt_arm = "khien-thanh-quang"

        if report.need_anti_heal_early:
            templates.append(("ao-choang-than-ra", primary_mr, primary_arm, "phu-chu-truong-sinh"))
            templates.append((primary_mr, "ao-choang-than-ra", primary_arm, "giap-ho-menh"))
            templates.append(("ao-choang-than-ra", primary_arm, primary_mr, "phu-chu-truong-sinh"))
            templates.append(("ao-choang-than-ra", alt_mr, alt_arm, "phu-chu-truong-sinh"))
        elif report.require_mr_by_slot4:
            templates.append((primary_arm, primary_mr, alt_arm, "phu-chu-truong-sinh"))
            templates.append((primary_mr, primary_arm, alt_arm, "phu-chu-truong-sinh"))
            templates.append((alt_arm, primary_mr, primary_arm, "phu-chu-truong-sinh"))
            templates.append((primary_arm, alt_mr, "phu-chu-truong-sinh", "giap-ho-menh"))
            if report.need_anti_heal:
                templates.append((primary_mr, "ao-choang-than-ra", primary_arm, "phu-chu-truong-sinh"))
        else:
            templates.append((primary_arm, primary_mr, "ao-choang-bang-gia", "phu-chu-truong-sinh"))
            templates.append((primary_arm, "khien-thanh-quang", primary_mr, "phu-chu-truong-sinh"))
            templates.append(("ao-choang-bang-gia", primary_arm, primary_mr, "giap-ho-menh"))
            templates.append((primary_arm, "phu-chu-truong-sinh", alt_arm, "giap-ho-menh"))
            if report.need_anti_heal:
                templates.append(("ao-choang-than-ra", primary_arm, primary_mr, "phu-chu-truong-sinh"))

        if summary.hp_true_pressure >= 0.65:
            templates.append((primary_arm, primary_mr, "ao-choang-bang-gia", "giap-ho-menh"))
            if report.need_anti_heal:
                templates.append(("ao-choang-than-ra", primary_mr, primary_arm, "giap-ho-menh"))

        if summary.missing_enemy_slots > 0:
            templates.append(("giap-gaia", primary_arm, "khien-thanh-quang", "phu-chu-truong-sinh"))
            templates.append((primary_arm, "huan-chuong-troy", "ao-choang-bang-gia", "phu-chu-truong-sinh"))

        out: list[list[str]] = []
        seen: set[tuple[str, ...]] = set()
        for sup in sup_list:
            for boot in boot_list:
                for d3, d4, d5, d6 in templates:
                    cand = [sup, boot, d3, d4, d5, d6]
                    if bought_items and any(cand[i] != bt for i, bt in enumerate(bought_items[:6])):
                        continue
                    if validate_items(cand, knowledge, rune_cdr=rune_cdr):
                        continue
                    tc = tuple(cand)
                    if tc not in seen:
                        seen.add(tc)
                        out.append(cand)
        return out
