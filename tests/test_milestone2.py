from __future__ import annotations

import json
import socket
from pathlib import Path

import pytest
from pydantic import ValidationError

from item_build.engine.dataset_d import validate_dataset_d
from item_build.engine.knowledge import KnowledgeAdapter
from item_build.engine.ml_pipeline import (
    GOLDEN_CASES,
    HELDOUT_HEROES,
    audit_split_leakage,
    pairwise_metrics,
)
from item_build.engine.service import AdviceRequest, ThaneEngine
from item_build.engine.simulator import (
    ShieldStateConfig,
    SimEvent,
    build_combat_state,
    simulate_timeline,
)
from item_build.engine.threat import encode_team_threat

ROOT = Path(__file__).resolve().parents[1]


def test_exhaustive_alignment_regret_gap_non_negative():
    engine = ThaneEngine(ROOT)
    for idx in (0, 1, 6, 7):
        th = encode_team_threat(GOLDEN_CASES[idx], engine.knowledge)
        opt = engine.optimizer.optimize(th, engine.knowledge)
        best = opt["best"]
        cmp = engine.optimizer.compare_optimizer_vs_exhaustive(
            th,
            engine.knowledge,
            support_id=best.items[0],
            boots_id=best.items[1],
        )
        assert cmp["regret_gap"] >= -1e-9, f"Case {idx+1} negative regret_gap: {cmp}"
        assert cmp["utility_gap"] >= -1e-9, f"Case {idx+1} negative utility_gap: {cmp}"


def test_pairwise_accuracy_tie_policy_orientation_and_symmetry():
    utils = [0.9, 0.7, 0.5, 0.3]

    # All-tied scores: strict=0.0, tie_half=0.5, decided_only=None
    tied = pairwise_metrics(utils, [0.0, 0.0, 0.0, 0.0])
    assert tied["strict"] == 0.0
    assert tied["tie_half"] == 0.5
    assert tied["decided_only"] is None
    assert tied["decided_pairs_ratio"] == 0.0

    # Single-item baseline marker (like RuleBasedBaseline picking 1 out of 4)
    base_scores = [0.0, 0.0, 1.0, 0.0]
    pm = pairwise_metrics(utils, base_scores)
    assert pm["strict"] == pytest.approx(1 / 6, abs=1e-5)
    assert pm["decided_only"] == pytest.approx(1 / 3, abs=1e-5)
    assert pm["decided_pairs_ratio"] == pytest.approx(3 / 6, abs=1e-5)

    # Perfect ranking vs reversed ranking
    perf = pairwise_metrics(utils, [4.0, 3.0, 2.0, 1.0])
    rev = pairwise_metrics(utils, [1.0, 2.0, 3.0, 4.0])
    assert perf["strict"] == 1.0 and perf["tie_half"] == 1.0
    assert rev["strict"] == 0.0 and rev["tie_half"] == 0.0

    # Permutation invariance when permuting both lists identically
    perm_pm = pairwise_metrics([0.3, 0.9, 0.5, 0.7], [1.0, 4.0, 2.0, 3.0])
    assert perm_pm == perf


def test_split_leakage_auditor_catches_partial_subsets_and_v2_is_clean():
    synthetic_leaky = {
        "train": {"g1": [{"enemies": ["a", "b", "c", "d", "e"]}]},
        "val": {"g2": [{"enemies": ["f", "g", "h", "i", "j"]}]},
        "test_unseen_lineups": {},
        "test_heldout_heroes": {},
        "test_partial_lineups": {"g3": [{"enemies": ["a", "b"]}]},
    }
    res = audit_split_leakage(synthetic_leaky)
    assert not res["clean"]
    assert res["test_splits"]["test_partial_lineups"]["subset_of_train"] == 1

    v2_path = ROOT / ".local" / "datasets" / "pilot_v2.jsonl"
    if v2_path.exists():
        splits: dict[str, dict[str, list[dict]]] = {}
        with v2_path.open(encoding="utf-8") as fh:
            for line in fh:
                r = json.loads(line)
                splits.setdefault(r["split"], {}).setdefault(r["group_id"], []).append(r)
        bench_sets = {
            frozenset(t)
            for teams in json.loads(
                (ROOT / "evaluations" / "independent_benchmark_v1.json").read_text(encoding="utf-8")
            )["categories"].values()
            for t in teams
        }
        v2_audit = audit_split_leakage(splits, benchmark_sets=bench_sets)
        assert v2_audit["clean"], f"pilot_v2 leakage: {v2_audit}"
        for sp in ("train", "val"):
            for rows in splits[sp].values():
                assert not (set(rows[0]["enemies"]) & HELDOUT_HEROES)


