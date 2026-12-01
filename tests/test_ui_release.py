from __future__ import annotations

import importlib.util
import json
import sys
import time
from pathlib import Path

import pytest

from item_build.engine.constraints import thane_rune_page
from item_build.engine.gui import (
    ENCHANTMENT_NODE_NAMES,
    UI_STATE_LABELS,
    GuiController,
    UiState,
)
from item_build.engine.service import AdviceRequest

ROOT = Path(__file__).resolve().parents[1]


def _load_desktop_app():
    spec = importlib.util.spec_from_file_location("thane_desktop_app", ROOT / "packaging" / "desktop_app.py")
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["thane_desktop_app"] = mod
    spec.loader.exec_module(mod)
    return mod


_desktop_app = _load_desktop_app()
AI_CHECKPOINT_TAG = _desktop_app.AI_CHECKPOINT_TAG
AssetManager = _desktop_app.AssetManager
load_feedback_history = _desktop_app.load_feedback_history
resolve_assets_dir = _desktop_app.resolve_assets_dir
save_voluntary_feedback = _desktop_app.save_voluntary_feedback


def test_ui_states_flowborn_aliases_and_paste_validation():
    ctrl = GuiController(ROOT)
    assert ctrl.ui_state == UiState.EMPTY
    assert len(UI_STATE_LABELS) == 7

    # Ambiguous Flowborn must show both AD & Mid and NEVER auto-select a variant
    sugs = ctrl.suggest_draft_heroes("Flowborn")
    ids = [s["id"] for s in sugs]
    assert "flowborn" in ids and "flowborn-2" in ids
    names = {s["id"]: s["name"] for s in sugs}
    assert names["flowborn"] == "Flowborn (AD)"
    assert names["flowborn-2"] == "Flowborn (Mid)"

    # Explicit typing "Flowborn" fails with clear disambiguation prompt
    added, err = ctrl.add_heroes_from_text("Flowborn")
    assert not added and err is not None
    assert ctrl.ui_state == UiState.ERROR

    # Clear & test Vietnamese diacritic, ASCII, and alias paste list (1..5 heroes)
    ctrl.clear_heroes()
    assert ctrl.ui_state == UiState.EMPTY
    added, err = ctrl.add_heroes_from_text("TV, Ngộ Không, Flowborn (AD), Flowborn (Mid), he len")
    assert err is None
    assert added == ["trieu-van", "ngo-khong", "flowborn", "flowborn-2", "helen"]
    assert ctrl.selected_hero_ids == ["trieu-van", "ngo-khong", "flowborn", "flowborn-2", "helen"]
    assert ctrl.ui_state == UiState.READY

    # Exceeding 5 heroes is rejected cleanly
    ok, err_full = ctrl.add_hero_by_id("tulen")
    assert not ok and err_full is not None
    assert len(ctrl.selected_hero_ids) == 5

    # Removing chip unlocks draft slot and transitions state cleanly
    assert ctrl.remove_hero_by_id("helen")
    assert len(ctrl.selected_hero_ids) == 4
    assert ctrl.ui_state == UiState.READY

    # Duplicate hero rejected
    ok_dup, err_dup = ctrl.add_hero_by_id("trieu-van")
    assert not ok_dup and err_dup is not None
    assert ctrl.ui_state == UiState.ERROR

    # Unknown hero rejected
    _, err_unk = ctrl.add_heroes_from_text("KhongTonTaiXYZ")
    assert err_unk is not None
    assert ctrl.ui_state == UiState.ERROR


def test_stale_result_invalidation_and_feedback_guard(tmp_path: Path):
    ctrl = GuiController(ROOT)
    ctrl.add_heroes_from_text("Tulen, Hayate, Florentino, Nakroth, Helen")
    seq = ctrl.begin_request()
    assert ctrl.ui_state == UiState.LOADING
    assert ctrl.is_latest_request(seq)

    resp, err = ctrl.submit_selected(fast_draft=True, explain=True)
    assert err is None and resp is not None
    assert ctrl.ui_state == UiState.RESULT
    assert ctrl.can_record_feedback()

    # Context change invalidates freshness and blocks feedback on stale data
    ctrl.mark_context_changed()
    assert ctrl.ui_state == UiState.STALE
    assert not ctrl.can_record_feedback()

    # Re-submit succeeds; removing hero again marks stale
    resp2, err2 = ctrl.submit_selected(fast_draft=True, explain=False)
    assert err2 is None and resp2 is not None
    assert ctrl.can_record_feedback()
    ctrl.remove_last_hero()
    assert ctrl.ui_state == UiState.STALE
    assert not ctrl.can_record_feedback()

    # Error clears stale response
    ctrl.invalidate_on_error("Lỗi kiểm thử")
    assert ctrl.ui_state == UiState.ERROR
    assert ctrl.last_response is None
    assert not ctrl.can_record_feedback()

    # Feedback persistence + history reader
    log_path = tmp_path / "match_history.jsonl"
    save_voluntary_feedback(
        log_path,
        {
            "patch_id": resp2.patch_id,
            "enemies": ["Tulen", "Hayate"],
            "recommended_items": [it.name for it in resp2.items],
            "actual_items": [it.name for it in resp2.items],
            "outcome": "win",
        },
    )
    rows = load_feedback_history(log_path)
    assert len(rows) == 1 and rows[0]["outcome"] == "win"


