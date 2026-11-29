from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, TypeAdapter

from .knowledge import KnowledgeAdapter


class DatasetDObservation(BaseModel):
    trial_id: str = Field(pattern=r"^D-[0-9]{2}$")
    split: Literal["calibration", "validation"]
    calibration_status: Literal["calibration_pending", "observed_in_practice"]
    patch_id: str
    hero: str
    hero_level: int = Field(ge=1, le=15)
    items: list[str]
    runes: str
    enchantments: str
    hp_before: float = Field(ge=0)
    hp_after: float = Field(ge=0)
    damage_type: Literal["physical", "magic", "true", "mixed", "none"]
    damage_source: str
    passive_state: str
    shield_state: str
    trigger_time_s: float = Field(ge=0)
    trigger_condition: str
    observed_result: str
    evidence_ref: str
    confounders: str


def validate_dataset_d(path: Path, knowledge: KnowledgeAdapter) -> dict[str, object]:
    """Validate a Dataset D JSONL file against the practice-room protocol schema."""
    if not path.exists():
        raise FileNotFoundError(f"Không tìm thấy tệp Dataset D: {path}")

    adapter = TypeAdapter(DatasetDObservation)
    rows: list[DatasetDObservation] = []
    seen_ids: set[str] = set()
    for line_no, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        stripped = raw.strip()
        if not stripped:
            continue
        obs = adapter.validate_json(stripped)
        if obs.trial_id in seen_ids:
            raise ValueError(f"Trùng trial_id tại dòng {line_no}: {obs.trial_id}")
        seen_ids.add(obs.trial_id)
        for iid in obs.items:
            if iid not in knowledge.items:
                raise ValueError(f"Trang bị không hợp lệ tại {obs.trial_id}: {iid}")
        rows.append(obs)

    observed_count = sum(1 for r in rows if r.calibration_status == "observed_in_practice")
    pending_count = sum(1 for r in rows if r.calibration_status == "calibration_pending")
    return {
        "path": str(path),
        "total_rows": len(rows),
        "observed_in_practice": observed_count,
        "calibration_pending": pending_count,
        "calibration_split": sum(1 for r in rows if r.split == "calibration"),
        "validation_split": sum(1 for r in rows if r.split == "validation"),
        "ready_for_calibration": observed_count >= 12 and pending_count == 0,
    }
