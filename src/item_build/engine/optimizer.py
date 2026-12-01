from __future__ import annotations

from dataclasses import dataclass
from itertools import combinations, permutations
from typing import Any

from ..catalog import DEFENSE_CHECKPOINT_ITEMS, pareto_front
from .constraints import (
    EnchantmentConfig,
    RuneAllocation,
    compute_rune_stats,
    validate_build,
    validate_items,
)
from .knowledge import KnowledgeAdapter
from .simulator import DEFAULT_ASSUMPTIONS, BuildEvaluation, SimAssumptions, evaluate_build
from .threat import TeamThreatEncoding

# Three complete validated loadouts covering key SoloQ ranked situations.
SAVED_PRESETS: dict[str, dict[str, Any]] = {
    "ra-slot-3": {
        "title": "Áo choàng thần Ra slot 3 (Chống hồi phục sớm)",
        "description": "Ưu tiên giảm hồi phục 40% sớm ở slot 3 khi địch có Helen, Florentino, Lauriel hoặc đấu sĩ hồi máu mạnh.",
        "items": [
            "dai-dia-mo-troi",
            "giay-kien-cuong",
            "ao-choang-than-ra",
            "giap-gaia",
            "khien-that-truyen",
            "phu-chu-truong-sinh",
        ],
        "spell": "toc-bien",
        "rune_profile": "balanced_tank",
        "enchantment_profile": "forest_ward_cdr",
    },
    "anti-magic-peel": {
        "title": "Chống dồn phép & Bảo kê chủ lực",
        "description": "Dùng khi địch có pháp sư dồn sát thương phép mạnh và chủ lực cần lá chắn bảo kê sớm.",
        "items": [
            "dai-dia-than-khien",
            "giay-kien-cuong",
            "khien-thanh-quang",
            "huan-chuong-troy",
            "khien-that-truyen",
            "phu-chu-truong-sinh",
        ],
        "spell": "toc-bien",
        "rune_profile": "anti_magic_tank",
        "enchantment_profile": "forest_ward_cdr",
    },
    "anti-dps-sustain": {
        "title": "Chống xạ thủ đánh thường & Giao tranh kéo dài",
        "description": "Kháng sát thương vật lý và giảm tốc đánh xạ thủ, tối ưu lì đòn trước các kèo kéo dài.",
        "items": [
            "dai-dia-mo-troi",
            "giay-ho-ve",
            "khien-that-truyen",
            "giap-gaia",
            "khien-thanh-quang",
            "phu-chu-truong-sinh",
        ],
        "spell": "toc-bien",
        "rune_profile": "anti_phys_tank",
        "enchantment_profile": "forest_bind_river",
    },
}


def build_rune_page(profile: str) -> RuneAllocation:
    if profile == "roam_10ms_tank":
        return RuneAllocation(
            red={"do-iii-toc-danh-mau-giap": 10},
            purple={"tim-iii-toc-danh-toc-chay": 10},
            green={"xanh-iii-giap-giap-phep-hoi-chieu": 10},
        )
    if profile == "roam_10ms_ad":
        return RuneAllocation(
            red={"do-iii-toc-danh-mau-giap": 10},
            purple={"tim-iii-cong-vat-ly-toc-chay": 10},
            green={"xanh-iii-giap-giap-phep-hoi-chieu": 10},
        )
    if profile == "anti_magic_tank":
        return RuneAllocation(
            red={"do-iii-toc-danh-mau-giap": 10},
            purple={"tim-iii-mau-hoi-mau-toc-chay": 10},
            green={"xanh-iii-giap-phep": 5, "xanh-iii-mau-toi-da-giam-hoi-chieu": 5},
        )
    if profile == "anti_phys_tank":
        return RuneAllocation(
            red={"do-iii-toc-danh-mau-giap": 10},
            purple={"tim-iii-mau-hoi-mau-toc-chay": 10},
            green={"xanh-iii-giap": 5, "xanh-iii-mau-toi-da-giam-hoi-chieu": 5},
        )
    return RuneAllocation(
        red={"do-iii-toc-danh-mau-giap": 10},
        purple={"tim-iii-mau-hoi-mau-toc-chay": 10},
        green={"xanh-iii-giap-giap-phep-hoi-chieu": 10},
    )


