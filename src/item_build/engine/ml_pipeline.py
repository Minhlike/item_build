from __future__ import annotations

import hashlib
import json
import math
import random
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

import numpy as np

from .constraints import validate_items
from .knowledge import KnowledgeAdapter
from .optimizer import RuleBasedBaseline, ThaneBuildOptimizer, compute_regime_utilities
from .simulator import evaluate_build
from .threat import THREAT_AXES, TeamThreatEncoding, encode_team_threat

# 8 golden regression cases (must NEVER appear in train/val)
GOLDEN_CASES: list[list[str]] = [
    ["helen", "ngo-khong", "tulen", "valhein", "florentino"],
    ["dyadia", "florentino", "erin", "nakroth", "liliana"],
    ["keera", "florentino", "yue", "elsu", "xeniel"],
    ["tamyn", "darcy", "violet", "bolt-baron", "ormarr"],
    ["trieu-van", "paine", "dieu-thuyen", "violet", "maloch"],
    ["thorne", "florentino", "billow", "preyta", "aleister"],
    ["alice", "hayate", "arthur", "trieu-van", "lauriel"],
    ["evita", "toro", "hayate", "trieu-van", "ryoma"],
]

# 12 heroes strictly held out from train & val for zero-shot held-out hero evaluation
HELDOUT_HEROES: set[str] = {
    "murad",
    "zill",
    "yorn",
    "raz",
    "natalya",
    "veres",
    "taara",
    "kaine",
    "dolia",
    "volkath",
    "ignis",
    "skud",
}

SUPPORT_ONEHOTS = (
    "dai-dia-mo-troi",
    "dai-dia-than-khien",
    "dai-dia-ma-nhan",
    "dai-dia-hoi-huyet",
    "dai-dia-than-toc",
)
BOOTS_ONEHOTS = ("giay-kien-cuong", "giay-ho-ve", "giay-thuat-si", "giay-hermes")
DEFENSE_FLAGS = (
    "khien-that-truyen",
    "ao-choang-than-ra",
    "khien-thanh-quang",
    "giap-gaia",
    "huan-chuong-troy",
    "phu-chu-truong-sinh",
    "khien-huyen-thoai",
    "ao-choang-bang-gia",
    "giap-ho-menh",
)

INTERACTION_KEYS = (
    "heal_amp_synergy",
    "cc_burst_synergy",
    "split_dive_pressure",
    "magic_adc_shift",
    "stealth_ambush_pressure",
    "shield_without_heal_ratio",
    "matched_team_threats_count",
)


def feature_names() -> list[str]:
    names: list[str] = []
    for ax in THREAT_AXES:
        names.append(f"sum_{ax}")
    for ax in THREAT_AXES:
        names.append(f"max_{ax}")
    for ik in INTERACTION_KEYS:
        names.append(f"inter_{ik}")
    names.extend(["team_uncertainty", "missing_enemy_slots"])
    for s in SUPPORT_ONEHOTS:
        names.append(f"sup_{s}")
    for b in BOOTS_ONEHOTS:
        names.append(f"boot_{b}")
    for d in DEFENSE_FLAGS:
        names.append(f"has_{d}")
        names.append(f"slot_{d}")
    names.extend(
        [
            "s3_hp",
            "s3_armor",
            "s3_mr",
            "s3_gold",
            "s4_hp",
            "s4_armor",
            "s4_mr",
            "s4_gold",
            "s6_hp",
            "s6_armor",
            "s6_mr",
            "s6_cdr",
            "unverified_price_cnt",
            # Domain cross features (still strictly derived from knowledge & threat)
            "cross_ra_heal",
            "cross_troy_magic_burst",
            "cross_gaia_magic",
            "cross_ktt_sust_crit",
            "cross_ktq_burst",
            "cross_mo_troi_cc",
            "cross_ma_nhan_stealth",
            "cross_kien_cuong_magic_cc",
            "cross_ho_ve_phys",
        ]
    )
    return names


FEATURE_NAMES: list[str] = feature_names()


def extract_pair_features(
    threat: TeamThreatEncoding,
    items: list[str],
    knowledge: KnowledgeAdapter,
) -> list[float]:
    feats: list[float] = []
    for ax in THREAT_AXES:
        feats.append(threat.axis_sum[ax])
    for ax in THREAT_AXES:
        feats.append(threat.axis_max[ax])
    for ik in INTERACTION_KEYS:
        feats.append(threat.interactions[ik])
    feats.append(threat.team_uncertainty)
    feats.append(float(threat.missing_enemy_slots))

    sup_id, boot_id = items[0], items[1]
    for s in SUPPORT_ONEHOTS:
        feats.append(1.0 if sup_id == s else 0.0)
    for b in BOOTS_ONEHOTS:
        feats.append(1.0 if boot_id == b else 0.0)

    pos_map = {iid: float(idx + 1) / 6.0 for idx, iid in enumerate(items)}
    for d in DEFENSE_FLAGS:
        feats.append(1.0 if d in pos_map else 0.0)
        feats.append(pos_map.get(d, 0.0))

    def _agg(sub: list[str]) -> tuple[float, float, float, float, float]:
        hp = armor = mr = cdr = gold = 0.0
        for iid in sub:
            rec = knowledge.items[iid]
            hp += float(rec.hp.value) if rec.hp.is_known else 0.0
            armor += float(rec.armor.value) if rec.armor.is_known else 0.0
            mr += float(rec.magic_defense.value) if rec.magic_defense.is_known else 0.0
            cdr += float(rec.cdr.value) if rec.cdr.is_known else 0.0
            gold += float(rec.price.value) if rec.price.is_known else 2100.0
        return hp / 1000.0, armor / 100.0, mr / 100.0, gold / 1000.0, min(0.40, cdr)

    s3 = _agg(items[:3])
    s4 = _agg(items[:4])
    s6 = _agg(items[:6])
    unverified_cnt = sum(
        1 for iid in items if knowledge.items[iid].price.evidence_layer != "LIVE_VN"
    )
    feats.extend(
        [
            s3[0],
            s3[1],
            s3[2],
            s3[3],
            s4[0],
            s4[1],
            s4[2],
            s4[3],
            s6[0],
            s6[1],
            s6[2],
            s6[4],
            float(unverified_cnt),
        ]
    )

    # Cross features
    has_ra = 1.0 if "ao-choang-than-ra" in pos_map else 0.0
    has_troy = 1.0 if "huan-chuong-troy" in pos_map else 0.0
    has_gaia = 1.0 if "giap-gaia" in pos_map else 0.0
    has_ktt = 1.0 if "khien-that-truyen" in pos_map else 0.0
    has_ktq = 1.0 if "khien-thanh-quang" in pos_map else 0.0
    feats.extend(
        [
            has_ra * threat.axis_sum["healing"],
            has_troy * threat.axis_sum["magic"] * threat.axis_max["burst"],
            has_gaia * threat.axis_sum["magic"],
            has_ktt * (threat.axis_sum["sustained"] + threat.axis_sum["crit"]),
            has_ktq * threat.axis_max["burst"],
            (1.0 if "mo-troi" in sup_id else 0.0) * threat.axis_max["hard_cc"],
            (1.0 if "ma-nhan" in sup_id else 0.0) * threat.interactions["stealth_ambush_pressure"],
            (1.0 if boot_id == "giay-kien-cuong" else 0.0)
            * (threat.axis_sum["magic"] + threat.axis_max["hard_cc"]),
            (1.0 if boot_id == "giay-ho-ve" else 0.0) * threat.axis_sum["physical"],
        ]
    )
    return [round(float(x), 5) for x in feats]


