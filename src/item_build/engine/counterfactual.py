from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from .constraints import RuneAllocation, compute_rune_stats, validate_items
from .hybrid_optimizer import V2_AXIS_NAMES, _regime_scores, compute_v2_axes
from .knowledge import CDR_CAP, KnowledgeAdapter
from .mechanism_graph import TeamMechanismSummary
from .simulator import (
    DEFAULT_ASSUMPTIONS,
    SimAssumptions,
    _generate_scenario_events,
    _sum_item_stats,
    build_combat_state,
    evaluate_budget_bridge_survival,
    evaluate_build,
    simulate_timeline,
)
from .symbolic import SymbolicReport
from .synergy import TeamSynergyReport


@dataclass(frozen=True)
class CounterfactualComparison:
    """Controlled comparison between the chosen decision and a counterfactual under identical assumptions."""

    decision_id: str
    label: str
    applicable: bool
    chosen_option: str
    alternative_option: str
    chosen_items: tuple[str, ...]
    alternative_items: tuple[str, ...]
    gold_delta_slot4: int
    survival_delta_slot4: float
    survival_delta_slot6: float
    mobility_delta: float
    utility_delta: float
    axis_deltas: dict[str, float]
    uncertainty_flip: bool
    close_call: bool
    rationale: str
    scenario_deltas: dict[str, float] = field(default_factory=dict)
    detail_deltas: dict[str, float] = field(default_factory=dict)
    evidence_breakdown: dict[str, list[str]] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _legal_swap(
    base_items: list[str],
    idx: int,
    new_item: str,
    knowledge: KnowledgeAdapter,
) -> list[str] | None:
    if new_item in base_items:
        return None
    cand = list(base_items)
    cand[idx] = new_item
    if validate_items(cand, knowledge, rune_cdr=0.0):
        return None
    return cand


def _item_cdr(items: list[str], knowledge: KnowledgeAdapter) -> float:
    return sum(
        float(knowledge.items[iid].cdr.value)
        for iid in items
        if knowledge.items[iid].cdr.is_known and isinstance(knowledge.items[iid].cdr.value, (int, float))
    )


def _cap_safe_rune_stats(
    items: list[str],
    runes: RuneAllocation,
    knowledge: KnowledgeAdapter,
) -> tuple[dict[str, float], float]:
    rstats = compute_rune_stats(runes, knowledge)
    rcdr = rstats.get("stat.cooldown-reduction", 0.0) + rstats.get("stat.cdr", 0.0)
    icdr = _item_cdr(items, knowledge)
    if icdr + rcdr > CDR_CAP + 1e-6:
        safe = RuneAllocation(red=runes.red, purple=runes.purple, green={"xanh-iii-giap-giap-phep": 10})
        rstats = compute_rune_stats(safe, knowledge)
        rcdr = rstats.get("stat.cooldown-reduction", 0.0) + rstats.get("stat.cdr", 0.0)
    return rstats, rcdr


def _collect_live_vn_facts(items: list[str], knowledge: KnowledgeAdapter) -> list[str]:
    facts = ["Chỉ số gốc Thane thuần (3835 HP / 166 Giáp / 80 GP, k=600) & giá KTQ 2040g / KHT 2180g (đo client VN)."]
    live_prices = [
        f"{knowledge.items[iid].name}: {int(knowledge.items[iid].price.value)}g"
        for iid in items
        if iid in knowledge.items
        and knowledge.items[iid].price.evidence_layer == "LIVE_VN"
        and isinstance(knowledge.items[iid].price.value, (int, float))
    ]
    if live_prices:
        facts.append("Giá LIVE_VN: " + ", ".join(live_prices[:4]) + ".")
    return facts


