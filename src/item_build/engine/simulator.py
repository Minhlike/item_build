from __future__ import annotations

import heapq
from dataclasses import dataclass, field
from typing import Any, Literal

from .knowledge import CDR_CAP, KnowledgeAdapter
from .threat import TeamThreatEncoding

SURROGATE_MODEL_KIND = "calibrated_surrogate_vn_partial"

DamageKind = Literal["physical", "magic", "true"]
TroyState = Literal["full", "partial", "broken", "unavailable"]
ActiveState = Literal["ready", "cooldown"]


@dataclass(frozen=True)
class ShieldStateConfig:
    """Explicit initial availability for shields/actives (never assume all ready at t=0)."""

    troy_state: TroyState = "full"
    support_active_state: ActiveState = "ready"
    ktq_state: ActiveState = "ready"
    gaia_state: ActiveState = "ready"


@dataclass(frozen=True)
class SimAssumptions:
    """Auditable surrogate assumptions calibrated where direct VN client evidence exists."""

    thane_base_scale: float = 1.0  # ±20% sensitivity perturbation
    # Verified directly from VN client stat panels D-01 (photo_3..5, 2026-11-29)
    base_hp_lv1: float = 3835.0
    hp_per_lvl: float = 380.0
    base_armor_lv1: float = 166.0
    armor_per_lvl: float = 29.0
    base_mr_lv1: float = 80.0
    mr_per_lvl: float = 13.5
    troy_shield_mode: Literal["low", "interpolated", "high"] = "interpolated"
    troy_shield_scale: float = 1.0
    than_khien_shield_mode: Literal["low", "interpolated", "high"] = "interpolated"
    ktq_base_mode: Literal["low", "interpolated", "high"] = "interpolated"
    ktq_shield_scale: float = 1.0
    ktq_price_override: int | None = 2040
    # Video 4 (14-33-25) & photo_7: Huyet thong +5% per 10% missing HP (no 25% cap stated in VN shop)
    gaia_bloodline_max_amp: float = 0.45
    ra_antiheal_uptime_scale: float = 1.0
    # Verified from VN client HUD mitigation display D-11 (photo_3..5) & Video 5 Valhein hits
    armor_k: float = 600.0
    pen_multiplier: float = 1.0
    pen_order: Literal["aov_flat_then_pct", "pct_then_flat"] = "aov_flat_then_pct"
    cdr_cap: float = CDR_CAP
    candidate_weight_scale: float = 1.0
    # Unverified Thane passive hypotheses exposed to sensitivity analysis
    thane_passive_heal_ratio: float = 0.18
    thane_passive_icd_s: float = 75.0
    thane_passive_ready_at_start: bool = True
    # V4 tactical ult DR window & scenario suite toggle
    thane_ult_dr_ratio: float = 0.25
    thane_ult_dr_duration_s: float = 2.0
    enable_v4_scenarios: bool = True


DEFAULT_ASSUMPTIONS = SimAssumptions()


@dataclass
class CombatState:
    max_hp: float
    hp: float
    base_armor: float
    base_mr: float
    armor_k: float = 600.0
    pen_order: Literal["aov_flat_then_pct", "pct_then_flat"] = "aov_flat_then_pct"
    physical_mitigation: float = 0.0  # e.g., Giay ho ve 0.10 (applied once)
    move_speed: float = 440.0
    magic_shield_max: float = 0.0
    magic_shield: float = 0.0
    magic_shield_end: float = -1.0
    general_shield: float = 0.0
    general_shield_end: float = -1.0
    has_gaia: bool = False
    gaia_ready_at: float = 0.0
    gaia_bloodline_max_amp: float = 0.25
    has_phu_chu: bool = False
    last_hit_at: float = -99.0
    has_khien_thanh_quang: bool = False
    ktq_ready_at: float = 0.0
    ktq_base_shield: float = 350.0
    ktq_shield_scale: float = 1.0
    ktq_has_ally_nearby: bool = True
    has_hercule: bool = False
    hercule_ready_at: float = 0.0
    hercule_shield: float = 1200.0
    has_giap_ho_menh: bool = False
    revive_charges: int = 0
    thane_passive_ready_at: float = 0.0
    thane_passive_end: float = -1.0
    thane_passive_heal_ratio: float = 0.18
    thane_passive_icd_s: float = 75.0
    thane_ult_ready_at: float = 999.0
    thane_ult_end: float = -1.0
    thane_ult_dr_ratio: float = 0.0
    thane_ult_dr_duration_s: float = 2.0
    anti_heal_windows: list[tuple[float, float, float]] = field(default_factory=list)
    # Tracking
    total_damage_taken: float = 0.0
    total_healed: float = 0.0
    total_shield_absorbed: float = 0.0
    troy_absorbed: float = 0.0
    ally_shield_granted: float = 0.0
    deaths: int = 0
    trace: list[dict[str, Any]] = field(default_factory=list)


@dataclass(frozen=True)
class SimEvent:
    time_s: float
    kind: Literal[
        "damage",
        "heal",
        "shield",
        "anti_heal_window",
        "phu_chu_tick",
        "gaia_tick",
        "troy_state_set",
    ]
    payload: dict[str, Any]


def _effective_defense(
    base_def: float,
    armor_red: float,
    pct_pen: float,
    flat_pen: float,
    pen_order: Literal["aov_flat_then_pct", "pct_then_flat"] = "aov_flat_then_pct",
    flat_red: float = 0.0,
) -> float:
    """Compute effective defense.

    Tests AoV candidate order (% reduction -> flat reduction -> flat pierce -> % pierce)
    as an unverified hypothesis pending VN client test (D-11), not confirmed truth.
    """
    after_pct_red = max(0.0, base_def * (1.0 - armor_red))
    after_flat_red = max(0.0, after_pct_red - flat_red)
    if pen_order == "aov_flat_then_pct":
        after_flat_pierce = max(0.0, after_flat_red - flat_pen)
        return max(0.0, after_flat_pierce * (1.0 - pct_pen))
    after_pct_pierce = max(0.0, after_flat_red * (1.0 - pct_pen))
    return max(0.0, after_pct_pierce - flat_pen)


def _def_mitigation(eff_def: float, armor_k: float = 600.0) -> float:
    return eff_def / (eff_def + armor_k)


def _active_anti_heal(windows: list[tuple[float, float, float]], t: float) -> float:
    active = [red for start, end, red in windows if start <= t < end]
    return max(active, default=0.0)


