from __future__ import annotations

from dataclasses import asdict, dataclass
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
    """Controlled comparison between the chosen decision and a concrete counterfactual under identical assumptions."""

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


def _eval_pair(
    items_a: list[str],
    runes_a: RuneAllocation,
    items_b: list[str],
    runes_b: RuneAllocation,
    summary: TeamMechanismSummary,
    report: SymbolicReport,
    synergy_report: TeamSynergyReport | None,
    knowledge: KnowledgeAdapter,
    assumptions: SimAssumptions,
    caches: dict[tuple[tuple[str, float], ...], dict[Any, Any]],
) -> tuple[dict[str, float], float, float, float, int, bool]:
    """Evaluate option A vs B under identical threat/assumptions + test sensitivity flip on unverified hypotheses."""
    threat = summary.enhanced_threat

    def _run_one(itms: list[str], rns: RuneAllocation):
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
        )
        reg = _regime_scores(axes, synergy_report, enable_mobility_utility=True)
        mean_u = sum(reg.values()) / max(len(reg), 1)
        return ev, axes, mean_u, rstats

    ev_a, ax_a, u_a, rs_a = _run_one(items_a, runes_a)
    ev_b, ax_b, u_b, rs_b = _run_one(items_b, runes_b)

    axis_deltas = {k: round(ax_a[k] - ax_b[k], 4) for k in V2_AXIS_NAMES}
    s4_delta = round(ev_a.checkpoints["slot_4"].survival_ratio - ev_b.checkpoints["slot_4"].survival_ratio, 4)
    s6_delta = round(ev_a.checkpoints["slot_6"].survival_ratio - ev_b.checkpoints["slot_6"].survival_ratio, 4)
    g4_delta = int((ev_a.checkpoints["slot_4"].gold_cost or 0) - (ev_b.checkpoints["slot_4"].gold_cost or 0))
    util_delta = round(u_a - u_b, 4)

    # Check whether unverified assumptions perturbation flips the slot-4 survival winner
    alt_assump = SimAssumptions(
        troy_shield_mode=assumptions.troy_shield_mode,
        thane_passive_ready_at_start=False,
        pen_order="pct_then_flat",
        enable_v4_scenarios=assumptions.enable_v4_scenarios,
    )

    def _pert_s4(itms: list[str], rstats: dict[str, float]) -> float:
        st_s, _, _, _ = _sum_item_stats(itms[:4], knowledge, hero_level=12, rune_stats=rstats, assumptions=alt_assump)
        ratios = []
        for sc in ("clean_burst", "sustained_dps"):
            st = build_combat_state(itms[:4], st_s, hero_level=12, assumptions=alt_assump)
            evs, dur = _generate_scenario_events(
                sc, threat, set(itms[:4]), hero_level=12, regime="nominal", move_speed=st_s["move_speed"], assumptions=alt_assump
            )
            res = simulate_timeline(st, evs, duration_s=dur, record_trace=False)
            ratios.append(max(0.0, res.hp / res.max_hp) if res.deaths == 0 else max(0.0, 0.05 * (res.hp / res.max_hp)))
        return sum(ratios) / len(ratios)

    flip = False
    if abs(s4_delta) > 0.004:
        p_delta = _pert_s4(items_a, rs_a) - _pert_s4(items_b, rs_b)
        if (s4_delta > 0 and p_delta < -0.002) or (s4_delta < 0 and p_delta > 0.002):
            flip = True

    return axis_deltas, util_delta, s4_delta, s6_delta, g4_delta, flip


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

        def _make_cmp(
            decision_id: str,
            label: str,
            opt_a_name: str,
            opt_b_name: str,
            itms_a: list[str],
            rns_a: RuneAllocation,
            itms_b: list[str],
            rns_b: RuneAllocation,
            rationale_fn,
        ) -> CounterfactualComparison:
            ax_d, u_d, s4_d, s6_d, g4_d, flip = _eval_pair(
                itms_a, rns_a, itms_b, rns_b, summary, report, synergy_report, knowledge, assumptions, caches
            )
            close_call = abs(u_d) < 0.015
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
                rationale=rationale_fn(ax_d, u_d, s4_d, g4_d, flip, close_call),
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
                        alt_ra,
                        chosen_runes,
                        lambda ax, u, s4, g4, fl, cc: (
                            f"Giữ Ra chênh utility={u:+.3f}, chống hồi máu={ax['mechanism_counter_effectiveness']:+.3f}, "
                            f"sống sót mốc 4={s4:+.3f} (chênh vàng {g4:+d}g)"
                            + (" [kèo sít sao]" if cc else "")
                            + (" [nhạy với giả thuyết chưa xác minh]" if fl else ".")
                        ),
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
                        alt_with_ra,
                        chosen_runes,
                        lambda ax, u, s4, g4, fl, cc: (
                            f"Bỏ Ra giúp sống sót mốc 4 {s4:+.3f} và utility {u:+.3f}; "
                            "không ép Ra nếu thiếu nguồn hồi máu thực tế hoặc tầm chạm thấp."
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
                        alt_pos,
                        chosen_runes,
                        lambda ax, u, s4, g4, fl, cc: (
                            f"Đặt Ra ở slot {ra_idx + 1} chênh utility={u:+.3f}, "
                            f"giữa trận={ax['midgame_same_budget_survival']:+.3f}, mốc 4={s4:+.3f} (chênh {g4:+d}g)."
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
                        alt_troy,
                        chosen_runes,
                        lambda ax, u, s4, g4, fl, cc: (
                            f"Gaia chênh utility={u:+.3f}, cơ động={ax['mobility_utility']:+.3f}, "
                            f"sống sót mốc 4={s4:+.3f} (chênh {g4:+d}g)"
                            + (" [kèo sít sao phụ thuộc nhịp cấu rỉa/dồn]" if cc else ".")
                        ),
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
                        alt_gaia,
                        chosen_runes,
                        lambda ax, u, s4, g4, fl, cc: (
                            f"Troy chênh utility={u:+.3f}, sống sót mốc 4={s4:+.3f}, "
                            f"cơ động={ax['mobility_utility']:+.3f} (chênh {g4:+d}g)"
                            + (" [đảo kèo khi khiên OOC bị cấu rỉa vỡ sớm]" if fl else ".")
                        ),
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
                        alt_ktt,
                        chosen_runes,
                        lambda ax, u, s4, g4, fl, cc: (
                            f"KHT chênh utility={u:+.3f}, mốc 4={s4:+.3f}, cuối trận={ax['lategame_survival']:+.3f} "
                            "(lợi hơn trước ST chuẩn %HP vì tập trung giáp thuần + 20% CDR)."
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
                        alt_kht,
                        chosen_runes,
                        lambda ax, u, s4, g4, fl, cc: (
                            f"KTT chênh utility={u:+.3f}, mốc 4={s4:+.3f}, cuối trận={ax['lategame_survival']:+.3f} "
                            "(bù 1200 Máu chống sát thương phép/hỗn hợp tốt hơn)."
                        ),
                    )
                )

        # 5. 10% MS (Nhóm A) vs 4% MS (Nhóm B) runes on identical items
        cur_ms = compute_rune_stats(chosen_runes, knowledge)
        cur_ms_val = cur_ms.get("stat.move-speed", 0.0) + cur_ms.get("stat.move", 0.0)
        alt_purple_a = {"tim-iii-toc-danh-toc-chay": 10}
        alt_purple_b = {"tim-iii-mau-hoi-mau-toc-chay": 10}
        if abs(cur_ms_val - 0.10) <= 1e-4:
            r_b = RuneAllocation(red=chosen_runes.red, purple=alt_purple_b, green=chosen_runes.green)
            out.append(
                _make_cmp(
                    "ms10_vs_ms4_runes",
                    "Ngọc tím 10% tốc chạy (Nhóm A) vs 4% tốc chạy + 450 máu (Nhóm B)",
                    "10% tốc chạy (Nhóm A)",
                    "4% tốc chạy + 450 máu (Nhóm B)",
                    chosen_items,
                    chosen_runes,
                    chosen_items,
                    r_b,
                    lambda ax, u, s4, g4, fl, cc: (
                        f"Nhóm A 10% MS chênh cơ động={ax['mobility_utility']:+.3f}, sống sót mốc 4={s4:+.3f}, "
                        f"utility tổng={u:+.3f}" + (" [kèo sít sao, tùy nhịp roam]" if cc else ".")
                    ),
                )
            )
        else:
            r_a = RuneAllocation(red=chosen_runes.red, purple=alt_purple_a, green=chosen_runes.green)
            out.append(
                _make_cmp(
                    "ms10_vs_ms4_runes",
                    "Ngọc tím 4% tốc chạy + 450 máu (Nhóm B) vs 10% tốc chạy (Nhóm A)",
                    "4% tốc chạy + 450 máu (Nhóm B)",
                    "10% tốc chạy (Nhóm A)",
                    chosen_items,
                    chosen_runes,
                    chosen_items,
                    r_a,
                    lambda ax, u, s4, g4, fl, cc: (
                        f"Nhóm B 4% MS + 450 máu chênh sống sót mốc 4={s4:+.3f}, "
                        f"cơ động={ax['mobility_utility']:+.3f}, utility tổng={u:+.3f}"
                        + (" [kèo sít sao nếu cần đảo Mid-cánh nhiều hơn]" if cc else ".")
                    ),
                )
            )

        # 6. Flash (toc-bien) vs Weaken (suy-nhuoc)
        dive_combo = synergy_report.combo_scores.get("dive_backline_carry", 0.0) if synergy_report else 0.0
        mob_dem = synergy_report.mobility_demand if synergy_report else 0.45
        has_supp = bool(summary.suppression_heroes)
        flash_edge = round(0.18 * mob_dem + (0.20 if has_supp else 0.0) - 0.16 * dive_combo, 4)
        spell_delta = flash_edge if chosen_spell == "toc-bien" else -flash_edge
        out.append(
            CounterfactualComparison(
                decision_id="flash_vs_weaken",
                label="Tốc biến vs Suy nhược",
                applicable=True,
                chosen_option="Tốc biến" if chosen_spell == "toc-bien" else "Suy nhược",
                alternative_option="Suy nhược" if chosen_spell == "toc-bien" else "Tốc biến",
                chosen_items=tuple(chosen_items),
                alternative_items=tuple(chosen_items),
                gold_delta_slot4=0,
                survival_delta_slot4=0.0,
                survival_delta_slot6=0.0,
                mobility_delta=round(0.12 if chosen_spell == "toc-bien" else -0.12, 4),
                utility_delta=spell_delta,
                axis_deltas={"mobility_utility": round(0.12 if chosen_spell == "toc-bien" else -0.12, 4)},
                uncertainty_flip=False,
                close_call=abs(flash_edge) < 0.08 and not has_supp,
                rationale=(
                    "Tốc biến ưu thế khi cần Tốc biến + Chiêu 1 cắt Áp chế/kênh chiêu hoặc ép góc đội hình tầm xa; "
                    f"Suy nhược tăng giá trị khi địch băng càn dồn sát thương cận chiến (dive={dive_combo:.2f})."
                ),
            )
        )

        return out
