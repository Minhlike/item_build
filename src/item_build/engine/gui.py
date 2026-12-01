from __future__ import annotations

from enum import StrEnum
from pathlib import Path
from typing import Any

from ..retrieval import HeroLookupError, normalize
from .constraints import RuneAllocation, compute_rune_stats, thane_rune_page_name
from .optimizer import SAVED_PRESETS
from .service import AdviceRequest, AdviceResponse, ItemRecommendation, ThaneEngine


class UiState(StrEnum):
    EMPTY = "empty"
    TYPING = "typing"
    READY = "ready"
    LOADING = "loading"
    RESULT = "result"
    STALE = "stale"
    ERROR = "error"


UI_STATE_LABELS: dict[UiState, str] = {
    UiState.EMPTY: "Chưa nhập đội hình",
    UiState.TYPING: "Đang nhập",
    UiState.READY: "Sẵn sàng tư vấn",
    UiState.LOADING: "Đang xử lý",
    UiState.RESULT: "Có kết quả",
    UiState.STALE: "Kết quả không còn khớp đầu vào",
    UiState.ERROR: "Lỗi",
}

FLOWBORN_DISPLAY_NAMES: dict[str, str] = {
    "flowborn": "Flowborn (AD)",
    "flowborn-2": "Flowborn (Mid)",
}

FLOWBORN_ENGINE_TOKENS: dict[str, str] = {
    "flowborn": "Flowborn ADC",
    "flowborn-2": "flowborn-2",
}

FLOWBORN_EXPLICIT_ALIASES: dict[str, str] = {
    "flowbornad": "flowborn",
    "flowbornadc": "flowborn",
    "flowbornxathu": "flowborn",
    "flowbornmarksman": "flowborn",
    "flowborn1": "flowborn",
    "flowbornmid": "flowborn-2",
    "flowbornphapsu": "flowborn-2",
    "flowbornmage": "flowborn-2",
    "flowborn2": "flowborn-2",
}

ENCHANTMENT_NODE_NAMES: dict[str, str] = {
    "am-kich": "Ám kích",
    "bi-quyet": "Bí quyết",
    "bom-mau": "Bơm máu",
    "canh-gac": "Canh gác",
    "chuyen-sinh": "Chuyển sinh",
    "co-thu": "Cố thủ",
    "cuong-cong": "Cường công",
    "cuu-vien": "Cứu viện",
    "dau-khi": "Đấu khí",
    "du-anh": "Dư ảnh",
    "du-hiep": "Du hiệp",
    "hap-huyet": "Hấp huyết",
    "luyen-kim": "Luyện kim",
    "ma-chu": "Ma chú",
    "ma-hoa": "Ma hỏa",
    "ma-tinh": "Ma tính",
    "mat-ngu": "Mật ngữ",
    "moc-giap": "Mộc giáp",
    "nhay-ben": "Nhạy bén",
    "qua-cau-bang-suong": "Quả cầu băng sương",
    "san-nha": "Sân nhà",
    "sieu-hoi-mau": "Siêu hồi máu",
    "sinh-ton": "Sinh tồn",
    "sung-man": "Sung mãn",
    "than-quang": "Thần quang",
    "thanh-chau": "Thánh châu",
    "thanh-thuan": "Thánh thuẫn",
    "tho-san": "Thợ săn",
    "tinh-linh": "Tinh linh",
    "troi-buoc": "Trói buộc",
    "tuong-phan": "Tương phản",
    "uy-ap": "Uy áp",
    "xuyen-tam": "Xuyên tâm",
}

GAME_PHASE_LABEL_TO_CODE: dict[str, str | None] = {
    "Tự động": None,
    "Đầu trận": "early",
    "Giữa trận": "mid",
    "Cuối trận": "late",
    "": None,
    "early": "early",
    "mid": "mid",
    "late": "late",
}

MATCH_STATE_LABEL_TO_CODE: dict[str, str | None] = {
    "Tự động": None,
    "Đang dẫn": "ahead",
    "Cân bằng": "even",
    "Đang thua": "behind",
    "": None,
    "ahead": "ahead",
    "even": "even",
    "behind": "behind",
}