def build_enchantment_page(profile: str) -> EnchantmentConfig:
    if profile == "forest_bind_river":
        return EnchantmentConfig(
            main_branch="rung-nguyen-sinh",
            main_tier1="canh-gac",
            main_tier2="cuu-vien",
            main_tier3="troi-buoc",
            sub_branch_1="thanh-khoi-nguyen",
            sub_node_1="mat-ngu",
            sub_branch_2="vuc-hon-mang",
            sub_node_2="hap-huyet",
        )
    return EnchantmentConfig(
        main_branch="rung-nguyen-sinh",
        main_tier1="canh-gac",
        main_tier2="cuu-vien",
        main_tier3="moc-giap",
        sub_branch_1="thanh-khoi-nguyen",
        sub_node_1="mat-ngu",
        sub_branch_2="vuc-hon-mang",
        sub_node_2="hap-huyet",
    )


def select_support_config(
    threat: TeamThreatEncoding,
    knowledge: KnowledgeAdapter,
) -> tuple[RuneAllocation, EnchantmentConfig, str, str | None]:
    """Select legal Runes, Enchantment, primary Spell, and optional conditional Spell alternative."""
    phys = threat.axis_sum["physical"]
    magic = threat.axis_sum["magic"]
    if magic > phys * 1.15:
        runes = build_rune_page("anti_magic_tank")
    elif phys > magic * 1.25:
        runes = build_rune_page("anti_phys_tank")
    else:
        runes = build_rune_page("balanced_tank")

    if threat.axis_sum["healing"] >= 0.9 or threat.axis_max["sustained"] >= 0.7:
        ench = build_enchantment_page("forest_bind_river")
    else:
        ench = build_enchantment_page("forest_ward_cdr")

    # Tốc biến is default; surface Suy nhược when enemy has heavy dive+burst without hard stealth ambush
    spell = "toc-bien"
    alt_spell = None
    if threat.axis_max["dive"] >= 0.60 and threat.axis_max["burst"] >= 0.70:
        alt_spell = "suy-nhuoc (Cân nhắc nếu đội hình thiếu mở ép và địch dồn lao thẳng vào chủ lực)"
    return runes, ench, spell, alt_spell


@dataclass(frozen=True)
class RankedBuild:
    items: tuple[str, ...]
    evaluation: BuildEvaluation
    regret: float
    scalar_utility: float
    pareto_optimal: bool


