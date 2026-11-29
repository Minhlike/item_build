from __future__ import annotations

import csv
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, TypeAdapter

from .knowledge import KnowledgeAdapter

PLACEHOLDER_EVIDENCE = {"", "pending_screenshot", "none", "tbd", "n/a", "pending"}
PLACEHOLDER_RESULTS = {"", "pending_user_observation", "pending", "tbd"}


@dataclass(frozen=True)
class TrialSpec:
    trial_id: str
    split: Literal["calibration", "validation"]
    required_measurements: tuple[str, ...]
    solo_feasible: bool
    roi_tier: int
    description: str


DATASET_D_SPEC: dict[str, TrialSpec] = {
    "D-01": TrialSpec("D-01", "calibration", ("max_hp", "armor", "magic_defense"), True, 1, "Chỉ số gốc Thane tại bảng chỉ số (cấp 1/9/12/15)"),
    "D-02": TrialSpec("D-02", "calibration", ("trigger_hp_ratio", "heal_total_hp", "passive_icd_s"), True, 1, "Nội tại Thane: ngưỡng %HP, tổng hồi, thời gian hồi"),
    "D-03": TrialSpec("D-03", "calibration", ("troy_shield_hp", "ooc_refresh_s"), True, 1, "Huân chương Troy: lá chắn phép theo cấp và thời gian OOC"),
    "D-04": TrialSpec("D-04", "calibration", ("gaia_heal_hp", "gaia_icd_s"), True, 1, "Giáp Gaia: lượng hồi 2 giây và ICD"),
    "D-05": TrialSpec("D-05", "calibration", ("baseline_hit_dmg", "reduced_hit_dmg"), True, 2, "Giày hộ vệ vs Khiên thất truyền trước đòn đánh thường"),
    "D-06": TrialSpec("D-06", "calibration", ("heal_without_ra", "heal_with_ra"), False, 3, "Áo choàng thần Ra: giảm hồi phục 40% khi Hỏa diệm trúng"),
    "D-07": TrialSpec("D-07", "calibration", ("in_combat_tick_hp", "ooc_tick_hp"), True, 1, "Phù chú trường sinh: nhịp hồi 1% trong giao tranh vs 4% OOC"),
    "D-08": TrialSpec("D-08", "calibration", ("shop_price_gold", "ktq_shield_hp"), True, 1, "Khiên Thánh Quang: giá cửa hàng VN & lá chắn tạo ra"),
    "D-09": TrialSpec("D-09", "calibration", ("than_khien_shield_hp",), False, 2, "Đại địa thần khiên lượng lá chắn / Mở trói giải khống"),
    "D-10": TrialSpec("D-10", "calibration", ("reveal_duration_s",), False, 3, "Đại địa ma nhãn: thời gian phát hiện tàng hình"),
    "D-11": TrialSpec("D-11", "calibration", ("raw_damage", "observed_damage", "target_armor"), True, 1, "Công thức giáp và xuyên giáp theo cấp/lượng giáp"),
    "D-12": TrialSpec("D-12", "calibration", ("displayed_cdr_ratio",), True, 1, "Trần giảm hồi chiêu (CDR cap) trên bảng chỉ số"),
    "D-13": TrialSpec("D-13", "validation", ("troy_wave2_hp_after", "gaia_wave2_hp_after"), True, 2, "Giao tranh 2 đợt liên tiếp sau khi Troy vỡ ở đợt 1"),
    "D-14": TrialSpec("D-14", "validation", ("hp_loss_phu_chu", "hp_loss_ktt"), False, 3, "Sát thương chuẩn %HP (Florentino) giữa Phù chú và Khiên thất truyền"),
    "D-15": TrialSpec("D-15", "validation", ("shield_without_ra", "shield_with_ra"), False, 3, "Kiểm tra giảm hồi không làm giảm lá chắn"),
    "D-16": TrialSpec("D-16", "validation", ("crit_dmg_kien_cuong", "crit_dmg_ho_ve"), True, 2, "Sát thương chí mạng trước Giày hộ vệ vs Giày kiên cường"),
    "D-17": TrialSpec("D-17", "validation", ("combined_heal_observed",), False, 3, "Tương tác Cứu viện + Giáp Gaia dưới cửa sổ giảm hồi"),
    "D-18": TrialSpec("D-18", "validation", ("hp_after_path_a", "hp_after_path_b"), True, 2, "So sánh thực chiến slot 3-4 tại mốc ~6.850 vàng"),
}

