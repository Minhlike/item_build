from __future__ import annotations

import argparse
import ctypes
import json
import os
import sys
import threading
import tkinter as tk
from datetime import UTC, datetime
from pathlib import Path
from tkinter import ttk
from typing import Any

from item_build.engine.gui import (
    MAX_ENEMIES,
    UI_STATE_LABELS,
    GuiController,
    UiState,
)
from item_build.engine.optimizer import SAVED_PRESETS

# Dark Fantasy Gaming Premium Design System
BG_ROOT = "#0B101B"
BG_SURFACE = "#141E2E"
BG_ELEVATED = "#1B293D"
BORDER_COLOR = "#29384D"
ACCENT_GOLD = "#D6B579"
ACCENT_GOLD_HOVER = "#E5C992"
ACCENT_TEXT = "#0B101B"
TEXT_PRIMARY = "#F1F5F9"
TEXT_SECONDARY = "#94A3B8"
ERROR_COLOR = "#F87171"
SUCCESS_COLOR = "#4ADE80"
RUNE_RED = "#F87171"
RUNE_PURPLE = "#C084FC"
RUNE_GREEN = "#4ADE80"
FONT_FAMILY = "Segoe UI"
AI_CHECKPOINT_TAG = "V4.1"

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


def resolve_assets_dir(bundle_root: Path) -> Path:
    """Resolve offline PNG asset directory across source tree and _MEIPASS bundle."""
    return bundle_root / "packaging" / "assets"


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


def load_feedback_history(log_path: Path, limit: int = 50) -> list[dict[str, Any]]:
    """Read saved match feedback records cleanly from newest to oldest."""
    if not log_path.exists():
        return []
    rows: list[dict[str, Any]] = []
    for line in log_path.read_text(encoding="utf-8").splitlines():
        raw = line.strip()
        if not raw:
            continue
        try:
            rows.append(json.loads(raw))
        except Exception:
            continue
    return list(reversed(rows[-limit:]))


def _enable_windows_dpi_awareness() -> None:
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def _set_windows_app_id() -> None:
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            "Minhlike.ThaneIntelligenceEngine.Beta.1.0"
        )
    except Exception:
        pass


class AssetManager:
    """In-memory cached Tkinter PhotoImage loader using local bundled PNGs only (zero HTTP)."""

    def __init__(self, assets_dir: Path):
        self.assets_dir = assets_dir
        self._cache: dict[tuple[str, str], tk.PhotoImage | None] = {}

    def get(self, category: str, entity_id: str) -> tk.PhotoImage | None:
        key = (category, entity_id)
        if key in self._cache:
            return self._cache[key]
        path = self.assets_dir / category / f"{entity_id}.png"
        if not path.exists():
            self._cache[key] = None
            return None
        try:
            photo = tk.PhotoImage(file=str(path))
        except Exception:
            photo = None
        self._cache[key] = photo
        return photo


class DarkTooltip:
    """Lightweight borderless dark tooltip on hover without stealing focus."""

    def __init__(self, widget: tk.Widget, text_provider: str | Any):
        self.widget = widget
        self.text_provider = text_provider
        self._tip: tk.Toplevel | None = None
        self._after_id: str | None = None
        widget.bind("<Enter>", self._schedule, add="+")
        widget.bind("<Leave>", self._hide, add="+")
        widget.bind("<ButtonPress>", self._hide, add="+")

    def _schedule(self, _event: Any = None) -> None:
        self._cancel()
        self._after_id = self.widget.after(220, self._show)

    def _cancel(self) -> None:
        if self._after_id is not None:
            try:
                self.widget.after_cancel(self._after_id)
            except Exception:
                pass
            self._after_id = None

    def _show(self) -> None:
        text = self.text_provider() if callable(self.text_provider) else str(self.text_provider)
        if not text.strip() or not self.widget.winfo_exists():
            return
        self._hide()
        x = self.widget.winfo_rootx() + 12
        y = self.widget.winfo_rooty() + self.widget.winfo_height() + 6
        tip = tk.Toplevel(self.widget)
        tip.wm_overrideredirect(True)
        tip.configure(bg=BORDER_COLOR, padx=1, pady=1)
        lbl = tk.Label(
            tip,
            text=text,
            justify=tk.LEFT,
            bg=BG_ELEVATED,
            fg=TEXT_PRIMARY,
            padx=10,
            pady=6,
            wraplength=320,
            font=(FONT_FAMILY, 9),
        )
        lbl.pack()
        tip.update_idletasks()
        sw = tip.winfo_screenwidth()
        sh = tip.winfo_screenheight()
        tw = tip.winfo_reqwidth()
        th = tip.winfo_reqheight()
        if x + tw > sw - 12:
            x = max(8, sw - tw - 12)
        if y + th > sh - 12:
            y = max(8, self.widget.winfo_rooty() - th - 6)
        tip.wm_geometry(f"+{x}+{y}")
        self._tip = tip

    def _hide(self, _event: Any = None) -> None:
        self._cancel()
        if self._tip is not None:
            try:
                self._tip.destroy()
            except Exception:
                pass
            self._tip = None


