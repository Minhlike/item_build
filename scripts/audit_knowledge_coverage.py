"""Quantitative audit of all 130 heroes and MechanismKnowledgeGraph representation fidelity.

Read-only diagnostic script (no mutations to engine code, knowledge packs, or historical manifests).
Produces:
  - reports/knowledge-audit-130-heroes.json
"""

from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

from item_build.engine.knowledge import KnowledgeAdapter
from item_build.engine.mechanism_graph import MechanismKnowledgeGraph
from item_build.engine.threat import encode_hero_threat

ROOT = Path(__file__).resolve().parents[1]
UPSTREAM_HEROES_PATH = ROOT / ".local" / "upstream" / "data" / "heroes.json"
MG_V2_PATH = ROOT / "src" / "item_build" / "engine" / "data" / "hero_mechanisms_v2.json"
OUT_JSON_PATH = ROOT / "reports" / "knowledge-audit-130-heroes.json"

RX_HEAL = re.compile(r"hồi máu|hồi phục|hút máu|trị liệu|tự hồi|\bheal\b|lifesteal", re.I)
RX_SHIELD = re.compile(r"lá chắn|giáp ảo|\bkhiên\b|\bshield\b", re.I)
RX_FORM = re.compile(
    r"dạng người|dạng hồ ly|hình thái|chuyển dạng|biến hình|biến thân|loan đao|song đao|"
    r"phi hành|bộ hành|hai dạng|cường hóa chiêu|trạng thái cường hóa|cận chiến.*đánh xa|"
    r"light\.|dark\.|skill-4\.|melee\.|ranged\.",
    re.I,
)
RX_CLEANSE_IMMUNE = re.compile(r"miễn khống|không thể bị ngăn cản|cc_immunity|giải khống", re.I)
RX_UNTARGET = re.compile(r"không thể.*chọn|không bị chọn|untargetable", re.I)
RX_TRUE_PCT_HP = re.compile(r"máu tối đa|máu đã mất|máu hiện tại|target_max_hp|target_missing_hp", re.I)
RX_TRUE_WORD = re.compile(r"sát thương chuẩn", re.I)


def _count_engine_node_references() -> int:
    engine_dir = ROOT / "src" / "item_build" / "engine"
    refs = 0
    for py_file in engine_dir.glob("*.py"):
        text = py_file.read_text(encoding="utf-8")
        # Exclude the definition/cache construction inside MechanismKnowledgeGraph
        for idx, line in enumerate(text.splitlines(), 1):
            if py_file.name == "mechanism_graph.py" and idx <= 460:
                continue
            if re.search(r"\b\w+\.nodes\b", line):
                refs += 1
    return refs


def _check_multi_effect_loss(val: dict[str, Any]) -> list[str]:
    """Detect secondary mechanisms embedded in trigger/detail prose that single-node extraction drops."""
    eff = str(val.get("effect", ""))
    detail = f"{val.get('trigger', '')} {val.get('detail', '')}".strip()
    dropped: list[str] = []
    if eff not in {"heal", "lifesteal"} and RX_HEAL.search(detail):
        dropped.append("embedded_heal")
    if eff != "shield" and RX_SHIELD.search(detail):
        dropped.append("embedded_shield")
    if eff != "cc_immunity" and RX_CLEANSE_IMMUNE.search(detail):
        dropped.append("embedded_cc_immunity")
    if eff != "untargetable" and RX_UNTARGET.search(detail):
        dropped.append("embedded_untargetable")
    if val.get("damage_type") not in {"true"} and RX_TRUE_WORD.search(detail):
        dropped.append("embedded_true_damage")
    return dropped


