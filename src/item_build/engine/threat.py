from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from .knowledge import LAYER_CONFIDENCE_WEIGHT, KnowledgeAdapter

THREAT_AXES: tuple[str, ...] = (
    "physical",
    "magic",
    "true_dmg",
    "fixed_dmg",
    "hp_scaled",
    "burst",
    "sustained",
    "crit",
    "armor_pen",
    "magic_pen",
    "attack_freq",
    "ability_freq",
    "healing",
    "shielding",
    "anti_healing",
    "hard_cc",
    "soft_cc",
    "cc_immunity",
    "mobility",
    "stealth",
    "poke",
    "dive",
    "carry_access",
    "early_power",
    "mid_power",
    "late_power",
)

# Auditable provenance of hero threat extraction weights.
# All values in [0, 1] are derived deterministically from verified/candidate mechanics
# in packs/l1/heroes/<id>.json, weighted by source confidence.
THREAT_WEIGHT_PROVENANCE = (
    "Deterministic extraction from hero L1 live/candidate structured mechanics "
    "(effect, damage_type, basis, timing, charges, detail). Provenance weights: "
    "LIVE_VN=1.0, official_undated=0.85, community=0.70, inference=0.55, conflict=0.35."
)


@dataclass(frozen=True)
class HeroThreatProfile:
    hero_id: str
    name: str
    scores: dict[str, float]
    data_uncertainty: float
    evidence_breakdown: dict[str, int]
    notes: tuple[str, ...] = ()

    def vector(self) -> list[float]:
        return [self.scores[axis] for axis in THREAT_AXES]


@dataclass(frozen=True)
class TeamThreatEncoding:
    enemy_ids: tuple[str, ...]
    heroes: tuple[HeroThreatProfile, ...]
    fed_enemies: tuple[str, ...]
    allies: tuple[str, ...]
    game_phase: str | None
    match_state: str | None
    missing_enemy_slots: int
    axis_sum: dict[str, float]
    axis_max: dict[str, float]
    axis_top2_mean: dict[str, float]
    interactions: dict[str, float]
    matched_team_threats: tuple[dict[str, Any], ...]
    team_uncertainty: float
    provenance_note: str = THREAT_WEIGHT_PROVENANCE
    context_flags: dict[str, Any] = field(default_factory=dict)


_RX_CRIT = re.compile(r"chí mạng|chi mang|critical", re.I)
_RX_ARMOR_PEN = re.compile(r"xuyên giáp|giảm giáp|armor_pen|armor_reduction", re.I)
_RX_MAGIC_PEN = re.compile(r"xuyên giáp phép|giảm giáp phép|magic_pen|magic_defense", re.I)
_RX_ANTI_HEAL = re.compile(r"giảm hồi|heal_reduction|trọng thương", re.I)
_RX_POKE = re.compile(r"cấu rỉa|cấu|tầm xa|bắn xa|bắn tia|từ xa|tia|phóng.*xa|phóng|tụ|đạn|địa hình", re.I)
_RX_DIVE = re.compile(r"áp sát|lao|nhảy|biến vào|chạm vào tuyến sau|chỉ định|lướt", re.I)
_RX_BURST = re.compile(r"dồn|kết liễu|chí tử|nổ|sét|cường hóa|lập tức|biến hình", re.I)
_RX_SUSTAIN = re.compile(r"kéo dài|đánh thường|tốc đánh|liên tục|nhiều nhịp|tích tầng|đốt", re.I)
_RX_UNTARGET = re.compile(r"không thể.*chọn|untargetable|miễn tử|hóa thạch|ẩn", re.I)
_RX_STEALTH = re.compile(r"tàng hình|ẩn thân|ngụy trang|stealth", re.I)
_RX_CC_IMMUNE = re.compile(r"miễn khống|không thể bị ngăn cản|giải khống|cc_immunity", re.I)
_RX_SHIELD = re.compile(r"lá chắn|giáp ảo|lớp khiên|tạo khiên|nhận khiên|\bshield\b", re.I)
_RX_HEAL = re.compile(r"hồi\s+(?:lại\s+)?(?:[\d.,/%+()\s]{1,35})?máu|hồi máu|hồi phục|hồi lượng máu|hút máu|trị liệu|tự hồi|chuyển hóa thành máu|chuyển thành máu|\bheal\b|lifesteal", re.I)
_RX_HEAL_NOISE = re.compile(
    r"giảm hồi máu|giảm khả năng hồi|trọng thương|heal_reduction|"
    r"hồi\s*(?:phục\s*|lại\s*)?(?:[\d.,/%+\s]{0,20})?(?:chiêu|năng lượng|ma lực|nội năng|nộ|khí lực|điểm|linh lực)",
    re.I,
)
_RX_TRUE_HP = re.compile(r"máu tối đa|target_max_hp|máu đã mất|target_missing_hp", re.I)
_RX_EXECUTE = re.compile(r"kết liễu|máu đã mất|target_missing_hp|thấp máu", re.I)
_RX_CARRY_ACCESS = re.compile(r"tuyến sau|chủ lực|áp sát|vòng|ẩn|lướt|nhảy", re.I)
_RX_FIXED = re.compile(r"cố định|fixed", re.I)


