from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from .constraints import (
    EnchantmentConfig,
    RuneAllocation,
    classify_thane_purple_group,
    compute_rune_stats,
    validate_build,
    validate_thane_rune_policy,
)
from .knowledge import CDR_CAP, KnowledgeAdapter
from .mechanism_graph import TeamMechanismSummary
from .symbolic import SymbolicReport
from .tactical_planner import TacticalAction, TacticalPlanner, tactical_action_issue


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
_RX_CC_IMM_AS_CLEANSE = re.compile(
    r"miễn khống\s+(?:là|giống|đồng nghĩa|bằng)\s+giải khống|"
    r"mở trói\s+(?:hủy|xóa|phá|gỡ)\s+(?:trạng thái\s+)?miễn khống",
    re.I,
)
_RX_TRUE_PCT_EQ_FIXED = re.compile(
    r"chuẩn cố định\s+(?:là|giống|bằng)\s+chuẩn theo %|"
    r"(?:chuẩn|sát thương chuẩn)\s+theo\s+%\s*(?:HP|máu)\s+(?:là|giống|bằng)\s+(?:sát thương )?chuẩn cố định",
    re.I,
)
_RX_HAYATE_PCT_HP = re.compile(r"hayate[^.;\n]{0,40}%\s*(?:máu|hp)(?:\s+tối đa)?\s+chuẩn", re.I)
_RX_FAKE_LIVE_VN = re.compile(r"(?:18%|75s|thứ tự xuyên giáp).{0,40}đã xác minh\s+LIVE_VN", re.I)
_RX_ACTIVE_SUPPRESSION_INTERRUPT = re.compile(
    r"(?:dùng|giữ|tung)\s+chiêu\s*1[^.!?;]{0,40}(?:ngắt|cắt|phá)[^.!?;]{0,32}áp chế\s+đang",
    re.I,
)


