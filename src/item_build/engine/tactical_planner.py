from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from typing import Any

from .knowledge import KnowledgeAdapter
from .mechanism_graph import MechanismNode, TeamMechanismSummary
from .symbolic import RA_ITEM, SymbolicReport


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
    kind: str = "macro"
    target_ids: tuple[str, ...] = ()
    trigger_state: str = ""
    conditions: tuple[str, ...] = ()
    required_skill: str | None = None
    available_after_slot: int | None = None
    owned_now: bool = False


# Required skills and preconditions are checked as mechanical predicates before
# either tactical rendering. The strings presented to the player are labels.
_ACTION_RULES = {
    "reveal": ("stealth_approaching", "ma-nhan", "skill-1", ("in_range", "item_ready")),
    "cleanse": ("cleansable_cc_active", "mo-troi", "skill-1", ("in_range", "item_ready")),
    "shield": ("burst_incoming", "than-khien", "skill-1", ("in_range", "item_ready")),
    "prevent_suppression": ("before_suppression_cast", None, "skill-1", ("in_range", "skill_ready")),
    "peel_active_suppression": ("suppression_active", None, None, ("position_to_block_followup",)),
    "reduce_heal": ("heal_pending", RA_ITEM, None, ("recipient_in_aura",)),
    "wait_shield": ("shield_active", None, "skill-1", ("skill_ready_after_window",)),
    "deny_flowers": ("flowers_spawned", None, "skill-1", ("in_range", "skill_ready")),
    "interrupt_hayate": ("hayate_ult_channel", None, "skill-1", ("in_range", "skill_ready")),
    "wait_cc_immunity": ("cc_immunity_active", None, "skill-1", ("skill_ready_after_window",)),
    "body_block": ("tulen_projectile_incoming", None, None, ("enough_hp", "in_projectile_path")),
    "wait_untargetable": ("untargetable_active", None, "skill-1", ("skill_ready_after_window",)),
    "wait_damage_immunity": ("damage_immunity_active", None, "skill-3", ("skill_ready_after_window",)),
}


def tactical_action_issue(
    a: TacticalAction,
    summary: TeamMechanismSummary,
    report: SymbolicReport,
    order: list[str],
    purchased: list[str] | tuple[str, ...],
) -> str | None:
    if not all((a.target, a.trigger, a.precondition, a.action, a.concise_clause, a.full_clause)):
        return "Thiếu đích, điều kiện hoặc chỉ dẫn chiến thuật."
    if a.kind == "macro":
        if any((a.required_item, a.required_skill, a.target_ids, a.trigger_state, a.conditions, a.available_after_slot, a.owned_now)):
            return "Hành động bản đồ chứa điều kiện cơ chế chưa khai báo."
        return None
    rule = _ACTION_RULES.get(a.kind)
    if rule is None:
        return "Tác vụ cơ chế chưa có bằng chứng cho phép."
    trigger, effect, skill, conditions = rule
    if a.trigger_state != trigger or a.required_skill != skill or a.conditions != conditions:
        return "Sai trạng thái kích hoạt, chiêu hoặc điều kiện tiên quyết."
    if effect:
        if a.required_item not in order or not a.required_item.endswith(effect):
            return "Build thiếu đúng trang bị cần để thực hiện hành động."
        slot = order.index(a.required_item) + 1
        if a.available_after_slot != slot or a.owned_now != (tuple(purchased[:slot]) == tuple(order[:slot])):
            return "Điều kiện sở hữu trang bị chưa khớp thứ tự mua."
    elif a.required_item is not None or a.available_after_slot is not None or a.owned_now:
        return "Hành động không dùng trang bị có ràng buộc sở hữu không hợp lệ."
    targets = set(a.target_ids)
    if not targets <= set(summary.enemy_ids):
        return "Đích của hành động nằm ngoài đội hình địch."
    valid_targets = {
        "reveal": summary.true_stealth_heroes,
        "cleanse": summary.cleansable_cc_heroes,
        "prevent_suppression": summary.suppression_heroes,
        "peel_active_suppression": summary.suppression_heroes,
        "reduce_heal": tuple(h.recipient_id for h in report.preventable_heals if h.prevented_hp > 0),
        "wait_shield": summary.shield_hero_ids,
        "deny_flowers": ("florentino",),
        "interrupt_hayate": ("hayate",),
        "wait_cc_immunity": tuple(h.hero_id for h in summary.heroes if "cc_immunity" in h.defense_states),
        "body_block": ("tulen",),
        "wait_untargetable": summary.untargetable_heroes,
        "wait_damage_immunity": tuple(h.hero_id for h in summary.heroes if "damage_immunity" in h.defense_states),
    }
    if a.kind == "shield" or (a.kind == "cleanse" and not targets and summary.cleansable_cc_pressure >= 0.65):
        return None
    if not targets or not targets <= set(valid_targets[a.kind]):
        return "Đích chưa có cơ chế phù hợp với hành động."
    return None


