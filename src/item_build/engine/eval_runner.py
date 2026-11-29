from __future__ import annotations

import ctypes
import json
import os
import subprocess
import sys
import time
import tracemalloc
from pathlib import Path
from typing import Any

import numpy as np

from .ml_pipeline import GOLDEN_CASES
from .optimizer import SAVED_PRESETS, get_validated_preset
from .service import AdviceRequest, ThaneEngine
from .threat import encode_team_threat


def _os_memory_mb() -> dict[str, float] | None:
    if sys.platform != "win32":
        return None
    try:
        class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
            _fields_ = [
                ("cb", ctypes.c_ulong),
                ("PageFaultCount", ctypes.c_ulong),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
            ]

        counters = PROCESS_MEMORY_COUNTERS()
        counters.cb = ctypes.sizeof(counters)
        handle = ctypes.windll.kernel32.GetCurrentProcess()
        if ctypes.windll.psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb):
            return {
                "rss_mb": round(counters.WorkingSetSize / (1024 * 1024), 2),
                "peak_rss_mb": round(counters.PeakWorkingSetSize / (1024 * 1024), 2),
                "pid": float(os.getpid()),
            }
    except Exception:
        return None
    return None


def run_engine_evaluation(root: Path, *, warmup_runs: int = 100) -> dict[str, Any]:
    """Run Golden Regression cases, Optimizer-vs-Exhaustive check, and real latency/RAM benchmarks."""
    t_init0 = time.perf_counter()
    engine = ThaneEngine(root)
    engine_init_ms = round((time.perf_counter() - t_init0) * 1000.0, 2)

    # 1. Cold start in a real fresh subprocess
    t_cold0 = time.perf_counter()
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "item_build.cli",
            "--root",
            str(root),
            "advise",
            "Helen, Ngộ Không, Tulen, Valhein, Florentino",
            "--fast-draft",
            "--json",
        ],
        capture_output=True,
        text=True,
        timeout=30,
    )
    cold_start_ms = round((time.perf_counter() - t_cold0) * 1000.0, 2)
    if proc.returncode != 0:
        raise RuntimeError(f"Cold start CLI failed: {proc.stderr}")

    # 2. Golden Regression Cases across RuleBaseline, PureOptimizer, and available ML rankers
    avail_ml = engine.ml_ranker.available()
    rankers_to_check = ["rule_baseline", "optimizer"]
    if "lgbm" in avail_ml:
        rankers_to_check.append("lgbm")
    if "mlp" in avail_ml:
        rankers_to_check.append("mlp")

    golden_results: list[dict[str, Any]] = []
    for idx, case in enumerate(GOLDEN_CASES, 1):
        row: dict[str, Any] = {"case_id": idx, "enemies": case, "rankers": {}}
        for rname in rankers_to_check:
            resp = engine.advise(AdviceRequest(enemies=case, explain=True, ranker=rname))  # type: ignore[arg-type]
            row["rankers"][rname] = {
                "items": [it.id for it in resp.items],
                "dots": [it.dot for it in resp.items],
                "violations": resp.constraint_violations,
                "spell": resp.spell,
                "midgame_survival": resp.explanation["objectives"]["midgame_survival"] if resp.explanation else None,
                "worst_case_survival": resp.explanation["objectives"]["worst_case_survival"] if resp.explanation else None,
                "tactic_fast_words": len(resp.tactic_fast_draft.split()),
                "tactic_full_words": len(resp.tactic_full.split()),
                "tactic_fast": resp.tactic_fast_draft,
                "latency_ms": resp.latency_ms,
            }
        golden_results.append(row)

    # 3. Saved Presets validation check
    presets_status = {}
    for pid in SAVED_PRESETS:
        p = get_validated_preset(pid, engine.knowledge)
        presets_status[pid] = {"title": p["title"], "items": p["items"], "valid": True}

    # 4. Optimizer vs Exhaustive Reference (360 permutations) on Cases 1, 2, 7, 8
    exhaustive_checks: list[dict[str, Any]] = []
    for idx in (0, 1, 6, 7):
        enemies = GOLDEN_CASES[idx]
        threat = encode_team_threat(enemies, engine.knowledge)
        opt = engine.optimizer.optimize(threat, engine.knowledge)
        best_opt = opt["best"]
        exh = engine.optimizer.exhaustive_reference(
            threat,
            engine.knowledge,
            support_id=best_opt.items[0],
            boots_id=best_opt.items[1],
        )
        best_exh = exh["best"]
        exhaustive_checks.append(
            {
                "case_id": idx + 1,
                "support_boots": [best_opt.items[0], best_opt.items[1]],
                "exhaustive_checked": exh["total_legal_checked"],
                "optimizer_items": list(best_opt.items),
                "exhaustive_items": list(best_exh.items),
                "exact_match": list(best_opt.items) == list(best_exh.items),
                "regret_gap": round(best_opt.regret - best_exh.regret, 5),
                "utility_gap": round(best_exh.scalar_utility - best_opt.scalar_utility, 5),
            }
        )

    # 5. Warm Inference Latency across N=100 runs (uninstrumented)
    _ = engine.advise(AdviceRequest(enemies=GOLDEN_CASES[0], fast_draft=True, ranker="optimizer"))
    latencies_ms: list[float] = []
    for i in range(warmup_runs):
        case = GOLDEN_CASES[i % len(GOLDEN_CASES)]
        t0 = time.perf_counter()
        _ = engine.advise(AdviceRequest(enemies=case, fast_draft=True, ranker="optimizer"))
        latencies_ms.append((time.perf_counter() - t0) * 1000.0)

    # Measure Python heap peak separately so tracemalloc overhead does not skew latency
    tracemalloc.start()
    for case in GOLDEN_CASES:
        _ = engine.advise(AdviceRequest(enemies=case, fast_draft=True, ranker="optimizer"))
    _, peak_bytes = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    lat_arr = np.array(latencies_ms, dtype=np.float64)

    # Compute source + data + exported model footprint
    def _dir_size_mb(p: Path) -> float:
        if not p.exists():
            return 0.0
        return sum(f.stat().st_size for f in p.rglob("*") if f.is_file()) / (1024 * 1024)

    footprint_mb = {
        "src_mb": round(_dir_size_mb(root / "src"), 3),
        "packs_mb": round(_dir_size_mb(root / "packs"), 3),
        "knowledge_mb": round(_dir_size_mb(root / "knowledge"), 3),
        "models_pilot_v1_mb": round(_dir_size_mb(root / "models" / "pilot_v1"), 3),
    }
    footprint_mb["total_app_data_models_mb"] = round(sum(footprint_mb.values()), 3)

    report = {
        "patch_id": engine.knowledge.patch_id,
        "knowledge_as_of": engine.knowledge.as_of,
        "performance": {
            "cold_start_cli_ms": cold_start_ms,
            "engine_init_ms": engine_init_ms,
            "warm_runs": warmup_runs,
            "warm_p50_ms": round(float(np.percentile(lat_arr, 50)), 2),
            "warm_p95_ms": round(float(np.percentile(lat_arr, 95)), 2),
            "warm_p99_ms": round(float(np.percentile(lat_arr, 99)), 2),
            "warm_mean_ms": round(float(np.mean(lat_arr)), 2),
            "tracemalloc_peak_mb": round(peak_bytes / (1024 * 1024), 3),
            "os_process_memory_mb": _os_memory_mb(),
            "footprint_mb": footprint_mb,
        },
        "saved_presets": presets_status,
        "exhaustive_checks": exhaustive_checks,
        "golden_regression_cases": golden_results,
    }
    (root / "reports" / "engine-benchmark.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return report