def _eval_pair(
    items_a: list[str],
    runes_a: RuneAllocation,
    spell_a: str,
    items_b: list[str],
    runes_b: RuneAllocation,
    spell_b: str,
    summary: TeamMechanismSummary,
    report: SymbolicReport,
    synergy_report: TeamSynergyReport | None,
    knowledge: KnowledgeAdapter,
    assumptions: SimAssumptions,
    caches: dict[tuple[tuple[str, float], ...], dict[Any, Any]],
) -> tuple[dict[str, float], dict[str, float], float, float, float, int, bool, dict[str, float], dict[str, float]]:
    """Evaluate option A vs B under identical threat/assumptions + test unverified-hypothesis flip."""
    threat = summary.enhanced_threat

    def _run_one(itms: list[str], rns: RuneAllocation, sp: str):
        rstats, rcdr = _cap_safe_rune_stats(itms, rns, knowledge)
        ck = tuple(sorted(rstats.items()))
        cache = caches.setdefault(ck, {})
        ev = evaluate_build(
            itms,
            threat,
            knowledge,
            rune_stats=rstats,
            assumptions=assumptions,
            _cache=cache,
            ra_applicability=summary.ra_applicability,
            synergy_report=synergy_report,
            spell=sp,
        )
        bridge = evaluate_budget_bridge_survival(
            itms,
            threat,
            knowledge,
            rune_stats=rstats,
            assumptions=assumptions,
            _cache=cache,
        )
        axes, _ = compute_v2_axes(
            ev,
            bridge,
            summary,
            report,
            knowledge,
            rune_cdr=rcdr,
            rune_stats=rstats,
            synergy_report=synergy_report,
            enable_mobility_utility=True,
            spell=sp,
        )
        reg = _regime_scores(axes, synergy_report, enable_mobility_utility=True)
        mean_u = sum(reg.values()) / max(len(reg), 1)
        return ev, axes, mean_u, rstats

    ev_a, ax_a, u_a, rs_a = _run_one(items_a, runes_a, spell_a)
    ev_b, ax_b, u_b, rs_b = _run_one(items_b, runes_b, spell_b)

    axis_deltas = {k: round(ax_a[k] - ax_b[k], 4) for k in V2_AXIS_NAMES}
    scen_keys = sorted(set(ev_a.scenario_scores.keys()) & set(ev_b.scenario_scores.keys()))
    scenario_deltas = {k: round(ev_a.scenario_scores[k] - ev_b.scenario_scores[k], 4) for k in scen_keys}
    s4_delta = round(ev_a.checkpoints["slot_4"].survival_ratio - ev_b.checkpoints["slot_4"].survival_ratio, 4)
    s6_delta = round(ev_a.checkpoints["slot_6"].survival_ratio - ev_b.checkpoints["slot_6"].survival_ratio, 4)
    g4_delta = int((ev_a.checkpoints["slot_4"].gold_cost or 0) - (ev_b.checkpoints["slot_4"].gold_cost or 0))
    util_delta = round(u_a - u_b, 4)

    # Perturb unverified assumptions (Thane passive off + % pen before flat pen) to detect flip sensitivity
    alt_assump = SimAssumptions(
        troy_shield_mode=assumptions.troy_shield_mode,
        thane_passive_ready_at_start=False,
        pen_order="pct_then_flat",
        enable_v4_scenarios=assumptions.enable_v4_scenarios,
    )

    def _pert_s4(itms: list[str], rstats: dict[str, float], sp: str) -> float:
        st_s, _, _, _ = _sum_item_stats(itms[:4], knowledge, hero_level=12, rune_stats=rstats, assumptions=alt_assump)
        ratios = []
        for sc in ("clean_burst", "sustained_dps", "assassin_peel"):
            st = build_combat_state(itms[:4], st_s, hero_level=12, assumptions=alt_assump)
            evs, dur = _generate_scenario_events(
                sc,
                threat,
                set(itms[:4]),
                hero_level=12,
                regime="nominal",
                move_speed=st_s["move_speed"],
                spell=sp,
                assumptions=alt_assump,
            )
            res = simulate_timeline(st, evs, duration_s=dur, record_trace=False)
            ratios.append(max(0.0, res.hp / res.max_hp) if res.deaths == 0 else max(0.0, 0.05 * (res.hp / res.max_hp)))
        return sum(ratios) / len(ratios)

    flip = False
    if abs(s4_delta) > 0.004:
        p_delta = _pert_s4(items_a, rs_a, spell_a) - _pert_s4(items_b, rs_b, spell_b)
        if (s4_delta > 0 and p_delta < -0.002) or (s4_delta < 0 and p_delta > 0.002):
            flip = True

    return axis_deltas, scenario_deltas, util_delta, s4_delta, s6_delta, g4_delta, flip, rs_a, rs_b


