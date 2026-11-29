from __future__ import annotations

import argparse
import ctypes
import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from item_build.engine.gui import GuiController
from item_build.engine.optimizer import SAVED_PRESETS

PARITY_TEST_LINEUPS: tuple[tuple[str, list[str]], ...] = (
    ("mixed_meta", ["tulen", "hayate", "florentino", "nakroth", "helen"]),
    ("heavy_ap", ["krixi", "raz", "liliana", "tulen", "alice"]),
    ("heavy_ad_dps", ["hayate", "capheny", "omen", "aoi", "lumburr"]),
    ("partial_3_heroes", ["florentino", "tulen", "hayate"]),
)

ITEM_COLOR_HEX: dict[str, tuple[str, str]] = {
    "do": ("#E53935", "#991B1B"),
    "lam": ("#1E88E5", "#0D47A1"),
    "luc": ("#22C55E", "#166534"),
    "xanh-ngoc": ("#14B8A6", "#0F766E"),
    "vang": ("#FACC15", "#A16207"),
    "cam": ("#FB923C", "#C2410C"),
    "tim": ("#A855F7", "#6B21A8"),
    "hong": ("#EC4899", "#9D174D"),
    "xam": ("#9CA3AF", "#4B5563"),
    "🔴": ("#E53935", "#991B1B"),
    "🔵": ("#1E88E5", "#0D47A1"),
    "🟢": ("#22C55E", "#166534"),
    "🟡": ("#FACC15", "#A16207"),
    "🟠": ("#FB923C", "#C2410C"),
    "🟣": ("#A855F7", "#6B21A8"),
    "⚪": ("#D1D5DB", "#4B5563"),
}


def resolve_item_hex(controller: GuiController, item_id: str, dot: str) -> tuple[str, str]:
    """Resolve (fill_hex, outline_hex) without using Unicode color emojis."""
    shortlist = controller.engine.knowledge.thane_pack.get("shortlist", {})
    icon_color = shortlist.get(item_id, {}).get("icon_reference", {}).get("color")
    if isinstance(icon_color, str) and icon_color in ITEM_COLOR_HEX:
        return ITEM_COLOR_HEX[icon_color]
    return ITEM_COLOR_HEX.get(dot, ("#D1D5DB", "#4B5563"))


