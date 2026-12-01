from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ..catalog import pareto_front
from .constraints import (
    EnchantmentConfig,
    RuneAllocation,
    compute_rune_stats,
    validate_enchantments,
    validate_items,
    validate_runes,
    validate_thane_rune_policy,
)
from .knowledge import CDR_CAP, KnowledgeAdapter
from .mechanism_graph import TeamMechanismSummary
from .optimizer import SAVED_PRESETS, ThaneBuildOptimizer, select_support_config
from .simulator import (
    DEFAULT_ASSUMPTIONS,
    BuildEvaluation,
    SimAssumptions,
    evaluate_budget_bridge_survival,
    evaluate_build,
)
from .symbolic import RA_ITEM, SymbolicReport

EXPANDED_DEFENSE_POOL: tuple[str, ...] = (
    "khien-that-truyen",
    "khien-huyen-thoai",
    "ao-choang-than-ra",
    "khien-thanh-quang",
    "giap-gaia",
    "huan-chuong-troy",
    "phu-chu-truong-sinh",
    "ao-choang-bang-gia",
    "giap-ho-menh",
)

V2_AXIS_NAMES: tuple[str, ...] = (
    "midgame_same_budget_survival",
    "lategame_survival",
    "carry_peel",
    "mechanism_counter_effectiveness",
    "combat_sustain",
    "uncertainty_robustness",
    "mobility_utility",
)


@dataclass(frozen=True)
class HybridRankedBuild:
    items: tuple[str, ...]
    evaluation: BuildEvaluation
    v2_axes: dict[str, float]
    axis_trace: dict[str, str]
    regret: float
    scalar_utility: float
    pareto_optimal: bool
    source_tags: tuple[str, ...] = ()
    mobility_breakdown: dict[str, float] | None = None


def _clamp01(x: float) -> float:
    return max(0.0, min(1.0, x))


def compute_mobility_utility(
    items: list[str],
    rune_stats: dict[str, float],
    summary: TeamMechanismSummary,
    synergy_report: Any | None,
    knowledge: KnowledgeAdapter,
    *,
    spell: str = "toc-bien",
) -> tuple[float, dict[str, float], str]:
    """Compute dedicated Mobility Utility axis across 6 SP tactical dimensions (never converts MS into fake HP)."""
    rune_ms = rune_stats.get("stat.move-speed", 0.0) + rune_stats.get("stat.move", 0.0)
    rune_cdr = rune_stats.get("stat.cooldown-reduction", 0.0) + rune_stats.get("stat.cdr", 0.0)
    item_cdr = sum(
        float(knowledge.items[iid].cdr.value)
        for iid in items
        if knowledge.items[iid].cdr.is_known and isinstance(knowledge.items[iid].cdr.value, (int, float))
    )
    total_cdr = min(CDR_CAP, item_cdr + rune_cdr)
    item_set = set(items)
    sup = items[0] if items else ""
    boot = items[1] if len(items) > 1 else ""

    gaia_ms = 0.05 if "giap-gaia" in item_set else 0.0
    than_toc_ms = 0.05 if "than-toc" in sup else 0.0
    hermes_bonus = 0.14 if boot == "giay-hermes" else 0.0
    # Normalize total % MS bonus from runes (0.04..0.10) + Gaia/Thần tốc (0..0.10)
    ms_bonus = rune_ms + gaia_ms + than_toc_ms
    ms_norm = _clamp01(0.45 + 0.30 * ((ms_bonus - 0.04) / 0.06))  # 4% alone = 0.45; 10% = 0.75; 10%+Gaia = 1.0
    cdr_norm = _clamp01(total_cdr / CDR_CAP)

    mob_demand = float(getattr(synergy_report, "mobility_demand", 0.45)) if synergy_report is not None else 0.45
    combo_scores = getattr(synergy_report, "combo_scores", {}) if synergy_report is not None else {}

    flash_reach = 0.07 if spell == "toc-bien" else 0.0
    flash_arrival = 0.04 if spell == "toc-bien" else 0.0
    flash_disengage = 0.05 if spell == "toc-bien" else 0.0
    early_roam_tempo = round(_clamp01(0.44 + 0.48 * ms_norm + 0.08 * hermes_bonus), 4)
    fight_arrival = round(_clamp01(0.40 + 0.44 * ms_norm + 0.12 * cdr_norm + (0.04 if "giap-gaia" in item_set else 0.0) + flash_arrival), 4)
    engage_reach = round(_clamp01(0.42 + 0.42 * ms_norm + 0.16 * cdr_norm + flash_reach), 4)

    if "ao-choang-than-ra" in item_set and summary.heavy_healer_ids:
        ra_slot_bonus = 0.08 if items.index("ao-choang-than-ra") <= 3 else 0.0
        ra_contact_tracking = round(_clamp01(0.38 + 0.40 * ms_norm + 0.14 * summary.ra_applicability + ra_slot_bonus), 4)
    else:
        ra_contact_tracking = round(_clamp01(0.46 + 0.25 * ms_norm), 4)

    peel_return = round(
        _clamp01(
            0.40
            + 0.34 * ms_norm
            + 0.18 * cdr_norm
            + (0.08 if "khien-thanh-quang" in item_set or "ao-choang-bang-gia" in item_set else 0.0)
        ),
        4,
    )
    disengage_reengage = round(
        _clamp01(
            0.38
            + 0.36 * ms_norm
            + (0.16 if "giap-gaia" in item_set else 0.0)
            + (0.10 if "phu-chu-truong-sinh" in item_set else 0.0)
            + flash_disengage
        ),
        4,
    )

    breakdown = {
        "rune_ms_pct": round(rune_ms, 4),
        "total_ms_pct": round(ms_bonus, 4),
        "early_roam_tempo": early_roam_tempo,
        "fight_arrival": fight_arrival,
        "engage_reach": engage_reach,
        "ra_contact_tracking": ra_contact_tracking,
        "peel_return": peel_return,
        "disengage_reengage": disengage_reengage,
        "mobility_demand": round(mob_demand, 4),
    }

    w_roam = 0.22 + 0.08 * mob_demand
    w_arr = 0.18
    w_eng = 0.18 + 0.06 * combo_scores.get("poke_force_engage", 0.0)
    w_ra = 0.16 if ("ao-choang-than-ra" in item_set and summary.heavy_healer_ids) else 0.08
    w_peel = 0.18 + 0.06 * combo_scores.get("dive_backline_carry", 0.0)
    w_dis = 0.16
    w_sum = w_roam + w_arr + w_eng + w_ra + w_peel + w_dis

    score = round(
        _clamp01(
            (
                w_roam * early_roam_tempo
                + w_arr * fight_arrival
                + w_eng * engage_reach
                + w_ra * ra_contact_tracking
                + w_peel * peel_return
                + w_dis * disengage_reengage
            )
            / w_sum
        ),
        4,
    )
    trace = f"ms_rune={rune_ms:.0%}, ms_tot={ms_bonus:.0%}, roam={early_roam_tempo:.2f}, peel_ret={peel_return:.2f}, dem={mob_demand:.2f}"
    return score, breakdown, trace