def simulate_timeline(
    state: CombatState,
    events: list[SimEvent],
    *,
    duration_s: float = 10.0,
    record_trace: bool = False,
) -> CombatState:
    """Event-driven surrogate combat simulation preserving core AoV mechanical invariants."""
    pq: list[tuple[float, int, SimEvent]] = []
    seq = 0
    for ev in events:
        heapq.heappush(pq, (ev.time_s, seq, ev))
        seq += 1

    if state.has_phu_chu:
        t = 2.0
        while t <= duration_s + 1e-6:
            heapq.heappush(pq, (t, seq, SimEvent(t, "phu_chu_tick", {})))
            seq += 1
            t += 2.0

    while pq:
        t, _, ev = heapq.heappop(pq)
        if state.hp <= 0 and state.deaths > 0 and not state.has_giap_ho_menh:
            break

        if t >= state.magic_shield_end:
            state.magic_shield = 0.0
        if t >= state.general_shield_end:
            state.general_shield = 0.0

        if ev.kind == "troy_state_set":
            t_state = ev.payload.get("state", "broken")
            if t_state in {"broken", "unavailable"}:
                state.magic_shield = 0.0
                state.magic_shield_end = -1.0
            elif t_state == "partial":
                state.magic_shield = state.magic_shield_max * 0.5
                state.magic_shield_end = t + 10.0
            elif t_state == "full":
                state.magic_shield = state.magic_shield_max
                state.magic_shield_end = t + 15.0

        elif ev.kind == "anti_heal_window":
            start_s = float(ev.payload.get("start_s", t))
            end_s = float(ev.payload.get("end_s", t + 3.0))
            red = max(0.0, min(1.0, float(ev.payload.get("reduction", 0.0))))
            if end_s > start_s:
                state.anti_heal_windows.append((start_s, end_s, red))

        elif ev.kind == "shield":
            amt = float(ev.payload.get("amount", 0.0))
            dur = float(ev.payload.get("duration_s", 3.0))
            stype = ev.payload.get("shield_type", "general")
            if stype == "magic":
                state.magic_shield = max(state.magic_shield, amt)
                state.magic_shield_end = max(state.magic_shield_end, t + dur)
            else:
                state.general_shield = max(state.general_shield, amt)
                state.general_shield_end = max(state.general_shield_end, t + dur)

        elif ev.kind == "heal":
            if ev.payload.get("condition_met", True) and state.hp > 0:
                raw_heal = float(ev.payload.get("amount", 0.0))
                red = _active_anti_heal(state.anti_heal_windows, t)
                effective = min(state.max_hp - state.hp, max(0.0, raw_heal * (1.0 - red)))
                state.hp += effective
                state.total_healed += effective
                if record_trace:
                    state.trace.append(
                        {"t": t, "event": "heal", "raw": raw_heal, "anti_heal": red, "effective": round(effective, 1)}
                    )

        elif ev.kind == "phu_chu_tick":
            if state.hp > 0:
                out_of_combat = (t - state.last_hit_at) >= 3.0
                coeff = 0.04 if out_of_combat else 0.01
                raw_heal = state.max_hp * coeff
                red = _active_anti_heal(state.anti_heal_windows, t)
                effective = min(state.max_hp - state.hp, raw_heal * (1.0 - red))
                state.hp += effective
                state.total_healed += effective

        elif ev.kind == "gaia_tick":
            if state.hp > 0:
                raw_heal = float(ev.payload.get("amount", 0.0))
                missing_ratio = max(0.0, (state.max_hp - state.hp) / state.max_hp)
                amp = 1.0 + min(state.gaia_bloodline_max_amp, int(missing_ratio * 10) * 0.05)
                red = _active_anti_heal(state.anti_heal_windows, t)
                effective = min(state.max_hp - state.hp, raw_heal * amp * (1.0 - red))
                state.hp += effective
                state.total_healed += effective

        elif ev.kind == "damage":
            if state.hp <= 0:
                continue
            state.last_hit_at = t
            kind: DamageKind = ev.payload["damage_kind"]
            raw = float(ev.payload.get("flat", 0.0)) + state.max_hp * float(
                ev.payload.get("target_max_hp_ratio", 0.0)
            )
            if raw <= 0.0:
                continue
            armor_red = float(ev.payload.get("armor_red", 0.0))
            pct_pen = float(ev.payload.get("pct_pen", 0.0))
            flat_pen = float(ev.payload.get("flat_pen", 0.0))

            if kind == "true":
                after_def = raw
            elif kind == "physical":
                eff_armor = _effective_defense(
                    state.base_armor, armor_red, pct_pen, flat_pen, state.pen_order
                )
                mit = _def_mitigation(eff_armor, state.armor_k)
                after_def = raw * (1.0 - mit) * (1.0 - state.physical_mitigation)
            else:
                eff_mr = _effective_defense(
                    state.base_mr, armor_red, pct_pen, flat_pen, state.pen_order
                )
                mit = _def_mitigation(eff_mr, state.armor_k)
                after_def = raw * (1.0 - mit)

            if t < state.thane_passive_end and kind != "true":
                after_def *= 0.60
            if t < state.thane_ult_end and kind != "true" and state.thane_ult_dr_ratio > 0.0:
                after_def *= max(0.5, 1.0 - state.thane_ult_dr_ratio)

            if state.has_gaia and t >= state.gaia_ready_at:
                state.gaia_ready_at = t + 10.0
                tick_amt = state.max_hp * 0.02
                for dt in (1.0, 2.0):
                    if t + dt <= duration_s + 0.5:
                        heapq.heappush(pq, (t + dt, seq, SimEvent(t + dt, "gaia_tick", {"amount": tick_amt})))
                        seq += 1

            # KTQ activates on melee contact with 10s ICD (never pre-loaded before contact)
            if state.has_khien_thanh_quang and t >= state.ktq_ready_at:
                state.ktq_ready_at = t + 10.0
                sh = (
                    (state.ktq_base_shield + state.max_hp * 0.04)
                    * (1.0 if state.ktq_has_ally_nearby else 1.5)
                    * state.ktq_shield_scale
                )
                state.general_shield = max(state.general_shield, sh)
                state.general_shield_end = max(state.general_shield_end, t + 3.0)
                if state.ktq_has_ally_nearby:
                    state.ally_shield_granted += sh

            absorbed = 0.0
            rem = after_def
            if kind == "magic" and state.magic_shield > 0:
                take = min(state.magic_shield, rem)
                state.magic_shield -= take
                rem -= take
                absorbed += take
                state.troy_absorbed += take
            if state.general_shield > 0 and rem > 0 and kind != "true":
                take = min(state.general_shield, rem)
                state.general_shield -= take
                rem -= take
                absorbed += take

            state.total_shield_absorbed += absorbed
            state.hp = max(0.0, state.hp - rem)
            state.total_damage_taken += rem

            if 0 < state.hp <= 0.72 * state.max_hp and state.thane_ult_dr_ratio > 0.0 and t >= state.thane_ult_ready_at:
                state.thane_ult_ready_at = t + 28.0
                state.thane_ult_end = t + state.thane_ult_dr_duration_s

            if 0 < state.hp <= 0.30 * state.max_hp and t >= state.thane_passive_ready_at:
                state.thane_passive_ready_at = t + state.thane_passive_icd_s
                state.thane_passive_end = t + 4.0
                # Unverified hypothesis (Video 3: +345 tick with Phu chu): 18% max HP / 6s default, subject to anti-heal & sensitivity
                if state.thane_passive_heal_ratio > 0.0:
                    tick_heal = state.max_hp * (state.thane_passive_heal_ratio / 6.0)
                    for dt in (1.0, 2.0, 3.0, 4.0, 5.0, 6.0):
                        if t + dt <= duration_s + 0.5:
                            heapq.heappush(
                                pq,
                                (t + dt, seq, SimEvent(t + dt, "heal", {"amount": tick_heal, "condition_met": True})),
                            )
                            seq += 1

            if state.has_hercule and 0 < state.hp <= 0.40 * state.max_hp and t >= state.hercule_ready_at:
                state.hercule_ready_at = t + 60.0
                state.general_shield = max(state.general_shield, state.hercule_shield)
                state.general_shield_end = max(state.general_shield_end, t + 8.0)

            if state.hp <= 0:
                if state.has_giap_ho_menh and state.revive_charges > 0:
                    state.revive_charges -= 1
                    state.hp = min(state.max_hp, 2600.0)
                else:
                    state.deaths += 1

            if record_trace:
                state.trace.append(
                    {
                        "t": round(t, 2),
                        "event": "damage",
                        "kind": kind,
                        "raw": round(raw, 1),
                        "after_def": round(after_def, 1),
                        "absorbed": round(absorbed, 1),
                        "hp_after": round(state.hp, 1),
                    }
                )

    return state


@dataclass(frozen=True)
class CheckpointSummary:
    slot_label: str
    items: tuple[str, ...]
    gold_cost: int | None
    gold_evidence: str
    total_hp: float
    total_armor: float
    total_mr: float
    total_cdr: float
    survival_ratio: float
    worst_case_survival_ratio: float


@dataclass(frozen=True)
class BuildEvaluation:
    items: tuple[str, ...]
    model_kind: str
    checkpoints: dict[str, CheckpointSummary]
    objectives: dict[str, float]
    sensitivity_deltas: dict[str, float]
    uncertainty_notes: tuple[str, ...]
    scenario_trace: dict[str, Any] = field(default_factory=dict)
    uncertainty_intervals: dict[str, dict[str, float]] = field(default_factory=dict)
    scenario_scores: dict[str, float] = field(default_factory=dict)


def _scale_stat(val: float, layer: str, assumptions: SimAssumptions) -> float:
    if layer == "LIVE_VN":
        return val
    return val * assumptions.candidate_weight_scale


