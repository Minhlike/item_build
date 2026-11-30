from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from .knowledge import KnowledgeAdapter
from .mechanism_graph import TeamMechanismSummary
from .symbolic import SymbolicReport


@dataclass(frozen=True)
class TacticalAction:
    """Structured combat tactical action grounded in team mechanisms & owned build items."""

    phase: str
    objective: str
    action: str
    target: str
    trigger: str
    precondition: str
    required_item: str | None
    skill_to_reserve: str
    avoid_condition: str
    priority: int
    concise_clause: str
    full_clause: str
    threat: str = ""
    position: str = ""
    timing: str = ""
    fallback: str = ""


def _enrich_action(a: TacticalAction) -> TacticalAction:
    """Ensure every structured action populates Threat, Position, Timing, Fallback."""
    if a.threat and a.position and a.timing and a.fallback:
        return a
    pos_default = {
        "early": "Bụi cửa sông / đường giữa an toàn",
        "mid": "Giữa tuyến đầu và tầm bảo kê chủ lực",
        "late": "Cận tuyến chủ lực hoặc góc bọc sườn mục tiêu lớn",
    }.get(a.phase, "Tuyến giữa giao tranh")
    return TacticalAction(
        phase=a.phase,
        objective=a.objective,
        action=a.action,
        target=a.target,
        trigger=a.trigger,
        precondition=a.precondition,
        required_item=a.required_item,
        skill_to_reserve=a.skill_to_reserve,
        avoid_condition=a.avoid_condition,
        priority=a.priority,
        concise_clause=a.concise_clause,
        full_clause=a.full_clause,
        threat=a.threat or a.objective,
        position=a.position or pos_default,
        timing=a.timing or a.trigger,
        fallback=a.fallback or a.avoid_condition,
    )


def _pack_complete_sentences(clauses: list[str], word_limit: int) -> str:
    """Greedily pack complete Vietnamese clauses without ever truncating mid-sentence."""
    selected: list[str] = []
    used = 0
    for idx, raw in enumerate(clauses):
        clause = raw.strip().rstrip(",;:")
        if idx == 0:
            part = clause
        else:
            part = clause.rstrip(".")
            if not part.endswith("."):
                part += "."
        words = part.split()
        # Connect first two naturally with comma if both are compact
        if idx == 0:
            selected.append(part)
            used += len(words)
        else:
            candidate_len = used + len(words)
            if candidate_len <= word_limit:
                selected.append(part)
                used = candidate_len
    if len(selected) == 1:
        text = selected[0].rstrip(".") + ", kiểm soát sông, bảo kê chủ lực."
        if len(text.split()) <= word_limit:
            return text
        return selected[0].rstrip(".") + "."
    out = selected[0].rstrip(".") + ", " + " ".join(selected[1:])
    if len(out.split()) > word_limit:
        out = selected[0].rstrip(".") + "."
    if not out.endswith("."):
        out += "."
    return out