def compute_regime_utilities(ev: BuildEvaluation, threat: TeamThreatEncoding) -> dict[str, float]:
    """Compute interpretable regime utilities from simulator multi-objectives (not a single opaque weight)."""
    obj = ev.objectives
    s_heal = min(1.0, threat.axis_sum["healing"] / 1.4 + 0.3 * threat.interactions["heal_amp_synergy"])
    s_heal_eff = max(0.0, (s_heal - 0.35) / 0.65)
    s_burst = min(1.0, threat.axis_max["burst"] + 0.3 * threat.interactions["cc_burst_synergy"])
    s_sust = min(1.0, threat.axis_max["sustained"])

    midgame_regime = (
        0.53 * obj["midgame_survival"]
        + 0.19 * obj["gold_efficiency_mid"]
        + 0.12 * obj["peel_utility"]
        + 0.16 * obj["anti_heal_impact"] * (s_heal_eff ** 1.5)
    )
    burst_regime = (
        0.52 * obj["burst_survival"]
        + 0.24 * obj["peel_utility"]
        + 0.24 * obj["midgame_survival"]
        - 0.08 * obj["uncertainty_penalty"]
    )
    sustained_regime = (
        0.52 * obj["sustained_survival"]
        + 0.18 * obj["anti_heal_impact"] * (s_heal_eff ** 1.3)
        + 0.20 * obj["midgame_survival"]
        + 0.10 * obj["peel_utility"]
    )
    worst_case_regime = (
        0.62 * obj["worst_case_survival"]
        + 0.18 * obj["peel_utility"]
        + 0.20 * obj["midgame_survival"]
        - 0.12 * obj["uncertainty_penalty"]
    )
    # Enforce anti-greedy slot 3-4 floor: punish builds weak in slot 3
    slot3_floor_penalty = max(0.0, 0.32 - ev.checkpoints["slot_3"].survival_ratio) * 0.8
    # Penalize severe magic-defense gap in slot 3-4 when enemy has meaningful magic threat (lv12 VN Thane base MR=228)
    slot4_mr = ev.checkpoints["slot_4"].total_mr
    magic_gap_penalty = 0.0
    if threat.axis_sum["magic"] >= 0.85 and slot4_mr < 340.0:
        magic_gap_penalty = 0.06 * min(1.0, (340.0 - slot4_mr) / 110.0)

    return {
        "midgame": round(midgame_regime - slot3_floor_penalty - magic_gap_penalty, 5),
        "burst": round(burst_regime * (0.85 + 0.15 * s_burst) - slot3_floor_penalty - magic_gap_penalty, 5),
        "sustained": round(sustained_regime * (0.85 + 0.15 * s_sust) - slot3_floor_penalty - magic_gap_penalty, 5),
        "worst_case": round(worst_case_regime - slot3_floor_penalty - magic_gap_penalty, 5),
    }


def rank_candidates_minimax_regret(
    evaluations: list[BuildEvaluation],
    threat: TeamThreatEncoding,
    *,
    reference_envelope: dict[str, float] | None = None,
) -> list[RankedBuild]:
    """Filter with Pareto dominance then rank by Minimax Regret across combat regimes.

    When comparing an approximate optimizer against an exhaustive oracle, pass
    `reference_envelope` from the exhaustive set so both use the exact same regret baseline.
    """
    if not evaluations:
        return []

    vectors = {
        "|".join(ev.items): (
            ev.objectives["midgame_survival"],
            ev.objectives["burst_survival"],
            ev.objectives["sustained_survival"],
            ev.objectives["peel_utility"],
            ev.objectives["anti_heal_impact"],
            ev.objectives["gold_efficiency_mid"],
            ev.objectives["worst_case_survival"],
        )
        for ev in evaluations
    }
    pareto_keys = set(pareto_front(vectors))

    per_build_regimes = {ev.items: compute_regime_utilities(ev, threat) for ev in evaluations}
    regime_names = ("midgame", "burst", "sustained", "worst_case")
    best_per_regime = (
        dict(reference_envelope)
        if reference_envelope is not None
        else {r: max(per_build_regimes[ev.items][r] for ev in evaluations) for r in regime_names}
    )

    ranked: list[RankedBuild] = []
    for ev in evaluations:
        regimes = per_build_regimes[ev.items]
        max_regret = max(best_per_regime[r] - regimes[r] for r in regime_names)
        mean_util = sum(regimes.values()) / len(regime_names)
        is_pareto = "|".join(ev.items) in pareto_keys
        ranked.append(
            RankedBuild(
                items=ev.items,
                evaluation=ev,
                regret=round(max_regret, 5),
                scalar_utility=round(mean_util, 5),
                pareto_optimal=is_pareto,
            )
        )

    # Sort: Pareto-optimal first, then lowest minimax regret, then highest mean utility, then deterministic IDs
    ranked.sort(key=lambda r: (not r.pareto_optimal, r.regret, -r.scalar_utility, r.items))
    return ranked