def _sum_item_stats(
    item_ids: list[str],
    knowledge: KnowledgeAdapter,
    *,
    hero_level: int,
    rune_stats: dict[str, float],
    assumptions: SimAssumptions = DEFAULT_ASSUMPTIONS,
) -> tuple[dict[str, float], int | None, str, list[str]]:
    bscale = assumptions.thane_base_scale
    base_hp = (assumptions.base_hp_lv1 + assumptions.hp_per_lvl * (hero_level - 1)) * bscale + rune_stats.get("stat.hp", 0.0)
    base_armor = (assumptions.base_armor_lv1 + assumptions.armor_per_lvl * (hero_level - 1)) * bscale + rune_stats.get("stat.armor", 0.0)
    base_mr = (assumptions.base_mr_lv1 + assumptions.mr_per_lvl * (hero_level - 1)) * bscale + rune_stats.get("stat.magic-defense", 0.0)
    cdr = rune_stats.get("stat.cooldown-reduction", 0.0) + rune_stats.get("stat.cdr", 0.0)

    total_gold: int | None = 0
    min_conf = "LIVE_VN"
    conf_order = {
        "LIVE_VN": 3,
        "official_undated_or_unresolved": 2,
        "community_or_unverified": 1,
        "conflict": 0,
        "unknown": 0,
    }
    uncertainties: list[str] = [
        "Đã hiệu chỉnh từ client VN: chỉ số gốc thuần Thane không ngọc (3835/166/80), giáp k=600, giá & Quang thuẫn KTQ (2040g; 250-530+4%HP), ICD Gaia 10s, OOC Troy ~9s.",
        f"Giả thuyết chưa xác minh cần kiểm tra độ nhạy: nội tại Thane {assumptions.thane_passive_heal_ratio:.0%} HP/6s (ICD {assumptions.thane_passive_icd_s:.0f}s), thứ tự xuyên giáp `{assumptions.pen_order}`, và các phép thử 2 người (D-06/09/10/14/15/17).",
    ]

    for iid in item_ids:
        rec = knowledge.items[iid]
        if iid == "khien-thanh-quang" and assumptions.ktq_price_override is not None:
            if total_gold is not None:
                total_gold += assumptions.ktq_price_override
            min_conf = "community_or_unverified"
        elif rec.price.is_known and isinstance(rec.price.value, (int, float)):
            if total_gold is not None:
                total_gold += int(rec.price.value)
            if conf_order.get(rec.price.evidence_layer, 0) < conf_order.get(min_conf, 0):
                min_conf = rec.price.evidence_layer
        else:
            total_gold = None
            min_conf = "unknown"
            uncertainties.append(f"Thiếu giá xác minh cho {rec.name}.")

        if rec.hp.is_known and isinstance(rec.hp.value, (int, float)):
            base_hp += _scale_stat(float(rec.hp.value), rec.hp.evidence_layer, assumptions)
        if rec.armor.is_known and isinstance(rec.armor.value, (int, float)):
            base_armor += _scale_stat(float(rec.armor.value), rec.armor.evidence_layer, assumptions)
        if rec.magic_defense.is_known and isinstance(rec.magic_defense.value, (int, float)):
            base_mr += _scale_stat(float(rec.magic_defense.value), rec.magic_defense.evidence_layer, assumptions)
        if rec.cdr.is_known and isinstance(rec.cdr.value, (int, float)):
            cdr += float(rec.cdr.value)

        if rec.is_completed_support:
            base_hp += 400.0 + (420.0 * max(0, hero_level - 6) / 9.0)
            if iid.startswith("dai-dia-"):
                aura = _scale_stat(32.0 + (28.0 * max(0, hero_level - 6) / 9.0), "official_undated_or_unresolved", assumptions)
                base_armor += aura
                base_mr += aura

        if iid == "huan-chuong-troy":
            base_mr += _scale_stat(112.0 * (hero_level - 1) / 14.0, "official_undated_or_unresolved", assumptions)

    rune_ms_pct = rune_stats.get("stat.move-speed", 0.0) + rune_stats.get("stat.move", 0.0)
    item_ms_pct = (0.05 if "giap-gaia" in item_ids else 0.0) + (0.05 if any("than-toc" in i for i in item_ids) else 0.0)
    boots_flat = 60.0 if any(knowledge.items[i].is_completed_boots for i in item_ids) else 0.0
    move_speed = round((380.0 + boots_flat) * (1.0 + rune_ms_pct + item_ms_pct), 1)

    return (
        {
            "hp": base_hp,
            "armor": base_armor,
            "mr": base_mr,
            "cdr": min(assumptions.cdr_cap, cdr),
            "move_speed": move_speed,
            "rune_ms_pct": rune_ms_pct,
            "item_ms_pct": item_ms_pct,
        },
        total_gold,
        min_conf,
        uncertainties,
    )


def _resolve_bound(low: float, high: float, hero_level: int, mode: Literal["low", "interpolated", "high"]) -> float:
    if mode == "low":
        return low
    if mode == "high":
        return high
    return low + (high - low) * (hero_level - 1) / 14.0


def compute_ktq_shield(
    hero_level: int,
    max_hp: float,
    assumptions: SimAssumptions = DEFAULT_ASSUMPTIONS,
    *,
    has_ally_nearby: bool = True,
) -> float:
    """VN client shop (photo_6): Khiên Thánh Quang shield = (250-530 + 4% max HP) * (1.5 if alone else 1.0)."""
    base = _resolve_bound(250.0, 530.0, hero_level, assumptions.ktq_base_mode)
    solo_mult = 1.0 if has_ally_nearby else 1.5
    return (base + 0.04 * max_hp) * solo_mult * assumptions.ktq_shield_scale


def build_combat_state(
    item_ids: list[str],
    stats: dict[str, float],
    *,
    hero_level: int,
    shield_cfg: ShieldStateConfig | None = None,
    assumptions: SimAssumptions = DEFAULT_ASSUMPTIONS,
    ktq_has_ally_nearby: bool = True,
    enable_ult_dr: bool = False,
) -> CombatState:
    """Construct CombatState respecting explicit shield availability & cooldown configuration."""
    cfg = shield_cfg or ShieldStateConfig()
    item_set = set(item_ids)
    troy_max = (
        _resolve_bound(460.0, 1300.0, hero_level, assumptions.troy_shield_mode)
        * assumptions.troy_shield_scale
        if "huan-chuong-troy" in item_set
        else 0.0
    )
    troy_mult = {"full": 1.0, "partial": 0.5, "broken": 0.0, "unavailable": 0.0}[cfg.troy_state]
    troy_init = troy_max * troy_mult

    ktq_base = _resolve_bound(250.0, 530.0, hero_level, assumptions.ktq_base_mode)
    hercule_sh = 880.0 + (1120.0 * (hero_level - 1) / 14.0)

    st = CombatState(
        max_hp=stats["hp"],
        hp=stats["hp"],
        base_armor=stats["armor"],
        base_mr=stats["mr"],
        armor_k=assumptions.armor_k,
        pen_order=assumptions.pen_order,
        physical_mitigation=0.10 if "giay-ho-ve" in item_set else 0.0,
        move_speed=stats.get("move_speed", 440.0),
        magic_shield_max=troy_max,
        magic_shield=troy_init,
        magic_shield_end=15.0 if troy_init > 0 else -1.0,
        has_gaia="giap-gaia" in item_set,
        gaia_ready_at=0.0 if cfg.gaia_state == "ready" else 10.0,
        gaia_bloodline_max_amp=assumptions.gaia_bloodline_max_amp,
        has_phu_chu="phu-chu-truong-sinh" in item_set,
        has_khien_thanh_quang="khien-thanh-quang" in item_set,
        ktq_ready_at=0.0 if cfg.ktq_state == "ready" else 10.0,
        ktq_base_shield=ktq_base,
        ktq_shield_scale=assumptions.ktq_shield_scale,
        ktq_has_ally_nearby=ktq_has_ally_nearby,
        has_hercule="hercule-thinh-no" in item_set,
        hercule_shield=hercule_sh,
        has_giap_ho_menh="giap-ho-menh" in item_set,
        revive_charges=1 if "giap-ho-menh" in item_set else 0,
        thane_passive_ready_at=0.0 if assumptions.thane_passive_ready_at_start else assumptions.thane_passive_icd_s,
        thane_passive_heal_ratio=assumptions.thane_passive_heal_ratio,
        thane_passive_icd_s=assumptions.thane_passive_icd_s,
        thane_ult_ready_at=0.2 if enable_ult_dr else 999.0,
        thane_ult_dr_ratio=assumptions.thane_ult_dr_ratio if enable_ult_dr else 0.0,
        thane_ult_dr_duration_s=assumptions.thane_ult_dr_duration_s,
    )
    if (
        cfg.support_active_state == "ready"
        and ("dai-dia-than-khien" in item_set or "liet-hoa-than-khien" in item_set)
    ):
        sup_shield = _resolve_bound(680.0, 1800.0, hero_level, assumptions.than_khien_shield_mode)
        st.general_shield = sup_shield
        st.general_shield_end = 3.0
        st.ally_shield_granted += sup_shield
    return st