def _enrich_action(a: TacticalAction) -> TacticalAction:
    """Ensure every structured action populates Threat, Position, Timing, Fallback."""
    if a.threat and a.position and a.timing and a.fallback:
        return a
    pos_default = {
        "early": "Bụi cửa sông / đường giữa an toàn",
        "mid": "Giữa tuyến đầu và tầm bảo kê chủ lực",
        "late": "Cận tuyến chủ lực hoặc góc bọc sườn mục tiêu lớn",
    }.get(a.phase, "Tuyến giữa giao tranh")
    return replace(
        a,
        threat=a.threat or a.objective,
        position=a.position or pos_default,
        timing=a.timing or a.trigger,
        fallback=a.fallback or a.avoid_condition,
    )


def _decision_evidence(
    summary: TeamMechanismSummary, report: SymbolicReport, items: list[str]
) -> list[dict[str, Any]]:
    ranked: list[tuple[int, MechanismNode, str, str, str]] = []
    for hero in summary.heroes:
        for node in hero.nodes:
            if node.skill_id == "stat":
                continue
            if node.cc_type == "suppression":
                ranked.append((100, node, "Áp chế một mục tiêu", "Khóa mục tiêu khi chiêu đã bắt trúng", "Đẩy trước khi địch tung chiêu. Khi đã khóa, chặn sát thương bồi."))
            elif node.subtype == "zone_lock":
                ranked.append((98, node, "Khóa trong khu vực", "Mục tiêu bị giữ trong vùng đấu", "Đứng lệch đường lao, giữ vị trí để che sát thương bồi."))
            elif node.subtype == "forced_drag":
                ranked.append((98, node, "Khóa và kéo mục tiêu", "Mục tiêu bị kéo khi keo bắt trúng", "Tách góc khỏi đường kéo, che sát thương bồi."))
            elif node.damage_type == "true" and node.damage_basis != "unknown":
                hp_scale = node.damage_basis in {"target_max_hp", "target_current_hp", "target_missing_hp"}
                impact = {
                    "target_max_hp": "Chuẩn tăng theo HP tối đa của người trúng",
                    "target_current_hp": "Chuẩn tăng theo HP hiện tại của người trúng",
                    "target_missing_hp": "Chuẩn tăng theo HP đã mất của người trúng",
                    "attack_scaled": "Phần chuẩn theo công bỏ qua giáp",
                    "fixed": "Phần chuẩn gốc bỏ qua giáp",
                }.get(node.damage_basis, "Phần sát thương chuẩn bỏ qua giáp")
                response = "Tách góc và cắt điều kiện gây chuẩn." if hp_scale else "Giảm số nhịp trúng, giữ bể HP cho phần chuẩn."
                ranked.append((82 if hp_scale or hero.hero_id == "hayate" else 70, node, "Sát thương chuẩn", impact, response))
            elif report.require_mr_by_slot4 and hero.hero_id in summary.magic_carry_ids and node.damage_type == "magic":
                response = "Ưu tiên kháng phép ở mốc 3–4 và rời đường chiêu."
                ranked.append((83, node, "Sát thương phép", "Gây áp lực lên tuyến trước trong cửa sổ áp sát", response))
            elif node.concealment_defense == "untargetable":
                ranked.append((85, node, "Không thể chọn mục tiêu", "Cửa sổ bảo hộ khiến khống chế nhắm đích dễ hụt", "Giữ đẩy tới lúc mục tiêu hiện lại."))
            elif node.subtype == "cc_immunity":
                ranked.append((77, node, "Miễn khống chế", "Khống chế thường không chặn được trong cửa sổ hiệu lực", "Chờ trạng thái hết mới dùng đẩy."))
            elif node.subtype in {"team_shield", "ally_shield"}:
                ranked.append((66, node, "Lá chắn cho đồng đội", "Hấp thụ sát thương", "Chờ lá chắn hết rồi dồn sát thương."))
    for h in report.preventable_heals[:3]:
        response = (
            "Khi đã mua Ra, cho Hỏa diệm chạm người nhận trước nhịp hồi."
            if RA_ITEM in items
            else "Tách đối thủ khỏi điều kiện hồi và ưu tiên chống chịu ở mốc mua hiện tại."
        )
        ranked.append((88 + min(7, int(h.prevented_hp / 60)), h.node, "Hồi HP", "Máu đã mất được hồi nếu thỏa điều kiện", response))

    ranked.sort(key=lambda r: (-r[0], r[1].evidence_layer != "LIVE_VN", r[1].trigger in {"unknown", "none"} or r[1].trigger.startswith("Kích hoạt "), -r[1].confidence, r[1].hero_id, r[1].skill_id))
    seen: set[tuple[str, str]] = set()
    decisions: list[dict[str, Any]] = []
    by_mechanism: dict[str, int] = {}
    for _, node, mechanism, impact, response in ranked:
        key = (node.hero_id, mechanism)
        if key in seen or by_mechanism.get(mechanism, 0) == 2:
            continue
        seen.add(key)
        by_mechanism[mechanism] = by_mechanism.get(mechanism, 0) + 1
        trigger = node.trigger
        if trigger in {"unknown", "none"} or trigger.startswith("Kích hoạt "):
            trigger = next(
                (
                    n.trigger for h in summary.heroes if h.hero_id == node.hero_id
                    for n in h.nodes if n.skill_id == node.skill_id
                    and n.effect_kind == node.effect_kind and n.subtype == node.subtype
                    and n.trigger not in {"unknown", "none"} and not n.trigger.startswith("Kích hoạt ")
                    and n.evidence_layer == node.evidence_layer
                ),
                "Điều kiện chi tiết chưa xác minh",
            )
        decisions.append({
            "hero_id": node.hero_id, "skill_id": node.skill_id,
            "mechanism": mechanism, "trigger": trigger,
            "impact": impact, "response": response,
            "evidence_layer": node.evidence_layer, "source": node.source,
        })
        if len(decisions) == 5:
            break
    return decisions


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
        bought_items: list[str] | tuple[str, ...] = (),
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
                    kind="reveal",
                    target_ids=summary.true_stealth_heroes,
                    trigger_state="stealth_approaching",
                    conditions=("in_range", "item_ready"),
                    required_skill="skill-1",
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
                    kind="cleanse",
                    target_ids=tuple(sorted(summary.cleansable_cc_heroes)[:3]),
                    trigger_state="cleansable_cc_active",
                    conditions=("in_range", "item_ready"),
                    required_skill="skill-1",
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
                    kind="shield",
                    trigger_state="burst_incoming",
                    conditions=("in_range", "item_ready"),
                    required_skill="skill-1",
                )
            )

        # 3. Suppression warning (ONLY if suppression_heroes present)
        if summary.suppression_heroes:
            s_names = ", ".join(by_id[h].name for h in sorted(summary.suppression_heroes))
            actions.append(
                TacticalAction(
                    phase="mid",
                    objective="Chặn đối thủ tiếp cận trước khi tung áp chế",
                    action=f"Dùng Chiêu 1 đẩy {s_names} ra xa chủ lực trước khi họ tung áp chế.",
                    target=s_names,
                    trigger=f"Khi {s_names} tiến vào tầm dùng Áp chế lên chủ lực",
                    precondition="Thane còn Chiêu 1, đối thủ trong tầm và chưa tung áp chế",
                    required_item=None,
                    skill_to_reserve="Chiêu 1 Xung phong",
                    avoid_condition="Không để chủ lực tự tin bước lên vì tưởng kháng hiệu ứng giải được Áp chế",
                    priority=95,
                    concise_clause=f"đẩy {s_names} trước khi họ tung áp chế.",
                    full_clause=f"Giữ Chiêu 1 để đẩy {s_names} ra xa chủ lực trước khi áp chế bắt đầu.",
                    kind="prevent_suppression",
                    target_ids=summary.suppression_heroes,
                    trigger_state="before_suppression_cast",
                    conditions=("in_range", "skill_ready"),
                    required_skill="skill-1",
                )
            )
            actions.append(
                TacticalAction(
                    phase="mid",
                    objective="Bảo kê khi đồng đội đã bị khóa",
                    action=f"Chặn đồng đội của {s_names} áp sát bồi sát thương.",
                    target=s_names,
                    trigger=f"Áp chế của {s_names} đã khóa đồng đội",
                    precondition="Có vị trí an toàn để chắn đường lao vào",
                    required_item=None,
                    skill_to_reserve="",
                    avoid_condition="Tránh bỏ trống lối bồi sát thương của địch",
                    priority=92,
                    concise_clause="đã bị khóa thì chặn sát thương bồi.",
                    full_clause=f"Khi áp chế của {s_names} đã khóa, chặn địch bồi sát thương.",
                    kind="peel_active_suppression",
                    target_ids=summary.suppression_heroes,
                    trigger_state="suppression_active",
                    conditions=("position_to_block_followup",),
                )
            )

        # 4. Healing reduction applies to the recipient in range of the aura.
        ra_targets = tuple(dict.fromkeys(h.recipient_id for h in report.preventable_heals))[:2]
        if RA_ITEM in item_set and ra_targets:
            h_names = ", ".join(by_id[h].name for h in ra_targets)
            actions.append(
                TacticalAction(
                    phase="mid",
                    objective="Áp dụng giảm hồi máu 40% lên nguồn hồi phục thực tế",
                    action=f"Để Hỏa diệm của Ra chạm {h_names} trước nhịp họ nhận hồi máu.",
                    target=h_names,
                    trigger=f"Khi {h_names} sắp nhận hồi máu",
                    precondition="Sở hữu Áo choàng thần Ra và đứng trong tầm đốt cận chiến",
                    required_item=RA_ITEM,
                    skill_to_reserve="",
                    avoid_condition="Không bỏ đội hình chạy quá sâu chỉ để đuổi mục tiêu hồi máu tuyến sau",
                    priority=94,
                    concise_clause=f"để Hỏa diệm chạm {h_names} trước nhịp hồi.",
                    full_clause=f"Giữ Hỏa diệm chạm {h_names} trước nhịp nhận hồi phục và giữ cự ly bảo kê.",
                    kind="reduce_heal",
                    target_ids=ra_targets,
                    trigger_state="heal_pending",
                    conditions=("recipient_in_aura",),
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
                    kind="wait_shield",
                    target_ids=tuple(sorted(summary.shield_hero_ids)[:2]),
                    trigger_state="shield_active",
                    conditions=("skill_ready_after_window",),
                    required_skill="skill-1",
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
                    kind="deny_flowers",
                    target_ids=("florentino",),
                    trigger_state="flowers_spawned",
                    conditions=("in_range", "skill_ready"),
                    required_skill="skill-1",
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
                    kind="interrupt_hayate",
                    target_ids=("hayate",),
                    trigger_state="hayate_ult_channel",
                    conditions=("in_range", "skill_ready"),
                    required_skill="skill-1",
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
                    kind="wait_cc_immunity",
                    target_ids=("nakroth",),
                    trigger_state="cc_immunity_active",
                    conditions=("skill_ready_after_window",),
                    required_skill="skill-1",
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
                    kind="body_block",
                    target_ids=("tulen",),
                    trigger_state="tulen_projectile_incoming",
                    conditions=("enough_hp", "in_projectile_path"),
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
                    kind="wait_untargetable",
                    target_ids=tuple(sorted(summary.untargetable_heroes)[:2]),
                    trigger_state="untargetable_active",
                    conditions=("skill_ready_after_window",),
                    required_skill="skill-1",
                )
            )
        dmg_imm_heroes = [
            h for h in summary.heroes
            if "damage_immunity" in h.defense_states and h.hero_id not in set(summary.untargetable_heroes)
        ][:2]
        if dmg_imm_heroes:
            di_names = ", ".join(h.name for h in dmg_imm_heroes)
            actions.append(
                TacticalAction(
                    phase="mid",
                    objective="Câu hết cửa sổ miễn sát thương trước khi dồn hạ",
                    action=f"Chỉ tung Chiêu 3 Excalibur sau khi {di_names} hết cửa sổ miễn sát thương.",
                    target=di_names,
                    trigger=f"Khi {di_names} bật miễn sát thương",
                    precondition="Địch vừa hết miễn sát thương và Thane còn Chiêu 3",
                    required_item=None,
                    skill_to_reserve="Chiêu 1 đẩy tách + Chiêu 3 kết liễu trễ",
                    avoid_condition=f"Không dồn Excalibur vào khoảnh khắc {di_names} còn miễn sát thương",
                    priority=74,
                    concise_clause=f"chờ {di_names} hết miễn sát thương mới tung Excalibur.",
                    full_clause=f"Canh thời điểm {di_names} hết trạng thái miễn sát thương rồi mới đẩy khống chế nối Excalibur để tránh hụt sát thương.",
                    kind="wait_damage_immunity",
                    target_ids=tuple(h.hero_id for h in dmg_imm_heroes),
                    trigger_state="damage_immunity_active",
                    conditions=("skill_ready_after_window",),
                    required_skill="skill-3",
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

        # Render item-dependent instructions only with the matching purchase
        # condition. The phase name alone says nothing about inventory.
        eligible: list[TacticalAction] = []
        for action in actions:
            item = action.required_item
            if item in item_set:
                slot = chosen_items.index(item) + 1
                owned = tuple(bought_items[:slot]) == tuple(chosen_items[:slot])
                action = replace(action, available_after_slot=slot, owned_now=owned)
            if tactical_action_issue(action, summary, report, chosen_items, bought_items):
                continue
            if item and not action.owned_now:
                item_name = "Ra" if item == RA_ITEM else knowledge.items[item].name.removeprefix("Đại địa ").capitalize()
                condition = f"Khi có {item_name}, "
                action = replace(
                    action,
                    action=condition + action.action[0].lower() + action.action[1:],
                    concise_clause=f"có {item_name}, {action.concise_clause}",
                    full_clause=f"Sau khi hoàn thành món {action.available_after_slot} ({item_name}), " + action.full_clause[0].lower() + action.full_clause[1:],
                )
            eligible.append(_enrich_action(action))
        actions = eligible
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
        prio_cc = max(
            (it for it in interactions if it.hero_id not in summary.suppression_heroes),
            key=lambda it: it.s1_interrupt_value, default=None,
        )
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

        support_action = next((a for a in actions if a.required_item == sup), None)
        ra_action = next((a for a in actions if a.kind == "reduce_heal"), None)
        spell_posture = (
            "Giữ Tốc biến + Chiêu 1 để tách góc lao vào hoặc mở khi đồng đội theo kịp."
            if spell == "toc-bien"
            else "Phép Suy nhược: giữ cho khoảnh khắc sát thủ/đấu sĩ địch lao vào tầm sát thương lên chủ lực."
        )
        macro_phases = {
            "early": f"Mid đầu trận đẩy phụ lính khi chủ lực an toàn rồi kiểm soát sông/bụi bằng bảng ngọc {rune_ms_label}.",
            "mid": "Ưu tiên hoàn thành món phòng thủ trước giao tranh Rồng/Caesar. " + (ra_action.full_clause if ra_action else "Giữ cự ly bảo kê chủ lực."),
            "late": f"{late_parts[0] if late_parts else ''} {spell_posture}".strip(),
        }
        decision_evidence = _decision_evidence(summary, report, chosen_items)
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
            "support_active_timing": support_action.action if support_action else "",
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
            "decision_evidence": decision_evidence,
        }

        # Neutral, mechanism-grounded explanation_text (NO internal simulator scores)
        expl_parts: list[str] = []
        sup = chosen_items[0]
        boot = chosen_items[1]
        sup_name = knowledge.items[sup].name
        boot_name = knowledge.items[boot].name
        s3_name = knowledge.items[chosen_items[2]].name
        s4_name = knowledge.items[chosen_items[3]].name

        if support_action and support_action.kind == "reveal":
            expl_parts.append(f"Chọn {sup_name} để phát hiện tàng hình thật sớm.")
        elif support_action and support_action.kind == "cleanse":
            expl_parts.append(f"Chọn {sup_name} + {boot_name} xử lý chuỗi khống chế giải được.")
        elif summary.suppression_heroes:
            expl_parts.append("Giữ chủ lực ngoài tầm áp chế. Dùng Chiêu 1 đẩy trước khi đối thủ tung chiêu.")
        else:
            expl_parts.append(f"Chọn {sup_name} + {boot_name} cân bằng bảo kê và trụ giao tranh.")

        dmg_notes: list[str] = []
        if report.require_mr_by_slot4:
            mr_item = next((i for i in chosen_items[2:4] if i in {"giap-gaia", "huan-chuong-troy"}), None)
            if mr_item == "huan-chuong-troy":
                dmg_notes.append("ghép Huân chương Troy trước slot 4 để đỡ nhịp dồn phép mạnh")
            elif mr_item == "giap-gaia":
                dmg_notes.append("ghép Giáp Gaia ở mốc 3–4 để chống cấu rỉa phép và lấy tốc chạy đảo đường")
        if ra_action:
            dmg_notes.append(f"món {ra_action.available_after_slot} Áo choàng thần Ra giảm hồi khi Hỏa diệm chạm {ra_action.target} đúng nhịp")
        elif report.preventable_heals:
            healers = ", ".join(dict.fromkeys(by_id[h.node.hero_id].name for h in report.preventable_heals[:2]))
            dmg_notes.append(f"có hồi phục từ {healers}, bộ đồ ưu tiên chống chịu theo mốc vàng sau khi xét lượng hồi có thể chặn")
        elif summary.shield_hero_ids:
            dmg_notes.append("giảm hồi không tác động lên lá chắn")
        if "khien-huyen-thoai" in chosen_items:
            dmg_notes.append("ưu tiên Khiên huyền thoại lấy 360 giáp, giảm tốc đánh và 20% giảm hồi chiêu")
        elif "khien-that-truyen" in chosen_items:
            dmg_notes.append("dùng Khiên thất truyền tăng máu kết hợp giáp giảm tốc đánh")
        if dmg_notes:
            expl_parts.append(f"Mốc 3–4 ({s3_name} → {s4_name}): " + "; ".join(dmg_notes) + ".")
        else:
            expl_parts.append(f"Khung {s3_name} → {s4_name} tối ưu theo ngân sách giữa trận và sức chống chịu tuyến trước.")

        for row in decision_evidence[:2]:
            name = by_id[row["hero_id"]].name
            skill = "Nội tại" if row["skill_id"] == "passive" else row["skill_id"].replace("skill-", "Chiêu ")
            label = "LIVE_VN" if row["evidence_layer"] == "LIVE_VN" else "chưa xác minh VN hiện hành"
            expl_parts.append(f"{name} {skill} ({label}) · {row['mechanism']} · {row['trigger'].rstrip('.')} · {row['impact']}. {row['response']}")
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
        if report.need_anti_heal:
            uncertainty_notes.append(
                "Lượng hồi chặn được là giả định cho 6 giây giao tranh. Nếu không chạm người nhận đúng nhịp, giảm lợi ích của Ra."
            )
        if "hayate" in enemy_set and item_set & {"khien-that-truyen", "khien-huyen-thoai"}:
            uncertainty_notes.append("Chưa xác minh giảm tốc đánh có đổi số phi tiêu chiêu cuối Hayate ở VN. Chỉ tính khiên cho phần tốc đánh và sát thương vật lý.")
        for row in decision_evidence:
            if row["evidence_layer"] != "LIVE_VN" and row["mechanism"] == "Áp chế một mục tiêu":
                uncertainty_notes.append(f"Chưa có bằng chứng VN cho phép Chiêu 1 Thane phá áp chế đang khóa của {by_id[row['hero_id']].name}. Giữ chiêu để chặn trước khi tung.")
        if report.require_mr_by_slot4 and "huan-chuong-troy" in chosen_items[2:4] and summary.magic_poke_pressure >= 0.50:
            uncertainty_notes.append("Điều kiện hồi lá chắn Troy khi bị cấu rỉa liên tục chưa xác minh VN. Giá trị khiên giảm nếu chưa kịp hồi ở giao tranh kế.")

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
