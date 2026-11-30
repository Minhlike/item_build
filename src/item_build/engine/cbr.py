from __future__ import annotations

import json
import math
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .constraints import validate_items
from .knowledge import KnowledgeAdapter, resolve_engine_data_path
from .mechanism_graph import TeamMechanismSummary
from .symbolic import SymbolicReport

CBR_FEATURE_NAMES: tuple[str, ...] = (
    "phys_norm",
    "magic_norm",
    "magic_burst_norm",
    "magic_poke_norm",
    "fixed_true_norm",
    "hp_true_norm",
    "real_heal_norm",
    "ra_app_norm",
    "shield_norm",
    "cleansable_cc_norm",
    "suppression_flag",
    "true_stealth_flag",
    "as_dep_ratio",
    "missing_ratio",
)


def extract_mechanism_signature(summary: TeamMechanismSummary) -> tuple[float, ...]:
    """Compute a permutation-invariant 14-D normalized mechanism feature vector."""
    return (
        round(min(1.0, summary.physical_pressure / 3.0), 4),
        round(min(1.0, summary.magic_pressure / 3.0), 4),
        round(min(1.0, summary.magic_burst_pressure / 1.5), 4),
        round(min(1.0, summary.magic_poke_pressure / 1.5), 4),
        round(min(1.0, summary.fixed_true_pressure / 1.5), 4),
        round(min(1.0, summary.hp_true_pressure / 1.5), 4),
        round(min(1.0, summary.real_heal_pressure / 2.0), 4),
        round(max(0.0, min(1.0, summary.ra_applicability)), 4),
        round(min(1.0, summary.shield_pressure / 2.0), 4),
        round(min(1.0, summary.cleansable_cc_pressure / 2.0), 4),
        1.0 if summary.suppression_heroes else 0.0,
        1.0 if summary.true_stealth_heroes else 0.0,
        round(min(1.0, len(summary.as_dependent_carries) / 3.0), 4),
        round(min(1.0, summary.missing_enemy_slots / 5.0), 4),
    )