def _scenario_shield_cfg(scenario_name: str) -> ShieldStateConfig:
    if scenario_name == "clean_burst":
        return ShieldStateConfig(troy_state="full", support_active_state="ready")
    if scenario_name == "poke_into_engage":
        # Pre-fight poke chips OOC shields; support active held on reserve/cooldown so it doesn't distort poke
        return ShieldStateConfig(troy_state="full", support_active_state="cooldown")
    if scenario_name == "multi_wave_skirmish":
        # Wave 1 uses Troy & support active; Wave 2 resets Troy to broken and support to cooldown
        return ShieldStateConfig(troy_state="full", support_active_state="ready")
    if scenario_name == "sustained_dps":
        # Mid-skirmish sustained fight: Troy already chipped (partial) and 60s support active on CD
        return ShieldStateConfig(troy_state="partial", support_active_state="cooldown")
    if scenario_name == "early_roam":
        # Mid -> river -> sidelane early skirmish before full Troy
        return ShieldStateConfig(troy_state="partial", support_active_state="ready")
    if scenario_name == "objective_contest":
        # Dragon/Caesar zone fight after vision skirmish: Troy partial, KTQ & support active ready
        return ShieldStateConfig(troy_state="partial", support_active_state="ready")
    if scenario_name == "assassin_peel":
        # Backline dive/ambush peel: support active ready if timed, KTQ triggers on contact
        return ShieldStateConfig(troy_state="partial", support_active_state="ready")
    # peel_counter_engage
    return ShieldStateConfig(troy_state="partial", support_active_state="ready")