class TacticalPlanner:
    """Mechanism-driven structured tactical & explanation planner (replaces static templates)."""

    def plan(
        self,
        summary: TeamMechanismSummary,
        report: SymbolicReport,
        chosen_items: list[str],
        knowledge: KnowledgeAdapter,
        *,
        synergy_report: Any | None = None,
        runes: Any | None = None,
        spell: str = "toc-bien",
        counterfactuals: list[Any] | None = None,
    ) -> dict[str, Any]:
        item_set = set(chosen_items)
        enemy_set = set(summary.enemy_ids)
        by_id = {h.hero_id: h for h in summary.heroes}
        actions: list[TacticalAction] = []

        # 1. Early Mid rotation when safe + river vision (Priority 100)
        actions.append(
            TacticalAction(
                phase="early",
                objective="Lấy tiên cơ đường giữa và tầm nhìn sông",
                action="Đi Mid đầu trận đẩy phụ lính rồi kiểm soát sông bảo kê rừng/chủ lực.",
                target="Đường giữa & cửa sông",
                trigger="Ngay nhịp lính đầu tiên khi chủ lực đường dưới an toàn",
                precondition="Chủ lực chưa bị băng trụ hoặc ép mất lính",
                required_item=None,
                skill_to_reserve="Chiêu 1 nếu rừng địch có khả năng cướp sớm",
                avoid_condition="Không qua sông quá sâu khi mất dấu rừng và mid địch",
                priority=100,
                concise_clause="Mid đầu trận đẩy lính rồi kiểm sông",
                full_clause="Đầu trận ưu tiên Mid đẩy phụ lính khi chủ lực an toàn để kiểm soát sông và vòng rừng.",
            )
        )

        # 2. Owned Support Active Usage (Strictly bound to actual chosen_items[0])
        sup = chosen_items[0]
        if "ma-nhan" in sup and summary.true_stealth_heroes:
            names = ", ".join(by_id[h].name for h in sorted(summary.true_stealth_heroes))
            actions.append(
                TacticalAction(
                    phase="mid",
                    objective="Lộ diện sát thủ tàng hình trước khi chủ lực bị sốc",
                    action=f"Bật Ma nhãn soi vùng tối cạnh chủ lực khi mất dấu {names}.",
                    target=names,
                    trigger=f"Khi {names} biến mất khỏi bản đồ lúc áp sát mục tiêu",
                    precondition="Sở hữu trang bị Ma nhãn và còn tầm tiếp cận đội hình",
                    required_item=sup,
                    skill_to_reserve="Chiêu 1 đẩy ngắt áp sát ngay sau khi lộ diện",
                    avoid_condition="Không bật Ma nhãn quá sớm khi địch vẫn lộ mặt ở cánh khác",
                    priority=97,
                    concise_clause=f"bật Ma nhãn soi {names} bảo kê chủ lực.",
                    full_clause=f"Giữa trận giữ Ma nhãn soi bụi rậm ngay khi mất dấu {names}, chừa Chiêu 1 đẩy cắt nhịp lao vào chủ lực.",
                )
            )
        elif "mo-troi" in sup and (summary.cleansable_cc_heroes or summary.cleansable_cc_pressure >= 0.65):
            cc_names = ", ".join(by_id[h].name for h in sorted(summary.cleansable_cc_heroes)[:3])
            cc_label = f"giải được từ {cc_names}" if cc_names else "diện rộng từ địch"
            concise_cc = f"giữ Mở trói giải khống chế {cc_names}." if cc_names else "giữ Mở trói giải khống chế cho chủ lực."
            actions.append(
                TacticalAction(
                    phase="mid",
                    objective="Giải khống chế kịp thời cho chủ lực",
                    action=f"Giữ Mở trói giải chuỗi khống chế {cc_label}.",
                    target=cc_names or "chủ lực đồng đội",
                    trigger="Ngay khoảnh khắc chủ lực dính choáng, trói hoặc đóng băng đầu tiên",
                    precondition="Sở hữu Đại địa Mở trói và đứng trong tầm giải",
                    required_item=sup,
                    skill_to_reserve="Chiêu 1/Chiêu 2 chặn nhịp lao bồi sát thương",
                    avoid_condition="Không bấm Mở trói theo thói quen trước khi khống chế trúng đích (và không kỳ vọng giải được áp chế)",
                    priority=96,
                    concise_clause=concise_cc,
                    full_clause=f"Giữ Đại địa Mở trói đúng khoảnh khắc chủ lực trúng khống chế {cc_label}.",
                )
            )
        elif "than-khien" in sup:
            actions.append(
                TacticalAction(
                    phase="mid",
                    objective="Hấp thụ dồn sát thương mở đầu cho tuyến sau",
                    action="Bật Thần khiên che chủ lực ngay nhịp địch dồn sát thương mở đầu.",
                    target="Chủ lực đồng đội",
                    trigger="Khi đối phương tung chiêu dồn hoặc lao vào tầm giao tranh",
                    precondition="Sở hữu Đại địa Thần khiên còn hồi",
                    required_item=sup,
                    skill_to_reserve="Chiêu 1 hất văng sát thủ/đấu sĩ",
                    avoid_condition="Không mở Thần khiên khi đồng đội ở ngoài tầm lá chắn",
                    priority=93,
                    concise_clause="bật Thần khiên che nhịp dồn đầu cho chủ lực.",
                    full_clause="Canh bật Thần khiên đúng nhịp địch dồn kỹ năng để giảm sốc cho chủ lực rồi hất đẩy tách đội hình.",
                )
            )

        # 3. Suppression warning (ONLY if suppression_heroes present)
        if summary.suppression_heroes:
            s_names = ", ".join(by_id[h].name for h in sorted(summary.suppression_heroes))
            actions.append(
                TacticalAction(
                    phase="mid",
                    objective="Ngắt chiêu cuối Áp chế không thể giải trừ",
                    action=f"Giữ Chiêu 1 đẩy ngắt kênh hoặc ép tách góc {s_names}.",
                    target=s_names,
                    trigger=f"Khi {s_names} tiến vào tầm dùng Áp chế lên chủ lực",
                    precondition="Thane còn Chiêu 1 hoặc góc Tốc biến áp sát",
                    required_item=None,
                    skill_to_reserve="Chiêu 1 Xung phong",
                    avoid_condition="Không để chủ lực tự tin bước lên vì tưởng kháng hiệu ứng giải được Áp chế",
                    priority=95,
                    concise_clause=f"giữ Chiêu 1 cắt nhịp Áp chế {s_names}.",
                    full_clause=f"Áp chế của {s_names} không thể giải trừ bằng trang bị; giữ Chiêu 1 để ngắt kênh hoặc tách tầm.",
                )
            )

        # 4. Owned Ra Anti-Heal (STRICTLY requires ao-choang-than-ra in items AND real healers present)
        if "ao-choang-than-ra" in item_set and summary.heavy_healer_ids:
            h_names = ", ".join(by_id[h].name for h in sorted(summary.heavy_healer_ids)[:3])
            actions.append(
                TacticalAction(
                    phase="mid",
                    objective="Áp dụng giảm hồi máu 40% lên nguồn hồi phục thực tế",
                    action=f"Áp sát giữ Hỏa diệm Áo choàng thần Ra chạm {h_names} đúng nhịp hồi máu.",
                    target=h_names,
                    trigger=f"Khi {h_names} bật chiêu hồi phục hoặc giao tranh kéo dài",
                    precondition="Sở hữu Áo choàng thần Ra và đứng trong tầm đốt cận chiến",
                    required_item="ao-choang-than-ra",
                    skill_to_reserve="Chiêu 2 làm chậm giữ cự ly đốt Hỏa diệm",
                    avoid_condition="Không bỏ đội hình chạy quá sâu chỉ để đuổi mục tiêu hồi máu tuyến sau",
                    priority=94,
                    concise_clause=f"áp sát giữ Ra đốt giảm hồi {h_names}.",
                    full_clause=f"Khi lên Áo choàng thần Ra, áp sát giữ Hỏa diệm chạm {h_names} đúng nhịp hồi phục mà vẫn giữ cự ly bảo kê.",
                )
            )

        # 5. Shield vs Anti-heal nuance (ONLY if enemy has shields without heavy healing and Ra not owned)
        if summary.shield_hero_ids and not summary.heavy_healer_ids and "ao-choang-than-ra" not in item_set:
            sh_names = ", ".join(by_id[h].name for h in sorted(summary.shield_hero_ids)[:2])
            actions.append(
                TacticalAction(
                    phase="mid",
                    objective="Xử lý giao tranh trước lá chắn lớn mà không phí tài nguyên",
                    action=f"Tách góc chờ hết khiên của {sh_names} trước khi phản công.",
                    target=sh_names,
                    trigger=f"Khi {sh_names} kích hoạt khiên bảo hộ diện rộng",
                    precondition="Địch sở hữu kỹ năng tạo lá chắn",
                    required_item=None,
                    skill_to_reserve="Chiêu 1 và Chiêu cuối chờ khoảnh khắc khiên vừa tắt",
                    avoid_condition="Không dồn hết kỹ năng hoặc trông chờ hiệu ứng giảm hồi cắt được lá chắn",
                    priority=86,
                    concise_clause=f"chờ hết khiên {sh_names} hãy dồn phản công.",
                    full_clause=f"Giảm hồi không cắt được lá chắn từ {sh_names}; giữ nhịp lùi nhẹ chờ khiên hết hiệu lực rồi phản đẩy.",
                )
            )

        # 6. Mechanism-specific hero counterplay rules (strictly for heroes actually in enemy_set)
        if "florentino" in enemy_set:
            actions.append(
                TacticalAction(
                    phase="mid",
                    objective="Cắt chuỗi hoa và sát thương chuẩn theo %HP tối đa",
                    action="Đẩy chéo cắt tuyến nhặt hoa Florentino, tránh đứng solo ỷ nhiều máu.",
                    target="Florentino",
                    trigger="Khi Florentino ném chiêu tung hoa lao vào tuyến trước",
                    precondition="Florentino có mặt trong đội địch",
                    required_item=None,
                    skill_to_reserve="Chiêu 1 đẩy lệch hướng hoa",
                    avoid_condition="Không đứng trực diện làm điểm tựa cho Florentino nhặt liên hoàn hoa",
                    priority=94,
                    concise_clause="đẩy lệch tuyến hoa Florentino.",
                    full_clause="Trước Florentino, đẩy lệch góc cắt tuyến nhặt hoa và không ỷ nhiều HP trước chuẩn theo % máu tối đa.",
                )
            )
        if "hayate" in enemy_set:
            actions.append(
                TacticalAction(
                    phase="late",
                    objective="Ngắt Bão phi tiêu và giảm tích dấu chuẩn",
                    action="Giữ Chiêu 1 cắt chiêu cuối Hayate khi lao vào đội hình.",
                    target="Hayate",
                    trigger="Khi Hayate lướt vào mở Bão phi tiêu",
                    precondition="Hayate trong đội địch",
                    required_item=None,
                    skill_to_reserve="Chiêu 1 Xung phong",
                    avoid_condition="Không xả Chiêu 1 mở hụt để Hayate tự do xả chiêu cuối",
                    priority=93,
                    concise_clause="giữ Chiêu 1 ngắt chiêu cuối Hayate.",
                    full_clause="Chừa Chiêu 1 đẩy cắt ngay lúc Hayate lao vào tung chiêu cuối và đổi góc tránh ăn trọn chuỗi tích dấu.",
                )
            )
        if "nakroth" in enemy_set:
            actions.append(
                TacticalAction(
                    phase="mid",
                    objective="Không lãng phí khống chế vào cửa sổ miễn khống",
                    action="Chừa Chiêu 1/2 sau khi Nakroth hết miễn khống chiêu cuối.",
                    target="Nakroth",
                    trigger="Khi Nakroth đang xoay Gươm hành quyết hoặc còn lướt",
                    precondition="Nakroth trong đội địch",
                    required_item=None,
                    skill_to_reserve="Chiêu 1 và Chiêu 2",
                    avoid_condition="Không tung đẩy lúc Nakroth đang miễn khống",
                    priority=90,
                    concise_clause="đẩy Nakroth sau khi hết miễn khống.",
                    full_clause="Giữ khống chế chờ Nakroth kết thúc cửa sổ miễn khống chiêu cuối hoặc cạn lướt mới đẩy phản công.",
                )
            )
        if "tulen" in enemy_set:
            actions.append(
                TacticalAction(
                    phase="mid",
                    objective="Che đạn kết liễu Lôi điểu cho đồng đội yếu máu",
                    action="Chủ động đứng chắn đường đạn chiêu cuối Tulen khi đủ máu.",
                    target="Tulen",
                    trigger="Khi Tulen khóa Lôi điểu vào đồng đội thấp máu",
                    precondition="Thane còn đủ HP/khiên sống sót qua phát đạn",
                    required_item=None,
                    skill_to_reserve="Nội tại giảm sát thương khi máu thấp",
                    avoid_condition="Không đứng chắn khi bản thân gần cạn máu mà đồng đội khác ở sau cũng thấp máu",
                    priority=89,
                    concise_clause="chặn tia chiêu cuối Tulen khi đủ máu.",
                    full_clause="Quan sát đường tia Lôi điểu của Tulen để đứng chắn cho chủ lực thấp máu khi bản thân đủ chống chịu.",
                )
            )
        if summary.untargetable_heroes:
            ut_names = ", ".join(by_id[h].name for h in sorted(summary.untargetable_heroes)[:2])
            actions.append(
                TacticalAction(
                    phase="mid",
                    objective="Tránh ném khống chế vào trạng thái không thể bị chọn",
                    action=f"Chờ {ut_names} hết khung không thể chọn mới tung khống chế.",
                    target=ut_names,
                    trigger=f"Khi {ut_names} kích hoạt lướt hoặc chiêu cuối ẩn dạng",
                    precondition="Địch có cơ chế không thể bị chọn",
                    required_item=None,
                    skill_to_reserve="Chiêu 1/Chiêu 2 giữ tới khoảnh khắc hiện thân",
                    avoid_condition="Không xả hết khống chế ngay khi địch vừa vào khung không thể chọn",
                    priority=88,
                    concise_clause=f"chờ {ut_names} hết không thể chọn mới đẩy.",
                    full_clause=f"Không xả hết khống chế vào thời điểm {ut_names} đang không thể bị chọn; canh nhịp rơi chiêu để phản đẩy.",
                )
            )
        shield_to_heal_heroes = [
            h.name for h in summary.heroes if "shield_to_heal" in h.heal_mechanisms
        ]
        if shield_to_heal_heroes:
            sth_names = ", ".join(shield_to_heal_heroes[:2])
            actions.append(
                TacticalAction(
                    phase="mid",
                    objective="Ngắt nhịp chuyển lá chắn thành hồi máu",
                    action=f"Giữ Hỏa diệm của Ra bám {sth_names} khi chuyển khiên thành máu và tránh đứng sát quá đông.",
                    target=sth_names,
                    trigger=f"Khi {sth_names} tích lá chắn/dấu chuẩn bị chuyển hóa hồi máu",
                    precondition="Địch sở hữu cơ chế chuyển hóa lá chắn thành máu",
                    required_item="ao-choang-than-ra",
                    skill_to_reserve="Chiêu 1 / Chiêu 2 ngắt nhịp quét chuẩn",
                    avoid_condition=f"Không để {sth_names} quét trúng nhiều người rồi hồi máu tự do",
                    priority=78,
                    concise_clause=f"bám {sth_names} đốt giảm hồi lúc chuyển khiên thành máu.",
                    full_clause=f"Với cơ chế chuyển lá chắn thành máu của {sth_names}, vừa giữ tầm không cho tích khiên đông người vừa duy trì Hỏa diệm giảm phần máu hồi lại.",
                )
            )
        dmg_imm_heroes = [
            h.name for h in summary.heroes
            if "damage_immunity" in h.defense_states and h.hero_id not in set(summary.untargetable_heroes)
        ]
        if dmg_imm_heroes:
            di_names = ", ".join(dmg_imm_heroes[:2])
            actions.append(
                TacticalAction(
                    phase="mid",
                    objective="Câu hết cửa sổ miễn sát thương trước khi dồn hạ",
                    action=f"Chỉ tung Chiêu 3 Excalibur sau khi {di_names} hết cửa sổ miễn thương/bất tử.",
                    target=di_names,
                    trigger=f"Khi {di_names} bật miễn sát thương",
                    precondition="Địch có cơ chế miễn tử/miễn sát thương tạm thời",
                    required_item=None,
                    skill_to_reserve="Chiêu 1 đẩy tách + Chiêu 3 kết liễu trễ",
                    avoid_condition=f"Không dồn Excalibur vào khoảnh khắc {di_names} còn miễn sát thương",
                    priority=74,
                    concise_clause=f"chờ {di_names} hết miễn sát thương mới tung Excalibur.",
                    full_clause=f"Canh thời điểm {di_names} hết trạng thái miễn sát thương rồi mới đẩy khống chế nối Excalibur để tránh hụt sát thương.",
                )
            )

        # 7. Late-game teamfight posture & macro (Phase: late)
        if summary.match_state == "ahead":
            late_clause = "Đang thắng thế: ép tầm nhìn Rồng/Caesar nhưng giữ chiêu bảo kê chủ lực."
        elif summary.match_state == "behind":
            late_clause = "Đang bị ép: thu gọn vòng bảo kê quanh chủ lực, chờ địch lộ chiêu rồi phản đẩy."
        else:
            late_clause = "Thắng thế ép mục tiêu lớn; bị ép thu vòng bảo kê phản giao tranh."
        actions.append(
            TacticalAction(
                phase="late",
                objective="Kiểm soát mục tiêu lớn và chọn thời điểm mở hoặc phản giao tranh",
                action=late_clause,
                target="Mục tiêu lớn & chủ lực đồng đội",
                trigger="Giai đoạn Rồng ánh sáng / Caesar và đẩy nhà chính",
                precondition="Đồng đội chủ lực có góc bắn an toàn",
                required_item=None,
                skill_to_reserve="Chiêu cuối cho dồn kết liễu hoặc giải vây",
                avoid_condition="Không Tốc biến mở đơn độc ngoài tầm bồi sát thương của xạ thủ/pháp sư",
                priority=82,
                concise_clause="bảo kê chủ lực, tránh mở lẻ.",
                full_clause=late_clause,
            )
        )

        # 8. Missing enemy caution (Group G)
        if summary.missing_enemy_slots > 0:
            actions.append(
                TacticalAction(
                    phase="late",
                    objective="Chừa biên an toàn trước các vị trí địch chưa lộ",
                    action=f"Thiếu {summary.missing_enemy_slots} tướng địch: giữ góc đứng kín cánh sườn cho chủ lực.",
                    target="Bụi rậm / cánh sườn chưa kiểm",
                    trigger="Trước mọi tình huống mở giao tranh khi chưa thấy đủ đối phương",
                    precondition=f"Đầu vào còn thiếu {summary.missing_enemy_slots} tướng",
                    required_item=None,
                    skill_to_reserve="Chiêu 1 cảnh giới bọc sườn",
                    avoid_condition="Không dồn toàn bộ kỹ năng vào 1–2 mục tiêu lộ trước",
                    priority=84,
                    concise_clause=f"cảnh giới cánh sườn do thiếu {summary.missing_enemy_slots} tướng.",
                    full_clause=f"Cảnh báo thiếu {summary.missing_enemy_slots} tướng địch: ưu tiên kiểm bụi sườn an toàn thay vì dồn hết chiêu sớm.",
                )
            )

        # Deterministic sort by priority descending then target/objective + enrich 8 structured slots
        actions = [_enrich_action(a) for a in actions]
        actions.sort(key=lambda a: (-a.priority, a.phase, a.target, a.objective))

        fast_clauses = [a.concise_clause for a in actions]
        fast_text = _pack_complete_sentences(fast_clauses, 50)

        # Construct coherent 80-120 word full tactic without filler repetition
        early_part = actions[0].full_clause
        mid_parts = [a.full_clause for a in actions[1:] if a.phase == "mid"][:3]
        if not mid_parts:
            mid_parts = ["Giữ vị trí giữa hàng đầu và chủ lực để kiểm soát bụi cửa sông."]
        late_parts = [a.full_clause for a in actions[1:] if a.phase == "late"][:2]
        mistake_part = (
            "Sai lầm cần tránh: lao mở đơn độc quá tầm hỗ trợ của tuyến sau"
            + (" hoặc bỏ quên giữ góc hồi sinh cuối trận." if "giap-ho-menh" in item_set else " hoặc dùng chiêu vô ích vào mục tiêu không thể chọn." if summary.untargetable_heroes else ".")
        )
        full_text = " ".join([early_part, *mid_parts, *late_parts, mistake_part])
        full_words = full_text.split()
        if len(full_words) < 80:
            full_text += " Kiểm tra hang Rồng hoặc Caesar trước khi cam kết chiêu cuối và tận dụng nội tại giảm sát thương khi máu thấp để giữ nhịp rút an toàn."
        if len(full_text.split()) > 120:
            # Drop lowest-priority trailing clause cleanly rather than chopping words mid-sentence
            sentences = [s.strip() for s in full_text.split(".") if s.strip()]
            rebuilt: list[str] = []
            wcount = 0
            for sent in sentences:
                sw = sent.split()
                if wcount + len(sw) + 1 <= 118:
                    rebuilt.append(sent + ".")
                    wcount += len(sw)
            full_text = " ".join(rebuilt) if rebuilt else full_text

        # Build V4 structured_plan grounded in TeamSynergyReport & runes/spell
        interactions = list(getattr(synergy_report, "interactions", ())) if synergy_report is not None else []
        synergies = list(getattr(synergy_report, "synergies", ())) if synergy_report is not None else []
        prio_cc = next(iter(sorted(interactions, key=lambda x: -x.s1_interrupt_value)), None)
        prio_peel = next(iter(sorted(interactions, key=lambda x: -x.peel_priority)), None)
        do_not_chase = [
            f"{it.hero_name} ({it.wait_window_reason or 'cơ động/thả diều cao'})"
            for it in interactions
            if it.do_not_chase
        ]

        rune_ms_label = "4% tốc chạy + 450 máu (Nhóm B)"
        if runes is not None:
            from .constraints import compute_rune_move_speed

            rms = compute_rune_move_speed(runes, knowledge)
            if abs(rms - 0.10) <= 1e-4:
                rune_ms_label = "10% tốc chạy (Nhóm A)"

        sup_timing = (
            "Kích hoạt ngay khi mất dấu sát thủ tàng hình gần chủ lực."
            if "ma-nhan" in sup
            else (
                "Giữ cho khoảnh khắc chủ lực dính khống chế đầu tiên giải được."
                if "mo-troi" in sup
                else "Bật ngay nhịp địch tung combo dồn sát thương vào tuyến sau."
            )
        )
        spell_posture = (
            "Phép Tốc biến: giữ cho góc Tốc biến + Chiêu 1 cắt kênh chiêu hoặc ép góc mở bất ngờ khi đồng đội theo kịp."
            if spell == "toc-bien"
            else "Phép Suy nhược: giữ cho khoảnh khắc sát thủ/đấu sĩ địch lao vào tầm sát thương lên chủ lực."
        )
        macro_phases = {
            "early": f"Mid đầu trận đẩy phụ lính khi chủ lực an toàn rồi kiểm soát sông/bụi bằng bảng ngọc {rune_ms_label}.",
            "mid": "Hoàn thành mốc slot 3–4 trước giao tranh Rồng/Caesar; giữ cự ly vừa tầm bảo kê vừa áp sát nguồn hồi máu nếu có Ra.",
            "late": f"{actions[-1].full_clause} {spell_posture}",
        }
        structured_plan = {
            "priority_cc_target": (
                f"{prio_cc.hero_name} (giá trị cắt S1={prio_cc.s1_interrupt_value:.2f})"
                if prio_cc is not None
                else "Mục tiêu chủ lực/kênh chiêu địch"
            ),
            "reserve_peel_target": (
                f"{prio_peel.hero_name} (ưu tiên bảo kê={prio_peel.peel_priority:.2f})"
                if prio_peel is not None
                else "Mối đe dọa băng càn tuyến sau"
            ),
            "do_not_chase_targets": do_not_chase,
            "engage_condition": (
                "Chỉ mở khi thấy đủ góc sườn/chủ lực sẵn sàng và không bỏ trống tuyến sau cho sát thủ."
                if summary.true_stealth_heroes or summary.suppression_heroes
                else "Mở ép góc khi địch lộ chiêu khống chế chính hoặc lệch vị trí quanh mục tiêu."
            ),
            "peel_condition": "Ưu tiên đẩy lùi nguồn dồn sát thương/áp sát khỏi chủ lực trước khi rượt đổi mục tiêu thấp máu.",
            "support_active_timing": sup_timing,
            "macro_phases": macro_phases,
            "objective_plan": "Kiểm bụi cửa sông và góc hông hang Rồng/Caesar sớm 10–15s; không đổi hết chiêu khi thiếu tầm nhìn.",
            "synergy_counters": [
                {
                    "synergy_id": s.synergy_id,
                    "label": s.label,
                    "participants": list(s.participants),
                    "countermeasures": list(s.countermeasures),
                }
                for s in synergies[:5]
            ],
            "actions": [asdict(a) for a in actions],
        }

        # Neutral, mechanism-grounded explanation_text (NO internal simulator scores)
        expl_parts: list[str] = []
        sup = chosen_items[0]
        boot = chosen_items[1]
        sup_name = knowledge.items[sup].name
        boot_name = knowledge.items[boot].name
        s3_name = knowledge.items[chosen_items[2]].name
        s4_name = knowledge.items[chosen_items[3]].name

        if summary.true_stealth_heroes:
            expl_parts.append(f"Chọn {sup_name} để phát hiện tàng hình thật sớm.")
        elif summary.cleansable_cc_heroes:
            expl_parts.append(f"Chọn {sup_name} + {boot_name} xử lý chuỗi khống chế giải được.")
        elif summary.suppression_heroes:
            expl_parts.append(f"Chọn {sup_name} để che nhịp dồn (lưu ý Áp chế không thể giải trừ, cần giữ Chiêu 1 cắt).")
        else:
            expl_parts.append(f"Chọn {sup_name} + {boot_name} cân bằng bảo kê và trụ giao tranh.")

        dmg_notes: list[str] = []
        if report.require_mr_by_slot4:
            mr_item = next((i for i in chosen_items[2:4] if i in {"giap-gaia", "huan-chuong-troy"}), None)
            if mr_item == "huan-chuong-troy":
                dmg_notes.append("ghép Huân chương Troy trước slot 4 để đỡ nhịp dồn phép mạnh")
            elif mr_item == "giap-gaia":
                dmg_notes.append("ghép Giáp Gaia ở mốc 3–4 để chống cấu rỉa phép và lấy tốc chạy đảo đường")
        if report.need_anti_heal and "ao-choang-than-ra" in chosen_items[2:4]:
            if shield_to_heal_heroes:
                dmg_notes.append(
                    f"lên Áo choàng thần Ra sớm để giảm 40% phần hồi máu (gồm cơ chế chuyển khiên thành máu của {', '.join(shield_to_heal_heroes[:2])})"
                )
            else:
                dmg_notes.append("lên Áo choàng thần Ra sớm để giảm 40% hồi phục cho nguồn hồi máu tiếp cận được")
        elif summary.shield_hero_ids and "ao-choang-than-ra" not in chosen_items:
            dmg_notes.append("không ép Áo choàng thần Ra vì địch thiên lá chắn nhiều hơn hồi máu")
        if "khien-huyen-thoai" in chosen_items:
            dmg_notes.append("ưu tiên Khiên huyền thoại lấy 360 giáp, giảm tốc đánh và 20% giảm hồi chiêu")
        elif "khien-that-truyen" in chosen_items:
            dmg_notes.append("dùng Khiên thất truyền tăng máu kết hợp giáp giảm tốc đánh")
        if dmg_notes:
            expl_parts.append(f"Mốc 3–4 ({s3_name} → {s4_name}): " + "; ".join(dmg_notes) + ".")
        else:
            expl_parts.append(f"Khung {s3_name} → {s4_name} tối ưu theo ngân sách giữa trận và sức chống chịu tuyến trước.")

        expl_parts.append(f"Ngọc {rune_ms_label}; phép chính {knowledge.spells[spell]['name']}.")
        if counterfactuals:
            close_ids = [cf.label for cf in counterfactuals if getattr(cf, "close_call", False)][:2]
            if close_ids:
                expl_parts.append(f"Kèo sít sao cần theo dõi theo thế trận: {', '.join(close_ids)}.")

        if summary.missing_enemy_slots > 0:
            expl_parts.append(f"Lưu ý dữ liệu thiếu {summary.missing_enemy_slots} tướng địch nên giữ cấu trúc phòng thủ cân bằng.")

        explanation_text = " ".join(expl_parts)

        # Honest uncertainty notes (clear distinction between LIVE_VN and unverified candidates)
        uncertainty_notes: list[str] = []
        if summary.missing_enemy_slots > 0:
            uncertainty_notes.append(
                f"Đầu vào hiện mới có {5 - summary.missing_enemy_slots}/5 tướng (thiếu {summary.missing_enemy_slots} tướng địch); cần rà lại slot 4–5 khi đủ đội hình."
            )
        uncertainty_notes.append(
            "Chỉ số gốc Thane thuần (3835/166/80), giáp k=600, giá và khiên KTQ (2040g; 250–530 + 4%HP) dựa trên ghi nhận Đấu Tập/Shop VN; nội tại 18% HP/6s (ICD 75s), OOC Troy và thứ tự xuyên giáp vẫn ở trạng thái giả thuyết chưa xác minh LIVE_VN."
        )
        if "hayate" in enemy_set:
            uncertainty_notes.append(
                "Sát thương chuẩn Hayate theo bản 30/10 phụ thuộc AD và gốc; tác động của giảm tốc đánh lên số phi tiêu chiêu cuối trên máy chủ VN chưa được xác minh LIVE_VN."
            )
        if synergy_report is not None:
            for u_note in getattr(synergy_report, "uncertainty_notes", ()):
                uncertainty_notes.append(u_note)

        pack_threats = [
            {
                "id": rule["id"],
                "enemies": rule["enemies"],
                "pattern": rule["pattern"],
                "response": rule["response"],
            }
            for rule in summary.base_threat.matched_team_threats
        ]

        return {
            "patch_id": knowledge.patch_id,
            "fast_draft": fast_text,
            "fast_draft_word_count": len(fast_text.split()),
            "full": full_text,
            "full_word_count": len(full_text.split()),
            "explanation_text": explanation_text,
            "uncertainty_notes": list(dict.fromkeys(uncertainty_notes)),
            "actions": [asdict(a) for a in actions],
            "structured_plan": structured_plan,
            "active_rules": [
                {
                    "id": inf.rule_id,
                    "priority": int(round(inf.severity * 100)),
                    "phase": "mid",
                    "condition": inf.mechanism_summary,
                }
                for inf in report.inferences
            ],
            "matched_team_threats": pack_threats,
        }
