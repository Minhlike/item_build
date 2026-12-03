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
    "zone_lock",
    "forced_drag",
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
    "lifesteal",
    "shield_to_heal",
    "self_shield",
    "ally_shield",
    "team_shield",
    "mana_shield",
    "mixed",
]

_SUPPRESSION_HEROES = {"aleister", "arum"}
_ULT_LOCKS: dict[str, CCType] = {"omen": "zone_lock", "roxie": "forced_drag"}
_CAMOUFLAGE_HEROES = {"elsu", "krizzix"}
_TRUE_STEALTH_HEROES = {"kaine", "ngo-khong", "quillen", "sinestrea"}

_RX_HEAL_NOISE = re.compile(
    r"\bthu\s+hồi\b|giảm hồi máu|giảm khả năng hồi|hạn chế hồi máu|trọng thương|heal_reduction|"
    r"hồi phục[^.;,]{0,30}(?:bị\s*giảm|giảm\s*đi|cấm|không\s*thể)|"
    r"hồi\s*(?:phục\s*|lại\s*)?(?:[\d.,/%+\s]{0,20})?(?:năng lượng|ma lực|nội năng|nộ|chiêu|phút|giây|tầng|thời gian|khí lực|điểm|linh lực)",
    re.I,
)
_RX_HEAL_PURE = re.compile(
    r"(?<!thu\s)\bhồi\s+(?:lại\s+)?(?:[\d.,/%+()\s]{1,30}|(?:1|một)\s+ph[ầấ]n\s+(?:sát\s*thương\s*gây\s*ra\s*thành\s*)?|lượng\s+)?máu\b|"
    r"hồi máu|hồi phục|hồi lượng máu|trị liệu|tự hồi|chuyển hóa thành máu|chuyển thành máu|\bheal\b",
    re.I,
)
_RX_LIFESTEAL = re.compile(r"hút máu|lifesteal", re.I)
_RX_HEAL = re.compile(r"hồi máu|hồi phục|hồi lượng máu|hút máu|trị liệu|tự hồi|chuyển hóa thành máu|chuyển thành máu|\bheal\b|lifesteal", re.I)
_RX_SHIELD_TO_HEAL = re.compile(r"chuyển hóa thành máu|chuyển thành máu|lá chắn.*thành máu", re.I)
_RX_SHIELD = re.compile(r"lá chắn|giáp ảo|lớp khiên|tạo khiên|nhận khiên|\bshield\b", re.I)
_RX_ANTI_HEAL = re.compile(
    r"giảm\s+(?:khả năng\s+)?hồi\s*(?:máu|phục)|trọng thương|heal_reduction|"
    r"hồi phục[^.;,]{0,30}(?:bị\s*giảm|giảm\s*đi)",
    re.I,
)
_RX_CC_IMMUNE = re.compile(r"miễn khống|không thể bị ngăn cản|không thể bị khống chế|không thể bị đánh ngắt|cc_immunity", re.I)
_RX_CLEANSE = re.compile(r"giải hiệu ứng|giải khống|xóa làm chậm|xóa bỏ hiệu ứng", re.I)
_RX_DMG_IMMUNE = re.compile(r"bất tử|miễn sát thương|miễn tử", re.I)
_RX_DMG_IMMUNE_CAVEAT = re.compile(
    r"(?:tránh giả định|chưa xác minh|không có|không phải|không xác nhận)[^.;]{0,35}(?:miễn sát thương|bất tử|miễn tử)",
    re.I,
)
_RX_DMG_REDUCT = re.compile(r"miễn thương|giảm sát thương nhận vào|giảm sát thương phải chịu", re.I)
_RX_UNTARGET = re.compile(r"không thể.*chọn|không bị chọn làm mục tiêu|untargetable", re.I)
_RX_STEALTH_NOISE = re.compile(
    r"(?:nhận diện|phát hiện|vô hiệu hóa|nhìn thấy|soi|kẻ địch)[^.;]{0,30}tàng hình|"
    r"(?:cái\s*)?bẫy[^.;]{0,50}(?:tàng hình|ẩn)|tầm nhìn[^.;]{0,25}tàng hình",
    re.I,
)
_RX_TRUE_WORD = re.compile(r"sát thương chuẩn", re.I)
_RX_OUT_OF_COMBAT_REGEN = re.compile(
    r"(?:ngoài giao tranh|rời\s+(?:khỏi\s+)?giao tranh)[^.;]{0,35}(?:hồi\s*(?:phục|máu)|tự hồi|cấp hồi phục)|"
    r"(?:hồi\s*(?:phục|máu)|tự hồi)[^.;]{0,35}(?:ngoài giao tranh|rời\s+(?:khỏi\s+)?giao tranh)|"
    r"ẩn thân.*tàng hình|trong trạng thái tàng hình",
    re.I,
)
_RX_SUSTAINED_COMBAT_HEAL = re.compile(
    r"mỗi\s*đòn\s*đánh|mỗi\s*lần[^.;]{0,45}trúng|mỗi\s*(?:\d+(?:[.,]\d+)?\s*)?giây|"
    r"nhặt\s*hoa|mỗi\s*(?:dấu\s*ấn|tướng|linh\s*thú|kẻ\s*địch|mục\s*tiêu|nhịp|tầng)|"
    r"đủ\s*(?:số\s*lần|\d+|bốn)\s*(?:đánh\s*trúng|dấu|điểm)|bốn\s*dấu\s*từ\s*chiêu|"
    r"giao\s*tranh\s*liên\s*tục[^.;]{0,40}hồi|nổ\s*vùng[^.;]{0,30}tự\s*hồi|"
    r"hạ\s*tướng|hồi[^.;]{0,40}liên\s*tục|hiệu\s*lực\s*hồi\s*gấp|cộng\s*dồn|"
    r"đạt\s*đủ\s*\d+\s*điểm.*hồi|hồi\s*lại[^.;]{0,45}sát\s*thương\s*gây\s*ra\s*thành\s*máu|"
    r"lượng\s*hút\s*máu.*tăng|trị\s*liệu.*tăng|mỗi\s*khi\s*(?:trúng|dùng|kích\s*hoạt)|"
    r"(?:\d+|một\s*nửa|nửa|vài)\s*(?:%?\s*máu\s*(?:tối\s*đa|đã\s*mất))",
    re.I,
)
_RX_NON_STACKING_HEAL_CAP = re.compile(
    r"không\s*khiến\s*máu\s*hồi\s*nhiều\s*hơn|không\s*cộng\s*thêm\s*hồi|không\s*cộng\s*dồn\s*hồi",
    re.I,
)
_RX_REPEAT_HEAL = re.compile(
    r"đòn thường cường hóa và tự hồi|linh thú chạm mục tiêu|"
    r"bốn dấu từ chiêu|mỗi\s*(?:nhịp|lần|nhát|đòn)\b[^.;]{0,55}(?:hồi|trúng)",
    re.I,
)