def _generate_scenario_events(
    scenario_name: str,
    threat: TeamThreatEncoding,
    item_set: set[str],
    *,
    hero_level: int,
    regime: Literal["nominal", "high_pen", "low_uptime"],
    move_speed: float = 440.0,
    synergy_scores: dict[str, float] | None = None,
    spell: str = "toc-bien",
    assumptions: SimAssumptions = DEFAULT_ASSUMPTIONS,
) -> tuple[list[SimEvent], float]:
    """Build threat-proportional multi-state events with distance/approach, spell & synergy modulation."""
    s_phys = threat.axis_sum["physical"]
    s_magic = threat.axis_sum["magic"]
    s_true = threat.axis_sum["true_dmg"]
    s_hp = threat.axis_sum["hp_scaled"]
    s_burst = threat.axis_sum["burst"]
    s_sust = threat.axis_sum["sustained"]
    s_crit = threat.axis_sum["crit"]
    s_apen = threat.axis_max["armor_pen"]
    s_mpen = threat.axis_max["magic_pen"]
    s_anti_heal = threat.axis_max["anti_healing"]
    syn = synergy_scores or {}

    scale = 0.62 if hero_level <= 9 else (0.82 if hero_level <= 12 else 1.0)
    pen_mult = assumptions.pen_multiplier * (1.35 if regime == "high_pen" else 1.0)
    as_slow_uptime = 0.55 if regime == "low_uptime" else 1.0

    # Higher move speed shortens approach/exposure distance in roam, poke, peel & disengage
    ms_ratio = max(0.88, min(1.22, move_speed / 455.0))
    approach_exposure = max(0.84, min(1.12, 1.0 - (ms_ratio - 1.0) * 0.65))

    # Unique group 'linh-gac' deduplication
    as_slow = 0.0
    if "khien-that-truyen" in item_set or "khien-huyen-thoai" in item_set:
        as_slow = 0.30 * as_slow_uptime

    pct_apen = min(0.45, (0.12 + 0.28 * s_apen) * pen_mult) if s_phys > 0 else 0.0
    pct_mpen = min(0.45, (0.12 + 0.28 * s_mpen) * pen_mult) if s_magic > 0 else 0.0
    flat_pen = 110.0 * scale * pen_mult

    # Synergy combo adjustments (grounded in SynergyReport, zero effect if zero base threat)
    apen_syn_amp = 1.0 + 0.12 * syn.get("armor_pen_physical", 0.0)
    cc_chain_amp = 1.0 + 0.14 * syn.get("cc_chain_burst", 0.0)
    true_hp_amp = 1.0 + 0.12 * syn.get("true_plus_hp_pct", 0.0)
    dive_amp = 1.0 + 0.15 * syn.get("dive_backline_carry", 0.0)

    # Strict threat proportionality: 0 magic threat -> 0 magic damage!
    phys_burst = (1800.0 * (s_phys / 1.8) + 950.0 * s_crit) * (0.65 + 0.35 * s_burst) * scale * apen_syn_amp if s_phys > 0 else 0.0
    magic_burst = (1950.0 * (s_magic / 1.8)) * (0.65 + 0.35 * s_burst) * scale if s_magic > 0 else 0.0
    true_burst = (1250.0 * s_true) * scale if s_true > 0 else 0.0
    hp_true_ratio = 0.07 * min(1.5, s_hp) * (0.5 + 0.5 * s_true) * true_hp_amp if s_hp > 0 and s_true > 0 else 0.0

    sup_id = next((x for x in item_set if x.startswith(("dai-dia-", "liet-hoa-"))), "")
    ambush_amp = 1.0 + 0.35 * threat.interactions["stealth_ambush_pressure"]
    if "ma-nhan" in sup_id:
        ambush_amp = 1.0 + 0.05 * threat.interactions["stealth_ambush_pressure"]

    # Surrogate spell timing modifiers (Toc bien aids approach/interrupt/disengage; Suy nhuoc trims melee diver burst)
    dive_contact = max(threat.axis_max["dive"], syn.get("dive_backline_carry", 0.0))
    weaken_close = (1.0 - (0.06 + 0.07 * min(1.0, dive_contact))) if spell == "suy-nhuoc" else 1.0
    flash_approach = 0.93 if spell == "toc-bien" else 1.0
    flash_interrupt = 0.94 if (spell == "toc-bien" and (threat.axis_max["hard_cc"] >= 0.40 or syn.get("cc_chain_burst", 0.0) >= 0.40)) else 1.0

    events: list[SimEvent] = []
    if s_anti_heal > 0.2:
        events.append(SimEvent(0.5, "anti_heal_window", {"start_s": 0.5, "end_s": 5.5, "reduction": 0.40}))

    if scenario_name == "clean_burst":
        dur = 3.5
        w_cb = (0.91 + 0.06 * (1.0 - min(1.0, dive_contact))) if spell == "suy-nhuoc" else 0.96
        for t, frac in ((0.4, 0.35), (1.1, 0.40), (2.0, 0.25)):
            if phys_burst > 0:
                events.append(SimEvent(t, "damage", {"damage_kind": "physical", "flat": phys_burst * frac * ambush_amp * w_cb, "pct_pen": pct_apen, "flat_pen": flat_pen}))
            if magic_burst > 0:
                events.append(SimEvent(t + 0.05, "damage", {"damage_kind": "magic", "flat": magic_burst * frac * ambush_amp * w_cb, "pct_pen": pct_mpen, "flat_pen": flat_pen}))
            if true_burst > 0 or hp_true_ratio > 0:
                events.append(SimEvent(t + 0.1, "damage", {"damage_kind": "true", "flat": true_burst * frac * ambush_amp, "target_max_hp_ratio": hp_true_ratio * frac}))

    elif scenario_name == "poke_into_engage":
        # Pre-fight poke chips OOC shields; move speed + Gaia +5% MS + Flash approach trims poke exposure
        dur = 6.5
        poke_dodge = (0.94 if "giap-gaia" in item_set else 1.0) * approach_exposure * flash_approach
        poke_force_amp = 1.0 + 0.14 * syn.get("poke_force_engage", 0.0)
        poke_m = (850.0 * (s_magic / 1.8)) * (0.6 + 0.4 * threat.axis_max["poke"]) * scale * poke_dodge * poke_force_amp if s_magic > 0 else 0.0
        poke_p = (700.0 * (s_phys / 1.8)) * (0.6 + 0.4 * threat.axis_max["poke"]) * scale * poke_dodge * poke_force_amp if s_phys > 0 else 0.0
        for t in (0.4, 1.4):
            if poke_m > 0:
                events.append(SimEvent(t, "damage", {"damage_kind": "magic", "flat": poke_m * 0.5, "pct_pen": pct_mpen, "flat_pen": flat_pen}))
            if poke_p > 0:
                events.append(SimEvent(t + 0.05, "damage", {"damage_kind": "physical", "flat": poke_p * 0.5, "pct_pen": pct_apen, "flat_pen": flat_pen}))
        if s_magic >= 1.2 and (threat.axis_sum["poke"] + threat.axis_sum["sustained"] + syn.get("poke_force_engage", 0.0)) >= 0.8:
            events.append(SimEvent(2.5, "troy_state_set", {"state": "broken"}))
        eng_w = weaken_close if dive_contact >= 0.50 else (0.95 if spell == "toc-bien" else 1.0)
        for t, frac in ((3.2, 0.40), (4.0, 0.35), (4.8, 0.25)):
            if phys_burst > 0:
                events.append(SimEvent(t, "damage", {"damage_kind": "physical", "flat": phys_burst * frac * eng_w, "pct_pen": pct_apen, "flat_pen": flat_pen}))
            if magic_burst > 0:
                events.append(SimEvent(t + 0.05, "damage", {"damage_kind": "magic", "flat": magic_burst * frac * eng_w, "pct_pen": pct_mpen, "flat_pen": flat_pen}))
            if true_burst > 0 or hp_true_ratio > 0:
                events.append(SimEvent(t + 0.1, "damage", {"damage_kind": "true", "flat": true_burst * frac, "target_max_hp_ratio": hp_true_ratio * frac}))

    elif scenario_name == "multi_wave_skirmish":
        # Wave 1 (0.5..1.5) -> disengage reset gap (affected by move_speed + Flash) -> Wave 2 (9.5..11.5)
        dur = 12.5
        reset_mit = max(0.85, min(1.06, approach_exposure * flash_approach))
        for t, frac in ((0.5, 0.30), (1.5, 0.30)):
            if phys_burst > 0:
                events.append(SimEvent(t, "damage", {"damage_kind": "physical", "flat": phys_burst * frac, "pct_pen": pct_apen, "flat_pen": flat_pen}))
            if magic_burst > 0:
                events.append(SimEvent(t + 0.05, "damage", {"damage_kind": "magic", "flat": magic_burst * frac, "pct_pen": pct_mpen, "flat_pen": flat_pen}))
        events.append(SimEvent(9.2, "troy_state_set", {"state": "broken"}))
        for t, frac in ((9.5, 0.45), (10.5, 0.40), (11.5, 0.30)):
            if phys_burst > 0:
                events.append(SimEvent(t, "damage", {"damage_kind": "physical", "flat": phys_burst * frac * reset_mit, "pct_pen": pct_apen, "flat_pen": flat_pen}))
            if magic_burst > 0:
                events.append(SimEvent(t + 0.05, "damage", {"damage_kind": "magic", "flat": magic_burst * frac * reset_mit, "pct_pen": pct_mpen, "flat_pen": flat_pen}))
            if true_burst > 0 or hp_true_ratio > 0:
                events.append(SimEvent(t + 0.1, "damage", {"damage_kind": "true", "flat": true_burst * frac, "target_max_hp_ratio": hp_true_ratio * frac}))

    elif scenario_name == "sustained_dps":
        dur = 10.0
        dps_factor = 1.0 - 0.65 * as_slow
        cc_sust_amp = 1.0 + (0.06 if "giay-kien-cuong" in item_set else 0.11) * min(1.5, threat.axis_sum["hard_cc"] / 1.5)
        phys_dps = (780.0 * (s_phys / 1.8) + 460.0 * s_crit) * (0.6 + 0.4 * s_sust) * scale * dps_factor * cc_sust_amp * apen_syn_amp if s_phys > 0 else 0.0
        magic_dps = (620.0 * (s_magic / 1.8)) * (0.6 + 0.4 * s_sust) * scale * cc_sust_amp if s_magic > 0 else 0.0
        true_dps = (400.0 * s_true) * scale * dps_factor if s_true > 0 else 0.0
        hp_ratio_sec = 0.022 * min(1.5, s_hp) * true_hp_amp if s_hp > 0 and s_true > 0 else 0.0
        for sec in range(1, 10):
            w_sec = weaken_close if (spell == "suy-nhuoc" and sec <= 2) else 1.0
            t = float(sec)
            if phys_dps > 0:
                events.append(SimEvent(t, "damage", {"damage_kind": "physical", "flat": phys_dps * w_sec, "pct_pen": pct_apen, "flat_pen": flat_pen}))
            if magic_dps > 0:
                events.append(SimEvent(t + 0.1, "damage", {"damage_kind": "magic", "flat": magic_dps * w_sec, "pct_pen": pct_mpen, "flat_pen": flat_pen}))
            if true_dps > 0 or hp_ratio_sec > 0:
                events.append(SimEvent(t + 0.2, "damage", {"damage_kind": "true", "flat": true_dps, "target_max_hp_ratio": hp_ratio_sec}))

    elif scenario_name == "early_roam":
        # Mid -> river -> sidelane early skirmish where move speed & Flash arrival trims exposure
        dur = 4.5
        roam_factor = 0.72 * approach_exposure * flash_approach
        for t, frac in ((0.5, 0.45), (1.6, 0.35), (2.8, 0.20)):
            if phys_burst > 0:
                events.append(SimEvent(t, "damage", {"damage_kind": "physical", "flat": phys_burst * frac * roam_factor, "pct_pen": pct_apen * 0.7, "flat_pen": flat_pen * 0.7}))
            if magic_burst > 0:
                events.append(SimEvent(t + 0.05, "damage", {"damage_kind": "magic", "flat": magic_burst * frac * roam_factor, "pct_pen": pct_mpen * 0.7, "flat_pen": flat_pen * 0.7}))
            if true_burst > 0 or hp_true_ratio > 0:
                events.append(SimEvent(t + 0.1, "damage", {"damage_kind": "true", "flat": true_burst * frac * roam_factor, "target_max_hp_ratio": hp_true_ratio * frac * 0.8}))

    elif scenario_name == "objective_contest":
        # Dragon/Caesar pit contest: choke AoE + CC-chain follow-up + sustained DPS
        dur = 7.0
        choke_amp = 1.05 * cc_chain_amp * (0.94 if "giay-kien-cuong" in item_set else 1.0) * (0.95 if spell == "suy-nhuoc" else 1.0) * flash_interrupt
        for t, frac in ((0.5, 0.35), (1.6, 0.35), (3.0, 0.30)):
            if phys_burst > 0:
                events.append(SimEvent(t, "damage", {"damage_kind": "physical", "flat": phys_burst * frac * choke_amp, "pct_pen": pct_apen, "flat_pen": flat_pen}))
            if magic_burst > 0:
                events.append(SimEvent(t + 0.05, "damage", {"damage_kind": "magic", "flat": magic_burst * frac * choke_amp, "pct_pen": pct_mpen, "flat_pen": flat_pen}))
            if true_burst > 0 or hp_true_ratio > 0:
                events.append(SimEvent(t + 0.1, "damage", {"damage_kind": "true", "flat": true_burst * frac * choke_amp, "target_max_hp_ratio": hp_true_ratio * frac}))
        for sec in (4, 5):
            if s_phys > 0:
                events.append(SimEvent(float(sec), "damage", {"damage_kind": "physical", "flat": 420.0 * (s_phys / 1.8) * scale * (1.0 - 0.55 * as_slow), "pct_pen": pct_apen, "flat_pen": flat_pen}))

    elif scenario_name == "assassin_peel":
        # Backline dive/stealth arrival: peel latency benefits from MS; Suy nhuoc weakens close diver burst
        dur = 5.0
        peel_mit = max(0.86, min(1.08, approach_exposure))
        total_amp = dive_amp * ambush_amp * peel_mit * weaken_close * flash_interrupt
        if "mo-troi" in sup_id:
            total_amp *= 0.90
        elif "than-khien" in sup_id:
            total_amp *= 0.92
        for t, frac in ((0.4, 0.45), (1.3, 0.35), (2.4, 0.20)):
            if phys_burst > 0:
                events.append(SimEvent(t, "damage", {"damage_kind": "physical", "flat": phys_burst * frac * total_amp, "pct_pen": pct_apen, "flat_pen": flat_pen}))
            if magic_burst > 0:
                events.append(SimEvent(t + 0.05, "damage", {"damage_kind": "magic", "flat": magic_burst * frac * total_amp, "pct_pen": pct_mpen, "flat_pen": flat_pen}))
            if true_burst > 0 or hp_true_ratio > 0:
                events.append(SimEvent(t + 0.1, "damage", {"damage_kind": "true", "flat": true_burst * frac * dive_amp * ambush_amp, "target_max_hp_ratio": hp_true_ratio * frac}))

    else:  # peel_counter_engage: CC multiplier always >= 1.0 (attenuates extra CC hazard, never grants fake DR at zero CC)
        dur = 5.0
        cc_intensity = max(threat.axis_max["hard_cc"], threat.axis_sum["hard_cc"] / 1.8)
        cc_extra = 0.45 * cc_intensity
        if "mo-troi" in sup_id:
            cc_extra *= 0.55
        if "giay-kien-cuong" in item_set:
            cc_extra *= 0.65
        cc_amp = (1.0 + cc_extra) * cc_chain_amp * flash_interrupt

        total_amp = cc_amp * ambush_amp * (0.94 if spell == "suy-nhuoc" else 1.0)
        for t, frac in ((0.6, 0.40), (1.8, 0.35), (3.0, 0.25)):
            if phys_burst > 0:
                events.append(SimEvent(t, "damage", {"damage_kind": "physical", "flat": phys_burst * frac * total_amp, "pct_pen": pct_apen, "flat_pen": flat_pen}))
            if magic_burst > 0:
                events.append(SimEvent(t + 0.05, "damage", {"damage_kind": "magic", "flat": magic_burst * frac * total_amp, "pct_pen": pct_mpen, "flat_pen": flat_pen}))
            if true_burst > 0 or hp_true_ratio > 0:
                events.append(SimEvent(t + 0.1, "damage", {"damage_kind": "true", "flat": true_burst * frac * cc_amp * ambush_amp, "target_max_hp_ratio": hp_true_ratio * frac}))

    events.sort(key=lambda e: e.time_s)
    return events, dur


