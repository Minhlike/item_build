from __future__ import annotations

import heapq
from dataclasses import dataclass, field
from typing import Any, Literal

from .knowledge import KnowledgeAdapter
from .threat import TeamThreatEncoding

SURROGATE_MODEL_KIND = "simplified_surrogate_uncalibrated"

DamageKind = Literal["physical", "magic", "true"]


@dataclass
class CombatState:
    max_hp: float
    hp: float
    base_armor: float
    base_mr: float
    physical_mitigation: float = 0.0  # e.g., Giay ho ve 0.10 (applied once)
    magic_shield_max: float = 0.0
    magic_shield: float = 0.0
    magic_shield_end: float = -1.0
    general_shield: float = 0.0
    general_shield_end: float = -1.0
    has_gaia: bool = False
    gaia_ready_at: float = 0.0
    has_phu_chu: bool = False
    last_hit_at: float = -99.0
    has_khien_thanh_quang: bool = False
    ktq_ready_at: float = 0.0
    ktq_base_shield: float = 350.0
    has_hercule: bool = False
    hercule_ready_at: float = 0.0
    hercule_shield: float = 1200.0
    has_giap_ho_menh: bool = False
    revive_charges: int = 0
    thane_passive_ready_at: float = 0.0
    thane_passive_end: float = -1.0
    anti_heal_windows: list[tuple[float, float, float]] = field(default_factory=list)
    # Tracking
    total_damage_taken: float = 0.0
    total_healed: float = 0.0
    total_shield_absorbed: float = 0.0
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
        "ally_peel_check",
    ]
    payload: dict[str, Any]


def _effective_defense(base_def: float, armor_red: float, pct_pen: float, flat_pen: float) -> float:
    after_red = max(0.0, base_def * (1.0 - armor_red))
    after_pct = max(0.0, after_red * (1.0 - pct_pen))
    return max(0.0, after_pct - flat_pen)


def _def_mitigation(eff_def: float) -> float:
    # Standard Arena of Valor / LoL-style hyperbolic surrogate formula: def / (def + 600)
    return eff_def / (eff_def + 600.0)