def _clamp01(x: float) -> float:
    return max(0.0, min(1.0, x))


def encode_hero_threat(hero_id: str, hero_pack: dict[str, Any]) -> HeroThreatProfile:
    """Deterministically extract a 26-axis threat profile from hero L1 facts."""
    scores: dict[str, float] = {axis: 0.0 for axis in THREAT_AXES}
    ev_counts: dict[str, int] = {
        "LIVE_VN": 0,
        "official_undated_or_unresolved": 0,
        "community_or_unverified": 0,
        "inference": 0,
        "conflict": 0,
    }
    notes: list[str] = []

    all_claims: list[tuple[str, dict[str, Any], float, str]] = []
    for prop, val in hero_pack.get("live", {}).items():
        ev_counts["LIVE_VN"] += 1
        if isinstance(val, dict):
            all_claims.append((prop, val, LAYER_CONFIDENCE_WEIGHT["LIVE_VN"], "LIVE_VN"))

    for prop, claims in hero_pack.get("candidates", {}).items():
        for claim in claims:
            layer = claim.get("evidence_layer", "community_or_unverified")
            ev_counts[layer] = ev_counts.get(layer, 0) + 1
            val = claim.get("value")
            if isinstance(val, dict):
                all_claims.append((prop, val, LAYER_CONFIDENCE_WEIGHT.get(layer, 0.5), layer))
            elif isinstance(val, str) and "conflict" in prop:
                notes.append(f"{prop}: {val[:100]}")

    for prop, val, conf, _layer in all_claims:
        effect = str(val.get("effect", ""))
        dtype = str(val.get("damage_type", ""))
        basis = str(val.get("basis", ""))
        detail = f"{val.get('trigger', '')} {val.get('detail', '')}"
        formula = val.get("formula", {}) if isinstance(val.get("formula"), dict) else {}
        terms = formula.get("terms", []) if isinstance(formula, dict) else []
        term_bases = {str(t.get("basis", "")) for t in terms if isinstance(t, dict)}
        timing = val.get("timing", {}) if isinstance(val.get("timing"), dict) else {}
        charges = val.get("charges")

        # Damage types
        if dtype == "physical":
            scores["physical"] += 0.28 * conf
        elif dtype == "magic":
            scores["magic"] += 0.28 * conf
        elif dtype == "true":
            scores["true_dmg"] += 0.35 * conf

        if _RX_FIXED.search(detail):
            scores["fixed_dmg"] += 0.25 * conf

        if (
            "target_max_hp" in basis
            or "target_current_hp" in basis
            or "target_missing_hp" in basis
            or any("target_" in b for b in term_bases)
            or any(isinstance(t, dict) and t.get("multiply_by_target_max_hp") for t in terms)
            or _RX_TRUE_HP.search(detail)
        ):
            scores["hp_scaled"] += 0.35 * conf

        # Concurrent effects (independent `if` checks so multi-effect skills never lose secondary signals)
        cleaned_heal_text = _RX_HEAL_NOISE.sub(" ", detail)
        if effect == "hard_cc":
            scores["hard_cc"] += 0.35 * conf
        if effect == "soft_cc":
            scores["soft_cc"] += 0.25 * conf
        if effect in {"heal", "lifesteal"} or (
            effect not in {"heal", "lifesteal"} and _RX_HEAL.search(cleaned_heal_text)
        ):
            scores["healing"] += 0.30 * conf
        if effect == "shield" or (effect != "shield" and _RX_SHIELD.search(detail)):
            scores["shielding"] += 0.30 * conf
        if effect == "heal_reduction" or (effect != "heal_reduction" and _RX_ANTI_HEAL.search(detail)):
            scores["anti_healing"] += 0.40 * conf
        if effect == "stealth":
            # Distinguish true stealth vs untargetable/camouflage
            scores["stealth"] += 0.55 * conf
            scores["carry_access"] += 0.20 * conf
        if effect == "untargetable":
            scores["cc_immunity"] += 0.20 * conf
            scores["dive"] += 0.20 * conf
        if effect == "cc_immunity" or (effect != "cc_immunity" and _RX_CC_IMMUNE.search(detail)):
            scores["cc_immunity"] += 0.40 * conf
        if effect == "dash" or (charges and int(charges) >= 2):
            scores["mobility"] += 0.30 * conf
        if effect == "critical" or _RX_CRIT.search(detail):
            scores["crit"] += 0.40 * conf
            scores["burst"] += 0.20 * conf
        if effect in {"armor_pen", "armor_reduction"} or _RX_ARMOR_PEN.search(detail):
            scores["armor_pen"] += 0.35 * conf
        if effect == "magic_pen" or _RX_MAGIC_PEN.search(detail):
            scores["magic_pen"] += 0.35 * conf
        if effect == "empowered_attack":
            scores["attack_freq"] += 0.22 * conf
            scores["burst"] += 0.22 * conf
        if effect == "accrue_stack":
            scores["sustained"] += 0.20 * conf
            scores["ability_freq"] += 0.15 * conf
        if effect == "reset_cooldown":
            scores["ability_freq"] += 0.28 * conf
            scores["mobility"] += 0.18 * conf

        # Pattern regex signals from mechanics descriptions
        if _RX_CRIT.search(detail) and effect != "critical":
            scores["crit"] += 0.25 * conf
        if _RX_ARMOR_PEN.search(detail) and effect not in {"armor_pen", "armor_reduction"}:
            scores["armor_pen"] += 0.25 * conf
        if _RX_MAGIC_PEN.search(detail) and effect != "magic_pen":
            scores["magic_pen"] += 0.25 * conf
        if _RX_STEALTH.search(detail) and effect != "stealth":
            scores["stealth"] += 0.35 * conf
        if _RX_POKE.search(detail):
            scores["poke"] += 0.18 * conf
        if _RX_DIVE.search(detail):
            scores["dive"] += 0.22 * conf
        if _RX_BURST.search(detail) or _RX_EXECUTE.search(detail):
            scores["burst"] += 0.20 * conf
        if _RX_SUSTAIN.search(detail):
            scores["sustained"] += 0.20 * conf
        if _RX_CARRY_ACCESS.search(detail):
            scores["carry_access"] += 0.18 * conf
        if _RX_UNTARGET.search(detail):
            scores["dive"] += 0.15 * conf
            scores["cc_immunity"] += 0.15 * conf

        # Attack vs ability frequency heuristics from formulas & timings
        if "unspecified_ad" in term_bases or "attack" in prop:
            scores["attack_freq"] += 0.18 * conf
        if "ap" in term_bases or "skill-" in prop:
            scores["ability_freq"] += 0.16 * conf
        if timing.get("interval_s") and float(timing["interval_s"]) <= 1.5:
            scores["sustained"] += 0.18 * conf

    # Derived phase power profile from hero mechanics
    early_sig = 0.35 + 0.35 * scores["hard_cc"] + 0.25 * scores["poke"] + 0.20 * scores["mobility"]
    mid_sig = 0.35 + 0.35 * scores["burst"] + 0.25 * scores["dive"] + 0.20 * scores["healing"]
    late_sig = (
        0.30
        + 0.35 * scores["sustained"]
        + 0.30 * scores["crit"]
        + 0.30 * scores["hp_scaled"]
        + 0.20 * scores["true_dmg"]
    )
    scores["early_power"] = early_sig
    scores["mid_power"] = mid_sig
    scores["late_power"] = late_sig

    # Clamp all axes to [0, 1]
    clamped = {axis: round(_clamp01(val), 4) for axis, val in scores.items()}

    # Compute epistemic uncertainty from evidence coverage and unknowns
    total_claims = sum(ev_counts.values())
    live_ratio = ev_counts["LIVE_VN"] / max(total_claims, 1)
    conflict_penalty = min(0.35, 0.15 * ev_counts["conflict"])
    unknown_count = len(hero_pack.get("unknown", []))
    uncertainty = _clamp01(0.50 * (1.0 - live_ratio) + 0.08 * min(unknown_count, 5) + conflict_penalty)

    return HeroThreatProfile(
        hero_id=hero_id,
        name=hero_pack["name"],
        scores=clamped,
        data_uncertainty=round(uncertainty, 4),
        evidence_breakdown=ev_counts,
        notes=tuple(notes),
    )