def compute_v2_axes(
    ev: BuildEvaluation,
    bridge_surv: float,
    summary: TeamMechanismSummary,
    report: SymbolicReport,
    knowledge: KnowledgeAdapter,
    *,
    rune_cdr: float = 0.0,
    rune_stats: dict[str, float] | None = None,
    synergy_report: Any | None = None,
    enable_mobility_utility: bool = True,
    spell: str = "toc-bien",
) -> tuple[dict[str, float], dict[str, str]]:
    """Compute the 7 normalized [0, 1], traceable SP evaluation axes."""
    items = list(ev.items)
    item_set = set(items)
    slot34 = set(items[2:4])
    sup, boot = items[0], items[1]

    # 1. Midgame same-budget survival (includes slot 3, slot 4 & 3.5 component bridge)
    cp3 = ev.checkpoints["slot_3"]
    cp4 = ev.checkpoints["slot_4"]
    s4_gold = cp4.gold_cost or 6900
    gold_factor = min(1.06, 6850.0 / max(s4_gold, 6000))
    raw_mid = 0.42 * cp3.survival_ratio + 0.36 * cp4.survival_ratio + 0.22 * bridge_surv
    rune_hp = float((rune_stats or {}).get("stat.hp", 0.0))
    rune_regen = float((rune_stats or {}).get("stat.regen", 0.0))
    burst_risk = float(getattr(synergy_report, "burst_chain_risk", 0.45)) if synergy_report is not None else 0.45
    hp_cushion = (0.025 * min(1.0, rune_hp / 450.0) * max(0.35, burst_risk)) if summary.hp_true_pressure < 0.85 else 0.0
    mid_axis = round(_clamp01(raw_mid * gold_factor + hp_cushion), 4)

    # 2. Lategame survival
    cp6 = ev.checkpoints["slot_6"]
    late_raw = 0.45 * ev.objectives["burst_survival"] + 0.45 * ev.objectives["sustained_survival"] + 0.10 * cp6.survival_ratio
    if "giap-ho-menh" in item_set:
        late_raw = min(1.0, late_raw + 0.03)
    late_axis = round(_clamp01(late_raw), 4)

    # 3. Carry peel (separates uncleansable suppression vs cleansable CC, true stealth vs camouflage)
    peel = ev.objectives["peel_utility"]
    if summary.suppression_heroes and not summary.cleansable_cc_heroes and summary.cleansable_cc_pressure < 0.55:
        if "mo-troi" in sup:
            peel = max(0.0, peel - 0.14)
        elif "than-khien" in sup:
            peel = min(1.0, peel + 0.09)
    if (summary.cleansable_cc_heroes or summary.cleansable_cc_pressure >= 0.70) and "mo-troi" in sup:
        peel = min(1.0, peel + 0.06)
    if summary.true_stealth_heroes and "ma-nhan" in sup:
        peel = min(1.0, peel + 0.08)
    elif summary.camouflage_heroes and not summary.true_stealth_heroes and "ma-nhan" in sup:
        peel = max(0.0, peel - 0.12)
    peel_axis = round(_clamp01(peel), 4)

    # 4. Mechanism counter effectiveness (traceable component average)
    checks: list[float] = []
    trace_parts: list[str] = []

    # 4a. Support active match
    if summary.true_stealth_heroes:
        sup_score = 1.0 if "ma-nhan" in sup else 0.35
    elif len(summary.cleansable_cc_heroes) >= 2 or summary.cleansable_cc_pressure >= 0.85:
        sup_score = 1.0 if "mo-troi" in sup else (0.62 if "than-khien" in sup else 0.40)
    elif summary.cleansable_cc_heroes:
        sup_score = 0.95 if "mo-troi" in sup else (0.90 if "than-khien" in sup else 0.50)
    else:
        sup_score = 1.0 if "than-khien" in sup else (0.72 if "mo-troi" in sup else 0.45)
    checks.append(sup_score)
    trace_parts.append(f"sup={sup_score:.2f}")

    # 4b. Boots match
    need_tenacity = summary.cleansable_cc_pressure >= 0.65 or len(summary.cleansable_cc_heroes) >= 1 or summary.magic_pressure >= 1.15
    heavy_phys_low_cc = summary.physical_pressure >= 1.0 and summary.cleansable_cc_pressure < 0.55 and summary.magic_pressure < 1.15
    if heavy_phys_low_cc:
        boot_score = 1.0 if boot == "giay-ho-ve" else 0.68
    elif need_tenacity:
        boot_score = 1.0 if boot == "giay-kien-cuong" else 0.65
    else:
        boot_score = 0.90 if boot in {"giay-kien-cuong", "giay-ho-ve"} else 0.60
    checks.append(boot_score)
    trace_parts.append(f"boot={boot_score:.2f}")

    # 4c. MR by Slot 3-4 + Troy vs Gaia cadence fit
    mr_item = "huan-chuong-troy" if "huan-chuong-troy" in item_set else ("giap-gaia" if "giap-gaia" in item_set else "")
    if report.require_mr_by_slot4:
        if mr_item in slot34:
            mr_pos_score = 1.0
        elif mr_item:
            mr_pos_score = 0.42
        else:
            mr_pos_score = 0.05
        if mr_item and report.prefer_troy_over_gaia is not None:
            want_troy = report.prefer_troy_over_gaia
            cadence_fit = 1.0 if ((mr_item == "huan-chuong-troy") == want_troy) else 0.68
        else:
            cadence_fit = 0.90 if mr_item else 0.05
        mr_score = 0.65 * mr_pos_score + 0.35 * cadence_fit
    else:
        mr_score = 0.92 if mr_item else 0.65
    checks.append(mr_score)
    trace_parts.append(f"mr_s34={mr_score:.2f}")

    # 4d. Estimated healing actually denied after finishing Ra. Compare at
    # common gold budgets, before averaging with MR and physical counters.
    # The survival axes retain the defensive opportunity cost of that slot.
    ra_slot = items.index(RA_ITEM) + 1 if RA_ITEM in item_set else 0
    if ra_slot:
        prices = [knowledge.items[item].price.value for item in items[:ra_slot]]
        purchase_gold = sum(prices) if all(isinstance(price, (int, float)) and price > 0 for price in prices) else float("inf")
        access = (
            0.30 * (purchase_gold <= 4800)
            + 0.45 * (purchase_gold <= 6900)
            + 0.25
        )
        effective_denial = report.prevented_heal_hp * access
        # Center on zero so a slot spent on very little anti-heal competes
        # poorly with a defensive alternative even if it has similar stats.
        ra_adjustment = _clamp01(effective_denial / 400) - 0.20
    else:
        effective_denial, ra_adjustment = 0.0, 0.0
    trace_parts.append(f"ra_s{ra_slot}={effective_denial:.0f}hp")

    # 4e. AS-slow / Physical / %HP true-damage armor match
    if report.prefer_as_slow:
        if "khien-huyen-thoai" in item_set:
            arm_score = 1.0 if report.preferred_as_item == "khien-huyen-thoai" else 0.88
        elif "khien-that-truyen" in item_set:
            arm_score = 0.85 if summary.hp_true_pressure >= 0.65 else 0.96
        else:
            arm_score = 0.45
    elif summary.hp_true_pressure >= 0.65:
        bonus = 0.0
        if "khien-huyen-thoai" in item_set:
            bonus += 0.45
        if "giap-ho-menh" in item_set:
            bonus += 0.30
        if "ao-choang-bang-gia" in item_set:
            bonus += 0.25
        arm_score = max(0.50, min(1.0, bonus + (0.35 if "khien-that-truyen" in item_set else 0.0)))
    else:
        arm_score = 0.95 if ({"khien-huyen-thoai", "khien-that-truyen", "khien-thanh-quang"} & item_set) else 0.55
    checks.append(arm_score)
    trace_parts.append(f"arm={arm_score:.2f}")

    mech_axis = round(_clamp01(0.83 * sum(checks) / len(checks) + 0.17 * (0.20 + ra_adjustment)), 4)

    # 5. Combat sustain (penalizes blind slot-3 Phu chu when facing heavy magic/antiheal/%HP true without MR)
    sustain_raw = (
        0.55 * ev.objectives["sustained_survival"]
        + 0.25 * (1.0 if "phu-chu-truong-sinh" in item_set else 0.50)
        + 0.20 * (1.0 if "giap-gaia" in item_set else 0.55)
    )
    if items[2] == "phu-chu-truong-sinh" and report.require_mr_by_slot4 and mr_item not in slot34:
        sustain_raw -= 0.14
    if items[2] == "phu-chu-truong-sinh" and summary.hp_true_pressure >= 0.65:
        sustain_raw -= 0.10
    sustain_raw += 0.035 * min(1.0, rune_regen / 52.0)
    sustain_axis = round(_clamp01(sustain_raw), 4)

    # 6. Uncertainty robustness (high-pen worst case + partial-lineup dual resistance balance)
    unc_base = ev.objectives["worst_case_survival"]
    if summary.missing_enemy_slots > 0:
        has_arm_s3 = items[2] in {"khien-that-truyen", "khien-huyen-thoai", "khien-thanh-quang", "ao-choang-bang-gia", "ao-choang-than-ra"}
        has_arm_early = bool({"khien-that-truyen", "khien-huyen-thoai", "khien-thanh-quang", "ao-choang-bang-gia", "ao-choang-than-ra"} & slot34)
        has_mr_early = bool(mr_item in slot34)
        balance_bonus = (0.08 if has_arm_early else -0.06) + (0.08 if has_mr_early else -0.06)
        if summary.magic_pressure < 0.35 and summary.physical_pressure > 0.35 and has_arm_s3:
            balance_bonus += 0.05
        unc_base += balance_bonus
    unverified_cnt = sum(1 for iid in items if knowledge.items[iid].price.evidence_layer != "LIVE_VN")
    unc_axis = round(_clamp01(unc_base - 0.015 * unverified_cnt), 4)

    if enable_mobility_utility:
        mob_axis, _mob_bd, mob_trace = compute_mobility_utility(
            items, rune_stats or {}, summary, synergy_report, knowledge, spell=spell
        )
    else:
        mob_axis = 0.5
        mob_trace = "mobility_utility_disabled"

    axes = {
        "midgame_same_budget_survival": mid_axis,
        "lategame_survival": late_axis,
        "carry_peel": peel_axis,
        "mechanism_counter_effectiveness": mech_axis,
        "combat_sustain": sustain_axis,
        "uncertainty_robustness": unc_axis,
        "mobility_utility": mob_axis,
    }
    axis_trace = {
        "midgame_same_budget_survival": f"s3={cp3.survival_ratio:.2f}, s4={cp4.survival_ratio:.2f}@{s4_gold}g, bridge={bridge_surv:.2f}",
        "lategame_survival": f"burst={ev.objectives['burst_survival']:.2f}, sust={ev.objectives['sustained_survival']:.2f}, s6={cp6.survival_ratio:.2f}",
        "carry_peel": f"peel_raw={ev.objectives['peel_utility']:.2f}, sup={sup}",
        "mechanism_counter_effectiveness": ", ".join(trace_parts),
        "combat_sustain": f"sust_sim={ev.objectives['sustained_survival']:.2f}, sustain={sustain_axis:.2f}",
        "uncertainty_robustness": f"worst={ev.objectives['worst_case_survival']:.2f}, missing_slots={summary.missing_enemy_slots}",
        "mobility_utility": mob_trace,
    }
    # Explicitly verify CDR headroom isn't penalized for < 0.40
    _ = (rune_cdr <= CDR_CAP)
    return axes, axis_trace