def _active_anti_heal(windows: list[tuple[float, float, float]], t: float) -> float:
    # Overlapping windows take maximum reduction (never summed).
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

        # Expire shields
        if t >= state.magic_shield_end:
            state.magic_shield = 0.0
        if t >= state.general_shield_end:
            state.general_shield = 0.0

        if ev.kind == "anti_heal_window":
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
                # Keep largest non-stacking magic shield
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
                # Strictly mutually exclusive: out-of-combat (4%) vs in-combat (1%)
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
                # Bounded surrogate amp for Gaia Huyet thong: +5% per 10% missing, max +25%
                amp = 1.0 + min(0.25, int(missing_ratio * 10) * 0.05)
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
            armor_red = float(ev.payload.get("armor_red", 0.0))
            pct_pen = float(ev.payload.get("pct_pen", 0.0))
            flat_pen = float(ev.payload.get("flat_pen", 0.0))

            if kind == "true":
                # True damage strictly bypasses armor, MR, and Giay ho ve physical mitigation.
                after_def = raw
            elif kind == "physical":
                eff_armor = _effective_defense(state.base_armor, armor_red, pct_pen, flat_pen)
                mit = _def_mitigation(eff_armor)
                # Giay ho ve 10% physical mitigation applied once (multiplicative with armor mitigation)
                after_def = raw * (1.0 - mit) * (1.0 - state.physical_mitigation)
            else:  # magic
                eff_mr = _effective_defense(state.base_mr, armor_red, pct_pen, flat_pen)
                mit = _def_mitigation(eff_mr)
                after_def = raw * (1.0 - mit)

            # Thane passive 40% damage reduction (LIVE_VN) when active (applied to non-true damage)
            if t < state.thane_passive_end and kind != "true":
                after_def *= 0.60

            # Trigger Gaia heal over 2s on taking damage if off ICD
            if state.has_gaia and t >= state.gaia_ready_at:
                state.gaia_ready_at = t + 10.0
                tick_amt = state.max_hp * 0.02  # 4% total over 2 ticks (1s, 2s)
                for dt in (1.0, 2.0):
                    if t + dt <= duration_s + 0.5:
                        heapq.heappush(pq, (t + dt, seq, SimEvent(t + dt, "gaia_tick", {"amount": tick_amt})))
                        seq += 1

            # Trigger Khien Thanh Quang self + ally shield on melee engage window
            if state.has_khien_thanh_quang and t >= state.ktq_ready_at:
                state.ktq_ready_at = t + 10.0
                sh = state.ktq_base_shield + state.max_hp * 0.04
                state.general_shield = max(state.general_shield, sh)
                state.general_shield_end = max(state.general_shield_end, t + 3.0)
                state.ally_shield_granted += sh

            # Absorb with shields (anti-heal never reduces shields!)
            absorbed = 0.0
            rem = after_def
            if kind == "magic" and state.magic_shield > 0:
                take = min(state.magic_shield, rem)
                state.magic_shield -= take
                rem -= take
                absorbed += take
            if state.general_shield > 0 and rem > 0 and kind != "true":
                take = min(state.general_shield, rem)
                state.general_shield -= take
                rem -= take
                absorbed += take

            state.total_shield_absorbed += absorbed
            state.hp = max(0.0, state.hp - rem)
            state.total_damage_taken += rem

            # Trigger Thane passive at <=30% HP threshold if ready
            if 0 < state.hp <= 0.30 * state.max_hp and t >= state.thane_passive_ready_at:
                state.thane_passive_ready_at = t + 75.0
                state.thane_passive_end = t + 4.0

            # Trigger Hercule shield at <=40% HP if ready
            if state.has_hercule and 0 < state.hp <= 0.40 * state.max_hp and t >= state.hercule_ready_at:
                state.hercule_ready_at = t + 60.0
                state.general_shield = max(state.general_shield, state.hercule_shield)
                state.general_shield_end = max(state.general_shield_end, t + 8.0)

            # Giap ho menh revive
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


def _sum_item_stats(
    item_ids: list[str],
    knowledge: KnowledgeAdapter,
    *,
    hero_level: int,
    rune_stats: dict[str, float],
) -> tuple[dict[str, float], int | None, str, list[str]]:
    # Base Thane surrogate stats (unverified hero base stats -> explicitly flagged!)
    base_hp = 3400.0 + 360.0 * (hero_level - 1) + rune_stats.get("stat.hp", 0.0)
    base_armor = 140.0 + 24.0 * (hero_level - 1) + rune_stats.get("stat.armor", 0.0)
    base_mr = 65.0 + 11.0 * (hero_level - 1) + rune_stats.get("stat.magic-defense", 0.0)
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
    uncertainties: list[str] = ["Chỉ số gốc theo cấp của Thane dùng surrogate chưa xác minh."]

    for iid in item_ids:
        rec = knowledge.items[iid]
        if rec.price.is_known and isinstance(rec.price.value, (int, float)):
            if total_gold is not None:
                total_gold += int(rec.price.value)
            if conf_order.get(rec.price.evidence_layer, 0) < conf_order.get(min_conf, 0):
                min_conf = rec.price.evidence_layer
        else:
            total_gold = None
            min_conf = "unknown"
            uncertainties.append(f"Thiếu giá xác minh cho {rec.name}.")

        if rec.hp.is_known and isinstance(rec.hp.value, (int, float)):
            base_hp += float(rec.hp.value)
        if rec.armor.is_known and isinstance(rec.armor.value, (int, float)):
            base_armor += float(rec.armor.value)
        if rec.magic_defense.is_known and isinstance(rec.magic_defense.value, (int, float)):
            base_mr += float(rec.magic_defense.value)
        if rec.cdr.is_known and isinstance(rec.cdr.value, (int, float)):
            cdr += float(rec.cdr.value)

        # Support Tier-3 bonus HP (LIVE_VN: 400-820 scaled by level)
        if rec.is_completed_support:
            base_hp += 400.0 + (420.0 * max(0, hero_level - 6) / 9.0)
            if iid.startswith("dai-dia-"):
                # Earth aura candidate: 32-60 armor & mr
                base_armor += 32.0 + (28.0 * max(0, hero_level - 6) / 9.0)
                base_mr += 32.0 + (28.0 * max(0, hero_level - 6) / 9.0)

        # Troy level MR growth candidate (0-112)
        if iid == "huan-chuong-troy":
            base_mr += 112.0 * (hero_level - 1) / 14.0

    return (
        {
            "hp": base_hp,
            "armor": base_armor,
            "mr": base_mr,
            "cdr": min(0.40, cdr),
        },
        total_gold,
        min_conf,
        uncertainties,
    )