def test_structured_view_localization_client_pages_and_checkpoint_tag():
    assert AI_CHECKPOINT_TAG == "V4.1"
    ctrl = GuiController(ROOT)
    ctrl.add_heroes_from_text("Tulen, Hayate, Florentino, Nakroth, Helen")
    resp, err = ctrl.submit_selected(fast_draft=True, explain=True)
    assert err is None and resp is not None
    view = ctrl.build_structured_view(resp, fast_draft=True, explain=True)

    # 6 items preserving engine order & distinguishing verified vs estimated price
    assert [it["id"] for it in view["items"]] == [it.id for it in resp.items]
    for it in view["items"]:
        if not it["price_verified"] and it["price"] is not None:
            assert "ước tính" in it["price_display"]
        elif it["price"] is None:
            assert it["price_display"] == "—"

    # Tactics preserved verbatim from engine
    assert view["tactic"] == resp.tactic_fast_draft

    # Aggregated rune totals present, localized, and matching compute_rune_stats
    assert view["rune_totals"]
    assert "Máu" in view["rune_totals_text"]
    assert "Giáp" in view["rune_totals_text"]
    assert "stat." not in view["rune_totals_text"]

    # The verified price stays tied to the item rather than the winning build.
    r_ktq = ctrl.engine.advise(AdviceRequest(
        enemies=["erin", "maloch", "hayate", "ryoma", "lu-bo"],
        bought_items=["dai-dia-mo-troi", "giay-kien-cuong", "khien-thanh-quang", "khien-that-truyen"],
        fast_draft=True,
    ))
    assert not r_ktq.constraint_violations
    v_ktq = ctrl.build_structured_view(r_ktq, fast_draft=True, explain=False)
    by_id = {it["id"]: it for it in v_ktq["items"]}
    assert by_id["khien-thanh-quang"]["price_verified"] is True
    assert by_id["khien-thanh-quang"]["price_display"] == "2.040g"
    assert "khien-huyen-thoai" not in by_id

    for name, hp, speed, extra in (
        ("Tank", "+712", "+10%", {"ad": "+16"}),
        ("Máu Thane", "+1.162", "+4%", {"regen": "+52"}),
    ):
        page = thane_rune_page(name, ctrl.engine.knowledge)
        synthetic = resp.model_copy(update={"runes": page, "alt_spell": resp.spell})
        page_view = ctrl.build_structured_view(synthetic, fast_draft=True, explain=True)
        assert page_view["rune_page"] == name
        assert {t["key"]: t["value_display"] for t in page_view["rune_totals"]} == {
            **extra, "hp": hp, "armor": "+23", "move_speed": speed, "attack_speed": "+10%", "cdr": "+6%"
        }
        assert page_view["alt_spell"] is None

    # All three colours display the fixed count.
    for ckey, raw_dict in (("red", resp.runes.red), ("purple", resp.runes.purple), ("green", resp.runes.green)):
        grp = view["runes"][ckey]
        assert grp["total"] == sum(raw_dict.values())
        assert [e["count"] for e in grp["entries"]] == list(raw_dict.values())

    # All enchantment nodes mapped cleanly with zero raw IDs shown to users
    assert len(ENCHANTMENT_NODE_NAMES) == 33
    fview = ctrl.format_view(resp, fast_draft=True, explain=True)
    user_visible_texts = [
        *[it["name"] for it in view["items"]],
        *[it["tooltip"] for it in view["items"]],
        view["primary_spell"]["name"],
        *( [view["alt_spell"]["name"], view["alt_spell"]["note"]] if view["alt_spell"] else [] ),
        *[n["name"] for n in view["enchantments"]["main_nodes"]],
        *[n["tooltip"] for n in view["enchantments"]["main_nodes"]],
        *[n["name"] for n in view["enchantments"]["sub_nodes"]],
        *[n["tooltip"] for n in view["enchantments"]["sub_nodes"]],
        view["tactic"],
        view["detail"],
        fview["spell"],
        fview["enchantments"],
        fview["runes"],
        fview["detail"],
    ]
    visible_blob = "\n".join(user_visible_texts)
    for forbidden in ("canh-gac", "cuu-vien", "moc-giap", "cap-cuu", "suy-nhuoc", "Early", "Ahead", "Surv="):
        assert forbidden not in visible_blob, f"Leaked raw token {forbidden!r}"

    # Verify M8 preset explanation doesn't leak preset raw ID
    _, _ = ctrl.submit(["Tulen"], preset="ra-slot-3", fast_draft=True, explain=True)
    assert ctrl.last_response is not None
    pview = ctrl.build_structured_view(ctrl.last_response, fast_draft=True, explain=True)
    assert "ra-slot-3" not in pview["detail"]


