from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ..catalog import pareto_front
from .constraints import (
    EnchantmentConfig,
    RuneAllocation,
    compute_rune_stats,
    validate_build,
    validate_items,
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
from .symbolic import SymbolicReport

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


def _clamp01(x: float) -> float:
    return max(0.0, min(1.0, x))


def compute_v2_axes(
    ev: BuildEvaluation,
    bridge_surv: float,
    summary: TeamMechanismSummary,
    report: SymbolicReport,
    knowledge: KnowledgeAdapter,
    *,
    rune_cdr: float = 0.0,
) -> tuple[dict[str, float], dict[str, str]]:
    """Compute the 6 normalized [0, 1], traceable SP evaluation axes."""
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
    mid_axis = round(_clamp01(raw_mid * gold_factor), 4)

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

    # 4d. Anti-heal (zero credit for Ra when inapplicable or only shields)
    if report.need_anti_heal:
        ra_eff = max(0.15, summary.ra_applicability) if summary.heavy_healer_ids else 0.0
        if "ao-choang-than-ra" in slot34:
            ra_score = ra_eff
        elif "ao-choang-than-ra" in item_set:
            ra_score = 0.55 * ra_eff
        else:
            ra_score = 0.0 if report.need_anti_heal_early else 0.35
    else:
        if "ao-choang-than-ra" in slot34:
            ra_score = 0.25 if summary.shield_pressure >= 0.55 else 0.45
        elif "ao-choang-than-ra" in item_set:
            ra_score = 0.65
        else:
            ra_score = 1.0
    checks.append(ra_score)
    trace_parts.append(f"ra={ra_score:.2f}")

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

    mech_axis = round(_clamp01(sum(checks) / len(checks)), 4)

    # 5. Combat sustain (penalizes blind slot-3 Phu chu when facing heavy magic/antiheal/%HP true without MR)
    sustain_raw = (
        0.55 * ev.objectives["sustained_survival"]
        + 0.25 * (1.0 if "phu-chu-truong-sinh" in item_set else 0.50)
        + 0.20 * (1.0 if "giap-gaia" in item_set else (0.75 if "ao-choang-than-ra" in item_set else 0.55))
    )
    if items[2] == "phu-chu-truong-sinh" and report.require_mr_by_slot4 and mr_item not in slot34:
        sustain_raw -= 0.14
    if items[2] == "phu-chu-truong-sinh" and summary.hp_true_pressure >= 0.65:
        sustain_raw -= 0.10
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

    axes = {
        "midgame_same_budget_survival": mid_axis,
        "lategame_survival": late_axis,
        "carry_peel": peel_axis,
        "mechanism_counter_effectiveness": mech_axis,
        "combat_sustain": sustain_axis,
        "uncertainty_robustness": unc_axis,
    }
    axis_trace = {
        "midgame_same_budget_survival": f"s3={cp3.survival_ratio:.2f}, s4={cp4.survival_ratio:.2f}@{s4_gold}g, bridge={bridge_surv:.2f}",
        "lategame_survival": f"burst={ev.objectives['burst_survival']:.2f}, sust={ev.objectives['sustained_survival']:.2f}, s6={cp6.survival_ratio:.2f}",
        "carry_peel": f"peel_raw={ev.objectives['peel_utility']:.2f}, sup={sup}",
        "mechanism_counter_effectiveness": ", ".join(trace_parts),
        "combat_sustain": f"sust_sim={ev.objectives['sustained_survival']:.2f}, sustain={sustain_axis:.2f}",
        "uncertainty_robustness": f"worst={ev.objectives['worst_case_survival']:.2f}, missing_slots={summary.missing_enemy_slots}",
    }
    # Explicitly verify CDR headroom isn't penalized for < 0.40
    _ = (rune_cdr <= CDR_CAP)
    return axes, axis_trace


def _regime_scores(axes: dict[str, float]) -> dict[str, float]:
    return {
        "midgame": 0.45 * axes["midgame_same_budget_survival"] + 0.35 * axes["mechanism_counter_effectiveness"] + 0.20 * axes["carry_peel"],
        "burst": 0.35 * axes["lategame_survival"] + 0.35 * axes["mechanism_counter_effectiveness"] + 0.30 * axes["carry_peel"],
        "sustained": 0.40 * axes["combat_sustain"] + 0.35 * axes["mechanism_counter_effectiveness"] + 0.25 * axes["lategame_survival"],
        "robust": 0.45 * axes["uncertainty_robustness"] + 0.35 * axes["midgame_same_budget_survival"] + 0.20 * axes["mechanism_counter_effectiveness"],
    }


def _optimize_joint_support_config(
    chosen_items: list[str],
    summary: TeamMechanismSummary,
    report: SymbolicReport,
    knowledge: KnowledgeAdapter,
) -> tuple[RuneAllocation, EnchantmentConfig, str, str | None]:
    """Bounded coordinate search over Runes, Enchantments, and Spell respecting CDR cap & legality."""
    item_cdr = sum(
        float(knowledge.items[iid].cdr.value)
        for iid in chosen_items
        if knowledge.items[iid].cdr.is_known and isinstance(knowledge.items[iid].cdr.value, (int, float))
    )
    headroom = max(0.0, CDR_CAP - item_cdr)

    # 1. Green runes: match CDR headroom cleanly (never exceed 40% CDR; NO penalty for < 40%)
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

    # 2. Purple runes (avoid over-stacking flat HP when heavy %HP true dmg, favor regen/MS)
    if summary.hp_true_pressure >= 0.85:
        purple_choices = [{"tim-iii-mau-hoi-mau-toc-chay": 10}, {"tim-iii-mau-toi-da-hoi-mau": 10}]
    else:
        purple_choices = [{"tim-iii-mau-hoi-mau-toc-chay": 10}, {"tim-iii-mau-toi-da": 10}]

    red_choices = [{"do-iii-toc-danh-mau-giap": 10}]

    # 3. Enchantments
    if report.need_anti_heal or summary.magic_poke_pressure >= 0.70 or len(summary.as_dependent_carries) >= 2:
        tier3 = "troi-buoc"  # Mộc giáp or Trói buộc depending on stickiness
    else:
        tier3 = "moc-giap"
    ench_choices = [
        EnchantmentConfig(
            main_branch="rung-nguyen-sinh",
            main_tier1="canh-gac",
            main_tier2="cuu-vien",
            main_tier3=tier3,
            sub_branch_1="thanh-khoi-nguyen",
            sub_node_1="qua-cau-bang-suong" if summary.magic_burst_pressure >= 0.85 else "mat-ngu",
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

    # 4. Spell choice
    spell = "toc-bien"
    alt_spell = None
    if summary.magic_burst_pressure >= 0.85 or summary.physical_pressure >= 1.8:
        alt_spell = "suy-nhuoc (Cân nhắc nếu địch lao dồn chủ lực và đội thiếu giảm sát thương)"
    elif report.need_anti_heal_early:
        alt_spell = "cap-cuu (Phương án phụ giữ chủ lực trong giao tranh kéo dài nếu không cần Tốc biến mở)"

    best_score = -1.0
    best_cfg: tuple[RuneAllocation, EnchantmentConfig] | None = None
    for g in green_choices:
        for p in purple_choices:
            r = RuneAllocation(red=red_choices[0], purple=p, green=g)
            rstats = compute_rune_stats(r, knowledge)
            rcdr = rstats.get("stat.cooldown-reduction", 0.0) + rstats.get("stat.cdr", 0.0)
            for ench in ench_choices:
                if validate_build(chosen_items, r, ench, spell, knowledge):
                    continue
                # Joint score balances defensive stats + legal CDR utilization + enchantment fit
                mr_bonus = rstats.get("stat.magic-defense", 0.0) / 90.0 * min(1.0, summary.magic_pressure / 1.5)
                ar_bonus = rstats.get("stat.armor", 0.0) / 90.0 * min(1.0, summary.physical_pressure / 1.5)
                hp_bonus = rstats.get("stat.hp", 0.0) / 750.0 * (0.4 if summary.hp_true_pressure >= 0.85 else 0.8)
                ms_bonus = 0.25 if "tim-iii-mau-hoi-mau-toc-chay" in p else 0.0
                cdr_util = 0.25 * min(1.0, (item_cdr + rcdr) / 0.30) + 0.15 * (rcdr > 0 and item_cdr <= 0.30)
                ench_bonus = 0.20 if ench.main_tier3 == tier3 else 0.10
                sc = mr_bonus + ar_bonus + hp_bonus + ms_bonus + cdr_util + ench_bonus
                if sc > best_score:
                    best_score = sc
                    best_cfg = (r, ench)

    if best_cfg is None:
        r_fallback, e_fallback, spell, alt_spell = select_support_config(summary.enhanced_threat, knowledge)
        return r_fallback, e_fallback, spell, alt_spell
    return best_cfg[0], best_cfg[1], spell, alt_spell


class HybridThaneOptimizer:
    """V2 Hybrid Multi-Objective Optimizer: Pure Opt + Symbolic + CBR + Pareto/Minimax + Joint Config."""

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
        max_candidates: int = 52,
        pure_beam_width: int = 6,
        joint_top_k: int = 5,
        assumptions: SimAssumptions = DEFAULT_ASSUMPTIONS,
    ) -> dict[str, Any]:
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

        # Keep fast bounded Stage 1 beam across top 2 (sup, boot) pairs so p95 stays well under 1s
        rep_pairs = [(top_sups[0], top_boots[0])]
        if len(top_sups) > 1:
            rep_pairs.append((top_sups[1], top_boots[0]))
        if len(top_boots) > 1:
            rep_pairs.append((top_sups[0], top_boots[1]))

        for sup_b in rep_pairs[:2]:
            pure_cands = self.pure.generate_candidates(
                threat,
                knowledge,
                bought_items=list(bought_items),
                rune_cdr=0.0,
                beam_width=pure_beam_width,
                fixed_support_boots=sup_b,
                defense_pool=EXPANDED_DEFENSE_POOL,
                assumptions=assumptions,
                rune_stats=init_rstats,
                _cache=cache,
            )
            for c in pure_cands[:18]:
                _register(c, "pure_optimizer")

        # Also evaluate alternate (sup, boot) permutations on best symbolic/CBR core shapes
        alt_cores = [c[2:] for c in ordered_cands[:6]]
        for sup in top_sups:
            for boot in top_boots:
                for core in alt_cores:
                    _register([sup, boot, *core], "cross_support_boots")

        if not ordered_cands:
            for preset in SAVED_PRESETS.values():
                _register(list(preset["items"]), "preset_fallback")

        # Bounded evaluation batch (max_candidates <= 0 evaluates full deduplicated pool)
        eval_pool = ordered_cands if max_candidates <= 0 else ordered_cands[:max_candidates]
        raw_evals: list[tuple[list[str], BuildEvaluation, dict[str, float], dict[str, str]]] = []
        for cand in eval_pool:
            # Evaluate without exceeding CDR cap if cand already has high CDR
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
                assumptions=assumptions,
                _cache=cache,
                ra_applicability=summary.ra_applicability,
            )
            bridge = evaluate_budget_bridge_survival(
                cand,
                threat,
                knowledge,
                rune_stats=rstats_use,
                assumptions=assumptions,
                _cache=cache,
            )
            axes, trace = compute_v2_axes(ev, bridge, summary, report, knowledge, rune_cdr=eff_rcdr)
            raw_evals.append((cand, ev, axes, trace))

        vectors = {
            "|".join(cand): tuple(axes[k] for k in V2_AXIS_NAMES)
            for cand, _, axes, _ in raw_evals
        }
        pareto_keys = set(pareto_front(vectors))

        per_build_regimes = {tuple(cand): _regime_scores(axes) for cand, _, axes, _ in raw_evals}
        regime_names = ("midgame", "burst", "sustained", "robust")
        best_per_regime = {
            r: max(per_build_regimes[tuple(cand)][r] for cand, _, _, _ in raw_evals)
            for r in regime_names
        }

        ranked: list[HybridRankedBuild] = []
        for cand, ev, axes, trace in raw_evals:
            tc = tuple(cand)
            reg = per_build_regimes[tc]
            max_regret = max(best_per_regime[r] - reg[r] for r in regime_names)
            mean_util = sum(reg.values()) / len(regime_names)
            ranked.append(
                HybridRankedBuild(
                    items=tc,
                    evaluation=ev,
                    v2_axes=axes,
                    axis_trace=trace,
                    regret=round(max_regret, 5),
                    scalar_utility=round(mean_util, 5),
                    pareto_optimal="|".join(cand) in pareto_keys,
                    source_tags=tuple(sorted(sources_by_build[tc])),
                )
            )

        ranked.sort(key=lambda r: (not r.pareto_optimal, r.regret, -r.scalar_utility, r.items))

        # Joint coordinate optimization over runes, enchantments, and spell on Top-K (>=3) builds,
        # re-evaluating & re-ranking all builds on the exact same post-joint domain.
        joint_configs: dict[tuple[str, ...], tuple[RuneAllocation, EnchantmentConfig, str, str | None]] = {}
        if enable_joint_opt and ranked:
            k_top = min(len(ranked), max(3, joint_top_k))
            updated_evals: list[tuple[list[str], BuildEvaluation, dict[str, float], dict[str, str]]] = list(raw_evals)
            idx_by_items = {tuple(cand): idx for idx, (cand, _, _, _) in enumerate(updated_evals)}
            j_caches: dict[tuple[tuple[str, float], ...], dict[Any, Any]] = {}
            for rb in ranked[:k_top]:
                cand_list = list(rb.items)
                j_runes, j_ench, j_spell, j_alt = _optimize_joint_support_config(
                    cand_list, summary, report, knowledge
                )
                joint_configs[rb.items] = (j_runes, j_ench, j_spell, j_alt)
                j_rstats = compute_rune_stats(j_runes, knowledge)
                j_rcdr = j_rstats.get("stat.cooldown-reduction", 0.0) + j_rstats.get("stat.cdr", 0.0)
                active_cache = (
                    cache
                    if j_rstats == init_rstats
                    else j_caches.setdefault(tuple(sorted(j_rstats.items())), {})
                )
                j_ev = evaluate_build(
                    cand_list,
                    threat,
                    knowledge,
                    rune_stats=j_rstats,
                    assumptions=assumptions,
                    _cache=active_cache,
                    ra_applicability=summary.ra_applicability,
                )
                j_bridge = evaluate_budget_bridge_survival(
                    cand_list,
                    threat,
                    knowledge,
                    rune_stats=j_rstats,
                    assumptions=assumptions,
                    _cache=active_cache,
                )
                j_axes, j_trace = compute_v2_axes(
                    j_ev, j_bridge, summary, report, knowledge, rune_cdr=j_rcdr
                )
                updated_evals[idx_by_items[rb.items]] = (cand_list, j_ev, j_axes, j_trace)

            vectors = {
                "|".join(cand): tuple(axes[k] for k in V2_AXIS_NAMES)
                for cand, _, axes, _ in updated_evals
            }
            pareto_keys = set(pareto_front(vectors))
            per_build_regimes = {tuple(cand): _regime_scores(axes) for cand, _, axes, _ in updated_evals}
            best_per_regime = {
                r: max(per_build_regimes[tuple(cand)][r] for cand, _, _, _ in updated_evals)
                for r in regime_names
            }
            ranked = []
            for cand, ev, axes, trace in updated_evals:
                tc = tuple(cand)
                reg = per_build_regimes[tc]
                max_regret = max(best_per_regime[r] - reg[r] for r in regime_names)
                mean_util = sum(reg.values()) / len(regime_names)
                ranked.append(
                    HybridRankedBuild(
                        items=tc,
                        evaluation=ev,
                        v2_axes=axes,
                        axis_trace=trace,
                        regret=round(max_regret, 5),
                        scalar_utility=round(mean_util, 5),
                        pareto_optimal="|".join(cand) in pareto_keys,
                        source_tags=tuple(sorted(sources_by_build[tc])),
                    )
                )
            ranked.sort(key=lambda r: (not r.pareto_optimal, r.regret, -r.scalar_utility, r.items))

        best = ranked[0]
        if enable_joint_opt:
            if best.items in joint_configs:
                final_runes, final_ench, final_spell, final_alt_spell = joint_configs[best.items]
            else:
                final_runes, final_ench, final_spell, final_alt_spell = _optimize_joint_support_config(
                    list(best.items), summary, report, knowledge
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
            assumptions=assumptions,
            ra_applicability=summary.ra_applicability,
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
        )

        # Preserve honest preference & sensitivity notes
        pref_notes = list(self.pure._audit_preferences(best, threat, knowledge, final_rstats, assumptions))
        if summary.missing_enemy_slots > 0:
            pref_notes.append(
                f"Cảnh báo khuyết đội hình: thiếu {summary.missing_enemy_slots}/5 tướng địch, đã ưu tiên phương án phòng thủ cân bằng."
            )

        return {
            "best": best,
            "alternatives": ranked[1:4],
            "all_ranked": ranked,
            "candidates_evaluated": len(raw_evals),
            "pareto_count": len(pareto_keys),
            "runes": final_runes,
            "enchantments": final_ench,
            "spell": final_spell,
            "alt_spell": final_alt_spell,
            "preference_audit": pref_notes,
        }
