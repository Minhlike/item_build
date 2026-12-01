from __future__ import annotations

import json
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from .cbr import CaseBasedReasoner
from .constraints import (
    EnchantmentConfig,
    RuneAllocation,
    compute_rune_stats,
    thane_rune_page_name,
    validate_build,
    validate_items,
)
from .counterfactual import CounterfactualAnalyzer
from .hybrid_optimizer import HybridThaneOptimizer
from .knowledge import KnowledgeAdapter
from .mechanism_graph import MechanismKnowledgeGraph
from .ml_pipeline import PilotMLRanker, extract_pair_features
from .optimizer import (
    RuleBasedBaseline,
    ThaneBuildOptimizer,
    get_validated_preset,
    select_support_config,
)
from .simulator import evaluate_build
from .symbolic import SymbolicReasoner
from .synergy import analyze_team_synergies
from .tactical_planner import TacticalPlanner
from .tactics import generate_tactics
from .threat import TeamThreatEncoding, encode_team_threat
from .verifier import SemanticVerifier


class AdviceRequest(BaseModel):
    enemies: list[str] | str
    patch: str | None = None
    allies: list[str] | str | None = None
    fed_enemies: list[str] | str | None = None
    bought_items: list[str] = Field(default_factory=list)
    current_gold: int | None = None
    game_phase: Literal["early", "mid", "late"] | None = None
    match_state: Literal["ahead", "even", "behind"] | None = None
    fast_draft: bool = False
    explain: bool = False
    ranker: Literal["optimizer", "rule_baseline", "lgbm", "catboost", "mlp", "hybrid"] = "optimizer"
    preset: str | None = None
    ablation_mode: Literal["A", "B", "C", "D", "E"] | None = None
    cbr_exclude_exact: bool = False
    enable_synergy: bool = True
    enable_v4_sim: bool = True
    enable_mobility_utility: bool = True
    enable_counterfactuals: bool = True
    enable_adaptive_search: bool = True
    max_candidates: int = 44
    pure_beam_width: int = 6
    joint_top_k: int = 3


class ItemRecommendation(BaseModel):
    slot: int
    id: str
    name: str
    dot: str
    price: int | None
    price_status: str


class AdviceResponse(BaseModel):
    patch_id: str
    as_of: str
    ranker_used: str
    enemies: list[dict[str, str]]
    missing_enemy_slots: int
    items: list[ItemRecommendation]
    enchantments: EnchantmentConfig
    runes: RuneAllocation
    spell: str
    spell_name: str
    alt_spell: str | None = None
    tactic_fast_draft: str
    tactic_full: str
    constraint_violations: list[str]
    latency_ms: float
    explanation: dict[str, Any] | None = None