def _mechanism_similarity(a: tuple[float, ...], b: tuple[float, ...]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    cos = dot / (na * nb) if na > 1e-9 and nb > 1e-9 else 0.0
    l1 = sum(abs(x - y) for x, y in zip(a, b, strict=True)) / len(a)
    return round(0.60 * cos + 0.40 * (1.0 - l1), 5)


@dataclass(frozen=True)
class RetrievedCase:
    case_ref: str
    enemies: tuple[str, ...]
    items: tuple[str, ...]
    similarity: float
    source: str
    category: str


class CaseBasedReasoner:
    """Mechanism-based Retrieve -> Reuse -> Revise -> Retain engine over dev cases."""

    def __init__(self, knowledge: KnowledgeAdapter, *, extra_store_path: Path | None = None):
        self.knowledge = knowledge
        self.cases: list[dict[str, Any]] = []
        base_path = resolve_engine_data_path("cbr_dev_cases.json")
        if base_path.exists():
            data = json.loads(base_path.read_text(encoding="utf-8"))
            self.cases.extend(data.get("cases", []))
        self.retain_path = extra_store_path or (knowledge.root / ".local" / "cbr_retained_cases.jsonl")
        if self.retain_path.exists():
            for line in self.retain_path.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if line:
                    try:
                        self.cases.append(json.loads(line))
                    except json.JSONDecodeError:
                        continue

    def retrieve(
        self,
        summary: TeamMechanismSummary,
        *,
        top_k: int = 5,
        exclude_enemy_sets: set[frozenset[str]] | None = None,
    ) -> list[RetrievedCase]:
        q_sig = extract_mechanism_signature(summary)
        excluded = exclude_enemy_sets or set()
        scored: list[RetrievedCase] = []
        for rec in self.cases:
            e_set = frozenset(rec["enemies"])
            if e_set in excluded:
                continue
            r_sig = tuple(float(x) for x in rec["signature"])
            sim = _mechanism_similarity(q_sig, r_sig)
            scored.append(
                RetrievedCase(
                    case_ref=str(rec["case_ref"]),
                    enemies=tuple(sorted(rec["enemies"])),
                    items=tuple(rec["items"]),
                    similarity=sim,
                    source=str(rec.get("source", "dev_reference")),
                    category=str(rec.get("category", "general")),
                )
            )
        scored.sort(key=lambda r: (-r.similarity, r.case_ref))
        return scored[:top_k]

    def _swap_mr_consistent(self, core: list[str], mr_item: str) -> list[str]:
        other_mr = "giap-gaia" if mr_item == "huan-chuong-troy" else "huan-chuong-troy"
        out = [x for x in core]
        if mr_item in out:
            return out
        if other_mr in out:
            idx = out.index(other_mr)
            out[idx] = mr_item
            return out
        return out

    def reuse_and_revise(
        self,
        retrieved: list[RetrievedCase],
        summary: TeamMechanismSummary,
        report: SymbolicReport,
        knowledge: KnowledgeAdapter,
        *,
        bought_items: list[str] = (),
        rune_cdr: float = 0.0,
    ) -> list[list[str]]:
        """Adapt top retrieved mechanism-neighbor builds to the target team's symbolic conditions."""
        candidates: list[list[str]] = []
        seen: set[tuple[str, ...]] = set()

        def _try_add(build: list[str]) -> None:
            if bought_items and any(build[i] != bt for i, bt in enumerate(bought_items[:6])):
                return
            if validate_items(build, knowledge, rune_cdr=rune_cdr):
                return
            t = tuple(build)
            if t not in seen:
                seen.add(t)
                candidates.append(build)

        mr_pref = "huan-chuong-troy" if report.prefer_troy_over_gaia is True else "giap-gaia"
        fallback_arm = report.preferred_as_item

        for rc in retrieved[:4]:
            base = list(rc.items)
            _try_add(base)

            sup = base[0]
            boot = base[1]
            core = list(base[2:])

            # Adapt support & boots strictly from SymbolicReport preconditions
            if summary.true_stealth_heroes:
                sup_ad = "dai-dia-ma-nhan"
            elif report.preferred_supports:
                sup_ad = report.preferred_supports[0]
            else:
                sup_ad = sup
            boot_ad = report.preferred_boots[0] if report.preferred_boots else boot

            # Enforce Gaia/Troy choice aligned to burst vs poke
            if report.prefer_troy_over_gaia is not None and ("giap-gaia" in core or "huan-chuong-troy" in core):
                core = self._swap_mr_consistent(core, mr_pref)

            # Enforce MR by slot 3-4 when magic threat is real
            if report.require_mr_by_slot4 and not any(m in core[:2] for m in ("giap-gaia", "huan-chuong-troy")):
                if mr_pref in core[2:]:
                    core.remove(mr_pref)
                    core.insert(1, mr_pref)
                else:
                    core = self._swap_mr_consistent(core, mr_pref)
                    if mr_pref not in core[:2]:
                        core[1] = mr_pref

            # Enforce Anti-heal adaptation (insert Ra if needed+applicable; drop Ra if unnecessary)
            if report.need_anti_heal_early and "ao-choang-than-ra" not in core[:2]:
                if "ao-choang-than-ra" in core:
                    core.remove("ao-choang-than-ra")
                core.insert(0, "ao-choang-than-ra")
                core = core[:4]
                if report.require_mr_by_slot4 and not any(m in core[:2] for m in ("giap-gaia", "huan-chuong-troy")):
                    core[1] = mr_pref
            elif not report.need_anti_heal and "ao-choang-than-ra" in core:
                idx = core.index("ao-choang-than-ra")
                repl = (
                    mr_pref
                    if report.require_mr_by_slot4 and not any(m in core for m in ("giap-gaia", "huan-chuong-troy"))
                    else fallback_arm
                )
                if repl in core:
                    repl = "khien-thanh-quang" if "khien-thanh-quang" not in core else "phu-chu-truong-sinh"
                if repl not in core:
                    core[idx] = repl

            # Ensure KHT vs KTT doesn't violate unique group 'linh-gac'
            if "khien-huyen-thoai" in core and "khien-that-truyen" in core:
                keep = report.preferred_as_item
                drop = "khien-that-truyen" if keep == "khien-huyen-thoai" else "khien-huyen-thoai"
                idx = core.index(drop)
                core[idx] = "giap-ho-menh" if "giap-ho-menh" not in core else "phu-chu-truong-sinh"

            _try_add([sup_ad, boot_ad, *core[:4]])
            if len(report.preferred_boots) > 1:
                _try_add([sup_ad, report.preferred_boots[1], *core[:4]])
            _try_add([sup, boot, *core[:4]])

        return candidates

    def retain(
        self,
        enemies: list[str],
        items: list[str],
        summary: TeamMechanismSummary,
        knowledge: KnowledgeAdapter,
        *,
        source: str = "retained_verified",
        category: str = "runtime",
    ) -> Path | None:
        if validate_items(items, knowledge):
            return None
        rec = {
            "case_ref": f"ret-{datetime.now(UTC).strftime('%Y%m%d%H%M%S')}",
            "category": category,
            "enemies": sorted(enemies),
            "items": list(items),
            "signature": list(extract_mechanism_signature(summary)),
            "source": source,
        }
        self.retain_path.parent.mkdir(parents=True, exist_ok=True)
        with self.retain_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        self.cases.append(rec)
        return self.retain_path