def _scope_bucket_mg(target_scope: str) -> str:
    t = (target_scope or "unknown").lower()
    if "allies" in t or "team" in t:
        return "team_allies"
    if "ally" in t:
        return "ally"
    if "self" in t:
        return "self"
    if "objective" in t:
        return "objectives"
    return "enemies"


def _infer_trigger_kind_mg(text: str, raw_prop: str = "") -> str:
    raw_low = (raw_prop or "").lower()
    t_low = (text or "").lower()
    if "empowered" in raw_low or "cường hóa:" in t_low or "cường hóa đòn" in t_low:
        return "empowered"
    if _RX_OUT_OF_COMBAT_REGEN.search(t_low):
        return "out_of_combat"
    if re.search(r"mỗi\s*(?:\d+(?:[.,]\d+)?\s*)?giây|trong\s+\d+(?:[.,]\d+)?\s*giây.*hồi", t_low):
        return "periodic"
    if re.search(r"hạ\s*gục|hạ\s*tướng|tham\s*gia\s*hạ", t_low):
        return "on_kill_assist"
    if re.search(
        r"mỗi\s*lần[^.;]{0,50}trúng|mỗi\s*đòn\s*đánh[^.;]{0,50}(?:hồi|tạo)|"
        r"đòn\s*đánh[^.;]{0,35}trúng[^.;]{0,35}(?:hồi|tạo)|nhặt\s*hoa|"
        r"mỗi\s*(?:tướng|mục\s*tiêu|kẻ\s*địch)\s*trúng|cú\s*đâm\s*trúng|"
        r"trúng\s*tướng\s*địch.*hồi|chém\s*trúng.*hồi",
        t_low,
    ):
        return "on_hit"
    if re.search(
        r"kích\s*hoạt|bật\s*chiêu|khi\s*sử\s*dụng|khi\s*tung|"
        r"cường\s*hóa\s*bản\s*thân[^.;]{0,70}hồi",
        t_low,
    ):
        return "on_cast"
    return "base"


def _compute_condition_key_mg(
    raw_prop: str,
    trigger_kind: str,
    timing: MechanismTiming | None = None,
    formula: dict[str, Any] | None = None,
) -> str:
    if raw_prop:
        parts = raw_prop.split(".")
        tail = re.sub(r"[^a-z0-9_-]", "", parts[-1].lower()) if len(parts) >= 2 else ""
        if tail and tail not in {
            "heal", "shield", "damage", "physical", "magic", "true", "stun",
            "slow", "hard_cc", "soft_cc", "passive", "skill-1", "skill-2", "skill-3",
        }:
            return tail
    if trigger_kind != "base":
        return trigger_kind
    if timing and timing.interval_s is not None:
        return f"periodic_{timing.interval_s}s"
    if formula and isinstance(formula, dict) and formula.get("terms"):
        bases = "_".join(sorted({str(t.get("basis", "")) for t in formula["terms"] if isinstance(t, dict)}))
        if bases:
            return f"formula_{bases}"[:40]
    return "base"


@dataclass(frozen=True)
class MechanismTiming:
    duration_s: float | None = None
    cooldown_s: float | None = None
    interval_s: float | None = None
    notes: str | None = None


@dataclass(frozen=True)
class MechanismNode:
    """Typed lossless skill/passive mechanism node (never coerces unknown values to zero)."""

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
    form_id: str = "base"
    effect_kind: str = "special"
    subtype: str = "special"
    condition_key: str = "base"
    trigger_kind: str = "base"
    has_formula: bool = False
    raw_prop: str = ""
    formula: dict[str, Any] | None = field(default=None, compare=False, hash=False)

    @property
    def repeats_heal_on_hit(self) -> bool:
        return self.trigger_kind == "on_hit" or bool(_RX_REPEAT_HEAL.search(f"{self.trigger} {self.detail}"))

    @property
    def heal_requires_stealth(self) -> bool:
        return "tàng hình" in self.detail.lower() and self.trigger_kind in {"base", "periodic", "out_of_combat"}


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
    # Lossless V3 multi-valued synthesis fields derived from MechanismNode objects
    damage_bases: tuple[str, ...] = ("unknown",)
    heal_mechanisms: tuple[str, ...] = ()
    heal_intensity: float = 0.0
    shield_mechanisms: tuple[str, ...] = ()
    shield_intensity: float = 0.0
    defense_states: tuple[str, ...] = ()
    cc_policies: tuple[str, ...] = ()
    form_ids: tuple[str, ...] = ("base",)
    prior_fallback_fields: tuple[str, ...] = ()
    node_sources: tuple[str, ...] = ()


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
    ra_reachable_heal: float = 0.0
    decision_evidence: tuple[dict[str, Any], ...] = ()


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
    if "target_missing_hp" in combined or re.search(r"máu (?:mục tiêu )?đã mất|hp đã mất", combined):
        return "target_missing_hp"
    if "target_current_hp" in combined or "máu hiện tại" in combined:
        return "target_current_hp"
    if "caster_max_hp" in combined or "caster_bonus_hp" in combined or "máu bản thân" in combined:
        return "caster_hp"
    if "cố định" in combined:
        return "fixed"
    if term_bases & {"ad", "bonus_ad", "unspecified_ad", "ap"}:
        return "attack_scaled"
    return "unknown"


def _layer_rank(layer: str) -> int:
    return {
        "LIVE_VN": 4,
        "official_undated_or_unresolved": 3,
        "community_or_unverified": 2,
        "inference": 1,
        "conflict": 0,
        "unknown": 0,
    }.get(layer, 1)


def _split_prop_form_skill(prop: str) -> tuple[str, str]:
    parts = prop.split(".")
    if parts[0] in {"light", "dark", "melee", "ranged", "crescent", "dual"} and len(parts) > 1:
        return parts[0], parts[1]
    if parts[0] == "skill-4":
        return "skill-4", "skill-4"
    return "base", parts[0]


def _unwrap_live_fact(fact: Any) -> tuple[dict[str, Any] | None, list[str]]:
    """Support both L1 unwrapped live dict and L2 wrapped {'value': {...}, 'evidence': [...]}."""
    if not isinstance(fact, dict):
        return None, []
    if isinstance(fact.get("value"), dict):
        return fact["value"], list(fact.get("evidence", []))
    if "effect" in fact or "damage_type" in fact or "formula" in fact:
        return fact, list(fact.get("evidence", []))
    return None, []


