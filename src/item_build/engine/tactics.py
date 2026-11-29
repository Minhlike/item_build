from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .knowledge import KnowledgeAdapter
from .threat import TeamThreatEncoding


@dataclass(frozen=True)
class TacticalRule:
    id: str
    priority: int
    phase: str
    condition_desc: str
    fast_snippet: str
    full_snippet: str
    conflicts_with: tuple[str, ...] = ()
    applies_to_heroes: tuple[str, ...] = ()
    version_tag: str = "vn-2026-11-26"


CURATED_THANE_RULES: tuple[TacticalRule, ...] = (
    TacticalRule(
        id="thane-mid-open",
        priority=100,
        phase="early",
        condition_desc="Thane SP mặc định xuất phát Mid nếu an toàn",
        fast_snippet="Mid đầu trận đẩy phụ lính rồi kiểm sông.",
        full_snippet="Đầu trận ưu tiên xuất phát Mid hỗ trợ dọn lính rồi kiểm soát sông nếu chủ lực an toàn.",
    ),
    TacticalRule(
        id="florentino-flower-line",
        priority=95,
        phase="mid",
        condition_desc="Địch có Florentino (chuẩn theo HP tối đa & vòng hoa)",
        fast_snippet="Tránh đứng tuyến nhặt hoa Florentino, không ỷ nhiều máu.",
        full_snippet="Không đứng trên tuyến nhặt hoa Florentino; ép góc đẩy để cắt nhịp nhặt hoa và lưu ý sát thương chuẩn theo % máu tối đa.",
        applies_to_heroes=("florentino",),
    ),
    TacticalRule(
        id="nakroth-cc-window",
        priority=92,
        phase="mid",
        condition_desc="Địch có Nakroth (miễn khống chiêu cuối & cơ động cao)",
        fast_snippet="Giữ khống chế sau cửa sổ miễn khống Nakroth.",
        full_snippet="Giữ Chiêu 1 hoặc Chiêu 2 cho tới khi Nakroth hết cửa sổ miễn khống chiêu cuối hoặc cạn lượt lướt.",
        applies_to_heroes=("nakroth",),
    ),
    TacticalRule(
        id="tulen-ult-block",
        priority=91,
        phase="mid",
        condition_desc="Địch có Tulen (chiêu cuối khóa mục tiêu, đồng đội có thể chặn)",
        fast_snippet="Chặn chiêu cuối Tulen khi còn đủ máu sống sót.",
        full_snippet="Sẵn sàng đứng chắn tuyến đạn chiêu cuối Tulen cho đồng đội thấp máu nếu Thane đủ máu sống sót.",
        applies_to_heroes=("tulen",),
    ),
    TacticalRule(
        id="liliana-aoe-spread",
        priority=89,
        phase="mid",
        condition_desc="Địch có Liliana (cấu rỉa và sát thương diện rộng)",
        fast_snippet="Tản đội hình hạn chế cầu phép diện rộng Liliana.",
        full_snippet="Nhắc đồng đội tản góc để hạn chế sát thương diện rộng và chuỗi lao dạng cáo của Liliana.",
        applies_to_heroes=("liliana",),
    ),
    TacticalRule(
        id="helen-antiheal-timing",
        priority=90,
        phase="mid",
        condition_desc="Địch có Helen hoặc hồi phục mạnh",
        fast_snippet="Canh giảm hồi đúng nhịp hồi Helen.",
        full_snippet="Áp sát giữ Hỏa diệm hoặc nhịp giảm hồi đúng lúc đối phương đang được Helen hồi máu thực tế.",
        applies_to_heroes=("helen", "dyadia"),
    ),
    TacticalRule(
        id="hayate-true-mark",
        priority=93,
        phase="late",
        condition_desc="Địch có Hayate (chuẩn theo dấu & cơ động)",
        fast_snippet="Giữ đẩy ngắt chiêu cuối Hayate khi áp sát.",
        full_snippet="Giữ Chiêu 1 đẩy ngắt nhịp lao chiêu cuối của Hayate và đổi góc trước khi tích đủ dấu sát thương chuẩn.",
        applies_to_heroes=("hayate",),
    ),
    TacticalRule(
        id="stealth-vs-untargetable",
        priority=88,
        phase="mid",
        condition_desc="Địch có tướng tàng hình thật (Ngộ Không, Quillen, Kaine)",
        fast_snippet="Giữ kỹ năng bảo kê cho người yếu khi mất dấu tàng hình.",
        full_snippet="Phân biệt tàng hình thật với không thể bị chọn: giữ tầm nhìn cửa sông và chừa Chiêu 1 cạnh chủ lực khi mất dấu sát thủ.",
        applies_to_heroes=("ngo-khong", "quillen", "kaine", "batman"),
    ),
    TacticalRule(
        id="untargetable-hold-cc",
        priority=86,
        phase="mid",
        condition_desc="Địch có tướng không thể bị chọn (Keera, Lauriel, Paine, Murad, Zill)",
        fast_snippet="Không ném khống chế chính vào mục tiêu đang không thể chọn.",
        full_snippet="Sai lầm cần tránh là xả hết khống chế khi mục tiêu đang trong trạng thái không thể bị chọn.",
        applies_to_heroes=("keera", "lauriel", "paine", "murad", "zill"),
    ),
    TacticalRule(
        id="shield-vs-antiheal",
        priority=84,
        phase="mid",
        condition_desc="Địch dùng nhiều lá chắn nhưng ít hồi máu",
        fast_snippet="Giảm hồi không làm giảm lá chắn địch.",
        full_snippet="Lưu ý giảm hồi phục không cắt lá chắn (Alice, Xeniel, Evita); ưu tiên tách góc thay vì lao cố phá khiên.",
        applies_to_heroes=("alice", "xeniel", "evita"),
    ),
    TacticalRule(
        id="peel-dive-priority",
        priority=82,
        phase="late",
        condition_desc="Địch có áp lực lao vào tuyến sau",
        fast_snippet="Ưu tiên bảo kê chủ lực, phản giao tranh khi bất lợi.",
        full_snippet="Khi thắng thế chủ động kiểm soát mục tiêu lớn và ép góc; nếu bị ép, lùi giữ vòng bảo kê và ưu tiên phản giao tranh.",
        conflicts_with=("hard-engage-priority",),
    ),
    TacticalRule(
        id="hard-engage-priority",
        priority=76,
        phase="late",
        condition_desc="Địch thiên cấu rỉa tầm xa, thiếu lao vào",
        fast_snippet="Tìm góc Tốc biến mở khi đồng đội đủ tầm theo.",
        full_snippet="Nếu đội đang dẫn và đồng đội theo kịp, tìm góc Tốc biến mở ép xạ thủ địch; nếu bị ép thì nhường lính và chờ phản công.",
        conflicts_with=("peel-dive-priority",),
    ),
)


