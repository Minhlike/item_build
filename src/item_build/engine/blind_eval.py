from __future__ import annotations

import csv
import json
import math
import random
from pathlib import Path
from typing import Any

from .constraints import validate_items
from .knowledge import KnowledgeAdapter
from .service import AdviceRequest, ThaneEngine

CRITERIA_KEYS = (
    "slot3_4_gold_path",
    "mechanism_accuracy",
    "support_boots_choice",
    "tactical_quality",
    "uncertainty_honesty",
)


def _normalize_prediction_record(
    *,
    case_id: str,
    category: str,
    enemies: list[str],
    items: list[str],
    knowledge: KnowledgeAdapter,
    enchantments_text: str,
    runes_text: str,
    spell_text: str,
    tactic_text: str,
    notes_text: str = "",
) -> dict[str, Any]:
    dots = [knowledge.items[i].dot if i in knowledge.items else "⚪" for i in items]
    names = [knowledge.items[i].name if i in knowledge.items else i for i in items]
    return {
        "case_id": case_id,
        "category": category,
        "enemies": enemies,
        "items": items,
        "items_display": " → ".join(f"{n} {d}" for n, d in zip(names, dots, strict=True)),
        "enchantments": enchantments_text.strip(),
        "runes": runes_text.strip(),
        "spell": spell_text.strip(),
        "tactic": tactic_text.strip(),
        "notes": notes_text.strip(),
        "constraint_violations": validate_items(items, knowledge),
    }


def export_optimizer_predictions(holdout_path: Path, out_path: Path, root: Path) -> dict[str, Any]:
    """Run PureOptimizer on a Professor-supplied holdout JSON and export standardized JSON."""
    holdout = json.loads(holdout_path.read_text(encoding="utf-8"))
    engine = ThaneEngine(root)
    cases_out: list[dict[str, Any]] = []

    for c in holdout["cases"]:
        enemies = c["enemies"]
        resp = engine.advise(
            AdviceRequest(
                enemies=enemies,
                allies=c.get("allies"),
                fed_enemies=c.get("fed_enemies"),
                game_phase=c.get("game_phase"),
                match_state=c.get("match_state"),
                fast_draft=True,
                explain=True,
                ranker="optimizer",
            )
        )
        ench_main = engine.knowledge.enchantments[resp.enchantments.main_branch].name
        ench_s1 = engine.knowledge.enchantments[resp.enchantments.sub_branch_1].name
        ench_s2 = engine.knowledge.enchantments[resp.enchantments.sub_branch_2].name
        ench_txt = (
            f"{ench_main} ({resp.enchantments.main_tier1}/{resp.enchantments.main_tier2}/{resp.enchantments.main_tier3})"
            f" + {ench_s1} ({resp.enchantments.sub_node_1}) + {ench_s2} ({resp.enchantments.sub_node_2})"
        )

        def _r(d: dict[str, int]) -> str:
            return ", ".join(f"{cnt}x {engine.knowledge.runes[k].name}" for k, cnt in d.items())

        rune_txt = f"Đỏ: {_r(resp.runes.red)} | Tím: {_r(resp.runes.purple)} | Xanh: {_r(resp.runes.green)}"
        rec = _normalize_prediction_record(
            case_id=c["case_id"],
            category=c.get("category", "general"),
            enemies=[e["id"] for e in resp.enemies],
            items=[it.id for it in resp.items],
            knowledge=engine.knowledge,
            enchantments_text=ench_txt,
            runes_text=rune_txt,
            spell_text=resp.spell_name,
            tactic_text=resp.tactic_fast_draft,
        )
        cases_out.append(rec)

    payload = {
        "system": "pure_optimizer",
        "holdout_id": holdout["holdout_id"],
        "patch_id": engine.knowledge.patch_id,
        "cases": cases_out,
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"out_path": str(out_path), "cases": len(cases_out), "patch_id": engine.knowledge.patch_id}