def _draw_neutral_placeholder(
    parent: tk.Widget,
    *,
    size: int,
    label: str,
    bg: str = BG_ELEVATED,
    border: str = BORDER_COLOR,
    circle: bool = False,
) -> tk.Canvas:
    """Render neutral dark geometric placeholder with initials when official asset is unavailable."""
    c = tk.Canvas(parent, width=size, height=size, bg=parent.cget("bg"), highlightthickness=0, bd=0)
    pad = 2
    if circle:
        c.create_oval(pad, pad, size - pad, size - pad, fill=bg, outline=border, width=1.5)
    else:
        c.create_rectangle(pad, pad, size - pad, size - pad, fill=bg, outline=border, width=1.5)
    parts = [p for p in label.replace("(", " ").replace(")", " ").split() if p]
    initials = "".join(p[0].upper() for p in parts[:2]) or "?"
    font_sz = max(7, min(14, size // 4))
    c.create_text(
        size // 2,
        size // 2,
        text=initials,
        fill=TEXT_SECONDARY,
        font=(FONT_FAMILY, font_sz, "bold"),
    )
    return c


def run_parity_export(bundle_root: Path, out_path: Path, cases_path: Path | None = None) -> int:
    """Run Hybrid V2/V3.1 via GuiController offline on fixed or holdout lineups and write parity JSON."""
    import statistics
    import time

    from item_build.engine.knowledge import resolve_engine_data_path
    from item_build.engine.service import AdviceRequest

    controller = GuiController(bundle_root)
    v3_path = resolve_engine_data_path("hero_knowledge_v3.json")
    v3_effects = sum(
        len(sk.get("effects", []))
        for h in controller.engine.mgraph._v3_heroes.values()
        for sk in h.get("skills", [])
    )

    if cases_path is not None:
        raw_cases = json.loads(cases_path.read_text(encoding="utf-8")).get("cases", [])
        # Warm-up run outside timing
        if raw_cases:
            controller.submit(
                ", ".join("Flowborn ADC" if h == "flowborn" else h for h in raw_cases[0]["enemies"]),
                fast_draft=True,
                explain=False,
            )
        results: list[dict[str, Any]] = []
        lat_ms: list[float] = []
        for idx, c in enumerate(raw_cases):
            cid = str(c.get("case_id") or f"CASE-{idx + 1}")
            enemies_norm = ["Flowborn ADC" if h == "flowborn" else h for h in c["enemies"]]
            req = AdviceRequest(
                enemies=enemies_norm,
                fed_enemies=c.get("fed_enemies", []),
                allies=c.get("allies", []),
                game_phase=c.get("game_phase"),
                match_state=c.get("match_state"),
                current_gold=c.get("current_gold"),
                bought_items=c.get("bought_items", c.get("owned_items", [])),
                fast_draft=bool(c.get("fast_draft", True)),
                explain=bool(c.get("explain", False)),
            )
            t0 = time.perf_counter()
            resp = controller.engine.advise(req)
            dur = (time.perf_counter() - t0) * 1000.0
            lat_ms.append(dur)
            view = controller.build_structured_view(resp, fast_draft=req.fast_draft, explain=False)
            results.append(
                {
                    "case_id": cid,
                    "patch_id": resp.patch_id,
                    "ranker_used": resp.ranker_used,
                    "enemies": [e["id"] for e in resp.enemies],
                    "items": [{"slot": it.slot, "id": it.id, "dot": it.dot, "name": it.name} for it in resp.items],
                    "spell": resp.spell,
                    "alt_spell": resp.alt_spell,
                    "enchantments": resp.enchantments.model_dump(),
                    "runes": resp.runes.model_dump(),
                    "rune_page": view["rune_page"],
                    "rune_totals": view["rune_totals"],
                    "tactic_fast_draft": resp.tactic_fast_draft,
                    "tactic_full": resp.tactic_full,
                    "tactic_word_count": len(resp.tactic_fast_draft.split()),
                    "tactical_plan": (resp.explanation or {}).get("structured_tactical_plan"),
                    "verifier": (resp.explanation or {}).get("verifier"),
                    "constraint_violations": resp.constraint_violations,
                    "latency_ms": round(dur, 2),
                }
            )
        sl = sorted(lat_ms)
        payload = {
            "frozen": bool(getattr(sys, "frozen", False)),
            "bundle_root": str(bundle_root),
            "v3_corpus_path": str(v3_path),
            "v3_corpus_exists": v3_path.exists(),
            "v3_corpus_hero_count": len(controller.engine.mgraph._v3_heroes),
            "v3_corpus_effects_count": v3_effects,
            "warm_p50_ms": round(statistics.median(sl), 2) if sl else 0.0,
            "warm_p95_ms": round(sl[min(len(sl) - 1, int(0.95 * (len(sl) - 1)))], 2) if sl else 0.0,
            "results": results,
        }
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return 0

    results = []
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
    out_path.write_text(
        json.dumps(
            {
                "frozen": bool(getattr(sys, "frozen", False)),
                "v3_corpus_path": str(v3_path),
                "v3_corpus_hero_count": len(controller.engine.mgraph._v3_heroes),
                "v3_corpus_effects_count": v3_effects,
                "results": results,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    return 0


def _capture_window_png(win: tk.Tk, out_path: Path) -> None:
    """Capture actual rendered Windows GUI client+window area cleanly using GDI BitBlt/ctypes or ImageGrab."""
    win.update_idletasks()
    win.update()
    x = win.winfo_rootx()
    y = win.winfo_rooty()
    w = win.winfo_width()
    h = win.winfo_height()
    # Try Win32 PrintWindow via ctypes first so zero external packages are needed even inside EXE
    if sys.platform == "win32":
        import struct

        hwnd = int(win.winfo_id())
        user32 = ctypes.windll.user32
        gdi32 = ctypes.windll.gdi32
        rect = (ctypes.c_long * 4)()
        user32.GetWindowRect(hwnd, rect)
        rw = rect[2] - rect[0]
        rh = rect[3] - rect[1]
        if rw > 0 and rh > 0:
            w, h = rw, rh
        hwnd_dc = user32.GetWindowDC(hwnd)
        mem_dc = gdi32.CreateCompatibleDC(hwnd_dc)
        bmp = gdi32.CreateCompatibleBitmap(hwnd_dc, w, h)
        old = gdi32.SelectObject(mem_dc, bmp)
        # PW_RENDERFULLCONTENT = 0x00000002
        ok = user32.PrintWindow(hwnd, mem_dc, 2)
        if not ok:
            gdi32.BitBlt(mem_dc, 0, 0, w, h, hwnd_dc, 0, 0, 0x00CC0020)

        class BITMAPINFOHEADER(ctypes.Structure):
            _fields_ = [
                ("biSize", ctypes.c_uint32),
                ("biWidth", ctypes.c_int32),
                ("biHeight", ctypes.c_int32),
                ("biPlanes", ctypes.c_uint16),
                ("biBitCount", ctypes.c_uint16),
                ("biCompression", ctypes.c_uint32),
                ("biSizeImage", ctypes.c_uint32),
                ("biXPelsPerMeter", ctypes.c_int32),
                ("biYPelsPerMeter", ctypes.c_int32),
                ("biClrUsed", ctypes.c_uint32),
                ("biClrImportant", ctypes.c_uint32),
            ]

        bmi = BITMAPINFOHEADER()
        bmi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmi.biWidth = w
        bmi.biHeight = -h  # top-down DIB
        bmi.biPlanes = 1
        bmi.biBitCount = 32
        bmi.biCompression = 0
        buf = ctypes.create_string_buffer(w * h * 4)
        gdi32.GetDIBits(mem_dc, bmp, 0, h, buf, ctypes.byref(bmi), 0)
        gdi32.SelectObject(mem_dc, old)
        gdi32.DeleteObject(bmp)
        gdi32.DeleteDC(mem_dc)
        user32.ReleaseDC(hwnd, hwnd_dc)

        # Write pure-stdlib PNG from BGRA DIB buffer (zero Pillow dependency at runtime)
        import zlib

        raw_bgra = buf.raw
        rows = bytearray()
        stride = w * 4
        for row_idx in range(h):
            rows.append(0)
            row = raw_bgra[row_idx * stride : (row_idx + 1) * stride]
            # Convert BGRA -> RGB
            for col in range(0, stride, 4):
                b, g, r = row[col], row[col + 1], row[col + 2]
                rows.extend((r, g, b))

        def _chunk(tag: bytes, data: bytes) -> bytes:
            return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

        ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
        idat = zlib.compress(bytes(rows), level=6)
        png_bytes = b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b"")
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(png_bytes)
        return
    raise RuntimeError(f"Unsupported capture platform at ({x},{y},{w},{h})")


def _configure_dark_ttk_styles(win: tk.Tk) -> None:
    style = ttk.Style(win)
    try:
        style.theme_use("clam")
    except Exception:
        pass
    style.configure("Dark.TCheckbutton", background=BG_SURFACE, foreground=TEXT_PRIMARY, font=(FONT_FAMILY, 9))
    style.map(
        "Dark.TCheckbutton",
        background=[("active", BG_SURFACE)],
        foreground=[("active", ACCENT_GOLD)],
    )
    style.configure(
        "Dark.TCombobox",
        fieldbackground=BG_ELEVATED,
        background=BG_ELEVATED,
        foreground=TEXT_PRIMARY,
        arrowcolor=ACCENT_GOLD,
        bordercolor=BORDER_COLOR,
        lightcolor=BORDER_COLOR,
        darkcolor=BORDER_COLOR,
    )
    style.map(
        "Dark.TCombobox",
        fieldbackground=[("readonly", BG_ELEVATED)],
        foreground=[("readonly", TEXT_PRIMARY)],
        selectbackground=[("readonly", BG_ELEVATED)],
        selectforeground=[("readonly", TEXT_PRIMARY)],
    )
    win.option_add("*TCombobox*Listbox.background", BG_ELEVATED)
    win.option_add("*TCombobox*Listbox.foreground", TEXT_PRIMARY)
    win.option_add("*TCombobox*Listbox.selectBackground", ACCENT_GOLD)
    win.option_add("*TCombobox*Listbox.selectForeground", ACCENT_TEXT)
    style.configure(
        "Dark.Vertical.TScrollbar",
        background=BG_ELEVATED,
        troughcolor=BG_ROOT,
        bordercolor=BG_ROOT,
        arrowcolor=TEXT_SECONDARY,
    )


def launch_beta_desktop(
    bundle_root: Path,
    *,
    initial_query: str | None = None,
    capture_mode: str | None = None,
    capture_out: Path | None = None,
    window_size: str | None = None,
) -> int:
    """Launch premium Dark Fantasy offline Windows Desktop GUI for Thane Intelligence Engine V2."""
    _enable_windows_dpi_awareness()
    _set_windows_app_id()
    controller = GuiController(bundle_root)
    assets = AssetManager(resolve_assets_dir(bundle_root))

    win = tk.Tk()
    win.title("Thane Intelligence Engine — Tư vấn Thane SP (Offline)")
    win.configure(bg=BG_ROOT)

    dpi_scale = max(1.0, win.winfo_fpixels("1i") / 96.0)
    screen_w = win.winfo_screenwidth()
    screen_h = win.winfo_screenheight()
    req_w, req_h = 1080, 720
    if window_size and "x" in window_size.lower():
        try:
            p_w, p_h = window_size.lower().split("x", 1)
            req_w, req_h = int(p_w), int(p_h)
        except Exception:
            pass
    win_w = min(req_w, max(920, screen_w - 32))
    win_h = min(req_h, max(620, screen_h - 56))
    win.geometry(f"{win_w}x{win_h}")
    win.minsize(min(940, screen_w - 32), min(640, screen_h - 56))

    if dpi_scale >= 1.45 and win_h >= 820:
        item_icon_bucket = "items_80"
        item_icon_px = 80
    elif dpi_scale >= 1.25 and win_h >= 780:
        item_icon_bucket = "items_72"
        item_icon_px = 72
    else:
        item_icon_bucket = "items_64"
        item_icon_px = 64

    ico_path = bundle_root / "packaging" / "thane_icon.ico"
    if ico_path.exists():
        try:
            win.iconbitmap(default=str(ico_path))
        except Exception:
            pass

    _configure_dark_ttk_styles(win)

    # Outer layout: Scrollable canvas for body + pinned footer
    outer = tk.Frame(win, bg=BG_ROOT)
    outer.pack(fill=tk.BOTH, expand=True)
    outer.rowconfigure(0, weight=1)
    outer.columnconfigure(0, weight=1)

    body_canvas = tk.Canvas(outer, bg=BG_ROOT, highlightthickness=0, bd=0)
    body_canvas.grid(row=0, column=0, sticky="nsew")
    v_scroll = ttk.Scrollbar(outer, orient="vertical", command=body_canvas.yview, style="Dark.Vertical.TScrollbar")
    body_canvas.configure(yscrollcommand=v_scroll.set)

    main = tk.Frame(body_canvas, bg=BG_ROOT, padx=16, pady=2)
    main_win_id = body_canvas.create_window((0, 0), window=main, anchor="nw")

    def _sync_scrollregion(_event: Any = None) -> None:
        body_canvas.configure(scrollregion=body_canvas.bbox("all"))
        req_height = main.winfo_reqheight()
        vis_height = body_canvas.winfo_height()
        if vis_height > 20 and req_height > vis_height + 8:
            if not v_scroll.winfo_ismapped():
                v_scroll.grid(row=0, column=1, sticky="ns")
        elif v_scroll.winfo_ismapped():
            v_scroll.grid_forget()
            body_canvas.yview_moveto(0.0)

    def _on_canvas_resize(event: Any) -> None:
        body_canvas.itemconfigure(main_win_id, width=event.width)
        _sync_scrollregion()

    main.bind("<Configure>", _sync_scrollregion)
    body_canvas.bind("<Configure>", _on_canvas_resize)

    def _on_mousewheel(event: Any) -> None:
        if v_scroll.winfo_ismapped():
            body_canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")

    body_canvas.bind_all("<MouseWheel>", _on_mousewheel)

    # =========================================================================
    # 1. HEADER
    # =========================================================================
    header = tk.Frame(main, bg=BG_ROOT)
    header.pack(fill=tk.X, pady=(0, 4))

    hdr_left = tk.Frame(header, bg=BG_ROOT)
    hdr_left.pack(side=tk.LEFT, anchor=tk.W)

    title_row = tk.Frame(hdr_left, bg=BG_ROOT)
    title_row.pack(anchor=tk.W)
    tk.Frame(title_row, bg=ACCENT_GOLD, width=4, height=18).pack(side=tk.LEFT, padx=(0, 8), pady=1)
    tk.Label(
        title_row,
        text="THANE INTELLIGENCE ENGINE",
        bg=BG_ROOT,
        fg=TEXT_PRIMARY,
        font=(FONT_FAMILY, 13, "bold"),
    ).pack(side=tk.LEFT)
    tk.Label(
        hdr_left,
        text="Thane SP · Offline",
        bg=BG_ROOT,
        fg=TEXT_SECONDARY,
        font=(FONT_FAMILY, 8),
    ).pack(anchor=tk.W, padx=(12, 0))

    hdr_right = tk.Frame(header, bg=BG_ROOT)
    hdr_right.pack(side=tk.RIGHT, anchor=tk.E)

    state_badge = tk.Label(
        hdr_right,
        text="● Chưa nhập đội hình",
        bg=BG_SURFACE,
        fg=TEXT_SECONDARY,
        padx=10,
        pady=5,
        font=(FONT_FAMILY, 9, "bold"),
        highlightbackground=BORDER_COLOR,
        highlightthickness=1,
    )
    state_badge.pack(side=tk.LEFT, padx=(0, 10))

    advise_btn = tk.Button(
        hdr_right,
        text="Tư vấn",
        bg=ACCENT_GOLD,
        fg=ACCENT_TEXT,
        activebackground=ACCENT_GOLD_HOVER,
        activeforeground=ACCENT_TEXT,
        relief=tk.FLAT,
        bd=0,
        padx=20,
        pady=6,
        cursor="hand2",
        font=(FONT_FAMILY, 10, "bold"),
    )
    advise_btn.pack(side=tk.RIGHT)
    advise_btn.bind("<Enter>", lambda _e: advise_btn.configure(bg=ACCENT_GOLD_HOVER))
    advise_btn.bind("<Leave>", lambda _e: advise_btn.configure(bg=ACCENT_GOLD))

    # =========================================================================
    # 2. ENEMY DRAFT SELECTOR (TAG / CHIP INPUT + DARK DROPDOWN OVERLAY)
    # =========================================================================
    draft_card = tk.Frame(
        main,
        bg=BG_SURFACE,
        padx=10,
        pady=2,
        highlightbackground=BORDER_COLOR,
        highlightthickness=1,
    )
    draft_card.pack(fill=tk.X, pady=(0, 3))

    draft_top = tk.Frame(draft_card, bg=BG_SURFACE)
    draft_top.pack(fill=tk.X, pady=(0, 2))
    tk.Label(
        draft_top,
        text="ĐỘI HÌNH ĐỐI PHƯƠNG",
        bg=BG_SURFACE,
        fg=ACCENT_GOLD,
        font=(FONT_FAMILY, 9, "bold"),
    ).pack(side=tk.LEFT)
    tk.Label(
        draft_top,
        text="Gõ tên, không dấu, viết tắt (TV, BB, NK) hoặc dán danh sách cách nhau dấu phẩy",
        bg=BG_SURFACE,
        fg=TEXT_SECONDARY,
        font=(FONT_FAMILY, 8),
    ).pack(side=tk.LEFT, padx=(10, 0))

    draft_count_lbl = tk.Label(
        draft_top,
        text="0/5",
        bg=BG_ELEVATED,
        fg=TEXT_SECONDARY,
        padx=8,
        pady=1,
        font=(FONT_FAMILY, 9, "bold"),
        highlightbackground=BORDER_COLOR,
        highlightthickness=1,
    )
    draft_count_lbl.pack(side=tk.RIGHT)

    clear_all_btn = tk.Label(
        draft_top,
        text="Xóa hết",
        bg=BG_SURFACE,
        fg=TEXT_SECONDARY,
        cursor="hand2",
        font=(FONT_FAMILY, 8, "underline"),
    )

    chip_box = tk.Frame(
        draft_card,
        bg=BG_ELEVATED,
        padx=6,
        pady=2,
        highlightbackground=BORDER_COLOR,
        highlightthickness=1,
        height=32,
    )
    chip_box.pack(fill=tk.X)

    chips_row = tk.Frame(chip_box, bg=BG_ELEVATED)
    chips_row.pack(side=tk.LEFT, fill=tk.Y)

    draft_var = tk.StringVar()
    draft_entry = tk.Entry(
        chip_box,
        textvariable=draft_var,
        bg=BG_ELEVATED,
        fg=TEXT_PRIMARY,
        insertbackground=ACCENT_GOLD,
        relief=tk.FLAT,
        bd=0,
        font=(FONT_FAMILY, 10),
    )
    draft_entry.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(4, 4))

    full_lock_lbl = tk.Label(
        chip_box,
        text="Đủ 5/5",
        bg=BG_ELEVATED,
        fg=ACCENT_GOLD,
        font=(FONT_FAMILY, 8, "bold"),
    )

    feedback_msg_lbl = tk.Label(
        draft_card,
        text="",
        bg=BG_SURFACE,
        fg=ERROR_COLOR,
        font=(FONT_FAMILY, 8),
        anchor=tk.W,
    )

    # Floating dropdown placed relative to outer window so layout never jumps
    dropdown_frame = tk.Frame(
        win,
        bg=BG_SURFACE,
        highlightbackground=ACCENT_GOLD,
        highlightthickness=1,
        padx=2,
        pady=2,
    )
    sug_items: list[dict[str, str]] = []
    sug_index: int = 0
    sug_row_widgets: list[tuple[tk.Frame, tk.Label, tk.Label | None]] = []

    # =========================================================================
    # 3. BUILD DISPLAY (6 HORIZONTAL ITEM CARDS)
    # =========================================================================
    build_section = tk.Frame(main, bg=BG_ROOT)
    build_section.pack(fill=tk.X, pady=(0, 4))

    build_hdr = tk.Frame(build_section, bg=BG_ROOT)
    build_hdr.pack(fill=tk.X, pady=(0, 2))
    tk.Label(
        build_hdr,
        text="TRANG BỊ ĐỀ XUẤT",
        bg=BG_ROOT,
        fg=ACCENT_GOLD,
        font=(FONT_FAMILY, 9, "bold"),
    ).pack(side=tk.LEFT)
    stale_banner_lbl = tk.Label(
        build_hdr,
        text="",
        bg=BG_ROOT,
        fg=ACCENT_GOLD,
        font=(FONT_FAMILY, 8, "bold"),
    )
    stale_banner_lbl.pack(side=tk.RIGHT)

    build_grid = tk.Frame(build_section, bg=BG_ROOT)
    build_grid.pack(fill=tk.X)
    for col in range(6):
        build_grid.columnconfigure(col, weight=1, uniform="build_cards")

    # =========================================================================
    # 4. SPELL + ENCHANTMENTS + RUNES (3-COLUMN ROW)
    # =========================================================================
    mid_row = tk.Frame(main, bg=BG_ROOT)
    mid_row.pack(fill=tk.X, pady=(0, 4))
    mid_row.columnconfigure(0, weight=19, uniform="mid_cols")
    mid_row.columnconfigure(1, weight=44, uniform="mid_cols")
    mid_row.columnconfigure(2, weight=37, uniform="mid_cols")

    spell_card = tk.Frame(
        mid_row,
        bg=BG_SURFACE,
        padx=10,
        pady=4,
        highlightbackground=BORDER_COLOR,
        highlightthickness=1,
    )
    spell_card.grid(row=0, column=0, sticky="nsew", padx=(0, 6))

    ench_card = tk.Frame(
        mid_row,
        bg=BG_SURFACE,
        padx=10,
        pady=4,
        highlightbackground=BORDER_COLOR,
        highlightthickness=1,
    )
    ench_card.grid(row=0, column=1, sticky="nsew", padx=3)

    rune_card = tk.Frame(
        mid_row,
        bg=BG_SURFACE,
        padx=10,
        pady=4,
        highlightbackground=BORDER_COLOR,
        highlightthickness=1,
    )
    rune_card.grid(row=0, column=2, sticky="nsew", padx=(6, 0))

    # =========================================================================
    # 5. TACTICS PANEL
    # =========================================================================
    tactic_outer = tk.Frame(
        main,
        bg=BG_SURFACE,
        highlightbackground=BORDER_COLOR,
        highlightthickness=1,
    )
    tactic_outer.pack(fill=tk.X, pady=(0, 3))
    tk.Frame(tactic_outer, bg=ACCENT_GOLD, width=3).pack(side=tk.LEFT, fill=tk.Y)
    tactic_inner = tk.Frame(tactic_outer, bg=BG_SURFACE, padx=12, pady=4)
    tactic_inner.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

    tactic_hdr = tk.Frame(tactic_inner, bg=BG_SURFACE)
    tactic_hdr.pack(fill=tk.X, pady=(0, 2))
    tk.Label(
        tactic_hdr,
        text="CHIẾN THUẬT",
        bg=BG_SURFACE,
        fg=ACCENT_GOLD,
        font=(FONT_FAMILY, 9, "bold"),
    ).pack(side=tk.LEFT)
    tactic_meta_lbl = tk.Label(
        tactic_hdr,
        text="",
        bg=BG_SURFACE,
        fg=TEXT_SECONDARY,
        font=(FONT_FAMILY, 8),
    )
    tactic_meta_lbl.pack(side=tk.RIGHT)

    tactic_body_lbl = tk.Label(
        tactic_inner,
        text="Chọn 1–5 tướng đối phương rồi bấm Tư vấn để xem lối chơi ưu tiên cho Thane SP.",
        bg=BG_SURFACE,
        fg=TEXT_SECONDARY,
        justify=tk.LEFT,
        anchor=tk.W,
        wraplength=1010,
        font=(FONT_FAMILY, 9),
    )
    tactic_body_lbl.pack(fill=tk.X)

    # =========================================================================
    # 6. EXPANDABLE ADVANCED PANEL (COLLAPSED BY DEFAULT)
    # =========================================================================
    adv_wrap = tk.Frame(main, bg=BG_ROOT)
    adv_wrap.pack(fill=tk.X, pady=(0, 2))

    adv_expanded = tk.BooleanVar(value=False)
    adv_toggle_btn = tk.Label(
        adv_wrap,
        text="▸ Thông tin nâng cao (Ngữ cảnh, Cấu hình lưu sẵn, Giải thích & Nhật ký)",
        bg=BG_ROOT,
        fg=TEXT_SECONDARY,
        cursor="hand2",
        font=(FONT_FAMILY, 9, "bold"),
        anchor=tk.W,
    )
    adv_toggle_btn.pack(fill=tk.X, pady=(0, 2))

    adv_panel = tk.Frame(
        adv_wrap,
        bg=BG_SURFACE,
        padx=12,
        pady=10,
        highlightbackground=BORDER_COLOR,
        highlightthickness=1,
    )

    # Row 1: Fast draft, explain, presets, feedback, history
    adv_r1 = tk.Frame(adv_panel, bg=BG_SURFACE)
    adv_r1.pack(fill=tk.X, pady=(0, 8))

    fast_var = tk.BooleanVar(value=True)
    explain_var = tk.BooleanVar(value=False)
    ttk.Checkbutton(
        adv_r1,
        text="Fast Draft (khuyến nghị)",
        variable=fast_var,
        style="Dark.TCheckbutton",
        command=lambda: _on_context_change(),
    ).pack(side=tk.LEFT, padx=(0, 12))
    ttk.Checkbutton(
        adv_r1,
        text="Giải thích chi tiết",
        variable=explain_var,
        style="Dark.TCheckbutton",
        command=lambda: _on_context_change(),
    ).pack(side=tk.LEFT, padx=(0, 16))

    history_btn = tk.Button(
        adv_r1,
        text="Nhật ký trận đấu",
        bg=BG_ELEVATED,
        fg=TEXT_PRIMARY,
        activebackground=BORDER_COLOR,
        activeforeground=TEXT_PRIMARY,
        relief=tk.FLAT,
        padx=10,
        pady=3,
        cursor="hand2",
        font=(FONT_FAMILY, 8, "bold"),
    )
    history_btn.pack(side=tk.RIGHT)

    feedback_btn = tk.Button(
        adv_r1,
        text="Ghi nhận sau trận",
        bg=BG_ELEVATED,
        fg=ACCENT_GOLD,
        activebackground=BORDER_COLOR,
        activeforeground=ACCENT_GOLD,
        disabledforeground=TEXT_SECONDARY,
        relief=tk.FLAT,
        padx=10,
        pady=3,
        cursor="hand2",
        state=tk.DISABLED,
        font=(FONT_FAMILY, 8, "bold"),
    )
    feedback_btn.pack(side=tk.RIGHT, padx=(0, 8))

    # Row 2: Optional context inputs (100% Vietnamese labels)
    adv_r2 = tk.Frame(adv_panel, bg=BG_SURFACE)
    adv_r2.pack(fill=tk.X, pady=(0, 8))

    fed_var = tk.StringVar()
    phase_var = tk.StringVar(value="Tự động")
    state_var = tk.StringVar(value="Tự động")
    gold_var = tk.StringVar()

    for lbl_txt, widget in (
        (
            "Địch vượt trội:",
            tk.Entry(
                adv_r2,
                textvariable=fed_var,
                width=18,
                bg=BG_ELEVATED,
                fg=TEXT_PRIMARY,
                insertbackground=ACCENT_GOLD,
                relief=tk.FLAT,
                font=(FONT_FAMILY, 9),
            ),
        ),
        (
            "Giai đoạn:",
            ttk.Combobox(
                adv_r2,
                textvariable=phase_var,
                values=("Tự động", "Đầu trận", "Giữa trận", "Cuối trận"),
                width=11,
                state="readonly",
                style="Dark.TCombobox",
            ),
        ),
        (
            "Thế trận:",
            ttk.Combobox(
                adv_r2,
                textvariable=state_var,
                values=("Tự động", "Đang dẫn", "Cân bằng", "Đang thua"),
                width=11,
                state="readonly",
                style="Dark.TCombobox",
            ),
        ),
        (
            "Vàng hiện có:",
            tk.Entry(
                adv_r2,
                textvariable=gold_var,
                width=9,
                bg=BG_ELEVATED,
                fg=TEXT_PRIMARY,
                insertbackground=ACCENT_GOLD,
                relief=tk.FLAT,
                font=(FONT_FAMILY, 9),
            ),
        ),
    ):
        tk.Label(adv_r2, text=lbl_txt, bg=BG_SURFACE, fg=TEXT_SECONDARY, font=(FONT_FAMILY, 8)).pack(
            side=tk.LEFT, padx=(0, 4)
        )
        widget.pack(side=tk.LEFT, padx=(0, 12))
        if isinstance(widget, ttk.Combobox):
            widget.bind("<<ComboboxSelected>>", lambda _e: _on_context_change())
        else:
            widget.bind("<KeyRelease>", lambda _e: _on_context_change())

    # Row 3: Saved presets
    adv_r3 = tk.Frame(adv_panel, bg=BG_SURFACE)
    adv_r3.pack(fill=tk.X, pady=(0, 6))
    tk.Label(adv_r3, text="Cấu hình lưu sẵn:", bg=BG_SURFACE, fg=TEXT_SECONDARY, font=(FONT_FAMILY, 8)).pack(
        side=tk.LEFT, padx=(0, 8)
    )
    for pid, plabel in (
        ("ra-slot-3", "1. Ra mốc 3"),
        ("anti-magic-peel", "2. Chống phép & Bảo kê"),
        ("anti-dps-sustain", "3. Chống DPS & Hồi phục"),
    ):
        assert pid in SAVED_PRESETS
        tk.Button(
            adv_r3,
            text=plabel,
            bg=BG_ELEVATED,
            fg=TEXT_PRIMARY,
            activebackground=BORDER_COLOR,
            activeforeground=ACCENT_GOLD,
            relief=tk.FLAT,
            padx=10,
            pady=3,
            cursor="hand2",
            font=(FONT_FAMILY, 8),
            command=lambda p=pid: _trigger_submit(preset_id=p),
        ).pack(side=tk.LEFT, padx=(0, 6))

    # Row 4: Expandable detailed analysis box
    detail_box = tk.Text(
        adv_panel,
        wrap=tk.WORD,
        height=6,
        bg=BG_ELEVATED,
        fg=TEXT_PRIMARY,
        relief=tk.FLAT,
        padx=10,
        pady=8,
        font=(FONT_FAMILY, 9),
        state=tk.DISABLED,
    )
    detail_box.pack(fill=tk.X, pady=(4, 0))

    # =========================================================================
    # 7. FOOTER (PINNED BOTTOM RIGHT: Beta v1.0 · 5ccf526)
    # =========================================================================
    footer = tk.Frame(outer, bg=BG_ROOT, padx=16, pady=3)
    footer.grid(row=1, column=0, columnspan=2, sticky="ew")
    tk.Frame(outer, bg=BORDER_COLOR, height=1).place(in_=footer, relx=0, rely=0, relwidth=1, y=-6)
    tk.Label(
        footer,
        text=f"Kho tri thức cục bộ · {controller.engine.knowledge.patch_id}",
        bg=BG_ROOT,
        fg=TEXT_SECONDARY,
        font=(FONT_FAMILY, 8),
    ).pack(side=tk.LEFT)
    tk.Label(
        footer,
        text=AI_CHECKPOINT_TAG,
        bg=BG_ROOT,
        fg=TEXT_SECONDARY,
        font=(FONT_FAMILY, 8, "bold"),
    ).pack(side=tk.RIGHT)

    # =========================================================================
    # HELPER RENDERERS & STATE MANAGEMENT
    # =========================================================================
    submit_lock = threading.Lock()

    def _update_status_ui() -> None:
        st = controller.ui_state
        label = UI_STATE_LABELS[st]
        color_map = {
            UiState.EMPTY: TEXT_SECONDARY,
            UiState.TYPING: TEXT_SECONDARY,
            UiState.READY: ACCENT_GOLD,
            UiState.LOADING: ACCENT_GOLD,
            UiState.RESULT: SUCCESS_COLOR,
            UiState.STALE: ACCENT_GOLD,
            UiState.ERROR: ERROR_COLOR,
        }
        state_badge.configure(text=f"● {label}", fg=color_map[st])

        if st == UiState.STALE:
            stale_banner_lbl.configure(text="Đầu vào đã thay đổi — kết quả cũ không còn khớp, bấm Tư vấn để cập nhật")
        else:
            stale_banner_lbl.configure(text="")

        if st == UiState.ERROR and controller.last_error:
            feedback_msg_lbl.configure(text=controller.last_error)
            if not feedback_msg_lbl.winfo_ismapped():
                feedback_msg_lbl.pack(fill=tk.X, pady=(4, 0))
        elif feedback_msg_lbl.winfo_ismapped():
            feedback_msg_lbl.pack_forget()

        feedback_btn.configure(state=tk.NORMAL if controller.can_record_feedback() else tk.DISABLED)

    def _clear_cards_placeholder(msg: str = "Nhập 1–5 tướng đối phương rồi bấm Tư vấn (Enter).") -> None:
        for w in build_grid.winfo_children():
            w.destroy()
        for slot_i in range(6):
            card = tk.Frame(
                build_grid,
                bg=BG_SURFACE,
                padx=8,
                pady=10,
                highlightbackground=BORDER_COLOR,
                highlightthickness=1,
                height=144,
            )
            card.grid(row=0, column=slot_i, sticky="nsew", padx=(0 if slot_i == 0 else 4, 0 if slot_i == 5 else 4))
            card.pack_propagate(False)
            tk.Label(
                card,
                text=f"{slot_i + 1:02d}",
                bg=BG_ELEVATED,
                fg=TEXT_SECONDARY,
                padx=6,
                pady=1,
                font=(FONT_FAMILY, 8, "bold"),
            ).pack(anchor=tk.NW)
            tk.Label(
                card,
                text="—",
                bg=BG_SURFACE,
                fg=BORDER_COLOR,
                font=(FONT_FAMILY, 16, "bold"),
            ).pack(expand=True)

        for card_w, title_txt, empty_txt in (
            (spell_card, "PHÉP BỔ TRỢ", "Chưa có dữ liệu"),
            (ench_card, "PHÙ HIỆU", "Chưa có dữ liệu"),
            (rune_card, "BẢNG NGỌC", "Chưa có dữ liệu"),
        ):
            for ch in card_w.winfo_children():
                ch.destroy()
            tk.Label(card_w, text=title_txt, bg=BG_SURFACE, fg=ACCENT_GOLD, font=(FONT_FAMILY, 9, "bold")).pack(
                anchor=tk.W, pady=(0, 6)
            )
            tk.Label(card_w, text=empty_txt, bg=BG_SURFACE, fg=TEXT_SECONDARY, font=(FONT_FAMILY, 9)).pack(anchor=tk.W)

        tactic_meta_lbl.configure(text="")
        tactic_body_lbl.configure(text=msg, fg=TEXT_SECONDARY)
        detail_box.configure(state=tk.NORMAL)
        detail_box.delete("1.0", tk.END)
        detail_box.configure(state=tk.DISABLED)

    def _render_chips() -> None:
        for ch in chips_row.winfo_children():
            ch.destroy()
        count = len(controller.selected_hero_ids)
        draft_count_lbl.configure(
            text=f"{count}/{MAX_ENEMIES}",
            fg=ACCENT_GOLD if count > 0 else TEXT_SECONDARY,
        )
        if count > 0:
            clear_all_btn.pack(side=tk.RIGHT, padx=(0, 10))
        elif clear_all_btn.winfo_ismapped():
            clear_all_btn.pack_forget()

        for hid in controller.selected_hero_ids:
            chip = tk.Frame(
                chips_row,
                bg=BG_SURFACE,
                padx=5,
                pady=2,
                highlightbackground=BORDER_COLOR,
                highlightthickness=1,
            )
            chip.pack(side=tk.LEFT, padx=(0, 4))
            photo = assets.get("heroes", hid)
            if photo is not None:
                tk.Label(chip, image=photo, bg=BG_SURFACE, bd=0).pack(side=tk.LEFT, padx=(0, 4))
            else:
                _draw_neutral_placeholder(
                    chip, size=22, label=controller.hero_display_name(hid), circle=True
                ).pack(side=tk.LEFT, padx=(0, 4))
            tk.Label(
                chip,
                text=controller.hero_display_name(hid),
                bg=BG_SURFACE,
                fg=TEXT_PRIMARY,
                font=(FONT_FAMILY, 9, "bold"),
            ).pack(side=tk.LEFT)
            rm = tk.Label(
                chip,
                text="×",
                bg=BG_SURFACE,
                fg=TEXT_SECONDARY,
                cursor="hand2",
                padx=3,
                font=(FONT_FAMILY, 10, "bold"),
            )
            rm.pack(side=tk.LEFT, padx=(2, 0))
            rm.bind("<Enter>", lambda _e, w=rm: w.configure(fg=ERROR_COLOR))
            rm.bind("<Leave>", lambda _e, w=rm: w.configure(fg=TEXT_SECONDARY))
            rm.bind("<Button-1>", lambda _e, target=hid: _remove_hero(target))

        if count >= MAX_ENEMIES:
            _hide_dropdown()
            draft_var.set("")
            if draft_entry.winfo_ismapped():
                draft_entry.pack_forget()
            if not full_lock_lbl.winfo_ismapped():
                full_lock_lbl.pack(side=tk.LEFT, padx=(4, 4))
        else:
            if full_lock_lbl.winfo_ismapped():
                full_lock_lbl.pack_forget()
            if not draft_entry.winfo_ismapped():
                draft_entry.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(4, 4))

    def _hide_dropdown() -> None:
        if dropdown_frame.winfo_ismapped():
            dropdown_frame.place_forget()

    def _highlight_dropdown(idx: int) -> None:
        nonlocal sug_index
        if not sug_row_widgets:
            return
        sug_index = idx % len(sug_row_widgets)
        for i, (row_f, name_l, sub_l) in enumerate(sug_row_widgets):
            is_sel = i == sug_index
            bg = BG_ELEVATED if is_sel else BG_SURFACE
            fg = ACCENT_GOLD if is_sel else TEXT_PRIMARY
            row_f.configure(bg=bg)
            for child in row_f.winfo_children():
                child.configure(bg=bg)
            name_l.configure(fg=fg)
            if sub_l is not None:
                sub_l.configure(fg=TEXT_SECONDARY if not is_sel else ACCENT_GOLD)

    def _show_dropdown(items: list[dict[str, str]]) -> None:
        nonlocal sug_items, sug_index, sug_row_widgets
        sug_items = items
        sug_index = 0
        sug_row_widgets = []
        for ch in dropdown_frame.winfo_children():
            ch.destroy()
        if not items or len(controller.selected_hero_ids) >= MAX_ENEMIES:
            _hide_dropdown()
            return

        for idx, item in enumerate(items):
            row = tk.Frame(dropdown_frame, bg=BG_SURFACE, padx=8, pady=5, cursor="hand2")
            row.pack(fill=tk.X)
            photo = assets.get("heroes", item["id"])
            if photo is not None:
                icon_w = tk.Label(row, image=photo, bg=BG_SURFACE, bd=0)
            else:
                icon_w = _draw_neutral_placeholder(row, size=24, label=item["name"], circle=True)
            icon_w.pack(side=tk.LEFT, padx=(0, 8))
            name_l = tk.Label(
                row,
                text=item["name"],
                bg=BG_SURFACE,
                fg=TEXT_PRIMARY,
                font=(FONT_FAMILY, 9, "bold"),
            )
            name_l.pack(side=tk.LEFT)
            sub_l: tk.Label | None = None
            if item.get("subtitle"):
                sub_l = tk.Label(
                    row,
                    text=item["subtitle"],
                    bg=BG_SURFACE,
                    fg=TEXT_SECONDARY,
                    font=(FONT_FAMILY, 8),
                )
                sub_l.pack(side=tk.RIGHT, padx=(8, 0))
            sug_row_widgets.append((row, name_l, sub_l))

            def _bind_pick(w: tk.Widget, chosen_id: str = item["id"], row_i: int = idx) -> None:
                w.bind("<Button-1>", lambda _e, cid=chosen_id: _pick_hero_id(cid))
                w.bind("<Motion>", lambda _e, ri=row_i: _highlight_dropdown(ri))

            _bind_pick(row)
            for ch_w in row.winfo_children():
                _bind_pick(ch_w)

        _highlight_dropdown(0)
        win.update_idletasks()
        rel_x = chip_box.winfo_rootx() - win.winfo_rootx()
        rel_y = chip_box.winfo_rooty() - win.winfo_rooty() + chip_box.winfo_height() + 2
        width = max(320, chip_box.winfo_width())
        dropdown_frame.place(x=rel_x, y=rel_y, width=width)
        dropdown_frame.lift()

    def _render_result(view: dict[str, Any]) -> None:
        # 1. Build 6 horizontal item cards
        for w in build_grid.winfo_children():
            w.destroy()
        for col, it in enumerate(view["items"]):
            is_core = int(it["slot"]) <= 4
            card = tk.Frame(
                build_grid,
                bg=BG_SURFACE,
                padx=8,
                pady=3,
                highlightbackground=ACCENT_GOLD if is_core else BORDER_COLOR,
                highlightthickness=1,
            )
            card.grid(row=0, column=col, sticky="nsew", padx=(0 if col == 0 else 4, 0 if col == 5 else 4))

            top_bar = tk.Frame(card, bg=BG_SURFACE)
            top_bar.pack(fill=tk.X, pady=(0, 2))
            tk.Label(
                top_bar,
                text=it["slot_label"],
                bg=ACCENT_GOLD if is_core else BG_ELEVATED,
                fg=ACCENT_TEXT if is_core else TEXT_SECONDARY,
                padx=6,
                pady=1,
                font=(FONT_FAMILY, 8, "bold"),
            ).pack(side=tk.LEFT)
            tk.Label(
                top_bar,
                text="Cốt lõi" if is_core else "Cuối trận",
                bg=BG_SURFACE,
                fg=TEXT_SECONDARY,
                font=(FONT_FAMILY, 7),
            ).pack(side=tk.RIGHT)

            photo = assets.get(item_icon_bucket, it["id"])
            if photo is not None:
                icon_lbl: tk.Widget = tk.Label(card, image=photo, bg=BG_SURFACE, bd=0)
            else:
                icon_lbl = _draw_neutral_placeholder(card, size=item_icon_px, label=it["name"])
            icon_lbl.pack(pady=(0, 2))

            name_lbl = tk.Label(
                card,
                text=it["name"],
                bg=BG_SURFACE,
                fg=TEXT_PRIMARY,
                font=(FONT_FAMILY, 9, "bold"),
                wraplength=132,
                justify=tk.CENTER,
                height=2,
            )
            name_lbl.pack(fill=tk.X, pady=(0, 2))

            price_color = ACCENT_GOLD if it["price_verified"] else TEXT_SECONDARY
            price_lbl = tk.Label(
                card,
                text=it["price_display"],
                bg=BG_SURFACE,
                fg=price_color,
                font=(FONT_FAMILY, 8, "bold" if it["price_verified"] else "normal"),
            )
            price_lbl.pack()

            for tw in (card, icon_lbl, name_lbl, price_lbl):
                DarkTooltip(tw, it["tooltip"])

        # 2. Spells card
        for ch in spell_card.winfo_children():
            ch.destroy()
        tk.Label(spell_card, text="PHÉP BỔ TRỢ", bg=BG_SURFACE, fg=ACCENT_GOLD, font=(FONT_FAMILY, 9, "bold")).pack(
            anchor=tk.W, pady=(0, 6)
        )
        psp = view["primary_spell"]
        p_wrap = tk.Frame(spell_card, bg=BG_ELEVATED, padx=8, pady=6)
        p_wrap.pack(fill=tk.X, pady=(0, 6))
        sp_photo = assets.get("spells", psp["id"])
        if sp_photo is not None:
            sp_w: tk.Widget = tk.Label(p_wrap, image=sp_photo, bg=BG_ELEVATED, bd=0)
        else:
            sp_w = _draw_neutral_placeholder(p_wrap, size=44, label=psp["name"])
        sp_w.pack(side=tk.LEFT, padx=(0, 8))
        p_txt = tk.Frame(p_wrap, bg=BG_ELEVATED)
        p_txt.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        tk.Label(p_txt, text="Chính", bg=BG_ELEVATED, fg=ACCENT_GOLD, font=(FONT_FAMILY, 7, "bold")).pack(anchor=tk.W)
        tk.Label(p_txt, text=psp["name"], bg=BG_ELEVATED, fg=TEXT_PRIMARY, font=(FONT_FAMILY, 10, "bold")).pack(
            anchor=tk.W
        )
        DarkTooltip(p_wrap, psp["tooltip"])

        alt = view["alt_spell"]
        if alt:
            alt_wrap = tk.Frame(spell_card, bg=BG_ELEVATED, padx=8, pady=5)
            alt_wrap.pack(fill=tk.X)
            alt_photo = assets.get("spells_sm", alt["id"])
            if alt_photo is not None:
                tk.Label(alt_wrap, image=alt_photo, bg=BG_ELEVATED, bd=0).pack(side=tk.LEFT, padx=(0, 8))
            else:
                _draw_neutral_placeholder(alt_wrap, size=28, label=alt["name"]).pack(side=tk.LEFT, padx=(0, 8))
            alt_txt = tk.Frame(alt_wrap, bg=BG_ELEVATED)
            alt_txt.pack(side=tk.LEFT, fill=tk.X, expand=True)
            tk.Label(alt_txt, text="Thay thế", bg=BG_ELEVATED, fg=TEXT_SECONDARY, font=(FONT_FAMILY, 7)).pack(anchor=tk.W)
            tk.Label(
                alt_txt,
                text=alt["name"],
                bg=BG_ELEVATED,
                fg=TEXT_PRIMARY,
                font=(FONT_FAMILY, 8, "bold"),
            ).pack(anchor=tk.W)
            if alt.get("note"):
                DarkTooltip(alt_wrap, f"{alt['name']}: {alt['note']}")

        # 3. Enchantments card (Main 3 tiers + 2 Sub-branch nodes separate)
        for ch in ench_card.winfo_children():
            ch.destroy()
        ench = view["enchantments"]
        tk.Label(ench_card, text="PHÙ HIỆU", bg=BG_SURFACE, fg=ACCENT_GOLD, font=(FONT_FAMILY, 9, "bold")).pack(
            anchor=tk.W, pady=(0, 4)
        )
        ench_cols = tk.Frame(ench_card, bg=BG_SURFACE)
        ench_cols.pack(fill=tk.BOTH, expand=True)
        ench_cols.columnconfigure(0, weight=58)
        ench_cols.columnconfigure(1, weight=42)

        main_col = tk.Frame(ench_cols, bg=BG_ELEVATED, padx=8, pady=3)
        main_col.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        tk.Label(
            main_col,
            text=f"Nhánh chính · {ench['main_branch_name']}",
            bg=BG_ELEVATED,
            fg=ACCENT_GOLD,
            font=(FONT_FAMILY, 8, "bold"),
        ).pack(anchor=tk.W, pady=(0, 1))

        for node in ench["main_nodes"]:
            is_ks = node["is_keystone"]
            nrow = tk.Frame(main_col, bg=BG_ELEVATED)
            nrow.pack(fill=tk.X, pady=0)
            cat = "enchantments_lg" if is_ks else "enchantments"
            sz = 44 if is_ks else 32
            nphoto = assets.get(cat, node["id"])
            if nphoto is not None:
                nw: tk.Widget = tk.Label(nrow, image=nphoto, bg=BG_ELEVATED, bd=0)
            else:
                nw = _draw_neutral_placeholder(
                    nrow,
                    size=sz,
                    label=node["name"],
                    border=ACCENT_GOLD if is_ks else BORDER_COLOR,
                    circle=True,
                )
            nw.pack(side=tk.LEFT, padx=(0, 8))
            ntxt = tk.Frame(nrow, bg=BG_ELEVATED)
            ntxt.pack(side=tk.LEFT, fill=tk.X, expand=True)
            tk.Label(
                ntxt,
                text="Cấp 3 · Cốt lõi" if is_ks else f"Cấp {node['tier']}",
                bg=BG_ELEVATED,
                fg=ACCENT_GOLD if is_ks else TEXT_SECONDARY,
                font=(FONT_FAMILY, 7, "bold" if is_ks else "normal"),
            ).pack(anchor=tk.W)
            tk.Label(
                ntxt,
                text=node["name"],
                bg=BG_ELEVATED,
                fg=TEXT_PRIMARY,
                font=(FONT_FAMILY, 9, "bold"),
            ).pack(anchor=tk.W)
            for tw in (nrow, nw, ntxt):
                DarkTooltip(tw, node["tooltip"])

        sub_col = tk.Frame(ench_cols, bg=BG_ELEVATED, padx=8, pady=4)
        sub_col.grid(row=0, column=1, sticky="nsew")
        tk.Label(
            sub_col,
            text="Nhánh phụ",
            bg=BG_ELEVATED,
            fg=TEXT_SECONDARY,
            font=(FONT_FAMILY, 8, "bold"),
        ).pack(anchor=tk.W, pady=(0, 2))

        for snode in ench["sub_nodes"]:
            srow = tk.Frame(sub_col, bg=BG_ELEVATED)
            srow.pack(fill=tk.X, pady=3)
            sphoto = assets.get("enchantments", snode["id"])
            if sphoto is not None:
                sw: tk.Widget = tk.Label(srow, image=sphoto, bg=BG_ELEVATED, bd=0)
            else:
                sw = _draw_neutral_placeholder(srow, size=34, label=snode["name"], circle=True)
            sw.pack(side=tk.LEFT, padx=(0, 6))
            stxt = tk.Frame(srow, bg=BG_ELEVATED)
            stxt.pack(side=tk.LEFT, fill=tk.X, expand=True)
            tk.Label(
                stxt,
                text=snode["branch_name"],
                bg=BG_ELEVATED,
                fg=TEXT_SECONDARY,
                font=(FONT_FAMILY, 7),
            ).pack(anchor=tk.W)
            tk.Label(
                stxt,
                text=snode["name"],
                bg=BG_ELEVATED,
                fg=TEXT_PRIMARY,
                font=(FONT_FAMILY, 9, "bold"),
            ).pack(anchor=tk.W)
            for tw in (srow, sw, stxt):
                DarkTooltip(tw, snode["tooltip"])

        # 4. Runes card and totals for the selected client page.
        for ch in rune_card.winfo_children():
            ch.destroy()
        rune_title = f"BẢNG NGỌC · {view['rune_page']}" if view["rune_page"] else "BẢNG NGỌC"
        tk.Label(rune_card, text=rune_title, bg=BG_SURFACE, fg=ACCENT_GOLD, font=(FONT_FAMILY, 9, "bold")).pack(
            anchor=tk.W, pady=(0, 4)
        )
        color_accent = {"red": RUNE_RED, "purple": RUNE_PURPLE, "green": RUNE_GREEN}
        for ckey in ("red", "purple", "green"):
            grp = view["runes"][ckey]
            grow = tk.Frame(rune_card, bg=BG_ELEVATED, padx=6, pady=1)
            grow.pack(fill=tk.X, pady=(0, 1))

            left_badge = tk.Frame(grow, bg=BG_ELEVATED, width=76)
            left_badge.pack(side=tk.LEFT, fill=tk.Y, padx=(0, 4))
            left_badge.pack_propagate(False)
            tk.Label(
                left_badge,
                text=f"● {grp['label']} ({grp['total']})",
                bg=BG_ELEVATED,
                fg=color_accent[ckey],
                font=(FONT_FAMILY, 8, "bold"),
                anchor=tk.W,
            ).pack(anchor=tk.W, expand=True)

            right_entries = tk.Frame(grow, bg=BG_ELEVATED)
            right_entries.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
            for entry in grp["entries"]:
                erow = tk.Frame(right_entries, bg=BG_ELEVATED)
                erow.pack(fill=tk.X, pady=0)
                rphoto = assets.get("runes", entry["id"])
                if rphoto is not None:
                    rw: tk.Widget = tk.Label(erow, image=rphoto, bg=BG_ELEVATED, bd=0)
                else:
                    rw = _draw_neutral_placeholder(erow, size=26, label=entry["short_name"])
                rw.pack(side=tk.LEFT, padx=(0, 5))
                cnt_badge = tk.Label(
                    erow,
                    text=f"x{entry['count']}",
                    bg=BG_SURFACE,
                    fg=ACCENT_GOLD,
                    padx=4,
                    pady=0,
                    font=(FONT_FAMILY, 8, "bold"),
                )
                cnt_badge.pack(side=tk.LEFT, padx=(0, 5))
                rname = tk.Label(
                    erow,
                    text=entry["short_name"],
                    bg=BG_ELEVATED,
                    fg=TEXT_PRIMARY,
                    font=(FONT_FAMILY, 8, "bold"),
                    anchor=tk.W,
                )
                rname.pack(side=tk.LEFT, fill=tk.X, expand=True)
                for tw in (erow, rw, cnt_badge, rname):
                    DarkTooltip(tw, entry["tooltip"])

        totals_box = tk.Frame(
            rune_card,
            bg=BG_SURFACE,
            padx=6,
            pady=2,
            highlightbackground=BORDER_COLOR,
            highlightthickness=1,
        )
        totals_box.pack(fill=tk.X, pady=(1, 0))
        tot_left = tk.Frame(totals_box, bg=BG_SURFACE, width=76)
        tot_left.pack(side=tk.LEFT, fill=tk.Y, padx=(0, 4))
        tot_left.pack_propagate(False)
        tk.Label(
            tot_left,
            text="TỔNG",
            bg=BG_SURFACE,
            fg=ACCENT_GOLD,
            font=(FONT_FAMILY, 8, "bold"),
            anchor=tk.W,
        ).pack(anchor=tk.W, expand=True)
        totals_lbl = tk.Label(
            totals_box,
            text=view.get("rune_totals_text", ""),
            bg=BG_SURFACE,
            fg=TEXT_PRIMARY,
            font=(FONT_FAMILY, 8),
            wraplength=265,
            justify=tk.LEFT,
            anchor=tk.W,
        )
        totals_lbl.pack(side=tk.LEFT, fill=tk.X, expand=True)
        totals_tip = "Tổng thuộc tính bảng ngọc (30 viên):\n" + "\n".join(
            f"• {t['text']}" for t in view.get("rune_totals", [])
        )
        for tw in (totals_box, tot_left, totals_lbl):
            DarkTooltip(tw, totals_tip)

        # 5. Tactics card (verbatim from engine, zero word counter)
        meta_parts = [f"{view['patch_id']}", f"{view['latency_ms']:.0f} ms"]
        if view["missing_enemy_slots"] > 0:
            meta_parts.insert(0, f"Thiếu {view['missing_enemy_slots']} vị trí địch")
        tactic_meta_lbl.configure(text=" · ".join(meta_parts))
        tactic_body_lbl.configure(text=view["tactic"], fg=TEXT_PRIMARY)

        # 6. Detailed analysis box (in expandable Advanced panel)
        detail_box.configure(state=tk.NORMAL)
        detail_box.delete("1.0", tk.END)
        detail_box.insert("1.0", view["detail"] or "Bật 'Giải thích chi tiết' rồi bấm Tư vấn để xem phân tích mốc vàng và chỉ số mô phỏng.")
        detail_box.configure(state=tk.DISABLED)
        _sync_scrollregion()

    # =========================================================================
    # INTERACTION CONTROLLERS
    # =========================================================================
    def _on_context_change() -> None:
        controller.mark_context_changed()
        _update_status_ui()

    def _pick_hero_id(hero_id: str) -> None:
        ok, _err = controller.add_hero_by_id(hero_id)
        draft_var.set("")
        _hide_dropdown()
        _render_chips()
        _update_status_ui()
        if ok and len(controller.selected_hero_ids) < MAX_ENEMIES:
            draft_entry.focus_set()

    def _remove_hero(hero_id: str) -> None:
        controller.remove_hero_by_id(hero_id)
        _hide_dropdown()
        _render_chips()
        _update_status_ui()
        if len(controller.selected_hero_ids) < MAX_ENEMIES:
            draft_entry.focus_set()

    def _clear_all_heroes(_event: Any = None) -> None:
        controller.clear_heroes()
        draft_var.set("")
        _hide_dropdown()
        _render_chips()
        _clear_cards_placeholder()
        _update_status_ui()
        draft_entry.focus_set()

    clear_all_btn.bind("<Button-1>", _clear_all_heroes)
    chip_box.bind("<Button-1>", lambda _e: draft_entry.focus_set() if len(controller.selected_hero_ids) < MAX_ENEMIES else None)

    def _trigger_submit(*, preset_id: str | None = None) -> None:
        _hide_dropdown()
        pending = draft_var.get()
        if pending.strip():
            added, add_err = controller.add_heroes_from_text(pending)
            if add_err:
                _clear_cards_placeholder("Đầu vào chưa hợp lệ — kết quả cũ đã được xóa.")
                _update_status_ui()
                return
            if added:
                draft_var.set("")
                _render_chips()

        seq = controller.begin_request()
        _update_status_ui()
        fast_val = fast_var.get()
        explain_val = explain_var.get() or (not fast_val)
        fed_val = fed_var.get()
        phase_val = phase_var.get()
        state_val = state_var.get()
        gold_val = gold_var.get()

        def _worker() -> None:
            with submit_lock:
                resp, err = controller.submit_selected(
                    fast_draft=fast_val,
                    explain=explain_val,
                    fed_text=fed_val,
                    game_phase=phase_val,
                    match_state=state_val,
                    current_gold=gold_val,
                    preset=preset_id,
                )
            view = controller.build_structured_view(resp, fast_draft=fast_val, explain=explain_val) if resp else None

            def _apply_on_main() -> None:
                if not controller.is_latest_request(seq):
                    return
                if err or view is None:
                    _clear_cards_placeholder("Không thể hoàn tất tư vấn — kiểm tra lại đội hình hoặc ngữ cảnh.")
                    _update_status_ui()
                    return
                _render_result(view)
                _update_status_ui()

            win.after(0, _apply_on_main)

        threading.Thread(target=_worker, daemon=True).start()

    advise_btn.configure(command=lambda: _trigger_submit())

    def _toggle_advanced(_event: Any = None) -> None:
        is_open = not adv_expanded.get()
        adv_expanded.set(is_open)
        if is_open:
            adv_toggle_btn.configure(text="▾ Thông tin nâng cao (Ngữ cảnh, Cấu hình lưu sẵn, Giải thích & Nhật ký)", fg=ACCENT_GOLD)
            adv_panel.pack(fill=tk.X)
        else:
            adv_toggle_btn.configure(text="▸ Thông tin nâng cao (Ngữ cảnh, Cấu hình lưu sẵn, Giải thích & Nhật ký)", fg=TEXT_SECONDARY)
            adv_panel.pack_forget()
        win.after_idle(_sync_scrollregion)

    adv_toggle_btn.bind("<Button-1>", _toggle_advanced)

    # Draft keyboard & paste bindings
    def _on_draft_key_release(event: Any) -> None:
        if event.keysym in {"Return", "Down", "Up", "Escape", "Tab", "Shift_L", "Shift_R", "Control_L", "Control_R"}:
            return
        txt = draft_var.get()
        if "," in txt:
            added, err = controller.add_heroes_from_text(txt)
            if err:
                _hide_dropdown()
                _clear_cards_placeholder("Danh sách dán chưa hợp lệ — kết quả cũ đã được xóa.")
                _update_status_ui()
                return
            if added:
                draft_var.set("")
                _hide_dropdown()
                _render_chips()
                _update_status_ui()
                return
        controller.mark_typing(bool(txt.strip()))
        _update_status_ui()
        matches = controller.suggest_draft_heroes(txt, limit=7)
        _show_dropdown(matches)

    def _on_draft_enter(_event: Any = None) -> str:
        if dropdown_frame.winfo_ismapped() and sug_items and 0 <= sug_index < len(sug_items):
            _pick_hero_id(sug_items[sug_index]["id"])
            return "break"
        pending = draft_var.get().strip()
        if pending:
            added, err = controller.add_heroes_from_text(pending)
            if err:
                _hide_dropdown()
                _clear_cards_placeholder("Tên tướng chưa xác định — chọn biến thể rõ ràng từ gợi ý.")
                _update_status_ui()
                return "break"
            if added:
                draft_var.set("")
                _hide_dropdown()
                _render_chips()
                _update_status_ui()
                return "break"
        if controller.selected_hero_ids:
            _trigger_submit()
        return "break"

    def _on_draft_tab(_event: Any = None) -> str | None:
        if dropdown_frame.winfo_ismapped() and sug_items and 0 <= sug_index < len(sug_items):
            _pick_hero_id(sug_items[sug_index]["id"])
            return "break"
        return None

    def _on_draft_down(_event: Any = None) -> str | None:
        if dropdown_frame.winfo_ismapped() and sug_items:
            _highlight_dropdown(sug_index + 1)
            return "break"
        return None

    def _on_draft_up(_event: Any = None) -> str | None:
        if dropdown_frame.winfo_ismapped() and sug_items:
            _highlight_dropdown(sug_index - 1)
            return "break"
        return None

    def _on_draft_escape(_event: Any = None) -> str:
        _hide_dropdown()
        return "break"

    def _on_draft_backspace(_event: Any = None) -> str | None:
        if not draft_var.get():
            removed = controller.remove_last_hero()
            if removed:
                _hide_dropdown()
                _render_chips()
                _update_status_ui()
                return "break"
        return None

    def _on_draft_paste(_event: Any = None) -> None:
        def _after_paste() -> None:
            txt = draft_var.get()
            if "," in txt:
                added, err = controller.add_heroes_from_text(txt)
                if err:
                    _hide_dropdown()
                    _clear_cards_placeholder("Danh sách dán chưa hợp lệ — kết quả cũ đã được xóa.")
                    _update_status_ui()
                elif added:
                    draft_var.set("")
                    _hide_dropdown()
                    _render_chips()
                    _update_status_ui()
        win.after(5, _after_paste)

    draft_entry.bind("<KeyRelease>", _on_draft_key_release)
    draft_entry.bind("<Return>", _on_draft_enter)
    draft_entry.bind("<Tab>", _on_draft_tab)
    draft_entry.bind("<Down>", _on_draft_down)
    draft_entry.bind("<Up>", _on_draft_up)
    draft_entry.bind("<Escape>", _on_draft_escape)
    draft_entry.bind("<BackSpace>", _on_draft_backspace)
    draft_entry.bind("<<Paste>>", _on_draft_paste)

    # =========================================================================
    # FEEDBACK & HISTORY MODALS (PRESERVING ALL USER DATA)
    # =========================================================================
    def _open_feedback_dialog() -> None:
        if not controller.can_record_feedback() or controller.last_response is None:
            return
        resp = controller.last_response
        enemies_prefill = [controller.hero_display_name(e["id"]) for e in resp.enemies]
        rec_items = [it.name for it in resp.items]

        dlg = tk.Toplevel(win)
        dlg.title("Ghi nhận phản hồi sau trận")
        dlg.geometry("560x440")
        dlg.configure(bg=BG_ROOT)
        dlg.transient(win)
        dlg.grab_set()

        frm = tk.Frame(dlg, bg=BG_ROOT, padx=14, pady=12)
        frm.pack(fill=tk.BOTH, expand=True)

        tk.Label(
            frm,
            text="Chỉ lưu dữ liệu kiểm định cục bộ — không tự động thay đổi thuật toán theo thắng/thua.",
            bg=BG_SURFACE,
            fg=ACCENT_GOLD,
            highlightbackground=BORDER_COLOR,
            highlightthickness=1,
            padx=10,
            pady=6,
            anchor=tk.W,
            font=(FONT_FAMILY, 9, "bold"),
        ).pack(fill=tk.X, pady=(0, 10))

        fb_enemies_var = tk.StringVar(value=", ".join(enemies_prefill))
        fb_rec_var = tk.StringVar(value=", ".join(rec_items))
        fb_actual_var = tk.StringVar(value=", ".join(rec_items))
        fb_outcome_var = tk.StringVar(value="Thắng")
        fb_phase_var = tk.StringVar(value="Không thiếu")
        fb_hardest_var = tk.StringVar(value="")
        fb_unfit_var = tk.StringVar(value="")
        fb_notes_var = tk.StringVar(value="")

        grid = tk.Frame(frm, bg=BG_ROOT)
        grid.pack(fill=tk.BOTH, expand=True)
        grid.columnconfigure(1, weight=1)

        def _dark_entry(var: tk.StringVar) -> tk.Entry:
            return tk.Entry(
                grid,
                textvariable=var,
                bg=BG_ELEVATED,
                fg=TEXT_PRIMARY,
                insertbackground=ACCENT_GOLD,
                relief=tk.FLAT,
                font=(FONT_FAMILY, 9),
            )

        rows_spec = [
            ("Đội hình địch:", _dark_entry(fb_enemies_var)),
            ("Build đề xuất:", _dark_entry(fb_rec_var)),
            ("Build thực tế đã lên:", _dark_entry(fb_actual_var)),
            (
                "Kết quả trận:",
                ttk.Combobox(grid, textvariable=fb_outcome_var, values=("Thắng", "Thua"), state="readonly", style="Dark.TCombobox"),
            ),
            (
                "Giai đoạn thiếu chống chịu:",
                ttk.Combobox(
                    grid,
                    textvariable=fb_phase_var,
                    values=("Không thiếu", "Đầu trận", "Giữa trận (mốc 3–4)", "Cuối trận"),
                    state="readonly",
                    style="Dark.TCombobox",
                ),
            ),
            (
                "Tướng địch khó nhất:",
                ttk.Combobox(grid, textvariable=fb_hardest_var, values=("", *enemies_prefill), style="Dark.TCombobox"),
            ),
            (
                "Trang bị chưa phù hợp:",
                ttk.Combobox(grid, textvariable=fb_unfit_var, values=("", *rec_items), style="Dark.TCombobox"),
            ),
            ("Nhận xét tùy chọn:", _dark_entry(fb_notes_var)),
        ]
        for r_idx, (lbl, widget) in enumerate(rows_spec):
            tk.Label(grid, text=lbl, bg=BG_ROOT, fg=TEXT_SECONDARY, font=(FONT_FAMILY, 9)).grid(
                row=r_idx, column=0, sticky=tk.W, pady=5, padx=(0, 10)
            )
            widget.grid(row=r_idx, column=1, sticky=tk.EW, pady=5)

        def _save_fb() -> None:
            outcome_map = {"Thắng": "win", "Thua": "loss"}
            phase_map = {
                "Không thiếu": "none",
                "Đầu trận": "early",
                "Giữa trận (mốc 3–4)": "mid_slot3_4",
                "Cuối trận": "late",
            }
            log_path = resolve_feedback_log_path(bundle_root)
            save_voluntary_feedback(
                log_path,
                {
                    "patch_id": controller.engine.knowledge.patch_id,
                    "enemies": [x.strip() for x in fb_enemies_var.get().split(",") if x.strip()],
                    "recommended_items": [x.strip() for x in fb_rec_var.get().split(",") if x.strip()],
                    "actual_items": [x.strip() for x in fb_actual_var.get().split(",") if x.strip()],
                    "outcome": outcome_map.get(fb_outcome_var.get(), "win"),
                    "weak_phase": phase_map.get(fb_phase_var.get(), "none"),
                    "hardest_enemy": fb_hardest_var.get(),
                    "unsuitable_item": fb_unfit_var.get(),
                    "notes": fb_notes_var.get(),
                },
            )
            state_badge.configure(text=f"● Đã lưu phản hồi ({log_path.name})", fg=SUCCESS_COLOR)
            dlg.destroy()

        btn_bar = tk.Frame(frm, bg=BG_ROOT)
        btn_bar.pack(fill=tk.X, pady=(10, 0))
        tk.Button(
            btn_bar,
            text="Lưu phản hồi",
            bg=ACCENT_GOLD,
            fg=ACCENT_TEXT,
            relief=tk.FLAT,
            padx=14,
            pady=5,
            cursor="hand2",
            font=(FONT_FAMILY, 9, "bold"),
            command=_save_fb,
        ).pack(side=tk.RIGHT, padx=(8, 0))
        tk.Button(
            btn_bar,
            text="Hủy",
            bg=BG_ELEVATED,
            fg=TEXT_PRIMARY,
            relief=tk.FLAT,
            padx=14,
            pady=5,
            cursor="hand2",
            font=(FONT_FAMILY, 9),
            command=dlg.destroy,
        ).pack(side=tk.RIGHT)

    def _open_history_dialog() -> None:
        log_path = resolve_feedback_log_path(bundle_root)
        rows = load_feedback_history(log_path)
        dlg = tk.Toplevel(win)
        dlg.title("Nhật ký trận đấu đã lưu")
        dlg.geometry("680x440")
        dlg.configure(bg=BG_ROOT)
        dlg.transient(win)

        frm = tk.Frame(dlg, bg=BG_ROOT, padx=14, pady=12)
        frm.pack(fill=tk.BOTH, expand=True)
        tk.Label(
            frm,
            text=f"Nguồn: {log_path} ({len(rows)} bản ghi gần nhất)",
            bg=BG_ROOT,
            fg=TEXT_SECONDARY,
            font=(FONT_FAMILY, 8),
        ).pack(anchor=tk.W, pady=(0, 8))

        box = tk.Text(
            frm,
            wrap=tk.WORD,
            bg=BG_SURFACE,
            fg=TEXT_PRIMARY,
            relief=tk.FLAT,
            padx=10,
            pady=8,
            font=(FONT_FAMILY, 9),
        )
        box.pack(fill=tk.BOTH, expand=True)
        if not rows:
            box.insert("1.0", "Chưa có nhật ký trận đấu nào được ghi nhận.")
        else:
            lines = []
            for idx, r in enumerate(rows, 1):
                res_vi = "Thắng" if r.get("outcome") == "win" else "Thua"
                lines.append(
                    f"#{idx} [{r.get('timestamp_utc', '')[:16].replace('T', ' ')}] {res_vi} | "
                    f"Địch: {', '.join(r.get('enemies', []))}\n"
                    f"   Đề xuất: {', '.join(r.get('recommended_items', []))}\n"
                    f"   Thực tế: {', '.join(r.get('actual_items', []))}"
                    + (f"\n   Ghi chú: {r['notes']}" if r.get("notes") else "")
                )
            box.insert("1.0", "\n\n".join(lines))
        box.configure(state=tk.DISABLED)

    feedback_btn.configure(command=_open_feedback_dialog)
    history_btn.configure(command=_open_history_dialog)

    # Initial clean render
    _render_chips()
    _clear_cards_placeholder()
    _update_status_ui()

    if initial_query and capture_mode != "autocomplete":
        added, err = controller.add_heroes_from_text(initial_query)
        if not err and added:
            _render_chips()
            resp, s_err = controller.submit_selected(fast_draft=True, explain=False)
            if not s_err and resp is not None:
                _render_result(controller.build_structured_view(resp, fast_draft=True, explain=False))
                _update_status_ui()

    if capture_mode and capture_out is not None:
        def _run_capture_sequence() -> None:
            try:
                if capture_mode == "empty":
                    pass
                elif capture_mode == "autocomplete":
                    controller.add_hero_by_id("tulen")
                    controller.add_hero_by_id("hayate")
                    _render_chips()
                    draft_var.set("Flow")
                    controller.mark_typing(True)
                    _update_status_ui()
                    matches = controller.suggest_draft_heroes("Flow", limit=7)
                    _show_dropdown(matches)
                elif capture_mode == "result5":
                    q = initial_query or "Tulen, Hayate, Florentino, Nakroth, Helen"
                    controller.add_heroes_from_text(q)
                    _render_chips()
                    resp, _ = controller.submit_selected(fast_draft=True, explain=False)
                    if resp is not None:
                        _render_result(controller.build_structured_view(resp, fast_draft=True, explain=False))
                        _update_status_ui()
                win.update_idletasks()
                win.update()
                win.after(180, lambda: (_capture_window_png(win, capture_out), win.destroy()))
            except Exception as exc:
                print(f"Capture failed: {exc}", file=sys.stderr)
                win.destroy()

        win.after(220, _run_capture_sequence)
    else:
        win.after(120, lambda: (win.lift(), draft_entry.focus_force()))

    win.mainloop()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Thane Intelligence Engine — Desktop UI Release")
    parser.add_argument("--parity-out", type=Path, default=None, help="Run headless offline parity export to JSON")
    parser.add_argument("--parity-cases", type=Path, default=None, help="Optional holdout JSON cases for parity export")
    parser.add_argument("--initial-query", type=str, default=None, help="Pre-populate and render query on startup")
    parser.add_argument("--capture-screenshot", nargs=2, metavar=("MODE", "OUT_PNG"), default=None, help=argparse.SUPPRESS)
    parser.add_argument("--window-size", type=str, default=None, help="Optional WxH window size for verification")
    args = parser.parse_args(argv)
    bundle_root = resolve_bundle_root()
    if args.parity_out is not None:
        return run_parity_export(bundle_root, args.parity_out, cases_path=args.parity_cases)
    cap_mode = args.capture_screenshot[0] if args.capture_screenshot else None
    cap_out = Path(args.capture_screenshot[1]) if args.capture_screenshot else None
    return launch_beta_desktop(
        bundle_root,
        initial_query=args.initial_query,
        capture_mode=cap_mode,
        capture_out=cap_out,
        window_size=args.window_size,
    )


if __name__ == "__main__":
    raise SystemExit(main())