CALIBRATION_IDS = {k for k, v in DATASET_D_SPEC.items() if v.split == "calibration"}
VALIDATION_IDS = {k for k, v in DATASET_D_SPEC.items() if v.split == "validation"}


class DatasetDObservation(BaseModel):
    trial_id: str = Field(pattern=r"^D-[0-9]{2}$")
    condition_id: str = Field(default="default", min_length=1)
    repeat_index: int = Field(default=1, ge=1)
    split: Literal["calibration", "validation"]
    calibration_status: Literal["calibration_pending", "observed_in_practice"]
    patch_id: str
    hero: str
    hero_level: int = Field(ge=1, le=15)
    items: list[str]
    runes: str
    enchantments: str
    max_hp: float | None = Field(default=None, gt=0)
    hp_before: float = Field(ge=0)
    hp_after: float = Field(ge=0)
    damage_type: Literal["physical", "magic", "true", "mixed", "none"]
    damage_source: str
    passive_state: str
    shield_state: str
    trigger_time_s: float = Field(ge=0)
    trigger_condition: str
    measurements: dict[str, float] = Field(default_factory=dict)
    observed_result: str
    evidence_ref: str
    confounders: str


def _validate_physics_and_spec(obs: DatasetDObservation, line_no: int) -> None:
    spec = DATASET_D_SPEC.get(obs.trial_id)
    if spec is None:
        raise ValueError(f"Dòng {line_no}: trial_id '{obs.trial_id}' không nằm trong D-01..D-18.")
    if obs.split != spec.split:
        raise ValueError(
            f"Dòng {line_no}: {obs.trial_id} bắt buộc thuộc split '{spec.split}', nhưng nhận '{obs.split}'."
        )
    if obs.max_hp is not None:
        if obs.hp_before > obs.max_hp + 1e-6 or obs.hp_after > obs.max_hp + 1e-6:
            raise ValueError(
                f"Dòng {line_no} ({obs.trial_id}): hp_before/hp_after vượt quá max_hp ({obs.max_hp})."
            )

    if obs.calibration_status != "observed_in_practice":
        return

    ev_clean = obs.evidence_ref.strip().lower()
    if ev_clean in PLACEHOLDER_EVIDENCE:
        raise ValueError(f"Dòng {line_no} ({obs.trial_id}): thiếu bằng chứng ảnh/video thực tế (`evidence_ref`).")
    res_clean = obs.observed_result.strip().lower()
    if res_clean in PLACEHOLDER_RESULTS:
        raise ValueError(f"Dòng {line_no} ({obs.trial_id}): `observed_result` vẫn là placeholder.")

    if obs.trial_id != "D-01" and obs.hp_before <= 0:
        raise ValueError(f"Dòng {line_no} ({obs.trial_id}): hp_before phải > 0 khi đã quan sát.")

    missing_keys = [k for k in spec.required_measurements if k not in obs.measurements]
    if missing_keys:
        raise ValueError(
            f"Dòng {line_no} ({obs.trial_id}): thiếu trường định lượng bắt buộc trong `measurements`: {missing_keys}."
        )

    m = obs.measurements
    for mk, mv in m.items():
        if mv < 0:
            raise ValueError(f"Dòng {line_no} ({obs.trial_id}): giá trị đo '{mk}' không được âm ({mv}).")

    if obs.trial_id == "D-02" and not (0.0 < m["trigger_hp_ratio"] < 1.0):
        raise ValueError(f"Dòng {line_no} (D-02): trigger_hp_ratio phải trong (0, 1).")
    if obs.trial_id == "D-06" and m["heal_with_ra"] > m["heal_without_ra"] + 1e-6:
        raise ValueError(f"Dòng {line_no} (D-06): heal_with_ra không thể lớn hơn heal_without_ra.")
    if obs.trial_id == "D-07" and m["ooc_tick_hp"] <= m["in_combat_tick_hp"]:
        raise ValueError(f"Dòng {line_no} (D-07): nhịp hồi OOC phải lớn hơn nhịp trong giao tranh.")
    if obs.trial_id == "D-11":
        if m["raw_damage"] <= 0:
            raise ValueError(f"Dòng {line_no} (D-11): raw_damage phải > 0.")
        if m["observed_damage"] > m["raw_damage"] + 1e-6:
            raise ValueError(f"Dòng {line_no} (D-11): observed_damage không thể lớn hơn raw_damage.")
    if obs.trial_id == "D-12" and not (0.0 < m["displayed_cdr_ratio"] <= 0.50):
        raise ValueError(f"Dòng {line_no} (D-12): displayed_cdr_ratio ngoài miền hợp lệ (0, 0.50].")
    if obs.trial_id == "D-15" and abs(m["shield_with_ra"] - m["shield_without_ra"]) > m["shield_without_ra"] * 0.05 + 1.0:
        raise ValueError(f"Dòng {line_no} (D-15): lá chắn sai lệch bất thường khi bật Ra.")