def test_simulator_zero_fake_magic_and_multi_state_shields():
    k = KnowledgeAdapter(ROOT)
    # 1. Pure physical lineup (Quillen, Ryoma, Violet, Astrid, Biron) -> 0 magic damage -> Troy absorbs 0!
    phys_th = encode_team_threat(["quillen", "ryoma", "violet", "astrid", "biron"], k)
    assert phys_th.axis_sum["magic"] == 0.0
    st_troy = build_combat_state(
        ["dai-dia-mo-troi", "giay-ho-ve", "huan-chuong-troy", "ao-choang-than-ra", "khien-that-truyen", "phu-chu-truong-sinh"],
        {"hp": 10000, "armor": 600, "mr": 300, "cdr": 0.1},
        hero_level=12,
        shield_cfg=ShieldStateConfig(troy_state="full", support_active_state="cooldown"),
    )
    res_phys = simulate_timeline(
        st_troy,
        [SimEvent(0.5, "damage", {"damage_kind": "physical", "flat": 2000})],
        duration_s=2.0,
    )
    assert res_phys.troy_absorbed == 0.0

    # 2. Broken / unavailable Troy starts with 0 magic shield
    st_broken = build_combat_state(
        ["dai-dia-mo-troi", "giay-ho-ve", "huan-chuong-troy", "ao-choang-than-ra", "khien-that-truyen", "phu-chu-truong-sinh"],
        {"hp": 10000, "armor": 600, "mr": 300, "cdr": 0.1},
        hero_level=12,
        shield_cfg=ShieldStateConfig(troy_state="broken", support_active_state="cooldown"),
    )
    assert st_broken.magic_shield == 0.0
    assert st_broken.general_shield == 0.0

    # 3. Partial Troy starts at 50% of max
    st_partial = build_combat_state(
        ["dai-dia-mo-troi", "giay-ho-ve", "huan-chuong-troy", "ao-choang-than-ra", "khien-that-truyen", "phu-chu-truong-sinh"],
        {"hp": 10000, "armor": 600, "mr": 300, "cdr": 0.1},
        hero_level=15,
        shield_cfg=ShieldStateConfig(troy_state="partial", support_active_state="cooldown"),
    )
    assert st_partial.magic_shield == pytest.approx(650.0)


def test_offline_inference_zero_network_calls():
    engine = ThaneEngine(ROOT)
    orig = socket.socket

    def _fail(*_args, **_kwargs):
        raise OSError("Network blocked")

    socket.socket = _fail  # type: ignore[misc]
    try:
        resp = engine.advise(AdviceRequest(enemies=GOLDEN_CASES[0], fast_draft=True))
        assert len(resp.items) == 6
        assert resp.constraint_violations == []
    finally:
        socket.socket = orig  # type: ignore[misc]


def test_dataset_d_schema_validator(tmp_path: Path):
    k = KnowledgeAdapter(ROOT)
    summary = validate_dataset_d(ROOT / "evaluations" / "dataset_d" / "template.jsonl", k)
    assert summary["total_rows"] == 1
    assert summary["calibration_pending"] == 1
    assert summary["ready_for_calibration"] is False

    bad = tmp_path / "bad.jsonl"
    bad.write_text('{"trial_id": "BAD"}\n', encoding="utf-8")
    with pytest.raises(ValidationError):
        validate_dataset_d(bad, k)


def test_independent_benchmark_v1_valid_and_disjoint():
    k = KnowledgeAdapter(ROOT)
    bench = json.loads((ROOT / "evaluations" / "independent_benchmark_v1.json").read_text(encoding="utf-8"))
    cats = bench["categories"]
    assert len(cats) == 11
    golden_sets = {frozenset(c) for c in GOLDEN_CASES}
    total = 0
    for teams in cats.values():
        assert len(teams) == 3
        for t in teams:
            total += 1
            for hid in t:
                assert hid in k.repo.groups["heroes"] and hid != "flowborn"
            assert frozenset(t) not in golden_sets
    assert total == 33