def _build_combat_state(
    item_ids: list[str],
    stats: dict[str, float],
    *,
    hero_level: int,
    support_shield_ready: bool = True,
) -> CombatState:
    item_set = set(item_ids)
    troy_shield = 460.0 + (840.0 * (hero_level - 1) / 14.0) if "huan-chuong-troy" in item_set else 0.0
    ktq_base = 250.0 + (250.0 * (hero_level - 1) / 14.0)
    hercule_sh = 880.0 + (1120.0 * (hero_level - 1) / 14.0)
    st = CombatState(
        max_hp=stats["hp"],
        hp=stats["hp"],
        base_armor=stats["armor"],
        base_mr=stats["mr"],
        physical_mitigation=0.10 if "giay-ho-ve" in item_set else 0.0,
        magic_shield_max=troy_shield,
        magic_shield=troy_shield,
        magic_shield_end=15.0 if troy_shield > 0 else -1.0,
        has_gaia="giap-gaia" in item_set,
        has_phu_chu="phu-chu-truong-sinh" in item_set,
        has_khien_thanh_quang="khien-thanh-quang" in item_set,
        ktq_base_shield=ktq_base,
        has_hercule="hercule-thinh-no" in item_set,
        hercule_shield=hercule_sh,
        has_giap_ho_menh="giap-ho-menh" in item_set,
        revive_charges=1 if "giap-ho-menh" in item_set else 0,
    )
    if support_shield_ready and ("dai-dia-than-khien" in item_set or "liet-hoa-than-khien" in item_set):
        sup_shield = 680.0 + (1120.0 * (hero_level - 1) / 14.0)
        st.general_shield = sup_shield
        st.general_shield_end = 3.0
        st.ally_shield_granted += sup_shield
    return st