def run_audit() -> dict[str, Any]:
    knowledge = KnowledgeAdapter(ROOT)
    mgraph = MechanismKnowledgeGraph(knowledge)
    mg_v2_data = json.loads(MG_V2_PATH.read_text(encoding="utf-8")).get("heroes", {})

    upstream_by_slug: dict[str, dict[str, Any]] = {}
    if UPSTREAM_HEROES_PATH.exists():
        for h in json.loads(UPSTREAM_HEROES_PATH.read_text(encoding="utf-8")):
            upstream_by_slug[h["slug"]] = h

    hero_ids = sorted(knowledge.repo.groups["heroes"].keys())
    engine_node_refs = _count_engine_node_references()

    # Global counters
    l1_live_facts_total = 0
    l1_live_ingested_by_mg = 0
    l2_live_facts_total = 0
    l3_skill_claims_total = 0
    l3_claim_status_counts: Counter[str] = Counter()
    l3_effect_counts: Counter[str] = Counter()
    multi_effect_claims_with_drops = 0

    slot_summary: dict[str, dict[str, int]] = {
        s: {
            "heroes_with_slot_key": 0,
            "heroes_live_vn": 0,
            "heroes_unverified_only": 0,
            "heroes_has_formula": 0,
            "heroes_has_timing": 0,
            "heroes_has_damage_type": 0,
            "heroes_opaque_special_only": 0,
        }
        for s in ("passive", "skill-1", "skill-2", "skill-3")
    }

    dual_sustain_heroes: list[dict[str, Any]] = []
    multi_form_heroes: list[dict[str, Any]] = []
    cross_layer_contradictions: list[dict[str, Any]] = []
    zero_live_vn_heroes: list[str] = []
    full_live_vn_4slots_heroes: list[str] = []
    missing_upstream_heroes: list[str] = []

    heroes_with_all_4_collected_text = 0
    heroes_with_all_4_non_special_structured = 0
    heroes_with_all_4_formulas = 0
    heroes_with_all_4_timings = 0
    heroes_with_base_stats_known = 0
    total_upstream_skills = 0

    hero_records: list[dict[str, Any]] = []

    for hid in hero_ids:
        l1 = knowledge.get_hero_l1(hid)
        l2 = knowledge.get_hero_l2(hid) or {}
        l3 = knowledge.get_hero_canonical(hid) or {}
        prior = mg_v2_data.get(hid, {})
        prof = mgraph.get_hero_profile(hid)
        base_prof = encode_hero_threat(hid, l1)

        l1_live = l1.get("live", {}) if isinstance(l1.get("live"), dict) else {}
        l2_live = l2.get("live", {}) if isinstance(l2.get("live"), dict) else {}
        l1_live_facts_total += len(l1_live)
        l2_live_facts_total += len(l2_live)

        l1_mg_live = [n for n in prof.nodes if n.source.startswith("L1:") and n.evidence_layer == "LIVE_VN"]
        l1_live_ingested_by_mg += len(l1_mg_live)

        facts = l3.get("facts", {})
        skill_facts = {
            prop: claims
            for prop, claims in facts.items()
            if prop != "identity.roster" and not prop.startswith("tactics.") and isinstance(claims, list)
        }

        uh = upstream_by_slug.get(hid)
        upstream_skills = uh.get("skills", []) if uh else []
        if uh is None:
            missing_upstream_heroes.append(hid)
        total_upstream_skills += len(upstream_skills)

        slot_data: dict[str, Any] = {}
        hero_live_claims = 0
        hero_unverified_claims = 0
        hero_superseded_claims = 0
        hero_conflict_claims = 0
        hero_live_slots = 0
        hero_non_special_slots = 0
        hero_formula_slots = 0
        hero_timing_slots = 0

        repo_text_parts: list[str] = []
        extra_keys: list[str] = []
        slot_claims_map: dict[str, list[tuple[str, dict[str, Any]]]] = {
            s: [] for s in ("passive", "skill-1", "skill-2", "skill-3")
        }

        for prop, claims in skill_facts.items():
            parts = prop.split(".")
            base_slot = parts[1] if parts[0] in {"light", "dark"} and len(parts) > 1 else parts[0]
            if base_slot not in slot_claims_map:
                extra_keys.append(prop)
            for cl in claims:
                l3_skill_claims_total += 1
                st = str(cl.get("status", "UNKNOWN"))
                ev_layer = str(cl.get("evidence_layer", "unknown"))
                l3_claim_status_counts[st] += 1
                if st == "LIVE_VN":
                    hero_live_claims += 1
                elif st == "SUPERSEDED":
                    hero_superseded_claims += 1
                elif st == "CONFLICT" or ev_layer == "conflict":
                    hero_conflict_claims += 1
                else:
                    hero_unverified_claims += 1

                val = cl.get("value")
                if isinstance(val, dict):
                    eff = str(val.get("effect", "missing"))
                    l3_effect_counts[eff] += 1
                    if _check_multi_effect_loss(val):
                        multi_effect_claims_with_drops += 1
                    repo_text_parts.append(f"{val.get('trigger', '')} {val.get('detail', '')}")
                else:
                    repo_text_parts.append(str(val))

                if base_slot in slot_claims_map:
                    slot_claims_map[base_slot].append((prop, cl))

        for s in ("passive", "skill-1", "skill-2", "skill-3"):
            s_claims = slot_claims_map[s]
            has_slot = len(s_claims) > 0
            s_live = sum(1 for _, c in s_claims if c.get("status") == "LIVE_VN")
            s_sup = sum(1 for _, c in s_claims if c.get("status") == "SUPERSEDED")
            s_conf = sum(
                1
                for _, c in s_claims
                if c.get("status") == "CONFLICT" or c.get("evidence_layer") == "conflict"
            )
            s_unv = len(s_claims) - s_live - s_sup - s_conf
            vals = [c.get("value") for _, c in s_claims if isinstance(c.get("value"), dict)]
            has_formula = any(isinstance(v.get("formula"), dict) for v in vals)
            has_timing = any(isinstance(v.get("timing"), dict) and bool(v["timing"]) for v in vals)
            has_dtype = any(v.get("damage_type") in {"physical", "magic", "true"} for v in vals)
            opaque_only = bool(vals) and all(v.get("effect") == "special" for v in vals)
            non_special = bool(vals) and not opaque_only

            if has_slot:
                slot_summary[s]["heroes_with_slot_key"] += 1
            if s_live > 0:
                slot_summary[s]["heroes_live_vn"] += 1
                hero_live_slots += 1
            elif has_slot:
                slot_summary[s]["heroes_unverified_only"] += 1
            if has_formula:
                slot_summary[s]["heroes_has_formula"] += 1
                hero_formula_slots += 1
            if has_timing:
                slot_summary[s]["heroes_has_timing"] += 1
                hero_timing_slots += 1
            if has_dtype:
                slot_summary[s]["heroes_has_damage_type"] += 1
            if opaque_only:
                slot_summary[s]["heroes_opaque_special_only"] += 1
            if non_special:
                hero_non_special_slots += 1

            if s_live > 0:
                slot_6cat = "verified_unused_by_v2_nodes"
            elif s_sup > 0:
                slot_6cat = "outdated_superseded"
            elif s_conf > 0:
                slot_6cat = "conflicting"
            elif has_slot:
                slot_6cat = "collected_unverified"
            else:
                slot_6cat = "not_collected"

            slot_data[s] = {
                "status_6cat": slot_6cat,
                "claims_total": len(s_claims),
                "live_vn_claims": s_live,
                "unverified_claims": s_unv,
                "superseded_claims": s_sup,
                "conflict_claims": s_conf,
                "has_formula": has_formula,
                "has_timing": has_timing,
                "has_damage_type": has_dtype,
                "opaque_special_only": opaque_only,
            }

        if hero_live_slots == 4:
            full_live_vn_4slots_heroes.append(hid)
        if hero_live_claims == 0:
            zero_live_vn_heroes.append(hid)
        if len(upstream_skills) >= 4 and len(slot_claims_map) == 4 and all(slot_data[s]["claims_total"] > 0 for s in slot_data):
            heroes_with_all_4_collected_text += 1
        if hero_non_special_slots == 4:
            heroes_with_all_4_non_special_structured += 1
        if hero_formula_slots == 4:
            heroes_with_all_4_formulas += 1
        if hero_timing_slots == 4:
            heroes_with_all_4_timings += 1
        if any(p.startswith(("stat.", "base.")) for p in facts):
            heroes_with_base_stats_known += 1

        up_text = " ".join(f"{sk.get('name', '')} {sk.get('description', '')}" for sk in upstream_skills)
        combined_text = up_text + " " + " ".join(repo_text_parts)

        has_heal = bool(RX_HEAL.search(combined_text)) or any(
            isinstance(c.get("value"), dict) and c["value"].get("effect") in {"heal", "lifesteal"}
            for cls in skill_facts.values()
            for c in cls
        )
        has_shield = bool(RX_SHIELD.search(combined_text)) or any(
            isinstance(c.get("value"), dict) and c["value"].get("effect") == "shield"
            for cls in skill_facts.values()
            for c in cls
        )
        # Note: exclude false positive "giáp ảo" vs "lá chắn" if hero mentions item shield rather than self/ally shield?
        # Here combined_text only uses hero's own skills (repo facts & upstream skill descriptions).
        dual_sustain = has_heal and has_shield
        suppressed_heal = dual_sustain and prof.sustain_type in {
            "self_shield",
            "ally_shield",
            "team_shield",
            "mana_shield",
        }
        if dual_sustain:
            dual_sustain_heroes.append(
                {
                    "hero_id": hid,
                    "name": prof.name,
                    "prior_sustain_type": prof.sustain_type,
                    "prior_sustain_tier": prof.sustain_tier,
                    "base_threat_healing": round(base_prof.scores["healing"], 4),
                    "base_threat_shielding": round(base_prof.scores["shielding"], 4),
                    "healing_clamped_to_0_12_by_mg557": suppressed_heal,
                }
            )

        is_multi_form = bool(RX_FORM.search(combined_text)) or bool(
            any(p.startswith(("light.", "dark.", "skill-4.", "melee.", "ranged.", "crescent.", "dual.")) for p in skill_facts)
        )
        if is_multi_form:
            has_split_forms = bool(
                any(p.startswith(("light.", "dark.", "skill-4.", "melee.", "ranged.", "crescent.", "dual.")) for p in skill_facts)
            )
            multi_form_heroes.append(
                {
                    "hero_id": hid,
                    "name": prof.name,
                    "has_explicit_form_prefix_in_repo": has_split_forms,
                    "extra_skill_keys": sorted({p.split(".")[0] for p in extra_keys}),
                }
            )

        hero_contradictions: list[str] = []
        if suppressed_heal:
            hero_contradictions.append(
                f"sustain_collapse: sở hữu cả hồi máu và lá chắn nhưng prior={prof.sustain_type} khiến line 557 ép healing<=0.12"
            )
        if dual_sustain and prof.sustain_type in {"self_heal", "ally_heal", "team_heal", "minor_heal"}:
            hero_contradictions.append(
                f"sustain_collapse: sở hữu cả hồi máu và lá chắn nhưng prior={prof.sustain_type} bỏ qua shield trong summarize_team"
            )
        if dual_sustain and prof.sustain_type == "none":
            hero_contradictions.append("sustain_collapse: kỹ năng có hồi máu & lá chắn nhưng prior sustain_type='none'")
        if "true" in prof.damage_types and prof.damage_basis == "fixed" and RX_TRUE_PCT_HP.search(combined_text):
            hero_contradictions.append(
                "damage_basis_mismatch: prior damage_basis='fixed' nhưng mô tả/fact có % máu tối đa/hiện tại/đã mất"
            )
        if prof.concealment_defense == "none" and RX_UNTARGET.search(combined_text):
            hero_contradictions.append(
                "concealment_omission: kỹ năng có trạng thái không thể chọn nhưng prior concealment_defense='none'"
            )
        if hero_contradictions:
            cross_layer_contradictions.append(
                {"hero_id": hid, "name": prof.name, "contradictions": hero_contradictions}
            )

        gaps: list[str] = []
        if not any(p.startswith(("stat.", "base.")) for p in facts):
            gaps.append("missing_base_stats")
        if hero_live_slots < 4:
            gaps.append(f"unverified_skill_slots({4 - hero_live_slots}/4)")
        if hero_formula_slots < 4:
            gaps.append(f"missing_formulas({4 - hero_formula_slots}/4)")
        if hero_timing_slots < 4:
            gaps.append(f"missing_timings({4 - hero_timing_slots}/4)")
        if hid in missing_upstream_heroes:
            gaps.append("missing_in_upstream_snapshot")
        if is_multi_form and not any(
            p.startswith(("light.", "dark.", "skill-4.", "melee.", "ranged.", "crescent.", "dual.")) for p in skill_facts
        ):
            gaps.append("multi_form_or_empowered_not_split")
        if suppressed_heal:
            gaps.append("dual_sustain_healing_suppressed")

        hero_records.append(
            {
                "hero_id": hid,
                "name": prof.name,
                "l1_live_facts": len(l1_live),
                "l1_live_ingested_by_mgraph": len(l1_mg_live),
                "l2_live_facts": len(l2_live),
                "l3_skill_claims_total": sum(len(v) for v in skill_facts.values()),
                "live_vn_claims": hero_live_claims,
                "unverified_claims": hero_unverified_claims,
                "superseded_claims": hero_superseded_claims,
                "conflict_claims": hero_conflict_claims,
                "live_vn_base_slots": hero_live_slots,
                "vn_slot_verification_rate": round(hero_live_slots / 4.0, 4),
                "upstream_skills_count": len(upstream_skills),
                "prior_evidence_layer": prior.get("supplement_evidence_layer", prior.get("evidence_layer", "missing")),
                "dual_sustain_heal_and_shield": dual_sustain,
                "multi_form_or_empowered": is_multi_form,
                "slots": slot_data,
                "cross_layer_contradictions": hero_contradictions,
                "gaps": gaps,
            }
        )

    summary = {
        "audit_date": "2026-11-30",
        "patch_id": knowledge.patch_id,
        "total_heroes": len(hero_ids),
        "architectural_defects": {
            "defect_1_l1_live_schema_mismatch": {
                "location": "src/item_build/engine/mechanism_graph.py:333-335",
                "root_cause": "L1 JSON lưu dict cơ chế trực tiếp trong 'live', trong khi L2 bọc dưới key 'value'; _ingest_pack(l1) gọi fact.get('value') nên bỏ sót toàn bộ fact LIVE_VN của L1.",
                "l1_live_facts_total": l1_live_facts_total,
                "l1_live_ingested_by_mgraph": l1_live_ingested_by_mg,
                "l1_live_ingestion_rate": round(l1_live_ingested_by_mg / max(l1_live_facts_total, 1), 4),
            },
            "defect_2_nodes_unused_by_engine": {
                "location": "src/item_build/engine/mechanism_graph.py:431-457",
                "root_cause": "HeroMechanismProfile lưu nodes nhưng tổng hợp 100% các trường quyết định (damage_types, damage_basis, combat_style, cc_types, cleanse_tenacity, concealment_defense, sustain_type, sustain_tier, v.v.) từ bảng prior tĩnh hero_mechanisms_v2.json.",
                "engine_external_dot_nodes_references": engine_node_refs,
            },
            "defect_3_single_valued_sustain_collapse": {
                "location": "src/item_build/engine/mechanism_graph.py:441-442, 544-563",
                "root_cause": "sustain_type và sustain_tier đơn trị; khi prior ghi self_shield/ally_shield/team_shield, dòng 557 ép sc['healing'] = min(sc['healing'], 0.12), xóa bỏ hồi máu thật của tướng song hành hồi máu + lá chắn.",
                "dual_sustain_heroes_count": len(dual_sustain_heroes),
                "dual_sustain_with_healing_clamped": sum(
                    1 for h in dual_sustain_heroes if h["healing_clamped_to_0_12_by_mg557"]
                ),
            },
            "defect_4_lossy_single_node_and_single_value_fields": {
                "location": "src/item_build/engine/mechanism_graph.py:214-318, 435-448 & src/item_build/engine/threat.py:164-200",
                "root_cause": "_extract_claim_nodes dùng if/elif để trích tối đa 1 MechanismNode cho mỗi claim nên làm rơi hiệu ứng thứ cấp (hồi máu, lá chắn, miễn khống, không thể chọn, chuẩn) nhúng trong cùng chiêu thức; damage_basis và concealment_defense trên HeroMechanismProfile cũng đơn trị.",
                "repo_claims_with_dropped_embedded_effects": multi_effect_claims_with_drops,
            },
        },
        "quantitative_coverage": {
            "heroes_with_all_4_slots_keyed_in_repo": sum(
                1 for r in hero_records if all(r["slots"][s]["claims_total"] > 0 for s in r["slots"])
            ),
            "heroes_with_all_4_collected_text_and_upstream": heroes_with_all_4_collected_text,
            "heroes_with_all_4_non_special_structured": heroes_with_all_4_non_special_structured,
            "heroes_with_all_4_formulas": heroes_with_all_4_formulas,
            "heroes_with_all_4_timings": heroes_with_all_4_timings,
            "heroes_with_live_vn_all_4_slots": len(full_live_vn_4slots_heroes),
            "heroes_with_any_live_vn_skill": len(hero_ids) - len(zero_live_vn_heroes),
            "heroes_with_zero_live_vn_skill": len(zero_live_vn_heroes),
            "heroes_with_base_stats_known": heroes_with_base_stats_known,
            "upstream_heroes_available": len(upstream_by_slug),
            "upstream_skills_collected": total_upstream_skills,
            "upstream_missing_heroes": missing_upstream_heroes,
            "l3_non_roster_skill_claims_total": l3_skill_claims_total,
            "l3_claim_status_breakdown": dict(l3_claim_status_counts),
            "l2_live_vn_claims_total": l2_live_facts_total,
            "l1_live_vn_claims_total": l1_live_facts_total,
            "vn_claim_verification_rate": round(
                l3_claim_status_counts.get("LIVE_VN", 0) / max(l3_skill_claims_total, 1), 4
            ),
            "vn_full_kit_hero_verification_rate": round(len(full_live_vn_4slots_heroes) / len(hero_ids), 4),
            "six_status_breakdown_summary": {
                "1_not_collected": {
                    "base_stats_missing_heroes": len(hero_ids) - heroes_with_base_stats_known,
                    "upstream_missing_heroes": len(missing_upstream_heroes),
                    "multi_form_or_empowered_not_split_heroes": sum(
                        1 for m in multi_form_heroes if not m["has_explicit_form_prefix_in_repo"]
                    ),
                    "base_slots_missing_formula": sum(4 - sum(1 for s in r["slots"].values() if s["has_formula"]) for r in hero_records),
                    "base_slots_missing_timing": sum(4 - sum(1 for s in r["slots"].values() if s["has_timing"]) for r in hero_records),
                },
                "2_collected_unverified": {
                    "l3_unknown_claims": l3_claim_status_counts.get("UNKNOWN", 0),
                    "upstream_unverified_skill_descriptions": total_upstream_skills,
                    "mg_v2_unverified_supplement_heroes": sum(
                        1
                        for h in mg_v2_data.values()
                        if h.get("supplement_evidence_layer") != "LIVE_VN"
                    ),
                },
                "3_outdated_superseded": {
                    "l3_superseded_claims": l3_claim_status_counts.get("SUPERSEDED", 0),
                    "heroes_with_superseded_claims": sum(
                        1 for r in hero_records if r["superseded_claims"] > 0
                    ),
                },
                "4_conflicting": {
                    "explicit_repo_conflict_claims": l3_claim_status_counts.get("CONFLICT", 0),
                    "cross_layer_prior_contradictions_heroes": len(cross_layer_contradictions),
                },
                "5_verified_unused_by_engine": {
                    "l2_l3_live_vn_claims_ignored_by_prior_profile": l2_live_facts_total,
                    "engine_dot_nodes_references": engine_node_refs,
                    "l1_live_vn_claims_skipped_by_ingest_bug": l1_live_facts_total - l1_live_ingested_by_mg,
                },
                "6_verified_used_correctly": {
                    "note": "encode_hero_threat (base_threat L1) đọc đúng L1 live, nhưng summarize_team ghi đè bằng HeroMechanismProfile đọc từ prior tĩnh (hero_mechanisms_v2.json); số MechanismNode LIVE_VN được tổng hợp trực tiếp vào HeroMechanismProfile = 0.",
                    "l3_live_claims_directly_driving_v2_profile": 0,
                    "heroes_with_all_4_slots_verified_and_directly_node_aggregated": 0,
                },
            },
            "slot_summary": slot_summary,
            "effect_types_in_l3": dict(l3_effect_counts.most_common()),
        },
        "dual_sustain_heroes": dual_sustain_heroes,
        "multi_form_heroes": multi_form_heroes,
        "cross_layer_contradictions": cross_layer_contradictions,
        "full_live_vn_4slots_heroes": full_live_vn_4slots_heroes,
        "zero_live_vn_heroes": zero_live_vn_heroes,
        "heroes": hero_records,
    }
    OUT_JSON_PATH.write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return summary


