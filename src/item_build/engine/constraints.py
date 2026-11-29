from __future__ import annotations

from pydantic import BaseModel, Field

from .knowledge import CDR_CAP, KnowledgeAdapter


class RuneAllocation(BaseModel):
    """Exactly 10 Red + 10 Purple + 10 Green runes."""

    red: dict[str, int]
    purple: dict[str, int]
    green: dict[str, int]
    evidence_status: str = "UNVERIFIED (academy/community candidates)"


class EnchantmentConfig(BaseModel):
    """1 Main branch (tier 1, 2, 3) + 2 distinct Sub branches (tier 1 each)."""

    main_branch: str
    main_tier1: str
    main_tier2: str
    main_tier3: str
    sub_branch_1: str
    sub_node_1: str
    sub_branch_2: str
    sub_node_2: str
    evidence_status: str = "PARTIAL_LIVE_VN (mix of LIVE_VN and candidate nodes)"


class BuildCandidate(BaseModel):
    items: list[str] = Field(min_length=6, max_length=6)
    runes: RuneAllocation
    enchantments: EnchantmentConfig
    spell: str


def compute_rune_stats(runes: RuneAllocation, knowledge: KnowledgeAdapter) -> dict[str, float]:
    totals: dict[str, float] = {}
    for color, alloc in (("red", runes.red), ("purple", runes.purple), ("green", runes.green)):
        for rune_id, count in alloc.items():
            opt = knowledge.runes.get(rune_id)
            if opt is None or opt.color != color:
                continue
            for prop, sv in opt.stats.items():
                if isinstance(sv.value, (int, float)):
                    totals[prop] = totals.get(prop, 0.0) + float(sv.value) * count
    return totals


def validate_runes(runes: RuneAllocation, knowledge: KnowledgeAdapter) -> list[str]:
    violations: list[str] = []
    for color, alloc in (("red", runes.red), ("purple", runes.purple), ("green", runes.green)):
        total = sum(alloc.values())
        if total != 10:
            violations.append(f"Ngọc màu {color} phải đủ 10 viên (hiện có {total}).")
        for rune_id, count in alloc.items():
            if count <= 0:
                violations.append(f"Số lượng ngọc {rune_id} phải dương.")
                continue
            opt = knowledge.runes.get(rune_id)
            if opt is None:
                violations.append(f"Ngọc không tồn tại trong catalog: {rune_id}.")
            elif opt.color != color:
                violations.append(f"Ngọc {rune_id} sai màu ({opt.color} != {color}).")
            elif opt.tier != 3:
                violations.append(f"Ngọc {rune_id} không phải ngọc cấp III (cấp {opt.tier}).")
    return violations


def validate_enchantments(ench: EnchantmentConfig, knowledge: KnowledgeAdapter) -> list[str]:
    violations: list[str] = []
    main = knowledge.enchantments.get(ench.main_branch)
    if main is None:
        return [f"Nhánh phù hiệu chính không tồn tại: {ench.main_branch}."]
    if ench.main_tier1 not in main.tiers[1]:
        violations.append(f"Nút bậc 1 '{ench.main_tier1}' không thuộc nhánh chính {ench.main_branch}.")
    if ench.main_tier2 not in main.tiers[2]:
        violations.append(f"Nút bậc 2 '{ench.main_tier2}' không thuộc nhánh chính {ench.main_branch}.")
    if ench.main_tier3 not in main.tiers[3]:
        violations.append(f"Nút bậc 3 '{ench.main_tier3}' không thuộc nhánh chính {ench.main_branch}.")

    if len({ench.main_branch, ench.sub_branch_1, ench.sub_branch_2}) != 3:
        violations.append("Phù hiệu phải gồm 1 nhánh chính và 2 nhánh phụ khác nhau.")
    for idx, (sub_b, sub_n) in enumerate(
        ((ench.sub_branch_1, ench.sub_node_1), (ench.sub_branch_2, ench.sub_node_2)), 1
    ):
        branch = knowledge.enchantments.get(sub_b)
        if branch is None:
            violations.append(f"Nhánh phù hiệu phụ {idx} không tồn tại: {sub_b}.")
        elif sub_n not in branch.tiers[1]:
            violations.append(f"Nút bậc 1 '{sub_n}' không thuộc nhánh phụ {sub_b}.")
    return violations