class RuleBasedBaseline:
    """Simple transparent rule-based baseline for ablation & benchmark comparison."""

    def recommend(
        self,
        threat: TeamThreatEncoding,
        knowledge: KnowledgeAdapter,
        *,
        bought_items: list[str] = (),
    ) -> list[str]:
        if threat.interactions["stealth_ambush_pressure"] >= 0.45:
            sup = "dai-dia-ma-nhan"
        elif threat.axis_max["burst"] >= 0.65 and threat.axis_sum["magic"] >= threat.axis_sum["physical"]:
            sup = "dai-dia-than-khien"
        else:
            sup = "dai-dia-mo-troi"

        if threat.axis_sum["magic"] > threat.axis_sum["physical"] or threat.axis_max["hard_cc"] >= 0.50:
            boots = "giay-kien-cuong"
        else:
            boots = "giay-ho-ve"

        if threat.axis_sum["healing"] >= 0.90 or threat.interactions["heal_amp_synergy"] >= 0.50:
            core = ["ao-choang-than-ra", "giap-gaia", "khien-that-truyen", "phu-chu-truong-sinh"]
        elif threat.axis_sum["magic"] > threat.axis_sum["physical"] * 1.15:
            core = ["khien-thanh-quang", "huan-chuong-troy", "khien-that-truyen", "phu-chu-truong-sinh"]
        else:
            core = ["khien-that-truyen", "giap-gaia", "khien-thanh-quang", "phu-chu-truong-sinh"]

        items = [sup, boots, *core]
        if bought_items:
            # Keep valid bought prefix up to 2 slots if matching support/boots
            for idx, b in enumerate(bought_items[:6]):
                if idx == 0 and b in knowledge.items and knowledge.items[b].is_completed_support:
                    items[0] = b
                elif idx == 1 and b in knowledge.items and knowledge.items[b].is_completed_boots:
                    items[1] = b
        return items