def load_validated_rows(path: Path, knowledge: KnowledgeAdapter) -> list[DatasetDObservation]:
    if not path.exists():
        raise FileNotFoundError(f"Không tìm thấy tệp Dataset D: {path}")

    adapter = TypeAdapter(DatasetDObservation)
    rows: list[DatasetDObservation] = []
    seen_keys: set[tuple[str, str, int]] = set()
    for line_no, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        stripped = raw.strip()
        if not stripped:
            continue
        obs = adapter.validate_json(stripped)
        if obs.patch_id != knowledge.patch_id:
            raise ValueError(
                f"Dòng {line_no} ({obs.trial_id}): patch_id '{obs.patch_id}' khác bản hiện hành '{knowledge.patch_id}'."
            )
        key = (obs.trial_id, obs.condition_id, obs.repeat_index)
        if key in seen_keys:
            raise ValueError(f"Trùng khóa phép thử tại dòng {line_no}: {key}.")
        seen_keys.add(key)
        for iid in obs.items:
            if iid not in knowledge.items:
                raise ValueError(f"Trang bị không hợp lệ tại {obs.trial_id}: {iid}.")
        _validate_physics_and_spec(obs, line_no)
        rows.append(obs)
    return rows


def validate_dataset_d(path: Path, knowledge: KnowledgeAdapter) -> dict[str, Any]:
    """Strictly validate Dataset D schema, splits, patch, physics, evidence & readiness."""
    rows = load_validated_rows(path, knowledge)

    cal_obs = [r for r in rows if r.split == "calibration" and r.calibration_status == "observed_in_practice"]
    cal_pending = [r for r in rows if r.split == "calibration" and r.calibration_status == "calibration_pending"]
    val_obs = [r for r in rows if r.split == "validation" and r.calibration_status == "observed_in_practice"]
    val_pending = [r for r in rows if r.split == "validation" and r.calibration_status == "calibration_pending"]

    cal_ids_done = {r.trial_id for r in cal_obs}
    val_ids_done = {r.trial_id for r in val_obs}
    missing_cal = sorted(CALIBRATION_IDS - cal_ids_done)
    missing_val = sorted(VALIDATION_IDS - val_ids_done)

    ready_cal = len(missing_cal) == 0 and len(cal_pending) == 0
    ready_acc = ready_cal and len(missing_val) == 0 and len(val_pending) == 0

    return {
        "path": str(path),
        "patch_id": knowledge.patch_id,
        "total_rows": len(rows),
        "observed_in_practice": len(cal_obs) + len(val_obs),
        "calibration_pending": len(cal_pending) + len(val_pending),
        "calibration_unique_ids_done": len(cal_ids_done),
        "validation_unique_ids_done": len(val_ids_done),
        "missing_calibration_ids": missing_cal,
        "missing_validation_ids": missing_val,
        "ready_for_calibration": ready_cal,
        "ready_for_empirical_acceptance": ready_acc,
    }


