from __future__ import annotations

import ctypes
import importlib.metadata
import json
import os
import socket
import subprocess
import sys
import time
import tracemalloc
from collections import Counter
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

        k32 = ctypes.windll.kernel32
        k32.GetCurrentProcess.restype = ctypes.c_void_p
        psapi = ctypes.windll.psapi
        psapi.GetProcessMemoryInfo.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong]
        psapi.GetProcessMemoryInfo.restype = ctypes.c_int

        counters = PROCESS_MEMORY_COUNTERS()
        counters.cb = ctypes.sizeof(counters)
        if psapi.GetProcessMemoryInfo(k32.GetCurrentProcess(), ctypes.byref(counters), counters.cb):
            return {
                "rss_mb": round(counters.WorkingSetSize / (1024 * 1024), 2),
                "peak_rss_mb": round(counters.PeakWorkingSetSize / (1024 * 1024), 2),
                "pid": float(os.getpid()),
            }
    except Exception:
        return None
    return None


def _measure_gui_memory_mb(root: Path) -> dict[str, float] | None:
    script = (
        "import json, tkinter as tk; from pathlib import Path; "
        "from item_build.engine.eval_runner import _os_memory_mb; "
        "from item_build.engine.gui import GuiController; "
        "win = tk.Tk(); win.withdraw(); "
        f"c = GuiController(Path({str(root)!r})); "
        "r, _ = c.submit('Helen, Ngộ Không, Tulen, Valhein, Florentino', fast_draft=True); "
        "c.format_view(r, fast_draft=True, explain=False); "
        "win.update_idletasks(); "
        "print(json.dumps(_os_memory_mb())); "
        "win.destroy()"
    )
    try:
        proc = subprocess.run(
            [sys.executable, "-c", script],
            capture_output=True,
            text=True,
            timeout=20,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            return json.loads(proc.stdout.strip().splitlines()[-1])
    except Exception:
        return None
    return None


def _package_sizes_mb(names: list[str]) -> float:
    total = 0
    for name in names:
        try:
            dist = importlib.metadata.distribution(name)
            for f in dist.files or ():
                p = Path(dist.locate_file(f))
                if p.is_file():
                    total += p.stat().st_size
        except importlib.metadata.PackageNotFoundError:
            continue
    return round(total / (1024 * 1024), 2)


def _verify_offline_inference(engine: ThaneEngine) -> bool:
    orig_socket = socket.socket

    def _blocked_socket(*_args: Any, **_kwargs: Any) -> Any:
        raise OSError("Network disabled during offline test")

    socket.socket = _blocked_socket  # type: ignore[misc]
    try:
        resp = engine.advise(AdviceRequest(enemies=GOLDEN_CASES[0], fast_draft=True))
        return len(resp.items) == 6 and resp.constraint_violations == []
    finally:
        socket.socket = orig_socket  # type: ignore[misc]


def run_engine_evaluation(root: Path, *, warmup_runs: int = 100) -> dict[str, Any]:
    """Milestone 1 compatibility entrypoint (kept for CLI `eval-engine`)."""
    return run_m2_evaluation(root, passes=3)


def run_m2_evaluation(root: Path, *, passes: int = 3) -> dict[str, Any]:
    """Run Milestone 2 comprehensive evaluation, saving to reports/m2-benchmark.json."""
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

    offline_ok = _verify_offline_inference(engine)

    # 2. Load 33-lineup Independent Benchmark + BEFORE snapshot
    bench_path = root / "evaluations" / "independent_benchmark_v1.json"
    bench_cats: dict[str, list[list[str]]] = json.loads(
        bench_path.read_text(encoding="utf-8")
    )["categories"]

    before_path = root / "reports" / "m2-before-snapshot.json"
    before_snap = json.loads(before_path.read_text(encoding="utf-8")) if before_path.exists() else None

    after_by_cat: dict[str, Any] = {}
    all_items = Counter()
    troy_cnt = tk_cnt = mt_cnt = mn_cnt = ktt_cnt = gaia_cnt = ra_cnt = 0
    total_indep = 0
    indep_details: list[dict[str, Any]] = []

    for cat, teams in bench_cats.items():
        c_troy = c_tk = c_mt = c_ktt = 0
        c_mid: list[float] = []
        for t in teams:
            resp = engine.advise(AdviceRequest(enemies=t, explain=True, ranker="optimizer"))
            ids = [it.id for it in resp.items]
            for iid in ids:
                all_items[iid] += 1
            total_indep += 1
            if "huan-chuong-troy" in ids:
                troy_cnt += 1
                c_troy += 1
            if "dai-dia-than-khien" in ids:
                tk_cnt += 1
                c_tk += 1
            if "dai-dia-mo-troi" in ids:
                mt_cnt += 1
                c_mt += 1
            if "dai-dia-ma-nhan" in ids:
                mn_cnt += 1
            if "khien-that-truyen" in ids:
                ktt_cnt += 1
                c_ktt += 1
            if "giap-gaia" in ids:
                gaia_cnt += 1
            if "ao-choang-than-ra" in ids:
                ra_cnt += 1
            mid_s = resp.explanation["objectives"]["midgame_survival"] if resp.explanation else 0.0
            c_mid.append(mid_s)
            indep_details.append(
                {
                    "category": cat,
                    "enemies": t,
                    "items": ids,
                    "violations": resp.constraint_violations,
                    "midgame_survival": mid_s,
                }
            )
        before_cat = before_snap["by_category"].get(cat, {}) if before_snap else {}
        after_by_cat[cat] = {
            "before_troy_rate": before_cat.get("troy_rate"),
            "after_troy_rate": round(c_troy / len(teams), 3),
            "before_than_khien_rate": before_cat.get("than_khien_rate"),
            "after_than_khien_rate": round(c_tk / len(teams), 3),
            "after_mo_troi_rate": round(c_mt / len(teams), 3),
            "after_ktt_rate": round(c_ktt / len(teams), 3),
            "after_mean_midgame_survival": round(sum(c_mid) / len(c_mid), 4),
        }

    # 3. Golden Regression Cases
    avail_ml = engine.ml_ranker.available()
    rankers_to_check = ["rule_baseline", "optimizer"]
    if "lgbm" in avail_ml:
        rankers_to_check.append("lgbm")
    if "catboost" in avail_ml:
        rankers_to_check.append("catboost")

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
                "latency_ms": resp.latency_ms,
            }
        golden_results.append(row)

    # 4. Aligned Optimizer vs Exhaustive Reference
    aligned_checks = []
    for idx in (0, 1, 6, 7):
        th = encode_team_threat(GOLDEN_CASES[idx], engine.knowledge)
        opt = engine.optimizer.optimize(th, engine.knowledge)
        b = opt["best"]
        cmp = engine.optimizer.compare_optimizer_vs_exhaustive(
            th, engine.knowledge, support_id=b.items[0], boots_id=b.items[1]
        )
        aligned_checks.append({"case_id": idx + 1, **cmp})

    # 5. Saved presets check
    presets_status = {
        pid: {"title": (p := get_validated_preset(pid, engine.knowledge))["title"], "items": p["items"], "valid": True}
        for pid in SAVED_PRESETS
    }

    # 6. Warm latency p50/p95/p99 across 33 independent lineups x passes (=99 runs) for compared methods
    indep_lineups = [t for teams in bench_cats.values() for t in teams]
    bench_methods = ["optimizer", "rule_baseline"]
    if "lgbm" in avail_ml:
        bench_methods.append("lgbm")
    if "catboost" in avail_ml:
        bench_methods.append("catboost")

    latency_by_method: dict[str, Any] = {}
    for m in bench_methods:
        # Warmup call (excludes one-time module import from warm metrics)
        _ = engine.advise(AdviceRequest(enemies=indep_lineups[0], fast_draft=True, ranker=m))  # type: ignore[arg-type]
        lats: list[float] = []
        for _ in range(passes):
            for t in indep_lineups:
                t0 = time.perf_counter()
                _ = engine.advise(AdviceRequest(enemies=t, fast_draft=True, ranker=m))  # type: ignore[arg-type]
                lats.append((time.perf_counter() - t0) * 1000.0)
        arr = np.array(lats, dtype=np.float64)
        latency_by_method[m] = {
            "runs": len(lats),
            "p50_ms": round(float(np.percentile(arr, 50)), 2),
            "p95_ms": round(float(np.percentile(arr, 95)), 2),
            "p99_ms": round(float(np.percentile(arr, 99)), 2),
            "mean_ms": round(float(np.mean(arr)), 2),
        }

    # 7. Real OS Working Set / Peak RAM & GUI memory & Deployment footprint
    os_mem = _os_memory_mb()
    gui_mem = _measure_gui_memory_mb(root)

    tracemalloc.start()
    for case in GOLDEN_CASES:
        _ = engine.advise(AdviceRequest(enemies=case, fast_draft=True, ranker="optimizer"))
    _, peak_heap_bytes = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    def _dir_size_mb(p: Path) -> float:
        if not p.exists():
            return 0.0
        return sum(f.stat().st_size for f in p.rglob("*") if f.is_file()) / (1024 * 1024)

    core_deps_mb = _package_sizes_mb(
        [
            "pydantic",
            "pydantic-core",
            "rapidfuzz",
            "httpx",
            "httpcore",
            "anyio",
            "h11",
            "certifi",
            "idna",
            "annotated-types",
            "typing-extensions",
            "typing-inspection",
        ]
    )
    ml_infer_deps_mb = _package_sizes_mb(["numpy", "scipy", "lightgbm"])
    app_data_mb = round(
        _dir_size_mb(root / "src")
        + _dir_size_mb(root / "packs")
        + _dir_size_mb(root / "knowledge")
        + _dir_size_mb(root / "models" / "pilot_v2"),
        3,
    )

    report = {
        "patch_id": engine.knowledge.patch_id,
        "knowledge_as_of": engine.knowledge.as_of,
        "offline_verified": offline_ok,
        "independent_before_vs_after": {
            "total_cases": total_indep,
            "before_troy_rate": before_snap["independent_troy_rate"] if before_snap else None,
            "after_troy_rate": round(troy_cnt / total_indep, 4),
            "before_than_khien_rate": before_snap["independent_than_khien_rate"] if before_snap else None,
            "after_than_khien_rate": round(tk_cnt / total_indep, 4),
            "after_mo_troi_rate": round(mt_cnt / total_indep, 4),
            "after_ma_nhan_rate": round(mn_cnt / total_indep, 4),
            "after_ktt_rate": round(ktt_cnt / total_indep, 4),
            "after_gaia_rate": round(gaia_cnt / total_indep, 4),
            "after_ra_rate": round(ra_cnt / total_indep, 4),
            "after_item_counts": dict(all_items.most_common()),
            "by_category": after_by_cat,
        },
        "aligned_exhaustive_checks": aligned_checks,
        "saved_presets": presets_status,
        "golden_regression_cases": golden_results,
        "performance": {
            "cold_start_cli_ms": cold_start_ms,
            "engine_init_ms": engine_init_ms,
            "latency_by_method": latency_by_method,
            "os_process_memory_mb": os_mem,
            "gui_process_memory_mb": gui_mem,
            "python_heap_alloc_peak_mb": round(peak_heap_bytes / (1024 * 1024), 3),
            "deployment_footprint_mb": {
                "app_data_and_v2_models_mb": app_data_mb,
                "core_runtime_deps_mb": core_deps_mb,
                "total_pure_optimizer_deploy_mb": round(app_data_mb + core_deps_mb, 2),
                "optional_lgbm_deps_mb": ml_infer_deps_mb,
            },
        },
    }
    (root / "reports" / "m2-benchmark.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return report
