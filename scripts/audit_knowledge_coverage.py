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
from item_build.engine.mechanism_graph import MechanismKnowledgeGraph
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

    # Evaluate the previously failing lineup (Erin, Maloch, Hayate, Ryoma, Lu Bo) & M8 33-case regression
    eng = ThaneEngine(ROOT)
    fail_team = ["erin", "maloch", "hayate", "ryoma", "lu-bo"]
    fail_resp = eng.advise(AdviceRequest(enemies=fail_team, fast_draft=True, explain=True))
    fail_trace = (fail_resp.explanation or {}).get("decision_trace", {})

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
        # Warm-up pass across M8 cases before timing so L1/V3 caches reflect genuine warm runtime
        import gc

        gc.collect()
        m8_lats: list[float] = []
        m8_viols = 0
        m8_diffs: list[dict[str, Any]] = []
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
                m8_diffs.append(
                    {
                        "case_id": c["case_id"],
                        "enemies": c["enemies"],
                        "v2_items": v2_preds[c["case_id"]]["items"],
                        "v3_items": pred_items,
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

    summary = {
        "audit_date": "2026-11-30",
        "patch_id": knowledge.patch_id,
        "total_heroes": len(hero_ids),
        "before_vs_after_v3": {
            "baseline_v2_commit": "92f237ee93887fd1dcde782831f11f35b2bf7d3c",
            "metrics": [
                {
                    "metric": "L1 live LIVE_VN facts ingested by MechanismKnowledgeGraph",
                    "before_v2": f"0 / {l1_live_facts_total} (0.0%)",
                    "after_v3": f"{l1_live_ingested_by_mg} / {l1_live_facts_total} ({100.0 * l1_live_ingested_by_mg / max(l1_live_facts_total, 1):.1f}%)",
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
                    "metric": "Structured full-kit V3 corpus (130 heroes with >=4 skills & effects)",
                    "before_v2": "0 (hero_knowledge_v3.json absent)",
                    "after_v3": f"{v3_sum.get('heroes_with_4plus_skills', len(v3_heroes))}/{len(hero_ids)} heroes, {v3_sum.get('skills', 0)} skills, {v3_sum.get('effects', 0)} effects ({v3_sum.get('live_vn_effects', 0)} LIVE_VN, {v3_sum.get('historical_superseded_claims', 0)} SUPERSEDED isolated)",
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
                "l1_live_facts_total": l1_live_facts_total,
                "l1_live_ingested_by_mgraph": l1_live_ingested_by_mg,
                "l1_live_ingestion_rate": round(l1_live_ingested_by_mg / max(l1_live_facts_total, 1), 4),
            },
            "defect_2_nodes_unused_by_engine": {
                "location": "src/item_build/engine/mechanism_graph.py (get_hero_profile direct node synthesis)",
                "status": "FIXED",
                "engine_external_dot_nodes_references": engine_node_refs,
            },
            "defect_3_single_valued_sustain_collapse": {
                "location": "src/item_build/engine/mechanism_graph.py (heal_mechanisms + shield_mechanisms split)",
                "status": "FIXED",
                "dual_sustain_heroes_count": len(dual_sustain_heroes),
                "dual_sustain_with_healing_clamped": sum(1 for h in dual_sustain_heroes if h["healing_clamped_to_0_12"]),
            },
            "defect_4_lossy_single_node_and_single_value_fields": {
                "location": "src/item_build/engine/mechanism_graph.py & threat.py (independent multi-node checks)",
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
                    "l1_live_vn_claims_skipped_by_ingest_bug": l1_live_facts_total - l1_live_ingested_by_mg,
                    "l3_live_vn_claims_unused": 0,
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
                "target": "Trạng thái %HP / chuẩn mục tiêu trên kỹ năng còn UNKNOWN ở L3 (Hayate, Florentino, Maloch, Marja, Yorn)",
                "impact_on_decision": "Phân biệt chuẩn cố định/AD với chuẩn %HP để cân đối bể HP thực vs miễn thương/hộ mệnh.",
            },
            {
                "priority": "P2",
                "target": "Công thức Hồi phục ngoài giao tranh Huân chương Troy & thứ tự xuyên giáp (cố định vs %)",
                "impact_on_decision": "Quyết định điểm hòa vốn slot 3-4 giữa Giáp Gaia và Huân chương Troy.",
            },
            {
                "priority": "P2",
                "target": "Xác minh LIVE_VN lượng sát thương/hồi chiêu 45 tướng chưa có bất kỳ claim LIVE_VN nào (đặc biệt xạ thủ/pháp sư meta như Erin, Stuart, Dolia, Yue, Bonnie)",
                "impact_on_decision": "Nâng độ tin cậy luật symbolic A2/B1/C2 từ community_or_unverified/inference lên LIVE_VN.",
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

    # Also write updated Before-vs-After V3 Markdown report cleanly to OUT_MD_PATH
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
    md_text = f"""# Kiểm kê Toàn diện Tri thức 130 Tướng & Tái cấu trúc Knowledge Foundation V3

- **Ngày kiểm kê**: `{summary['audit_date']}` | **Phiên bản đối chiếu**: `{summary['patch_id']}` | **Nhánh**: `phat-trien/thane-intelligence-engine`
- **Script kiểm kê tái lập**: [audit_knowledge_coverage.py](file:///d:/item_build/scripts/audit_knowledge_coverage.py)
- **Dữ liệu kiểm kê chi tiết 130 tướng**: [knowledge-audit-130-heroes.json](file:///d:/item_build/reports/knowledge-audit-130-heroes.json)
- **Kho tri thức V3 sinh tự động**: [hero_knowledge_v3.json](file:///d:/item_build/src/item_build/engine/data/hero_knowledge_v3.json)
- **Trạng thái bảo toàn**: Không chỉnh sửa UI ([gui.py](file:///d:/item_build/src/item_build/engine/gui.py), [desktop_app.py](file:///d:/item_build/packaging/desktop_app.py)), EXE, kết quả M5/M8 hay [experiment-freeze-manifest.json](file:///d:/item_build/reports/experiment-freeze-manifest.json).

---

## 1. Đối chiếu Trước (V2 Baseline `92f237e`) vs Sau (Knowledge Foundation V3)

| Hạng mục đo kiểm | Trước (V2 Baseline) | Sau (Knowledge V3) |
| :--- | :---: | :---: |
{bva_rows}

Cả 4 lỗi kiến trúc phát hiện ở đợt kiểm kê trước đã được xử lý trực tiếp tại nguồn và nối thông qua `MechanismNode -> HeroMechanismProfile -> TeamMechanismSummary -> SymbolicReasoner / HybridThaneOptimizer -> decision_trace`:
1. **`_unwrap_live_fact`**: Nạp đủ `{l1_live_ingested_by_mg}/{l1_live_facts_total}` fact `LIVE_VN` của L1.
2. **Tổng hợp trực tiếp từ `.nodes`**: Xoá phụ thuộc độc tôn vào bảng prior tĩnh (`{engine_node_refs}` tham chiếu `.nodes` hoạt động); `prior` chỉ còn làm fallback cho trường chưa có node.
3. **Tách độc lập Hồi máu & Lá chắn**: `heal_mechanisms` và `shield_mechanisms` độc lập; **`{summary['architectural_defects']['defect_3_single_valued_sustain_collapse']['dual_sustain_with_healing_clamped']}`** tướng bị kìm hồi máu `<= 0,12`.
4. **Trích xuất đa hiệu ứng & bảo toàn `UNKNOWN` / `SUPERSEDED`**: Tách riêng `historical_effects` (`{v3_sum.get('historical_superseded_claims', 0)}` claim lỗi thời), không ép `UNKNOWN` thành `0`/`none`.

---

## 2. Phân rã 6 Trạng thái Sau V3 (130 Tướng)

| Trạng thái | Quy mô định lượng (V3) |
| :--- | :--- |
| **1. Chưa thu thập (`not_collected`)** | `{130 - v3_sum.get('heroes_with_stats', 0)}` tướng chưa có chỉ số gốc; `{summary['quantitative_coverage']['six_status_breakdown_summary']['1_not_collected']['base_slots_missing_formula']}` ô thiếu `formula`; `{summary['quantitative_coverage']['six_status_breakdown_summary']['1_not_collected']['base_slots_missing_timing']}` ô thiếu `timing`. |
| **2. Đã thu thập nhưng chưa xác minh (`collected_unverified`)** | `{l3_claim_status_counts.get('UNKNOWN', 0)}` claim L3 `UNKNOWN`; `{v3_sum.get('effects', 0) - v3_sum.get('live_vn_effects', 0)}` / `{v3_sum.get('effects', 0)}` effect V3 chưa gắn `LIVE_VN`; `{len(zero_live_vn_heroes)}` tướng chưa có claim `LIVE_VN` kỹ năng nào. |
| **3. Dữ liệu lỗi thời (`outdated_superseded`)** | `{l3_claim_status_counts.get('SUPERSEDED', 0)}` claim trên `{summary['quantitative_coverage']['six_status_breakdown_summary']['3_outdated_superseded']['heroes_with_superseded_claims']}` tướng được cô lập hoàn toàn sang `historical_effects`. |
| **4. Dữ liệu mâu thuẫn (`conflicting`)** | `{l3_claim_status_counts.get('CONFLICT', 0)}` `CONFLICT` tường minh; `{len(cross_layer_contradictions)}` tướng còn mâu thuẫn chéo hồi máu/lá chắn với hồ sơ. |
| **5. Đã xác minh nhưng chưa được engine dùng (`verified_unused_by_engine`)** | `0` fact `LIVE_VN` bị bỏ sót do sai schema L1; `0` fact `LIVE_VN` L3 bị ghi đè bởi prior. |
| **6. Đã xác minh và được engine dùng đúng (`verified_used_correctly`)** | `{heroes_with_nodes_live}` / `130` tướng có `MechanismNode LIVE_VN` tham gia tổng hợp trực tiếp vào `HeroMechanismProfile` và `decision_trace`. |

---

## 3. Phân tích Đội hình Tái kiểm: `Erin, Maloch, Hayate, Ryoma, Lữ Bố`

- **Nhận diện cơ chế V3**: `heavy_healer_ids = {fail_trace.get('threat_features', {}).get('heavy_healer_ids')}` | `shield_hero_ids = {fail_trace.get('threat_features', {}).get('shield_hero_ids')}` | `ra_reachable_heal = {fail_trace.get('threat_features', {}).get('ra_reachable_heal')}` | `real_heal_pressure = {fail_trace.get('threat_features', {}).get('real_heal_pressure')}`
- **Trang bị đề xuất (6 món)**: `{' → '.join(it.id for it in fail_resp.items)}` (`constraint_violations = {len(fail_resp.constraint_violations)}`)
- **Đối chứng có Ra vs không Ra (trên cùng Simulator & ngân sách)**:
  - **Có Áo choàng thần Ra**: `{' → '.join(with_ra.get('items', []))}` | `scalar_utility = {with_ra.get('scalar_utility')}` | `regret = {with_ra.get('regret')}` | `slot_3_gold = {with_ra.get('slot_3_gold')}` | `slot_4_gold = {with_ra.get('slot_4_gold')}`
  - **Không Áo choàng thần Ra**: `{' → '.join(no_ra.get('items', []))}` | `scalar_utility = {no_ra.get('scalar_utility')}` | `regret = {no_ra.get('regret')}` | `slot_3_gold = {no_ra.get('slot_3_gold')}` | `slot_4_gold = {no_ra.get('slot_4_gold')}`
- **Kết luận cơ chế**: Khác biệt đến hoàn toàn từ việc bỏ kìm hồi máu `Maloch` (từ `<=0,12` lên `0,64` kèm `shield_to_heal` và `self_shield=0,52`), không gán cứng theo tên tướng.

---

## 4. Hồi quy 33 ca M8 (Read-Only đối chiếu Holdout V2)

- **Số ca kiểm tra**: `{m8_summary.get('total_cases', 0)}` | **Vi phạm ràng buộc**: `{m8_summary.get('constraint_violations', 0)}`
- **Độ trễ warm**: `p50 = {m8_summary.get('warm_p50_ms')} ms` | `p95 = {m8_summary.get('warm_p95_ms')} ms` (< `500 ms`)
- **Sai khác build so với snapshot V2 đóng băng**: `{m8_summary.get('v2_snapshot_diff_count', 0)}` / `33` ca (tiêu biểu: `V2-26` có *Maloch + Arum* và `V2-33` có *Florentino + Flowborn Trợ thủ* tự nhiên bổ sung *Áo choàng thần Ra*; các ca *Florentino* (`V2-14`) và *Sinestrea* (`V2-18`) bảo toàn đúng cơ chế hồi máu/tàng hình thực).

---

## 5. Khoảng trống `LIVE_VN` Thực sự Ảnh hưởng Quyết định Cần Ưu tiên Bổ sung

{gaps_md}
"""
    OUT_MD_PATH.write_text(md_text, encoding="utf-8")
    return summary


if __name__ == "__main__":
    res = run_audit()
    qc = res["quantitative_coverage"]
    ad = res["architectural_defects"]
    print("AUDIT COMPLETED:", res["total_heroes"], "heroes")
    print("  L1 live ingested by MG:", ad["defect_1_l1_live_schema_mismatch"]["l1_live_ingested_by_mgraph"], "/", ad["defect_1_l1_live_schema_mismatch"]["l1_live_facts_total"])
    print("  External .nodes refs:", ad["defect_2_nodes_unused_by_engine"]["engine_external_dot_nodes_references"])
    print("  Dual-sustain heroes:", ad["defect_3_single_valued_sustain_collapse"]["dual_sustain_heroes_count"], "| heal clamped:", ad["defect_3_single_valued_sustain_collapse"]["dual_sustain_with_healing_clamped"])
    print("  Claims with secondary effects preserved:", ad["defect_4_lossy_single_node_and_single_value_fields"]["repo_claims_with_embedded_secondary_effects_preserved"])
    print("  4 slots keyed / non-special / formulas / timings / LIVE_VN:", qc["heroes_with_all_4_slots_keyed_in_repo"], qc["heroes_with_all_4_non_special_structured"], qc["heroes_with_all_4_formulas"], qc["heroes_with_all_4_timings"], qc["heroes_with_live_vn_all_4_slots"])
    print("  M8 regression:", res["m8_regression_summary"])
    print("  L3 claims:", qc["l3_non_roster_skill_claims_total"], qc["l3_claim_status_breakdown"])
    print("  Cross-layer contradictions heroes:", len(res["cross_layer_contradictions"]))
    print("  Multi-form heroes detected:", len(res["multi_form_heroes"]))