class SemanticVerifier:
    """Checks V4 mechanical, semantic, rune-MS policy, and consistency invariants before returning advice."""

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

        # 1. Hard item, rune, enchantment & CDR legality + V4 Thane Rune MS Policy
        build_viols = validate_build(chosen_items, runes, ench, spell, self.knowledge)
        for v in build_viols:
            issues.append(VerifierIssue("HARD_CONSTRAINT", "error", v))

        rune_policy_viols = validate_thane_rune_policy(runes, self.knowledge)
        for rv in rune_policy_viols:
            issues.append(VerifierIssue("INVALID_RUNE_MS_POLICY", "error", rv))

        rune_stats = compute_rune_stats(runes, self.knowledge)
        rune_cdr = rune_stats.get("stat.cooldown-reduction", 0.0) + rune_stats.get("stat.cdr", 0.0)
        item_cdr = sum(
            float(self.knowledge.items[iid].cdr.value)
            for iid in chosen_items
            if iid in self.knowledge.items
            and self.knowledge.items[iid].cdr.is_known
            and isinstance(self.knowledge.items[iid].cdr.value, (int, float))
        )
        if item_cdr >= CDR_CAP - 1e-6 and rune_cdr > 1e-6:
            issues.append(
                VerifierIssue(
                    "WASTED_CDR_RUNES",
                    "error",
                    f"Trang bị đã chạm trần {CDR_CAP:.0%} CDR nên không được lãng phí ngọc CDR ({rune_cdr:.1%}).",
                )
            )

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
        if _RX_CC_IMM_AS_CLEANSE.search(all_prose):
            issues.append(VerifierIssue("CC_IMMUNITY_VS_CLEANSE", "error", "Nhầm lẫn miễn khống với giải khống chế."))
        if _RX_TRUE_PCT_EQ_FIXED.search(all_prose):
            issues.append(VerifierIssue("TRUE_DMG_CONFLATION", "error", "Đánh đồng sát thương chuẩn cố định với chuẩn theo %HP."))
        if _RX_HAYATE_PCT_HP.search(all_prose):
            issues.append(VerifierIssue("FIXED_VS_HP_TRUE_DMG", "error", "Nhầm sát thương chuẩn AD của Hayate thành chuẩn % máu."))
        if _RX_FAKE_LIVE_VN.search(all_prose):
            issues.append(VerifierIssue("UNVERIFIED_AS_LIVE_VN", "error", "Gán nhãn giả thuyết chưa xác minh là LIVE_VN."))
        if _RX_ACTIVE_SUPPRESSION_INTERRUPT.search(combined_text):
            issues.append(VerifierIssue("ACTIVE_SUPPRESSION_INTERRUPT", "error", "Chỉ dẫn phá áp chế đang hoạt động chưa có bằng chứng."))

        # 7b. Build / Rune / Spell vs Explanation consistency
        p_group = classify_thane_purple_group(runes, self.knowledge)
        if p_group == "group_a_10ms" and re.search(r"ngọc\s+4%\s*tốc chạy", combined_text, re.I):
            issues.append(VerifierIssue("EXPLANATION_BUILD_MISMATCH", "error", "Giải thích ghi ngọc 4% tốc chạy nhưng cấu hình đang dùng 10% tốc chạy."))
        elif p_group == "group_b_4ms" and re.search(r"ngọc\s+10%\s*tốc chạy", combined_text, re.I):
            issues.append(VerifierIssue("EXPLANATION_BUILD_MISMATCH", "error", "Giải thích ghi ngọc 10% tốc chạy nhưng cấu hình đang dùng 4% tốc chạy."))
        if spell == "toc-bien" and re.search(r"phép chính\s+Suy nhược", combined_text, re.I):
            issues.append(VerifierIssue("EXPLANATION_BUILD_MISMATCH", "error", "Giải thích ghi phép chính Suy nhược nhưng phép chính là Tốc biến."))
        elif spell == "suy-nhuoc" and re.search(r"phép chính\s+Tốc biến", combined_text, re.I):
            issues.append(VerifierIssue("EXPLANATION_BUILD_MISMATCH", "error", "Giải thích ghi phép chính Tốc biến nhưng phép chính là Suy nhược."))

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

    @staticmethod
    def _inspect_actions(
        bundle: dict[str, Any],
        summary: TeamMechanismSummary,
        report: SymbolicReport,
        chosen_items: list[str],
        bought_items: list[str] | tuple[str, ...],
    ) -> list[VerifierIssue]:
        actions = bundle.get("actions")
        plan_actions = bundle.get("structured_plan", {}).get("actions")
        if not actions or actions != plan_actions:
            return [VerifierIssue("INVALID_TACTICAL_ACTION", "error", "Thiếu hành động có cấu trúc hoặc kế hoạch không nhất quán.")]
        issues = []
        for row in actions:
            try:
                action = TacticalAction(**{**row, "target_ids": tuple(row["target_ids"]), "conditions": tuple(row["conditions"])})
                issue = tactical_action_issue(action, summary, report, chosen_items, bought_items)
            except (KeyError, TypeError, ValueError):
                issue = "Hành động có cấu trúc sai định dạng."
            if issue:
                issues.append(VerifierIssue("INVALID_TACTICAL_ACTION", "error", issue))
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
        synergy_report: Any | None = None,
        counterfactuals: list[Any] | None = None,
        bought_items: list[str] | tuple[str, ...] = (),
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
            ) + self._inspect_actions(bundle, summary, report, chosen_items, bought_items)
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

            if codes & {"UNOWNED_ITEM_INSTRUCTION", "TRUNCATED_SENTENCE", "FAST_DRAFT_WORD_LIMIT", "INVALID_TACTICAL_ACTION", "ACTIVE_SUPPRESSION_INTERRUPT"}:
                if planner is not None:
                    regen = planner.plan(
                        summary,
                        report,
                        chosen_items,
                        self.knowledge,
                        synergy_report=synergy_report,
                        runes=runes,
                        spell=spell,
                        counterfactuals=counterfactuals,
                        bought_items=bought_items,
                    )
                    bundle.update(regen)
                if len(bundle["fast_draft"].split()) > 50 or not bundle["fast_draft"].strip().endswith("."):
                    bundle["fast_draft"] = "Mid đầu trận đẩy lính, kiểm sông và giữ chiêu bảo kê chủ lực."

            if "MISSING_ENEMY_WARNING" in codes and summary.missing_enemy_slots > 0:
                warn = f"Cảnh báo thiếu {summary.missing_enemy_slots} tướng địch chưa lộ."
                if not any(f"thiếu {summary.missing_enemy_slots}" in u.lower() for u in bundle["uncertainty_notes"]):
                    bundle["uncertainty_notes"].insert(0, warn)
                if f"thiếu {summary.missing_enemy_slots}" not in bundle["explanation_text"].lower():
                    bundle["explanation_text"] = f"{bundle['explanation_text'].rstrip()} {warn}"

            if codes & {
                "STEALTH_VS_UNTARGETABLE",
                "ANTIHEAL_VS_SHIELD",
                "CLEANSE_ALL_CC",
                "CC_IMMUNITY_VS_CLEANSE",
                "TRUE_DMG_CONFLATION",
                "FIXED_VS_HP_TRUE_DMG",
                "EXPLANATION_BUILD_MISMATCH",
                "UNVERIFIED_AS_LIVE_VN",
            }:
                if planner is not None:
                    regen = planner.plan(
                        summary,
                        report,
                        chosen_items,
                        self.knowledge,
                        synergy_report=synergy_report,
                        runes=runes,
                        spell=spell,
                        counterfactuals=counterfactuals,
                        bought_items=bought_items,
                    )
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
        ) + self._inspect_actions(bundle, summary, report, chosen_items, bought_items)
        return bundle, VerifierReport(
            passed=len(final_issues) == 0,
            repaired=repaired,
            repair_attempts=attempts,
            issues=tuple(final_issues),
        )