if __name__ == "__main__":
    res = run_audit()
    qc = res["quantitative_coverage"]
    ad = res["architectural_defects"]
    print("AUDIT COMPLETED:", res["total_heroes"], "heroes")
    print("  L1 live ingested by MG:", ad["defect_1_l1_live_schema_mismatch"]["l1_live_ingested_by_mgraph"], "/", ad["defect_1_l1_live_schema_mismatch"]["l1_live_facts_total"])
    print("  External .nodes refs:", ad["defect_2_nodes_unused_by_engine"]["engine_external_dot_nodes_references"])
    print("  Dual-sustain heroes:", ad["defect_3_single_valued_sustain_collapse"]["dual_sustain_heroes_count"], "| heal clamped:", ad["defect_3_single_valued_sustain_collapse"]["dual_sustain_with_healing_clamped"])
    print("  Claims dropping secondary effects:", ad["defect_4_lossy_single_node_and_single_value_fields"]["repo_claims_with_dropped_embedded_effects"])
    print("  4 slots keyed / non-special / formulas / timings / LIVE_VN:", qc["heroes_with_all_4_slots_keyed_in_repo"], qc["heroes_with_all_4_non_special_structured"], qc["heroes_with_all_4_formulas"], qc["heroes_with_all_4_timings"], qc["heroes_with_live_vn_all_4_slots"])
    print("  L3 claims:", qc["l3_non_roster_skill_claims_total"], qc["l3_claim_status_breakdown"])
    print("  Cross-layer contradictions heroes:", len(res["cross_layer_contradictions"]))
    print("  Multi-form heroes detected:", len(res["multi_form_heroes"]))
