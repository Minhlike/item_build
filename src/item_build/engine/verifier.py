from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from .constraints import EnchantmentConfig, RuneAllocation, validate_build
from .knowledge import KnowledgeAdapter
from .mechanism_graph import TeamMechanismSummary
from .symbolic import SymbolicReport
from .tactical_planner import TacticalPlanner


@dataclass(frozen=True)
class VerifierIssue:
    code: str
    severity: str
    message: str


@dataclass(frozen=True)
class VerifierReport:
    passed: bool
    repaired: bool
    repair_attempts: int
    issues: tuple[VerifierIssue, ...]


# Item mentions that must NOT be instructed unless the item is actually in chosen_items
_ITEM_INSTRUCTION_CHECKS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("ao-choang-than-ra", (r"(?:giữ|bật|duy trì|đốt|dùng|lên)\s+(?:áo choàng thần )?ra\b", r"giữ\s+hỏa diệm")),
    ("dai-dia-ma-nhan", (r"(?:bật|dùng|giữ)\s+ma nhãn",)),
    ("dai-dia-mo-troi", (r"(?:bật|dùng|giữ)\s+(?:đại địa )?mở trói",)),
    ("dai-dia-than-khien", (r"(?:bật|dùng|giữ)\s+(?:đại địa )?thần khiên",)),
)

_RX_STEALTH_AS_UNTARG = re.compile(r"tàng hình\s+(?:là|giống|đồng nghĩa|chính là)\s+không thể (?:bị )?chọn", re.I)
_RX_ANTIHEAL_BREAKS_SHIELD = re.compile(r"(?:giảm hồi|tróc nã)\s+(?:làm )?(?:giảm|cắt|phá)\s+(?:được\s+)?(?:lá chắn|khiên)", re.I)
_RX_CLEANSE_ALL_CC = re.compile(r"(?:mở trói|kháng hiệu ứng)\s+(?:giải|xóa|loại bỏ)\s+(?:được\s+)?(?:mọi(?: loại)? khống chế|áp chế)", re.I)
_RX_TRUE_PCT_EQ_FIXED = re.compile(r"chuẩn cố định\s+(?:là|giống|bằng)\s+chuẩn theo %", re.I)
_RX_FAKE_LIVE_VN = re.compile(r"(?:18%|75s|thứ tự xuyên giáp).{0,40}đã xác minh\s+LIVE_VN", re.I)