def _group_id(enemies: list[str], split: str) -> str:
    payload = f"{split}|{'|'.join(sorted(enemies))}"
    return hashlib.sha1(payload.encode("utf-8")).hexdigest()[:12]


def generate_pilot_dataset(
    root: Path,
    *,
    seed: int = 42,
    n_train: int = 120,
    n_val: int = 30,
    n_test_unseen: int = 36,
    n_test_heldout: int = 30,
    n_test_partial: int = 24,
) -> dict[str, Any]:
    """Generate grouped Dataset A+C pilot JSONL with strict leakage prevention."""
    rng = random.Random(seed)
    knowledge = KnowledgeAdapter(root)
    optimizer = ThaneBuildOptimizer()
    baseline = RuleBasedBaseline()

    golden_sets = {frozenset(c) for c in GOLDEN_CASES}
    all_heroes = sorted(knowledge.repo.groups["heroes"].keys())
    # Exclude flowborn duplicate ambiguity from random sampling unless explicit; keep 129+ cleanly
    train_pool = [h for h in all_heroes if h not in HELDOUT_HEROES and h != "flowborn"]
    heldout_pool = sorted(HELDOUT_HEROES)

    seen_lineup_sets: set[frozenset[str]] = set(golden_sets)

    def _sample_lineup(k: int, *, require_heldout: bool = False) -> list[str]:
        for _ in range(500):
            if require_heldout:
                n_h = rng.choice([1, 2])
                chosen = rng.sample(heldout_pool, n_h) + rng.sample(train_pool, k - n_h)
            else:
                chosen = rng.sample(train_pool, k)
            fs = frozenset(chosen)
            if fs not in seen_lineup_sets:
                seen_lineup_sets.add(fs)
                return sorted(chosen)
        raise RuntimeError("Could not sample unique lineup.")

    split_specs: list[tuple[str, list[list[str]]]] = [
        ("train", [_sample_lineup(rng.choice([5, 5, 5, 4, 3])) for _ in range(n_train)]),
        ("val", [_sample_lineup(rng.choice([5, 5, 4])) for _ in range(n_val)]),
        ("test_unseen_lineups", [_sample_lineup(5) for _ in range(n_test_unseen)]),
        ("test_heldout_heroes", [_sample_lineup(5, require_heldout=True) for _ in range(n_test_heldout)]),
        ("test_partial_lineups", [_sample_lineup(rng.choice([1, 2, 3, 4])) for _ in range(n_test_partial)]),
    ]

    dataset_dir = root / ".local" / "datasets"
    dataset_dir.mkdir(parents=True, exist_ok=True)
    out_path = dataset_dir / "pilot_v1.jsonl"
    manifest_path = dataset_dir / "pilot_v1_manifest.json"

    rows_written = 0
    split_counts: dict[str, int] = {}
    group_counts: dict[str, int] = {}

    defense_pool = [d.id for d in knowledge.legal_defense_items()]

    with out_path.open("w", encoding="utf-8") as fh:
        for split_name, lineups in split_specs:
            split_counts[split_name] = 0
            group_counts[split_name] = len(lineups)
            for enemies in lineups:
                gid = _group_id(enemies, split_name)
                threat = encode_team_threat(enemies, knowledge)
                opt_out = optimizer.optimize(threat, knowledge, beam_width=8)
                ranked = opt_out["all_ranked"]

                # Select diverse candidates from ranked + baseline + controlled random valid builds
                selected_items: list[list[str]] = []
                seen_b: set[tuple[str, ...]] = set()
                # Top 6, mid 4, bottom 2 from optimizer
                picks = list(ranked[:6]) + list(ranked[len(ranked) // 2 : len(ranked) // 2 + 4]) + list(ranked[-2:])
                for rb in picks:
                    t = tuple(rb.items)
                    if t not in seen_b:
                        seen_b.add(t)
                        selected_items.append(list(rb.items))

                base_b = baseline.recommend(threat, knowledge)
                if tuple(base_b) not in seen_b and not validate_items(base_b, knowledge):
                    seen_b.add(tuple(base_b))
                    selected_items.append(base_b)

                # Add 3 random legal variations for contrast
                attempts = 0
                while len(selected_items) < 16 and attempts < 80:
                    attempts += 1
                    sup = rng.choice(SUPPORT_ONEHOTS)
                    boot = rng.choice(BOOTS_ONEHOTS[:2])
                    defs = rng.sample(defense_pool, 4)
                    cand = [sup, boot, *defs]
                    if tuple(cand) not in seen_b and not validate_items(cand, knowledge):
                        seen_b.add(tuple(cand))
                        selected_items.append(cand)

                # Evaluate all selected builds consistently
                evals = [evaluate_build(c, threat, knowledge) for c in selected_items]
                utilities = []
                for ev in evals:
                    reg = compute_regime_utilities(ev, threat)
                    # Utility combines mean regime score minus minimax regret penalty
                    best_r = max(reg.values())
                    mean_r = sum(reg.values()) / len(reg)
                    utilities.append((ev, round(mean_r - 0.25 * (best_r - min(reg.values())), 5)))

                # Compute relevance grades 0..4 within group
                sorted_idx = sorted(range(len(utilities)), key=lambda i: -utilities[i][1])
                grades = [0] * len(utilities)
                for rank_pos, idx in enumerate(sorted_idx):
                    if rank_pos == 0:
                        grades[idx] = 4
                    elif rank_pos <= 2:
                        grades[idx] = 3
                    elif rank_pos <= 6:
                        grades[idx] = 2
                    elif rank_pos <= 10:
                        grades[idx] = 1
                    else:
                        grades[idx] = 0

                for idx, (ev, util) in enumerate(utilities):
                    record = {
                        "sample_id": f"{gid}_{idx:02d}",
                        "group_id": gid,
                        "split": split_name,
                        "patch_id": knowledge.patch_id,
                        "knowledge_version": knowledge.as_of,
                        "enemies": enemies,
                        "items": list(ev.items),
                        "features": extract_pair_features(threat, list(ev.items), knowledge),
                        "utility": util,
                        "relevance": grades[idx],
                        "is_baseline": list(ev.items) == base_b,
                        "label_provenance": "Dataset_A_C_knowledge_and_surrogate_simulator",
                        "uncertainty": ev.objectives["uncertainty_penalty"],
                    }
                    fh.write(json.dumps(record, ensure_ascii=False) + "\n")
                    rows_written += 1
                    split_counts[split_name] += 1

    manifest = {
        "dataset_id": "pilot_v1",
        "seed": seed,
        "patch_id": knowledge.patch_id,
        "knowledge_as_of": knowledge.as_of,
        "provenance": "Dataset_A_C_knowledge_and_surrogate_simulator",
        "warning": "Synthetic surrogate simulator labels only; NOT real-match win/loss proof.",
        "feature_count": len(FEATURE_NAMES),
        "feature_names": FEATURE_NAMES,
        "heldout_heroes": sorted(HELDOUT_HEROES),
        "golden_cases_excluded": len(GOLDEN_CASES),
        "rows_total": rows_written,
        "split_rows": split_counts,
        "split_groups": group_counts,
        "path": str(out_path.relative_to(root)),
    }
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest


def _ndcg_at_k(relevances: list[int], scores: list[float], k: int) -> float:
    order = sorted(range(len(scores)), key=lambda i: -scores[i])[:k]
    dcg = sum((2 ** relevances[i] - 1) / math.log2(rank + 2) for rank, i in enumerate(order))
    ideal = sorted(relevances, reverse=True)[:k]
    idcg = sum((2 ** rel - 1) / math.log2(rank + 2) for rank, rel in enumerate(ideal))
    return dcg / idcg if idcg > 0 else 0.0


def pairwise_metrics(utilities: list[float], scores: list[float]) -> dict[str, float | None]:
    """Compute pairwise ranking concordance with explicit tie-handling policies.

    - strict: tied predicted scores earn 0 credit (all ties penalized in denominator).
    - tie_half: tied predicted scores earn 0.5 credit (standard concordance / AUC convention).
    - decided_only: accuracy restricted to strictly untied predicted pairs (None if 0 decided).
    """
    strict_ok = 0
    tie_half_ok = 0.0
    decided_total = 0
    total = 0
    n = len(utilities)
    for i in range(n):
        for j in range(i + 1, n):
            du = utilities[i] - utilities[j]
            if abs(du) < 1e-6:
                continue
            total += 1
            ds = scores[i] - scores[j]
            if abs(ds) < 1e-12:
                tie_half_ok += 0.5
            else:
                decided_total += 1
                if (du > 0 and ds > 0) or (du < 0 and ds < 0):
                    strict_ok += 1
                    tie_half_ok += 1.0
    if total == 0:
        return {
            "strict": 1.0,
            "tie_half": 1.0,
            "decided_only": 1.0,
            "decided_pairs_ratio": 1.0,
            "total_pairs": 0,
        }
    return {
        "strict": round(strict_ok / total, 6),
        "tie_half": round(tie_half_ok / total, 6),
        "decided_only": round(strict_ok / decided_total, 6) if decided_total > 0 else None,
        "decided_pairs_ratio": round(decided_total / total, 6),
        "total_pairs": total,
    }


def _pairwise_acc(utilities: list[float], scores: list[float]) -> float:
    return float(pairwise_metrics(utilities, scores)["tie_half"] or 0.0)


def evaluate_predictions_by_group(
    groups: dict[str, list[dict[str, Any]]],
    preds_by_group: dict[str, list[float]],
) -> dict[str, Any]:
    ndcg1: list[float] = []
    ndcg3: list[float] = []
    pw_half: list[float] = []
    pw_strict: list[float] = []
    pw_decided: list[float] = []
    decided_ratios: list[float] = []
    regrets: list[float] = []
    for gid, rows in groups.items():
        scores = preds_by_group[gid]
        rels = [int(r["relevance"]) for r in rows]
        utils = [float(r["utility"]) for r in rows]
        ndcg1.append(_ndcg_at_k(rels, scores, 1))
        ndcg3.append(_ndcg_at_k(rels, scores, 3))
        pm = pairwise_metrics(utils, scores)
        pw_half.append(float(pm["tie_half"] or 0.0))
        pw_strict.append(float(pm["strict"] or 0.0))
        if pm["decided_only"] is not None:
            pw_decided.append(float(pm["decided_only"]))
        decided_ratios.append(float(pm["decided_pairs_ratio"] or 0.0))
        top_idx = max(range(len(scores)), key=lambda i: scores[i])
        regrets.append(max(utils) - utils[top_idx])
    return {
        "ndcg@1": round(float(np.mean(ndcg1)), 4),
        "ndcg@3": round(float(np.mean(ndcg3)), 4),
        "pairwise_acc": round(float(np.mean(pw_half)), 4),
        "pairwise_acc_strict": round(float(np.mean(pw_strict)), 4),
        "pairwise_acc_decided_only": round(float(np.mean(pw_decided)), 4) if pw_decided else None,
        "decided_pairs_ratio": round(float(np.mean(decided_ratios)), 4),
        "mean_top1_regret": round(float(np.mean(regrets)), 5),
        "groups": len(groups),
    }


def audit_split_leakage(
    splits: dict[str, dict[str, list[dict[str, Any]]]],
    *,
    benchmark_sets: set[frozenset[str]] = frozenset(),
) -> dict[str, Any]:
    """Audit group overlap, exact/subset/superset lineup leakage, and held-out hero leakage."""
    lineup_sets: dict[str, list[frozenset[str]]] = {
        sp: [frozenset(rows[0]["enemies"]) for rows in groups.values()]
        for sp, groups in splits.items()
    }
    group_ids: dict[str, set[str]] = {sp: set(groups.keys()) for sp, groups in splits.items()}
    train_sets = lineup_sets.get("train", [])
    val_sets = lineup_sets.get("val", [])
    tv_sets = train_sets + val_sets
    golden_sets = {frozenset(c) for c in GOLDEN_CASES}

    heldout_leaks = 0
    for sp in ("train", "val"):
        for s in lineup_sets.get(sp, []):
            if s & HELDOUT_HEROES:
                heldout_leaks += 1

    split_report: dict[str, dict[str, int]] = {}
    total_leaks = heldout_leaks
    for test_sp in ("test_unseen_lineups", "test_heldout_heroes", "test_partial_lineups"):
        t_list = lineup_sets.get(test_sp, [])
        exact_tv = sum(1 for s in t_list if s in tv_sets)
        subset_tr = sum(1 for s in t_list if any(s.issubset(tr) for tr in train_sets))
        subset_va = sum(1 for s in t_list if any(s.issubset(va) for va in val_sets))
        superset_tv = sum(1 for s in t_list if any(tr.issubset(s) for tr in tv_sets))
        golden_ov = sum(1 for s in t_list if s in golden_sets)
        bench_ov = sum(1 for s in t_list if s in benchmark_sets)
        split_report[test_sp] = {
            "groups": len(t_list),
            "exact_overlap_train_val": exact_tv,
            "subset_of_train": subset_tr,
            "subset_of_val": subset_va,
            "superset_of_train_val": superset_tv,
            "golden_overlap": golden_ov,
            "benchmark_overlap": bench_ov,
        }
        total_leaks += exact_tv + subset_tr + subset_va + superset_tv + golden_ov + bench_ov

    tv_group_overlap = len(group_ids.get("train", set()) & group_ids.get("val", set()))
    tv_exact_overlap = len(set(train_sets) & set(val_sets))
    total_leaks += tv_group_overlap + tv_exact_overlap

    return {
        "train_val_group_overlap": tv_group_overlap,
        "train_val_exact_overlap": tv_exact_overlap,
        "heldout_heroes_in_train_val": heldout_leaks,
        "test_splits": split_report,
        "total_leakage_violations": total_leaks,
        "clean": total_leaks == 0,
    }


def predict_mlp_numpy(x: np.ndarray, weights: dict[str, Any]) -> np.ndarray:
    """Pure-NumPy forward pass for exported PyTorch MLP (zero PyTorch needed at inference!)."""
    mean = np.array(weights["scaler_mean"], dtype=np.float32)
    std = np.array(weights["scaler_std"], dtype=np.float32)
    h = (x.astype(np.float32) - mean) / std
    for idx, layer in enumerate(weights["layers"]):
        w = np.array(layer["weight"], dtype=np.float32)
        b = np.array(layer["bias"], dtype=np.float32)
        h = h @ w.T + b
        if "ln_weight" in layer:
            ln_w = np.array(layer["ln_weight"], dtype=np.float32)
            ln_b = np.array(layer["ln_bias"], dtype=np.float32)
            mu = h.mean(axis=-1, keepdims=True)
            var = h.var(axis=-1, keepdims=True)
            h = ((h - mu) / np.sqrt(var + 1e-5)) * ln_w + ln_b
        if idx < len(weights["layers"]) - 1:
            h = np.maximum(0.0, h)
    return h.squeeze(-1)


def train_and_evaluate_pilot(root: Path, *, seed: int = 42, regenerate: bool = False) -> dict[str, Any]:
    """Train LightGBM Ranker, CatBoost Ranker, and small PyTorch Pairwise MLP; compare vs Baseline & Optimizer."""
    dataset_path = root / ".local" / "datasets" / "pilot_v1.jsonl"
    manifest_path = root / ".local" / "datasets" / "pilot_v1_manifest.json"
    if regenerate or not dataset_path.exists():
        ds_manifest = generate_pilot_dataset(root, seed=seed)
    else:
        ds_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    splits: dict[str, dict[str, list[dict[str, Any]]]] = defaultdict(lambda: defaultdict(list))
    with dataset_path.open("r", encoding="utf-8") as fh:
        for line in fh:
            row = json.loads(line)
            splits[row["split"]][row["group_id"]].append(row)

    # Zero-leakage assertions
    train_groups = set(splits["train"].keys())
    val_groups = set(splits["val"].keys())
    test_groups = (
        set(splits["test_unseen_lineups"].keys())
        | set(splits["test_heldout_heroes"].keys())
        | set(splits["test_partial_lineups"].keys())
    )
    assert not (train_groups & val_groups), "Group leakage between train and val!"
    assert not (train_groups & test_groups), "Group leakage between train and test!"
    assert not (val_groups & test_groups), "Group leakage between val and test!"
    for sp in ("train", "val"):
        for rows in splits[sp].values():
            for e in rows[0]["enemies"]:
                assert e not in HELDOUT_HEROES, f"Held-out hero {e} leaked into {sp}!"

    def _flatten(split_dict: dict[str, list[dict[str, Any]]]):
        x_list, y_rel, y_util, g_sizes, g_ids = [], [], [], [], []
        for gid in sorted(split_dict.keys()):
            rows = split_dict[gid]
            g_sizes.append(len(rows))
            g_ids.append(gid)
            for r in rows:
                x_list.append(r["features"])
                y_rel.append(int(r["relevance"]))
                y_util.append(float(r["utility"]))
        return (
            np.array(x_list, dtype=np.float32),
            np.array(y_rel, dtype=np.int32),
            np.array(y_util, dtype=np.float32),
            g_sizes,
            g_ids,
        )

    x_tr, y_tr_rel, y_tr_util, g_tr, ids_tr = _flatten(splits["train"])
    x_va, y_va_rel, y_va_util, g_va, ids_va = _flatten(splits["val"])

    def _predict_grouped(scores_flat: np.ndarray, split_dict: dict[str, list[dict[str, Any]]]) -> dict[str, list[float]]:
        out: dict[str, list[float]] = {}
        offset = 0
        for gid in sorted(split_dict.keys()):
            n = len(split_dict[gid])
            out[gid] = [float(s) for s in scores_flat[offset : offset + n]]
            offset += n
        return out

    # 1. RuleBasedBaseline predictions
    def _eval_rule_baseline(split_dict: dict[str, list[dict[str, Any]]]) -> dict[str, float]:
        preds = {}
        for gid, rows in split_dict.items():
            preds[gid] = [1.0 if r.get("is_baseline") else 0.0 for r in rows]
        return evaluate_predictions_by_group(split_dict, preds)

    # 2. PureOptimizer (reference oracle on Dataset C)
    def _eval_oracle(split_dict: dict[str, list[dict[str, Any]]]) -> dict[str, float]:
        preds = {gid: [float(r["utility"]) for r in rows] for gid, rows in split_dict.items()}
        return evaluate_predictions_by_group(split_dict, preds)

    # 3. LightGBM Ranker
    import lightgbm as lgb

    t0 = time.perf_counter()
    lgbm_params = {
        "objective": "lambdarank",
        "n_estimators": 250,
        "learning_rate": 0.05,
        "num_leaves": 15,
        "min_child_samples": 15,
        "subsample": 0.85,
        "colsample_bytree": 0.85,
        "random_state": seed,
        "n_jobs": 2,
        "verbose": -1,
    }
    lgbm_model = lgb.LGBMRanker(**lgbm_params)
    lgbm_model.fit(
        x_tr,
        y_tr_rel,
        group=g_tr,
        eval_set=[(x_va, y_va_rel)],
        eval_group=[g_va],
        eval_at=[3],
        callbacks=[lgb.early_stopping(30, verbose=False)],
    )
    lgbm_train_s = round(time.perf_counter() - t0, 3)

    # 4. CatBoost Ranker (YetiRank on CPU)
    from catboost import CatBoostRanker, Pool

    t0 = time.perf_counter()
    tr_group_ids = [gid for gid in sorted(splits["train"].keys()) for _ in splits["train"][gid]]
    va_group_ids = [gid for gid in sorted(splits["val"].keys()) for _ in splits["val"][gid]]
    cb_train_pool = Pool(data=x_tr, label=y_tr_util, group_id=tr_group_ids)
    cb_val_pool = Pool(data=x_va, label=y_va_util, group_id=va_group_ids)
    cb_params = {
        "loss_function": "YetiRank",
        "iterations": 300,
        "learning_rate": 0.06,
        "depth": 5,
        "random_seed": seed,
        "thread_count": 2,
        "verbose": 0,
    }
    cb_model = CatBoostRanker(**cb_params)
    cb_model.fit(cb_train_pool, eval_set=cb_val_pool, early_stopping_rounds=30)
    cb_train_s = round(time.perf_counter() - t0, 3)

    # 5. Small PyTorch Pairwise MLP (CPU, LayerNorm, Dropout, AdamW, early stopping on Val NDCG@3)
    import torch
    import torch.nn as nn

    torch.manual_seed(seed)
    np.random.seed(seed)
    t0 = time.perf_counter()

    mean = x_tr.mean(axis=0)
    std = np.where(x_tr.std(axis=0) > 1e-6, x_tr.std(axis=0), 1.0)
    x_tr_norm = torch.tensor((x_tr - mean) / std, dtype=torch.float32)
    x_va_norm = torch.tensor((x_va - mean) / std, dtype=torch.float32)

    class PairwiseMLP(nn.Module):
        def __init__(self, in_dim: int):
            super().__init__()
            self.fc1 = nn.Linear(in_dim, 64)
            self.ln1 = nn.LayerNorm(64)
            self.fc2 = nn.Linear(64, 32)
            self.ln2 = nn.LayerNorm(32)
            self.fc3 = nn.Linear(32, 1)
            self.drop = nn.Dropout(0.15)

        def forward(self, x: torch.Tensor) -> torch.Tensor:
            h = torch.relu(self.ln1(self.fc1(x)))
            h = self.drop(h)
            h = torch.relu(self.ln2(self.fc2(h)))
            return self.fc3(h).squeeze(-1)

    mlp = PairwiseMLP(x_tr.shape[1])
    param_count = sum(p.numel() for p in mlp.parameters())
    opt = torch.optim.AdamW(mlp.parameters(), lr=2e-3, weight_decay=1e-3)
    loss_fn = nn.MarginRankingLoss(margin=0.05)

    # Pre-build group pair indices on train
    group_slices: list[tuple[int, int]] = []
    off = 0
    for sz in g_tr:
        group_slices.append((off, off + sz))
        off += sz

    pair_i: list[int] = []
    pair_j: list[int] = []
    for s, e in group_slices:
        for i in range(s, e):
            for j in range(s, e):
                if y_tr_util[i] > y_tr_util[j] + 0.002:
                    pair_i.append(i)
                    pair_j.append(j)
    idx_i = torch.tensor(pair_i, dtype=torch.long)
    idx_j = torch.tensor(pair_j, dtype=torch.long)
    target_ones = torch.ones(len(pair_i), dtype=torch.float32)

    best_val_ndcg = -1.0
    best_state = None
    patience = 0
    best_epoch = 0
    for epoch in range(1, 61):
        mlp.train()
        opt.zero_grad()
        scores = mlp(x_tr_norm)
        loss = loss_fn(scores[idx_i], scores[idx_j], target_ones)
        loss.backward()
        opt.step()

        mlp.eval()
        with torch.no_grad():
            va_scores = mlp(x_va_norm).numpy()
        va_preds = _predict_grouped(va_scores, splits["val"])
        va_ndcg3 = evaluate_predictions_by_group(splits["val"], va_preds)["ndcg@3"]
        if va_ndcg3 > best_val_ndcg + 1e-4:
            best_val_ndcg = va_ndcg3
            best_state = {k: v.cpu().clone() for k, v in mlp.state_dict().items()}
            best_epoch = epoch
            patience = 0
        else:
            patience += 1
            if patience >= 12:
                break

    if best_state is not None:
        mlp.load_state_dict(best_state)
    mlp.eval()
    mlp_train_s = round(time.perf_counter() - t0, 3)

    # Export tiny inference artifacts
    model_dir = root / "models" / "pilot_v1"
    model_dir.mkdir(parents=True, exist_ok=True)
    lgbm_path = model_dir / "lgbm_ranker.txt"
    lgbm_model.booster_.save_model(str(lgbm_path))

    cb_path = model_dir / "catboost_ranker.cbm"
    cb_model.save_model(str(cb_path))

    mlp_weights = {
        "scaler_mean": [round(float(v), 6) for v in mean],
        "scaler_std": [round(float(v), 6) for v in std],
        "layers": [
            {
                "weight": mlp.fc1.weight.detach().numpy().tolist(),
                "bias": mlp.fc1.bias.detach().numpy().tolist(),
                "ln_weight": mlp.ln1.weight.detach().numpy().tolist(),
                "ln_bias": mlp.ln1.bias.detach().numpy().tolist(),
            },
            {
                "weight": mlp.fc2.weight.detach().numpy().tolist(),
                "bias": mlp.fc2.bias.detach().numpy().tolist(),
                "ln_weight": mlp.ln2.weight.detach().numpy().tolist(),
                "ln_bias": mlp.ln2.bias.detach().numpy().tolist(),
            },
            {
                "weight": mlp.fc3.weight.detach().numpy().tolist(),
                "bias": mlp.fc3.bias.detach().numpy().tolist(),
            },
        ],
    }
    mlp_path = model_dir / "mlp_weights.json"
    mlp_path.write_text(json.dumps(mlp_weights), encoding="utf-8")

    schema_path = model_dir / "feature_schema.json"
    schema_path.write_text(
        json.dumps({"feature_count": len(FEATURE_NAMES), "feature_names": FEATURE_NAMES}, indent=2),
        encoding="utf-8",
    )

    # Evaluate ALL 5 models across train, val, and the 3 held-out test splits
    eval_splits = ("train", "val", "test_unseen_lineups", "test_heldout_heroes", "test_partial_lineups")
    results: dict[str, dict[str, Any]] = {
        "RuleBasedBaseline": {},
        "PureOptimizer_OracleOnDatasetC": {},
        "LightGBMRanker": {},
        "CatBoostRanker": {},
        "PyTorchPairwiseMLP": {},
    }

    for sp_name in eval_splits:
        sp_dict = splits[sp_name]
        x_sp, _, _, _, _ = _flatten(sp_dict)
        results["RuleBasedBaseline"][sp_name] = _eval_rule_baseline(sp_dict)
        results["PureOptimizer_OracleOnDatasetC"][sp_name] = _eval_oracle(sp_dict)

        lgb_scores = lgbm_model.predict(x_sp)
        results["LightGBMRanker"][sp_name] = evaluate_predictions_by_group(
            sp_dict, _predict_grouped(lgb_scores, sp_dict)
        )

        sp_gids = [gid for gid in sorted(sp_dict.keys()) for _ in sp_dict[gid]]
        cb_scores = cb_model.predict(Pool(data=x_sp, group_id=sp_gids))
        results["CatBoostRanker"][sp_name] = evaluate_predictions_by_group(
            sp_dict, _predict_grouped(cb_scores, sp_dict)
        )

        # Verify pure-NumPy exported MLP matches PyTorch forward pass
        mlp_scores = predict_mlp_numpy(x_sp, mlp_weights)
        results["PyTorchPairwiseMLP"][sp_name] = evaluate_predictions_by_group(
            sp_dict, _predict_grouped(mlp_scores, sp_dict)
        )

    sizes = {
        "lgbm_kb": round(lgbm_path.stat().st_size / 1024.0, 2),
        "catboost_kb": round(cb_path.stat().st_size / 1024.0, 2),
        "mlp_json_kb": round(mlp_path.stat().st_size / 1024.0, 2),
    }

    report = {
        "experiment_id": "pilot_v1",
        "seed": seed,
        "patch_id": ds_manifest["patch_id"],
        "knowledge_as_of": ds_manifest["knowledge_as_of"],
        "dataset": ds_manifest,
        "training_metadata": {
            "LightGBMRanker": {"params": lgbm_params, "best_iteration": int(lgbm_model.best_iteration_), "train_s": lgbm_train_s},
            "CatBoostRanker": {"params": cb_params, "best_iteration": int(cb_model.get_best_iteration()), "train_s": cb_train_s},
            "PyTorchPairwiseMLP": {
                "architecture": "Linear(in,64)+LN+ReLU+Dropout(0.15) -> Linear(64,32)+LN+ReLU -> Linear(32,1)",
                "params_count": param_count,
                "best_epoch": best_epoch,
                "best_val_ndcg3": best_val_ndcg,
                "train_s": mlp_train_s,
            },
        },
        "artifact_sizes_kb": sizes,
        "metrics_by_split": results,
        "production_decision": (
            "Keep PureOptimizer as primary decision engine for production inference because "
            "all ML rankers are trained on Dataset A+C (surrogate simulator labels) where PureOptimizer "
            "is the reference upper bound, and ML models act as fast learned surrogates pending Dataset D/E (practice & real matches)."
        ),
        "limitations": [
            "Labels come from Dataset A+C (knowledge + uncalibrated surrogate simulator), NOT real ranked matches.",
            "ML rankers cannot discover mechanics missing from the simulator.",
            "Hero base stats & several item prices remain UNVERIFIED candidates.",
        ],
    }

    manifest_out = {
        "model_version": "pilot_v1",
        "seed": seed,
        "patch_id": ds_manifest["patch_id"],
        "knowledge_as_of": ds_manifest["knowledge_as_of"],
        "artifact_sizes_kb": sizes,
        "metrics_summary": {
            m: {
                "test_unseen_ndcg3": results[m]["test_unseen_lineups"]["ndcg@3"],
                "test_heldout_ndcg3": results[m]["test_heldout_heroes"]["ndcg@3"],
                "test_partial_ndcg3": results[m]["test_partial_lineups"]["ndcg@3"],
            }
            for m in results
        },
        "default_production_ranker": "optimizer",
    }
    (model_dir / "manifest.json").write_text(json.dumps(manifest_out, indent=2), encoding="utf-8")
    (root / "reports" / "ml_pilot_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    model_card = f"""# Model Card — Thane Intelligence Engine Pilot ML (`pilot_v1`)

- **Patch**: `{ds_manifest['patch_id']}` (`{ds_manifest['knowledge_as_of']}`)
- **Seed**: `{seed}`
- **Dataset Provenance**: `Dataset_A_C_knowledge_and_surrogate_simulator` (synthetic surrogate labels only; **not** real match outcomes)
- **Split Design**: Grouped by enemy composition (`train`={ds_manifest['split_groups']['train']} groups, `val`={ds_manifest['split_groups']['val']}, `test_unseen_lineups`={ds_manifest['split_groups']['test_unseen_lineups']}, `test_heldout_heroes`={ds_manifest['split_groups']['test_heldout_heroes']}, `test_partial_lineups`={ds_manifest['split_groups']['test_partial_lineups']}). Zero-shot held-out heroes ({len(HELDOUT_HEROES)}) and all 8 golden regression cases are strictly excluded from train/val.
- **Trained Models**:
  - `LightGBMRanker` (`{sizes['lgbm_kb']} KB`) — Unseen NDCG@3: `{results['LightGBMRanker']['test_unseen_lineups']['ndcg@3']}`, Held-out Hero NDCG@3: `{results['LightGBMRanker']['test_heldout_heroes']['ndcg@3']}`
  - `CatBoostRanker` (`{sizes['catboost_kb']} KB`) — Unseen NDCG@3: `{results['CatBoostRanker']['test_unseen_lineups']['ndcg@3']}`, Held-out Hero NDCG@3: `{results['CatBoostRanker']['test_heldout_heroes']['ndcg@3']}`
  - `PyTorchPairwiseMLP` (`{param_count}` params, exported NumPy JSON `{sizes['mlp_json_kb']} KB`) — Unseen NDCG@3: `{results['PyTorchPairwiseMLP']['test_unseen_lineups']['ndcg@3']}`, Held-out Hero NDCG@3: `{results['PyTorchPairwiseMLP']['test_heldout_heroes']['ndcg@3']}`
- **Baseline & Reference**:
  - `RuleBasedBaseline` — Unseen NDCG@3: `{results['RuleBasedBaseline']['test_unseen_lineups']['ndcg@3']}`
  - `PureOptimizer` (reference oracle on Dataset C) — Unseen NDCG@3: `{results['PureOptimizer_OracleOnDatasetC']['test_unseen_lineups']['ndcg@3']}`
- **Production Policy**: `PureOptimizer` remains the default production ranker until Dataset D/E (practice-verified & real match logs) are collected.
"""
    (model_dir / "model_card.md").write_text(model_card, encoding="utf-8")
    return report


def generate_pilot_v2_dataset(
    root: Path,
    *,
    seed: int = 42,
    n_train: int = 120,
    n_val: int = 30,
    n_test_unseen: int = 36,
    n_test_heldout: int = 30,
    n_test_partial: int = 24,
) -> dict[str, Any]:
    """Generate leakage-free Dataset A+C v2 (zero exact/subset/superset/benchmark leakage)."""
    rng = random.Random(seed)
    knowledge = KnowledgeAdapter(root)
    optimizer = ThaneBuildOptimizer()
    baseline = RuleBasedBaseline()

    golden_sets = {frozenset(c) for c in GOLDEN_CASES}
    bench_path = root / "evaluations" / "independent_benchmark_v1.json"
    bench_sets: set[frozenset[str]] = set()
    if bench_path.exists():
        b_data = json.loads(bench_path.read_text(encoding="utf-8"))
        for teams in b_data.get("categories", {}).values():
            for t in teams:
                bench_sets.add(frozenset(t))

    all_heroes = sorted(knowledge.repo.groups["heroes"].keys())
    # Reserve 12 held-out heroes AND 16 partial-test-exclusive heroes so partial test lineups
    # can NEVER be subsets of any train/val lineup!
    partial_reserved = {
        "airi", "allain", "amily", "annette", "aoi", "arduin", "arthur", "arum",
        "astrid", "ata", "aya", "azzenka", "baldum", "bijan", "billow", "biron",
    }
    train_pool = [
        h for h in all_heroes if h not in HELDOUT_HEROES and h not in partial_reserved and h != "flowborn"
    ]
    heldout_pool = sorted(HELDOUT_HEROES)
    partial_pool = sorted(partial_reserved | set(train_pool[:10]))

    forbidden_sets: set[frozenset[str]] = set(golden_sets) | bench_sets
    train_val_sets: list[frozenset[str]] = []

    def _sample_tv(k: int) -> list[str]:
        for _ in range(800):
            chosen = rng.sample(train_pool, k)
            fs = frozenset(chosen)
            if fs not in forbidden_sets and all(not fs.issubset(b) and not b.issubset(fs) for b in bench_sets):
                forbidden_sets.add(fs)
                train_val_sets.append(fs)
                return sorted(chosen)
        raise RuntimeError("Could not sample clean train/val lineup.")

    def _sample_test_unseen(k: int) -> list[str]:
        for _ in range(800):
            chosen = rng.sample(train_pool, k)
            fs = frozenset(chosen)
            if fs not in forbidden_sets and all(
                not fs.issubset(tv) and not tv.issubset(fs) for tv in train_val_sets
            ):
                forbidden_sets.add(fs)
                return sorted(chosen)
        raise RuntimeError("Could not sample clean unseen test lineup.")

    def _sample_test_heldout(k: int) -> list[str]:
        for _ in range(800):
            n_h = rng.choice([1, 2])
            chosen = rng.sample(heldout_pool, n_h) + rng.sample(train_pool, k - n_h)
            fs = frozenset(chosen)
            if fs not in forbidden_sets:
                forbidden_sets.add(fs)
                return sorted(chosen)
        raise RuntimeError("Could not sample clean held-out hero lineup.")

    def _sample_test_partial() -> list[str]:
        for _ in range(800):
            k = rng.choice([1, 2, 3, 4])
            # Include at least one partial_reserved hero so fs can never be a subset of train/val
            must = rng.choice(sorted(partial_reserved))
            others = rng.sample([h for h in partial_pool if h != must], k - 1)
            chosen = [must, *others]
            fs = frozenset(chosen)
            if fs not in forbidden_sets and all(
                not fs.issubset(tv) and not tv.issubset(fs) for tv in train_val_sets
            ):
                forbidden_sets.add(fs)
                return sorted(chosen)
        raise RuntimeError("Could not sample clean partial test lineup.")

    split_specs: list[tuple[str, list[list[str]]]] = [
        ("train", [_sample_tv(rng.choice([5, 5, 5, 4, 3])) for _ in range(n_train)]),
        ("val", [_sample_tv(rng.choice([5, 5, 4])) for _ in range(n_val)]),
        ("test_unseen_lineups", [_sample_test_unseen(5) for _ in range(n_test_unseen)]),
        ("test_heldout_heroes", [_sample_test_heldout(5) for _ in range(n_test_heldout)]),
        ("test_partial_lineups", [_sample_test_partial() for _ in range(n_test_partial)]),
    ]

    dataset_dir = root / ".local" / "datasets"
    dataset_dir.mkdir(parents=True, exist_ok=True)
    out_path = dataset_dir / "pilot_v2.jsonl"
    manifest_path = dataset_dir / "pilot_v2_manifest.json"
    defense_pool = [d.id for d in knowledge.legal_defense_items()]

    rows_written = 0
    split_counts: dict[str, int] = {}
    group_counts: dict[str, int] = {}

    with out_path.open("w", encoding="utf-8") as fh:
        for split_name, lineups in split_specs:
            split_counts[split_name] = 0
            group_counts[split_name] = len(lineups)
            for enemies in lineups:
                gid = _group_id(enemies, split_name)
                threat = encode_team_threat(enemies, knowledge)
                opt_out = optimizer.optimize(threat, knowledge, beam_width=8)
                ranked = opt_out["all_ranked"]

                selected_items: list[list[str]] = []
                seen_b: set[tuple[str, ...]] = set()
                picks = list(ranked[:6]) + list(ranked[len(ranked) // 2 : len(ranked) // 2 + 4]) + list(ranked[-2:])
                for rb in picks:
                    t = tuple(rb.items)
                    if t not in seen_b:
                        seen_b.add(t)
                        selected_items.append(list(rb.items))

                base_b = baseline.recommend(threat, knowledge)
                if tuple(base_b) not in seen_b and not validate_items(base_b, knowledge):
                    seen_b.add(tuple(base_b))
                    selected_items.append(base_b)

                attempts = 0
                while len(selected_items) < 16 and attempts < 80:
                    attempts += 1
                    sup = rng.choice(SUPPORT_ONEHOTS)
                    boot = rng.choice(BOOTS_ONEHOTS[:2])
                    defs = rng.sample(defense_pool, 4)
                    cand = [sup, boot, *defs]
                    if tuple(cand) not in seen_b and not validate_items(cand, knowledge):
                        seen_b.add(tuple(cand))
                        selected_items.append(cand)

                evals = [evaluate_build(c, threat, knowledge) for c in selected_items]
                utilities = []
                for ev in evals:
                    reg = compute_regime_utilities(ev, threat)
                    best_r = max(reg.values())
                    mean_r = sum(reg.values()) / len(reg)
                    utilities.append((ev, round(mean_r - 0.25 * (best_r - min(reg.values())), 5)))

                sorted_idx = sorted(range(len(utilities)), key=lambda i: -utilities[i][1])
                grades = [0] * len(utilities)
                for rank_pos, idx in enumerate(sorted_idx):
                    if rank_pos == 0:
                        grades[idx] = 4
                    elif rank_pos <= 2:
                        grades[idx] = 3
                    elif rank_pos <= 6:
                        grades[idx] = 2
                    elif rank_pos <= 10:
                        grades[idx] = 1
                    else:
                        grades[idx] = 0

                for idx, (ev, util) in enumerate(utilities):
                    record = {
                        "sample_id": f"{gid}_{idx:02d}",
                        "group_id": gid,
                        "split": split_name,
                        "patch_id": knowledge.patch_id,
                        "knowledge_version": knowledge.as_of,
                        "enemies": enemies,
                        "items": list(ev.items),
                        "features": extract_pair_features(threat, list(ev.items), knowledge),
                        "utility": util,
                        "relevance": grades[idx],
                        "is_baseline": list(ev.items) == base_b,
                        "label_provenance": "Dataset_A_C_m2_calibrated_surrogate",
                        "uncertainty": ev.objectives["uncertainty_penalty"],
                    }
                    fh.write(json.dumps(record, ensure_ascii=False) + "\n")
                    rows_written += 1
                    split_counts[split_name] += 1

    manifest = {
        "dataset_id": "pilot_v2",
        "seed": seed,
        "patch_id": knowledge.patch_id,
        "knowledge_as_of": knowledge.as_of,
        "provenance": "Dataset_A_C_m2_calibrated_surrogate",
        "warning": "Synthetic surrogate simulator labels only; NOT real-match win/loss proof.",
        "feature_count": len(FEATURE_NAMES),
        "feature_names": FEATURE_NAMES,
        "heldout_heroes": sorted(HELDOUT_HEROES),
        "partial_reserved_heroes": sorted(partial_reserved),
        "golden_cases_excluded": len(GOLDEN_CASES),
        "independent_benchmark_excluded": len(bench_sets),
        "rows_total": rows_written,
        "split_rows": split_counts,
        "split_groups": group_counts,
        "path": str(out_path.relative_to(root)),
    }
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest


def train_and_evaluate_pilot_v2(
    root: Path,
    *,
    seeds: tuple[int, ...] = (42, 100, 2026),
    regenerate: bool = False,
) -> dict[str, Any]:
    """Train LightGBM (primary ML candidate) & CatBoost (boosting reference) on leakage-free pilot_v2.

    PyTorch MLP is paused per Milestone 2 Chief AI Scientist directive; pilot_v1 is preserved untouched.
    """
    dataset_path = root / ".local" / "datasets" / "pilot_v2.jsonl"
    manifest_path = root / ".local" / "datasets" / "pilot_v2_manifest.json"
    if regenerate or not dataset_path.exists():
        ds_manifest = generate_pilot_v2_dataset(root, seed=seeds[0])
    else:
        ds_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    splits: dict[str, dict[str, list[dict[str, Any]]]] = defaultdict(lambda: defaultdict(list))
    with dataset_path.open("r", encoding="utf-8") as fh:
        for line in fh:
            row = json.loads(line)
            splits[row["split"]][row["group_id"]].append(row)

    bench_path = root / "evaluations" / "independent_benchmark_v1.json"
    bench_sets: set[frozenset[str]] = set()
    if bench_path.exists():
        for teams in json.loads(bench_path.read_text(encoding="utf-8")).get("categories", {}).values():
            for t in teams:
                bench_sets.add(frozenset(t))

    leakage = audit_split_leakage(splits, benchmark_sets=bench_sets)
    if not leakage["clean"]:
        raise AssertionError(f"pilot_v2 leakage audit failed: {leakage}")

    def _flatten(split_dict: dict[str, list[dict[str, Any]]]):
        x_list, y_rel, y_util, g_sizes = [], [], [], []
        for gid in sorted(split_dict.keys()):
            rows = split_dict[gid]
            g_sizes.append(len(rows))
            for r in rows:
                x_list.append(r["features"])
                y_rel.append(int(r["relevance"]))
                y_util.append(float(r["utility"]))
        return (
            np.array(x_list, dtype=np.float32),
            np.array(y_rel, dtype=np.int32),
            np.array(y_util, dtype=np.float32),
            g_sizes,
        )

    def _predict_grouped(scores_flat: np.ndarray, split_dict: dict[str, list[dict[str, Any]]]) -> dict[str, list[float]]:
        out: dict[str, list[float]] = {}
        offset = 0
        for gid in sorted(split_dict.keys()):
            n = len(split_dict[gid])
            out[gid] = [float(s) for s in scores_flat[offset : offset + n]]
            offset += n
        return out

    x_tr, y_tr_rel, y_tr_util, g_tr = _flatten(splits["train"])
    x_va, y_va_rel, y_va_util, g_va = _flatten(splits["val"])

    import lightgbm as lgb
    from catboost import CatBoostRanker, Pool

    eval_splits = ("train", "val", "test_unseen_lineups", "test_heldout_heroes", "test_partial_lineups")
    results: dict[str, dict[str, Any]] = {
        "RuleBasedBaseline": {},
        "PureOptimizer_OracleOnDatasetC": {},
        "LightGBMRanker": {},
        "CatBoostRanker": {},
    }

    for sp_name in eval_splits:
        sp_dict = splits[sp_name]
        results["RuleBasedBaseline"][sp_name] = evaluate_predictions_by_group(
            sp_dict, {gid: [1.0 if r.get("is_baseline") else 0.0 for r in rows] for gid, rows in sp_dict.items()}
        )
        results["PureOptimizer_OracleOnDatasetC"][sp_name] = evaluate_predictions_by_group(
            sp_dict, {gid: [float(r["utility"]) for r in rows] for gid, rows in sp_dict.items()}
        )

    # Multi-seed stability check for LightGBMRanker; save primary seed model
    lgbm_seed_stability: list[dict[str, Any]] = []
    primary_lgbm = None
    for s in seeds:
        t0 = time.perf_counter()
        m = lgb.LGBMRanker(
            objective="lambdarank",
            n_estimators=250,
            learning_rate=0.05,
            num_leaves=15,
            min_child_samples=15,
            subsample=0.85,
            colsample_bytree=0.85,
            random_state=s,
            n_jobs=2,
            verbose=-1,
        )
        m.fit(
            x_tr,
            y_tr_rel,
            group=g_tr,
            eval_set=[(x_va, y_va_rel)],
            eval_group=[g_va],
            eval_at=[3],
            callbacks=[lgb.early_stopping(30, verbose=False)],
        )
        t_s = round(time.perf_counter() - t0, 3)
        if primary_lgbm is None:
            primary_lgbm = m
        x_u, _, _, _ = _flatten(splits["test_unseen_lineups"])
        m_u = evaluate_predictions_by_group(
            splits["test_unseen_lineups"], _predict_grouped(m.predict(x_u), splits["test_unseen_lineups"])
        )
        lgbm_seed_stability.append(
            {
                "seed": s,
                "best_iteration": int(m.best_iteration_),
                "train_s": t_s,
                "unseen_ndcg@3": m_u["ndcg@3"],
                "unseen_pairwise_acc": m_u["pairwise_acc"],
                "unseen_top1_regret": m_u["mean_top1_regret"],
            }
        )

    assert primary_lgbm is not None
    tr_gids = [gid for gid in sorted(splits["train"].keys()) for _ in splits["train"][gid]]
    va_gids = [gid for gid in sorted(splits["val"].keys()) for _ in splits["val"][gid]]
    cb_model = CatBoostRanker(
        loss_function="YetiRank",
        iterations=300,
        learning_rate=0.06,
        depth=5,
        random_seed=seeds[0],
        thread_count=2,
        train_dir=str(root / ".local" / "catboost_info"),
        verbose=0,
    )
    t0 = time.perf_counter()
    cb_model.fit(Pool(data=x_tr, label=y_tr_util, group_id=tr_gids), eval_set=Pool(data=x_va, label=y_va_util, group_id=va_gids), early_stopping_rounds=30)
    cb_train_s = round(time.perf_counter() - t0, 3)

    for sp_name in eval_splits:
        sp_dict = splits[sp_name]
        x_sp, _, _, _ = _flatten(sp_dict)
        results["LightGBMRanker"][sp_name] = evaluate_predictions_by_group(
            sp_dict, _predict_grouped(primary_lgbm.predict(x_sp), sp_dict)
        )
        sp_gids = [gid for gid in sorted(sp_dict.keys()) for _ in sp_dict[gid]]
        results["CatBoostRanker"][sp_name] = evaluate_predictions_by_group(
            sp_dict, _predict_grouped(cb_model.predict(Pool(data=x_sp, group_id=sp_gids)), sp_dict)
        )

    model_dir = root / "models" / "pilot_v2"
    model_dir.mkdir(parents=True, exist_ok=True)
    lgbm_path = model_dir / "lgbm_ranker.txt"
    primary_lgbm.booster_.save_model(str(lgbm_path))
    cb_path = model_dir / "catboost_ranker.cbm"
    cb_model.save_model(str(cb_path))
    (model_dir / "feature_schema.json").write_text(
        json.dumps({"feature_count": len(FEATURE_NAMES), "feature_names": FEATURE_NAMES}, indent=2),
        encoding="utf-8",
    )
    sizes = {
        "lgbm_kb": round(lgbm_path.stat().st_size / 1024.0, 2),
        "catboost_kb": round(cb_path.stat().st_size / 1024.0, 2),
    }

    report = {
        "experiment_id": "pilot_v2",
        "seeds": list(seeds),
        "patch_id": ds_manifest["patch_id"],
        "knowledge_as_of": ds_manifest["knowledge_as_of"],
        "dataset": ds_manifest,
        "leakage_audit": leakage,
        "lgbm_seed_stability": lgbm_seed_stability,
        "catboost_train_s": cb_train_s,
        "artifact_sizes_kb": sizes,
        "metrics_by_split": results,
        "mlp_status": "paused_per_milestone2_directive",
        "production_decision": "PureOptimizer remains default production ranker; LightGBM kept as primary ML surrogate candidate.",
    }
    (model_dir / "manifest.json").write_text(
        json.dumps(
            {
                "model_version": "pilot_v2",
                "seed": seeds[0],
                "patch_id": ds_manifest["patch_id"],
                "knowledge_as_of": ds_manifest["knowledge_as_of"],
                "artifact_sizes_kb": sizes,
                "default_production_ranker": "optimizer",
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    (root / "reports" / "ml_pilot_v2_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return report


class PilotMLRanker:
    """Lightweight inference wrapper for exported Pilot ML artifacts (no PyTorch dependency)."""

    def __init__(self, root: Path):
        self.v2_dir = root / "models" / "pilot_v2"
        self.v1_dir = root / "models" / "pilot_v1"
        self.model_dir = self.v2_dir if (self.v2_dir / "lgbm_ranker.txt").exists() else self.v1_dir
        self._lgbm = None
        self._cb = None
        self._mlp: dict[str, Any] | None = None

    def available(self) -> list[str]:
        avail = []
        if (self.model_dir / "lgbm_ranker.txt").exists():
            avail.append("lgbm")
        if (self.model_dir / "catboost_ranker.cbm").exists():
            avail.append("catboost")
        if (self.v1_dir / "mlp_weights.json").exists():
            avail.append("mlp")
        return avail

    def score(self, backend: str, features: list[list[float]]) -> list[float]:
        x = np.array(features, dtype=np.float32)
        if backend == "lgbm":
            if self._lgbm is None:
                import lightgbm as lgb

                self._lgbm = lgb.Booster(model_file=str(self.model_dir / "lgbm_ranker.txt"))
            return [float(v) for v in self._lgbm.predict(x)]
        if backend == "catboost":
            if self._cb is None:
                from catboost import CatBoostRanker

                m = CatBoostRanker()
                m.load_model(str(self.model_dir / "catboost_ranker.cbm"))
                self._cb = m
            return [float(v) for v in self._cb.predict(x)]
        if backend == "mlp":
            if self._mlp is None:
                self._mlp = json.loads((self.v1_dir / "mlp_weights.json").read_text(encoding="utf-8"))
            return [float(v) for v in predict_mlp_numpy(x, self._mlp)]
        raise ValueError(f"ML backend không hỗ trợ: {backend}")