class CounterfactualAnalyzer:
    """Evaluates concrete counterfactual decisions on identical assumptions and scenarios."""

    def analyze(
        self,
        *,
        chosen_items: list[str],
        chosen_runes: RuneAllocation,
        chosen_spell: str,
        summary: TeamMechanismSummary,
        report: SymbolicReport,
        synergy_report: TeamSynergyReport | None,
        knowledge: KnowledgeAdapter,
        assumptions: SimAssumptions = DEFAULT_ASSUMPTIONS,
    ) -> list[CounterfactualComparison]:
        out: list[CounterfactualComparison] = []
        caches: dict[tuple[tuple[str, float], ...], dict[Any, Any]] = {}
        item_set = set(chosen_items)
        live_facts = _collect_live_vn_facts(chosen_items, knowledge)

        def _make_cmp(
            decision_id: str,
            label: str,
            opt_a_name: str,
            opt_b_name: str,
            itms_a: list[str],
            rns_a: RuneAllocation,
            sp_a: str,
            itms_b: list[str],
            rns_b: RuneAllocation,
            sp_b: str,
            rationale_fn,
            *,
            extra_detail_fn=None,
            extra_heuristic_notes: list[str] | None = None,
        ) -> CounterfactualComparison:
            ax_d, sc_d, u_d, s4_d, s6_d, g4_d, flip, rs_a, rs_b = _eval_pair(
                itms_a, rns_a, sp_a, itms_b, rns_b, sp_b, summary, report, synergy_report, knowledge, assumptions, caches
            )
            close_call = abs(u_d) < 0.015
            details = extra_detail_fn(ax_d, sc_d, rs_a, rs_b) if extra_detail_fn else {}
            sim_metrics = [
                f"s4_survival_delta={s4_d:+.4f}",
                f"s6_survival_delta={s6_d:+.4f}",
                *(f"{k}={v:+.4f}" for k, v in sc_d.items() if abs(v) > 1e-4),
            ]
            heur_notes = [
                f"utility_delta={u_d:+.4f} (trọng số regime đa mục tiêu)",
                f"mobility_delta={ax_d['mobility_utility']:+.4f}",
                *(extra_heuristic_notes or []),
            ]
            return CounterfactualComparison(
                decision_id=decision_id,
                label=label,
                applicable=True,
                chosen_option=opt_a_name,
                alternative_option=opt_b_name,
                chosen_items=tuple(itms_a),
                alternative_items=tuple(itms_b),
                gold_delta_slot4=g4_d,
                survival_delta_slot4=s4_d,
                survival_delta_slot6=s6_d,
                mobility_delta=ax_d["mobility_utility"],
                utility_delta=u_d,
                axis_deltas=ax_d,
                uncertainty_flip=flip,
                close_call=close_call,
                rationale=rationale_fn(ax_d, sc_d, u_d, s4_d, g4_d, flip, close_call),
                scenario_deltas=sc_d,
                detail_deltas=details,
                evidence_breakdown={
                    "simulated_metrics": sim_metrics,
                    "heuristic_components": heur_notes,
                    "live_vn_facts": live_facts,
                },
            )

        # 1. Ra vs No-Ra
        if "ao-choang-than-ra" in item_set:
            ra_idx = chosen_items.index("ao-choang-than-ra")
            alt_ra = None
            for repl in ("khien-thanh-quang", "khien-huyen-thoai", "giap-ho-menh", "ao-choang-bang-gia"):
                alt_ra = _legal_swap(chosen_items, ra_idx, repl, knowledge)
                if alt_ra is not None:
                    break
            if alt_ra is not None:
                out.append(
                    _make_cmp(
                        "ra_vs_no_ra",
                        "Áo choàng thần Ra vs Bỏ Ra",
                        "Giữ Áo choàng thần Ra",
                        f"Thay bằng {knowledge.items[alt_ra[ra_idx]].name}",
                        chosen_items,
                        chosen_runes,
                        chosen_spell,
                        alt_ra,
                        chosen_runes,
                        chosen_spell,
                        lambda ax, sc, u, s4, g4, fl, cc: (
                            f"[Mô phỏng] Mốc 4={s4:+.3f}, sustained={sc.get('sustained_dps', 0.0):+.3f} (chênh vàng {g4:+d}g); "
                            f"[Heuristic] chống hồi máu={ax['mechanism_counter_effectiveness']:+.3f}, utility={u:+.3f}"
                            + (" [kèo sít sao]" if cc else "")
                            + (" [nhạy giả thuyết chưa xác minh]." if fl else ".")
                        ),
                        extra_heuristic_notes=["Tỷ lệ chạm Hỏa diệm phụ thuộc độ áp sát thực chiến và chưa đo trực tiếp LIVE_VN."],
                    )
                )
        else:
            alt_with_ra = _legal_swap(chosen_items, 2, "ao-choang-than-ra", knowledge)
            if alt_with_ra is not None:
                out.append(
                    _make_cmp(
                        "ra_vs_no_ra",
                        "Không lên Ra vs Ép Ra slot 3",
                        f"Giữ {knowledge.items[chosen_items[2]].name}",
                        "Đổi sang Áo choàng thần Ra",
                        chosen_items,
                        chosen_runes,
                        chosen_spell,
                        alt_with_ra,
                        chosen_runes,
                        chosen_spell,
                        lambda ax, sc, u, s4, g4, fl, cc: (
                            f"[Mô phỏng] Bỏ Ra giúp sống sót mốc 4={s4:+.3f}, burst={sc.get('burst_clean', 0.0):+.3f}; "
                            f"[Heuristic] utility={u:+.3f}; không ép Ra nếu thiếu nguồn hồi máu chạm tới."
                        ),
                    )
                )

        # 2. Ra slot 3 vs slot 5
        if "ao-choang-than-ra" in item_set:
            ra_idx = chosen_items.index("ao-choang-than-ra")
            swap_target = 4 if ra_idx != 4 else 2
            alt_pos = list(chosen_items)
            alt_pos[ra_idx], alt_pos[swap_target] = alt_pos[swap_target], alt_pos[ra_idx]
            if not validate_items(alt_pos, knowledge, rune_cdr=0.0):
                out.append(
                    _make_cmp(
                        "ra_slot3_vs_slot5",
                        "Áo choàng thần Ra slot 3 vs slot 5",
                        f"Ra ở slot {ra_idx + 1}",
                        f"Đẩy Ra sang slot {swap_target + 1}",
                        chosen_items,
                        chosen_runes,
                        chosen_spell,
                        alt_pos,
                        chosen_runes,
                        chosen_spell,
                        lambda ax, sc, u, s4, g4, fl, cc: (
                            f"[Mô phỏng] Ra slot {ra_idx + 1}: mốc 4={s4:+.3f} (vàng {g4:+d}g); "
                            f"[Heuristic] giữa trận={ax['midgame_same_budget_survival']:+.3f}, utility={u:+.3f}."
                        ),
                    )
                )

        # 3. Gaia vs Troy
        if "giap-gaia" in item_set:
            g_idx = chosen_items.index("giap-gaia")
            alt_troy = _legal_swap(chosen_items, g_idx, "huan-chuong-troy", knowledge)
            if alt_troy is not None:
                out.append(
                    _make_cmp(
                        "gaia_vs_troy",
                        "Giáp Gaia vs Huân chương Troy",
                        "Giáp Gaia",
                        "Huân chương Troy",
                        chosen_items,
                        chosen_runes,
                        chosen_spell,
                        alt_troy,
                        chosen_runes,
                        chosen_spell,
                        lambda ax, sc, u, s4, g4, fl, cc: (
                            f"[Mô phỏng] Gaia vs Troy: mốc 4={s4:+.3f}, poke_engage={sc.get('approach_poke', 0.0):+.3f} (chênh {g4:+d}g); "
                            f"[Heuristic] cơ động={ax['mobility_utility']:+.3f}, utility={u:+.3f}"
                            + (" [kèo sít sao]" if cc else ".")
                        ),
                        extra_heuristic_notes=["Nhịp hồi ngoài giao tranh Troy ~9s dùng mức ước lượng surrogate."],
                    )
                )
        elif "huan-chuong-troy" in item_set:
            t_idx = chosen_items.index("huan-chuong-troy")
            alt_gaia = _legal_swap(chosen_items, t_idx, "giap-gaia", knowledge)
            if alt_gaia is not None:
                out.append(
                    _make_cmp(
                        "gaia_vs_troy",
                        "Huân chương Troy vs Giáp Gaia",
                        "Huân chương Troy",
                        "Giáp Gaia",
                        chosen_items,
                        chosen_runes,
                        chosen_spell,
                        alt_gaia,
                        chosen_runes,
                        chosen_spell,
                        lambda ax, sc, u, s4, g4, fl, cc: (
                            f"[Mô phỏng] Troy vs Gaia: mốc 4={s4:+.3f}, clean_burst={sc.get('burst_clean', 0.0):+.3f} (chênh {g4:+d}g); "
                            f"[Heuristic] cơ động={ax['mobility_utility']:+.3f}, utility={u:+.3f}"
                            + (" [đảo kèo khi khiên OOC bị rỉa vỡ sớm]." if fl else ".")
                        ),
                        extra_heuristic_notes=["Khiên OOC Troy chưa xác minh LIVE_VN thời gian hồi chính xác."],
                    )
                )

        # 4. KHT vs KTT
        if "khien-huyen-thoai" in item_set:
            k_idx = chosen_items.index("khien-huyen-thoai")
            alt_ktt = _legal_swap(chosen_items, k_idx, "khien-that-truyen", knowledge)
            if alt_ktt is not None:
                out.append(
                    _make_cmp(
                        "kht_vs_ktt",
                        "Khiên huyền thoại vs Khiên thất truyền",
                        "Khiên huyền thoại",
                        "Khiên thất truyền",
                        chosen_items,
                        chosen_runes,
                        chosen_spell,
                        alt_ktt,
                        chosen_runes,
                        chosen_spell,
                        lambda ax, sc, u, s4, g4, fl, cc: (
                            f"[Mô phỏng] KHT: mốc 4={s4:+.3f}, sustained={sc.get('sustained_dps', 0.0):+.3f}; "
                            f"[Heuristic] cuối trận={ax['lategame_survival']:+.3f}, utility={u:+.3f} (360 giáp + 20% CDR, ít bị phạt trước ST %HP)."
                        ),
                    )
                )
        elif "khien-that-truyen" in item_set:
            k_idx = chosen_items.index("khien-that-truyen")
            alt_kht = _legal_swap(chosen_items, k_idx, "khien-huyen-thoai", knowledge)
            if alt_kht is not None:
                out.append(
                    _make_cmp(
                        "kht_vs_ktt",
                        "Khiên thất truyền vs Khiên huyền thoại",
                        "Khiên thất truyền",
                        "Khiên huyền thoại",
                        chosen_items,
                        chosen_runes,
                        chosen_spell,
                        alt_kht,
                        chosen_runes,
                        chosen_spell,
                        lambda ax, sc, u, s4, g4, fl, cc: (
                            f"[Mô phỏng] KTT: mốc 4={s4:+.3f}, burst={sc.get('burst_clean', 0.0):+.3f}; "
                            f"[Heuristic] cuối trận={ax['lategame_survival']:+.3f}, utility={u:+.3f} (1200 Máu đệm chống phép/hỗn hợp)."
                        ),
                    )
                )

        # 5. 10% MS (Nhóm A) vs 4% MS (Nhóm B) runes on identical items & spell (simultaneous mobility, HP, sustain, peel)
        cur_ms = compute_rune_stats(chosen_runes, knowledge)
        cur_ms_val = cur_ms.get("stat.move-speed", 0.0) + cur_ms.get("stat.move", 0.0)
        alt_purple_a = {"tim-iii-toc-danh-toc-chay": 10}
        alt_purple_b = {"tim-iii-mau-hoi-mau-toc-chay": 10}
        is_10ms = abs(cur_ms_val - 0.10) <= 1e-4
        alt_runes = RuneAllocation(
            red=chosen_runes.red,
            purple=alt_purple_b if is_10ms else alt_purple_a,
            green=chosen_runes.green,
        )

        def _rune_detail(ax_d, sc_d, rs_a, rs_b) -> dict[str, float]:
            ms_a = rs_a.get("stat.move-speed", 0.0) + rs_a.get("stat.move", 0.0)
            ms_b = rs_b.get("stat.move-speed", 0.0) + rs_b.get("stat.move", 0.0)
            return {
                "move_speed_pct_delta": round(ms_a - ms_b, 4),
                "hp_delta": round(rs_a.get("stat.hp", 0.0) - rs_b.get("stat.hp", 0.0), 1),
                "regen_hp5_delta": round(rs_a.get("stat.regen", 0.0) - rs_b.get("stat.regen", 0.0), 1),
                "mobility_delta": ax_d["mobility_utility"],
                "sustain_delta": ax_d["combat_sustain"],
                "peel_delta": ax_d["carry_peel"],
                "early_roam_sim_delta": sc_d.get("early_roam", 0.0),
                "poke_approach_sim_delta": sc_d.get("approach_poke", 0.0),
            }

        out.append(
            _make_cmp(
                "ms10_vs_ms4_runes",
                "Ngọc tím 10% tốc chạy (Nhóm A) vs 4% tốc chạy + 450 máu (Nhóm B)",
                "10% tốc chạy (Nhóm A)" if is_10ms else "4% tốc chạy + 450 máu (Nhóm B)",
                "4% tốc chạy + 450 máu (Nhóm B)" if is_10ms else "10% tốc chạy (Nhóm A)",
                chosen_items,
                chosen_runes,
                chosen_spell,
                chosen_items,
                alt_runes,
                chosen_spell,
                lambda ax, sc, u, s4, g4, fl, cc: (
                    f"[Mô phỏng] Mốc 4={s4:+.3f}, early_roam={sc.get('early_roam', 0.0):+.3f}, "
                    f"approach_poke={sc.get('approach_poke', 0.0):+.3f}; "
                    f"[Heuristic] cơ động={ax['mobility_utility']:+.3f}, duy trì={ax['combat_sustain']:+.3f}, "
                    f"bảo kê={ax['carry_peel']:+.3f}, utility={u:+.3f}"
                    + (" [kèo sít sao theo nhịp roam]." if cc else ".")
                ),
                extra_detail_fn=_rune_detail,
                extra_heuristic_notes=[
                    "Chỉ số ngọc (4%/10% MS, 450 HP, 52 hồi/5s) từ packs/catalogs/runes.json (official_undated_or_unresolved, chưa xác minh LIVE_VN)."
                ],
            )
        )

        # 6. Flash (toc-bien) vs Weaken (suy-nhuoc): FULL scenario-grounded simulation
        alt_spell = "suy-nhuoc" if chosen_spell == "toc-bien" else "toc-bien"
        out.append(
            _make_cmp(
                "flash_vs_weaken",
                "Tốc biến vs Suy nhược",
                "Tốc biến" if chosen_spell == "toc-bien" else "Suy nhược",
                "Suy nhược" if chosen_spell == "toc-bien" else "Tốc biến",
                chosen_items,
                chosen_runes,
                chosen_spell,
                chosen_items,
                chosen_runes,
                alt_spell,
                lambda ax, sc, u, s4, g4, fl, cc: (
                    f"[Mô phỏng] Mốc 4={s4:+.3f} | tiếp cận={sc.get('approach_poke', 0.0):+.3f}, "
                    f"bảo kê sát thủ={sc.get('assassin_peel', 0.0):+.3f}, "
                    f"chống dồn={sc.get('burst_clean', 0.0):+.3f}, phản mở={sc.get('counter_engage_peel', 0.0):+.3f}; "
                    f"[Heuristic] cơ động={ax['mobility_utility']:+.3f}, bảo kê={ax['carry_peel']:+.3f}, utility={u:+.3f}"
                    + (" [nhạy giả thuyết]" if fl else "")
                    + (" [kèo sít sao]." if cc else ".")
                ),
                extra_detail_fn=lambda ax_d, sc_d, _ra, _rb: {
                    "approach_poke_delta": sc_d.get("approach_poke", 0.0),
                    "counter_engage_delta": sc_d.get("counter_engage_peel", 0.0),
                    "assassin_peel_delta": sc_d.get("assassin_peel", 0.0),
                    "burst_clean_delta": sc_d.get("burst_clean", 0.0),
                    "mobility_delta": ax_d["mobility_utility"],
                    "peel_delta": ax_d["carry_peel"],
                },
                extra_heuristic_notes=[
                    "Hệ số giảm sát thương Suy nhược và lợi thế cắt Tốc biến+S1 trong mô phỏng là giả thuyết surrogate, chưa là trị số LIVE_VN."
                ],
            )
        )

        return out