EVIDENCE_LAYER_VI: dict[str, str] = {
    "LIVE_VN": "Đã xác minh (VN)",
    "official_undated_or_unresolved": "Tham chiếu (ước tính)",
    "community_or_unverified": "Cộng đồng (ước tính)",
    "inference": "Suy diễn",
    "conflict": "Nguồn chưa thống nhất",
    "unknown": "Chưa rõ",
}

RUNE_COLOR_VI: dict[str, str] = {
    "red": "Đỏ",
    "purple": "Tím",
    "green": "Xanh",
}

USER_CONFIRMED_VN_PRICES: dict[str, int] = {
    "khien-thanh-quang": 2040,
}

# Canonical mapping from engine stat.* keys -> (unified_key, Vietnamese_label, is_percent_ratio, sort_order)
RUNE_STAT_SPEC: dict[str, tuple[str, str, bool, int]] = {
    "stat.hp": ("hp", "Máu tối đa", False, 3),
    "stat.armor": ("armor", "Giáp", False, 2),
    "stat.magic-defense": ("magic_defense", "Giáp phép", False, 8),
    "stat.attack-speed": ("attack_speed", "Tốc đánh", True, 6),
    "stat.cooldown-reduction": ("cdr", "Giảm hồi chiêu", True, 7),
    "stat.cdr": ("cdr", "Giảm hồi chiêu", True, 7),
    "stat.move": ("move_speed", "Tốc chạy", True, 4),
    "stat.move-speed": ("move_speed", "Tốc chạy", True, 4),
    "stat.regen": ("regen", "Hồi máu/5s", False, 5),
    "stat.hp-regen": ("regen", "Hồi máu/5s", False, 5),
    "stat.ad": ("ad", "Công vật lý", False, 1),
    "stat.attack-damage": ("ad", "Công vật lý", False, 1),
    "stat.ap": ("ap", "Công phép", False, 9),
    "stat.flat-armor-pen": ("armor_pen", "Xuyên giáp", False, 10),
    "stat.armor-penetration": ("armor_pen", "Xuyên giáp", False, 10),
    "stat.flat-magic-pen": ("magic_pen", "Xuyên giáp phép", False, 11),
    "stat.magic-penetration": ("magic_pen", "Xuyên giáp phép", False, 11),
    "stat.crit": ("crit", "Tỉ lệ chí mạng", True, 12),
    "stat.crit-damage": ("crit_dmg", "ST chí mạng", True, 13),
    "stat.lifesteal": ("lifesteal", "Hút máu", True, 14),
    "stat.spell-lifesteal": ("spell_lifesteal", "Hút máu phép", True, 15),
}

MAX_ENEMIES = 5


def _fmt_num_vi(value: float) -> str:
    if abs(value - round(value)) < 1e-6:
        return f"{int(round(value)):,}".replace(",", ".")
    return f"{value:.1f}".rstrip("0").rstrip(".").replace(".", ",")


def _format_rune_stat_value(key: str, raw_value: float) -> tuple[str, str, int] | None:
    spec = RUNE_STAT_SPEC.get(key)
    if spec is None:
        return None
    _, label, is_pct, order = spec
    if is_pct:
        pct_val = raw_value * 100.0
        return label, f"+{_fmt_num_vi(pct_val)}%", order
    return label, f"+{_fmt_num_vi(raw_value)}", order


def _fmt_gold(price: int | None, price_status: str, item_id: str | None = None) -> tuple[str, str, bool]:
    """Return (card_price_display, tooltip_price_status_vi, is_verified)."""
    if price is None or price_status in {"unknown", "conflict"}:
        return "—", EVIDENCE_LAYER_VI.get(price_status, "Chưa rõ"), False
    formatted = f"{price:,}".replace(",", ".")
    if price_status == "LIVE_VN":
        return f"{formatted}g", EVIDENCE_LAYER_VI["LIVE_VN"], True
    if item_id and USER_CONFIRMED_VN_PRICES.get(item_id) == price:
        return f"{formatted}g", "Người dùng xác nhận (VN)", True
    return f"~{formatted}g (ước tính)", EVIDENCE_LAYER_VI.get(price_status, "Ước tính"), False


