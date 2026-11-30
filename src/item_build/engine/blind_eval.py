from __future__ import annotations

import csv
import hashlib
import json
import math
import random
import re
from pathlib import Path
from typing import Any

from .constraints import (
    EnchantmentConfig,
    RuneAllocation,
    validate_build,
    validate_items,
)
from .knowledge import KnowledgeAdapter
from .service import AdviceRequest, ThaneEngine

CRITERIA_KEYS = (
    "slot3_4_gold_path",
    "mechanism_accuracy",
    "support_boots_choice",
    "tactical_quality",
    "uncertainty_honesty",
)

_IDENTITY_SCRUB_RE = re.compile(r"\b(pure_optimizer|pure\s+optimizer|chatgpt)\b", re.IGNORECASE)


def compute_knowledge_sha(root: Path) -> str:
    """Compute canonical SHA-256 fingerprint over VERSION.json and th_support L1 pack."""
    h = hashlib.sha256()
    for rel in ("knowledge/VERSION.json", "packs/l1/thane-support.json"):
        p = root / rel
        if p.exists():
            h.update(rel.encode("utf-8"))
            h.update(p.read_bytes())
    return h.hexdigest()


def _scrub_identity(text: str) -> str:
    return _IDENTITY_SCRUB_RE.sub("[SYSTEM]", text).strip()


def _normalize_input_context(c: dict[str, Any]) -> dict[str, Any]:
    return {
        "enemies": sorted(str(x).strip().lower() for x in (c.get("enemies") or [])),
        "allies": sorted(str(x).strip().lower() for x in (c.get("allies") or [])),
        "fed_enemies": sorted(str(x).strip().lower() for x in (c.get("fed_enemies") or [])),
        "game_phase": (str(c["game_phase"]).strip().lower() if c.get("game_phase") else None),
        "match_state": (str(c["match_state"]).strip().lower() if c.get("match_state") else None),
    }


def _validate_case_legality(
    case: dict[str, Any],
    items: list[str],
    knowledge: KnowledgeAdapter,
) -> tuple[list[str], list[str]]:
    """Validate items + structured runes/enchantments/spell & combined CDR when available."""
    unverifiable: list[str] = []
    if (
        case.get("runes_structured") is not None
        and case.get("enchantments_structured") is not None
        and case.get("spell_id")
    ):
        try:
            runes = RuneAllocation.model_validate(case["runes_structured"])
            ench = EnchantmentConfig.model_validate(case["enchantments_structured"])
            spell_id = str(case["spell_id"])
            violations = validate_build(items, runes, ench, spell_id, knowledge)
            return violations, unverifiable
        except Exception as exc:
            return [f"Cấu trúc ngọc/phù hiệu/phép không hợp lệ: {exc}"], unverifiable

    rune_cdr = float(case.get("rune_cdr", 0.0) or 0.0)
    violations = validate_items(items, knowledge, rune_cdr=rune_cdr)
    if case.get("runes_structured") is None:
        unverifiable.append("runes_unstructured")
    if case.get("enchantments_structured") is None:
        unverifiable.append("enchantments_unstructured")

    spell_id = case.get("spell_id")
    spell_txt = str(case.get("spell") or "").strip().lower()
    if spell_id:
        if spell_id not in knowledge.spells:
            violations.append(f"Phép bổ trợ không hợp lệ: {spell_id}.")
    elif spell_txt:
        known_spell_names = {str(v.get("name", "")).lower() for v in knowledge.spells.values()} | set(
            knowledge.spells.keys()
        )
        if spell_txt not in known_spell_names:
            violations.append(f"Phép bổ trợ không khớp catalog: {case.get('spell')}.")
    else:
        violations.append("Thiếu phép bổ trợ.")
    return violations, unverifiable


def _normalize_prediction_record(
    *,
    raw_case: dict[str, Any],
    case_id: str,
    category: str,
    enemies: list[str],
    items: list[str],
    knowledge: KnowledgeAdapter,
    enchantments_text: str,
    runes_text: str,
    spell_text: str,
    tactic_text: str,
    explanation_text: str = "",
    uncertainty_notes: list[str] | str = "",
) -> dict[str, Any]:
    dots = [knowledge.items[i].dot if i in knowledge.items else "⚪" for i in items]
    names = [knowledge.items[i].name if i in knowledge.items else i for i in items]
    violations, unverifiable = _validate_case_legality(raw_case, items, knowledge)
    if isinstance(uncertainty_notes, list):
        notes_list = [_scrub_identity(str(n)) for n in uncertainty_notes if str(n).strip()]
    elif uncertainty_notes:
        notes_list = [_scrub_identity(str(uncertainty_notes))]
    else:
        notes_list = []

    return {
        "case_id": case_id,
        "category": category,
        "enemies": enemies,
        "allies": list(raw_case.get("allies") or []),
        "fed_enemies": list(raw_case.get("fed_enemies") or []),
        "game_phase": raw_case.get("game_phase"),
        "match_state": raw_case.get("match_state"),
        "items": items,
        "items_display": " → ".join(f"{n} {d}" for n, d in zip(names, dots, strict=True)),
        "enchantments": _scrub_identity(enchantments_text),
        "runes": _scrub_identity(runes_text),
        "spell": _scrub_identity(spell_text),
        "tactic": _scrub_identity(tactic_text),
        "explanation": _scrub_identity(explanation_text),
        "uncertainty_notes": notes_list,
        "constraint_violations": violations,
        "unverifiable_components": unverifiable,
    }


