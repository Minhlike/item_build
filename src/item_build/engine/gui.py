from __future__ import annotations

from pathlib import Path
from typing import Any

from ..retrieval import HeroLookupError
from .optimizer import SAVED_PRESETS
from .service import AdviceRequest, AdviceResponse, ThaneEngine


class GuiController:
    """Headless-testable controller for the Windows Thane SP desktop UI."""

    def __init__(self, root: Path):
        self.engine = ThaneEngine(root)
        self.last_response: AdviceResponse | None = None

    def autocomplete(self, text: str, limit: int = 8) -> list[tuple[str, str]]:
        """Return [(hero_id, hero_name)] suggestions for the active comma-separated token."""
        if "," in text:
            token = text.rsplit(",", 1)[-1].strip()
        else:
            token = text.strip()
        if not token:
            return []
        return self.engine.knowledge.suggest_heroes(token, limit=limit)

    def apply_suggestion(self, current_text: str, hero_name: str) -> str:
        """Replace active token with selected hero name and append ', ' for fast keyboard entry."""
        if "," in current_text:
            prefix = current_text.rsplit(",", 1)[0].rstrip()
            parts = [p.strip() for p in prefix.split(",") if p.strip()]
            parts.append(hero_name)
            return ", ".join(parts) + ", "
        return f"{hero_name}, "

    def submit(
        self,
        enemy_text: str,
        *,
        fast_draft: bool = True,
        explain: bool = False,
        fed_text: str = "",
        game_phase: str | None = None,
        match_state: str | None = None,
        current_gold: str = "",
        preset: str | None = None,
    ) -> tuple[AdviceResponse | None, str | None]:
        gold_val: int | None = None
        if current_gold.strip():
            try:
                gold_val = int(current_gold.strip())
            except ValueError:
                return None, "Ngân sách vàng phải là số nguyên."

        try:
            req = AdviceRequest(
                enemies=enemy_text if not preset else (enemy_text.strip() or ["Thane"]),
                fed_enemies=fed_text.strip() or None,
                game_phase=game_phase if game_phase in {"early", "mid", "late"} else None,  # type: ignore[arg-type]
                match_state=match_state if match_state in {"ahead", "even", "behind"} else None,  # type: ignore[arg-type]
                current_gold=gold_val,
                fast_draft=fast_draft,
                explain=explain,
                preset=preset,
            )
            resp = self.engine.advise(req)
            self.last_response = resp
            return resp, None
        except (HeroLookupError, ValueError) as exc:
            return None, str(exc)

    def format_view(self, resp: AdviceResponse, *, fast_draft: bool, explain: bool) -> dict[str, Any]:
        build_lines = [f"{it.slot}. {it.dot} {it.name}" + (f" ({it.price}g)" if it.price else " (chưa rõ giá)") for it in resp.items]
        ench_main = self.engine.knowledge.enchantments[resp.enchantments.main_branch].name
        ench_s1 = self.engine.knowledge.enchantments[resp.enchantments.sub_branch_1].name
        ench_s2 = self.engine.knowledge.enchantments[resp.enchantments.sub_branch_2].name
        ench_text = (
            f"Chính: {ench_main} [{resp.enchantments.main_tier1} → {resp.enchantments.main_tier2} → {resp.enchantments.main_tier3}]\n"
            f"Phụ: {ench_s1} ({resp.enchantments.sub_node_1}) + {ench_s2} ({resp.enchantments.sub_node_2})"
        )

        def _r(d: dict[str, int]) -> str:
            return ", ".join(f"{c}x {self.engine.knowledge.runes[k].name}" for k, c in d.items())

        rune_text = f"Đỏ: {_r(resp.runes.red)}\nTím: {_r(resp.runes.purple)}\nXanh: {_r(resp.runes.green)}"
        spell_text = resp.spell_name + (f" | Thay thế: {resp.alt_spell}" if resp.alt_spell else "")
        tactic = resp.tactic_fast_draft if fast_draft else resp.tactic_full

        detail_text = ""
        if explain and resp.explanation:
            exp = resp.explanation
            lines = [f"Mô hình: {exp['simulator_model_kind']} | Độ trễ: {resp.latency_ms} ms"]
            if exp.get("explanation_text"):
                lines.append(f"Lý giải: {exp['explanation_text']}")
            lines.append("Mốc vàng:")
            for k in ("slot_3", "slot_4", "slot_6"):
                cp = exp["checkpoints"][k]
                lines.append(
                    f"  - {k}: {cp['gold_cost']}g ({cp['gold_evidence']}) | HP {cp['hp']} | Giáp {cp['armor']} | GP {cp['mr']} | Surv {cp['survival_ratio']:.3f}"
                )
            if exp["matched_team_threats"]:
                lines.append("Phối hợp địch:")
                for t in exp["matched_team_threats"]:
                    lines.append(f"  - {t['id']}: {t['response']}")
            if exp["alternatives"]:
                lines.append("Phương án thay thế:")
                for alt in exp["alternatives"]:
                    lines.append("  - " + " → ".join(alt))
            if exp["preference_audit"]:
                lines.extend(exp["preference_audit"])
            detail_text = "\n".join(lines)

        return {
            "header": f"Thane SP | {resp.patch_id} | {', '.join(e['name'] for e in resp.enemies)}"
            + (f" (thiếu {resp.missing_enemy_slots})" if resp.missing_enemy_slots else "")
            + f" | {resp.latency_ms} ms",
            "build_lines": build_lines,
            "enchantments": ench_text,
            "runes": rune_text,
            "spell": spell_text,
            "tactic": tactic,
            "detail": detail_text,
        }