def load_calibration_observations(path: Path, knowledge: KnowledgeAdapter) -> list[DatasetDObservation]:
    """Load strictly ONLY D-01..D-12 calibration rows (never exposes D-13..D-18 validation)."""
    rows = load_validated_rows(path, knowledge)
    return [r for r in rows if r.split == "calibration" and r.calibration_status == "observed_in_practice"]


def load_validation_observations(path: Path, knowledge: KnowledgeAdapter) -> list[DatasetDObservation]:
    """Load strictly ONLY D-13..D-18 held-out validation rows."""
    rows = load_validated_rows(path, knowledge)
    return [r for r in rows if r.split == "validation" and r.calibration_status == "observed_in_practice"]


def _parse_measurements_kv(raw: str) -> dict[str, float]:
    out: dict[str, float] = {}
    for part in raw.replace(",", ";").split(";"):
        piece = part.strip()
        if not piece:
            continue
        if "=" not in piece:
            raise ValueError(f"Cặp đo không đúng định dạng key=value: {piece!r}")
        k, v = piece.split("=", 1)
        out[k.strip()] = float(v.strip())
    return out


def import_dataset_d_csv(
    csv_path: Path,
    out_jsonl_path: Path,
    knowledge: KnowledgeAdapter,
) -> dict[str, Any]:
    """Convert user-friendly CSV form into validated Dataset D JSONL (no manual JSON editing)."""
    if not csv_path.exists():
        raise FileNotFoundError(f"Không tìm thấy tệp CSV: {csv_path}")

    records: list[str] = []
    with csv_path.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        for row in reader:
            tid = (row.get("trial_id") or "").strip()
            if not tid:
                continue
            spec = DATASET_D_SPEC.get(tid)
            if spec is None:
                raise ValueError(f"trial_id không hợp lệ trong CSV: {tid}")
            items_raw = (row.get("items") or "").strip()
            items = [x.strip() for x in items_raw.replace(";", "|").split("|") if x.strip()]
            max_hp_raw = (row.get("max_hp") or "").strip()
            payload = {
                "trial_id": tid,
                "condition_id": (row.get("condition_id") or "default").strip() or "default",
                "repeat_index": int((row.get("repeat_index") or "1").strip() or "1"),
                "split": spec.split,
                "calibration_status": (row.get("calibration_status") or "calibration_pending").strip(),
                "patch_id": knowledge.patch_id,
                "hero": (row.get("hero") or "thane").strip() or "thane",
                "hero_level": int(row["hero_level"]),
                "items": items,
                "runes": (row.get("runes") or "khong-ngoc").strip() or "khong-ngoc",
                "enchantments": (row.get("enchantments") or "khong-phu-hieu").strip() or "khong-phu-hieu",
                "max_hp": float(max_hp_raw) if max_hp_raw else None,
                "hp_before": float(row.get("hp_before") or 0),
                "hp_after": float(row.get("hp_after") or 0),
                "damage_type": (row.get("damage_type") or "none").strip(),
                "damage_source": (row.get("damage_source") or "practice").strip(),
                "passive_state": (row.get("passive_state") or "inactive").strip(),
                "shield_state": (row.get("shield_state") or "none").strip(),
                "trigger_time_s": float(row.get("trigger_time_s") or 0),
                "trigger_condition": (row.get("trigger_condition") or spec.description).strip(),
                "measurements": _parse_measurements_kv(row.get("measurements_kv") or ""),
                "observed_result": (row.get("observed_result") or "").strip(),
                "evidence_ref": (row.get("evidence_ref") or "").strip(),
                "confounders": (row.get("confounders") or "none").strip(),
            }
            records.append(json.dumps(payload, ensure_ascii=False))

    out_jsonl_path.parent.mkdir(parents=True, exist_ok=True)
    out_jsonl_path.write_text("\n".join(records) + ("\n" if records else ""), encoding="utf-8")
    return validate_dataset_d(out_jsonl_path, knowledge)