def _get_scenario_events_cached(
    scenario_name: str,
    threat: TeamThreatEncoding,
    item_set: set[str],
    *,
    hero_level: int,
    regime: Literal["nominal", "high_pen", "low_uptime"],
    move_speed: float = 440.0,
    synergy_scores: dict[str, float] | None = None,
    spell: str = "toc-bien",
    assumptions: SimAssumptions = DEFAULT_ASSUMPTIONS,
    _cache: dict[Any, Any] | None = None,
) -> tuple[list[SimEvent], float]:
    """Losslessly memoize generated scenario events across candidate builds on a fixed (threat, assumptions)."""
    if _cache is None:
        return _generate_scenario_events(
            scenario_name,
            threat,
            item_set,
            hero_level=hero_level,
            regime=regime,
            move_speed=move_speed,
            synergy_scores=synergy_scores,
            spell=spell,
            assumptions=assumptions,
        )
    has_as_slow = "khien-that-truyen" in item_set or "khien-huyen-thoai" in item_set
    has_ma_nhan = any("ma-nhan" in x for x in item_set if x.startswith(("dai-dia-", "liet-hoa-")))
    has_mo_troi = any("mo-troi" in x for x in item_set if x.startswith(("dai-dia-", "liet-hoa-")))
    has_gaia = "giap-gaia" in item_set
    has_kien_cuong = "giay-kien-cuong" in item_set
    ms_bucket = round(move_speed / 16.0)
    syn_key = tuple(sorted((k, round(v, 3)) for k, v in (synergy_scores or {}).items())) if synergy_scores else ()
    key = ("_ev", scenario_name, hero_level, regime, has_as_slow, has_ma_nhan, has_mo_troi, has_gaia, has_kien_cuong, ms_bucket, syn_key, spell)
    cached = _cache.get(key)
    if cached is not None:
        return cached
    res = _generate_scenario_events(
        scenario_name,
        threat,
        item_set,
        hero_level=hero_level,
        regime=regime,
        move_speed=move_speed,
        synergy_scores=synergy_scores,
        spell=spell,
        assumptions=assumptions,
    )
    _cache[key] = res
    return res