def _trim_word_limit(text: str, limit: int) -> str:
    words = text.split()
    if len(words) <= limit:
        return text
    trimmed = " ".join(words[:limit]).rstrip(",;:")
    if not trimmed.endswith("."):
        trimmed += "."
    return trimmed


def generate_tactics(
    threat: TeamThreatEncoding,
    items: list[str],
    knowledge: KnowledgeAdapter,
) -> dict[str, Any]:
    """Generate structured Fast Draft (<=50w) and Full (80-120w) Vietnamese tactics."""
    enemy_set = set(threat.enemy_ids)
    matched: list[TacticalRule] = []
    for rule in CURATED_THANE_RULES:
        if rule.id == "thane-mid-open":
            matched.append(rule)
        elif rule.applies_to_heroes and (enemy_set & set(rule.applies_to_heroes)):
            matched.append(rule)
        elif rule.id == "peel-dive-priority" and (
            threat.axis_max["dive"] >= 0.40 or threat.axis_max["carry_access"] >= 0.40
        ):
            matched.append(rule)
        elif rule.id == "hard-engage-priority" and (
            threat.axis_max["poke"] >= 0.45 and threat.axis_max["dive"] < 0.40
        ):
            matched.append(rule)

    # Sort by priority descending & resolve explicit conflicts
    matched.sort(key=lambda r: -r.priority)
    selected: list[TacticalRule] = []
    blocked: set[str] = set()
    for rule in matched:
        if rule.id in blocked:
            continue
        selected.append(rule)
        blocked.update(rule.conflicts_with)

    # Fast Draft tactic: must start with Mid and stay <= 50 words
    fast_parts = ["Mid đầu trận"]
    fast_body = [
        r.fast_snippet[0].lower() + r.fast_snippet[1:]
        for r in selected
        if r.id != "thane-mid-open"
    ][:3]
    if not fast_body:
        fast_body = ["kiểm soát sông, bảo kê chủ lực, không mở lẻ khi đồng đội chưa theo kịp."]
    fast_text = f"{fast_parts[0]}, " + " ".join(fast_body)
    fast_text = _trim_word_limit(fast_text, 50)

    # Full tactic: 80-120 words covering Đầu trận, Giữa trận, Cuối trận, Thắng thế, Bị ép, Sai lầm
    early_txt = "Đầu trận: xuất phát Mid hỗ trợ dọn lính rồi kiểm soát sông và vòng rừng chủ lực."
    mid_rules = [r.full_snippet for r in selected if r.id != "thane-mid-open" and r.phase == "mid"][:2]
    if not mid_rules:
        mid_rules = ["Giữ góc đứng giữa chủ lực và cửa sông, tránh mở giao tranh khi đồng đội chưa đủ tầm theo."]
    mid_txt = "Giữa trận: " + " ".join(mid_rules)

    late_rules = [r.full_snippet for r in selected if r.phase == "late"][:1]
    if not late_rules:
        late_rules = ["Ưu tiên kiểm soát mục tiêu lớn cùng đồng đội và phản giao tranh khi địch lao vào."]
    late_txt = "Cuối trận: " + " ".join(late_rules)

    if threat.match_state == "ahead":
        state_txt = "Đang thắng thế: chủ động ép tầm nhìn hang mục tiêu và giữ đường lui cho chủ lực."
    elif threat.match_state == "behind":
        state_txt = "Đang bị ép: thu hẹp đội hình bảo kê tuyến sau, chờ địch lộ kỹ năng quan trọng mới phản công."
    else:
        state_txt = "Nếu thắng thế thì ép tầm nhìn mục tiêu lớn; nếu bị ép thì ưu tiên phản giao tranh bảo kê chủ lực."

    mistake_txt = "Sai lầm cần tránh: lao mở đơn độc quá tầm hỗ trợ của xạ thủ hoặc pháp sư"
    if "ao-choang-than-ra" not in items and threat.axis_sum["healing"] >= 0.85:
        mistake_txt += " và bỏ qua nhịp hồi máu mạnh của đối phương."
    elif "untargetable-hold-cc" in {r.id for r in selected}:
        mistake_txt += " hoặc tung khống chế chính lúc địch không thể bị chọn."
    else:
        mistake_txt += "."

    full_text = f"{early_txt} {mid_txt} {late_txt} {state_txt} {mistake_txt}"
    # Ensure full_text sits cleanly inside 80-120 words
    words = full_text.split()
    if len(words) < 80:
        extra = (
            " Kiểm tra đường rút ở hang Rồng hoặc Caesar trước khi cam kết chiêu cuối"
            " và tận dụng nội tại giảm sát thương khi máu thấp để câu kéo kỹ năng địch."
        )
        full_text += extra
        words = full_text.split()
    if len(words) > 120:
        full_text = _trim_word_limit(full_text, 118)

    # Also pull matched team_threats from L1 pack
    pack_threats = [
        {
            "id": rule["id"],
            "enemies": rule["enemies"],
            "pattern": rule["pattern"],
            "response": rule["response"],
        }
        for rule in threat.matched_team_threats
    ]

    return {
        "patch_id": knowledge.patch_id,
        "fast_draft": fast_text,
        "fast_draft_word_count": len(fast_text.split()),
        "full": full_text,
        "full_word_count": len(full_text.split()),
        "active_rules": [
            {"id": r.id, "priority": r.priority, "phase": r.phase, "condition": r.condition_desc}
            for r in selected
        ],
        "matched_team_threats": pack_threats,
    }
