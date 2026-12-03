from __future__ import annotations

import hashlib
import json
import subprocess
from datetime import UTC, datetime
from pathlib import Path

from item_build.engine.hybrid_optimizer import V2_AXIS_NAMES
from item_build.engine.simulator import DEFAULT_ASSUMPTIONS

ROOT = Path(__file__).resolve().parents[1]


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _git_output(args: list[str]) -> str:
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()


def main() -> None:
    engine_files = sorted(p for p in (ROOT / "src" / "item_build" / "engine").glob("*.py"))
    data_files = [
        ROOT / "src" / "item_build" / "engine" / "data" / "hero_knowledge_v3.json",
        ROOT / "knowledge" / "VERSION.json",
        ROOT / "packs" / "catalogs" / "runes.json",
        ROOT / "packs" / "catalogs" / "enchantments.json",
        ROOT / "packs" / "catalogs" / "defense.json",
        ROOT / "packs" / "catalogs" / "support.json",
        ROOT / "packs" / "catalogs" / "boots.json",
        ROOT / "packs" / "catalogs" / "spells.json",
    ]
    protocol_files = [
        ROOT / "reports" / "v4-benchmark-protocol.json",
        ROOT / "reports" / "v4-benchmark-protocol.md",
        ROOT / "reports" / "v4-final-calibration.json",
        ROOT / "reports" / "v4-final-calibration.md",
    ]
    preserved_artifacts = [
        ROOT / "src" / "item_build" / "engine" / "gui.py",
        ROOT / "packaging" / "desktop_app.py",
        ROOT / "reports" / "experiment-freeze-manifest.json",
        ROOT / "reports" / "blind-chatgpt-result.json",
        ROOT / "reports" / "blind-chatgpt-m8-result.json",
        ROOT / "dist" / "Thane Intelligence Engine.exe",
    ]

    manifest = {
        "freeze_id": "thane_intelligence_engine_v4_final_freeze",
        "frozen_at_utc": datetime.now(UTC).isoformat(),
        "branch": _git_output(["rev-parse", "--abbrev-ref", "HEAD"]),
        "parent_commit_at_manifest_generation": _git_output(["rev-parse", "HEAD"]),
        "historical_baselines": {
            "v2_frozen_commit": "5ccf526bb4d173891ad2899665be4dcf7ca94658",
            "v3_1_commit": "30a92eaeab61046c5035fa600e95324986898ace",
            "v4_pre_calibration_commit": "ffa0e11e3f6bfd5dd309bea89c2ef52300ec95aa",
        },
        "frozen_configuration": {
            "ranker_used": "hybrid_v2",
            "engine_version": "v4",
            "ml_ranker_enabled": False,
            "ml_disabled_reason": "Pilot ML rankers trained on legacy simulator labels without independent holdout ground truth.",
            "v2_axes": list(V2_AXIS_NAMES),
            "search_budget": {
                "max_candidates": 44,
                "pure_beam_width": 6,
                "joint_top_k": 3,
                "enable_adaptive_search": True,
                "adaptive_max_candidates": 84,
                "adaptive_joint_top_k": 4,
                "adaptive_regret_gap_threshold": 0.008,
            },
            "rune_policy": {
                "allowed_purple_groups": ["group_a_10ms", "group_b_4ms"],
                "forbid_zero_ms": True,
            },
            "simulator_assumptions": {
                "thane_base_hp_lv1": DEFAULT_ASSUMPTIONS.base_hp_lv1,
                "thane_base_armor_lv1": DEFAULT_ASSUMPTIONS.base_armor_lv1,
                "thane_base_mr_lv1": DEFAULT_ASSUMPTIONS.base_mr_lv1,
                "armor_k": DEFAULT_ASSUMPTIONS.armor_k,
                "ktq_price_override": DEFAULT_ASSUMPTIONS.ktq_price_override,
                "enable_v4_scenarios": DEFAULT_ASSUMPTIONS.enable_v4_scenarios,
            },
        },
        "sha256_checksums": {
            "engine_modules": {p.relative_to(ROOT).as_posix(): _sha256(p) for p in engine_files},
            "knowledge_and_catalogs": {
                p.relative_to(ROOT).as_posix(): _sha256(p) for p in data_files if p.exists()
            },
            "calibration_and_protocol": {
                p.relative_to(ROOT).as_posix(): _sha256(p) for p in protocol_files if p.exists()
            },
            "preserved_historical_and_ui_artifacts": {
                p.relative_to(ROOT).as_posix(): _sha256(p) for p in preserved_artifacts if p.exists()
            },
        },
    }

    out_path = ROOT / "reports" / "v4-experiment-freeze-manifest.json"
    out_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Wrote {out_path} ({len(manifest['sha256_checksums']['engine_modules'])} engine files)")


if __name__ == "__main__":
    main()