def export_optimizer_predictions(holdout_path: Path, out_path: Path, root: Path) -> dict[str, Any]:
    """Run PureOptimizer on a Professor-supplied holdout JSON and export standardized JSON."""
    holdout = json.loads(holdout_path.read_text(encoding="utf-8"))
    engine = ThaneEngine(root)
    k_sha = compute_knowledge_sha(root)
    cases_out: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    for c in holdout["cases"]:
        cid = c["case_id"]
        if cid in seen_ids:
            raise ValueError(f"Trùng case_id trong holdout: {cid}")
        seen_ids.add(cid)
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
        exp = resp.explanation or {}
        if exp.get("explanation_text"):
            exp_parts = [str(exp["explanation_text"])]
        else:
            cps = exp.get("checkpoints", {})
            cp3 = cps.get("slot_3")
            cp4 = cps.get("slot_4")
            cp6 = cps.get("slot_6")
            exp_parts = []
            if cp3 and cp4 and cp6:
                exp_parts.append(
                    f"Cân bằng chống chịu mốc 3–4 ({', '.join(cp4.get('items', [])[:4])})."
                )
            threats = exp.get("matched_team_threats", [])
            if threats:
                exp_parts.append("; ".join(f"{t['id']}: {t['response']}" for t in threats[:3]))

        structured_raw = {
            **c,
            "runes_structured": resp.runes.model_dump(),
            "enchantments_structured": resp.enchantments.model_dump(),
            "spell_id": resp.spell,
        }
        rec = _normalize_prediction_record(
            raw_case=structured_raw,
            case_id=cid,
            category=c.get("category", "general"),
            enemies=[e["id"] for e in resp.enemies],
            items=[it.id for it in resp.items],
            knowledge=engine.knowledge,
            enchantments_text=ench_txt,
            runes_text=rune_txt,
            spell_text=resp.spell_name,
            tactic_text=resp.tactic_fast_draft,
            explanation_text=" ".join(exp_parts),
            uncertainty_notes=exp.get("uncertainty_notes", []),
        )
        rec["runes_structured"] = resp.runes.model_dump()
        rec["enchantments_structured"] = resp.enchantments.model_dump()
        rec["spell_id"] = resp.spell
        cases_out.append(rec)

    payload = {
        "system": "pure_optimizer",
        "holdout_id": holdout["holdout_id"],
        "patch_id": engine.knowledge.patch_id,
        "knowledge_sha": k_sha,
        "cases": cases_out,
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return {
        "out_path": str(out_path),
        "cases": len(cases_out),
        "patch_id": engine.knowledge.patch_id,
        "knowledge_sha": k_sha,
    }


def _index_cases_strict(cases: list[dict[str, Any]], label: str) -> dict[str, dict[str, Any]]:
    indexed: dict[str, dict[str, Any]] = {}
    for c in cases:
        cid = c.get("case_id")
        if not cid:
            raise ValueError(f"Thiếu case_id trong dự đoán của {label}.")
        if cid in indexed:
            raise ValueError(f"Trùng case_id '{cid}' trong dự đoán của {label}.")
        indexed[cid] = c
    return indexed


def prepare_blind_packet(
    optimizer_path: Path,
    chatgpt_path: Path,
    out_dir: Path,
    *,
    key_out_path: Path,
    root: Path,
    seed: int = 42,
) -> dict[str, Any]:
    """Randomize A/B assignment, enforce identical holdout/SHA/inputs, and emit blind packet + separate key."""
    out_resolved = out_dir.resolve()
    key_resolved = key_out_path.resolve()
    if key_resolved.parent == out_resolved or out_resolved in key_resolved.parents:
        raise ValueError("key_out_path phải tách biệt hoàn toàn khỏi thư mục blind_packet để không lộ danh tính.")

    opt_data = json.loads(optimizer_path.read_text(encoding="utf-8"))
    gpt_data = json.loads(chatgpt_path.read_text(encoding="utf-8"))

    if opt_data.get("holdout_id") != gpt_data.get("holdout_id"):
        raise ValueError(
            f"holdout_id không khớp: {opt_data.get('holdout_id')} != {gpt_data.get('holdout_id')}."
        )
    if opt_data.get("patch_id") != gpt_data.get("patch_id"):
        raise ValueError("Hai hệ thống không dùng cùng patch_id!")

    expected_sha = compute_knowledge_sha(root)
    opt_sha = opt_data.get("knowledge_sha")
    gpt_sha = gpt_data.get("knowledge_sha")
    if opt_sha != expected_sha or gpt_sha != expected_sha:
        raise ValueError(
            f"knowledge_sha không khớp kho hiện hành (expected={expected_sha[:12]}, opt={opt_sha}, gpt={gpt_sha})."
        )

    knowledge = KnowledgeAdapter(root)
    opt_map = _index_cases_strict(opt_data["cases"], "system_1")
    gpt_map = _index_cases_strict(gpt_data["cases"], "system_2")
    missing_in_gpt = sorted(set(opt_map.keys()) - set(gpt_map.keys()))
    extra_in_gpt = sorted(set(gpt_map.keys()) - set(opt_map.keys()))
    if missing_in_gpt or extra_in_gpt:
        raise ValueError(
            f"Tập case_id không khớp giữa hai hệ thống (thiếu={missing_in_gpt}, thừa={extra_in_gpt})."
        )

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
    auto_gates: dict[str, dict[str, dict[str, Any]]] = {}

    for cid in sorted(opt_map.keys()):
        oc = opt_map[cid]
        gc = gpt_map[cid]
        ctx_o = _normalize_input_context(oc)
        ctx_g = _normalize_input_context(gc)
        if ctx_o != ctx_g:
            raise ValueError(f"Ngữ cảnh đầu vào không khớp ở {cid}: {ctx_o} != {ctx_g}.")

        norm_opt = _normalize_prediction_record(
            raw_case=oc,
            case_id=cid,
            category=oc.get("category", "general"),
            enemies=oc["enemies"],
            items=oc["items"],
            knowledge=knowledge,
            enchantments_text=oc.get("enchantments", ""),
            runes_text=oc.get("runes", ""),
            spell_text=oc.get("spell", ""),
            tactic_text=oc.get("tactic", ""),
            explanation_text=oc.get("explanation", ""),
            uncertainty_notes=oc.get("uncertainty_notes", oc.get("notes", "")),
        )
        norm_gpt = _normalize_prediction_record(
            raw_case=gc,
            case_id=cid,
            category=oc.get("category", "general"),
            enemies=gc["enemies"],
            items=gc["items"],
            knowledge=knowledge,
            enchantments_text=gc.get("enchantments", ""),
            runes_text=gc.get("runes", ""),
            spell_text=gc.get("spell", ""),
            tactic_text=gc.get("tactic", ""),
            explanation_text=gc.get("explanation", ""),
            uncertainty_notes=gc.get("uncertainty_notes", gc.get("notes", "")),
        )

        if rng.random() < 0.5:
            opt_a, opt_b = norm_opt, norm_gpt
            key_map[cid] = {"A": "pure_optimizer", "B": "chatgpt"}
        else:
            opt_a, opt_b = norm_gpt, norm_opt
            key_map[cid] = {"A": "chatgpt", "B": "pure_optimizer"}

        auto_gates[cid] = {}
        enemy_names = ", ".join(knowledge.hero_name(h) for h in norm_opt["enemies"])
        md_lines.extend(
            [
                f"## {cid} ({norm_opt['category']})",
                f"- **Đội địch**: {enemy_names}",
                f"- **Đồng minh**: {', '.join(norm_opt['allies']) if norm_opt['allies'] else 'Không nêu'} | **Giai đoạn**: {norm_opt['game_phase'] or 'mặc định'} | **Thế trận**: {norm_opt['match_state'] or 'mặc định'}",
                "",
            ]
        )
        for opt_lbl, opt_rec in (("A", opt_a), ("B", opt_b)):
            notes_str = "; ".join(opt_rec["uncertainty_notes"]) if opt_rec["uncertainty_notes"] else "Không có ghi chú"
            md_lines.extend(
                [
                    f"### Option {opt_lbl}",
                    f"- **Trang bị**: {opt_rec['items_display']}",
                    f"- **Phù hiệu**: {opt_rec['enchantments']}",
                    f"- **Ngọc**: {opt_rec['runes']}",
                    f"- **Phép**: {opt_rec['spell']}",
                    f"- **Chiến thuật**: {opt_rec['tactic']}",
                    f"- **Giải thích**: {opt_rec['explanation'] or 'Không có'}",
                    f"- **Ghi chú dữ liệu thiếu / bất định**: {notes_str}",
                    "",
                ]
            )
            auto_gate = "PASS" if not opt_rec["constraint_violations"] else "FAIL"
            auto_gates[cid][opt_lbl] = {
                "auto_gate": auto_gate,
                "violations": opt_rec["constraint_violations"],
                "unverifiable_components": opt_rec["unverifiable_components"],
            }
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
        "knowledge_sha": expected_sha,
        "seed": seed,
        "mapping": key_map,
        "auto_gates": auto_gates,
    }
    key_out_path.write_text(json.dumps(key_payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return {
        "packet_path": str(packet_path),
        "scores_template_csv": str(scores_tpl_path),
        "key_path": str(key_out_path),
        "cases": len(key_map),
        "knowledge_sha": expected_sha,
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
    """Unblind grader CSV scores, refuse incomplete grading, enforce PASS/FAIL gate, and log overrides."""
    key_data = json.loads(key_path.read_text(encoding="utf-8"))
    mapping: dict[str, dict[str, str]] = key_data["mapping"]
    auto_gates: dict[str, dict[str, dict[str, Any]]] = key_data.get("auto_gates", {})

    expected_pairs = {(cid, opt) for cid, opts in mapping.items() for opt in opts.keys()}
    seen_pairs: set[tuple[str, str]] = set()
    by_case: dict[str, dict[str, dict[str, Any]]] = {}
    audit_overrides: list[dict[str, Any]] = []

    with scores_csv_path.open("r", encoding="utf-8-sig", newline="") as fh:
        for row in csv.DictReader(fh):
            cid = (row.get("case_id") or "").strip()
            opt_lbl = (row.get("option") or "").strip().upper()
            pair_key = (cid, opt_lbl)
            if pair_key not in expected_pairs:
                raise ValueError(f"Hàng thừa hoặc không hợp lệ trong CSV chấm điểm: {pair_key}.")
            if pair_key in seen_pairs:
                raise ValueError(f"Trùng hàng chấm điểm trong CSV: {pair_key}.")
            seen_pairs.add(pair_key)

            sys_name = mapping[cid][opt_lbl]
            gate = (row.get("legality_gate") or "").strip().upper()
            if gate not in {"PASS", "FAIL"}:
                raise ValueError(f"legality_gate không hợp lệ ở {cid}/{opt_lbl}: {gate!r}.")

            auto_info = auto_gates.get(cid, {}).get(opt_lbl)
            if auto_info and gate != auto_info.get("auto_gate"):
                audit_overrides.append(
                    {
                        "case_id": cid,
                        "option": opt_lbl,
                        "system": sys_name,
                        "type": "legality_gate_override",
                        "auto_gate": auto_info.get("auto_gate"),
                        "grader_gate": gate,
                        "auto_violations": auto_info.get("violations", []),
                        "grader_notes": (row.get("grader_notes") or "").strip(),
                    }
                )

            raw_crit: dict[str, float] = {}
            crit_scores: dict[str, float] = {}
            for k in CRITERIA_KEYS:
                raw_str = (row.get(k) or "").strip()
                if raw_str == "":
                    raise ValueError(f"Chấm điểm chưa hoàn tất: thiếu '{k}' ở {cid}/{opt_lbl}.")
                val = float(raw_str)
                if not math.isfinite(val) or not (0.0 <= val <= 2.0):
                    raise ValueError(f"Điểm tiêu chí {k} ở {cid}/{opt_lbl} phải hữu hạn trong [0, 2].")
                raw_crit[k] = val
                crit_scores[k] = val if gate == "PASS" else 0.0

            if gate == "FAIL" and any(v > 0.0 for v in raw_crit.values()):
                audit_overrides.append(
                    {
                        "case_id": cid,
                        "option": opt_lbl,
                        "system": sys_name,
                        "type": "nonzero_score_on_fail_locked_to_zero",
                        "raw_criteria": raw_crit,
                    }
                )

            total = sum(crit_scores.values()) if gate == "PASS" else 0.0
            by_case.setdefault(cid, {})[sys_name] = {
                "category": (row.get("category") or "").strip(),
                "gate": gate,
                "criteria": crit_scores,
                "total": total,
            }

    missing_pairs = sorted(expected_pairs - seen_pairs)
    if missing_pairs:
        raise ValueError(
            f"Từ chối tổng hợp kết quả chính thức vì thiếu {len(missing_pairs)} hàng chấm điểm: {missing_pairs[:5]}."
        )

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
        "knowledge_sha": key_data.get("knowledge_sha"),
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
        "audit_overrides_count": len(audit_overrides),
        "audit_overrides": audit_overrides,
    }
    if out_report_path is not None:
        out_report_path.parent.mkdir(parents=True, exist_ok=True)
        out_report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report