class ThaneBuildOptimizer:
    """Constraint-aware, Pareto + Minimax Regret optimizer using Beam Search over legal builds."""

    def _candidate_supports(self, threat: TeamThreatEncoding, bought_items: list[str]) -> list[str]:
        if bought_items and bought_items[0].startswith(("dai-dia-", "liet-hoa-")):
            return [bought_items[0]]
        supports = ["dai-dia-mo-troi", "dai-dia-than-khien"]
        if threat.interactions["stealth_ambush_pressure"] >= 0.35:
            supports.insert(0, "dai-dia-ma-nhan")
        if threat.axis_max["poke"] >= 0.55 and "dai-dia-hoi-huyet" not in supports:
            supports.append("dai-dia-hoi-huyet")
        return supports[:3]

    def _candidate_boots(self, threat: TeamThreatEncoding, bought_items: list[str]) -> list[str]:
        if len(bought_items) >= 2 and bought_items[1].startswith("giay-"):
            return [bought_items[1]]
        boots = ["giay-kien-cuong", "giay-ho-ve"]
        if threat.axis_max["hard_cc"] < 0.30 and threat.axis_sum["physical"] < 0.80:
            boots.append("giay-thuat-si")
        return boots

    def generate_candidates(
        self,
        threat: TeamThreatEncoding,
        knowledge: KnowledgeAdapter,
        *,
        bought_items: list[str] = (),
        rune_cdr: float = 0.0,
        beam_width: int = 8,
        include_extended_pool: bool = True,
        fixed_support_boots: tuple[str, str] | None = None,
        defense_pool: tuple[str, ...] | None = None,
        assumptions: SimAssumptions = DEFAULT_ASSUMPTIONS,
        rune_stats: dict[str, float] | None = None,
        _cache: dict[tuple[str, frozenset[str]], Any] | None = None,
    ) -> list[list[str]]:
        if fixed_support_boots is not None:
            supports = [fixed_support_boots[0]]
            boots = [fixed_support_boots[1]]
        else:
            supports = self._candidate_supports(threat, list(bought_items))
            boots = self._candidate_boots(threat, list(bought_items))[:2]

        if defense_pool is not None:
            core_pool = list(defense_pool)
        else:
            core_pool = list(DEFENSE_CHECKPOINT_ITEMS)
            if include_extended_pool and "giap-ho-menh" not in core_pool:
                core_pool.append("giap-ho-menh")

        # Stage 1: Evaluate Slot 3 & Slot 4 defense pairs ONCE on representative (sup, boot) using aligned regimes
        rep_sup, rep_boot = supports[0], boots[0]
        rstats = rune_stats or {}
        pair_scores: list[tuple[float, str, str]] = []
        for d3, d4 in permutations(core_pool, 2):
            if (d3, d4)[: len(bought_items[2:4])] != tuple(bought_items[2:4]):
                continue
            if "giap-gaia" in (d3, d4) and "huan-chuong-troy" in (d3, d4):
                continue
            rem_valid = [
                x
                for x in core_pool
                if x not in (d3, d4)
                and not (
                    x in ("giap-gaia", "huan-chuong-troy")
                    and ("giap-gaia" in (d3, d4) or "huan-chuong-troy" in (d3, d4))
                )
            ]
            filler = [
                x
                for x in ("phu-chu-truong-sinh", "khien-that-truyen", "khien-thanh-quang", "giap-gaia")
                if x in rem_valid
            ][:2]
            if len(filler) < 2:
                filler = rem_valid[:2]
            ev4 = evaluate_build(
                [rep_sup, rep_boot, d3, d4, *filler],
                threat,
                knowledge,
                rune_stats=rstats,
                assumptions=assumptions,
                _cache=_cache,
            )
            rg = compute_regime_utilities(ev4, threat)
            s4_score = 0.40 * rg["midgame"] + 0.30 * rg["worst_case"] + 0.30 * (sum(rg.values()) / 4.0)
            pair_scores.append((s4_score, d3, d4))

        pair_scores.sort(key=lambda x: (-x[0], x[1], x[2]))
        top_pairs = [(d3, d4) for _, d3, d4 in pair_scores[: max(10, beam_width)]]

        # Stage 2: Expand top slot 3-4 pairs across candidate Support+Boots and Slots 5-6
        late_priority = {"giap-ho-menh": 3, "phu-chu-truong-sinh": 2, "ao-choang-than-ra": -1}
        complete_builds: list[list[str]] = []
        seen_full: set[tuple[str, ...]] = set()
        for sup in supports:
            for boot in boots:
                for d3, d4 in top_pairs:
                    pref = [sup, boot, d3, d4]
                    if bought_items and any(pref[i] != b for i, b in enumerate(bought_items[:4])):
                        continue
                    rem_pool = [d for d in core_pool if d not in pref]
                    for a, b in combinations(rem_pool, 2):
                        if len(bought_items) >= 5:
                            if bought_items[4] not in (a, b):
                                continue
                            d5, d6 = (a, b) if a == bought_items[4] else (b, a)
                        elif late_priority.get(a, 0) > late_priority.get(b, 0):
                            d5, d6 = b, a
                        else:
                            d5, d6 = a, b
                        cand = [*pref, d5, d6]
                        if bought_items and any(cand[i] != bt for i, bt in enumerate(bought_items[:6])):
                            continue
                        if validate_items(cand, knowledge, rune_cdr=rune_cdr):
                            continue
                        t_cand = tuple(cand)
                        if t_cand not in seen_full:
                            seen_full.add(t_cand)
                            complete_builds.append(cand)
        return complete_builds

    def optimize(
        self,
        threat: TeamThreatEncoding,
        knowledge: KnowledgeAdapter,
        *,
        bought_items: list[str] = (),
        beam_width: int = 8,
        assumptions: SimAssumptions = DEFAULT_ASSUMPTIONS,
    ) -> dict[str, Any]:
        runes, ench, spell, alt_spell = select_support_config(threat, knowledge)
        rune_stats = compute_rune_stats(runes, knowledge)
        rune_cdr = rune_stats.get("stat.cooldown-reduction", 0.0) + rune_stats.get("stat.cdr", 0.0)

        cache: dict[tuple[str, frozenset[str]], Any] = {}
        candidates = self.generate_candidates(
            threat,
            knowledge,
            bought_items=bought_items,
            rune_cdr=rune_cdr,
            beam_width=beam_width,
            assumptions=assumptions,
            rune_stats=rune_stats,
            _cache=cache,
        )
        if not candidates:
            for preset in SAVED_PRESETS.values():
                if not validate_items(preset["items"], knowledge, rune_cdr=rune_cdr):
                    candidates.append(list(preset["items"]))

        evals = [
            evaluate_build(c, threat, knowledge, rune_stats=rune_stats, assumptions=assumptions, _cache=cache)
            for c in candidates
        ]
        ranked = rank_candidates_minimax_regret(evals, threat)
        best = ranked[0]
        best_eval_trace = evaluate_build(
            list(best.items),
            threat,
            knowledge,
            rune_stats=rune_stats,
            record_trace=True,
            assumptions=assumptions,
        )
        best = RankedBuild(
            items=best.items,
            evaluation=best_eval_trace,
            regret=best.regret,
            scalar_utility=best.scalar_utility,
            pareto_optimal=best.pareto_optimal,
        )

        pref_notes = self._audit_preferences(best, threat, knowledge, rune_stats, assumptions)

        return {
            "best": best,
            "alternatives": ranked[1:4],
            "all_ranked": ranked,
            "runes": runes,
            "enchantments": ench,
            "spell": spell,
            "alt_spell": alt_spell,
            "preference_audit": pref_notes,
        }

    def _audit_preferences(
        self,
        best: RankedBuild,
        threat: TeamThreatEncoding,
        knowledge: KnowledgeAdapter,
        rune_stats: dict[str, float],
        assumptions: SimAssumptions = DEFAULT_ASSUMPTIONS,
    ) -> list[str]:
        notes: list[str] = []
        sup, boot = best.items[0], best.items[1]
        if "giap-gaia" in best.items or "huan-chuong-troy" in best.items:
            hypo = [sup, boot, "khien-that-truyen", "huan-chuong-troy", "giap-gaia", "phu-chu-truong-sinh"]
            if len(set(hypo)) == 6:
                hypo_ev = evaluate_build(hypo, threat, knowledge, rune_stats=rune_stats, assumptions=assumptions)
                delta = hypo_ev.objectives["burst_survival"] - best.evaluation.objectives["burst_survival"]
                if delta > 0.03:
                    notes.append(
                        f"Lưu ý ràng buộc cấm Gaia+Troy: bỏ qua ràng buộc này có thể tăng burst_survival thêm +{delta:.3f} trong mô phỏng, nhưng bị loại theo quy tắc nghiệp vụ."
                    )
        if "ao-choang-than-ra" not in best.items and threat.axis_sum["healing"] >= 0.70:
            notes.append(
                "Nếu địch hồi máu vượt tầm dự kiến, có thể dùng cấu hình lưu sẵn 'ra-slot-3' (Áo choàng thần Ra ở slot 3)."
            )
        return notes

    def exhaustive_reference(
        self,
        threat: TeamThreatEncoding,
        knowledge: KnowledgeAdapter,
        *,
        support_id: str = "dai-dia-mo-troi",
        boots_id: str = "giay-kien-cuong",
        defense_pool: tuple[str, ...] = DEFENSE_CHECKPOINT_ITEMS,
        assumptions: SimAssumptions = DEFAULT_ASSUMPTIONS,
    ) -> dict[str, Any]:
        """Exact exhaustive enumeration over all 4-item permutations of defense_pool."""
        runes, _, _, _ = select_support_config(threat, knowledge)
        rune_stats = compute_rune_stats(runes, knowledge)
        rune_cdr = rune_stats.get("stat.cooldown-reduction", 0.0) + rune_stats.get("stat.cdr", 0.0)
        evals: list[BuildEvaluation] = []
        cache: dict[tuple[str, frozenset[str]], Any] = {}
        for comb in combinations(defense_pool, 4):
            for perm in permutations(comb):
                cand = [support_id, boots_id, *perm]
                if not validate_items(cand, knowledge, rune_cdr=rune_cdr):
                    evals.append(
                        evaluate_build(
                            cand,
                            threat,
                            knowledge,
                            rune_stats=rune_stats,
                            assumptions=assumptions,
                            _cache=cache,
                        )
                    )
        per_build_regimes = {ev.items: compute_regime_utilities(ev, threat) for ev in evals}
        envelope = {
            r: max(per_build_regimes[ev.items][r] for ev in evals)
            for r in ("midgame", "burst", "sustained", "worst_case")
        }
        ranked = rank_candidates_minimax_regret(evals, threat, reference_envelope=envelope)
        return {
            "total_legal_checked": len(ranked),
            "envelope": envelope,
            "best": ranked[0],
            "top_3": ranked[:3],
            "all_ranked": ranked,
        }

    def compare_optimizer_vs_exhaustive(
        self,
        threat: TeamThreatEncoding,
        knowledge: KnowledgeAdapter,
        *,
        support_id: str,
        boots_id: str,
        defense_pool: tuple[str, ...] = DEFENSE_CHECKPOINT_ITEMS,
        beam_width: int = 8,
        assumptions: SimAssumptions = DEFAULT_ASSUMPTIONS,
    ) -> dict[str, Any]:
        """Aligned comparison: exact same domain, gold, constraints, scenarios, and regret envelope."""
        runes, _, _, _ = select_support_config(threat, knowledge)
        rune_stats = compute_rune_stats(runes, knowledge)
        rune_cdr = rune_stats.get("stat.cooldown-reduction", 0.0) + rune_stats.get("stat.cdr", 0.0)

        exh = self.exhaustive_reference(
            threat,
            knowledge,
            support_id=support_id,
            boots_id=boots_id,
            defense_pool=defense_pool,
            assumptions=assumptions,
        )
        oracle_best = exh["best"]
        envelope = exh["envelope"]

        cache: dict[tuple[str, frozenset[str]], Any] = {}
        approx_cands = self.generate_candidates(
            threat,
            knowledge,
            rune_cdr=rune_cdr,
            beam_width=beam_width,
            include_extended_pool=False,
            fixed_support_boots=(support_id, boots_id),
            defense_pool=defense_pool,
            assumptions=assumptions,
            rune_stats=rune_stats,
            _cache=cache,
        )
        approx_evals = [
            evaluate_build(
                c, threat, knowledge, rune_stats=rune_stats, assumptions=assumptions, _cache=cache
            )
            for c in approx_cands
        ]
        # Score approximate candidates against the EXACT SAME exhaustive regret envelope
        approx_ranked = rank_candidates_minimax_regret(
            approx_evals, threat, reference_envelope=envelope
        )
        approx_best = approx_ranked[0]
        return {
            "support_boots": [support_id, boots_id],
            "exhaustive_checked": exh["total_legal_checked"],
            "approx_checked": len(approx_ranked),
            "optimizer_items": list(approx_best.items),
            "exhaustive_items": list(oracle_best.items),
            "exact_match": list(approx_best.items) == list(oracle_best.items),
            "approx_regret": approx_best.regret,
            "oracle_regret": oracle_best.regret,
            "regret_gap": round(approx_best.regret - oracle_best.regret, 6),
            "utility_gap": round(oracle_best.scalar_utility - approx_best.scalar_utility, 6),
        }


def get_validated_preset(
    preset_id: str, knowledge: KnowledgeAdapter
) -> dict[str, Any]:
    if preset_id not in SAVED_PRESETS:
        raise ValueError(f"Cấu hình lưu sẵn không tồn tại: {preset_id}. Chọn trong {list(SAVED_PRESETS)}.")
    cfg = SAVED_PRESETS[preset_id]
    runes = build_rune_page(cfg["rune_profile"])
    ench = build_enchantment_page(cfg["enchantment_profile"])
    violations = validate_build(cfg["items"], runes, ench, cfg["spell"], knowledge)
    if violations:
        raise ValueError(f"Cấu hình lưu sẵn '{preset_id}' vi phạm ràng buộc: {violations}")
    return {
        "id": preset_id,
        "title": cfg["title"],
        "description": cfg["description"],
        "items": list(cfg["items"]),
        "runes": runes,
        "enchantments": ench,
        "spell": cfg["spell"],
    }