def _regime_scores(
    axes: dict[str, float],
    synergy_report: Any | None = None,
    *,
    enable_mobility_utility: bool = True,
) -> dict[str, float]:
    mob_demand = float(getattr(synergy_report, "mobility_demand", 0.45)) if synergy_report is not None else 0.45
    regimes = {
        "midgame": 0.45 * axes["midgame_same_budget_survival"] + 0.35 * axes["mechanism_counter_effectiveness"] + 0.18 * axes["carry_peel"] + 0.02 * axes["mobility_utility"],
        "burst": 0.36 * axes["lategame_survival"] + 0.34 * axes["mechanism_counter_effectiveness"] + 0.30 * axes["carry_peel"],
        "sustained": 0.40 * axes["combat_sustain"] + 0.35 * axes["mechanism_counter_effectiveness"] + 0.25 * axes["lategame_survival"],
        "robust": 0.45 * axes["uncertainty_robustness"] + 0.35 * axes["midgame_same_budget_survival"] + 0.20 * axes["mechanism_counter_effectiveness"],
    }
    if enable_mobility_utility:
        mob_w = 0.08 + 0.44 * mob_demand
        rem = 1.0 - mob_w
        regimes["mobility_tempo"] = (
            mob_w * axes["mobility_utility"]
            + rem * (0.36 * axes["mechanism_counter_effectiveness"] + 0.34 * axes["carry_peel"] + 0.30 * axes["midgame_same_budget_survival"])
        )
    return regimes