def evaluate_build(
    item_ids: list[str],
    threat: TeamThreatEncoding,
    knowledge: KnowledgeAdapter,
    *,
    rune_stats: dict[str, float] | None = None,
    record_trace: bool = False,
    assumptions: SimAssumptions = DEFAULT_ASSUMPTIONS,
    _cache: dict[tuple[str, frozenset[str]], Any] | None = None,
    ra_applicability: float | None = None,
    synergy_report: Any | None = None,
    spell: str = "toc-bien",
) -> BuildEvaluation:
    """Evaluate a 6-item build across Slot 3, 4, 6 checkpoints & multi-state V4 scenarios."""
    rstats = rune_stats or {}
    syn_scores: dict[str, float] | None = getattr(synergy_report, "combo_scores", None)
    if assumptions.enable_v4_scenarios:
        checkpoints_spec = [
            ("slot_3", item_ids[:3], 9, ("clean_burst", "poke_into_engage", "sustained_dps", "early_roam")),
            ("slot_4", item_ids[:4], 12, ("clean_burst", "poke_into_engage", "sustained_dps", "peel_counter_engage", "objective_contest", "assassin_peel")),
            ("slot_6", item_ids[:6], 15, ("clean_burst", "poke_into_engage", "multi_wave_skirmish", "sustained_dps", "peel_counter_engage", "objective_contest", "assassin_peel")),
        ]
    else:
        checkpoints_spec = [
            ("slot_3", item_ids[:3], 9, ("clean_burst", "poke_into_engage", "sustained_dps")),
            ("slot_4", item_ids[:4], 12, ("clean_burst", "poke_into_engage", "sustained_dps", "peel_counter_engage")),
            ("slot_6", item_ids[:6], 15, ("clean_burst", "poke_into_engage", "multi_wave_skirmish", "sustained_dps", "peel_counter_engage")),
        ]

    checkpoints: dict[str, CheckpointSummary] = {}
    all_uncertainties: list[str] = []
    trace_bundle: dict[str, Any] = {}
    slot3_scores: dict[tuple[str, str], float] = {}
    slot4_scores: dict[tuple[str, str], float] = {}
    slot6_scores: dict[tuple[str, str], float] = {}
    full_stats: dict[str, float] = {}
    full_gold: int | None = None

    ult_scenarios = {"clean_burst", "peel_counter_engage", "objective_contest", "assassin_peel"}
    use_cache = _cache is not None and not record_trace
    syn_cache_tag = tuple(sorted((k, round(v, 3)) for k, v in (syn_scores or {}).items())) if syn_scores else ()

    for label, sub_items, lvl, scens in checkpoints_spec:
        ck = (label, frozenset(sub_items), syn_cache_tag, spell)
        if use_cache and ck in _cache:
            cp_base, stats, gold, cached_unc, cached_s3, cached_s4, cached_s6 = _cache[ck]
            checkpoints[label] = CheckpointSummary(
                slot_label=cp_base.slot_label,
                items=tuple(sub_items),
                gold_cost=cp_base.gold_cost,
                gold_evidence=cp_base.gold_evidence,
                total_hp=cp_base.total_hp,
                total_armor=cp_base.total_armor,
                total_mr=cp_base.total_mr,
                total_cdr=cp_base.total_cdr,
                survival_ratio=cp_base.survival_ratio,
                worst_case_survival_ratio=cp_base.worst_case_survival_ratio,
            )
            all_uncertainties.extend(cached_unc)
            if label == "slot_3":
                slot3_scores = cached_s3
            if label == "slot_4":
                slot4_scores = cached_s4
            if label == "slot_6":
                full_stats = stats
                full_gold = gold
                slot6_scores = cached_s6
            continue

        stats, gold, gold_ev, unc = _sum_item_stats(
            sub_items, knowledge, hero_level=lvl, rune_stats=rstats, assumptions=assumptions
        )
        if label == "slot_6":
            full_stats = stats
            full_gold = gold
        all_uncertainties.extend(unc)
        sub_set = set(sub_items)

        nominal_ratios: list[float] = []
        worst_ratios: list[float] = []
        local_s3: dict[tuple[str, str], float] = {}
        local_s4: dict[tuple[str, str], float] = {}
        local_s6: dict[tuple[str, str], float] = {}
        for scen in scens:
            if scen in {"clean_burst", "sustained_dps", "multi_wave_skirmish"}:
                if label == "slot_6" and scen == "sustained_dps":
                    regimes: tuple[Literal["nominal", "high_pen", "low_uptime"], ...] = ("nominal", "high_pen", "low_uptime")
                else:
                    regimes = ("nominal", "high_pen")
            elif label == "slot_6" and scen == "assassin_peel":
                regimes = ("nominal", "low_uptime")
            else:
                regimes = ("nominal",)

            for regime in regimes:
                cfg = _scenario_shield_cfg(scen)
                st = build_combat_state(
                    sub_items,
                    stats,
                    hero_level=lvl,
                    shield_cfg=cfg,
                    assumptions=assumptions,
                    enable_ult_dr=assumptions.enable_v4_scenarios and (scen in ult_scenarios),
                )
                evs, dur = _get_scenario_events_cached(
                    scen,
                    threat,
                    sub_set,
                    hero_level=lvl,
                    regime=regime,
                    move_speed=stats["move_speed"],
                    synergy_scores=syn_scores,
                    spell=spell,
                    assumptions=assumptions,
                    _cache=_cache,  # type: ignore[arg-type]
                )
                res = simulate_timeline(
                    st, evs, duration_s=dur, record_trace=record_trace and label == "slot_4" and regime == "nominal"
                )
                raw_ratio = max(0.0, res.hp / res.max_hp) if res.deaths == 0 else 0.0
                ratio = raw_ratio if res.deaths == 0 else max(0.0, 0.05 * (res.hp / res.max_hp))
                if label == "slot_3":
                    local_s3[(scen, regime)] = round(raw_ratio, 4)
                    slot3_scores[(scen, regime)] = round(raw_ratio, 4)
                if label == "slot_4":
                    local_s4[(scen, regime)] = round(raw_ratio, 4)
                    slot4_scores[(scen, regime)] = round(raw_ratio, 4)
                if label == "slot_6":
                    local_s6[(scen, regime)] = round(raw_ratio, 4)
                    slot6_scores[(scen, regime)] = round(raw_ratio, 4)
                if regime == "nominal":
                    nominal_ratios.append(ratio)
                    if record_trace and label == "slot_4":
                        trace_bundle[f"{label}_{scen}"] = {
                            "hp_end": round(res.hp, 1),
                            "max_hp": round(res.max_hp, 1),
                            "deaths": res.deaths,
                            "shield_absorbed": round(res.total_shield_absorbed, 1),
                            "troy_absorbed": round(res.troy_absorbed, 1),
                            "healed": round(res.total_healed, 1),
                            "move_speed": stats["move_speed"],
                            "events": res.trace[:12],
                        }
                worst_ratios.append(ratio)

        cp = CheckpointSummary(
            slot_label=label,
            items=tuple(sub_items),
            gold_cost=gold,
            gold_evidence=gold_ev,
            total_hp=round(stats["hp"], 1),
            total_armor=round(stats["armor"], 1),
            total_mr=round(stats["mr"], 1),
            total_cdr=round(stats["cdr"], 3),
            survival_ratio=round(sum(nominal_ratios) / max(len(nominal_ratios), 1), 4),
            worst_case_survival_ratio=round(min(worst_ratios), 4),
        )
        checkpoints[label] = cp
        if use_cache:
            _cache[ck] = (cp, stats, gold, unc, local_s3, local_s4, local_s6)

    full_set = set(item_ids)
    burst_surv = round(0.50 * slot6_scores[("clean_burst", "nominal")] + 0.50 * slot6_scores[("poke_into_engage", "nominal")], 4)
    sust_surv = round(0.55 * slot6_scores[("sustained_dps", "nominal")] + 0.45 * slot6_scores[("multi_wave_skirmish", "nominal")], 4)
    peel_sim = slot6_scores[("peel_counter_engage", "nominal")]
    if ("assassin_peel", "nominal") in slot6_scores:
        peel_sim = round(0.60 * peel_sim + 0.40 * slot6_scores[("assassin_peel", "nominal")], 4)
    high_pen_surv = min(
        slot6_scores[("clean_burst", "high_pen")],
        slot6_scores[("sustained_dps", "high_pen")],
        slot6_scores[("multi_wave_skirmish", "high_pen")],
    )
    low_uptime_surv = min(
        slot6_scores.get(("sustained_dps", "low_uptime"), sust_surv),
        slot6_scores.get(("assassin_peel", "low_uptime"), peel_sim),
    )

    # Smoothly normalized Peel utility (never clips stealth bonus prematurely at 1.0)
    raw_peel = 0.30 * peel_sim + 0.16 * (full_stats["cdr"] / 0.40)
    sup_id = item_ids[0]
    enemy_cc = threat.axis_max["hard_cc"] + 0.65 * threat.axis_sum["hard_cc"] / 5.0
    enemy_burst = threat.axis_max["burst"] + threat.interactions["cc_burst_synergy"]
    enemy_stealth = threat.interactions["stealth_ambush_pressure"]
    if "mo-troi" in sup_id:
        raw_peel += 0.18 + 0.36 * min(1.0, enemy_cc)
    elif "than-khien" in sup_id:
        raw_peel += 0.16 + 0.30 * min(1.0, enemy_burst)
    elif "ma-nhan" in sup_id:
        raw_peel += 0.16 + 0.60 * min(1.0, enemy_stealth)
    elif "hoi-huyet" in sup_id:
        raw_peel += 0.15 + 0.25 * min(1.0, threat.axis_max["poke"])
    elif "than-toc" in sup_id:
        raw_peel += 0.14 + 0.22 * min(1.0, threat.axis_max["mobility"])

    if "khien-thanh-quang" in full_set:
        raw_peel += 0.12
    if "giay-kien-cuong" in full_set:
        raw_peel += 0.16 * min(1.0, enemy_cc)
    if "khien-that-truyen" in full_set or "khien-huyen-thoai" in full_set:
        raw_peel += 0.10 * min(1.0, threat.axis_sum["crit"] + 0.45 * threat.axis_sum["attack_freq"] / 2.0)
    if "ao-choang-bang-gia" in full_set:
        raw_peel += 0.08
    if spell == "suy-nhuoc" and threat.axis_max["dive"] >= 0.50:
        raw_peel += 0.05
    elif spell == "toc-bien":
        raw_peel += 0.04 * min(1.0, enemy_cc + 0.5 * threat.axis_max["poke"])
    peel_utility = round(min(1.0, raw_peel / 1.40), 4)

    heal_need = min(1.0, threat.axis_sum["healing"] / 1.4 + 0.35 * threat.interactions["heal_amp_synergy"])
    eff_heal_need = max(0.0, (heal_need - 0.35) / 0.65)
    if "ao-choang-than-ra" in full_set:
        ra_idx = item_ids.index("ao-choang-than-ra")
        slot_timing_weight = {2: 1.0, 3: 0.65, 4: 0.40, 5: 0.20}.get(ra_idx, 0.20)
        ms_contact = min(1.08, max(0.92, full_stats["move_speed"] / 465.0))
        contact_uptime = (0.85 if threat.axis_max["dive"] > 0.35 else 0.62) * assumptions.ra_antiheal_uptime_scale * ms_contact
        if ra_applicability is not None:
            contact_uptime *= max(0.0, min(1.0, ra_applicability))
        anti_heal_impact = round(
            min(
                1.0,
                eff_heal_need
                * contact_uptime
                * slot_timing_weight
                * (1.0 - 0.35 * threat.interactions["shield_without_heal_ratio"]),
            ),
            4,
        )
    else:
        anti_heal_impact = round(max(0.0, 0.22 * (1.0 - eff_heal_need)), 4)

    mid_surv = round(0.55 * checkpoints["slot_3"].survival_ratio + 0.45 * checkpoints["slot_4"].survival_ratio, 4)
    s4_gold = checkpoints["slot_4"].gold_cost or 7000
    gold_eff_mid = round(checkpoints["slot_4"].survival_ratio / (s4_gold / 6850.0), 4)

    worst_case = round(
        min(
            checkpoints["slot_3"].worst_case_survival_ratio,
            checkpoints["slot_4"].worst_case_survival_ratio,
            high_pen_surv,
            low_uptime_surv,
        ),
        4,
    )

    unverified_items = sum(
        1 for iid in item_ids if knowledge.items[iid].price.evidence_layer != "LIVE_VN"
    )
    unc_penalty = round(min(1.0, 0.06 * unverified_items + 0.35 * threat.team_uncertainty), 4)

    # Multi-regime uncertainty intervals (plus unverified-hypothesis bounds when traced)
    s4_nom = checkpoints["slot_4"].survival_ratio
    s4_low = checkpoints["slot_4"].worst_case_survival_ratio
    s4_high = round(min(1.0, max(s4_nom, max(slot4_scores.values(), default=s4_nom))), 4)
    s6_nom = checkpoints["slot_6"].survival_ratio
    s6_low = min(high_pen_surv, low_uptime_surv, checkpoints["slot_6"].worst_case_survival_ratio)
    s6_high = round(min(1.0, max(s6_nom, max(slot6_scores.values(), default=s6_nom))), 4)

    passive_off_s4 = s4_nom
    pen_alt_s4 = s4_nom
    if record_trace:
        for alt_key, alt_assump in (
            ("passive_off", SimAssumptions(
                troy_shield_mode=assumptions.troy_shield_mode,
                thane_passive_ready_at_start=False,
                pen_order=assumptions.pen_order,
                enable_v4_scenarios=assumptions.enable_v4_scenarios,
            )),
            ("pen_pct_first", SimAssumptions(
                troy_shield_mode=assumptions.troy_shield_mode,
                thane_passive_ready_at_start=assumptions.thane_passive_ready_at_start,
                pen_order="pct_then_flat",
                enable_v4_scenarios=assumptions.enable_v4_scenarios,
            )),
        ):
            alt_ratios: list[float] = []
            s4_stats, _, _, _ = _sum_item_stats(
                item_ids[:4], knowledge, hero_level=12, rune_stats=rstats, assumptions=alt_assump
            )
            for scen in ("clean_burst", "sustained_dps"):
                st = build_combat_state(item_ids[:4], s4_stats, hero_level=12, shield_cfg=_scenario_shield_cfg(scen), assumptions=alt_assump)
                evs, dur = _generate_scenario_events(
                    scen, threat, set(item_ids[:4]), hero_level=12, regime="nominal", move_speed=s4_stats["move_speed"], synergy_scores=syn_scores, assumptions=alt_assump
                )
                res = simulate_timeline(st, evs, duration_s=dur, record_trace=False)
                alt_ratios.append(max(0.0, res.hp / res.max_hp) if res.deaths == 0 else max(0.0, 0.05 * (res.hp / res.max_hp)))
            mean_alt = round(sum(alt_ratios) / len(alt_ratios), 4)
            if alt_key == "passive_off":
                passive_off_s4 = mean_alt
                s4_low = min(s4_low, mean_alt)
            else:
                pen_alt_s4 = mean_alt
                s4_low = min(s4_low, mean_alt)
                s4_high = max(s4_high, mean_alt)

    uncertainty_intervals = {
        "slot_4_survival": {"low": round(s4_low, 4), "nominal": round(s4_nom, 4), "high": round(s4_high, 4)},
        "slot_6_survival": {"low": round(s6_low, 4), "nominal": round(s6_nom, 4), "high": round(s6_high, 4)},
        "unverified_assumptions": {
            "thane_passive_off_s4": round(passive_off_s4, 4),
            "pen_pct_then_flat_s4": round(pen_alt_s4, 4),
        },
        "move_speed": {"total": round(full_stats["move_speed"], 1), "rune_ms_pct": round(full_stats["rune_ms_pct"], 4)},
    }

    objectives = {
        "midgame_survival": mid_surv,
        "burst_survival": burst_surv,
        "sustained_survival": sust_surv,
        "peel_utility": peel_utility,
        "anti_heal_impact": anti_heal_impact,
        "gold_efficiency_mid": gold_eff_mid,
        "worst_case_survival": worst_case,
        "uncertainty_penalty": unc_penalty,
    }
    sensitivity_deltas = {
        "high_pen_drop": round(min(burst_surv, sust_surv) - high_pen_surv, 4),
        "low_uptime_drop": round(min(sust_surv, peel_sim) - low_uptime_surv, 4),
        "slot3_to_slot6_spread": round(checkpoints["slot_6"].survival_ratio - checkpoints["slot_3"].survival_ratio, 4),
        "full_gold": float(full_gold or 0),
    }

    scenario_scores = {
        "early_roam": slot3_scores.get(("early_roam", "nominal"), checkpoints["slot_3"].survival_ratio),
        "approach_poke": slot6_scores.get(("poke_into_engage", "nominal"), 0.0),
        "burst_clean": slot6_scores.get(("clean_burst", "nominal"), 0.0),
        "sustained_dps": slot6_scores.get(("sustained_dps", "nominal"), 0.0),
        "multi_wave": slot6_scores.get(("multi_wave_skirmish", "nominal"), 0.0),
        "counter_engage_peel": slot6_scores.get(("peel_counter_engage", "nominal"), 0.0),
        "objective_contest": slot6_scores.get(("objective_contest", "nominal"), checkpoints["slot_4"].survival_ratio),
        "assassin_peel": slot6_scores.get(("assassin_peel", "nominal"), checkpoints["slot_4"].survival_ratio),
    }

    return BuildEvaluation(
        items=tuple(item_ids),
        model_kind=SURROGATE_MODEL_KIND,
        checkpoints=checkpoints,
        objectives=objectives,
        sensitivity_deltas=sensitivity_deltas,
        uncertainty_notes=tuple(dict.fromkeys(all_uncertainties)),
        scenario_trace=trace_bundle,
        uncertainty_intervals=uncertainty_intervals,
        scenario_scores=scenario_scores,
    )