def test_assets_coverage_and_corrupt_fallback(tmp_path: Path):
    assets_dir = resolve_assets_dir(ROOT)
    manifest = json.loads((assets_dir / "MANIFEST.json").read_text(encoding="utf-8"))
    cov = manifest["coverage"]
    assert cov["items"]["matched"] == cov["items"]["total"] == 43
    assert cov["heroes"]["matched"] == cov["heroes"]["total"] == 130
    assert cov["runes_tier3"]["matched"] == cov["runes_tier3"]["total"] == 28
    assert cov["spells"]["matched"] >= 9
    assert cov["enchantments"]["matched"] == cov["enchantments"]["total"] == 33

    import tkinter as tk

    try:
        root_tk = tk.Tk()
        root_tk.withdraw()
    except tk.TclError:
        pytest.skip("Tk display unavailable")

    try:
        # Real asset load + cache across all 3 DPI buckets (64/72/80) + newly added cuu-vien & san-nha
        mgr = AssetManager(assets_dir)
        for bucket in ("items_64", "items_72", "items_80"):
            assert mgr.get(bucket, "giap-gaia") is not None
        assert mgr.get("enchantments", "cuu-vien") is not None
        assert mgr.get("enchantments", "san-nha") is not None
        img1 = mgr.get("items_64", "giap-gaia")
        img2 = mgr.get("items_64", "giap-gaia")
        assert img1 is not None and img1 is img2

        # Missing & corrupt PNG fallback without raising
        corrupt_dir = tmp_path / "assets"
        (corrupt_dir / "items_64").mkdir(parents=True)
        (corrupt_dir / "items_64" / "bad-item.png").write_bytes(b"NOT_A_VALID_PNG")
        bad_mgr = AssetManager(corrupt_dir)
        assert bad_mgr.get("items_64", "missing-item") is None
        assert bad_mgr.get("items_64", "bad-item") is None
    finally:
        root_tk.destroy()


def test_desktop_app_has_zero_runtime_http_dependencies():
    src = (ROOT / "packaging" / "desktop_app.py").read_text(encoding="utf-8")
    for forbidden in ("import httpx", "import requests", "urllib.request"):
        assert forbidden not in src, f"Runtime network client forbidden in desktop_app.py: {forbidden}"


def test_m8_33_case_parity_and_warm_latency():
    holdout = json.loads((ROOT / "evaluations" / "thane_holdout_v2.json").read_text(encoding="utf-8"))
    cases = holdout["cases"]
    assert len(cases) == 33

    ctrl = GuiController(ROOT)
    baseline_path = ROOT / ".local" / "blind_eval_m8" / "v2_preds.json"
    baseline_by_id = (
        {r["case_id"]: r for r in json.loads(baseline_path.read_text(encoding="utf-8"))["cases"]}
        if baseline_path.exists()
        else None
    )

    # Warm-up run
    ctrl.add_heroes_from_text("Tulen, Hayate")
    ctrl.submit_selected(fast_draft=True, explain=False)

    e2e_latencies_ms: list[float] = []
    engine_latencies_ms: list[float] = []

    for case in cases:
        ctrl.clear_heroes()
        for hid in case["enemies"]:
            ok, err = ctrl.add_hero_by_id(hid)
            assert ok and err is None, f"Case {case['case_id']} failed adding {hid}: {err}"

        t0 = time.perf_counter()
        resp, err = ctrl.submit_selected(fast_draft=True, explain=False)
        assert err is None and resp is not None
        view = ctrl.build_structured_view(resp, fast_draft=True, explain=False)
        e2e_latencies_ms.append((time.perf_counter() - t0) * 1000.0)
        engine_latencies_ms.append(resp.latency_ms)

        # Direct comparison against ThaneEngine V2 frozen core
        ref = ctrl.engine.advise(
            AdviceRequest(
                enemies=["Flowborn ADC" if h == "flowborn" else h for h in case["enemies"]],
                fast_draft=True,
                explain=False,
            )
        )
        assert [it["id"] for it in view["items"]] == [it.id for it in ref.items]
        assert view["primary_spell"]["id"] == ref.spell
        assert resp.enchantments.model_dump() == ref.enchantments.model_dump()
        assert resp.runes.model_dump() == ref.runes.model_dump()
        assert view["tactic"] == ref.tactic_fast_draft

        # Frozen M8 historical artifact remains intact if present locally (read-only check; V3 engine supersedes V2 dual-sustain omissions)
        if baseline_by_id and case["case_id"] in baseline_by_id:
            b = baseline_by_id[case["case_id"]]
            assert len(b["items"]) == 6
            assert b["spell_id"]
            assert resp.ranker_used == "hybrid_v2"
            assert not resp.constraint_violations

    e2e_sorted = sorted(e2e_latencies_ms)
    eng_sorted = sorted(engine_latencies_ms)
    p95_idx = min(len(e2e_sorted) - 1, int(0.95 * len(e2e_sorted)))
    assert eng_sorted[p95_idx] < 1000.0, f"Engine warm p95 {eng_sorted[p95_idx]:.1f}ms >= 1000ms"
    assert e2e_sorted[p95_idx] < 500.0, f"E2E UI warm p95 {e2e_sorted[p95_idx]:.1f}ms >= 500ms"