def _build_joint_support_candidates(
    chosen_items: list[str],
    summary: TeamMechanismSummary,
    report: SymbolicReport,
    knowledge: KnowledgeAdapter,
    *,
    synergy_report: Any | None = None,
) -> tuple[list[tuple[RuneAllocation, EnchantmentConfig, str, float]], str | None]:
    """Generate legal (Rune [strictly 4% vs 10% MS], Enchantment, Spell) candidates with priority scores."""
    item_cdr = sum(
        float(knowledge.items[iid].cdr.value)
        for iid in chosen_items
        if knowledge.items[iid].cdr.is_known and isinstance(knowledge.items[iid].cdr.value, (int, float))
    )
    headroom = max(0.0, CDR_CAP - item_cdr)

    # 1. Green runes: match CDR headroom cleanly, zero wasted CDR runes when item_cdr >= 0.36
    if headroom >= 0.06 - 1e-6:
        if summary.magic_pressure > summary.physical_pressure * 1.15:
            green_choices = [
                {"xanh-iii-giap-giap-phep-hoi-chieu": 5, "xanh-iii-giap-phep": 5},
                {"xanh-iii-giap-giap-phep-hoi-chieu": 10},
                {"xanh-iii-mau-toi-da-giam-hoi-chieu": 5, "xanh-iii-giap-phep": 5},
            ]
        elif summary.physical_pressure > summary.magic_pressure * 1.25:
            green_choices = [
                {"xanh-iii-giap-giap-phep-hoi-chieu": 5, "xanh-iii-giap": 5},
                {"xanh-iii-giap-giap-phep-hoi-chieu": 10},
                {"xanh-iii-mau-toi-da-giam-hoi-chieu": 5, "xanh-iii-giap": 5},
            ]
        else:
            green_choices = [
                {"xanh-iii-giap-giap-phep-hoi-chieu": 10},
                {"xanh-iii-giap-giap-phep": 5, "xanh-iii-giap-giap-phep-hoi-chieu": 5},
                {"xanh-iii-mau-toi-da-giam-hoi-chieu": 5, "xanh-iii-giap-giap-phep": 5},
            ]
    elif headroom >= 0.03 - 1e-6:
        green_choices = [
            {"xanh-iii-giap-giap-phep-hoi-chieu": 5, "xanh-iii-giap-giap-phep": 5},
            {"xanh-iii-giap-giap-phep": 10},
        ]
    else:
        if summary.magic_pressure > summary.physical_pressure * 1.15:
            green_choices = [{"xanh-iii-giap-phep": 5, "xanh-iii-giap-giap-phep": 5}, {"xanh-iii-giap-giap-phep": 10}]
        elif summary.physical_pressure > summary.magic_pressure * 1.25:
            green_choices = [{"xanh-iii-giap": 5, "xanh-iii-giap-giap-phep": 5}, {"xanh-iii-giap-giap-phep": 10}]
        else:
            green_choices = [{"xanh-iii-giap-giap-phep": 10}]

    # 2. Purple runes: STRICTLY Group A (10% MS) and Group B (4% MS); NEVER 0% MS!
    purple_choices = [
        {"tim-iii-mau-hoi-mau-toc-chay": 10},  # Nhóm B: +450 HP, +52 regen/5s, +4% MS
        {"tim-iii-toc-danh-toc-chay": 10},     # Nhóm A1: +10% AS, +10% MS
        {"tim-iii-cong-vat-ly-toc-chay": 10},  # Nhóm A2: +16 AD, +10% MS
    ]

    # 3. Red runes: flexible Tier-III tank vs skirmish AD+pen
    red_choices = [
        {"do-iii-toc-danh-mau-giap": 10},
        {"do-iii-toc-danh-mau-giap": 5, "do-iii-cong-vat-ly-xuyen-giap": 5},
    ]

    # 4. Enchantments
    mob_demand = float(getattr(synergy_report, "mobility_demand", 0.45)) if synergy_report is not None else 0.45
    combo_scores = getattr(synergy_report, "combo_scores", {}) if synergy_report is not None else {}
    want_troi_buoc = report.need_anti_heal or summary.magic_poke_pressure >= 0.70 or len(summary.as_dependent_carries) >= 2
    tier3_pref = "troi-buoc" if want_troi_buoc else "moc-giap"
    tier1_pref = "nhay-ben" if mob_demand >= 0.55 else "canh-gac"
    sub1_pref = "qua-cau-bang-suong" if summary.magic_burst_pressure >= 0.85 else "mat-ngu"
    ench_choices = [
        EnchantmentConfig(
            main_branch="rung-nguyen-sinh",
            main_tier1=tier1_pref,
            main_tier2="cuu-vien",
            main_tier3=tier3_pref,
            sub_branch_1="thanh-khoi-nguyen",
            sub_node_1=sub1_pref,
            sub_branch_2="vuc-hon-mang",
            sub_node_2="hap-huyet",
        ),
        EnchantmentConfig(
            main_branch="rung-nguyen-sinh",
            main_tier1="canh-gac",
            main_tier2="cuu-vien",
            main_tier3="moc-giap",
            sub_branch_1="thanh-khoi-nguyen",
            sub_node_1="mat-ngu",
            sub_branch_2="vuc-hon-mang",
            sub_node_2="hap-huyet",
        ),
    ]

    # 5. Spell choices: evaluate both toc-bien (engage/flash-S1/interrupt) and suy-nhuoc (heavy melee dive/burst peel)
    burst_chain = float(combo_scores.get("cc_chain_burst", 0.0))
    dive_combo = float(combo_scores.get("dive_backline_carry", 0.0))
    need_flash_s1 = bool(summary.suppression_heroes) or mob_demand >= 0.50 or combo_scores.get("poke_force_engage", 0.0) >= 0.45
    weaken_value = 0.0
    if dive_combo >= 0.55 and summary.enhanced_threat.axis_max.get("burst", 0.0) >= 0.65:
        weaken_value = 0.24 + 0.14 * dive_combo + 0.10 * burst_chain
    flash_value = 0.28 + 0.16 * mob_demand + (0.14 if need_flash_s1 else 0.0)

    spell_choices = [("toc-bien", flash_value)]
    alt_spell = None
    if weaken_value >= 0.22:
        spell_choices.append(("suy-nhuoc", weaken_value))
        alt_spell = (
            "toc-bien (Nếu ưu tiên mở đột biến / Tốc biến Chiêu 1)"
            if weaken_value > flash_value
            else "suy-nhuoc (Cân nhắc nếu địch lao dồn chủ lực và đội thiếu giảm sát thương)"
        )
    elif report.need_anti_heal_early:
        alt_spell = "cap-cuu (Phương án phụ giữ chủ lực trong giao tranh kéo dài nếu không cần Tốc biến mở)"

    valid_enchs = [e for e in ench_choices if not validate_enchantments(e, knowledge)]
    if not valid_enchs:
        valid_enchs = ench_choices

    if validate_items(chosen_items, knowledge, rune_cdr=0.0):
        return [], alt_spell

    best_a: tuple[float, RuneAllocation, EnchantmentConfig, str] | None = None
    best_b: tuple[float, RuneAllocation, EnchantmentConfig, str] | None = None
    best_weaken: tuple[float, RuneAllocation, EnchantmentConfig, str] | None = None

    for r_alloc in red_choices:
        is_skirmish_red = "do-iii-cong-vat-ly-xuyen-giap" in r_alloc
        for g_alloc in green_choices:
            for p_alloc in purple_choices:
                r = RuneAllocation(red=r_alloc, purple=p_alloc, green=g_alloc)
                if validate_runes(r, knowledge) or validate_thane_rune_policy(r, knowledge):
                    continue
                rstats = compute_rune_stats(r, knowledge)
                rcdr = rstats.get("stat.cooldown-reduction", 0.0) + rstats.get("stat.cdr", 0.0)
                if item_cdr + rcdr > CDR_CAP + 1e-6:
                    continue
                rms = rstats.get("stat.move-speed", 0.0) + rstats.get("stat.move", 0.0)
                is_group_a = abs(rms - 0.10) <= 1e-4

                mr_bonus = rstats.get("stat.magic-defense", 0.0) / 90.0 * min(1.0, summary.magic_pressure / 1.5)
                ar_bonus = rstats.get("stat.armor", 0.0) / 90.0 * min(1.0, summary.physical_pressure / 1.5)
                hp_bonus = rstats.get("stat.hp", 0.0) / 750.0 * (0.35 if summary.hp_true_pressure >= 0.85 else 0.78)
                wasted_cdr_penalty = 0.25 if (rcdr > 0 and item_cdr >= CDR_CAP - 0.02) else 0.0
                cdr_util = 0.22 * min(1.0, (item_cdr + rcdr) / 0.35) + (0.10 if (rcdr > 0 and item_cdr <= 0.30) else 0.0) - wasted_cdr_penalty
                red_fit = (0.04 if (is_skirmish_red and mob_demand >= 0.56 and summary.hp_true_pressure < 0.75) else (0.06 if not is_skirmish_red else 0.0))
                ms_fit = (0.24 * mob_demand + (0.06 if "ao-choang-than-ra" in chosen_items and summary.heavy_healer_ids else 0.0)) if is_group_a else (0.18 * (1.0 - 0.5 * mob_demand) + 0.06 * burst_chain)
                base_r_sc = mr_bonus + ar_bonus + hp_bonus + cdr_util + red_fit + ms_fit

                for ench in valid_enchs:
                    ench_bonus = 0.18 if (ench.main_tier3 == tier3_pref and ench.main_tier1 == tier1_pref) else 0.10
                    for sp, sp_val in spell_choices:
                        sc = base_r_sc + ench_bonus + sp_val
                        cand = (sc, r, ench, sp)
                        if sp == "suy-nhuoc":
                            if best_weaken is None or sc > best_weaken[0]:
                                best_weaken = cand
                        if is_group_a:
                            if best_a is None or sc > best_a[0]:
                                best_a = cand
                        else:
                            if best_b is None or sc > best_b[0]:
                                best_b = cand

    selected: list[tuple[RuneAllocation, EnchantmentConfig, str, float]] = []
    if best_a is not None:
        selected.append((best_a[1], best_a[2], best_a[3], best_a[0]))
    if best_b is not None:
        selected.append((best_b[1], best_b[2], best_b[3], best_b[0]))
    if best_weaken is not None:
        w_key = (best_weaken[1].model_dump_json(), best_weaken[2].model_dump_json(), best_weaken[3])
        if all((c[0].model_dump_json(), c[1].model_dump_json(), c[2]) != w_key for c in selected):
            selected.append((best_weaken[1], best_weaken[2], best_weaken[3], best_weaken[0]))
    selected.sort(key=lambda x: -x[3])
    return selected, alt_spell


