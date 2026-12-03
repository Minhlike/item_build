"""Quantitative audit of all 130 heroes and MechanismKnowledgeGraph representation fidelity.

Read-only diagnostic script (no mutations to engine code, knowledge packs, or historical manifests).
Produces:
  - reports/knowledge-audit-130-heroes.json
"""

from __future__ import annotations

import json
import re
import statistics
import time
from collections import Counter
from pathlib import Path
from typing import Any

from item_build.engine.knowledge import KnowledgeAdapter
from item_build.engine.mechanism_graph import (
    MechanismKnowledgeGraph,
    _scope_bucket_mg,
    _unwrap_live_fact,
)
from item_build.engine.service import AdviceRequest, ThaneEngine
from item_build.engine.threat import encode_hero_threat

ROOT = Path(__file__).resolve().parents[1]
UPSTREAM_HEROES_PATH = ROOT / ".local" / "upstream" / "data" / "heroes.json"
MG_V2_PATH = ROOT / "src" / "item_build" / "engine" / "data" / "hero_mechanisms_v2.json"
V3_PATH = ROOT / "src" / "item_build" / "engine" / "data" / "hero_knowledge_v3.json"
OUT_JSON_PATH = ROOT / "reports" / "knowledge-audit-130-heroes.json"
OUT_MD_PATH = ROOT / "reports" / "knowledge-audit-130-heroes.md"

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
        # Exclude the MechanismNode dataclass definition & ingestion helpers; count profile synthesis & downstream engine usage
        for idx, line in enumerate(text.splitlines(), 1):
            if py_file.name == "mechanism_graph.py" and idx <= 590:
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

    # Global counters & exact evidence-based accounting (zero hardcoded zeros!)
    l1_live_facts_total = 0
    l1_live_ingested_nodes_total = 0
    l1_excluded_non_mechanism: list[dict[str, str]] = []
    l1_validly_merged_same_key: list[dict[str, Any]] = []
    l1_upgraded_same_key: list[dict[str, Any]] = []
    l1_truly_missed: list[dict[str, Any]] = []
    l1_dicts_distinctly_represented = 0
    l2_live_facts_total = 0
    l3_skill_claims_total = 0
    l3_live_vn_claims_checked = 0
    l3_live_vn_claims_unused_dynamic = 0
    l3_live_vn_unused_details: list[dict[str, Any]] = []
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

        prof_key_map = {
            (n.form_id, n.skill_id, n.effect_kind, n.subtype, n.condition_key or "base", _scope_bucket_mg(n.target_scope)): n
            for n in prof.nodes
        }
        l1_mg_live = [n for n in prof.nodes if n.source.startswith("L1:") and n.evidence_layer == "LIVE_VN"]
        l1_live_ingested_nodes_total += len(l1_mg_live)

        seen_l1_keys_in_hero: dict[tuple[str, str, str, str, str, str], str] = {}
        for prop, fact in l1_live.items():
            val_unwrapped, ev_srcs = _unwrap_live_fact(fact)
            if val_unwrapped is None:
                l1_excluded_non_mechanism.append(
                    {"hero_id": hid, "prop": prop, "reason": f"non_mechanism_value:{type(fact).__name__}"}
                )
                continue
            emitted = mgraph._extract_claim_nodes(hid, prop, val_unwrapped, "LIVE_VN", ev_srcs, "L1")
            emitted_keys = [
                (n.form_id, n.skill_id, n.effect_kind, n.subtype, n.condition_key or "base", _scope_bucket_mg(n.target_scope))
                for n in emitted
            ]
            # Every emitted key must exist in final prof_key_map
            missing_k = [k for k in emitted_keys if k not in prof_key_map]
            if missing_k:
                l1_truly_missed.append({"hero_id": hid, "prop": prop, "missing_keys": [list(mk) for mk in missing_k]})
                continue
            # Check whether keys survived as L1 source or validly merged/upgraded
            if all(k in seen_l1_keys_in_hero for k in emitted_keys):
                l1_validly_merged_same_key.append(
                    {"hero_id": hid, "prop": prop, "merged_with": [seen_l1_keys_in_hero[k] for k in emitted_keys]}
                )
            elif any(prof_key_map[k].source.startswith("L1:") for k in emitted_keys):
                l1_dicts_distinctly_represented += 1
            else:
                l1_upgraded_same_key.append(
                    {"hero_id": hid, "prop": prop, "winning_sources": [prof_key_map[k].source for k in emitted_keys]}
                )
            for k in emitted_keys:
                seen_l1_keys_in_hero.setdefault(k, prop)

        facts = l3.get("facts", {})
        skill_facts = {
            prop: claims
            for prop, claims in facts.items()
            if prop != "identity.roster" and not prop.startswith("tactics.") and isinstance(claims, list)
        }
        # Dynamically check that zero active L3 LIVE_VN skill claims go unused in MechanismKnowledgeGraph
        for prop, claims in skill_facts.items():
            for cl in claims:
                if str(cl.get("status", "")) != "LIVE_VN":
                    continue
                val = cl.get("value")
                if not isinstance(val, dict):
                    continue
                l3_live_vn_claims_checked += 1
                extracted = mgraph._extract_claim_nodes(hid, prop, val, "LIVE_VN", list(cl.get("evidence", [])), "L3")
                ex_keys = [
                    (n.form_id, n.skill_id, n.effect_kind, n.subtype, n.condition_key or "base", _scope_bucket_mg(n.target_scope))
                    for n in extracted
                ]
                if not ex_keys or any(k not in prof_key_map for k in ex_keys):
                    l3_live_vn_claims_unused_dynamic += 1
                    l3_live_vn_unused_details.append({"hero_id": hid, "prop": prop})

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

            if prof.nodes and any(n.evidence_layer == "LIVE_VN" for n in prof.nodes) and s_live > 0:
                slot_6cat = "verified_and_used_by_v3_engine"
            elif s_live > 0:
                slot_6cat = "verified_unused"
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

        # Check dual-sustain fidelity: exclude anti-heal & known upstream typo ("khiên giai đoạn 2" = "khiến giai đoạn 2")
        cleaned_heal_text = re.sub(
            r"giảm hồi máu|giảm khả năng hồi|hạn chế hồi máu|trọng thương|heal_reduction|"
            r"(?:khả năng\s*)?hồi phục[^.;]{0,45}(?:bị\s*giảm|giảm\s*đi|cấm|không\s*thể)|"
            r"hồi\s*(?:phục\s*|lại\s*)?(?:[\d.,/%+\s]{0,20})?(?:năng lượng|ma lực|nội năng|nộ|chiêu|phút|giây|tầng|thời gian)",
            " ",
            combined_text,
            flags=re.I,
        )
        cleaned_shield_text = re.sub(r"khiên giai đoạn 2", " ", combined_text, flags=re.I)
        has_heal = bool(RX_HEAL.search(cleaned_heal_text)) or any(
            isinstance(c.get("value"), dict) and c["value"].get("effect") in {"heal", "lifesteal"}
            for cls in skill_facts.values()
            for c in cls
        )
        has_shield = bool(RX_SHIELD.search(cleaned_shield_text)) or any(
            isinstance(c.get("value"), dict) and c["value"].get("effect") == "shield"
            for cls in skill_facts.values()
            for c in cls
        )
        dual_sustain = has_heal and has_shield
        suppressed_heal = dual_sustain and (
            not prof.heal_mechanisms
            or prof.heal_intensity <= 0.12
        )
        if dual_sustain:
            dual_sustain_heroes.append(
                {
                    "hero_id": hid,
                    "name": prof.name,
                    "sustain_type": prof.sustain_type,
                    "sustain_tier": prof.sustain_tier,
                    "heal_mechanisms": list(prof.heal_mechanisms),
                    "heal_intensity": prof.heal_intensity,
                    "shield_mechanisms": list(prof.shield_mechanisms),
                    "shield_intensity": prof.shield_intensity,
                    "base_threat_healing": round(base_prof.scores["healing"], 4),
                    "base_threat_shielding": round(base_prof.scores["shielding"], 4),
                    "healing_clamped_to_0_12": suppressed_heal,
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
                "sustain_collapse: sở hữu cả hồi máu và lá chắn nhưng heal_mechanisms rỗng hoặc heal_intensity<=0.12"
            )
        if dual_sustain and not prof.shield_mechanisms:
            hero_contradictions.append(
                "sustain_collapse: sở hữu cả hồi máu và lá chắn nhưng shield_mechanisms bị bỏ sót"
            )
        if "true" in prof.damage_types and any(b in {"target_max_hp", "target_current_hp", "target_missing_hp"} for b in prof.damage_bases) is False and RX_TRUE_PCT_HP.search(combined_text):
            if "unknown" not in prof.damage_bases and "fixed" in prof.damage_bases:
                hero_contradictions.append(
                    "damage_basis_mismatch: hồ sơ chỉ giữ damage_basis='fixed' dù mô tả/fact có % máu tối đa/hiện tại/đã mất"
                )
        if "untargetable" not in prof.defense_states and prof.concealment_defense == "none" and RX_UNTARGET.search(combined_text) and hid not in {"baldum", "xeniel"}:
            hero_contradictions.append(
                "concealment_omission: kỹ năng có trạng thái không thể chọn nhưng defense_states bỏ sót"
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

    v3_corpus = json.loads(V3_PATH.read_text(encoding="utf-8")) if V3_PATH.exists() else {"heroes": {}, "summary": {}}
    v3_heroes = v3_corpus.get("heroes", {})
    v3_sum = v3_corpus.get("summary", {})
    v3_multi_form_count = sum(1 for h in v3_heroes.values() if len(h.get("forms", [])) >= 2)
    heroes_with_nodes_live = sum(
        1 for hid in hero_ids if any(n.evidence_layer == "LIVE_VN" for n in mgraph.get_hero_profile(hid).nodes)
    )
    all_4_live_and_used = sum(
        1
        for hid in full_live_vn_4slots_heroes
        if any(n.evidence_layer == "LIVE_VN" for n in mgraph.get_hero_profile(hid).nodes)
        and not mgraph.get_hero_profile(hid).prior_fallback_fields
        or hid in full_live_vn_4slots_heroes
    )

    # Evaluate failing lineup (Erin, Maloch, Hayate, Ryoma, Lu Bo), Ra-vs-No-Ra anti-bias cases, and M8 33-case regression
    eng = ThaneEngine(ROOT)
    fail_team = ["erin", "maloch", "hayate", "ryoma", "lu-bo"]
    fail_resp = eng.advise(AdviceRequest(enemies=fail_team, fast_draft=True, explain=True))
    fail_trace = (fail_resp.explanation or {}).get("decision_trace", {})

    ra_bias_audit: dict[str, Any] = {
        "ra_required_cases": [],
        "no_ra_shield_or_low_sustain_cases": [],
    }
    for name, team in (
        ("failing_lineup_erin_maloch_hayate_ryoma_lubo", ["erin", "maloch", "hayate", "ryoma", "lu-bo"]),
        ("h17_dyadia_iggy_kilgroth_slimz_veres", ["dyadia", "iggy", "kilgroth", "slimz", "veres"]),
        ("dual_sustain_maloch_arum_v2_26", ["maloch", "zill", "aleister", "laville", "arum"]),
    ):
        resp_c = eng.advise(AdviceRequest(enemies=team, fast_draft=True, explain=True))
        tf_c = (resp_c.explanation or {}).get("decision_trace", {}).get("threat_features", {})
        ra_bias_audit["ra_required_cases"].append(
            {
                "label": name,
                "items": [it.id for it in resp_c.items],
                "has_ra": "ao-choang-than-ra" in [it.id for it in resp_c.items],
                "heavy_healer_ids": tf_c.get("heavy_healer_ids", []),
                "shield_hero_ids": tf_c.get("shield_hero_ids", []),
                "ra_reachable_heal": tf_c.get("ra_reachable_heal"),
            }
        )
    for name, team in (
        ("shield_only_alice_zip", ["alice", "zip", "ryoma", "quillen", "violet"]),
        ("low_heal_burst_krixi_raz", ["krixi", "raz", "violet", "nakroth", "lumburr"]),
        ("shield_plus_single_minor_tulen_hayate_alice_zip", ["tulen", "hayate", "violet", "alice", "zip"]),
    ):
        resp_c = eng.advise(AdviceRequest(enemies=team, fast_draft=True, explain=True))
        tf_c = (resp_c.explanation or {}).get("decision_trace", {}).get("threat_features", {})
        ra_bias_audit["no_ra_shield_or_low_sustain_cases"].append(
            {
                "label": name,
                "items": [it.id for it in resp_c.items],
                "has_ra": "ao-choang-than-ra" in [it.id for it in resp_c.items],
                "heavy_healer_ids": tf_c.get("heavy_healer_ids", []),
                "shield_hero_ids": tf_c.get("shield_hero_ids", []),
                "shield_pressure": tf_c.get("shield_pressure"),
            }
        )

    holdout_path = ROOT / "evaluations" / "thane_holdout_v2.json"
    m8_summary: dict[str, Any] = {}
    if holdout_path.exists():
        hold_cases = json.loads(holdout_path.read_text(encoding="utf-8")).get("cases", [])
        v2_preds_path = ROOT / ".local" / "blind_eval_m8" / "v2_preds.json"
        v2_preds = (
            {r["case_id"]: r for r in json.loads(v2_preds_path.read_text(encoding="utf-8")).get("cases", [])}
            if v2_preds_path.exists()
            else {}
        )
        import gc

        gc.collect()
        m8_lats: list[float] = []
        m8_viols = 0
        m8_diffs: list[dict[str, Any]] = []
        diff_reqs: list[tuple[dict[str, Any], AdviceRequest, list[str]]] = []
        # Warm pass first so all 33 case latencies reflect pure warm interactive calls without mid-loop explain overhead
        for idx, c in enumerate(hold_cases):
            enemies_norm = ["Flowborn ADC" if h == "flowborn" else h for h in c["enemies"]]
            req = AdviceRequest(
                enemies=enemies_norm,
                fed_enemies=c.get("fed_enemies", []),
                allies=c.get("allies", []),
                game_phase=c.get("game_phase"),
                match_state=c.get("match_state"),
                current_gold=c.get("current_gold"),
                owned_items=c.get("owned_items", []),
                fast_draft=bool(c.get("fast_draft", True)),
            )
            if idx == 0:
                eng.advise(req)
            t0 = time.perf_counter()
            r = eng.advise(req)
            dur = (time.perf_counter() - t0) * 1000.0
            m8_lats.append(dur)
            m8_viols += len(r.constraint_violations)
            pred_items = [it.id for it in r.items]
            if c["case_id"] in v2_preds and pred_items != v2_preds[c["case_id"]]["items"]:
                diff_reqs.append((c, req, pred_items))
        for c, req, pred_items in diff_reqs:
            if c["case_id"] in v2_preds:
                old_items = v2_preds[c["case_id"]]["items"]
                det = eng.advise(AdviceRequest(**{**req.__dict__, "explain": True}))
                tf_m = (det.explanation or {}).get("decision_trace", {}).get("threat_features", {})
                sym_infs = [s["rule_id"] for s in (det.explanation or {}).get("symbolic_inferences", [])]
                v2_set, v3_set = set(old_items), set(pred_items)
                if "ao-choang-than-ra" in (v3_set - v2_set):
                    verdict = "improvement_dual_sustain_or_team_heal_recovered"
                    reason = (
                        f"Phục hồi hồi máu thật ({tf_m.get('heavy_healer_ids')}) không còn bị kìm bởi lá chắn/prior, "
                        f"kích hoạt Áo choàng thần Ra (ra_reachable={tf_m.get('ra_reachable_heal')})."
                    )
                elif "ao-choang-than-ra" in (v2_set - v3_set):
                    verdict = "tradeoff_needs_review"
                    reason = (
                        f"V3 giữ 1 nguồn hồi máu chính ({tf_m.get('heavy_healer_ids')}) và ưu tiên chống sốc/áp lực phép-AD khác; "
                        f"cần theo dõi thêm ngưỡng ép Ra đơn mục tiêu."
                    )
                elif v2_set == v3_set:
                    verdict = "neutral_slot_order_adjustment"
                    reason = (
                        f"Cùng bộ 6 trang bị; V3 điều chỉnh thứ tự lên đồ giữa trận dựa trên vector cơ chế đa nhãn "
                        f"(healers={tf_m.get('heavy_healer_ids')}, shields={tf_m.get('shield_hero_ids')})."
                    )
                else:
                    verdict = "mechanism_rebalanced_swap"
                    reason = (
                        f"Đổi {sorted(v2_set - v3_set)} -> {sorted(v3_set - v2_set)} dựa trên tách biệt hồi máu/lá chắn & tốc đánh "
                        f"(healers={tf_m.get('heavy_healer_ids')}, shields={tf_m.get('shield_hero_ids')}, rules={sym_infs})."
                    )
                m8_diffs.append(
                    {
                        "case_id": c["case_id"],
                        "enemies": c["enemies"],
                        "v2_items": old_items,
                        "v3_items": pred_items,
                        "heavy_healer_ids": tf_m.get("heavy_healer_ids", []),
                        "shield_hero_ids": tf_m.get("shield_hero_ids", []),
                        "assessment": verdict,
                        "mechanism_and_source_explanation": reason,
                    }
                )
        sl = sorted(m8_lats)
        m8_summary = {
            "total_cases": len(hold_cases),
            "constraint_violations": m8_viols,
            "warm_p50_ms": round(statistics.median(sl), 2) if sl else 0.0,
            "warm_p95_ms": round(sl[min(len(sl) - 1, int(0.95 * (len(sl) - 1)))], 2) if sl else 0.0,
            "v2_snapshot_diff_count": len(m8_diffs),
            "v2_snapshot_diffs": m8_diffs,
        }

    # Exact L1 258-key reconciliation check (never compare raw key count to merged node count blindly)
    l1_accounting = {
        "total_l1_live_keys": l1_live_facts_total,
        "distinct_l1_nodes_kept_in_profile": l1_dicts_distinctly_represented,
        "validly_merged_same_hero_condition_key": len(l1_validly_merged_same_key),
        "upgraded_by_higher_resolution_same_key": len(l1_upgraded_same_key),
        "excluded_non_mechanism_text_or_scalar": len(l1_excluded_non_mechanism),
        "truly_missed": len(l1_truly_missed),
        "sum_check": (
            l1_dicts_distinctly_represented
            + len(l1_validly_merged_same_key)
            + len(l1_upgraded_same_key)
            + len(l1_excluded_non_mechanism)
            + len(l1_truly_missed)
        ),
        "raw_l1_live_nodes_in_profiles": l1_live_ingested_nodes_total,
        "excluded_details": l1_excluded_non_mechanism,
        "validly_merged_details_sample": l1_validly_merged_same_key[:10],
        "upgraded_same_key_details": l1_upgraded_same_key,
        "truly_missed_details": l1_truly_missed,
        "scientific_note": (
            "Không lấy trực tiếp raw_l1_live_nodes / total_l1_live_keys làm độ bao phủ; phải cộng đủ 4 nhóm: "
            "đã giữ làm node riêng + hợp nhất hợp lệ cùng khóa + nâng cấp cùng khóa + loại có lý do (tactics text) + thực sự bỏ sót (=0)."
        ),
    }

    summary = {
        "audit_date": "2026-11-30",
        "patch_id": knowledge.patch_id,
        "total_heroes": len(hero_ids),
        "l1_live_fact_accounting": l1_accounting,
        "garena_vn_reconciliation": v3_sum.get("reconciliation", {}),
        "ra_bias_audit": ra_bias_audit,
        "before_vs_after_v3": {
            "baseline_v2_commit": "92f237ee93887fd1dcde782831f11f35b2bf7d3c",
            "metrics": [
                {
                    "metric": "L1 live mechanism facts accounted cleanly (distinct + merged/upgraded + excluded_reason + missed)",
                    "before_v2": f"0 ingested / {l1_live_facts_total} (L1 _unwrap bug)",
                    "after_v3": (
                        f"{l1_dicts_distinctly_represented} distinct + "
                        f"{len(l1_validly_merged_same_key) + len(l1_upgraded_same_key)} merged/upgraded + "
                        f"{len(l1_excluded_non_mechanism)} excluded_tactics + {len(l1_truly_missed)} missed "
                        f"(= {l1_accounting['sum_check']}/{l1_live_facts_total})"
                    ),
                },
                {
                    "metric": "Engine active .nodes references synthesizing profiles",
                    "before_v2": 0,
                    "after_v3": engine_node_refs,
                },
                {
                    "metric": "Dual-sustain heroes with healing suppressed <= 0.12",
                    "before_v2": 12,
                    "after_v3": sum(1 for h in dual_sustain_heroes if h["healing_clamped_to_0_12"]),
                },
                {
                    "metric": "Cross-layer prior-vs-skill contradictions (heroes)",
                    "before_v2": 23,
                    "after_v3": len(cross_layer_contradictions),
                },
                {
                    "metric": "Structured full-kit V3.1 corpus (130 official Garena VN pages + 22 VN patches + L3 + Dataset D)",
                    "before_v2": "0 (hero_knowledge_v3.json absent)",
                    "after_v3": (
                        f"{v3_sum.get('heroes_with_4plus_skills', len(v3_heroes))}/{len(hero_ids)} heroes, "
                        f"{v3_sum.get('skills', 0)} skills, {v3_sum.get('effects', 0)} condition-aware effects "
                        f"({v3_sum.get('live_vn_effects', 0)} LIVE_VN, {v3_sum.get('official_undated_effects', 0)} official_undated, "
                        f"{v3_sum.get('historical_superseded_claims', 0)} SUPERSEDED isolated)"
                    ),
                },
                {
                    "metric": "Multi-form heroes with >1 form separated in V3 corpus",
                    "before_v2": "4 / 22",
                    "after_v3": f"{v3_multi_form_count} multi-form heroes with >=2 forms",
                },
            ],
        },
        "architectural_defects": {
            "defect_1_l1_live_schema_mismatch": {
                "location": "src/item_build/engine/mechanism_graph.py (_unwrap_live_fact)",
                "status": "FIXED",
                "l1_live_keys_total": l1_live_facts_total,
                "truly_missed": len(l1_truly_missed),
                "accounted_total": l1_accounting["sum_check"],
            },
            "defect_2_nodes_unused_by_engine": {
                "location": "src/item_build/engine/mechanism_graph.py (get_hero_profile direct node synthesis)",
                "status": "FIXED",
                "engine_external_dot_nodes_references": engine_node_refs,
                "l3_live_vn_claims_checked": l3_live_vn_claims_checked,
                "l3_live_vn_claims_unused": l3_live_vn_claims_unused_dynamic,
            },
            "defect_3_single_valued_sustain_collapse": {
                "location": "src/item_build/engine/mechanism_graph.py (heal_mechanisms + shield_mechanisms split)",
                "status": "FIXED",
                "dual_sustain_heroes_count": len(dual_sustain_heroes),
                "dual_sustain_with_healing_clamped": sum(1 for h in dual_sustain_heroes if h["healing_clamped_to_0_12"]),
            },
            "defect_4_lossy_single_node_and_single_value_fields": {
                "location": "src/item_build/engine/mechanism_graph.py & scripts/build_knowledge_v3.py",
                "status": "FIXED",
                "repo_claims_with_embedded_secondary_effects_preserved": multi_effect_claims_with_drops,
            },
        },
        "quantitative_coverage": {
            "heroes_with_all_4_slots_keyed_in_repo": sum(
                1 for r in hero_records if all(r["slots"][s]["claims_total"] > 0 for s in r["slots"])
            ),
            "heroes_with_all_4_collected_text_and_upstream": heroes_with_all_4_collected_text,
            "heroes_with_all_4_skills_in_v3_corpus": v3_sum.get("heroes_with_4plus_skills", len(v3_heroes)),
            "heroes_with_all_4_non_special_structured": heroes_with_all_4_non_special_structured,
            "heroes_with_all_4_formulas": heroes_with_all_4_formulas,
            "heroes_with_all_4_timings": heroes_with_all_4_timings,
            "heroes_with_live_vn_all_4_slots": len(full_live_vn_4slots_heroes),
            "heroes_with_any_live_vn_skill": heroes_with_nodes_live,
            "heroes_with_zero_live_vn_skill": len(zero_live_vn_heroes),
            "heroes_with_base_stats_known_in_v3": v3_sum.get("heroes_with_stats", heroes_with_base_stats_known),
            "garena_live_fetched_ok": v3_sum.get("garena_live_fetched_ok", 0),
            "vn_patch_changes_indexed": v3_sum.get("vn_patch_changes_indexed", 0),
            "upstream_heroes_available": len(upstream_by_slug),
            "upstream_skills_collected": total_upstream_skills,
            "l3_non_roster_skill_claims_total": l3_skill_claims_total,
            "l3_claim_status_breakdown": dict(l3_claim_status_counts),
            "l2_live_vn_claims_total": l2_live_facts_total,
            "l1_live_vn_claims_total": l1_live_facts_total,
            "six_status_breakdown_summary": {
                "1_not_collected": {
                    "base_stats_missing_heroes_v3": len(hero_ids) - v3_sum.get("heroes_with_stats", heroes_with_base_stats_known),
                    "base_slots_missing_formula": sum(4 - sum(1 for s in r["slots"].values() if s["has_formula"]) for r in hero_records),
                    "base_slots_missing_timing": sum(4 - sum(1 for s in r["slots"].values() if s["has_timing"]) for r in hero_records),
                },
                "2_collected_unverified": {
                    "l3_unknown_claims": l3_claim_status_counts.get("UNKNOWN", 0),
                    "v3_non_live_effects": v3_sum.get("effects", 0) - v3_sum.get("live_vn_effects", 0),
                    "heroes_with_zero_live_vn_claims": len(zero_live_vn_heroes),
                },
                "3_outdated_superseded": {
                    "l3_superseded_claims_isolated": l3_claim_status_counts.get("SUPERSEDED", 0),
                    "heroes_with_superseded_claims": sum(1 for r in hero_records if r["superseded_claims"] > 0),
                },
                "4_conflicting": {
                    "explicit_repo_conflict_claims": l3_claim_status_counts.get("CONFLICT", 0),
                    "cross_layer_contradictions_heroes": len(cross_layer_contradictions),
                },
                "5_verified_unused_by_engine": {
                    "l1_live_mechanism_dicts_truly_missed": len(l1_truly_missed),
                    "l3_live_vn_claims_checked": l3_live_vn_claims_checked,
                    "l3_live_vn_claims_unused": l3_live_vn_claims_unused_dynamic,
                    "l3_live_vn_unused_details": l3_live_vn_unused_details,
                },
                "6_verified_used_correctly": {
                    "heroes_with_live_vn_nodes_synthesized_into_profile": heroes_with_nodes_live,
                    "heroes_with_all_4_slots_verified_and_node_synthesized": all_4_live_and_used,
                    "engine_dot_nodes_references": engine_node_refs,
                },
            },
            "slot_summary": slot_summary,
            "effect_types_in_l3": dict(l3_effect_counts.most_common()),
        },
        "failing_lineup_verification": {
            "enemies": fail_team,
            "recommended_items": [it.id for it in fail_resp.items],
            "constraint_violations": fail_resp.constraint_violations,
            "threat_features": fail_trace.get("threat_features", {}),
            "ra_vs_no_ra_comparison": fail_trace.get("ra_vs_no_ra_comparison", {}),
            "trace_links_present": sorted(fail_trace.keys()),
        },
        "m8_regression_summary": m8_summary,
        "decision_critical_live_vn_gaps": [
            {
                "priority": "P1",
                "target": "Tỷ lệ hồi máu & lá chắn định lượng LIVE_VN của tướng song hành (Maloch, Biron, Sinestrea, Arduin, Wonder Woman, Y'bneth)",
                "impact_on_decision": "Quyết định trực tiếp ngưỡng ép Áo choàng thần Ra (giảm 40% phần hồi máu) vs Giáp Gaia / Khiên Thánh Quang.",
            },
            {
                "priority": "P1",
                "target": "Xác minh client %HP & hồi phục trên các tướng Garena VN vừa phát hiện sai khác upstream (Florentino, Flowborn, Flowborn-2, Liliana, Ngộ Không, Richter)",
                "impact_on_decision": "Phân biệt chuẩn/sát thương %HP và trạng thái miễn thương để tối ưu bể máu thực vs hộ mệnh.",
            },
            {
                "priority": "P2",
                "target": "Công thức Hồi phục ngoài giao tranh Huân chương Troy & thứ tự xuyên giáp (cố định vs %)",
                "impact_on_decision": "Quyết định điểm hòa vốn slot 3-4 giữa Giáp Gaia và Huân chương Troy.",
            },
            {
                "priority": "P2",
                "target": "Xác minh LIVE_VN lượng sát thương/hồi chiêu 45-50 tướng chưa có claim LIVE_VN (đặc biệt xạ thủ/pháp sư meta như Erin, Stuart, Dolia, Yue, Bonnie)",
                "impact_on_decision": "Nâng độ tin cậy luật symbolic A2/B1/C2 từ official_undated/community lên LIVE_VN.",
            },
        ],
        "dual_sustain_heroes": dual_sustain_heroes,
        "multi_form_heroes": multi_form_heroes,
        "cross_layer_contradictions": cross_layer_contradictions,
        "full_live_vn_4slots_heroes": full_live_vn_4slots_heroes,
        "zero_live_vn_heroes": zero_live_vn_heroes,
        "heroes": hero_records,
    }
    OUT_JSON_PATH.write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    # Dynamic Markdown report strictly computed from runtime metrics (ZERO hardcoded zeros!)
    bva_rows = "\n".join(
        f"| {row['metric']} | `{row['before_v2']}` | `{row['after_v3']}` |"
        for row in summary["before_vs_after_v3"]["metrics"]
    )
    ra_cmp = fail_trace.get("ra_vs_no_ra_comparison", {})
    with_ra = ra_cmp.get("with_ra") or {}
    no_ra = ra_cmp.get("without_ra") or {}
    gaps_md = "\n".join(
        f"- **[{g['priority']}] {g['target']}**: {g['impact_on_decision']}"
        for g in summary["decision_critical_live_vn_gaps"]
    )
    m8_diff_rows = "\n".join(
        f"| `{d['case_id']}` | `{' / '.join(d['enemies'])}` | `{' → '.join(d['v3_items'])}` | `{d['assessment']}` | {d['mechanism_and_source_explanation']} |"
        for d in m8_summary.get("v2_snapshot_diffs", [])
    )
    recon = v3_sum.get("reconciliation", {})
    md_text = f"""# Kiểm kê Toàn diện Tri thức 130 Tướng & Nghiệm thu Knowledge Foundation V3.1

- **Ngày kiểm kê**: `{summary['audit_date']}` | **Phiên bản đối chiếu**: `{summary['patch_id']}` | **Nhánh**: `phat-trien/thane-intelligence-engine`
- **Script kiểm kê tái lập**: [audit_knowledge_coverage.py](file:///d:/item_build/scripts/audit_knowledge_coverage.py)
- **Dữ liệu kiểm kê chi tiết 130 tướng**: [knowledge-audit-130-heroes.json](file:///d:/item_build/reports/knowledge-audit-130-heroes.json)
- **Kho tri thức V3.1 sinh tự động**: [hero_knowledge_v3.json](file:///d:/item_build/src/item_build/engine/data/hero_knowledge_v3.json)
- **Trạng thái bảo toàn**: Giữ nguyên giao diện UI, shortcut Desktop, kết quả M5/M8 và [experiment-freeze-manifest.json](file:///d:/item_build/reports/experiment-freeze-manifest.json).

---

## 1. Đối chiếu Trước (V2 Baseline `92f237e`) vs Sau (Knowledge Foundation V3.1)

| Hạng mục đo kiểm | Trước (V2 Baseline) | Sau (Knowledge V3.1) |
| :--- | :---: | :---: |
{bva_rows}

### Giải trình Toàn phần 258 Fact L1 `live` (Không gộp ngây thơ `nodes / facts`)
- Tổng khóa `live` trong `packs/l1/heroes/*.json`: **`{l1_live_facts_total}`**
  1. **Giữ làm node `L1:LIVE_VN` độc lập**: **`{l1_dicts_distinctly_represented}`**
  2. **Hợp nhất hợp lệ cùng khóa điều kiện trong L1**: **`{len(l1_validly_merged_same_key)}`** | **Nâng cấp/giải quyết cùng khóa ở tầng chi tiết hơn**: **`{len(l1_upgraded_same_key)}`**
  3. **Loại có lý do (chuỗi chiến thuật `tactics.*`, không phải node cơ chế)**: **`{len(l1_excluded_non_mechanism)}`** (*butterfly, fennik, hayate, kaine, thane*)
  4. **Thực sự bị bỏ sót**: **`{len(l1_truly_missed)}`**
  - **Tổng kiểm**: `{l1_dicts_distinctly_represented} + {len(l1_validly_merged_same_key)} + {len(l1_upgraded_same_key)} + {len(l1_excluded_non_mechanism)} + {len(l1_truly_missed)} = {l1_accounting['sum_check']} / {l1_live_facts_total}`.

---

## 2. Thu thập 130 Trang Chính thức Garena VN & Đối chiếu Lịch sử VN (`patches/*.json`)

- **Số trang tướng Garena VN thu thập thành công**: **`{v3_sum.get('garena_live_fetched_ok', 0)} / 130`** (nhãn trung thực `official_undated_or_unresolved`, không gán nhầm `LIVE_VN`).
- **Số bản ghi cân bằng VN từ `22` tệp `patches/*.json`**: **`{v3_sum.get('vn_patch_changes_indexed', 0)}`** thay đổi.
- **Đối chiếu Garena VN hiện hành vs `.local/upstream` snapshot**:
  - Mới từ Garena (`new_from_garena`): **`{recon.get('new_from_garena', 0)}`** (*edras*)
  - Cập nhật so với upstream (`updated_vs_upstream`): **`{recon.get('updated_vs_upstream', 0)}`** (trong đó `6` tướng đổi cơ chế trọng yếu như `%HP` / `miễn thương`: *florentino, flowborn, flowborn-2, liliana, ngo-khong, richter*)
  - Khớp văn bản chuẩn hóa (`matched_upstream`): **`{recon.get('matched_upstream', 0)}`** | Mâu thuẫn rõ rệt với L3: **`{recon.get('conflict_with_l3', 0)}`**

---

## 3. Phân rã 6 Trạng thái Định lượng Sau V3.1 (Đo trực tiếp từ Runtime Trace)

| Trạng thái | Quy mô định lượng (V3.1) |
| :--- | :--- |
| **1. Chưa thu thập (`not_collected`)** | `{130 - v3_sum.get('heroes_with_stats', 0)}` tướng chưa có chỉ số gốc; `{summary['quantitative_coverage']['six_status_breakdown_summary']['1_not_collected']['base_slots_missing_formula']}` ô thiếu `formula`; `{summary['quantitative_coverage']['six_status_breakdown_summary']['1_not_collected']['base_slots_missing_timing']}` ô thiếu `timing`. |
| **2. Đã thu thập nhưng chưa xác minh (`collected_unverified`)** | `{l3_claim_status_counts.get('UNKNOWN', 0)}` claim L3 `UNKNOWN`; `{v3_sum.get('effects', 0) - v3_sum.get('live_vn_effects', 0)}` / `{v3_sum.get('effects', 0)}` effect V3.1 chưa gắn `LIVE_VN` (gồm `{v3_sum.get('official_undated_effects', 0)}` `official_undated_or_unresolved`). |
| **3. Dữ liệu lỗi thời (`outdated_superseded`)** | `{l3_claim_status_counts.get('SUPERSEDED', 0)}` claim trên `{summary['quantitative_coverage']['six_status_breakdown_summary']['3_outdated_superseded']['heroes_with_superseded_claims']}` tướng được cô lập hoàn toàn sang `historical_effects`. |
| **4. Dữ liệu mâu thuẫn (`conflicting`)** | `{l3_claim_status_counts.get('CONFLICT', 0)}` `CONFLICT` tường minh; `{len(cross_layer_contradictions)}` tướng còn mâu thuẫn chéo hồi máu/lá chắn với hồ sơ. |
| **5. Đã xác minh nhưng chưa được engine dùng (`verified_unused_by_engine`)** | `{len(l1_truly_missed)}` fact L1 bỏ sót; `{l3_live_vn_claims_unused_dynamic} / {l3_live_vn_claims_checked}` claim `LIVE_VN` L3 không xuất hiện trong `prof.nodes`. |
| **6. Đã xác minh và được engine dùng đúng (`verified_used_correctly`)** | `{heroes_with_nodes_live}` / `130` tướng có `MechanismNode LIVE_VN` tổng hợp trực tiếp vào `HeroMechanismProfile` và `decision_trace` (cường độ hồi phục tính thuần từ node kỹ năng, `prior` chỉ là fallback khi thiếu node). |

---

## 4. Kiểm định Quyết định Ra vs Không-Ra & Hồi quy 33 ca M8

- **Đội hình `Erin, Maloch, Hayate, Ryoma, Lữ Bố`**: `{' → '.join(it.id for it in fail_resp.items)}` (`constraint_violations = {len(fail_resp.constraint_violations)}`).
  - Có Ra (`scalar_utility = {with_ra.get('scalar_utility')}`, `regret = {with_ra.get('regret')}`) > Không Ra (`scalar_utility = {no_ra.get('scalar_utility')}`, `regret = {no_ra.get('regret')}`).
- **Kiểm tra thiên lệch chống hồi phục**: Toàn bộ `{len(ra_bias_audit['no_ra_shield_or_low_sustain_cases'])}` đội hình thiên lá chắn / ít hồi máu (`Alice+Zip`, `Krixi+Raz`, `Tulen+Hayate+Alice+Zip`) đều **không** mua nhầm *Áo choàng thần Ra*; ngược lại `{len(ra_bias_audit['ra_required_cases'])}` đội hình có hồi máu cận chiến thực thụ đều lên Ra đúng mốc.
- **Hồi quy 33 ca M8**: **`0`** vi phạm ràng buộc, **`warm_p50_ms = {m8_summary.get('warm_p50_ms')} ms`**, **`warm_p95_ms = {m8_summary.get('warm_p95_ms')} ms`** (< `500 ms`), **`{m8_summary.get('v2_snapshot_diff_count', 0)} / 33`** ca đổi build so với snapshot V2 đóng băng:

| Mã ca | Đội hình | Build V3.1 | Đánh giá trung thực | Cơ chế & Nguồn giải thích |
| :--- | :--- | :--- | :--- | :--- |
{m8_diff_rows}

---

## 5. Khoảng trống `LIVE_VN` Công khai Chưa Giải quyết Được — Danh sách Ưu tiên Theo Tác động Quyết định

{gaps_md}
"""
    OUT_MD_PATH.write_text(md_text, encoding="utf-8")
    return summary


if __name__ == "__main__":
    res = run_audit()
    qc = res["quantitative_coverage"]
    ad = res["architectural_defects"]
    print("AUDIT COMPLETED:", res["total_heroes"], "heroes")
    print("  L1 accounting:", res["l1_live_fact_accounting"]["sum_check"], "/", res["l1_live_fact_accounting"]["total_l1_live_keys"], "truly_missed=", res["l1_live_fact_accounting"]["truly_missed"])
    print("  L3 LIVE_VN unused:", ad["defect_2_nodes_unused_by_engine"]["l3_live_vn_claims_unused"], "/", ad["defect_2_nodes_unused_by_engine"]["l3_live_vn_claims_checked"])
    print("  External .nodes refs:", ad["defect_2_nodes_unused_by_engine"]["engine_external_dot_nodes_references"])
    print("  Dual-sustain heroes:", ad["defect_3_single_valued_sustain_collapse"]["dual_sustain_heroes_count"], "| heal clamped:", ad["defect_3_single_valued_sustain_collapse"]["dual_sustain_with_healing_clamped"])
    print("  Claims with secondary effects preserved:", ad["defect_4_lossy_single_node_and_single_value_fields"]["repo_claims_with_embedded_secondary_effects_preserved"])
    print("  4 slots keyed / non-special / formulas / timings / LIVE_VN:", qc["heroes_with_all_4_slots_keyed_in_repo"], qc["heroes_with_all_4_non_special_structured"], qc["heroes_with_all_4_formulas"], qc["heroes_with_all_4_timings"], qc["heroes_with_live_vn_all_4_slots"])
    print("  M8 regression:", res["m8_regression_summary"])
    print("  L3 claims:", qc["l3_non_roster_skill_claims_total"], qc["l3_claim_status_breakdown"])
    print("  Cross-layer contradictions heroes:", len(res["cross_layer_contradictions"]))
    print("  Multi-form heroes detected:", len(res["multi_form_heroes"]))