def launch_gui(root: Path) -> int:
    """Launch lightweight offline Windows Desktop UI (Tkinter, Vietnamese IME friendly)."""
    import tkinter as tk
    from tkinter import ttk

    controller = GuiController(root)
    win = tk.Tk()
    win.title("Thane Intelligence Engine — Tư vấn Thane SP (Offline)")
    win.geometry("760x660")
    win.minsize(640, 540)

    main = ttk.Frame(win, padding=12)
    main.pack(fill=tk.BOTH, expand=True)

    # Top input row
    ttk.Label(
        main,
        text="Nhập 1–5 tướng địch (cách nhau dấu phẩy, hỗ trợ có dấu/không dấu/viết tắt như TV, BB, NK):",
    ).pack(anchor=tk.W)

    entry_var = tk.StringVar()
    entry = ttk.Entry(main, textvariable=entry_var, font=("Segoe UI", 11))
    entry.pack(fill=tk.X, pady=(4, 2))
    entry.focus_set()

    # Autocomplete listbox (hidden unless suggestions exist)
    sug_list = tk.Listbox(main, height=5, font=("Segoe UI", 10))
    sug_items: list[tuple[str, str]] = []

    # Mode & preset controls
    ctrl_row = ttk.Frame(main)
    ctrl_row.pack(fill=tk.X, pady=6)

    fast_var = tk.BooleanVar(value=True)
    explain_var = tk.BooleanVar(value=False)
    ttk.Checkbutton(ctrl_row, text="Fast Draft (<=50 từ)", variable=fast_var).pack(side=tk.LEFT, padx=(0, 10))
    ttk.Checkbutton(ctrl_row, text="Giải thích chi tiết", variable=explain_var).pack(side=tk.LEFT, padx=(0, 12))

    # Optional context frame
    ctx_frame = ttk.LabelFrame(main, text="Ngữ cảnh tùy chọn (không bắt buộc)", padding=6)
    ctx_frame.pack(fill=tk.X, pady=(2, 6))
    ttk.Label(ctx_frame, text="Vượt trội:").grid(row=0, column=0, sticky=tk.W)
    fed_var = tk.StringVar()
    ttk.Entry(ctx_frame, textvariable=fed_var, width=18).grid(row=0, column=1, padx=(4, 10))

    ttk.Label(ctx_frame, text="Giai đoạn:").grid(row=0, column=2, sticky=tk.W)
    phase_var = tk.StringVar(value="")
    ttk.Combobox(ctx_frame, textvariable=phase_var, values=("", "early", "mid", "late"), width=8, state="readonly").grid(row=0, column=3, padx=(4, 10))

    ttk.Label(ctx_frame, text="Thế trận:").grid(row=0, column=4, sticky=tk.W)
    state_var = tk.StringVar(value="")
    ttk.Combobox(ctx_frame, textvariable=state_var, values=("", "ahead", "even", "behind"), width=8, state="readonly").grid(row=0, column=5, padx=(4, 10))

    ttk.Label(ctx_frame, text="Vàng:").grid(row=0, column=6, sticky=tk.W)
    gold_var = tk.StringVar()
    ttk.Entry(ctx_frame, textvariable=gold_var, width=8).grid(row=0, column=7, padx=4)

    # Preset buttons
    preset_row = ttk.Frame(main)
    preset_row.pack(fill=tk.X, pady=(0, 6))
    ttk.Label(preset_row, text="Cấu hình lưu sẵn:").pack(side=tk.LEFT, padx=(0, 6))

    status_var = tk.StringVar(value="Sẵn sàng (Offline). Nhập tướng địch và nhấn Enter.")
    status_lbl = ttk.Label(main, textvariable=status_var, foreground="#1f4e79", font=("Segoe UI", 10, "bold"))
    status_lbl.pack(anchor=tk.W, pady=(2, 4))

    output_box = tk.Text(main, wrap=tk.WORD, font=("Segoe UI", 10), height=20, state=tk.DISABLED)
    output_box.pack(fill=tk.BOTH, expand=True)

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
            status_lbl.configure(foreground="#b00020")
            status_var.set(f"Lỗi: {err}")
            return
        view = controller.format_view(
            resp, fast_draft=fast_var.get(), explain=explain_var.get() or (not fast_var.get())
        )
        status_lbl.configure(foreground="#1b5e20")
        status_var.set(view["header"])
        body = (
            "TRANG BỊ THEO THỨ TỰ:\n"
            + "\n".join(view["build_lines"])
            + f"\n\nPHÉP BỔ TRỢ: {view['spell']}"
            + f"\n\nPHÙ HIỆU:\n{view['enchantments']}"
            + f"\n\nNGỌC:\n{view['runes']}"
            + f"\n\nCHIẾN THUẬT:\n{view['tactic']}"
        )
        if view["detail"]:
            body += f"\n\nPHÂN TÍCH:\n{view['detail']}"
        output_box.configure(state=tk.NORMAL)
        output_box.delete("1.0", tk.END)
        output_box.insert("1.0", body)
        output_box.configure(state=tk.DISABLED)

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
        else:
            if sug_list.winfo_ismapped():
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

    win.mainloop()
    return 0