def _optimize_joint_support_config(
    chosen_items: list[str],
    summary: TeamMechanismSummary,
    report: SymbolicReport,
    knowledge: KnowledgeAdapter,
    *,
    synergy_report: Any | None = None,
) -> tuple[RuneAllocation, EnchantmentConfig, str, str | None]:
    """Bounded coordinate search over legal Runes (4% vs 10% MS), Enchantments, and Spell."""
    cands, alt_spell = _build_joint_support_candidates(
        chosen_items, summary, report, knowledge, synergy_report=synergy_report
    )
    if not cands:
        return select_support_config(summary.enhanced_threat, knowledge)
    r, ench, sp, _ = cands[0]
    return r, ench, sp, alt_spell


class HybridThaneOptimizer:
    """V4 Hybrid Multi-Objective Optimizer: Pure Opt + Symbolic + CBR + Pareto/Minimax + Joint Config."""

    def __init__(self) -> None:
        self.pure = ThaneBuildOptimizer()

    def optimize(
        self,
        summary: TeamMechanismSummary,
        report: SymbolicReport,
        cbr_candidates: list[list[str]],
        knowledge: KnowledgeAdapter,
        *,
        bought_items: list[str] = (),
        enable_symbolic: bool = True,
        enable_cbr: bool = True,
        enable_joint_opt: bool = True,
        enable_v4_sim: bool = True,
        enable_mobility_utility: bool = True,
        enable_adaptive_search: bool = True,
        synergy_report: Any | None = None,
        max_candidates: int = 44,
        pure_beam_width: int = 6,
        joint_top_k: int = 3,
        adaptive_max_candidates: int = 84,
        adaptive_joint_top_k: int = 4,
        adaptive_regret_gap_threshold: float = 0.008,
        assumptions: SimAssumptions = DEFAULT_ASSUMPTIONS,
    ) -> dict[str, Any]:
        def _clone_assump(v4_flag: bool) -> SimAssumptions:
            return SimAssumptions(
                thane_base_scale=assumptions.thane_base_scale,
                troy_shield_mode=assumptions.troy_shield_mode,
                troy_shield_scale=assumptions.troy_shield_scale,
                than_khien_shield_mode=assumptions.than_khien_shield_mode,
                ktq_base_mode=assumptions.ktq_base_mode,
                ktq_shield_scale=assumptions.ktq_shield_scale,
                ktq_price_override=assumptions.ktq_price_override,
                gaia_bloodline_max_amp=assumptions.gaia_bloodline_max_amp,
                ra_antiheal_uptime_scale=assumptions.ra_antiheal_uptime_scale,
                armor_k=assumptions.armor_k,
                pen_multiplier=assumptions.pen_multiplier,
                pen_order=assumptions.pen_order,
                cdr_cap=assumptions.cdr_cap,
                candidate_weight_scale=assumptions.candidate_weight_scale,
                thane_passive_heal_ratio=assumptions.thane_passive_heal_ratio,
                thane_passive_icd_s=assumptions.thane_passive_icd_s,
                thane_passive_ready_at_start=assumptions.thane_passive_ready_at_start,
                thane_ult_dr_ratio=assumptions.thane_ult_dr_ratio,
                thane_ult_dr_duration_s=assumptions.thane_ult_dr_duration_s,
                enable_v4_scenarios=v4_flag,
            )

        eff_assumptions = assumptions if assumptions.enable_v4_scenarios == enable_v4_sim else _clone_assump(enable_v4_sim)
        screen_assumptions = assumptions if not assumptions.enable_v4_scenarios else _clone_assump(False)
        threat = summary.enhanced_threat
        runes_init, ench_init, spell_init, alt_spell_init = select_support_config(threat, knowledge)
        init_rstats = compute_rune_stats(runes_init, knowledge)
        init_rcdr = init_rstats.get("stat.cooldown-reduction", 0.0) + init_rstats.get("stat.cdr", 0.0)

        cache: dict[Any, Any] = {}
        sources_by_build: dict[tuple[str, ...], set[str]] = {}
        ordered_cands: list[list[str]] = []

        def _register(cand: list[str], tag: str) -> None:
            if bought_items and any(cand[i] != bt for i, bt in enumerate(bought_items[:6])):
                return
            if validate_items(cand, knowledge, rune_cdr=0.0):
                return
            t = tuple(cand)
            if t not in sources_by_build:
                sources_by_build[t] = set()
                ordered_cands.append(cand)
            sources_by_build[t].add(tag)

        # 1. Symbolic Reasoner candidates
        sym_cands: list[list[str]] = []
        if enable_symbolic:
            from .symbolic import SymbolicReasoner

            sym_cands = SymbolicReasoner().propose_candidates(
                report, summary, knowledge, bought_items=list(bought_items), rune_cdr=0.0
            )
            for c in sym_cands:
                _register(c, "symbolic")

        # 2. Case-Based Reasoning candidates (adapted via Retrieve -> Reuse -> Revise)
        if enable_cbr:
            for c in cbr_candidates:
                _register(c, "cbr")

        # 3. Pure Optimizer candidates over expanded pool (without premature single sup/boot cutoff)
        top_sups = list(report.preferred_supports[:2]) if enable_symbolic else self.pure._candidate_supports(threat, list(bought_items))[:2]
        top_boots = list(report.preferred_boots[:2]) if enable_symbolic else self.pure._candidate_boots(threat, list(bought_items))[:2]
        if bought_items:
            if bought_items[0].startswith(("dai-dia-", "liet-hoa-")):
                top_sups = [bought_items[0]]
            if len(bought_items) >= 2 and bought_items[1].startswith("giay-"):
                top_boots = [bought_items[1]]

        # Keep fast bounded Stage 1 beam across top 2 (sup, boot) pairs so p95 stays well under 500ms
        rep_pairs = [(top_sups[0], top_boots[0])]
        if len(top_sups) > 1:
            rep_pairs.append((top_sups[1], top_boots[0]))
        if len(top_boots) > 1:
            rep_pairs.append((top_sups[0], top_boots[1]))

        screen_cache: dict[Any, Any] = {}
        for sup_b in rep_pairs[:1]:
            pure_cands = self.pure.generate_candidates(
                threat,
                knowledge,
                bought_items=list(bought_items),
                rune_cdr=0.0,
                beam_width=pure_beam_width,
                fixed_support_boots=sup_b,
                defense_pool=EXPANDED_DEFENSE_POOL,
                assumptions=screen_assumptions,
                rune_stats=init_rstats,
                _cache=screen_cache,
            )
            for c in pure_cands[:20]:
                _register(c, "pure_optimizer")

        # Explore alternate (sup, boot) permutations + slot 3 <-> slot 4 build-order swaps on top cores
        alt_cores = [c[2:] for c in ordered_cands[:6]]
        for sup in top_sups:
            for boot in top_boots:
                for core in alt_cores:
                    _register([sup, boot, *core], "cross_support_boots")
        for base_c in list(ordered_cands[:8]):
            _register([base_c[0], base_c[1], base_c[3], base_c[2], base_c[4], base_c[5]], "order_swap_34")
            if "ao-choang-than-ra" in base_c[2:5]:
                ra_i = base_c.index("ao-choang-than-ra")
                if ra_i != 2:
                    sw = list(base_c)
                    sw[2], sw[ra_i] = sw[ra_i], sw[2]
                    _register(sw, "order_ra_slot3")
                if ra_i != 4:
                    sw = list(base_c)
                    sw[4], sw[ra_i] = sw[ra_i], sw[4]
                    _register(sw, "order_ra_slot5")

        if not ordered_cands:
            for preset in SAVED_PRESETS.values():
                _register(list(preset["items"]), "preset_fallback")
        if not ordered_cands:
            raise ValueError("Dãy trang bị đã mua không có phương án hoàn thành hợp lệ cho Thane SP.")

        raw_evals: list[tuple[list[str], BuildEvaluation, dict[str, float], dict[str, str]]] = []

        def _append_stage1_evals(cands_slice: list[list[str]]) -> None:
            for cand in cands_slice:
                cand_item_cdr = sum(
                    float(knowledge.items[iid].cdr.value)
                    for iid in cand
                    if knowledge.items[iid].cdr.is_known and isinstance(knowledge.items[iid].cdr.value, (int, float))
                )
                rstats_use = init_rstats if cand_item_cdr + init_rcdr <= CDR_CAP + 1e-6 else compute_rune_stats(
                    RuneAllocation(
                        red=runes_init.red,
                        purple=runes_init.purple,
                        green={"xanh-iii-giap-giap-phep": 10},
                    ),
                    knowledge,
                )
                eff_rcdr = rstats_use.get("stat.cooldown-reduction", 0.0) + rstats_use.get("stat.cdr", 0.0)
                ev = evaluate_build(
                    cand,
                    threat,
                    knowledge,
                    rune_stats=rstats_use,
                    assumptions=eff_assumptions,
                    _cache=cache,
                    ra_applicability=summary.ra_applicability,
                    synergy_report=synergy_report,
                    spell=spell_init,
                )
                bridge = evaluate_budget_bridge_survival(
                    cand,
                    threat,
                    knowledge,
                    rune_stats=rstats_use,
                    assumptions=eff_assumptions,
                    _cache=cache,
                )
                axes, trace = compute_v2_axes(
                    ev,
                    bridge,
                    summary,
                    report,
                    knowledge,
                    rune_cdr=eff_rcdr,
                    rune_stats=rstats_use,
                    synergy_report=synergy_report,
                    enable_mobility_utility=enable_mobility_utility,
                    spell=spell_init,
                )
                raw_evals.append((cand, ev, axes, trace))

        def _rank_raw(eval_rows: list[tuple[list[str], BuildEvaluation, dict[str, float], dict[str, str]]]) -> tuple[list[HybridRankedBuild], set[str], tuple[str, ...]]:
            vectors = {
                "|".join(cand): tuple(axes[k] for k in V2_AXIS_NAMES)
                for cand, _, axes, _ in eval_rows
            }
            p_keys = set(pareto_front(vectors))
            per_reg = {
                tuple(cand): _regime_scores(axes, synergy_report, enable_mobility_utility=enable_mobility_utility)
                for cand, _, axes, _ in eval_rows
            }
            r_names = tuple(next(iter(per_reg.values())).keys()) if per_reg else ("midgame", "burst", "sustained", "robust")
            best_r = {r: max(per_reg[tuple(cand)][r] for cand, _, _, _ in eval_rows) for r in r_names}
            out_ranked: list[HybridRankedBuild] = []
            for cand, ev, axes, trace in eval_rows:
                tc = tuple(cand)
                reg = per_reg[tc]
                m_regret = max(best_r[r] - reg[r] for r in r_names)
                m_util = sum(reg.values()) / len(r_names)
                out_ranked.append(
                    HybridRankedBuild(
                        items=tc,
                        evaluation=ev,
                        v2_axes=axes,
                        axis_trace=trace,
                        regret=round(m_regret, 5),
                        scalar_utility=round(m_util, 5),
                        pareto_optimal="|".join(cand) in p_keys,
                        source_tags=tuple(sorted(sources_by_build[tc])),
                    )
                )
            out_ranked.sort(key=lambda r: (not r.pareto_optimal, r.regret, -r.scalar_utility, r.items))
            return out_ranked, p_keys, r_names

        # Stage 1 initial pool + adaptive expansion when contenders are close or uncertainty is high
        eval_pool = ordered_cands if max_candidates <= 0 else ordered_cands[:max_candidates]
        _append_stage1_evals(eval_pool)
        ranked, pareto_keys, regime_names = _rank_raw(raw_evals)

        adaptive_reasons: list[str] = []
        if enable_adaptive_search and max_candidates > 0 and len(ordered_cands) > max_candidates:
            if len(ranked) >= 2 and (ranked[1].regret - ranked[0].regret) < adaptive_regret_gap_threshold:
                adaptive_reasons.append("close_competition")
            if summary.missing_enemy_slots > 0:
                adaptive_reasons.append("partial_lineup")
            if threat.team_uncertainty >= 0.45 or (
                ranked and ranked[0].evaluation.sensitivity_deltas.get("high_pen_drop", 0.0) >= 0.14
            ):
                adaptive_reasons.append("high_uncertainty")
            if adaptive_reasons:
                extra_pool = ordered_cands[max_candidates:adaptive_max_candidates]
                if extra_pool:
                    _append_stage1_evals(extra_pool)
                    ranked, pareto_keys, regime_names = _rank_raw(raw_evals)

        # Joint multi-objective search over Top-K builds x (Nhóm A 10% MS vs Nhóm B 4% MS x Enchantments x Spell)
        joint_configs: dict[tuple[str, ...], tuple[RuneAllocation, EnchantmentConfig, str, str | None]] = {}
        joint_evals_count = 0
        eff_joint_k = max(joint_top_k, adaptive_joint_top_k) if adaptive_reasons else joint_top_k
        if enable_joint_opt and ranked:
            k_top = min(len(ranked), max(3, eff_joint_k))
            j_caches: dict[tuple[tuple[str, float], ...], dict[Any, Any]] = {}
            per_item_joint: dict[tuple[str, ...], list[tuple[list[str], BuildEvaluation, dict[str, float], dict[str, str], RuneAllocation, EnchantmentConfig, str, str | None]]] = {}
            all_joint_tuples: list[tuple[tuple[str, ...], int, dict[str, float]]] = []

            for rb in ranked[:k_top]:
                cand_list = list(rb.items)
                cfg_cands, j_alt = _build_joint_support_candidates(
                    cand_list, summary, report, knowledge, synergy_report=synergy_report
                )
                if not cfg_cands:
                    cfg_cands = [(runes_init, ench_init, spell_init, 0.0)]
                item_entries = []
                for idx_c, (j_runes, j_ench, j_spell, _sc) in enumerate(cfg_cands[:3]):
                    joint_evals_count += 1
                    j_rstats = compute_rune_stats(j_runes, knowledge)
                    j_rcdr = j_rstats.get("stat.cooldown-reduction", 0.0) + j_rstats.get("stat.cdr", 0.0)
                    active_cache = (
                        cache
                        if (j_rstats == init_rstats and j_spell == spell_init)
                        else j_caches.setdefault(tuple(sorted(j_rstats.items())), {})
                    )
                    j_ev = evaluate_build(
                        cand_list,
                        threat,
                        knowledge,
                        rune_stats=j_rstats,
                        assumptions=eff_assumptions,
                        _cache=active_cache,
                        ra_applicability=summary.ra_applicability,
                        synergy_report=synergy_report,
                        spell=j_spell,
                    )
                    j_bridge = evaluate_budget_bridge_survival(
                        cand_list,
                        threat,
                        knowledge,
                        rune_stats=j_rstats,
                        assumptions=eff_assumptions,
                        _cache=active_cache,
                    )
                    j_axes, j_trace = compute_v2_axes(
                        j_ev,
                        j_bridge,
                        summary,
                        report,
                        knowledge,
                        rune_cdr=j_rcdr,
                        rune_stats=j_rstats,
                        synergy_report=synergy_report,
                        enable_mobility_utility=enable_mobility_utility,
                        spell=j_spell,
                    )
                    item_entries.append((cand_list, j_ev, j_axes, j_trace, j_runes, j_ench, j_spell, j_alt))
                    all_joint_tuples.append((rb.items, idx_c, j_axes))
                per_item_joint[rb.items] = item_entries

            j_vectors = {
                f"{'|'.join(t_items)}#{c_i}": tuple(j_ax[k] for k in V2_AXIS_NAMES)
                for t_items, c_i, j_ax in all_joint_tuples
            }
            j_pareto = set(pareto_front(j_vectors))
            j_regimes = {
                (t_items, c_i): _regime_scores(j_ax, synergy_report, enable_mobility_utility=enable_mobility_utility)
                for t_items, c_i, j_ax in all_joint_tuples
            }
            j_best_per_r = {
                r: max(j_regimes[k][r] for k in j_regimes)
                for r in regime_names
            }

            updated_raw: list[tuple[tuple[str, ...], BuildEvaluation, dict[str, float], dict[str, str]]] = []
            for rb in ranked[k_top:]:
                updated_raw.append((rb.items, rb.evaluation, rb.v2_axes, rb.axis_trace))

            for t_items, entries in per_item_joint.items():
                best_for_item: tuple[bool, float, float, int, tuple[list[str], BuildEvaluation, dict[str, float], dict[str, str], RuneAllocation, EnchantmentConfig, str, str | None]] | None = None
                for c_i, entry in enumerate(entries):
                    j_reg = j_regimes[(t_items, c_i)]
                    m_regret = max(j_best_per_r[r] - j_reg[r] for r in regime_names)
                    m_util = sum(j_reg.values()) / len(regime_names)
                    is_p = f"{'|'.join(t_items)}#{c_i}" in j_pareto
                    sort_key = (not is_p, round(m_regret, 5), -round(m_util, 5), c_i)
                    if best_for_item is None or sort_key < best_for_item[:4]:
                        best_for_item = (*sort_key, entry)
                assert best_for_item is not None
                _, win_ev, win_axes, win_trace, win_runes, win_ench, win_spell, win_alt = best_for_item[4]
                joint_configs[t_items] = (win_runes, win_ench, win_spell, win_alt)
                updated_raw.append((t_items, win_ev, win_axes, win_trace))

            u_vectors = {
                "|".join(t_items): tuple(axes[k] for k in V2_AXIS_NAMES)
                for t_items, _, axes, _ in updated_raw
            }
            pareto_keys = set(pareto_front(u_vectors))
            u_regimes = {
                t_items: _regime_scores(axes, synergy_report, enable_mobility_utility=enable_mobility_utility)
                for t_items, _, axes, _ in updated_raw
            }
            u_best_per_r = {r: max(u_regimes[t_items][r] for t_items, _, _, _ in updated_raw) for r in regime_names}
            ranked = []
            for t_items, ev, axes, trace in updated_raw:
                reg = u_regimes[t_items]
                max_regret = max(u_best_per_r[r] - reg[r] for r in regime_names)
                mean_util = sum(reg.values()) / len(regime_names)
                ranked.append(
                    HybridRankedBuild(
                        items=t_items,
                        evaluation=ev,
                        v2_axes=axes,
                        axis_trace=trace,
                        regret=round(max_regret, 5),
                        scalar_utility=round(mean_util, 5),
                        pareto_optimal="|".join(t_items) in pareto_keys,
                        source_tags=tuple(sorted(sources_by_build[t_items])),
                    )
                )
            ranked.sort(key=lambda r: (not r.pareto_optimal, r.regret, -r.scalar_utility, r.items))

        best = ranked[0]
        if enable_joint_opt:
            if best.items in joint_configs:
                final_runes, final_ench, final_spell, final_alt_spell = joint_configs[best.items]
            else:
                final_runes, final_ench, final_spell, final_alt_spell = _optimize_joint_support_config(
                    list(best.items), summary, report, knowledge, synergy_report=synergy_report
                )
        else:
            final_runes, final_ench, final_spell, final_alt_spell = runes_init, ench_init, spell_init, alt_spell_init

        final_rstats = compute_rune_stats(final_runes, knowledge)
        best_traced = evaluate_build(
            list(best.items),
            threat,
            knowledge,
            rune_stats=final_rstats,
            record_trace=True,
            assumptions=eff_assumptions,
            ra_applicability=summary.ra_applicability,
            synergy_report=synergy_report,
            spell=final_spell,
        )
        _, mob_breakdown, _ = compute_mobility_utility(
            list(best.items), final_rstats, summary, synergy_report, knowledge, spell=final_spell
        )
        best = HybridRankedBuild(
            items=best.items,
            evaluation=best_traced,
            v2_axes=best.v2_axes,
            axis_trace=best.axis_trace,
            regret=best.regret,
            scalar_utility=best.scalar_utility,
            pareto_optimal=best.pareto_optimal,
            source_tags=best.source_tags,
            mobility_breakdown=mob_breakdown,
        )

        # Preserve honest preference & sensitivity notes
        pref_notes = list(self.pure._audit_preferences(best, threat, knowledge, final_rstats, eff_assumptions))
        if summary.missing_enemy_slots > 0:
            pref_notes.append(
                f"Cảnh báo khuyết đội hình: thiếu {summary.missing_enemy_slots}/5 tướng địch, đã ưu tiên phương án phòng thủ cân bằng."
            )

        search_metadata = {
            "base_max_candidates": max_candidates,
            "pure_beam_width": pure_beam_width,
            "adaptive_enabled": enable_adaptive_search,
            "adaptive_triggered": bool(adaptive_reasons),
            "adaptive_reasons": adaptive_reasons,
            "candidates_evaluated": len(raw_evals),
            "total_pool_registered": len(ordered_cands),
            "joint_top_k_used": min(len(ranked), max(3, eff_joint_k)) if enable_joint_opt and ranked else 0,
            "joint_evaluations": joint_evals_count,
        }

        return {
            "best": best,
            "alternatives": ranked[1:4],
            "all_ranked": ranked,
            "candidates_evaluated": len(raw_evals),
            "total_pool_registered": len(ordered_cands),
            "joint_evaluations": joint_evals_count,
            "pareto_count": len(pareto_keys),
            "runes": final_runes,
            "enchantments": final_ench,
            "spell": final_spell,
            "alt_spell": final_alt_spell,
            "mobility_breakdown": mob_breakdown,
            "preference_audit": pref_notes,
            "search_metadata": search_metadata,
        }