class GuiController:
    """Headless-testable controller & presentation formatter for the Windows Thane SP desktop UI."""

    def __init__(self, root: Path):
        self.engine = ThaneEngine(root)
        self.last_response: AdviceResponse | None = None
        self.selected_hero_ids: list[str] = []
        self.ui_state: UiState = UiState.EMPTY
        self.is_result_fresh: bool = False
        self.request_seq: int = 0
        self.last_error: str | None = None
        self._enchantment_notes = self._index_enchantment_notes()

    def _index_enchantment_notes(self) -> dict[str, str]:
        notes: dict[str, str] = {}
        try:
            ench_entries = self.engine.knowledge.repo.read_file(
                self.engine.knowledge.repo.catalogs["enchantments"]
            )["entries"]
        except Exception:
            return notes
        for branch_entry in ench_entries.values():
            for source_key in ("live", "candidates"):
                bucket = branch_entry.get(source_key, {})
                for prop, raw_val in bucket.items():
                    if not prop.startswith("tier-"):
                        continue
                    parts = prop.split(".")
                    if len(parts) < 2:
                        continue
                    node_id = parts[1]
                    if node_id in notes:
                        continue
                    fact = raw_val[0] if isinstance(raw_val, list) and raw_val else raw_val
                    val = fact.get("value") if isinstance(fact, dict) else None
                    if isinstance(val, dict):
                        txt = val.get("detail") or val.get("trigger")
                        if isinstance(txt, str) and txt.strip():
                            notes[node_id] = txt.strip()
        return notes

    def hero_display_name(self, hero_id: str) -> str:
        if hero_id in FLOWBORN_DISPLAY_NAMES:
            return FLOWBORN_DISPLAY_NAMES[hero_id]
        return self.engine.knowledge.hero_name(hero_id)

    def hero_engine_token(self, hero_id: str) -> str:
        return FLOWBORN_ENGINE_TOKENS.get(hero_id, hero_id)

    def enchantment_node_name(self, node_id: str) -> str:
        return ENCHANTMENT_NODE_NAMES.get(node_id, node_id.replace("-", " ").title())

    def _parse_alt_spell(self, raw_alt: str | None) -> dict[str, str] | None:
        if not raw_alt or not raw_alt.strip():
            return None
        text = raw_alt.strip()
        spell_id = ""
        note = ""
        if " (" in text and text.endswith(")"):
            head, tail = text.split(" (", 1)
            spell_id = head.strip()
            note = tail[:-1].strip()
        else:
            spell_id = text
        if spell_id in self.engine.knowledge.spells:
            spell_name = self.engine.knowledge.spells[spell_id]["name"]
        else:
            spell_name = spell_id
        return {"id": spell_id, "name": spell_name, "note": note}

    def autocomplete(self, text: str, limit: int = 8) -> list[tuple[str, str]]:
        """Legacy autocomplete helper preserved for existing tests & CLI callers."""
        if "," in text:
            token = text.rsplit(",", 1)[-1].strip()
        else:
            token = text.strip()
        if not token:
            return []
        return self.engine.knowledge.suggest_heroes(token, limit=limit)

    def apply_suggestion(self, current_text: str, hero_name: str) -> str:
        """Legacy comma-delimited suggestion applicator preserved for existing tests."""
        if "," in current_text:
            prefix = current_text.rsplit(",", 1)[0].rstrip()
            parts = [p.strip() for p in prefix.split(",") if p.strip()]
            parts.append(hero_name)
            return ", ".join(parts) + ", "
        return f"{hero_name}, "

    def suggest_draft_heroes(
        self,
        query: str,
        *,
        exclude_ids: set[str] | list[str] | None = None,
        limit: int = 7,
    ) -> list[dict[str, str]]:
        """Suggest canonical heroes for chip input, surfacing Flowborn (AD) and Flowborn (Mid) explicitly."""
        excluded = set(exclude_ids if exclude_ids is not None else self.selected_hero_ids)
        if len(excluded) >= MAX_ENEMIES:
            return []
        q = normalize(query)
        if not q:
            return []

        raw_matches = self.engine.knowledge.suggest_heroes(query, limit=limit + 6)
        out: list[dict[str, str]] = []
        seen: set[str] = set()
        for hid, _ in raw_matches:
            if hid in excluded or hid in seen:
                continue
            seen.add(hid)
            subtitle = ""
            if hid == "flowborn":
                subtitle = "Biến thể Xạ thủ (AD)"
            elif hid == "flowborn-2":
                subtitle = "Biến thể Pháp sư (Mid)"
            out.append({"id": hid, "name": self.hero_display_name(hid), "subtitle": subtitle})

        # Ensure both unselected Flowborn variants appear whenever user searches Flowborn
        if "flowborn" in q or q in {"flo", "flow"}:
            for fid, sub in (("flowborn", "Biến thể Xạ thủ (AD)"), ("flowborn-2", "Biến thể Pháp sư (Mid)")):
                if fid not in excluded and fid not in seen:
                    seen.add(fid)
                    out.append({"id": fid, "name": self.hero_display_name(fid), "subtitle": sub})
        return out[:limit]

    def resolve_explicit_token(self, token: str) -> str:
        """Resolve a single hero token strictly; never silently pick a Flowborn variant on ambiguous 'Flowborn'."""
        cleaned_raw = token.strip()
        if not cleaned_raw:
            raise HeroLookupError("Tên tướng trống.")
        norm = normalize(cleaned_raw)
        if norm == "flowborn":
            raise HeroLookupError("Vui lòng chọn rõ Flowborn (AD) hoặc Flowborn (Mid).")
        if norm in FLOWBORN_EXPLICIT_ALIASES:
            return FLOWBORN_EXPLICIT_ALIASES[norm]
        return self.engine.knowledge.identify_hero(cleaned_raw)

    def _refresh_idle_state(self, *, has_typing_text: bool = False) -> None:
        if has_typing_text and len(self.selected_hero_ids) < MAX_ENEMIES:
            self.ui_state = UiState.TYPING
        elif self.selected_hero_ids:
            self.ui_state = UiState.READY
        else:
            self.ui_state = UiState.EMPTY

    def mark_typing(self, has_input_text: bool) -> None:
        if self.last_response is not None and self.is_result_fresh:
            self.is_result_fresh = False
            self.ui_state = UiState.STALE
        elif has_input_text and len(self.selected_hero_ids) < MAX_ENEMIES:
            self.ui_state = UiState.TYPING
        elif self.ui_state != UiState.STALE:
            self._refresh_idle_state(has_input_text=has_input_text)

    def mark_context_changed(self) -> None:
        self.last_error = None
        if self.last_response is not None:
            self.is_result_fresh = False
            self.ui_state = UiState.STALE
        else:
            self._refresh_idle_state()

    def invalidate_on_error(self, message: str) -> None:
        self.last_error = message
        self.is_result_fresh = False
        self.last_response = None
        self.ui_state = UiState.ERROR

    def add_hero_by_id(self, hero_id: str) -> tuple[bool, str | None]:
        if hero_id not in self.engine.knowledge.repo.groups["heroes"]:
            msg = f"Không tìm thấy tướng '{hero_id}'."
            self.invalidate_on_error(msg)
            return False, msg
        if hero_id in self.selected_hero_ids:
            msg = f"Tướng {self.hero_display_name(hero_id)} đã có trong đội hình."
            self.last_error = msg
            self.is_result_fresh = False
            self.ui_state = UiState.ERROR
            return False, msg
        if len(self.selected_hero_ids) >= MAX_ENEMIES:
            msg = f"Đã đủ tối đa {MAX_ENEMIES} tướng địch."
            self.last_error = msg
            self.ui_state = UiState.ERROR
            return False, msg
        self.selected_hero_ids.append(hero_id)
        self.last_error = None
        if self.last_response is not None:
            self.is_result_fresh = False
            self.ui_state = UiState.STALE
        else:
            self.ui_state = UiState.READY
        return True, None

    def add_heroes_from_text(self, raw_text: str) -> tuple[list[str], str | None]:
        tokens = [tok.strip() for tok in raw_text.split(",") if tok.strip()]
        if not tokens:
            return [], None
        if len(self.selected_hero_ids) + len(tokens) > MAX_ENEMIES:
            msg = f"Tối đa {MAX_ENEMIES} tướng địch (đã chọn {len(self.selected_hero_ids)}, vừa nhập thêm {len(tokens)})."
            self.last_error = msg
            self.is_result_fresh = False
            self.ui_state = UiState.ERROR
            return [], msg

        pending: list[str] = []
        seen = set(self.selected_hero_ids)
        try:
            for tok in tokens:
                hid = self.resolve_explicit_token(tok)
                if hid in seen:
                    raise HeroLookupError(f"Danh sách tướng bị trùng: {self.hero_display_name(hid)}.")
                seen.add(hid)
                pending.append(hid)
        except HeroLookupError as exc:
            msg = str(exc)
            self.last_error = msg
            self.is_result_fresh = False
            self.ui_state = UiState.ERROR
            return [], msg

        self.selected_hero_ids.extend(pending)
        self.last_error = None
        if self.last_response is not None:
            self.is_result_fresh = False
            self.ui_state = UiState.STALE
        else:
            self.ui_state = UiState.READY
        return pending, None

    def remove_hero_by_id(self, hero_id: str) -> bool:
        if hero_id not in self.selected_hero_ids:
            return False
        self.selected_hero_ids.remove(hero_id)
        self.last_error = None
        if self.last_response is not None:
            self.is_result_fresh = False
            self.ui_state = UiState.STALE if self.selected_hero_ids else UiState.EMPTY
        else:
            self._refresh_idle_state()
        return True

    def remove_last_hero(self) -> str | None:
        if not self.selected_hero_ids:
            return None
        removed = self.selected_hero_ids.pop()
        self.last_error = None
        if self.last_response is not None:
            self.is_result_fresh = False
            self.ui_state = UiState.STALE if self.selected_hero_ids else UiState.EMPTY
        else:
            self._refresh_idle_state()
        return removed

    def clear_heroes(self) -> None:
        self.selected_hero_ids.clear()
        self.last_error = None
        self.is_result_fresh = False
        self.last_response = None
        self.ui_state = UiState.EMPTY

    def can_record_feedback(self) -> bool:
        return self.last_response is not None and self.is_result_fresh and self.ui_state == UiState.RESULT

    def begin_request(self) -> int:
        self.request_seq += 1
        self.ui_state = UiState.LOADING
        self.last_error = None
        return self.request_seq

    def is_latest_request(self, seq: int) -> bool:
        return seq == self.request_seq

    def submit(
        self,
        enemy_text: str | list[str],
        *,
        fast_draft: bool = True,
        explain: bool = False,
        fed_text: str = "",
        game_phase: str | None = None,
        match_state: str | None = None,
        current_gold: str = "",
        preset: str | None = None,
    ) -> tuple[AdviceResponse | None, str | None]:
        gold_val: int | None = None
        if current_gold.strip():
            try:
                gold_val = int(current_gold.strip())
            except ValueError:
                msg = "Ngân sách vàng phải là số nguyên."
                self.invalidate_on_error(msg)
                return None, msg

        norm_phase = GAME_PHASE_LABEL_TO_CODE.get(game_phase or "", None)
        norm_state = MATCH_STATE_LABEL_TO_CODE.get(match_state or "", None)

        try:
            if isinstance(enemy_text, list):
                enemies_arg: list[str] | str = [self.hero_engine_token(h) for h in enemy_text]
                if preset and not enemies_arg:
                    enemies_arg = ["Thane"]
            else:
                enemies_arg = enemy_text if not preset else (enemy_text.strip() or ["Thane"])

            req = AdviceRequest(
                enemies=enemies_arg,
                fed_enemies=fed_text.strip() or None,
                game_phase=norm_phase,  # type: ignore[arg-type]
                match_state=norm_state,  # type: ignore[arg-type]
                current_gold=gold_val,
                fast_draft=fast_draft,
                explain=explain,
                preset=preset,
            )
            resp = self.engine.advise(req)
            self.last_response = resp
            self.is_result_fresh = True
            self.last_error = None
            self.ui_state = UiState.RESULT
            return resp, None
        except (HeroLookupError, ValueError) as exc:
            msg = str(exc)
            self.invalidate_on_error(msg)
            return None, msg

    def submit_selected(
        self,
        *,
        fast_draft: bool = True,
        explain: bool = False,
        fed_text: str = "",
        game_phase: str | None = None,
        match_state: str | None = None,
        current_gold: str = "",
        preset: str | None = None,
        pending_text: str = "",
    ) -> tuple[AdviceResponse | None, str | None]:
        if pending_text.strip():
            _, add_err = self.add_heroes_from_text(pending_text)
            if add_err:
                return None, add_err
        if not self.selected_hero_ids and not preset:
            msg = "Cần nhập ít nhất 1 tướng địch (tối đa 5)."
            self.invalidate_on_error(msg)
            return None, msg
        return self.submit(
            list(self.selected_hero_ids),
            fast_draft=fast_draft,
            explain=explain,
            fed_text=fed_text,
            game_phase=game_phase,
            match_state=match_state,
            current_gold=current_gold,
            preset=preset,
        )

    def _item_tooltip(self, it: ItemRecommendation) -> str:
        rec = self.engine.knowledge.items[it.id]
        price_display, price_status_vi, _ = _fmt_gold(it.price, it.price_status, it.id)
        lines = [f"{it.slot:02d}. {it.name}", f"Giá: {price_display} · Nguồn giá: {price_status_vi}"]
        stat_parts: list[str] = []
        if rec.hp.is_known and rec.hp.value is not None:
            stat_parts.append(f"+{int(round(float(rec.hp.value)))} Máu")
        if rec.armor.is_known and rec.armor.value is not None:
            stat_parts.append(f"+{int(round(float(rec.armor.value)))} Giáp")
        if rec.magic_defense.is_known and rec.magic_defense.value is not None:
            stat_parts.append(f"+{int(round(float(rec.magic_defense.value)))} Giáp phép")
        if rec.cdr.is_known and rec.cdr.value is not None:
            stat_parts.append(f"+{int(round(float(rec.cdr.value) * 100))}% Giảm hồi chiêu")
        if rec.move_speed_flat.is_known and rec.move_speed_flat.value is not None:
            stat_parts.append(f"+{int(round(float(rec.move_speed_flat.value)))} Tốc chạy")
        if rec.move_speed_ratio.is_known and rec.move_speed_ratio.value is not None:
            stat_parts.append(f"+{int(round(float(rec.move_speed_ratio.value) * 100))}% Tốc chạy")
        if rec.regen_per_5s.is_known and rec.regen_per_5s.value is not None:
            stat_parts.append(f"+{int(round(float(rec.regen_per_5s.value)))} Hồi máu/5s")
        if stat_parts:
            lines.append("Chỉ số: " + " · ".join(stat_parts))
        return "\n".join(lines)

    def _format_explanation_vi(self, resp: AdviceResponse, exp: dict[str, Any]) -> str:
        model_vi = (
            "Mô phỏng VN hiệu chỉnh cục bộ"
            if exp.get("simulator_model_kind") == "calibrated_surrogate_vn_partial"
            else str(exp.get("simulator_model_kind", "Nội bộ"))
        )
        lines = [f"Mô hình: {model_vi} | Thời gian tính: {resp.latency_ms:.1f} ms"]
        if exp.get("explanation_text"):
            lines.append(f"Lý giải: {exp['explanation_text']}")
        lines.append("Mốc trang bị & Chỉ số mô phỏng:")
        cp_labels = {
            "slot_3": "Mốc 3 món",
            "slot_4": "Mốc 4 món",
            "slot_6": "Mốc 6 món",
        }
        for key in ("slot_3", "slot_4", "slot_6"):
            cp = exp["checkpoints"][key]
            ev_vi = EVIDENCE_LAYER_VI.get(str(cp.get("gold_evidence", "")), "Ước tính")
            lines.append(
                f"  • {cp_labels[key]}: {cp['gold_cost']} vàng ({ev_vi}) | "
                f"Máu {int(round(cp['hp']))} | Giáp {int(round(cp['armor']))} | "
                f"Giáp phép {int(round(cp['mr']))} | Sống sót ước lượng {cp['survival_ratio']:.1%}"
            )
        if exp.get("alternatives"):
            lines.append("Phương án thay thế:")
            for alt in exp["alternatives"]:
                lines.append("  • " + " → ".join(alt))
        if exp.get("preference_audit"):
            for note in exp["preference_audit"]:
                cleaned = str(note)
                for pid, pinfo in SAVED_PRESETS.items():
                    cleaned = cleaned.replace(f"'{pid}'", f"'{pinfo['title']}'").replace(pid, pinfo["title"])
                lines.append(f"Ghi chú: {cleaned}")
        return "\n".join(lines)

    def _summarize_rune_stats(self, runes: RuneAllocation) -> tuple[list[dict[str, str]], str]:
        raw_totals = compute_rune_stats(runes, self.engine.knowledge)
        merged: dict[str, tuple[str, bool, int, float]] = {}
        for sk, val in raw_totals.items():
            if abs(val) < 1e-6:
                continue
            spec = RUNE_STAT_SPEC.get(sk)
            if spec is None:
                continue
            ukey, label, is_pct, order = spec
            if ukey in merged:
                prev_label, prev_pct, prev_ord, prev_val = merged[ukey]
                merged[ukey] = (prev_label, prev_pct, prev_ord, prev_val + val)
            else:
                merged[ukey] = (label, is_pct, order, val)

        items: list[dict[str, str]] = []
        for ukey, (label, is_pct, _order, val) in sorted(merged.items(), key=lambda kv: kv[1][2]):
            disp = f"+{_fmt_num_vi(val * 100.0)}%" if is_pct else f"+{_fmt_num_vi(val)}"
            items.append({"key": ukey, "label": label, "value_display": disp, "text": f"{disp} {label}"})
        summary_text = " · ".join(it["text"] for it in items) if items else "Chưa có dữ liệu thuộc tính ngọc."
        return items, summary_text

    def build_structured_view(self, resp: AdviceResponse, *, fast_draft: bool, explain: bool) -> dict[str, Any]:
        """Return localized, UI-ready structured payload with zero raw internal IDs."""
        items_view: list[dict[str, Any]] = []
        for it in resp.items:
            price_display, price_status_vi, price_verified = _fmt_gold(it.price, it.price_status, it.id)
            items_view.append(
                {
                    "slot": it.slot,
                    "slot_label": f"{it.slot:02d}",
                    "id": it.id,
                    "name": it.name,
                    "price": it.price,
                    "price_display": price_display,
                    "price_verified": price_verified,
                    "price_status_vi": price_status_vi,
                    "tooltip": self._item_tooltip(it),
                }
            )

        main_branch = self.engine.knowledge.enchantments[resp.enchantments.main_branch]
        sub1_branch = self.engine.knowledge.enchantments[resp.enchantments.sub_branch_1]
        sub2_branch = self.engine.knowledge.enchantments[resp.enchantments.sub_branch_2]
        main_nodes = [
            {
                "tier": tier_idx,
                "id": nid,
                "name": self.enchantment_node_name(nid),
                "is_keystone": tier_idx == 3,
                "tooltip": f"{main_branch.name} · Tầng {tier_idx}: {self.enchantment_node_name(nid)}"
                + (f"\n{self._enchantment_notes[nid]}" if nid in self._enchantment_notes else ""),
            }
            for tier_idx, nid in (
                (1, resp.enchantments.main_tier1),
                (2, resp.enchantments.main_tier2),
                (3, resp.enchantments.main_tier3),
            )
        ]
        sub_nodes = [
            {
                "branch_id": b.id,
                "branch_name": b.name,
                "id": nid,
                "name": self.enchantment_node_name(nid),
                "tooltip": f"Nhánh phụ {b.name}: {self.enchantment_node_name(nid)}"
                + (f"\n{self._enchantment_notes[nid]}" if nid in self._enchantment_notes else ""),
            }
            for b, nid in (
                (sub1_branch, resp.enchantments.sub_node_1),
                (sub2_branch, resp.enchantments.sub_node_2),
            )
        ]

        runes_view: dict[str, dict[str, Any]] = {}
        for color_key, raw_dict in (
            ("red", resp.runes.red),
            ("purple", resp.runes.purple),
            ("green", resp.runes.green),
        ):
            entries = []
            for rid, cnt in raw_dict.items():
                r = self.engine.knowledge.runes[rid]
                prefix = f"{RUNE_COLOR_VI[color_key]} III "
                short_name = r.name[len(prefix):] if r.name.startswith(prefix) else r.name
                stat_bits = []
                for sk, sv in r.stats.items():
                    if sv.is_known and sv.value is not None:
                        formatted_stat = _format_rune_stat_value(sk, float(sv.value))
                        if formatted_stat:
                            lbl_vi, val_vi, _ = formatted_stat
                            stat_bits.append(f"{lbl_vi}: {val_vi}")
                        else:
                            stat_bits.append(f"{sk.replace('stat.', '').replace('-', ' ')}: +{sv.value:g}")
                entries.append(
                    {
                        "id": rid,
                        "name": r.name,
                        "short_name": short_name,
                        "count": int(cnt),
                        "tooltip": f"{cnt}x {r.name}" + ("\n" + " · ".join(stat_bits) if stat_bits else ""),
                    }
                )
            runes_view[color_key] = {
                "label": RUNE_COLOR_VI[color_key],
                "total": sum(int(v) for v in raw_dict.values()),
                "entries": entries,
            }

        rune_totals, rune_totals_text = self._summarize_rune_stats(resp.runes)
        alt_spell_info = self._parse_alt_spell(resp.alt_spell)
        if alt_spell_info and alt_spell_info["id"] == resp.spell:
            alt_spell_info = None
        tactic_text = resp.tactic_fast_draft if fast_draft else resp.tactic_full
        detail_text = self._format_explanation_vi(resp, resp.explanation) if (explain and resp.explanation) else ""
        enemy_names = [self.hero_display_name(e["id"]) for e in resp.enemies]

        return {
            "enemies": enemy_names,
            "missing_enemy_slots": resp.missing_enemy_slots,
            "patch_id": resp.patch_id,
            "latency_ms": resp.latency_ms,
            "items": items_view,
            "primary_spell": {
                "id": resp.spell,
                "name": resp.spell_name,
                "tooltip": f"Phép bổ trợ chính: {resp.spell_name}",
            },
            "alt_spell": alt_spell_info,
            "enchantments": {
                "main_branch_id": main_branch.id,
                "main_branch_name": main_branch.name,
                "main_nodes": main_nodes,
                "sub_nodes": sub_nodes,
            },
            "runes": runes_view,
            "rune_page": thane_rune_page_name(resp.runes, self.engine.knowledge),
            "rune_totals": rune_totals,
            "rune_totals_text": rune_totals_text,
            "tactic": tactic_text,
            "detail": detail_text,
        }

    def format_view(self, resp: AdviceResponse, *, fast_draft: bool, explain: bool) -> dict[str, Any]:
        """Preserve compatibility with existing text-oriented callers & tests."""
        structured = self.build_structured_view(resp, fast_draft=fast_draft, explain=explain)
        build_lines = [
            f"{it['slot']}. {raw.dot} {it['name']} ({it['price_display']})"
            for it, raw in zip(structured["items"], resp.items, strict=True)
        ]
        ench = structured["enchantments"]
        ench_text = (
            f"Chính: {ench['main_branch_name']} ["
            + " → ".join(n["name"] for n in ench["main_nodes"])
            + "]\nPhụ: "
            + " + ".join(f"{n['branch_name']} ({n['name']})" for n in ench["sub_nodes"])
        )
        rune_lines = [structured["rune_page"]] if structured["rune_page"] else []
        for ck in ("red", "purple", "green"):
            grp = structured["runes"][ck]
            rune_lines.append(
                f"{grp['label']} ({grp['total']}): "
                + ", ".join(f"{e['count']}x {e['name']}" for e in grp["entries"])
            )
        alt = structured["alt_spell"]
        spell_text = structured["primary_spell"]["name"] + (
            f" | Thay thế: {alt['name']}" + (f" ({alt['note']})" if alt["note"] else "") if alt else ""
        )
        return {
            "header": f"Thane SP · {resp.patch_id} · {', '.join(structured['enemies'])}"
            + (f" (thiếu {resp.missing_enemy_slots})" if resp.missing_enemy_slots else "")
            + f" · {resp.latency_ms} ms",
            "build_lines": build_lines,
            "enchantments": ench_text,
            "runes": "\n".join(rune_lines),
            "spell": spell_text,
            "tactic": structured["tactic"],
            "detail": structured["detail"],
        }


def launch_gui(root: Path) -> int:
    """Launch unified premium desktop UI from package entrypoint without colliding with PyPI 'packaging'."""
    import importlib.util
    import sys

    app_path = root / "packaging" / "desktop_app.py"
    spec = importlib.util.spec_from_file_location("thane_desktop_app", app_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Không thể nạp giao diện tại {app_path}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["thane_desktop_app"] = mod
    spec.loader.exec_module(mod)
    return int(mod.launch_beta_desktop(root))
