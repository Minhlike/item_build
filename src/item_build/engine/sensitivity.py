from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .knowledge import KnowledgeAdapter
from .ml_pipeline import GOLDEN_CASES
from .optimizer import ThaneBuildOptimizer
from .simulator import SimAssumptions
from .threat import encode_team_threat


def run_sensitivity_analysis(
    root: Path,
    *,
    save_report: bool = True,
    out_path: Path | None = None,
) -> dict[str, Any]:
    """Perturb unverified simulator & passive parameters and rank decision impact."""
    knowledge = KnowledgeAdapter(root)
    optimizer = ThaneBuildOptimizer()

    bench_path = root / "evaluations" / "independent_benchmark_v1.json"
    lineups: list[list[str]] = list(GOLDEN_CASES)
    if bench_path.exists():
        bench = json.loads(bench_path.read_text(encoding="utf-8"))
        # 8 Golden Cases + 1st lineup from each of the 11 independent categories = 19 diverse lineups
        for teams in bench.get("categories", {}).values():
            if teams:
                lineups.append(teams[0])

    threats = [encode_team_threat(team, knowledge) for team in lineups]
    nominal = [optimizer.optimize(th, knowledge, beam_width=6)["best"].items for th in threats]

    perturbations: list[tuple[str, str, SimAssumptions, SimAssumptions]] = [
        (
            "troy_shield_bounds",
            "Huân chương Troy lá chắn phép (460 vs 1300)",
            SimAssumptions(troy_shield_mode="low"),
            SimAssumptions(troy_shield_mode="high"),
        ),
        (
            "than_khien_shield_bounds",
            "Đại địa thần khiên lá chắn đồng đội (680 vs 1800)",
            SimAssumptions(than_khien_shield_mode="low"),
            SimAssumptions(than_khien_shield_mode="high"),
        ),
        (
            "thane_base_stats",
            "Chỉ số gốc HP/Giáp/GP của Thane (±20%)",
            SimAssumptions(thane_base_scale=0.80),
            SimAssumptions(thane_base_scale=1.20),
        ),
        (
            "ktq_price_and_shield",
            "Khiên Thánh Quang giá & lá chắn (2200g/250 vs 1900g/500)",
            SimAssumptions(ktq_base_mode="low", ktq_price_override=2200),
            SimAssumptions(ktq_base_mode="high", ktq_price_override=1900),
        ),
        (
            "armor_formula_constant",
            "Hằng số công thức giảm sát thương giáp/GP (k=500 vs k=700)",
            SimAssumptions(armor_k=500.0),
            SimAssumptions(armor_k=700.0),
        ),
        (
            "enemy_penetration_regime",
            "Giả định xuyên giáp/kháng phép địch (0.75x vs 1.35x)",
            SimAssumptions(pen_multiplier=0.75),
            SimAssumptions(pen_multiplier=1.35),
        ),
        (
            "ra_antiheal_uptime",
            "Thời lượng phủ Hỏa diệm của Áo choàng thần Ra (0.4x vs 1.2x)",
            SimAssumptions(ra_antiheal_uptime_scale=0.40),
            SimAssumptions(ra_antiheal_uptime_scale=1.20),
        ),
        (
            "gaia_bloodline_amp",
            "Khuếch đại hồi máu Huyết thống của Giáp Gaia (0% vs 35%)",
            SimAssumptions(gaia_bloodline_max_amp=0.0),
            SimAssumptions(gaia_bloodline_max_amp=0.35),
        ),
        (
            "candidate_evidence_weight",
            "Trọng số tin cậy cho chỉ số UNVERIFIED (0.75 vs 1.00)",
            SimAssumptions(candidate_weight_scale=0.75),
            SimAssumptions(candidate_weight_scale=1.00),
        ),
        (
            "cdr_cap_assumption",
            "Trần giảm hồi chiêu giả định (35% vs 40%)",
            SimAssumptions(cdr_cap=0.35),
            SimAssumptions(cdr_cap=0.40),
        ),
        (
            "thane_passive_heal_ratio",
            "Nội tại Thane hồi phục 0% vs 24% max HP / 6s (giả thuyết 18%)",
            SimAssumptions(thane_passive_heal_ratio=0.0),
            SimAssumptions(thane_passive_heal_ratio=0.24),
        ),
        (
            "thane_passive_icd_s",
            "Nội tại Thane hồi chiêu 45s vs 90s (giả thuyết 75s)",
            SimAssumptions(thane_passive_icd_s=45.0),
            SimAssumptions(thane_passive_icd_s=90.0),
        ),
        (
            "thane_passive_availability",
            "Nội tại Thane sẵn sàng vs đang hồi chiêu đầu giao tranh",
            SimAssumptions(thane_passive_ready_at_start=False),
            SimAssumptions(thane_passive_ready_at_start=True),
        ),
        (
            "pen_order_hypothesis",
            "Thứ tự xuyên giáp (aov_flat_then_pct vs pct_then_flat)",
            SimAssumptions(pen_order="aov_flat_then_pct"),
            SimAssumptions(pen_order="pct_then_flat"),
        ),
    ]

    results: list[dict[str, Any]] = []
    n = len(threats)
    for param_id, desc, low_a, high_a in perturbations:
        top1_flips = 0
        slot34_flips = 0
        sup_flips = 0
        for th, base_items in zip(threats, nominal, strict=True):
            low_items = optimizer.optimize(th, knowledge, beam_width=6, assumptions=low_a)["best"].items
            high_items = optimizer.optimize(th, knowledge, beam_width=6, assumptions=high_a)["best"].items
            if low_items != base_items or high_items != base_items or low_items != high_items:
                top1_flips += 1
            if low_items[2:4] != high_items[2:4] or low_items[2:4] != base_items[2:4]:
                slot34_flips += 1
            if low_items[0] != high_items[0] or low_items[0] != base_items[0]:
                sup_flips += 1
        results.append(
            {
                "parameter": param_id,
                "description": desc,
                "lineups_tested": n,
                "top1_build_flip_rate": round(top1_flips / n, 4),
                "slot3_4_flip_rate": round(slot34_flips / n, 4),
                "support_item_flip_rate": round(sup_flips / n, 4),
            }
        )

    results.sort(key=lambda r: (-r["slot3_4_flip_rate"], -r["top1_build_flip_rate"], r["parameter"]))
    report = {
        "patch_id": knowledge.patch_id,
        "lineups_tested": n,
        "parameters_ranked_by_decision_impact": results,
    }
    if save_report or out_path is not None:
        target = out_path if out_path is not None else (root / "reports" / "m2-sensitivity.json")
        target.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report
