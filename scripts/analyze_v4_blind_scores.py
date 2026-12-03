"""Verify and analyze the frozen four-system V4 benchmark without running inference."""

import csv
import hashlib
import itertools
import json
import math
import random
import statistics
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOCAL = ROOT / ".local/blind_eval_v4"
FREEZE = ROOT / "reports/v4-experiment-freeze-manifest.json"
EXPECTED_HASHES = {
    LOCAL
    / "blind_scores_v4.csv": "78d909d3336bfef08ade71e4fa1bc6b5d42cda7ed331d94833e325873a108db5",
    LOCAL / "blind_key_v4.json": "f08e88bb0c2fd25734ebed22de84de6f1a65a13709b68babb3463c06e376636c",
    LOCAL
    / "thane_holdout_v4.json": "df4df8af1814e8092041f2166d597ef2394db737be6bb824a64496990ecc18b8",
    FREEZE: "11d4183c44585a41aa9df638fcd77dc890e818f96ca85a1b6d100e489353a4b8",
}
LABELS = ("A", "B", "C", "D")
SCORE_NAMES = tuple(f"c{i}" for i in range(1, 10))
METRICS = ("track1", "track2", "total", "track1_without_c5")
PRED_FILES = {
    "v2_frozen": "v2_frozen_preds_v4.json",
    "v3_1": "v3_1_preds_v4.json",
    "v4_final": "v4_final_preds_v4.json",
    "chatgpt_independent": "chatgpt_preds_v4.json",
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def check_hash(path, expected):
    with path.open("rb") as file:
        actual = hashlib.file_digest(file, "sha256").hexdigest()
    require(actual == expected, f"SHA-256 mismatch for {path}: {actual}, expected {expected}")
    return actual


def checked_csv(path, expected_pairs):
    with path.open(encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file, strict=True)
        rows = {}
        for row in reader:
            pair = (row["case_id"], row["label"])
            require(pair not in rows, f"Duplicate row in {path}: {pair}")
            require(None not in row and None not in row.values(), f"Invalid CSV row: {pair}")
            rows[pair] = row
    require(rows.keys() == expected_pairs, f"Wrong case/label pairs in {path}")
    return reader.fieldnames, rows


def score_difference(deltas, samples, ci_level, exact_tie, practical_tie):
    ordered = sorted(statistics.fmean(deltas[i] for i in sample) for sample in samples)
    tail = (1 - ci_level) / 2

    def count_outcomes(is_tie):
        counts = Counter("tie" if is_tie(d) else "win" if d > 0 else "loss" for d in deltas)
        return {outcome: counts[outcome] for outcome in ("win", "tie", "loss")}

    return {
        "mean_delta": statistics.fmean(deltas),
        "ci95": [ordered[int(tail * len(ordered))], ordered[int((1 - tail) * len(ordered))]],
        "exact": count_outcomes(lambda d: abs(d) < exact_tie),
        "tolerance": count_outcomes(lambda d: abs(d) <= practical_tie),
    }


def main():
    hashes = {
        path.relative_to(ROOT).as_posix(): check_hash(path, expected)
        for path, expected in EXPECTED_HASHES.items()
    }
    freeze = read(FREEZE)
    protocol = read(ROOT / "reports/v4-benchmark-protocol.json")
    holdout = read(LOCAL / "thane_holdout_v4.json")
    cases = [row["case_id"] for row in holdout["cases"]]
    require(len(cases) == len(set(cases)) == 36, "Expected 36 unique holdout cases")
    pairs = set(itertools.product(cases, LABELS))
    cols, blind_scores = checked_csv(LOCAL / "blind_scores_v4.csv", pairs)
    template_cols, template = checked_csv(LOCAL / "packet/blind_scores_v4_template.csv", pairs)
    require(cols == template_cols and len(cols) == 15, "Wrong adjudicated CSV header")
    maxima = [
        criterion["max_points"]
        for track in ("track_1_decision_quality", "track_2_reasoning_tactics_epistemic")
        for criterion in protocol["rubric"][track]["criteria"]
    ]
    for pair, row in blind_scores.items():
        for col, name, maximum in zip(cols[4:13], SCORE_NAMES, maxima, strict=True):
            require(col.startswith(name + "_"), f"Invalid score column: {col}")
            score = float(row[col])
            require(math.isfinite(score) and 0 <= score <= maximum, f"Invalid score {pair} {col}")
        for col in ("track0_gate", "track0_issues"):
            require(row[col] == template[pair][col], f"Track 0 mismatch: {pair} {col}")

    entries = freeze["sha256_checksums"]
    require(sum(map(len, entries.values())) == 42, "Wrong freeze manifest entry count")
    for group in entries.values():
        for name, digest in group.items():
            check_hash(ROOT / name, digest)
    packet = read(LOCAL / "blind_packet_manifest_v4.json")
    require(packet["freeze_manifest_sha256"] == EXPECTED_HASHES[FREEZE], "Wrong packet freeze")
    require(len(packet["files"]) == 9, "Wrong blind packet entry count")
    packet_hashes = {}
    for name, entry in packet["files"].items():
        path = LOCAL / name
        if not path.is_file():
            path = LOCAL / "packet" / name
        require(path.stat().st_size == entry["size_bytes"], f"Wrong size: {path}")
        packet_hashes[name] = check_hash(path, entry["sha256"])
    pred_manifest = read(LOCAL / "predictions_freeze_v4.json")
    for entry in (pred_manifest["holdout"], pred_manifest["v4_experiment_freeze_manifest"]):
        require(hashes[entry["path"]] == entry["sha256"], f"Wrong freeze entry: {entry['path']}")
    for system, entry in pred_manifest["frozen_predictions"].items():
        require(
            packet_hashes[PRED_FILES[system]] == entry["sha256"],
            f"Wrong frozen prediction hash: {system}",
        )
    check_hash(
        ROOT / pred_manifest["chatgpt_independent_prompt"]["path"],
        pred_manifest["chatgpt_independent_prompt"]["sha256"],
    )

    key = read(LOCAL / "blind_key_v4.json")
    systems = [row["id"] for row in protocol["systems"]]
    require(key["benchmark_id"] == pred_manifest["benchmark_id"], "Wrong benchmark key")
    require(key["mapping"].keys() == set(cases), "Wrong cases in blind key")
    by_case = {}
    for case in cases:
        assignments = key["mapping"][case]
        require(set(assignments) == set(LABELS), f"Wrong labels: {case}")
        require(sorted(assignments.values()) == sorted(systems), f"Wrong systems: {case}")
        summaries = {}
        for label, system in assignments.items():
            row = blind_scores[case, label]
            gate = key["track0"][system][case]
            require(
                row["track0_gate"] == gate["gate"]
                and row["track0_issues"] == "; ".join(gate["issues"]),
                f"Wrong gate or issues: {case} {label}",
            )
            values = [float(row[col]) for col in cols[4:13]]
            summaries[system] = dict(zip(SCORE_NAMES, values, strict=True)) | {
                "track0": row["track0_gate"],
                "track1": sum(values[:6]),
                "track2": sum(values[6:]),
                "total": sum(values),
                "track1_without_c5": sum(values[:4]) + values[5],
            }
        by_case[case] = {"systems": summaries}

    means = {}
    for system in systems:
        require(
            key["pred_sha256"][system] == packet_hashes[PRED_FILES[system]],
            f"Wrong predictions: {system}",
        )
        rows = [row["systems"][system] for row in by_case.values()]
        gate_counts = {
            gate: sum(row["track0"] == gate for row in rows) for gate in ("PASS", "FAIL")
        }
        require(
            Counter(gate_counts) == Counter(key["track0_counts"][system]),
            f"Wrong gate totals: {system}",
        )
        means[system] = {
            "track0": gate_counts,
            **{
                metric: statistics.fmean(row[metric] for row in rows)
                for metric in SCORE_NAMES + METRICS
            },
        }

    plan = protocol["statistical_plan"]
    seed, n_boot, ci_level = (plan[k] for k in ("bootstrap_seed", "bootstrap_samples", "ci_level"))
    rng = random.Random(seed)
    samples = [tuple(rng.randrange(len(cases)) for _ in cases) for _ in range(n_boot)]
    ordered_systems = ["v4_final", "chatgpt_independent", "v3_1", "v2_frozen"]
    paired = {}
    for left, right in itertools.combinations(ordered_systems, 2):
        paired[f"{left}_minus_{right}"] = {
            metric: score_difference(
                [
                    r["systems"][left][metric] - r["systems"][right][metric]
                    for r in by_case.values()
                ],
                samples,
                ci_level,
                exact_tie=1e-9,
                practical_tie=0.25,
            )
            for metric in METRICS
        }
    print(
        json.dumps(
            {
                "frozen_commit": holdout["frozen_commit"],
                "integrity": {
                    "hard_pinned_sha256": hashes,
                    "freeze_entries": 42,
                    "packet_sha256": packet_hashes,
                    "cases": len(cases),
                    "rows": len(blind_scores),
                    "scores": len(blind_scores) * len(SCORE_NAMES),
                    "graders": sorted({row["grader_id"] for row in blind_scores.values()}),
                },
                "bootstrap": {"seed": seed, "samples": n_boot, "ci_level": ci_level},
                "system_means": means,
                "pairwise": paired,
                "per_case": by_case,
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