def validate_items(
    items: list[str],
    knowledge: KnowledgeAdapter,
    rune_cdr: float = 0.0,
) -> list[str]:
    violations: list[str] = []
    if len(items) != 6:
        violations.append(f"Build phải gồm đúng 6 món (hiện có {len(items)}).")
        return violations
    if len(set(items)) != 6:
        violations.append("Build không được trùng trang bị.")

    records = []
    for item_id in items:
        rec = knowledge.items.get(item_id)
        if rec is None:
            violations.append(f"Trang bị không tồn tại: {item_id}.")
            continue
        records.append(rec)

    if len(records) != 6:
        return violations

    if "giap-thong-kho" in items:
        violations.append("Vi phạm ràng buộc: cấm Giáp thống khổ.")

    for rec in records:
        if rec.is_component:
            violations.append(f"Slot cuối không nhận đồ thành phần: {rec.id}.")
        if rec.activation in {"manual", "mixed"} and rec.shop_group != "support":
            violations.append(f"Cấm trang bị kích hoạt thủ công ngoài nhóm trợ thủ: {rec.id}.")

    support_count = sum(1 for r in records if r.shop_group == "support")
    boots_count = sum(1 for r in records if r.shop_group == "boots")
    if support_count != 1:
        violations.append(f"Build phải có đúng 1 trang bị trợ thủ (hiện có {support_count}).")
    elif not records[0].is_completed_support:
        violations.append(f"Slot 1 phải là trang bị trợ thủ cấp 3 (hiện là {records[0].id}).")

    if boots_count != 1:
        violations.append(f"Build phải có đúng 1 đôi giày (hiện có {boots_count}).")
    elif not records[1].is_completed_boots:
        violations.append(f"Slot 2 phải là giày cấp 2 (hiện là {records[1].id}).")

    if "giap-gaia" in items and "huan-chuong-troy" in items:
        violations.append("Vi phạm ràng buộc: không dùng đồng thời Giáp Gaia và Huân chương Troy.")

    unique_seen: dict[str, list[str]] = {}
    total_cdr = rune_cdr
    for rec in records:
        if rec.cdr.is_known and isinstance(rec.cdr.value, (int, float)):
            total_cdr += float(rec.cdr.value)
        for ug in rec.unique_groups:
            unique_seen.setdefault(ug, []).append(rec.id)

    for ug, holders in unique_seen.items():
        if len(holders) > 1:
            violations.append(f"Trùng nội tại duy nhất '{ug}': {', '.join(holders)}.")

    if total_cdr > CDR_CAP + 1e-6:
        violations.append(f"Vượt trần giảm hồi chiêu ({total_cdr:.0%} > {CDR_CAP:.0%}).")

    return violations


def validate_build(
    items: list[str],
    runes: RuneAllocation,
    enchantments: EnchantmentConfig,
    spell: str,
    knowledge: KnowledgeAdapter,
) -> list[str]:
    violations: list[str] = []
    rune_stats = compute_rune_stats(runes, knowledge)
    rune_cdr = rune_stats.get("stat.cooldown-reduction", 0.0) + rune_stats.get("stat.cdr", 0.0)
    violations.extend(validate_items(items, knowledge, rune_cdr=rune_cdr))
    violations.extend(validate_runes(runes, knowledge))
    violations.extend(validate_enchantments(enchantments, knowledge))
    if spell not in knowledge.spells:
        violations.append(f"Phép bổ trợ không hợp lệ: {spell}.")
    return violations