def resolve_bundle_root() -> Path:
    """Resolve packaged data root cleanly both inside PyInstaller EXE and from source."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS).resolve()
    return Path(__file__).resolve().parents[1]


def resolve_feedback_log_path(bundle_root: Path) -> Path:
    """Return durable JSONL path outside temporary _MEIPASS when running packaged EXE."""
    if getattr(sys, "frozen", False):
        local_app = os.environ.get("LOCALAPPDATA")
        base_dir = Path(local_app) / "ThaneIntelligenceEngine" if local_app else Path.home() / ".thane_intelligence_engine"
        return base_dir / "match_history.jsonl"
    return bundle_root / ".local" / "match_history.jsonl"


def save_voluntary_feedback(log_path: Path, payload: dict[str, Any]) -> Path:
    """Append voluntary post-match observation without altering optimizer weights or rules."""
    log_path.parent.mkdir(parents=True, exist_ok=True)
    record = {
        "timestamp_utc": datetime.now(UTC).isoformat(),
        "patch_id": payload.get("patch_id", ""),
        "enemies": list(payload.get("enemies") or []),
        "recommended_items": list(payload.get("recommended_items") or []),
        "actual_items": list(payload.get("actual_items") or []),
        "outcome": payload.get("outcome", "win"),
        "weak_phase": payload.get("weak_phase", "none"),
        "hardest_enemy": str(payload.get("hardest_enemy") or "").strip(),
        "unsuitable_item": str(payload.get("unsuitable_item") or "").strip(),
        "notes": str(payload.get("notes") or "").strip(),
        "auto_tune_enabled": False,
    }
    with log_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")
    return log_path


def _set_windows_app_id() -> None:
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            "Minhlike.ThaneIntelligenceEngine.Beta.1.0"
        )
    except Exception:
        pass


def run_parity_export(bundle_root: Path, out_path: Path) -> int:
    """Run Pure Optimizer via GuiController offline on fixed lineups and write parity JSON."""
    controller = GuiController(bundle_root)
    results: list[dict[str, Any]] = []
    for name, heroes in PARITY_TEST_LINEUPS:
        resp, err = controller.submit(", ".join(heroes), fast_draft=True, explain=False)
        if err or resp is None:
            raise RuntimeError(f"Parity check failed on {name}: {err}")
        results.append(
            {
                "case": name,
                "patch_id": resp.patch_id,
                "ranker_used": resp.ranker_used,
                "enemies": [e["id"] for e in resp.enemies],
                "items": [{"slot": it.slot, "id": it.id, "dot": it.dot, "name": it.name} for it in resp.items],
                "spell": resp.spell,
                "enchantments": resp.enchantments.model_dump(),
                "runes": resp.runes.model_dump(),
                "tactic_fast_draft": resp.tactic_fast_draft,
                "tactic_word_count": len(resp.tactic_fast_draft.split()),
                "constraint_violations": resp.constraint_violations,
            }
        )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps({"results": results}, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


def launch_beta_desktop(bundle_root: Path, *, initial_query: str | None = None) -> int:
    """Launch standalone Vietnamese Desktop GUI (Beta v1.0, offline, Pure Optimizer default)."""
    import tkinter as tk
    from tkinter import ttk

    _set_windows_app_id()
    controller = GuiController(bundle_root)

    win = tk.Tk()
    win.title("Thane Intelligence Engine v1.0 Beta — Thane SP (Offline)")
    win.geometry("800x740")
    win.minsize(680, 600)

    ico_path = bundle_root / "packaging" / "thane_icon.ico"
    if ico_path.exists():
        try:
            win.iconbitmap(default=str(ico_path))
        except Exception:
            pass

    frame_bg = ttk.Style().lookup("TFrame", "background") or win.cget("bg")

    main = ttk.Frame(win, padding=12)
    main.pack(fill=tk.BOTH, expand=True)

    banner = tk.Label(
        main,
        text=(
            "Phiên bản v1.0 Beta (M4.2 Calibrated • Offline) • Mặc định: Pure Optimizer • "
            "Đã hiệu chỉnh từ client VN; chờ phép thử 2 người & đối chứng mù."
        ),
        bg="#fff8e1",
        fg="#6d4c00",
        relief=tk.SOLID,
        borderwidth=1,
        padx=8,
        pady=5,
        font=("Segoe UI", 9, "bold"),
        anchor=tk.W,
    )
    banner.pack(fill=tk.X, pady=(0, 8))

    ttk.Label(
        main,
        text="Nhập 1–5 tướng địch (cách nhau dấu phẩy, hỗ trợ có dấu/không dấu/viết tắt như TV, BB, NK):",
    ).pack(anchor=tk.W)

    entry_var = tk.StringVar()
    entry = ttk.Entry(main, textvariable=entry_var, font=("Segoe UI", 11))
    entry.pack(fill=tk.X, pady=(4, 2))
    entry.focus_set()

    sug_list = tk.Listbox(main, height=5, font=("Segoe UI", 10))
    sug_items: list[tuple[str, str]] = []

    ctrl_row = ttk.Frame(main)
    ctrl_row.pack(fill=tk.X, pady=6)

    fast_var = tk.BooleanVar(value=True)
    explain_var = tk.BooleanVar(value=False)
    ttk.Checkbutton(ctrl_row, text="Fast Draft (<=50 từ)", variable=fast_var).pack(side=tk.LEFT, padx=(0, 10))
    ttk.Checkbutton(ctrl_row, text="Giải thích chi tiết", variable=explain_var).pack(side=tk.LEFT, padx=(0, 12))

    ctx_frame = ttk.LabelFrame(main, text="Ngữ cảnh tùy chọn (không bắt buộc)", padding=6)
    ctx_frame.pack(fill=tk.X, pady=(2, 6))
    ttk.Label(ctx_frame, text="Vượt trội:").grid(row=0, column=0, sticky=tk.W)
    fed_var = tk.StringVar()
    ttk.Entry(ctx_frame, textvariable=fed_var, width=18).grid(row=0, column=1, padx=(4, 10))

    ttk.Label(ctx_frame, text="Giai đoạn:").grid(row=0, column=2, sticky=tk.W)
    phase_var = tk.StringVar(value="")
    ttk.Combobox(ctx_frame, textvariable=phase_var, values=("", "early", "mid", "late"), width=8, state="readonly").grid(
        row=0, column=3, padx=(4, 10)
    )

    ttk.Label(ctx_frame, text="Thế trận:").grid(row=0, column=4, sticky=tk.W)
    state_var = tk.StringVar(value="")
    ttk.Combobox(
        ctx_frame, textvariable=state_var, values=("", "ahead", "even", "behind"), width=8, state="readonly"
    ).grid(row=0, column=5, padx=(4, 10))

    ttk.Label(ctx_frame, text="Vàng:").grid(row=0, column=6, sticky=tk.W)
    gold_var = tk.StringVar()
    ttk.Entry(ctx_frame, textvariable=gold_var, width=8).grid(row=0, column=7, padx=4)

    preset_row = ttk.Frame(main)
    preset_row.pack(fill=tk.X, pady=(0, 6))
    ttk.Label(preset_row, text="Cấu hình lưu sẵn:").pack(side=tk.LEFT, padx=(0, 6))

    status_var = tk.StringVar(value="Sẵn sàng (Offline • Pure Optimizer). Nhập tướng địch và nhấn Enter.")
    status_lbl = ttk.Label(main, textvariable=status_var, foreground="#1f4e79", font=("Segoe UI", 10, "bold"))
    status_lbl.pack(anchor=tk.W, pady=(2, 4))

    build_frame = ttk.LabelFrame(main, text="TRANG BỊ THEO THỨ TỰ MUA (MÀU NHẬN DIỆN 16 PX)", padding=6)
    build_frame.pack(fill=tk.X, pady=(0, 6))
    empty_build_lbl = ttk.Label(build_frame, text="Chưa có khuyến nghị. Nhập đội hình địch và nhấn Enter.", foreground="#555555")
    empty_build_lbl.pack(anchor=tk.W)

    output_box = tk.Text(main, wrap=tk.WORD, font=("Segoe UI", 10), height=14, state=tk.DISABLED)
    output_box.pack(fill=tk.BOTH, expand=True)

    def _clear_results(message: str = "Chưa có khuyến nghị hợp lệ.") -> None:
        controller.last_response = None
        for child in build_frame.winfo_children():
            child.destroy()
        ttk.Label(build_frame, text=message, foreground="#666666").pack(anchor=tk.W)
        output_box.configure(state=tk.NORMAL)
        output_box.delete("1.0", tk.END)
        output_box.configure(state=tk.DISABLED)

    def _render(preset_id: str | None = None) -> None:
        resp, err = controller.submit(
            entry_var.get(),
            fast_draft=fast_var.get(),
            explain=explain_var.get() or (not fast_var.get()),
            fed_text=fed_var.get(),
            game_phase=phase_var.get() or None,
            match_state=state_var.get() or None,
            current_gold=gold_var.get(),
            preset=preset_id,
        )
        if err or resp is None:
            _clear_results("Dữ liệu nhập không hợp lệ — đã xóa kết quả cũ.")
            status_lbl.configure(foreground="#b00020")
            status_var.set(f"Lỗi: {err}")
            return

        for child in build_frame.winfo_children():
            child.destroy()

        for it in resp.items:
            row = tk.Frame(build_frame, bg=frame_bg)
            row.pack(fill=tk.X, pady=1)
            fill_hex, outline_hex = resolve_item_hex(controller, it.id, it.dot)
            dot_canvas = tk.Canvas(row, width=20, height=20, highlightthickness=0, bd=0, bg=frame_bg)
            dot_canvas.pack(side=tk.LEFT, padx=(2, 8))
            dot_canvas.create_oval(2, 2, 18, 18, fill=fill_hex, outline=outline_hex, width=1.5)

            price_str = f" ({it.price}g)" if it.price else " (chưa rõ giá)"
            tk.Label(
                row,
                text=f"{it.slot}. {it.name}{price_str}",
                font=("Segoe UI", 10, "bold" if it.slot <= 4 else "normal"),
                bg=frame_bg,
                fg="#111827",
                anchor=tk.W,
            ).pack(side=tk.LEFT, fill=tk.X)

        view = controller.format_view(
            resp, fast_draft=fast_var.get(), explain=explain_var.get() or (not fast_var.get())
        )
        status_lbl.configure(foreground="#1b5e20")
        status_var.set(view["header"])
        body = (
            f"PHÉP BỔ TRỢ: {view['spell']}"
            + f"\n\nPHÙ HIỆU:\n{view['enchantments']}"
            + f"\n\nNGỌC:\n{view['runes']}"
            + f"\n\nCHIẾN THUẬT ({len(view['tactic'].split())} từ):\n{view['tactic']}"
        )
        if view["detail"]:
            body += f"\n\nPHÂN TÍCH:\n{view['detail']}"
        body += "\n\n[Bản Beta v1.0 (M4.2 Calibrated) — chờ dữ liệu 2 người & đối chứng mù]"
        output_box.configure(state=tk.NORMAL)
        output_box.delete("1.0", tk.END)
        output_box.insert("1.0", body)
        output_box.configure(state=tk.DISABLED)

    def _open_feedback_dialog() -> None:
        resp = controller.last_response
        enemies_prefill = [e["name"] for e in resp.enemies] if resp else [x.strip() for x in entry_var.get().split(",") if x.strip()]
        rec_items = [it.name for it in resp.items] if resp else []

        dlg = tk.Toplevel(win)
        dlg.title("Ghi nhận phản hồi sau trận (Tự nguyện)")
        dlg.geometry("540x430")
        dlg.transient(win)
        dlg.grab_set()

        frm = ttk.Frame(dlg, padding=12)
        frm.pack(fill=tk.BOTH, expand=True)

        tk.Label(
            frm,
            text="Chỉ lưu dữ liệu kiểm định cục bộ — không tự động thay đổi thuật toán theo thắng/thua.",
            bg="#eef6ff",
            fg="#1e3a8a",
            relief=tk.SOLID,
            borderwidth=1,
            padx=8,
            pady=4,
            anchor=tk.W,
            font=("Segoe UI", 9, "bold"),
        ).pack(fill=tk.X, pady=(0, 8))

        fb_enemies_var = tk.StringVar(value=", ".join(enemies_prefill))
        fb_rec_var = tk.StringVar(value=", ".join(rec_items))
        fb_actual_var = tk.StringVar(value=", ".join(rec_items))
        fb_outcome_var = tk.StringVar(value="win")
        fb_phase_var = tk.StringVar(value="none")
        fb_hardest_var = tk.StringVar(value="")
        fb_unfit_var = tk.StringVar(value="")
        fb_notes_var = tk.StringVar(value="")

        grid = ttk.Frame(frm)
        grid.pack(fill=tk.BOTH, expand=True)
        grid.columnconfigure(1, weight=1)
        rows_spec = [
            ("Đội hình địch:", ttk.Entry(grid, textvariable=fb_enemies_var)),
            ("Build đề xuất:", ttk.Entry(grid, textvariable=fb_rec_var)),
            ("Build thực tế đã lên:", ttk.Entry(grid, textvariable=fb_actual_var)),
            ("Kết quả trận:", ttk.Combobox(grid, textvariable=fb_outcome_var, values=("win", "loss"), state="readonly")),
            (
                "Giai đoạn thiếu chống chịu:",
                ttk.Combobox(grid, textvariable=fb_phase_var, values=("none", "early", "mid_slot3_4", "late"), state="readonly"),
            ),
            (
                "Tướng địch khó nhất:",
                ttk.Combobox(grid, textvariable=fb_hardest_var, values=("", *enemies_prefill)),
            ),
            (
                "Trang bị chưa phù hợp:",
                ttk.Combobox(grid, textvariable=fb_unfit_var, values=("", *rec_items)),
            ),
            ("Nhận xét tùy chọn:", ttk.Entry(grid, textvariable=fb_notes_var)),
        ]
        for r_idx, (lbl, widget) in enumerate(rows_spec):
            ttk.Label(grid, text=lbl).grid(row=r_idx, column=0, sticky=tk.W, pady=4, padx=(0, 8))
            widget.grid(row=r_idx, column=1, sticky=tk.EW, pady=4)

        def _save_fb() -> None:
            log_path = resolve_feedback_log_path(bundle_root)
            save_voluntary_feedback(
                log_path,
                {
                    "patch_id": controller.engine.knowledge.patch_id,
                    "enemies": [x.strip() for x in fb_enemies_var.get().split(",") if x.strip()],
                    "recommended_items": [x.strip() for x in fb_rec_var.get().split(",") if x.strip()],
                    "actual_items": [x.strip() for x in fb_actual_var.get().split(",") if x.strip()],
                    "outcome": fb_outcome_var.get(),
                    "weak_phase": fb_phase_var.get(),
                    "hardest_enemy": fb_hardest_var.get(),
                    "unsuitable_item": fb_unfit_var.get(),
                    "notes": fb_notes_var.get(),
                },
            )
            status_lbl.configure(foreground="#1b5e20")
            status_var.set(f"Đã lưu phản hồi sau trận vào {log_path.name} (không tự chỉnh thuật toán).")
            dlg.destroy()

        btn_bar = ttk.Frame(frm)
        btn_bar.pack(fill=tk.X, pady=(8, 0))
        ttk.Button(btn_bar, text="Lưu phản hồi", command=_save_fb).pack(side=tk.RIGHT, padx=(6, 0))
        ttk.Button(btn_bar, text="Hủy", command=dlg.destroy).pack(side=tk.RIGHT)

    ttk.Button(ctrl_row, text="Ghi nhận sau trận", command=_open_feedback_dialog).pack(side=tk.RIGHT, padx=(0, 6))
    ttk.Button(ctrl_row, text="Tư vấn (Enter)", command=lambda: _render()).pack(side=tk.RIGHT)
    for pid, label in (
        ("ra-slot-3", "1. Ra slot 3"),
        ("anti-magic-peel", "2. Chống phép & Bảo kê"),
        ("anti-dps-sustain", "3. Chống DPS & Hồi phục"),
    ):
        assert pid in SAVED_PRESETS
        ttk.Button(preset_row, text=label, command=lambda p=pid: _render(p)).pack(side=tk.LEFT, padx=3)

    def _on_key_release(event: Any) -> None:
        if event.keysym in {"Return", "Down", "Up", "Escape", "Tab"}:
            return
        nonlocal sug_items
        sug_items = controller.autocomplete(entry_var.get(), limit=6)
        sug_list.delete(0, tk.END)
        if sug_items:
            for _, hname in sug_items:
                sug_list.insert(tk.END, hname)
            if not sug_list.winfo_ismapped():
                sug_list.pack(fill=tk.X, after=entry, pady=(0, 4))
        elif sug_list.winfo_ismapped():
            sug_list.pack_forget()

    def _pick_suggestion(_event: Any = None) -> str:
        sel = sug_list.curselection()
        idx = sel[0] if sel else 0
        if idx < len(sug_items):
            new_txt = controller.apply_suggestion(entry_var.get(), sug_items[idx][1])
            entry_var.set(new_txt)
            entry.icursor(tk.END)
        sug_list.pack_forget()
        entry.focus_set()
        return "break"

    def _on_enter(_event: Any = None) -> str:
        sug_list.pack_forget()
        _render()
        return "break"

    def _on_down(_event: Any = None) -> str | None:
        if sug_list.winfo_ismapped() and sug_items:
            sug_list.focus_set()
            sug_list.selection_clear(0, tk.END)
            sug_list.selection_set(0)
            return "break"
        return None

    entry.bind("<KeyRelease>", _on_key_release)
    entry.bind("<Return>", _on_enter)
    entry.bind("<Tab>", _pick_suggestion)
    entry.bind("<Down>", _on_down)
    sug_list.bind("<Return>", _pick_suggestion)
    sug_list.bind("<Double-Button-1>", _pick_suggestion)

    if initial_query:
        entry_var.set(initial_query)
        _render()

    win.after(120, lambda: (win.lift(), entry.focus_force()))
    win.mainloop()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Thane Intelligence Engine v1.0 Beta Desktop")
    parser.add_argument("--parity-out", type=Path, default=None, help="Run headless offline parity export to JSON")
    parser.add_argument("--initial-query", type=str, default=None, help="Pre-populate and render query on startup")
    args = parser.parse_args(argv)
    bundle_root = resolve_bundle_root()
    if args.parity_out is not None:
        return run_parity_export(bundle_root, args.parity_out)
    return launch_beta_desktop(bundle_root, initial_query=args.initial_query)


if __name__ == "__main__":
    raise SystemExit(main())