def _generate_scenario_events(
    scenario_name: str,
    threat: TeamThreatEncoding,
    item_set: set[str],
    *,
    hero_level: int,
    regime: Literal["nominal", "high_pen", "low_uptime"],
) -> tuple[list[SimEvent], float]:
    """Build deterministic combat events driven by the enemy TeamThreatEncoding."""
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

    scale = 0.62 if hero_level <= 9 else (0.82 if hero_level <= 12 else 1.0)
    pen_mult = 1.35 if regime == "high_pen" else 1.0
    as_slow_uptime = 0.55 if regime == "low_uptime" else 1.0

    # Unique group 'linh-gac' deduplication (never double-counted!)
    as_slow = 0.0
    if "khien-that-truyen" in item_set or "khien-huyen-thoai" in item_set:
        as_slow = 0.30 * as_slow_uptime

    pct_apen = min(0.45, (0.18 + 0.22 * s_apen) * pen_mult)
    pct_mpen = min(0.45, (0.18 + 0.22 * s_mpen) * pen_mult)
    flat_pen = 120.0 * scale * pen_mult

    events: list[SimEvent] = []
    if s_anti_heal > 0.2:
        events.append(SimEvent(0.5, "anti_heal_window", {"start_s": 0.5, "end_s": 5.5, "reduction": 0.40}))

    if scenario_name == "burst_combo":
        dur = 4.0
        phys_burst = (1200.0 + 1800.0 * (s_phys / 2.2) + 900.0 * s_crit) * (0.7 + 0.3 * s_burst) * scale
        magic_burst = (1200.0 + 2100.0 * (s_magic / 2.2)) * (0.7 + 0.3 * s_burst) * scale
        true_burst = (400.0 + 1100.0 * s_true) * scale
        hp_true_ratio = 0.07 * min(1.5, s_hp) * (0.6 + 0.4 * s_true)
        for t, frac in ((0.4, 0.35), (1.1, 0.40), (2.0, 0.25)):
            if phys_burst > 0:
                events.append(
                    SimEvent(
                        t,
                        "damage",
                        {"damage_kind": "physical", "flat": phys_burst * frac, "pct_pen": pct_apen, "flat_pen": flat_pen},
                    )
                )
            if magic_burst > 0:
                events.append(
                    SimEvent(
                        t + 0.05,
                        "damage",
                        {"damage_kind": "magic", "flat": magic_burst * frac, "pct_pen": pct_mpen, "flat_pen": flat_pen},
                    )
                )
            if true_burst > 0 or hp_true_ratio > 0:
                events.append(
                    SimEvent(
                        t + 0.1,
                        "damage",
                        {
                            "damage_kind": "true",
                            "flat": true_burst * frac,
                            "target_max_hp_ratio": hp_true_ratio * frac,
                        },
                    )
                )
    elif scenario_name == "sustained_dps":
        dur = 10.0
        dps_factor = 1.0 - 0.65 * as_slow  # AS slow reduces auto-attack cadence
        phys_dps = (450.0 + 750.0 * (s_phys / 2.2) + 450.0 * s_crit) * (0.6 + 0.4 * s_sust) * scale * dps_factor
        magic_dps = (250.0 + 600.0 * (s_magic / 2.2)) * (0.6 + 0.4 * s_sust) * scale
        true_dps = (120.0 + 380.0 * s_true) * scale * dps_factor
        hp_ratio_sec = 0.022 * min(1.5, s_hp)
        for sec in range(1, 10):
            t = float(sec)
            events.append(
                SimEvent(t, "damage", {"damage_kind": "physical", "flat": phys_dps, "pct_pen": pct_apen, "flat_pen": flat_pen})
            )
            if magic_dps > 0:
                events.append(
                    SimEvent(t + 0.1, "damage", {"damage_kind": "magic", "flat": magic_dps, "pct_pen": pct_mpen, "flat_pen": flat_pen})
                )
            if true_dps > 0 or hp_ratio_sec > 0:
                events.append(
                    SimEvent(t + 0.2, "damage", {"damage_kind": "true", "flat": true_dps, "target_max_hp_ratio": hp_ratio_sec})
                )
    else:  # poke_disengage (waves at t=0.5, 1.5, then 4s gap allowing Phu chu OOC regen, then t=6.0)
        dur = 9.0
        poke_scale = 0.6 + 0.5 * threat.axis_max["poke"]
        m_poke = (900.0 + 1300.0 * (s_magic / 2.0)) * poke_scale * scale
        p_poke = (700.0 + 1000.0 * (s_phys / 2.0)) * poke_scale * scale
        for t in (0.5, 1.5, 6.2):
            events.append(
                SimEvent(t, "damage", {"damage_kind": "magic", "flat": m_poke * 0.45, "pct_pen": pct_mpen, "flat_pen": flat_pen})
            )
            events.append(
                SimEvent(t + 0.05, "damage", {"damage_kind": "physical", "flat": p_poke * 0.40, "pct_pen": pct_apen, "flat_pen": flat_pen})
            )

    events.sort(key=lambda e: e.time_s)
    return events, dur