class MechanismKnowledgeGraph:
    """Lossless typed skill/passive knowledge graph with L1 -> L2 -> L3 -> V3 synthesis."""

    def __init__(self, knowledge: KnowledgeAdapter):
        self.knowledge = knowledge
        raw_v2 = json.loads(resolve_engine_data_path("hero_mechanisms_v2.json").read_text(encoding="utf-8"))
        self._priors: dict[str, dict[str, Any]] = raw_v2.get("heroes", {})
        v3_path = resolve_engine_data_path("hero_knowledge_v3.json")
        self._v3_heroes: dict[str, dict[str, Any]] = (
            json.loads(v3_path.read_text(encoding="utf-8")).get("heroes", {})
            if v3_path.exists()
            else {}
        )
        self._profile_cache: dict[str, HeroMechanismProfile] = {}

    def _extract_claim_nodes(
        self,
        hero_id: str,
        prop: str,
        val: dict[str, Any],
        layer: str,
        sources: list[str],
        source_tier: str,
    ) -> list[MechanismNode]:
        """Extract ALL concurrent MechanismNodes from a single claim without losing secondary effects."""
        form_id, skill_id = _split_prop_form_skill(prop)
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
        scope = _normalize_scope(val.get("target"))
        low_detail = detail.lower()
        src_str = f"{source_tier}:{','.join(sources) if sources else prop}"
        conf = LAYER_CONFIDENCE_WEIGHT.get(layer, 0.55)

        unknowns: list[str] = []
        if dtype == "unknown" and effect in {"damage", "empowered_attack", "special"}:
            unknowns.append("damage_type")
        if timing.duration_s is None and effect == "hard_cc":
            unknowns.append("cc_duration_s")
        if timing.cooldown_s is None and skill_id != "passive":
            unknowns.append("cooldown_s")

        out: list[MechanismNode] = []
        seen_sub: set[tuple[str, str, str, str]] = set()
        trig_kind = _infer_trigger_kind_mg(detail, prop)
        formula_obj = val.get("formula") if isinstance(val.get("formula"), dict) else None
        has_form = formula_obj is not None
        cond_key = _compute_condition_key_mg(prop, trig_kind, timing, formula_obj)
        sb = _scope_bucket_mg(scope)

        def _push(
            eff_kind: str,
            subtype: str,
            *,
            n_dtype: DamageType = "none",
            n_basis: DamageBasis = "none",
            n_cc: CCType = "none",
            n_cleanse: CleansePolicy = "not_applicable",
            n_conceal: ConcealmentType = "none",
            n_sustain: SustainType = "none",
        ) -> None:
            key = (eff_kind, subtype, cond_key, sb)
            if key in seen_sub:
                return
            seen_sub.add(key)
            out.append(
                MechanismNode(
                    hero_id=hero_id,
                    skill_id=skill_id,
                    mechanism_id=f"{hero_id}:{form_id}:{skill_id}:{eff_kind}:{subtype}:{cond_key}",
                    damage_type=n_dtype,
                    damage_basis=n_basis,
                    trigger=str(val.get("trigger") or "unknown"),
                    target_scope=scope,
                    timing=timing,
                    cc_type=n_cc,
                    cleanse_tenacity=n_cleanse,
                    concealment_defense=n_conceal,
                    sustain_type=n_sustain,
                    power_phase="unknown",
                    source=src_str,
                    version_tag=self.knowledge.patch_id,
                    evidence_layer=layer,
                    confidence=conf,
                    unknown_fields=tuple(unknowns),
                    detail=detail,
                    form_id=form_id,
                    effect_kind=eff_kind,
                    subtype=subtype,
                    condition_key=cond_key,
                    trigger_kind=trig_kind,
                    has_formula=has_form,
                    raw_prop=prop,
                    formula=formula_obj,
                )
            )

        # 1. Explicit typed damage component
        if dtype in {"physical", "magic", "true"}:
            _push("damage", dtype, n_dtype=dtype, n_basis=dmg_basis)

        # 2. Primary typed CC component
        if effect == "hard_cc":
            if hero_id in _SUPPRESSION_HEROES and skill_id == "skill-3":
                _push("cc", "suppression", n_cc="suppression", n_cleanse="uncleansable_no_tenacity")
            elif skill_id == "skill-3" and (lock := _ULT_LOCKS.get(hero_id)):
                _push("cc", lock, n_cc=lock, n_cleanse="uncleansable_no_tenacity")
            elif re.search(r"giam|không thể chọn", low_detail) and hero_id == "baldum":
                _push("cc", "trap_unverified", n_cc="trap_unverified", n_cleanse="unverified")
            elif re.search(r"hất|đẩy|kéo", low_detail):
                _push("cc", "displacement_knockup", n_cc="displacement_knockup", n_cleanse="tenacity_partial")
            elif re.search(r"đóng băng|hóa thạch", low_detail):
                _push("cc", "freeze", n_cc="freeze", n_cleanse="cleansable_and_tenacity")
            elif re.search(r"khiêu khích", low_detail):
                _push("cc", "taunt", n_cc="taunt", n_cleanse="cleansable_and_tenacity")
            elif re.search(r"câm lặng", low_detail) and not re.search(r"choáng|trói", low_detail):
                _push("cc", "soft_cc", n_cc="soft_cc", n_cleanse="cleansable_and_tenacity")
            else:
                _push("cc", "stun", n_cc="stun", n_cleanse="cleansable_and_tenacity")
        elif effect == "soft_cc":
            _push("cc", "soft_cc", n_cc="soft_cc", n_cleanse="cleansable_and_tenacity")

        # 3. Concealment / Defense states (independent checks!)
        cleaned_stealth = _RX_STEALTH_NOISE.sub(" ", low_detail)
        if effect == "camouflage" or (hero_id in _CAMOUFLAGE_HEROES and ("ngụy trang" in cleaned_stealth or "tàng hình" in cleaned_stealth or "ẩn mình" in cleaned_stealth)):
            _push("concealment", "camouflage", n_conceal="camouflage")
        elif effect == "stealth" or (hero_id in _TRUE_STEALTH_HEROES and "tàng hình" in cleaned_stealth):
            _push("concealment", "true_stealth", n_conceal="true_stealth")
        if effect == "untargetable" or (effect != "untargetable" and _RX_UNTARGET.search(detail) and hero_id != "baldum"):
            _push("concealment", "untargetable", n_conceal="untargetable")
        if effect == "cc_immunity" or _RX_CC_IMMUNE.search(detail):
            _push("defense", "cc_immunity", n_conceal="cc_immunity")
        if effect == "cleanse" or _RX_CLEANSE.search(detail):
            _push("defense", "cleanse")
        if effect == "damage_immunity" or _RX_DMG_IMMUNE.search(_RX_DMG_IMMUNE_CAVEAT.sub("", detail)):
            _push("defense", "damage_immunity")
        if effect == "damage_reduction" or _RX_DMG_REDUCT.search(detail):
            _push("defense", "damage_reduction")

        # 4. Healing & Shielding (strictly independent!)
        cleaned_heal = _RX_HEAL_NOISE.sub(" ", detail)
        if _RX_SHIELD_TO_HEAL.search(detail):
            _push("heal", "shield_to_heal", n_sustain="shield_to_heal")
        if effect == "lifesteal" or _RX_LIFESTEAL.search(cleaned_heal):
            _push("heal", "lifesteal", n_sustain="lifesteal")
        if effect == "heal" or (effect not in {"heal", "lifesteal"} and _RX_HEAL_PURE.search(cleaned_heal)):
            if scope in {"ally", "team_allies"} or "đồng minh" in cleaned_heal.lower():
                sub: SustainType = "team_heal" if ("nhiều" in low_detail or "cả hai" in low_detail or "vùng" in low_detail or scope == "team_allies") else "ally_heal"
            else:
                sub = "self_heal"
            _push("heal", sub, n_sustain=sub)
        if effect == "shield" or (effect != "shield" and _RX_SHIELD.search(detail)):
            sh_sub: SustainType = "team_shield" if scope == "team_allies" else ("ally_shield" if scope == "ally" else "self_shield")
            _push("shield", sh_sub, n_sustain=sh_sub)
        if effect == "resource" and "năng lượng chặn" in low_detail:
            _push("shield", "mana_shield", n_sustain="mana_shield")

        # 5. Combat modifiers / embedded true damage
        if effect == "heal_reduction" or _RX_ANTI_HEAL.search(detail):
            _push("modifier", "heal_reduction")
        if dtype != "true" and _RX_TRUE_WORD.search(detail):
            _push("damage", "true", n_dtype="true", n_basis=_infer_damage_basis_from_claim(val, detail))
        if effect == "critical" or "chí mạng" in low_detail:
            _push("modifier", "crit_modifier")
        if effect in {"armor_pen", "armor_reduction"} or "xuyên giáp" in low_detail:
            _push("modifier", effect if effect in {"armor_pen", "armor_reduction"} else "armor_pen")

        # 6. Fallback generic node only if nothing structured matched yet (preserves unknowns explicitly)
        if not out:
            _push(
                effect or "special",
                effect or "special",
                n_dtype=dtype,
                n_basis=dmg_basis,
            )
        return out

    def _merge_node(self, dedup_map: dict[tuple[str, str, str, str, str, str], MechanismNode], node: MechanismNode) -> None:
        key = (
            node.form_id,
            node.skill_id,
            node.effect_kind,
            node.subtype,
            node.condition_key or "base",
            _scope_bucket_mg(node.target_scope),
        )
        if key not in dedup_map:
            dedup_map[key] = node
            return
        cur = dedup_map[key]
        if _layer_rank(node.evidence_layer) > _layer_rank(cur.evidence_layer):
            dedup_map[key] = node
        elif _layer_rank(node.evidence_layer) == _layer_rank(cur.evidence_layer):
            # Upgrade unknown basis or missing formula if incoming resolves it cleanly
            if (cur.damage_basis == "unknown" and node.damage_basis != "unknown") or (not cur.has_formula and node.has_formula):
                dedup_map[key] = node

    def _ingest_v3_corpus_nodes(
        self, hero_id: str, dedup_map: dict[tuple[str, str, str, str, str, str], MechanismNode]
    ) -> bool:
        v3_hero = self._v3_heroes.get(hero_id)
        if not v3_hero:
            return False
        for sk in v3_hero.get("skills", []):
            f_id = str(sk.get("form_id", "base"))
            s_id = str(sk.get("skill_id", "unknown"))
            for eff in sk.get("effects", []):
                e_kind = str(eff.get("effect_kind", "special"))
                sub = str(eff.get("subtype", "special"))
                layer = str(eff.get("evidence_layer", "community_or_unverified"))
                dtype = str(eff.get("damage_type", "none"))
                if dtype not in {"physical", "magic", "true", "none", "unknown"}:
                    dtype = "unknown"
                basis = str(eff.get("damage_basis", "none"))
                if basis not in {
                    "fixed", "attack_scaled", "caster_hp", "target_max_hp", "target_current_hp",
                    "target_missing_hp", "mixed", "none", "unknown"
                }:
                    basis = "unknown"
                detail = str(eff.get("detail") or sk.get("original_description", ""))
                raw_p = str(eff.get("raw_prop") or "")
                if dtype in {"true", "magic", "physical"} and layer != "LIVE_VN" and not eff.get("formula"):
                    qualified = _infer_damage_basis_from_claim({}, detail)
                    if qualified in {"target_max_hp", "target_current_hp", "target_missing_hp"}:
                        basis = qualified
                if layer != "LIVE_VN" and sub == "damage_immunity" and not (
                    raw_p.endswith(".damage-immunity")
                    or _RX_DMG_IMMUNE.search(_RX_DMG_IMMUNE_CAVEAT.sub("", detail))
                ):
                    continue
                if sub == "heal_reduction" and "giảm hồi chiêu" in detail and not _RX_ANTI_HEAL.search(detail):
                    continue
                cc_t: CCType = sub if e_kind == "cc" and sub in {"soft_cc", "stun", "freeze", "taunt", "displacement_knockup", "suppression", "trap_unverified"} else "none"  # type: ignore[assignment]
                if e_kind == "cc" and s_id == "skill-3" and (lock := _ULT_LOCKS.get(hero_id)):
                    cc_t = lock
                    sub = lock
                cleanse: CleansePolicy = (
                    "uncleansable_no_tenacity"
                    if cc_t in {"suppression", "zone_lock", "forced_drag"}
                    else ("tenacity_partial" if cc_t == "displacement_knockup" else ("cleansable_and_tenacity" if cc_t != "none" else "not_applicable"))
                )
                conceal: ConcealmentType = "none"
                if e_kind == "concealment" and sub in {"true_stealth", "camouflage", "untargetable"}:
                    conceal = sub  # type: ignore[assignment]
                elif e_kind == "defense" and sub == "cc_immunity":
                    conceal = "cc_immunity"
                sustain: SustainType = sub if e_kind in {"heal", "shield"} and sub in {"minor_heal", "self_heal", "ally_heal", "team_heal", "lifesteal", "shield_to_heal", "self_shield", "ally_shield", "team_shield", "mana_shield"} else "none"  # type: ignore[assignment]
                t_raw = eff.get("timing") if isinstance(eff.get("timing"), dict) else {}
                cd_raw = t_raw.get("cooldown_s")
                timing = MechanismTiming(
                    duration_s=float(t_raw["duration_s"]) if isinstance(t_raw.get("duration_s"), (int, float)) else None,
                    cooldown_s=float(cd_raw.get("base") if isinstance(cd_raw, dict) else cd_raw) if isinstance(cd_raw.get("base") if isinstance(cd_raw, dict) else cd_raw, (int, float)) else None,
                    interval_s=float(t_raw["interval_s"]) if isinstance(t_raw.get("interval_s"), (int, float)) else None,
                )
                srcs = list(eff.get("sources", []))
                c_key = str(eff.get("condition_key") or "base")
                t_kind = str(eff.get("trigger_kind") or "base")
                has_f = isinstance(eff.get("formula"), dict)
                node = MechanismNode(
                    hero_id=hero_id,
                    skill_id=s_id,
                    mechanism_id=str(eff.get("effect_id") or f"{hero_id}:{f_id}:{s_id}:{e_kind}:{sub}:{c_key}"),
                    damage_type=dtype,  # type: ignore[arg-type]
                    damage_basis=basis,  # type: ignore[arg-type]
                    trigger=str(eff.get("trigger") or "unknown"),
                    target_scope=str(eff.get("target_scope") or "unknown"),
                    timing=timing,
                    cc_type=cc_t,
                    cleanse_tenacity=cleanse,
                    concealment_defense=conceal,
                    sustain_type=sustain,
                    power_phase="unknown",
                    source=f"V3:{','.join(srcs[:2]) if srcs else 'v3'}",
                    version_tag=self.knowledge.patch_id,
                    evidence_layer=layer,
                    confidence=float(eff.get("confidence", LAYER_CONFIDENCE_WEIGHT.get(layer, 0.70))),
                    unknown_fields=tuple(v3_hero.get("unknowns", ())) if layer != "LIVE_VN" else (),
                    detail=detail[:240],
                    form_id=f_id,
                    effect_kind=e_kind,
                    subtype=sub,
                    condition_key=c_key,
                    trigger_kind=t_kind,
                    has_formula=has_f,
                    raw_prop=raw_p,
                    formula=eff["formula"] if has_f else None,
                )
                self._merge_node(dedup_map, node)
        return True

    def get_hero_profile(self, hero_id: str) -> HeroMechanismProfile:
        if hero_id in self._profile_cache:
            return self._profile_cache[hero_id]

        l1 = self.knowledge.get_hero_l1(hero_id)
        prior = self._priors.get(hero_id, {})
        escalated_layers: list[str] = ["L1"]

        dedup_nodes: dict[tuple[str, str, str, str, str, str], MechanismNode] = {}
        counterplay_hint = ""

        def _ingest_pack(pack: dict[str, Any], tier_label: str) -> None:
            nonlocal counterplay_hint
            for prop, fact in pack.get("live", {}).items():
                val, ev_srcs = _unwrap_live_fact(fact)
                if isinstance(val, dict):
                    for node in self._extract_claim_nodes(hero_id, prop, val, "LIVE_VN", ev_srcs, tier_label):
                        self._merge_node(dedup_nodes, node)
            for prop, claims in pack.get("candidates", {}).items():
                if not isinstance(claims, list):
                    continue
                for cl in claims:
                    val = cl.get("value")
                    if prop.startswith("tactics.counterplay") and isinstance(val, str) and not counterplay_hint:
                        counterplay_hint = val
                    elif isinstance(val, dict):
                        layer = str(cl.get("evidence_layer", "community_or_unverified"))
                        for node in self._extract_claim_nodes(
                            hero_id, prop, val, layer, list(cl.get("evidence", [])), tier_label
                        ):
                            self._merge_node(dedup_nodes, node)

        _ingest_pack(l1, "L1")

        # Escalate to L2 -> L3 -> V3 for full kit fidelity (never overwriting LIVE_VN with lower layers)
        l2 = self.knowledge.get_hero_l2(hero_id)
        if l2 is not None:
            escalated_layers.append("L2")
            _ingest_pack(l2, "L2")
        l3 = self.knowledge.get_hero_canonical(hero_id)
        if l3 is not None:
            escalated_layers.append("L3")
            for prop, claims in l3.get("facts", {}).items():
                if prop in {"identity.roster"} or not isinstance(claims, list):
                    continue
                for cl in claims:
                    if str(cl.get("status", "")) == "SUPERSEDED":
                        continue  # Strictly preserve superseded separately; never inject into active reasoning!
                    val = cl.get("value")
                    if prop.startswith("tactics.counterplay") and isinstance(val, str) and not counterplay_hint:
                        counterplay_hint = val
                    elif isinstance(val, dict):
                        st = str(cl.get("status", "UNKNOWN"))
                        layer = "LIVE_VN" if st == "LIVE_VN" else "community_or_unverified"
                        for node in self._extract_claim_nodes(
                            hero_id, prop, val, layer, list(cl.get("evidence", [])), "L3"
                        ):
                            self._merge_node(dedup_nodes, node)

        if self._ingest_v3_corpus_nodes(hero_id, dedup_nodes):
            escalated_layers.append("V3")

        nodes = tuple(sorted(dedup_nodes.values(), key=lambda n: n.mechanism_id))

        # --- Lossless Synthesis directly from MechanismNodes (NEVER allow prior to override node evidence) ---
        prior_fallbacks: list[str] = []

        # 1. Damage types & Damage bases
        node_dtypes = tuple(sorted({n.damage_type for n in nodes if n.damage_type in {"physical", "magic", "true"}}))
        if node_dtypes:
            damage_types = node_dtypes
        elif prior.get("damage_types"):
            damage_types = tuple(prior["damage_types"])
            prior_fallbacks.append("damage_types")
        else:
            damage_types = ("unknown",)

        node_bases = tuple(
            sorted({n.damage_basis for n in nodes if n.effect_kind == "damage" and n.damage_basis not in {"none", "unknown"}})
        )
        # Note: for true damage %HP detection, check true damage nodes specifically first
        true_bases = [n.damage_basis for n in nodes if n.damage_type == "true" and n.damage_basis not in {"none", "unknown"}]
        if node_bases:
            damage_bases = node_bases
            # Pick highest-risk scalar summary basis for backwards compatibility without overwriting tuple
            if any(b in {"target_max_hp", "target_current_hp", "target_missing_hp"} for b in true_bases):
                scalar_basis = next(b for b in true_bases if b in {"target_max_hp", "target_current_hp", "target_missing_hp"})
            elif true_bases:
                scalar_basis = true_bases[0]
            elif any(b in {"target_max_hp", "target_current_hp", "target_missing_hp"} for b in node_bases):
                scalar_basis = next(b for b in node_bases if b in {"target_max_hp", "target_current_hp", "target_missing_hp"})
            else:
                scalar_basis = node_bases[0]
        elif prior.get("damage_basis") and prior.get("damage_basis") != "unknown":
            scalar_basis = str(prior["damage_basis"])
            damage_bases = (scalar_basis,)
            prior_fallbacks.append("damage_basis")
        else:
            damage_bases = ("unknown",)
            scalar_basis = "unknown"

        # 2. Crowd Control & Cleanse policies
        cc_order = ("suppression", "zone_lock", "forced_drag", "displacement_knockup", "stun", "freeze", "taunt", "trap_unverified", "soft_cc")
        node_ccs = [c for c in cc_order if any(n.cc_type == c for n in nodes)]
        if node_ccs:
            cc_types = tuple(node_ccs)
            cc_policies = tuple(sorted({n.cleanse_tenacity for n in nodes if n.cc_type != "none" and n.cleanse_tenacity != "not_applicable"}))
            cleanse_policy = (
                "uncleansable_no_tenacity"
                if "suppression" in cc_types
                else (
                    "cleansable_and_tenacity"
                    if any(c in {"stun", "freeze", "taunt"} for c in cc_types)
                    else ("tenacity_partial" if "displacement_knockup" in cc_types else (cc_policies[0] if cc_policies else "not_applicable"))
                )
            )
        elif prior.get("cc_types") and prior.get("cc_types") != ["none"]:
            cc_types = tuple(prior["cc_types"])
            cleanse_policy = str(prior.get("cleanse_tenacity", "not_applicable"))
            cc_policies = (cleanse_policy,) if cleanse_policy != "not_applicable" else ()
            prior_fallbacks.append("cc_types")
        else:
            cc_types = ("none",)
            cc_policies = ()
            cleanse_policy = "not_applicable"

        # 3. Concealment & Defense states (multi-valued, never collapses untargetable + cc_immunity)
        def_states_set = (
            {
                n.concealment_defense
                for n in nodes
                if n.concealment_defense != "none"
            }
            | {
                n.subtype
                for n in nodes
                if n.effect_kind == "defense" and n.subtype in {"cc_immunity", "cleanse", "damage_immunity", "damage_reduction"}
            }
        )
        if hero_id not in _TRUE_STEALTH_HEROES and "true_stealth" in def_states_set:
            def_states_set.discard("true_stealth")
            if hero_id in _CAMOUFLAGE_HEROES:
                def_states_set.add("camouflage")
        if hero_id in _TRUE_STEALTH_HEROES and "true_stealth" not in def_states_set and prior.get("concealment_defense") == "true_stealth":
            def_states_set.add("true_stealth")
            prior_fallbacks.append("concealment_defense")
        defense_states = tuple(sorted(def_states_set))
        if hero_id in _TRUE_STEALTH_HEROES and "true_stealth" in defense_states:
            conceal_scalar = "true_stealth"
        elif "camouflage" in defense_states:
            conceal_scalar = "camouflage"
        elif "untargetable" in defense_states:
            conceal_scalar = "untargetable"
        elif "cc_immunity" in defense_states:
            conceal_scalar = "cc_immunity"
        elif prior.get("concealment_defense") and prior.get("concealment_defense") != "none":
            conceal_scalar = str(prior["concealment_defense"])
            defense_states = (conceal_scalar,)
            prior_fallbacks.append("concealment_defense")
        else:
            conceal_scalar = "none"

        # 4. Healing & Shielding strictly separated (NO single-valued sustain_type overwrite!)
        heal_nodes = [n for n in nodes if n.effect_kind == "heal" or n.sustain_type in {"self_heal", "ally_heal", "team_heal", "minor_heal", "lifesteal", "shield_to_heal"}]
        shield_nodes = [n for n in nodes if n.effect_kind == "shield" or n.sustain_type in {"self_shield", "ally_shield", "team_shield", "mana_shield"}]

        heal_mechanisms = tuple(sorted({n.subtype if n.effect_kind == "heal" else n.sustain_type for n in heal_nodes}))
        shield_mechanisms = tuple(sorted({n.subtype if n.effect_kind == "shield" else n.sustain_type for n in shield_nodes}))

        # Compute real active heal intensity strictly from skill/mechanism nodes (prior NEVER overrides nodes)
        heal_intensity = 0.0
        extra_unknowns: list[str] = list(l1.get("unknown", []))
        if heal_nodes:
            heal_skills = {(n.form_id, n.skill_id) for n in heal_nodes}
            # Group distinct trigger semantics per skill so cast+on_hit (Lu Bu S3) and base+empowered (Biron S1) add independently without counting L1/L3 aliases twice
            heal_triggers = {(n.form_id, n.skill_id, n.trigger_kind) for n in heal_nodes}
            all_lifesteal_only = all(n.subtype == "lifesteal" for n in heal_nodes)
            out_of_combat_only = all(_RX_OUT_OF_COMBAT_REGEN.search(n.detail) or n.trigger_kind == "out_of_combat" for n in heal_nodes)
            stealth_window_only = (
                len(heal_skills) == 1
                and not any(m in {"team_heal", "ally_heal", "shield_to_heal"} for m in heal_mechanisms)
                and any(re.search(r"tàng hình[^.;]{0,65}hồi\s*máu|trong\s*trạng\s*thái\s*tàng\s*hình", n.detail, re.I) for n in heal_nodes)
            )
            on_kill_only = all(n.trigger_kind == "on_kill_assist" for n in heal_nodes)
            has_team_heal = any(m in {"team_heal", "ally_heal"} for m in heal_mechanisms)
            has_shield_conv = "shield_to_heal" in heal_mechanisms
            has_non_ult_active = any(n.skill_id in {"passive", "skill-1", "skill-2"} for n in heal_nodes)
            has_multi_target_cap = any(_RX_NON_STACKING_HEAL_CAP.search(n.detail) for n in heal_nodes)
            has_sustained_trigger = (not has_multi_target_cap) and any(
                n.trigger_kind in {"on_hit", "periodic"} or _RX_SUSTAINED_COMBAT_HEAL.search(n.detail)
                for n in heal_nodes
            )
            has_quant_evidence = any(
                n.has_formula or n.timing.interval_s is not None or n.timing.duration_s is not None
                or bool(re.search(r"%\s*máu", n.detail, re.I))
                for n in heal_nodes
            )
            if not any(n.has_formula and n.evidence_layer == "LIVE_VN" for n in heal_nodes):
                if "heal_quantitative_unverified" not in extra_unknowns:
                    extra_unknowns.append("heal_quantitative_unverified")

            if all_lifesteal_only:
                raw_hi = 0.18 if len(heal_skills) == 1 else 0.32
            elif out_of_combat_only:
                raw_hi = 0.14
            elif stealth_window_only:
                raw_hi = 0.28
            elif on_kill_only:
                raw_hi = 0.24
            else:
                # Active combat heal intensity weighted by distinct skill/trigger mechanisms, team scope, repeatability, and quantitative basis
                effective_mechs = sum(0.5 if n_tk == "on_kill_assist" else 1.0 for (_, _, n_tk) in heal_triggers)
                raw_hi = 0.18 + 0.14 * min(effective_mechs, 3.0)
                if has_team_heal:
                    raw_hi += 0.26
                if has_shield_conv:
                    raw_hi += 0.14
                if has_sustained_trigger:
                    raw_hi += 0.22
                if has_quant_evidence:
                    raw_hi += 0.08
                # Single skill-3 ult heal without separate cast+on_hit loop, or explicitly capped multi-target ult heal (e.g. Ryoma S3, Ormarr S3) stays <= 0.34
                non_base_triggers = {tk for _, _, tk in heal_triggers if tk != "base"}
                if len(heal_skills) == 1 and not has_team_heal and not has_non_ult_active and (has_multi_target_cap or len(non_base_triggers) < 2):
                    raw_hi = min(raw_hi, 0.34)
            heal_intensity = round(_clamp01(raw_hi), 4)
        elif prior.get("sustain_type") in {"self_heal", "ally_heal", "team_heal", "minor_heal"}:
            # Explicit heuristic fallback ONLY when zero heal skill nodes exist
            tier_map = {"none": 0.0, "minor": 0.20, "moderate": 0.45, "heavy": 0.72}
            heal_intensity = tier_map.get(str(prior.get("sustain_tier", "minor")), 0.20)
            prior_fallbacks.append("heal_intensity_prior_heuristic")

        shield_intensity = 0.0
        if shield_nodes:
            sh_mechs = {
                (n.form_id, n.skill_id, "base" if n.raw_prop.endswith(".shield") else n.condition_key)
                for n in shield_nodes
            }
            has_team_sh = any(m in {"team_shield", "ally_shield"} for m in shield_mechanisms)
            has_sh_quant = any(
                n.has_formula or n.timing.duration_s is not None or bool(re.search(r"%\s*máu", n.detail, re.I))
                for n in shield_nodes
            )
            raw_si = 0.28 + 0.14 * min(len(sh_mechs), 3) + (0.24 if has_team_sh else 0.0) + (0.08 if has_sh_quant else 0.0)
            shield_intensity = round(_clamp01(raw_si), 4)
        elif prior.get("sustain_type") in {"self_shield", "ally_shield", "team_shield", "mana_shield"}:
            sh_map = {"none": 0.0, "minor": 0.26, "moderate": 0.50, "heavy": 0.76}
            shield_intensity = sh_map.get(str(prior.get("sustain_tier", "moderate")), 0.45)
            prior_fallbacks.append("shield_intensity_prior_heuristic")

        # Backwards-compatible scalar sustain_type / sustain_tier (NEVER drops heal when shield is present!)
        if heal_mechanisms and shield_mechanisms:
            sustain_type = "mixed"
        elif heal_mechanisms:
            if "team_heal" in heal_mechanisms:
                sustain_type = "team_heal"
            elif "ally_heal" in heal_mechanisms:
                sustain_type = "ally_heal"
            else:
                sustain_type = "self_heal" if heal_intensity >= 0.35 else "minor_heal"
        elif shield_mechanisms:
            sustain_type = shield_mechanisms[0]
        else:
            sustain_type = "none"

        top_sust = max(heal_intensity, shield_intensity)
        sustain_tier = (
            "heavy" if top_sust >= 0.65 else ("moderate" if top_sust >= 0.42 else ("minor" if top_sust > 0.0 else "none"))
        )

        # 5. Anti-heal & Crit user (derived from nodes first, prior fallback only if absent)
        node_anti_heal = any(n.effect_kind == "modifier" and n.subtype == "heal_reduction" for n in nodes)
        anti_heal_user = node_anti_heal or bool(prior.get("anti_heal_user", False))
        if not node_anti_heal and prior.get("anti_heal_user"):
            prior_fallbacks.append("anti_heal_user")

        node_crit = any(n.effect_kind == "modifier" and n.subtype == "crit_modifier" for n in nodes)
        crit_user = node_crit or bool(prior.get("crit_user", False))
        if not node_crit and prior.get("crit_user"):
            prior_fallbacks.append("crit_user")

        # 6. Tactical / qualitative metadata (derived where grounded, fallback otherwise)
        for fld in ("combat_style", "ra_reachable", "attack_speed_dependent", "dive_threat", "power_phase", "is_magic_carry"):
            if fld in prior:
                prior_fallbacks.append(fld)

        is_magic_carry = bool(prior.get("is_magic_carry", False)) and ("magic" in damage_types)
        combat_style = str(prior.get("combat_style", "unknown"))
        ra_reachable = str(prior.get("ra_reachable", "medium"))
        as_dep = str(prior.get("attack_speed_dependent", "unknown"))
        dive_threat = bool(prior.get("dive_threat", False)) or any(n.subtype == "dash" for n in nodes)
        power_phase = str(prior.get("power_phase", "unknown"))

        form_ids = tuple(sorted({n.form_id for n in nodes} | {"base"}))
        node_sources = tuple(sorted({n.source for n in nodes if n.source}))[:12]

        # Honest provenance & confidence aggregated directly from nodes
        has_live_vn = any(n.evidence_layer == "LIVE_VN" for n in nodes)
        avg_conf = round(sum(n.confidence for n in nodes) / max(len(nodes), 1), 3)
        if has_live_vn:
            top_layer = "official_undated_or_unresolved" if any(n.evidence_layer != "LIVE_VN" for n in nodes) else "LIVE_VN"
        else:
            top_layer = str(prior.get("supplement_evidence_layer", "community_or_unverified")) if prior else "community_or_unverified"
        if top_layer == "inference":
            avg_conf = round(min(avg_conf, 0.55), 3)
        elif top_layer == "community_or_unverified":
            avg_conf = round(min(avg_conf, 0.65), 3)
        supp_layer = str(prior.get("supplement_evidence_layer", prior.get("evidence_layer", "inference"))) if prior else "unknown"

        profile = HeroMechanismProfile(
            hero_id=hero_id,
            name=l1["name"],
            nodes=nodes,
            damage_types=damage_types,
            damage_basis=scalar_basis,
            combat_style=combat_style,
            cc_types=cc_types,
            cleanse_tenacity=cleanse_policy,
            concealment_defense=conceal_scalar,
            sustain_type=sustain_type,
            sustain_tier=sustain_tier,
            ra_reachable=ra_reachable,
            attack_speed_dependent=as_dep,
            crit_user=crit_user,
            dive_threat=dive_threat,
            anti_heal_user=anti_heal_user,
            power_phase=power_phase,
            counterplay_hint=counterplay_hint,
            escalated_layers=tuple(escalated_layers),
            unknown_fields=tuple(extra_unknowns),
            evidence_layer=top_layer,
            confidence=avg_conf,
            is_magic_carry=is_magic_carry,
            supplement_layer=supp_layer,
            note=prior.get("note"),
            damage_bases=damage_bases,
            heal_mechanisms=heal_mechanisms,
            heal_intensity=heal_intensity,
            shield_mechanisms=shield_mechanisms,
            shield_intensity=shield_intensity,
            defense_states=defense_states,
            cc_policies=cc_policies,
            form_ids=form_ids,
            prior_fallback_fields=tuple(sorted(set(prior_fallbacks))),
            node_sources=node_sources,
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
        ordered_ids = tuple(sorted(enemy_ids))
        fed_set = set(fed_enemies or [])
        profiles = tuple(self.get_hero_profile(hid) for hid in ordered_ids)

        phys_sum = magic_sum = fixed_true_sum = hp_true_sum = 0.0
        magic_burst = magic_poke = crit_sum = 0.0
        magic_carries: list[str] = []
        real_heal_sum = ra_reachable_heal = shield_sum = 0.0
        cleansable_cc_sum = suppress_score = 0.0
        heavy_healers: list[str] = []
        shield_heroes: list[str] = []
        cleansable_cc_heroes: list[str] = []
        suppression_heroes: list[str] = []
        displacement_heroes: list[str] = []
        true_stealth_heroes: list[str] = []
        camouflage_heroes: list[str] = []
        untargetable_heroes: list[str] = []
        as_carries: list[str] = []
        ability_carries: list[str] = []
        decision_evidence: list[dict[str, Any]] = []

        enhanced_hero_profiles = []
        base_by_id = {p.hero_id: p for p in base_threat.heroes}
        for prof in profiles:
            w = 1.45 if prof.hero_id in fed_set else 1.0
            base_p = base_by_id[prof.hero_id]
            sc = dict(base_p.scores)

            # 1. Damage types & bases synthesized directly from MechanismNodes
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
                has_hp_pct = any(b in {"target_max_hp", "target_current_hp", "target_missing_hp"} for b in prof.damage_bases)
                if has_hp_pct and prof.hero_id != "hayate":
                    sc["true_dmg"] = max(sc["true_dmg"], 0.55)
                    sc["hp_scaled"] = max(sc["hp_scaled"], 0.65)
                    hp_true_sum += 0.65 * w
                else:
                    sc["true_dmg"] = max(sc["true_dmg"], 0.55)
                    sc["fixed_dmg"] = max(sc["fixed_dmg"], 0.55)
                    if prof.hero_id == "hayate":
                        sc["hp_scaled"] = 0.0
                    fixed_true_sum += 0.55 * w

            # 2. Lossless Independent Healing vs Shielding (NEVER clamps real heal due to coexisting shield!)
            if prof.heal_mechanisms and prof.heal_intensity > 0.0:
                # Calibrate sc["healing"] directly from node-backed heal_intensity
                sc["healing"] = max(sc["healing"], prof.heal_intensity) if prof.heal_intensity >= 0.40 else min(sc["healing"], prof.heal_intensity)
                real_heal_sum += prof.heal_intensity * w
                reach_w = {"high": 1.0, "medium": 0.75, "low": 0.25}.get(prof.ra_reachable, 0.60)
                if prof.heal_intensity >= 0.42:
                    heavy_healers.append(prof.hero_id)
                    ra_reachable_heal += prof.heal_intensity * reach_w * w
            elif not prof.heal_mechanisms and prof.shield_mechanisms:
                # Only guard against shield-only false positives (Alice, Zip, Aya, Lumburr) when NO heal mechanism exists!
                sc["healing"] = min(sc["healing"], 0.12)

            if prof.shield_mechanisms and prof.shield_intensity > 0.0:
                sc["shielding"] = max(sc["shielding"], prof.shield_intensity)
                shield_sum += prof.shield_intensity * w
                if prof.shield_intensity >= 0.45:
                    shield_heroes.append(prof.hero_id)

            # 3. CC separation: Suppression vs Cleansable CC vs Displacement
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

            # 4. Concealment & Defense states (multi-valued!)
            if ("true_stealth" in prof.defense_states or prof.concealment_defense == "true_stealth") and prof.hero_id in _TRUE_STEALTH_HEROES:
                sc["stealth"] = max(sc["stealth"], 0.80)
                sc["carry_access"] = max(sc["carry_access"], 0.72)
                true_stealth_heroes.append(prof.hero_id)
            elif "camouflage" in prof.defense_states or prof.concealment_defense == "camouflage":
                sc["stealth"] = 0.0
                camouflage_heroes.append(prof.hero_id)
            if "untargetable" in prof.defense_states or prof.concealment_defense == "untargetable":
                if prof.hero_id not in true_stealth_heroes:
                    sc["stealth"] = 0.0
                untargetable_heroes.append(prof.hero_id)
                sc["dive"] = max(sc["dive"], 0.55)
                sc["cc_immunity"] = max(sc["cc_immunity"], 0.45)
            if "cc_immunity" in prof.defense_states:
                sc["cc_immunity"] = max(sc["cc_immunity"], 0.42)

            # 5. AS dependency, Crit, Dive, Anti-Heal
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

            # Record traceable source -> skill -> effect evidence for decision_trace
            decision_evidence.append(
                {
                    "hero_id": prof.hero_id,
                    "hero_name": prof.name,
                    "forms": list(prof.form_ids),
                    "damage_types": list(prof.damage_types),
                    "damage_bases": list(prof.damage_bases),
                    "heal_mechanisms": list(prof.heal_mechanisms),
                    "heal_intensity": prof.heal_intensity,
                    "shield_mechanisms": list(prof.shield_mechanisms),
                    "shield_intensity": prof.shield_intensity,
                    "cc_types": list(prof.cc_types),
                    "defense_states": list(prof.defense_states),
                    "prior_fallback_fields": list(prof.prior_fallback_fields),
                    "skills_and_sources": [
                        {
                            "skill_id": n.skill_id,
                            "form_id": n.form_id,
                            "effect": f"{n.effect_kind}:{n.subtype}",
                            "evidence_layer": n.evidence_layer,
                            "source": n.source,
                        }
                        for n in prof.nodes
                        if n.effect_kind in {"damage", "heal", "shield", "cc", "concealment", "defense"}
                    ][:8],
                }
            )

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

        cc_burst = _clamp01(0.55 * min(1.0, axis_max["hard_cc"]) + 0.45 * min(1.0, axis_max["burst"]))
        heal_amp = _clamp01((real_heal_sum - 0.35) / 1.1) if heavy_healers else 0.0
        stealth_pressure = _clamp01(0.85 if true_stealth_heroes else 0.0)
        shield_no_heal = (
            _clamp01(shield_sum / max(shield_sum + real_heal_sum, 0.25))
            if shield_sum > 0.25 and real_heal_sum < 0.45
            else 0.0
        )
        ra_app = round(_clamp01(ra_reachable_heal / max(real_heal_sum, 0.25)), 4) if heavy_healers else 0.0
        enhanced_interactions = {
            **base_threat.interactions,
            "cc_burst_synergy": round(cc_burst, 4),
            "heal_amp_synergy": round(heal_amp, 4),
            "stealth_ambush_pressure": round(stealth_pressure, 4),
            "shield_without_heal_ratio": round(shield_no_heal, 4),
            "cleansable_cc_chain": round(_clamp01(cleansable_cc_sum / 1.8), 4),
            "suppression_present": 1.0 if suppression_heroes else 0.0,
            "ra_applicability": ra_app,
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
            ra_applicability=ra_app,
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
            ra_reachable_heal=round(ra_reachable_heal, 4),
            decision_evidence=tuple(decision_evidence),
        )
