"""Build-time offline asset preparation for Thane Intelligence Engine UI Release.

Downloads official Liên Quân Mobile VN icons referenced in the local curated index
(.local/upstream/data + .local/fast-draft-icon-review + Edras portrait on Garena VN),
renders crisp DPI-ready PNGs (for runtime loading via pure Tkinter PhotoImage without Pillow),
and records source attribution & coverage in packaging/assets/MANIFEST.json.
"""

from __future__ import annotations

import json
import shutil
from concurrent.futures import ThreadPoolExecutor, as_completed
from io import BytesIO
from pathlib import Path
from typing import Any

import httpx
from PIL import Image, ImageDraw, ImageOps

from item_build.engine.knowledge import KnowledgeAdapter
from item_build.retrieval import normalize

ROOT = Path(__file__).resolve().parents[1]
UPSTREAM_DATA = ROOT / ".local" / "upstream" / "data"
CACHE_DIR = ROOT / ".local" / "asset_download_cache"
ASSETS_DIR = ROOT / "packaging" / "assets"

EDRAS_OFFICIAL_PORTRAIT = "https://lienquan.garena.vn/wp-content/uploads/2025/10/edrashead-2.jpg"
OFFICIAL_ENCHANTMENT_FALLBACK_URLS = {
    "cuu-vien": "https://lienquan.garena.vn/wp-content/uploads/2026/09/unnamed-3.png",
    "san-nha": "https://lienquan.garena.vn/wp-content/uploads/2026/09/unnamed-2.png",
}
LOCAL_ITEM_FALLBACKS = {
    "khien-thanh-quang": ROOT / ".local" / "fast-draft-icon-review" / "khien-thanh-quang.png",
}

BORDER_HEX = (41, 56, 77, 255)  # #29384D
GOLD_HEX = (214, 181, 121, 255)  # #D6B579