def encode_team_threat(
    enemy_ids: list[str],
    knowledge: KnowledgeAdapter,
    *,
    fed_enemies: list[str] | tuple[str, ...] = (),
    allies: list[str] | tuple[str, ...] = (),
    game_phase: str | None = None,
    match_state: str | None = None,
) -> TeamThreatEncoding:
    """Permutation-invariant encoding of 1..5 enemy heroes and their team synergies."""
    canonical_enemies = tuple(sorted(set(enemy_ids)))
    fed_set = set(fed_enemies) & set(canonical_enemies)
    canonical_allies = tuple(sorted(set(allies)))

    cache = getattr(knowledge, "_threat_profile_cache", None)
    if cache is None:
        cache = {}
        knowledge._threat_profile_cache = cache  # type: ignore[attr-defined]

    profiles: list[HeroThreatProfile] = []
    for hid in canonical_enemies:
        l1_pack = knowledge.get_hero_l1(hid)
        cached = cache.get(hid)
        if cached is not None and cached[0] is l1_pack:
            prof = cached[1]
        else:
            prof = encode_hero_threat(hid, l1_pack)
            cache[hid] = (l1_pack, prof)
        if hid in fed_set:
            # Fed enemy increases offensive/threat axes by 35% (capped at 1.0)
            boosted = {
                k: round(_clamp01(v * 1.35), 4) if k not in {"early_power", "mid_power", "late_power"} else v
                for k, v in prof.scores.items()
            }
            prof = HeroThreatProfile(
                hero_id=prof.hero_id,
                name=prof.name,
                scores=boosted,
                data_uncertainty=prof.data_uncertainty,
                evidence_breakdown=prof.evidence_breakdown,
                notes=prof.notes + ("Đang vượt trội (fed) trong bối cảnh trận.",),
            )
        profiles.append(prof)

    axis_sum: dict[str, float] = {}
    axis_max: dict[str, float] = {}
    axis_top2: dict[str, float] = {}
    for axis in THREAT_AXES:
        vals = sorted((p.scores[axis] for p in profiles), reverse=True)
        axis_sum[axis] = round(sum(vals), 4)
        axis_max[axis] = round(vals[0], 4) if vals else 0.0
        top2 = vals[:2]
        axis_top2[axis] = round(sum(top2) / max(len(top2), 1), 4)

    # Team interaction features (order-independent over canonical_enemies)
    healers = [p for p in profiles if p.scores["healing"] >= 0.45]
    sustain_bruisers = [
        p for p in profiles if (p.scores["sustained"] >= 0.35 or p.scores["hp_scaled"] >= 0.35)
    ]
    heal_amp_synergy = 0.0
    if healers and len(profiles) >= 2:
        top_healer = max(healers, key=lambda h: (h.scores["healing"], h.hero_id))
        max_heal = top_healer.scores["healing"]
        best_partner = max(
            (
                (p.scores["sustained"] + p.scores["healing"] + p.scores["hp_scaled"]) / 2.5
                for p in profiles
                if p.hero_id != top_healer.hero_id
            ),
            default=0.0,
        )
        heal_amp_synergy = round(_clamp01(max_heal * (0.5 + 0.5 * best_partner)), 4)
        if sustain_bruisers:
            heal_amp_synergy = round(_clamp01(heal_amp_synergy * 1.15), 4)

    max_cc = axis_max["hard_cc"]
    max_burst_magic = max((p.scores["burst"] * p.scores["magic"] for p in profiles), default=0.0)
    cc_burst_synergy = round(_clamp01((max_cc * max_burst_magic) ** 0.5 * 1.25), 4)

    frontline_true = max(
        (p.scores["true_dmg"] + p.scores["hp_scaled"] for p in profiles), default=0.0
    ) / 2.0
    backline_dive = max((p.scores["dive"] * p.scores["carry_access"] for p in profiles), default=0.0)
    split_dive_pressure = round(_clamp01((frontline_true * backline_dive) ** 0.5 * 1.3), 4)

    magic_adc_shift = round(
        max(
            (
                p.scores["magic"] * p.scores["attack_freq"] * p.scores["sustained"]
                for p in profiles
            ),
            default=0.0,
        ),
        4,
    )

    stealth_ambush_pressure = round(axis_max["stealth"], 4)

    total_shield = axis_sum["shielding"]
    total_heal = axis_sum["healing"]
    shield_without_heal_ratio = round(
        _clamp01(total_shield / max(total_shield + total_heal + 0.2, 0.2)), 4
    )

    matched_threats = tuple(
        rule
        for rule in knowledge.thane_pack.get("team_threats", [])
        if set(rule["enemies"]).issubset(canonical_enemies)
    )

    missing_slots = max(0, 5 - len(canonical_enemies))
    mean_hero_unc = sum(p.data_uncertainty for p in profiles) / max(len(profiles), 1)
    team_uncertainty = round(_clamp01(mean_hero_unc * 0.7 + 0.12 * missing_slots), 4)

    interactions = {
        "heal_amp_synergy": heal_amp_synergy,
        "cc_burst_synergy": cc_burst_synergy,
        "split_dive_pressure": split_dive_pressure,
        "magic_adc_shift": magic_adc_shift,
        "stealth_ambush_pressure": stealth_ambush_pressure,
        "shield_without_heal_ratio": shield_without_heal_ratio,
        "matched_team_threats_count": float(len(matched_threats)),
    }

    return TeamThreatEncoding(
        enemy_ids=canonical_enemies,
        heroes=tuple(profiles),
        fed_enemies=tuple(sorted(fed_set)),
        allies=canonical_allies,
        game_phase=game_phase,
        match_state=match_state,
        missing_enemy_slots=missing_slots,
        axis_sum=axis_sum,
        axis_max=axis_max,
        axis_top2_mean=axis_top2,
        interactions=interactions,
        matched_team_threats=matched_threats,
        team_uncertainty=team_uncertainty,
        context_flags={
            "missing_enemy_slots": missing_slots,
            "has_fed_enemy": bool(fed_set),
            "has_allies": bool(canonical_allies),
        },
    )