def evaluate_budget_bridge_survival(
    item_ids: list[str],
    threat: TeamThreatEncoding,
    knowledge: KnowledgeAdapter,
    *,
    rune_stats: dict[str, float] | None = None,
    assumptions: SimAssumptions = DEFAULT_ASSUMPTIONS,
    _cache: dict[tuple[str, frozenset[str]], Any] | None = None,
) -> float:
    """Equal-budget midgame transition (~5600g): slot 3 complete + next-slot tier-2 bridge component."""
    slot4_target = item_ids[3] if len(item_ids) >= 4 else ""
    if slot4_target in {"giap-gaia", "huan-chuong-troy"}:
        bridge = "dai-khang-phep"
    elif slot4_target == "ao-choang-than-ra":
        bridge = "tim-incubus"
    else:
        bridge = "giap-hiep-si"
    bridge_items = [*item_ids[:3], bridge]
    ck = ("bridge_3_5", frozenset(bridge_items))
    if _cache is not None and ck in _cache:
        return float(_cache[ck])

    stats, _, _, _ = _sum_item_stats(
        bridge_items, knowledge, hero_level=10, rune_stats=rune_stats or {}, assumptions=assumptions
    )
    sub_set = set(bridge_items)
    ratios: list[float] = []
    for scen in ("clean_burst", "poke_into_engage", "sustained_dps"):
        cfg = _scenario_shield_cfg(scen)
        st = build_combat_state(bridge_items, stats, hero_level=10, shield_cfg=cfg, assumptions=assumptions)
        evs, dur = _get_scenario_events_cached(
            scen, threat, sub_set, hero_level=10, regime="nominal", assumptions=assumptions, _cache=_cache
        )
        res = simulate_timeline(st, evs, duration_s=dur, record_trace=False)
        ratios.append(max(0.0, res.hp / res.max_hp) if res.deaths == 0 else max(0.0, 0.05 * (res.hp / res.max_hp)))
    val = round(sum(ratios) / len(ratios), 4)
    if _cache is not None:
        _cache[ck] = val
    return val