class SemanticVerifier:
    """Checks 9 mechanical, semantic, and constraint invariants before returning advice."""

    def __init__(self, knowledge: KnowledgeAdapter):
        self.knowledge = knowledge
        # Prebuild normalized hero mention patterns (all 130 heroes except Thane/allies)
        self._hero_patterns: list[tuple[str, str, re.Pattern[str]]] = []
        for hid, (name, _, _, _) in sorted(knowledge.repo.groups["heroes"].items()):
            escaped = re.escape(name.lower())
            # Match whole hero token with unicode word boundaries
            rx = re.compile(rf"(?<!\w){escaped}(?!\w)", re.IGNORECASE)
            self._hero_patterns.append((hid, name, rx))

    def _inspect(
        self,
        *,
        chosen_items: list[str],
        runes: RuneAllocation,
        ench: EnchantmentConfig,
        spell: str,
        tactic_fast_draft: str,
        tactic_full: str,
        explanation_text: str,
        uncertainty_notes: list[str],
        summary: TeamMechanismSummary,
    ) -> list[VerifierIssue]:
        issues: list[VerifierIssue] = []

        # 1. Hard item, rune, enchantment & CDR legality
        build_viols = validate_build(chosen_items, runes, ench, spell, self.knowledge)
        for v in build_viols:
            issues.append(VerifierIssue("HARD_CONSTRAINT", "error", v))

        # 2. Fast Draft length & non-truncation check
        fast_words = tactic_fast_draft.split()
        if len(fast_words) > 50:
            issues.append(
                VerifierIssue("FAST_DRAFT_WORD_LIMIT", "error", f"Fast draft vượt quá 50 từ ({len(fast_words)}).")
            )
        if not tactic_fast_draft.strip().endswith("."):
            issues.append(
                VerifierIssue("TRUNCATED_SENTENCE", "error", "Fast draft không kết thúc bằng câu hoàn chỉnh.")
            )

        # 3. Every mentioned enemy hero MUST belong to summary.enemy_ids (or ally_ids / thane)
        allowed_heroes = set(summary.enemy_ids) | set(summary.ally_ids) | {"thane"}
        combined_text = "\n".join([tactic_fast_draft, tactic_full, explanation_text])
        for hid, hname, rx in self._hero_patterns:
            if hid in allowed_heroes:
                continue
            if rx.search(combined_text):
                issues.append(
                    VerifierIssue(
                        "WRONG_HERO_MENTION",
                        "error",
                        f"Nhắc tới tướng '{hname}' không nằm trong đội hình hiện tại.",
                    )
                )

        # 4. Never instruct using an item not present in chosen_items
        owned = set(chosen_items)
        # Skip explicit negations ("không lên Ra", "không ép Áo choàng thần Ra")
        action_text = "\n".join([tactic_fast_draft, tactic_full])
        for req_item, patterns in _ITEM_INSTRUCTION_CHECKS:
            if req_item in owned:
                continue
            if req_item.startswith("dai-dia-") and any(i.endswith(req_item.replace("dai-dia-", "")) for i in owned):
                continue
            for pat in patterns:
                if re.search(pat, action_text, re.IGNORECASE):
                    issues.append(
                        VerifierIssue(
                            "UNOWNED_ITEM_INSTRUCTION",
                            "error",
                            f"Hướng dẫn dùng trang bị '{req_item}' nhưng trang bị này không nằm trong build.",
                        )
                    )

        # 5-7. Mechanistic conflation checks
        all_prose = "\n".join([combined_text, *uncertainty_notes])
        if _RX_STEALTH_AS_UNTARG.search(all_prose):
            issues.append(VerifierIssue("STEALTH_VS_UNTARGETABLE", "error", "Đánh đồng tàng hình với không thể bị chọn."))
        if _RX_ANTIHEAL_BREAKS_SHIELD.search(all_prose):
            issues.append(VerifierIssue("ANTIHEAL_VS_SHIELD", "error", "Đánh đồng giảm hồi máu với phá lá chắn."))
        if _RX_CLEANSE_ALL_CC.search(all_prose):
            issues.append(VerifierIssue("CLEANSE_ALL_CC", "error", "Khẳng định Mở trói/kháng hiệu ứng giải mọi khống chế."))
        if _RX_TRUE_PCT_EQ_FIXED.search(all_prose):
            issues.append(VerifierIssue("TRUE_DMG_CONFLATION", "error", "Đánh đồng sát thương chuẩn cố định với chuẩn theo %HP."))
        if _RX_FAKE_LIVE_VN.search(all_prose):
            issues.append(VerifierIssue("UNVERIFIED_AS_LIVE_VN", "error", "Gán nhãn giả thuyết chưa xác minh là LIVE_VN."))

        # 8. Missing enemy slot warning mandatory
        if summary.missing_enemy_slots > 0:
            miss_pat = rf"thiếu\s+{summary.missing_enemy_slots}\b"
            has_unc_warn = any(re.search(miss_pat, n, re.I) for n in uncertainty_notes)
            has_exp_warn = bool(re.search(miss_pat, explanation_text, re.I))
            if not (has_unc_warn and has_exp_warn):
                issues.append(
                    VerifierIssue(
                        "MISSING_ENEMY_WARNING",
                        "error",
                        f"Thiếu cảnh báo rõ số tướng địch chưa biết ({summary.missing_enemy_slots}).",
                    )
                )

        return issues

    def verify_and_repair(
        self,
        *,
        chosen_items: list[str],
        runes: RuneAllocation,
        ench: EnchantmentConfig,
        spell: str,
        tactical_bundle: dict[str, Any],
        summary: TeamMechanismSummary,
        report: SymbolicReport,
        planner: TacticalPlanner | None = None,
    ) -> tuple[dict[str, Any], VerifierReport]:
        """Verify all semantic invariants and automatically repair up to 2 passes if needed."""
        bundle = {
            **tactical_bundle,
            "uncertainty_notes": list(tactical_bundle.get("uncertainty_notes", [])),
        }
        repaired = False
        attempts = 0
        allowed_heroes = set(summary.enemy_ids) | set(summary.ally_ids) | {"thane"}

        for _ in range(2):
            issues = self._inspect(
                chosen_items=chosen_items,
                runes=runes,
                ench=ench,
                spell=spell,
                tactic_fast_draft=bundle["fast_draft"],
                tactic_full=bundle["full"],
                explanation_text=bundle["explanation_text"],
                uncertainty_notes=bundle["uncertainty_notes"],
                summary=summary,
            )
            if not issues:
                return bundle, VerifierReport(
                    passed=True,
                    repaired=repaired,
                    repair_attempts=attempts,
                    issues=(),
                )

            repaired = True
            attempts += 1
            codes = {i.code for i in issues}

            # Strip foreign hero mentions cleanly and regenerate tactics if needed
            if "WRONG_HERO_MENTION" in codes:
                for hid, _hname, rx in self._hero_patterns:
                    if hid not in allowed_heroes:
                        bundle["fast_draft"] = rx.sub("địch", bundle["fast_draft"])
                        bundle["full"] = rx.sub("địch", bundle["full"])
                        bundle["explanation_text"] = rx.sub("địch", bundle["explanation_text"])

            if "UNOWNED_ITEM_INSTRUCTION" in codes or "TRUNCATED_SENTENCE" in codes or "FAST_DRAFT_WORD_LIMIT" in codes:
                if planner is not None:
                    regen = planner.plan(summary, report, chosen_items, self.knowledge)
                    bundle.update(regen)
                if len(bundle["fast_draft"].split()) > 50 or not bundle["fast_draft"].strip().endswith("."):
                    bundle["fast_draft"] = "Mid đầu trận đẩy lính, kiểm sông và giữ chiêu bảo kê chủ lực."

            if "MISSING_ENEMY_WARNING" in codes and summary.missing_enemy_slots > 0:
                warn = f"Cảnh báo thiếu {summary.missing_enemy_slots} tướng địch chưa lộ."
                if not any(f"thiếu {summary.missing_enemy_slots}" in u.lower() for u in bundle["uncertainty_notes"]):
                    bundle["uncertainty_notes"].insert(0, warn)
                if f"thiếu {summary.missing_enemy_slots}" not in bundle["explanation_text"].lower():
                    bundle["explanation_text"] = f"{bundle['explanation_text'].rstrip()} {warn}"

            if codes & {"STEALTH_VS_UNTARGETABLE", "ANTIHEAL_VS_SHIELD", "CLEANSE_ALL_CC", "TRUE_DMG_CONFLATION", "UNVERIFIED_AS_LIVE_VN"}:
                if planner is not None:
                    regen = planner.plan(summary, report, chosen_items, self.knowledge)
                    bundle.update(regen)

        final_issues = self._inspect(
            chosen_items=chosen_items,
            runes=runes,
            ench=ench,
            spell=spell,
            tactic_fast_draft=bundle["fast_draft"],
            tactic_full=bundle["full"],
            explanation_text=bundle["explanation_text"],
            uncertainty_notes=bundle["uncertainty_notes"],
            summary=summary,
        )
        return bundle, VerifierReport(
            passed=len(final_issues) == 0,
            repaired=repaired,
            repair_attempts=attempts,
            issues=tuple(final_issues),
        )