class ThaneEngine:
    """In-memory cached Thane SP Hybrid Decision Engine."""

    def __init__(self, root: Path):
        self.root = root.resolve()
        self.knowledge = KnowledgeAdapter(self.root)
        self.optimizer = ThaneBuildOptimizer()
        self.baseline = RuleBasedBaseline()
        self.ml_ranker = PilotMLRanker(self.root)
        self.mgraph = MechanismKnowledgeGraph(self.knowledge)
        self.symbolic = SymbolicReasoner()
        self.cbr = CaseBasedReasoner(self.knowledge)
        self.hybrid_opt = HybridThaneOptimizer()
        self.counterfactuals = CounterfactualAnalyzer()
        self.planner = TacticalPlanner()
        self.verifier = SemanticVerifier(self.knowledge)

    def _parse_optional_heroes(self, raw: list[str] | str | None) -> list[str]:
        if not raw:
            return []
        if isinstance(raw, str) and not raw.strip():
            return []
        return self.knowledge.parse_hero_list(raw)

    def _format_items(self, item_ids: list[str]) -> list[ItemRecommendation]:
        out: list[ItemRecommendation] = []
        for idx, iid in enumerate(item_ids, 1):
            rec = self.knowledge.items[iid]
            price_val = int(rec.price.value) if rec.price.is_known and isinstance(rec.price.value, (int, float)) else None
            out.append(
                ItemRecommendation(
                    slot=idx,
                    id=iid,
                    name=rec.name,
                    dot=rec.dot,
                    price=price_val,
                    price_status=rec.price.evidence_layer,
                )
            )
        return out

    def _rank_with_ml(
        self,
        backend: str,
        threat: TeamThreatEncoding,
        bought_items: list[str],
    ) -> tuple[list[str], dict[str, Any]]:
        runes, ench, spell, alt_spell = select_support_config(threat, self.knowledge)
        rune_stats = compute_rune_stats(runes, self.knowledge)
        rune_cdr = rune_stats.get("stat.cooldown-reduction", 0.0) + rune_stats.get("stat.cdr", 0.0)
        candidates = self.optimizer.generate_candidates(
            threat,
            self.knowledge,
            bought_items=bought_items,
            rune_cdr=rune_cdr,
            beam_width=8,
        )
        if not candidates:
            raise ValueError("Dãy trang bị đã mua không có phương án hoàn thành hợp lệ cho Thane SP.")
        feats = [extract_pair_features(threat, c, self.knowledge) for c in candidates]
        if backend == "hybrid":
            avail = self.ml_ranker.available()
            if "lgbm" in avail:
                ml_scores = self.ml_ranker.score("lgbm", feats)
                # Re-score top 8 ML candidates with exact simulator
                top_idx = sorted(range(len(candidates)), key=lambda i: -ml_scores[i])[:8]
                opt_evals = [
                    evaluate_build(candidates[i], threat, self.knowledge, rune_stats=rune_stats)
                    for i in top_idx
                ]
                from .optimizer import rank_candidates_minimax_regret

                ranked = rank_candidates_minimax_regret(opt_evals, threat)
                best_ev = evaluate_build(
                    list(ranked[0].items), threat, self.knowledge, rune_stats=rune_stats, record_trace=True
                )
                return list(ranked[0].items), {
                    "runes": runes,
                    "enchantments": ench,
                    "spell": spell,
                    "alt_spell": alt_spell,
                    "eval": best_ev,
                    "alternatives": [list(r.items) for r in ranked[1:4]],
                    "preference_audit": [],
                }
        scores = self.ml_ranker.score(backend, feats)
        best_idx = max(range(len(candidates)), key=lambda i: scores[i])
        best_items = candidates[best_idx]
        best_ev = evaluate_build(best_items, threat, self.knowledge, rune_stats=rune_stats, record_trace=True)
        order = sorted(range(len(candidates)), key=lambda i: -scores[i])
        return best_items, {
            "runes": runes,
            "enchantments": ench,
            "spell": spell,
            "alt_spell": alt_spell,
            "eval": best_ev,
            "alternatives": [candidates[i] for i in order[1:4]],
            "preference_audit": [],
        }

    def advise(self, request: AdviceRequest) -> AdviceResponse:
        t0 = time.perf_counter()
        if request.patch and request.patch != self.knowledge.patch_id:
            raise ValueError(
                f"Phiên bản yêu cầu '{request.patch}' khác tri thức hiện có '{self.knowledge.patch_id}'."
            )
        excluded = set(request.bought_items) & set(self.knowledge.preference["excluded_items"])
        if excluded:
            names = ", ".join(self.knowledge.items[item].name for item in sorted(excluded))
            raise ValueError(f"Trang bị đã mua thuộc danh sách cấm của Thane SP: {names}.")

        enemy_ids = self.knowledge.parse_hero_list(request.enemies)
        ally_ids = self._parse_optional_heroes(request.allies)
        fed_ids = self._parse_optional_heroes(request.fed_enemies)

        use_v1_frozen = request.ablation_mode == "A"
        v2_summary = None
        v2_sym_report = None
        v4_synergy = None
        v4_counterfactuals: list[Any] = []
        v4_mobility_breakdown: dict[str, float] | None = None
        v4_search_metadata: dict[str, Any] | None = None
        v2_retrieved = []
        v2_axes = None
        v2_axis_trace = None
        v2_actions = []
        v2_structured_plan = None
        v2_explanation_text = None
        v2_verifier_report = None
        v2_all_ranked: list[Any] = []

        if request.preset or request.ranker == "rule_baseline" or request.ranker in {"lgbm", "catboost", "mlp", "hybrid"} or use_v1_frozen:
            threat = encode_team_threat(
                enemy_ids,
                self.knowledge,
                fed_enemies=fed_ids,
                allies=ally_ids,
                game_phase=request.game_phase,
                match_state=request.match_state,
            )

        if request.preset:
            preset_data = get_validated_preset(request.preset, self.knowledge)
            chosen_items = preset_data["items"]
            runes = preset_data["runes"]
            ench = preset_data["enchantments"]
            spell = preset_data["spell"]
            alt_spell = None
            rune_stats = compute_rune_stats(runes, self.knowledge)
            best_eval = evaluate_build(
                chosen_items, threat, self.knowledge, rune_stats=rune_stats, record_trace=request.explain
            )
            alternatives: list[list[str]] = []
            pref_audit = [f"Đang dùng cấu hình lưu sẵn '{request.preset}': {preset_data['title']}"]
            ranker_used = f"preset:{request.preset}"
            tactics = generate_tactics(threat, chosen_items, self.knowledge)
        elif request.ranker == "rule_baseline":
            runes, ench, spell, alt_spell = select_support_config(threat, self.knowledge)
            chosen_items = self.baseline.recommend(
                threat, self.knowledge, bought_items=request.bought_items
            )
            if validate_items(chosen_items, self.knowledge):
                chosen_items = list(self.optimizer.optimize(
                    threat, self.knowledge, bought_items=request.bought_items
                )["best"].items)
            rune_stats = compute_rune_stats(runes, self.knowledge)
            best_eval = evaluate_build(
                chosen_items, threat, self.knowledge, rune_stats=rune_stats, record_trace=request.explain
            )
            alternatives = []
            pref_audit = []
            ranker_used = "rule_baseline"
            tactics = generate_tactics(threat, chosen_items, self.knowledge)
        elif request.ranker in {"lgbm", "catboost", "mlp", "hybrid"}:
            chosen_items, ml_out = self._rank_with_ml(
                request.ranker, threat, request.bought_items
            )
            runes = ml_out["runes"]
            ench = ml_out["enchantments"]
            spell = ml_out["spell"]
            alt_spell = ml_out["alt_spell"]
            best_eval = ml_out["eval"]
            alternatives = ml_out["alternatives"]
            pref_audit = ml_out["preference_audit"]
            ranker_used = request.ranker
            tactics = generate_tactics(threat, chosen_items, self.knowledge)
        elif use_v1_frozen:
            opt_out = self.optimizer.optimize(
                threat, self.knowledge, bought_items=request.bought_items
            )
            best = opt_out["best"]
            chosen_items = list(best.items)
            best_eval = best.evaluation
            runes = opt_out["runes"]
            ench = opt_out["enchantments"]
            spell = opt_out["spell"]
            alt_spell = opt_out["alt_spell"]
            alternatives = [list(a.items) for a in opt_out["alternatives"]]
            pref_audit = opt_out["preference_audit"]
            ranker_used = "optimizer_m4_3"
            tactics = generate_tactics(threat, chosen_items, self.knowledge)
        else:
            mode = request.ablation_mode or "E"
            v2_summary = self.mgraph.summarize_team(
                enemy_ids,
                allies=ally_ids,
                fed_enemies=fed_ids,
                game_phase=request.game_phase,
                match_state=request.match_state,
            )
            threat = v2_summary.enhanced_threat
            v4_synergy = analyze_team_synergies(v2_summary, self.knowledge) if request.enable_synergy else None
            v2_sym_report = self.symbolic.infer(v2_summary, self.knowledge)
            exclude_sets = {frozenset(enemy_ids)} if request.cbr_exclude_exact else None
            if mode in {"C", "D", "E"}:
                v2_retrieved = self.cbr.retrieve(
                    v2_summary, top_k=5, exclude_enemy_sets=exclude_sets
                )
                cbr_cands = self.cbr.reuse_and_revise(
                    v2_retrieved,
                    v2_summary,
                    v2_sym_report,
                    self.knowledge,
                    bought_items=request.bought_items,
                )
            else:
                cbr_cands = []

            opt_out = self.hybrid_opt.optimize(
                v2_summary,
                v2_sym_report,
                cbr_cands,
                self.knowledge,
                bought_items=request.bought_items,
                enable_symbolic=(mode in {"B", "C", "D", "E"}),
                enable_cbr=(mode in {"C", "D", "E"}),
                enable_joint_opt=(mode in {"D", "E"}),
                enable_v4_sim=request.enable_v4_sim,
                enable_mobility_utility=request.enable_mobility_utility,
                enable_adaptive_search=request.enable_adaptive_search,
                synergy_report=v4_synergy,
                max_candidates=request.max_candidates,
                pure_beam_width=request.pure_beam_width,
                joint_top_k=request.joint_top_k,
            )
            best = opt_out["best"]
            chosen_items = list(best.items)
            best_eval = best.evaluation
            v2_axes = best.v2_axes
            v2_axis_trace = best.axis_trace
            v4_mobility_breakdown = opt_out.get("mobility_breakdown")
            v4_search_metadata = opt_out.get("search_metadata")
            v2_all_ranked = opt_out.get("all_ranked", [])
            runes = opt_out["runes"]
            ench = opt_out["enchantments"]
            spell = opt_out["spell"]
            alt_spell = opt_out["alt_spell"]
            alternatives = [list(a.items) for a in opt_out["alternatives"]]
            pref_audit = opt_out["preference_audit"]
            ranker_used = "hybrid_v2" if mode == "E" else f"hybrid_v2_ablation_{mode}"

            if mode == "E":
                if (request.explain or not request.fast_draft) and request.enable_counterfactuals:
                    v4_counterfactuals = self.counterfactuals.analyze(
                        chosen_items=chosen_items,
                        chosen_runes=runes,
                        chosen_spell=spell,
                        summary=v2_summary,
                        report=v2_sym_report,
                        synergy_report=v4_synergy,
                        knowledge=self.knowledge,
                    )
                raw_tactics = self.planner.plan(
                    v2_summary,
                    v2_sym_report,
                    chosen_items,
                    self.knowledge,
                    synergy_report=v4_synergy,
                    runes=runes,
                    spell=spell,
                    counterfactuals=v4_counterfactuals,
                    bought_items=request.bought_items,
                )
                tactics, v2_verifier_report = self.verifier.verify_and_repair(
                    chosen_items=chosen_items,
                    runes=runes,
                    ench=ench,
                    spell=spell,
                    tactical_bundle=raw_tactics,
                    summary=v2_summary,
                    report=v2_sym_report,
                    planner=self.planner,
                    synergy_report=v4_synergy,
                    counterfactuals=v4_counterfactuals,
                    bought_items=request.bought_items,
                )
                v2_actions = tactics.get("actions", [])
                v2_structured_plan = tactics.get("structured_plan")
                v2_explanation_text = tactics.get("explanation_text")
            else:
                tactics = generate_tactics(threat, chosen_items, self.knowledge)

        violations = validate_build(chosen_items, runes, ench, spell, self.knowledge)
        spell_name = self.knowledge.spells[spell]["name"]
        if alt_spell and alt_spell.partition(" (")[0] == spell:
            alt_spell = None

        explanation = None
        if request.explain or not request.fast_draft:
            top_threats = sorted(
                ((k, v) for k, v in threat.axis_sum.items() if k not in {"early_power", "mid_power", "late_power"}),
                key=lambda kv: -kv[1],
            )[:6]
            unc_notes = (
                list(tactics["uncertainty_notes"])
                if isinstance(tactics.get("uncertainty_notes"), list)
                else list(best_eval.uncertainty_notes)
            )
            explanation = {
                "simulator_model_kind": best_eval.model_kind,
                "top_threat_axes": dict(top_threats),
                "interactions": threat.interactions,
                "per_hero_profiles": [
                    {
                        "id": p.hero_id,
                        "name": p.name,
                        "physical": p.scores["physical"],
                        "magic": p.scores["magic"],
                        "true_dmg": p.scores["true_dmg"],
                        "hp_scaled": p.scores["hp_scaled"],
                        "healing": p.scores["healing"],
                        "shielding": p.scores["shielding"],
                        "hard_cc": p.scores["hard_cc"],
                        "stealth": p.scores["stealth"],
                        "uncertainty": p.data_uncertainty,
                    }
                    for p in threat.heroes
                ],
                "objectives": best_eval.objectives,
                "checkpoints": {
                    k: {
                        "items": [self.knowledge.items[i].name for i in cp.items],
                        "gold_cost": cp.gold_cost,
                        "gold_evidence": cp.gold_evidence,
                        "hp": cp.total_hp,
                        "armor": cp.total_armor,
                        "mr": cp.total_mr,
                        "cdr": cp.total_cdr,
                        "survival_ratio": cp.survival_ratio,
                        "worst_case_survival": cp.worst_case_survival_ratio,
                    }
                    for k, cp in best_eval.checkpoints.items()
                },
                "sensitivity_deltas": best_eval.sensitivity_deltas,
                "alternatives": [
                    [self.knowledge.items[i].name for i in alt] for alt in alternatives
                ],
                "preference_audit": pref_audit,
                "tactics_active_rules": tactics["active_rules"],
                "matched_team_threats": tactics["matched_team_threats"],
                "uncertainty_notes": unc_notes,
                "current_gold": request.current_gold,
                "scenario_trace": best_eval.scenario_trace if request.explain else {},
            }
            if v2_axes is not None:
                explanation["v2_axes"] = v2_axes
                explanation["v2_axis_trace"] = v2_axis_trace
            if v2_summary is not None and v2_all_ranked:
                best_with_ra = next((rb for rb in v2_all_ranked if "ao-choang-than-ra" in rb.items), None)
                best_no_ra = next((rb for rb in v2_all_ranked if "ao-choang-than-ra" not in rb.items), None)

                def _cand_snap(rb: Any) -> dict[str, Any] | None:
                    if rb is None:
                        return None
                    return {
                        "items": list(rb.items),
                        "pareto_optimal": rb.pareto_optimal,
                        "regret": rb.regret,
                        "scalar_utility": rb.scalar_utility,
                        "v2_axes": rb.v2_axes,
                        "slot_3_gold": rb.evaluation.checkpoints["slot_3"].gold_cost,
                        "slot_4_gold": rb.evaluation.checkpoints["slot_4"].gold_cost,
                        "slot_6_gold": rb.evaluation.checkpoints["slot_6"].gold_cost,
                    }

                explanation["decision_trace"] = {
                    "sources": sorted(
                        {
                            src
                            for prof in v2_summary.heroes
                            for src in prof.node_sources
                        }
                    ),
                    "skills_and_effects": list(v2_summary.decision_evidence),
                    "threat_features": {
                        "physical_pressure": v2_summary.physical_pressure,
                        "magic_pressure": v2_summary.magic_pressure,
                        "magic_damage_share": v2_summary.magic_damage_share,
                        "fixed_true_pressure": v2_summary.fixed_true_pressure,
                        "hp_true_pressure": v2_summary.hp_true_pressure,
                        "real_heal_pressure": v2_summary.real_heal_pressure,
                        "ra_reachable_heal": v2_summary.ra_reachable_heal,
                        "ra_applicability": v2_summary.ra_applicability,
                        "ra_prevented_hp_scenario": v2_sym_report.prevented_heal_hp if v2_sym_report else 0.0,
                        "ra_heal_events": [
                            {
                                "hero_id": event.node.hero_id,
                                "skill_id": event.node.skill_id,
                                "recipient_id": event.recipient_id,
                                "evidence_layer": event.node.evidence_layer,
                                "used_candidate_amount": event.used_candidate_amount,
                                "effective_heal_hp": round(event.effective_heal_hp, 1),
                                "contact_share": event.contact_share,
                                "prevented_hp": round(event.prevented_hp, 1),
                            }
                            for event in (v2_sym_report.preventable_heals if v2_sym_report else ())
                        ],
                        "heavy_healer_ids": list(v2_summary.heavy_healer_ids),
                        "shield_pressure": v2_summary.shield_pressure,
                        "shield_hero_ids": list(v2_summary.shield_hero_ids),
                        "cleansable_cc_pressure": v2_summary.cleansable_cc_pressure,
                    },
                    "candidate_scores": [_cand_snap(rb) for rb in v2_all_ranked[:5]],
                    "ra_vs_no_ra_comparison": {
                        "with_ra": _cand_snap(best_with_ra),
                        "without_ra": _cand_snap(best_no_ra),
                    },
                    "search_metadata": v4_search_metadata,
                    "final_decision": {
                        "items": chosen_items,
                        "spell": spell,
                        "enchantments": ench.model_dump(),
                        "runes": runes.model_dump(),
                        "ranker_used": ranker_used,
                        "symbolic_need_anti_heal": v2_sym_report.need_anti_heal if v2_sym_report else None,
                        "symbolic_need_anti_heal_early": v2_sym_report.need_anti_heal_early if v2_sym_report else None,
                        "symbolic_require_mr_by_slot4": v2_sym_report.require_mr_by_slot4 if v2_sym_report else None,
                    },
                }
            if v2_sym_report is not None:
                explanation["symbolic_inferences"] = [
                    {
                        "rule_id": inf.rule_id,
                        "group": inf.group,
                        "trigger_heroes": list(inf.trigger_heroes),
                        "threat": inf.threat_label,
                        "countermeasure": inf.countermeasure,
                        "validity_conditions": inf.validity_conditions,
                        "exceptions": list(inf.exceptions),
                        "evidence_layer": inf.evidence_layer,
                    }
                    for inf in v2_sym_report.inferences
                ]
            if v2_retrieved:
                explanation["cbr_neighbors"] = [
                    {
                        "case_ref": rc.case_ref,
                        "similarity": rc.similarity,
                        "source": rc.source,
                        "items": list(rc.items),
                    }
                    for rc in v2_retrieved[:3]
                ]
            if v2_actions:
                explanation["tactical_actions"] = v2_actions
            if v2_structured_plan is not None:
                explanation["structured_tactical_plan"] = v2_structured_plan
            if v2_explanation_text:
                explanation["explanation_text"] = v2_explanation_text
            if v4_synergy is not None:
                explanation["engine_version"] = "v4"
                explanation["synergy_report"] = v4_synergy.to_dict()
            elif v2_axes is not None:
                explanation["engine_version"] = "v4_partial"
            if getattr(best_eval, "uncertainty_intervals", None):
                explanation["uncertainty_intervals"] = best_eval.uncertainty_intervals
            if v4_mobility_breakdown is not None:
                explanation["mobility_breakdown"] = v4_mobility_breakdown
            if v4_counterfactuals:
                explanation["counterfactuals"] = [cf.to_dict() for cf in v4_counterfactuals]
            if v2_verifier_report is not None:
                explanation["verifier"] = {
                    "passed": v2_verifier_report.passed,
                    "repaired": v2_verifier_report.repaired,
                    "repair_attempts": v2_verifier_report.repair_attempts,
                    "issues": [
                        {"code": i.code, "severity": i.severity, "message": i.message}
                        for i in v2_verifier_report.issues
                    ],
                }

        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        return AdviceResponse(
            patch_id=self.knowledge.patch_id,
            as_of=self.knowledge.as_of,
            ranker_used=ranker_used,
            enemies=[{"id": p.hero_id, "name": p.name} for p in threat.heroes],
            missing_enemy_slots=threat.missing_enemy_slots,
            items=self._format_items(chosen_items),
            enchantments=ench,
            runes=runes,
            spell=spell,
            spell_name=spell_name,
            alt_spell=alt_spell,
            tactic_fast_draft=tactics["fast_draft"],
            tactic_full=tactics["full"],
            constraint_violations=violations,
            latency_ms=latency_ms,
            explanation=explanation,
        )

    def format_text(self, resp: AdviceResponse, *, fast_draft: bool = False, explain: bool = False) -> str:
        enemies_str = ", ".join(e["name"] for e in resp.enemies)
        if resp.missing_enemy_slots > 0:
            enemies_str += f" (thiếu {resp.missing_enemy_slots} tướng)"
        build_str = " → ".join(f"{it.name} {it.dot}" for it in resp.items)

        ench_main = self.knowledge.enchantments[resp.enchantments.main_branch].name
        ench_s1 = self.knowledge.enchantments[resp.enchantments.sub_branch_1].name
        ench_s2 = self.knowledge.enchantments[resp.enchantments.sub_branch_2].name

        def _fmt_rune_dict(d: dict[str, int]) -> str:
            return ", ".join(f"{cnt}x {self.knowledge.runes[rid].name}" for rid, cnt in d.items())

        lines = [
            f"[Thane SP | {resp.patch_id} | Ranker: {resp.ranker_used} | {resp.latency_ms} ms]",
            f"Đội địch: {enemies_str}",
            f"Trang bị: {build_str}",
            f"Phù hiệu: {ench_main} ({resp.enchantments.main_tier1} / {resp.enchantments.main_tier2} / {resp.enchantments.main_tier3}) + {ench_s1} ({resp.enchantments.sub_node_1}) + {ench_s2} ({resp.enchantments.sub_node_2})",
            f"Ngọc {thane_rune_page_name(resp.runes, self.knowledge)}: Đỏ [{_fmt_rune_dict(resp.runes.red)}] | Tím [{_fmt_rune_dict(resp.runes.purple)}] | Xanh [{_fmt_rune_dict(resp.runes.green)}]",
            f"Phép bổ trợ: {resp.spell_name}" + (f" (Thay thế: {resp.alt_spell})" if resp.alt_spell else ""),
        ]
        if fast_draft:
            lines.append(f"Chiến thuật ({len(resp.tactic_fast_draft.split())} từ): {resp.tactic_fast_draft}")
        else:
            lines.append(f"Chiến thuật ({len(resp.tactic_full.split())} từ): {resp.tactic_full}")

        if explain and resp.explanation:
            exp = resp.explanation
            lines.append("\n--- Phân tích Cơ chế & Mốc vàng ---")
            if exp.get("explanation_text"):
                lines.append(f"  Lý giải: {exp['explanation_text']}")
            for k in ("slot_3", "slot_4", "slot_6"):
                cp = exp["checkpoints"][k]
                lines.append(
                    f"  {k}: {cp['gold_cost']}g ({cp['gold_evidence']}) | HP={cp['hp']} Giáp={cp['armor']} GP={cp['mr']} CDR={cp['cdr']:.0%} | Surv={cp['survival_ratio']:.3f} (Worst={cp['worst_case_survival']:.3f})"
                )
            lines.append(f"  Objectives: {exp['objectives']}")
            if exp["matched_team_threats"]:
                lines.append(
                    "  Phối hợp địch: "
                    + "; ".join(f"{t['id']}: {t['response']}" for t in exp["matched_team_threats"])
                )
            if exp["preference_audit"]:
                lines.append("  Kiểm tra ràng buộc/sở thích: " + " | ".join(exp["preference_audit"]))
        return "\n".join(lines)

    def log_match_feedback(
        self,
        *,
        enemies: list[str],
        items: list[str],
        outcome: Literal["win", "loss"],
        fed_enemy: str | None = None,
        match_state_mid: Literal["ahead", "even", "behind"] = "even",
        duration_min: float = 15.0,
        slot3_4_tankiness_rating: int = 3,
        peel_rating: int = 3,
        notes: str = "",
    ) -> Path:
        """Phase 6 personalization hook: log structured match observations separately from raw win/loss."""
        log_path = self.root / ".local" / "match_history.jsonl"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        entry = {
            "timestamp_utc": datetime.now(UTC).isoformat(),
            "patch_id": self.knowledge.patch_id,
            "enemies": self.knowledge.parse_hero_list(enemies),
            "items": items,
            "outcome": outcome,
            "fed_enemy": fed_enemy,
            "match_state_mid": match_state_mid,
            "duration_min": duration_min,
            "slot3_4_tankiness_rating": slot3_4_tankiness_rating,
            "peel_rating": peel_rating,
            "notes": notes,
        }
        with log_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
        return log_path