def prepare_blind_packet(
    optimizer_path: Path,
    chatgpt_path: Path,
    out_dir: Path,
    *,
    key_out_path: Path,
    root: Path,
    seed: int = 42,
) -> dict[str, Any]:
    """Randomize A/B assignment, strip system identities, and emit blind grading packet + separate key."""
    opt_data = json.loads(optimizer_path.read_text(encoding="utf-8"))
    gpt_data = json.loads(chatgpt_path.read_text(encoding="utf-8"))
    if opt_data["patch_id"] != gpt_data["patch_id"]:
        raise ValueError("Hai hệ thống không dùng cùng patch_id!")

    knowledge = KnowledgeAdapter(root)
    opt_map = {c["case_id"]: c for c in opt_data["cases"]}
    gpt_map = {c["case_id"]: c for c in gpt_data["cases"]}
    if set(opt_map.keys()) != set(gpt_map.keys()):
        raise ValueError("Hai hệ thống không có cùng tập case_id!")

    rng = random.Random(seed)
    out_dir.mkdir(parents=True, exist_ok=True)
    md_lines = [
        f"# Gói Chấm Điểm Mù (Holdout `{opt_data['holdout_id']}`, Patch `{opt_data['patch_id']}`)",
        "",
        "Chấm mỗi Option theo Rubric 5 tiêu chí (0–2 điểm/tiêu chí, tối đa 10 điểm) sau khi qua Cổng Hợp Lệ (`PASS`/`FAIL`).",
        "",
    ]
    csv_rows: list[list[Any]] = [
        [
            "case_id",
            "category",
            "option",
            "legality_gate",
            *CRITERIA_KEYS,
            "grader_notes",
        ]
    ]
    key_map: dict[str, dict[str, str]] = {}

    for cid in sorted(opt_map.keys()):
        oc = opt_map[cid]
        gc = gpt_map[cid]
        if sorted(oc["enemies"]) != sorted(gc["enemies"]):
            raise ValueError(f"Đội hình địch không khớp ở {cid}.")

        norm_opt = _normalize_prediction_record(
            case_id=cid,
            category=oc.get("category", "general"),
            enemies=oc["enemies"],
            items=oc["items"],
            knowledge=knowledge,
            enchantments_text=oc.get("enchantments", ""),
            runes_text=oc.get("runes", ""),
            spell_text=oc.get("spell", ""),
            tactic_text=oc.get("tactic", ""),
        )
        norm_gpt = _normalize_prediction_record(
            case_id=cid,
            category=oc.get("category", "general"),
            enemies=gc["enemies"],
            items=gc["items"],
            knowledge=knowledge,
            enchantments_text=gc.get("enchantments", ""),
            runes_text=gc.get("runes", ""),
            spell_text=gc.get("spell", ""),
            tactic_text=gc.get("tactic", ""),
        )

        if rng.random() < 0.5:
            opt_a, opt_b = norm_opt, norm_gpt
            key_map[cid] = {"A": "pure_optimizer", "B": "chatgpt"}
        else:
            opt_a, opt_b = norm_gpt, norm_opt
            key_map[cid] = {"A": "chatgpt", "B": "pure_optimizer"}

        enemy_names = ", ".join(knowledge.hero_name(h) for h in norm_opt["enemies"])
        md_lines.extend(
            [
                f"## {cid} ({norm_opt['category']})",
                f"- **Đội địch**: {enemy_names}",
                "",
                "### Option A",
                f"- **Trang bị**: {opt_a['items_display']}",
                f"- **Phù hiệu**: {opt_a['enchantments']}",
                f"- **Ngọc**: {opt_a['runes']}",
                f"- **Phép**: {opt_a['spell']}",
                f"- **Chiến thuật**: {opt_a['tactic']}",
                "",
                "### Option B",
                f"- **Trang bị**: {opt_b['items_display']}",
                f"- **Phù hiệu**: {opt_b['enchantments']}",
                f"- **Ngọc**: {opt_b['runes']}",
                f"- **Phép**: {opt_b['spell']}",
                f"- **Chiến thuật**: {opt_b['tactic']}",
                "",
            ]
        )
        for opt_lbl, norm_rec in (("A", opt_a), ("B", opt_b)):
            auto_gate = "PASS" if not norm_rec["constraint_violations"] else "FAIL"
            csv_rows.append([cid, norm_opt["category"], opt_lbl, auto_gate, "", "", "", "", "", ""])

    packet_path = out_dir / "blind_packet.md"
    scores_tpl_path = out_dir / "blind_scores_template.csv"
    packet_path.write_text("\n".join(md_lines), encoding="utf-8")
    with scores_tpl_path.open("w", encoding="utf-8", newline="") as fh:
        csv.writer(fh).writerows(csv_rows)

    key_out_path.parent.mkdir(parents=True, exist_ok=True)
    key_payload = {
        "holdout_id": opt_data["holdout_id"],
        "patch_id": opt_data["patch_id"],
        "seed": seed,
        "mapping": key_map,
    }
    key_out_path.write_text(json.dumps(key_payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return {
        "packet_path": str(packet_path),
        "scores_template_csv": str(scores_tpl_path),
        "key_path": str(key_out_path),
        "cases": len(key_map),
    }


def _bootstrap_ci(diffs: list[float], *, seed: int = 42, n_boot: int = 2000) -> list[float]:
    if not diffs:
        return [0.0, 0.0]
    if len(diffs) == 1:
        return [round(diffs[0], 4), round(diffs[0], 4)]
    rng = random.Random(seed)
    n = len(diffs)
    means = sorted(sum(diffs[rng.randrange(n)] for _ in range(n)) / n for _ in range(n_boot))
    lo = means[int(math.floor(0.025 * n_boot))]
    hi = means[min(n_boot - 1, int(math.floor(0.975 * n_boot)))]
    return [round(lo, 4), round(hi, 4)]


def score_blind_results(
    scores_csv_path: Path,
    key_path: Path,
    *,
    out_report_path: Path | None = None,
    seed: int = 42,
) -> dict[str, Any]:
    """Unblind grader CSV scores, enforce Pass/Fail->0 gate, and compute W/T/L + 95% CI."""
    key_data = json.loads(key_path.read_text(encoding="utf-8"))
    mapping: dict[str, dict[str, str]] = key_data["mapping"]

    by_case: dict[str, dict[str, dict[str, Any]]] = {}
    with scores_csv_path.open("r", encoding="utf-8-sig", newline="") as fh:
        for row in csv.DictReader(fh):
            cid = row["case_id"].strip()
            opt_lbl = row["option"].strip().upper()
            sys_name = mapping[cid][opt_lbl]
            gate = row["legality_gate"].strip().upper()
            if gate not in {"PASS", "FAIL"}:
                raise ValueError(f"legality_gate không hợp lệ ở {cid}/{opt_lbl}: {gate}")
            crit_scores: dict[str, float] = {}
            for k in CRITERIA_KEYS:
                val = float(row[k])
                if not (0.0 <= val <= 2.0):
                    raise ValueError(f"Điểm tiêu chí {k} ở {cid}/{opt_lbl} phải trong [0, 2].")
                crit_scores[k] = val if gate == "PASS" else 0.0
            total = sum(crit_scores.values()) if gate == "PASS" else 0.0
            by_case.setdefault(cid, {})[sys_name] = {
                "category": row["category"].strip(),
                "gate": gate,
                "criteria": crit_scores,
                "total": total,
            }

    wins = ties = losses = 0
    diffs: list[float] = []
    opt_totals: list[float] = []
    gpt_totals: list[float] = []
    opt_fails = gpt_fails = 0
    by_category: dict[str, dict[str, Any]] = {}
    crit_diffs: dict[str, list[float]] = {k: [] for k in CRITERIA_KEYS}

    for cid, pair in sorted(by_case.items()):
        if "pure_optimizer" not in pair or "chatgpt" not in pair:
            raise ValueError(f"Thiếu điểm cho cả hai hệ thống ở {cid}.")
        o = pair["pure_optimizer"]
        g = pair["chatgpt"]
        if o["gate"] == "FAIL":
            opt_fails += 1
        if g["gate"] == "FAIL":
            gpt_fails += 1
        d = o["total"] - g["total"]
        diffs.append(d)
        opt_totals.append(o["total"])
        gpt_totals.append(g["total"])
        if d > 1e-6:
            wins += 1
        elif d < -1e-6:
            losses += 1
        else:
            ties += 1
        for k in CRITERIA_KEYS:
            crit_diffs[k].append(o["criteria"][k] - g["criteria"][k])
        cat = o["category"]
        c_entry = by_category.setdefault(cat, {"cases": 0, "wins": 0, "ties": 0, "losses": 0, "diffs": []})
        c_entry["cases"] += 1
        c_entry["diffs"].append(d)
        if d > 1e-6:
            c_entry["wins"] += 1
        elif d < -1e-6:
            c_entry["losses"] += 1
        else:
            c_entry["ties"] += 1

    n = len(diffs)
    for c_entry in by_category.values():
        c_entry["mean_delta"] = round(sum(c_entry["diffs"]) / c_entry["cases"], 4)
        del c_entry["diffs"]

    report = {
        "holdout_id": key_data["holdout_id"],
        "patch_id": key_data["patch_id"],
        "cases_evaluated": n,
        "pure_optimizer_win_tie_loss": {"wins": wins, "ties": ties, "losses": losses},
        "mean_score_pure_optimizer": round(sum(opt_totals) / n, 4),
        "mean_score_chatgpt": round(sum(gpt_totals) / n, 4),
        "mean_score_delta_opt_minus_gpt": round(sum(diffs) / n, 4),
        "delta_95pct_bootstrap_ci": _bootstrap_ci(diffs, seed=seed),
        "constraint_fail_rate": {
            "pure_optimizer": round(opt_fails / n, 4),
            "chatgpt": round(gpt_fails / n, 4),
        },
        "per_criterion_mean_delta": {
            k: round(sum(vs) / n, 4) for k, vs in crit_diffs.items()
        },
        "by_category": by_category,
    }
    if out_report_path is not None:
        out_report_path.parent.mkdir(parents=True, exist_ok=True)
        out_report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report