def evaluate_build(
    item_ids: list[str],
    threat: TeamThreatEncoding,
    knowledge: KnowledgeAdapter,
    *,
    rune_stats: dict[str, float] | None = None,
    record_trace: bool = False,
) -> BuildEvaluation:
    """Evaluate a 6-item build across Slot 3, Slot 4, and Slot 6 checkpoints & sensitivity regimes."""
    rstats = rune_stats or {}
    checkpoints_spec = [
        ("slot_3", item_ids[:3], 9),
        ("slot_4", item_ids[:4], 12),
        ("slot_6", item_ids[:6], 15),
    ]
    checkpoints: dict[str, CheckpointSummary] = {}
    all_uncertainties: list[str] = []
    trace_bundle: dict[str, Any] = {}
    slot6_scores: dict[tuple[str, str], float] = {}
    full_stats: dict[str, float] = {}
    full_gold: int | None = None

    for label, sub_items, lvl in checkpoints_spec:
        stats, gold, gold_ev, unc = _sum_item_stats(
            sub_items, knowledge, hero_level=lvl, rune_stats=rstats
        )
        if label == "slot_6":
            full_stats = stats
            full_gold = gold
        all_uncertainties.extend(unc)
        sub_set = set(sub_items)

        nominal_ratios: list[float] = []
        worst_ratios: list[float] = []
        for scen in ("burst_combo", "sustained_dps", "poke_disengage"):
            for regime in ("nominal", "high_pen", "low_uptime"):
                if label != "slot_6" and regime == "low_uptime" and scen == "poke_disengage":
                    continue
                st = _build_combat_state(sub_items, stats, hero_level=lvl)
                evs, dur = _generate_scenario_events(
                    scen, threat, sub_set, hero_level=lvl, regime=regime  # type: ignore[arg-type]
                )
                res = simulate_timeline(st, evs, duration_s=dur, record_trace=record_trace and label == "slot_4" and regime == "nominal")
                raw_ratio = max(0.0, res.hp / res.max_hp) if res.deaths == 0 else 0.0
                ratio = raw_ratio if res.deaths == 0 else max(0.0, 0.05 * (res.hp / res.max_hp))
                if label == "slot_6":
                    slot6_scores[(scen, regime)] = round(raw_ratio, 4)
                if regime == "nominal":
                    nominal_ratios.append(ratio)
                    if record_trace and label == "slot_4":
                        trace_bundle[f"{label}_{scen}"] = {
                            "hp_end": round(res.hp, 1),
                            "max_hp": round(res.max_hp, 1),
                            "deaths": res.deaths,
                            "shield_absorbed": round(res.total_shield_absorbed, 1),
                            "healed": round(res.total_healed, 1),
                            "events": res.trace[:12],
                        }
                worst_ratios.append(ratio)

        checkpoints[label] = CheckpointSummary(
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

    # Reuse slot_6 detailed scenario breakdown
    full_set = set(item_ids)
    burst_surv = slot6_scores[("burst_combo", "nominal")]
    sust_surv = slot6_scores[("sustained_dps", "nominal")]
    poke_surv = slot6_scores[("poke_disengage", "nominal")]
    high_pen_surv = min(
        slot6_scores[("burst_combo", "high_pen")],
        slot6_scores[("sustained_dps", "high_pen")],
    )

    # Peel utility: CC reduction (Giay kien cuong), Cleanse/Shield/Reveal support item match, KTQ ally shield, CDR
    peel_utility = 0.35 * full_stats["cdr"] / 0.40
    sup_id = item_ids[0]
    enemy_cc = threat.axis_max["hard_cc"] + 0.5 * threat.axis_sum["hard_cc"] / 5.0
    enemy_burst = threat.axis_max["burst"] + threat.interactions["cc_burst_synergy"]
    enemy_stealth = threat.interactions["stealth_ambush_pressure"]
    if "mo-troi" in sup_id:
        peel_utility += 0.30 + 0.40 * min(1.0, enemy_cc)
    elif "than-khien" in sup_id:
        peel_utility += 0.25 + 0.40 * min(1.0, enemy_burst)
    elif "ma-nhan" in sup_id:
        peel_utility += 0.20 + 0.55 * min(1.0, enemy_stealth)
    elif "hoi-huyet" in sup_id:
        peel_utility += 0.22 + 0.25 * min(1.0, threat.axis_max["poke"])
    elif "than-toc" in sup_id:
        peel_utility += 0.20 + 0.25 * min(1.0, threat.axis_max["mobility"])

    if "khien-thanh-quang" in full_set:
        peel_utility += 0.16
    if "giay-kien-cuong" in full_set:
        peel_utility += 0.14 * min(1.0, enemy_cc)
    if "ao-choang-bang-gia" in full_set:
        peel_utility += 0.08
    peel_utility = round(min(1.0, peel_utility), 4)

    # Anti-heal impact: Ra Hỏa diệm 40% reduction ONLY against true healing, NOT shields!
    heal_need = min(1.0, threat.axis_sum["healing"] / 1.4 + 0.35 * threat.interactions["heal_amp_synergy"])
    if "ao-choang-than-ra" in full_set:
        # Attenuate if enemies are ranged poke or rely on shields rather than healing
        contact_uptime = 0.85 if threat.axis_max["dive"] > 0.35 else 0.60
        anti_heal_impact = round(min(1.0, heal_need * contact_uptime * (1.0 - 0.35 * threat.interactions["shield_without_heal_ratio"])), 4)
    else:
        anti_heal_impact = round(max(0.0, 0.30 - 0.30 * heal_need), 4)

    # Midgame survival & gold efficiency at slot 3 and 4
    mid_surv = round(0.55 * checkpoints["slot_3"].survival_ratio + 0.45 * checkpoints["slot_4"].survival_ratio, 4)
    s4_gold = checkpoints["slot_4"].gold_cost or 7000
    gold_eff_mid = round(checkpoints["slot_4"].survival_ratio / (s4_gold / 6850.0), 4)

    worst_case = round(
        min(
            checkpoints["slot_3"].worst_case_survival_ratio,
            checkpoints["slot_4"].worst_case_survival_ratio,
            high_pen_surv,
        ),
        4,
    )

    # Uncertainty penalty based on unverified prices/stats in chosen items & enemy data
    unverified_items = sum(
        1 for iid in item_ids if knowledge.items[iid].price.evidence_layer != "LIVE_VN"
    )
    unc_penalty = round(min(1.0, 0.06 * unverified_items + 0.35 * threat.team_uncertainty), 4)

    objectives = {
        "midgame_survival": mid_surv,
        "burst_survival": burst_surv,
        "sustained_survival": round(0.75 * sust_surv + 0.25 * poke_surv, 4),
        "peel_utility": peel_utility,
        "anti_heal_impact": anti_heal_impact,
        "gold_efficiency_mid": gold_eff_mid,
        "worst_case_survival": worst_case,
        "uncertainty_penalty": unc_penalty,
    }
    sensitivity_deltas = {
        "high_pen_drop": round(min(burst_surv, sust_surv) - high_pen_surv, 4),
        "slot3_to_slot6_spread": round(checkpoints["slot_6"].survival_ratio - checkpoints["slot_3"].survival_ratio, 4),
        "full_gold": float(full_gold or 0),
    }

    return BuildEvaluation(
        items=tuple(item_ids),
        model_kind=SURROGATE_MODEL_KIND,
        checkpoints=checkpoints,
        objectives=objectives,
        sensitivity_deltas=sensitivity_deltas,
        uncertainty_notes=tuple(dict.fromkeys(all_uncertainties)),
        scenario_trace=trace_bundle,
    )