def _rounded_square(img: Image.Image, size: int, radius: int, border_rgba: tuple[int, int, int, int] | None = None, border_px: int = 2) -> Image.Image:
    scale = 4
    w = size * scale
    fitted = ImageOps.fit(img.convert("RGBA"), (w, w), method=Image.Resampling.LANCZOS)
    mask = Image.new("L", (w, w), 0)
    draw = ImageDraw.Draw(mask)
    draw.rounded_rectangle((0, 0, w - 1, w - 1), radius=radius * scale, fill=255)
    out = Image.new("RGBA", (w, w), (0, 0, 0, 0))
    out.paste(fitted, (0, 0), mask)
    if border_rgba is not None and border_px > 0:
        bdraw = ImageDraw.Draw(out)
        bw = border_px * scale
        bdraw.rounded_rectangle(
            (bw // 2, bw // 2, w - 1 - bw // 2, w - 1 - bw // 2),
            radius=radius * scale,
            outline=border_rgba,
            width=bw,
        )
    return out.resize((size, size), Image.Resampling.LANCZOS)


def _circle_crop(img: Image.Image, size: int, border_rgba: tuple[int, int, int, int] | None = None, border_px: int = 2) -> Image.Image:
    scale = 4
    w = size * scale
    fitted = ImageOps.fit(img.convert("RGBA"), (w, w), method=Image.Resampling.LANCZOS)
    mask = Image.new("L", (w, w), 0)
    draw = ImageDraw.Draw(mask)
    draw.ellipse((0, 0, w - 1, w - 1), fill=255)
    out = Image.new("RGBA", (w, w), (0, 0, 0, 0))
    out.paste(fitted, (0, 0), mask)
    if border_rgba is not None and border_px > 0:
        bdraw = ImageDraw.Draw(out)
        bw = border_px * scale
        bdraw.ellipse((bw // 2, bw // 2, w - 1 - bw // 2, w - 1 - bw // 2), outline=border_rgba, width=bw)
    return out.resize((size, size), Image.Resampling.LANCZOS)


def _download_one(client: httpx.Client, key: str, url: str) -> tuple[str, Image.Image | None, str | None]:
    safe = key.replace("/", "_")
    cache_path = CACHE_DIR / f"{safe}.bin"
    try:
        if cache_path.exists() and cache_path.stat().st_size > 128:
            raw = cache_path.read_bytes()
        else:
            resp = client.get(url, timeout=15.0, follow_redirects=True)
            resp.raise_for_status()
            raw = resp.content
            cache_path.write_bytes(raw)
        img = Image.open(BytesIO(raw))
        img.load()
        return key, img, None
    except Exception as exc:
        return key, None, str(exc)


def prepare_assets() -> dict[str, Any]:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    if ASSETS_DIR.exists():
        shutil.rmtree(ASSETS_DIR)
    subdirs = [
        "items_64",
        "items_72",
        "items_80",
        "heroes",
        "spells",
        "spells_sm",
        "enchantments",
        "enchantments_lg",
        "runes",
    ]
    for sub in subdirs:
        (ASSETS_DIR / sub).mkdir(parents=True, exist_ok=True)

    knowledge = KnowledgeAdapter(ROOT)
    heroes_up = json.loads((UPSTREAM_DATA / "heroes.json").read_text(encoding="utf-8"))
    items_up = json.loads((UPSTREAM_DATA / "items.json").read_text(encoding="utf-8"))
    spells_up = json.loads((UPSTREAM_DATA / "spells.json").read_text(encoding="utf-8"))
    runes_up = json.loads((UPSTREAM_DATA / "runes.json").read_text(encoding="utf-8"))
    badges_up = json.loads((UPSTREAM_DATA / "badges.json").read_text(encoding="utf-8"))

    # Build source URL maps
    hero_urls: dict[str, str] = {h["slug"]: h["portrait"] for h in heroes_up if h.get("portrait")}
    hero_urls["edras"] = EDRAS_OFFICIAL_PORTRAIT

    item_urls: dict[str, str] = {i["slug"]: i["icon"] for i in items_up if i.get("icon")}
    spell_urls: dict[str, str] = {s["slug"]: s["icon"] for s in spells_up if s.get("icon")}

    rune_by_slug = {r["slug"]: r.get("icon") for r in runes_up if r.get("icon")}
    rune_by_norm = {normalize(r["name"]): r.get("icon") for r in runes_up if r.get("icon")}
    rune_urls: dict[str, str] = {}
    for rid, r in knowledge.runes.items():
        u = rune_by_slug.get(rid) or rune_by_norm.get(normalize(r.name))
        if u:
            rune_urls[rid] = u

    badge_by_slug = {b["slug"]: b for b in badges_up}
    ench_urls: dict[str, str] = {}
    for bid, branch in knowledge.enchantments.items():
        bup = badge_by_slug.get(bid, {})
        by_norm: dict[str, str] = {}
        for grp in bup.get("groups", []):
            for sk in grp.get("skills", []):
                if sk.get("icon"):
                    by_norm[normalize(sk["name"])] = sk["icon"]
        for nodes in branch.tiers.values():
            for nid in nodes:
                u = by_norm.get(normalize(nid)) or OFFICIAL_ENCHANTMENT_FALLBACK_URLS.get(nid)
                if u:
                    ench_urls[nid] = u

    tasks: list[tuple[str, str]] = []
    for hid in sorted(knowledge.repo.groups["heroes"]):
        if hid in hero_urls:
            tasks.append((f"hero:{hid}", hero_urls[hid]))
    for iid in sorted(knowledge.items):
        if iid in item_urls:
            tasks.append((f"item:{iid}", item_urls[iid]))
    for sid in sorted(knowledge.spells):
        if sid in spell_urls:
            tasks.append((f"spell:{sid}", spell_urls[sid]))
    for nid, u in sorted(ench_urls.items()):
        tasks.append((f"ench:{nid}", u))
    for rid, u in sorted(rune_urls.items()):
        tasks.append((f"rune:{rid}", u))

    images: dict[str, Image.Image] = {}
    failures: dict[str, str] = {}
    with httpx.Client(headers={"User-Agent": "ThaneIntelligenceEngineAssetPrep/1.0"}) as client:
        with ThreadPoolExecutor(max_workers=12) as pool:
            futs = [pool.submit(_download_one, client, k, u) for k, u in tasks]
            for fut in as_completed(futs):
                k, img, err = fut.result()
                if img is not None:
                    images[k] = img
                else:
                    failures[k] = err or "unknown error"

    # Local item fallback for khien-thanh-quang
    for iid, lpath in LOCAL_ITEM_FALLBACKS.items():
        if f"item:{iid}" not in images and lpath.exists():
            img = Image.open(lpath)
            img.load()
            images[f"item:{iid}"] = img

    manifest_entries: dict[str, dict[str, Any]] = {}

    # 1. Items (64, 72, 80)
    item_ok, item_missing = [], []
    for iid in sorted(knowledge.items):
        img = images.get(f"item:{iid}")
        if img is None:
            item_missing.append(iid)
            continue
        item_ok.append(iid)
        for sz in (64, 72, 80):
            rendered = _rounded_square(img, sz, max(8, sz // 7), border_rgba=BORDER_HEX, border_px=2)
            rendered.save(ASSETS_DIR / f"items_{sz}" / f"{iid}.png", format="PNG", optimize=True)
        src = item_urls.get(iid) or str(LOCAL_ITEM_FALLBACKS.get(iid, ""))
        manifest_entries[f"item:{iid}"] = {"source": src, "sizes": [64, 72, 80]}

    # 2. Heroes (24px circle)
    hero_ok, hero_missing = [], []
    for hid in sorted(knowledge.repo.groups["heroes"]):
        img = images.get(f"hero:{hid}")
        if img is None:
            hero_missing.append(hid)
            continue
        hero_ok.append(hid)
        rendered = _circle_crop(img, 24, border_rgba=BORDER_HEX, border_px=1)
        rendered.save(ASSETS_DIR / "heroes" / f"{hid}.png", format="PNG", optimize=True)
        manifest_entries[f"hero:{hid}"] = {"source": hero_urls[hid], "size": 24}

    # 3. Spells (44px & 28px)
    spell_ok, spell_missing = [], []
    for sid in sorted(knowledge.spells):
        img = images.get(f"spell:{sid}")
        if img is None:
            spell_missing.append(sid)
            continue
        spell_ok.append(sid)
        _rounded_square(img, 44, 10, border_rgba=GOLD_HEX, border_px=2).save(
            ASSETS_DIR / "spells" / f"{sid}.png", format="PNG", optimize=True
        )
        _rounded_square(img, 28, 7, border_rgba=BORDER_HEX, border_px=1).save(
            ASSETS_DIR / "spells_sm" / f"{sid}.png", format="PNG", optimize=True
        )
        manifest_entries[f"spell:{sid}"] = {"source": spell_urls[sid], "sizes": [44, 28]}

    # 4. Enchantments (36px standard + 48px gold keystone)
    all_ench_nodes = sorted({nid for b in knowledge.enchantments.values() for nodes in b.tiers.values() for nid in nodes})
    ench_ok, ench_missing = [], []
    for nid in all_ench_nodes:
        img = images.get(f"ench:{nid}")
        if img is None:
            ench_missing.append(nid)
            continue
        ench_ok.append(nid)
        _circle_crop(img, 36, border_rgba=BORDER_HEX, border_px=2).save(
            ASSETS_DIR / "enchantments" / f"{nid}.png", format="PNG", optimize=True
        )
        _circle_crop(img, 48, border_rgba=GOLD_HEX, border_px=2).save(
            ASSETS_DIR / "enchantments_lg" / f"{nid}.png", format="PNG", optimize=True
        )
        manifest_entries[f"enchantment:{nid}"] = {"source": ench_urls[nid], "sizes": [36, 48]}

    # 5. Runes (30px)
    rune_ok, rune_missing, tier3_ok, tier3_total = [], [], 0, 0
    for rid, r in sorted(knowledge.runes.items()):
        if r.tier == 3:
            tier3_total += 1
        img = images.get(f"rune:{rid}")
        if img is None:
            rune_missing.append(rid)
            continue
        if r.tier == 3:
            tier3_ok += 1
        rune_ok.append(rid)
        _rounded_square(img, 30, 6, border_rgba=BORDER_HEX, border_px=1).save(
            ASSETS_DIR / "runes" / f"{rid}.png", format="PNG", optimize=True
        )
        manifest_entries[f"rune:{rid}"] = {"source": rune_urls[rid], "size": 30}

    summary = {
        "rights_notice": (
            "Asset hình ảnh thuộc quyền sở hữu của Garena / TiMi Studio Group (Liên Quân Mobile VN), "
            "được lưu cục bộ phục vụ hiển thị offline phi thương mại cho người dùng cuối. "
            "Ứng dụng không phải sản phẩm chính thức của Garena và không tuyên bố được cấp phép thương mại."
        ),
        "coverage": {
            "items": {"matched": len(item_ok), "total": len(knowledge.items), "missing": item_missing},
            "heroes": {"matched": len(hero_ok), "total": len(knowledge.repo.groups["heroes"]), "missing": hero_missing},
            "spells": {"matched": len(spell_ok), "total": len(knowledge.spells), "missing": spell_missing},
            "enchantments": {"matched": len(ench_ok), "total": len(all_ench_nodes), "missing": ench_missing},
            "runes_all": {"matched": len(rune_ok), "total": len(knowledge.runes), "missing": rune_missing},
            "runes_tier3": {"matched": tier3_ok, "total": tier3_total},
        },
        "download_failures": failures,
        "entries": manifest_entries,
    }
    (ASSETS_DIR / "MANIFEST.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return summary


if __name__ == "__main__":
    res = prepare_assets()
    print(json.dumps(res["coverage"], indent=2, ensure_ascii=False))
    if res["download_failures"]:
        print("FAILURES:", res["download_failures"])
