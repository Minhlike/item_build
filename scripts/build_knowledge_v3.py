"""Reusable automated Knowledge Foundation V3 builder.

Builds structured, lossless Hero -> Form -> Skill -> Effect -> Condition -> Evidence
knowledge into src/item_build/engine/data/hero_knowledge_v3.json from:
  1. Official Garena VN hero pages (live fetch with --refresh-garena or cached .local/upstream snapshot)
  2. Canonical repository L3 (knowledge/heroes/*.json) + patch evidence dates (sources/evidence.json)
  3. L1/L2 packs (packs/l1/heroes/*.json, packs/heroes/*.json)
  4. User client observations (evaluations/dataset_d/vn_client_observations_m4_2.jsonl)

Never turns UNKNOWN into zero or none, keeps SUPERSEDED strictly isolated in historical_effects,
and preserves full original Vietnamese skill descriptions alongside multi-effect nodes.
"""

from __future__ import annotations

import argparse
import html
import json
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

import httpx

from item_build.engine.knowledge import LAYER_CONFIDENCE_WEIGHT, KnowledgeAdapter

ROOT = Path(__file__).resolve().parents[1]
UPSTREAM_HEROES_PATH = ROOT / ".local" / "upstream" / "data" / "heroes.json"
GARENA_EDRAS_CACHE_PATH = ROOT / ".local" / "upstream" / "data" / "garena_edras_raw.json"
GARENA_ROSTER_CACHE_PATH = ROOT / ".local" / "upstream" / "data" / "garena_vn_live_cache.json"
PATCHES_DIR = ROOT / "patches"
DATASET_D_PATH = ROOT / "evaluations" / "dataset_d" / "vn_client_observations_m4_2.jsonl"
EVIDENCE_PATH = ROOT / "sources" / "evidence.json"
MG_V2_PATH = ROOT / "src" / "item_build" / "engine" / "data" / "hero_mechanisms_v2.json"
OUT_V3_PATH = ROOT / "src" / "item_build" / "engine" / "data" / "hero_knowledge_v3.json"

GARENA_ROSTER_INDEX_URL = "https://lienquan.garena.vn/hoc-vien/tuong-skin/"
EDRAS_GARENA_URL = "https://lienquan.garena.vn/hoc-vien/tuong-skin/d/11596/"

# Negative guards prevent false positives like "giảm hồi máu" -> heal or "áp chế sức mạnh" -> suppression
RX_ANTI_HEAL = re.compile(
    r"giảm hồi máu|giảm khả năng hồi|hạn chế hồi máu|trọng thương|heal_reduction|"
    r"hồi phục[^.;,]{0,30}(?:bị\s*giảm|giảm\s*đi|cấm|không\s*thể)",
    re.I,
)
RX_HEAL_PURE = re.compile(
    r"(?<!thu\s)\bhồi\s+(?:lại\s+)?(?:[\d.,/%+()\s]{1,30}|(?:1|một)\s+ph[ầấ]n\s+(?:sát\s*thương\s*gây\s*ra\s*thành\s*)?|lượng\s+)?máu\b|"
    r"hồi máu|hồi phục|hồi lượng máu|trị liệu|tự hồi|chuyển hóa thành máu|chuyển thành máu|\bheal\b",
    re.I,
)
RX_LIFESTEAL = re.compile(r"hút máu|lifesteal", re.I)
RX_HEAL_RAW = re.compile(
    r"hồi máu|hồi phục|hồi lượng máu|hút máu|trị liệu|tự hồi|chuyển hóa thành máu|chuyển thành máu|\bheal\b|lifesteal",
    re.I,
)
RX_SHIELD_TO_HEAL = re.compile(r"chuyển hóa thành máu|chuyển thành máu|lá chắn.*thành máu", re.I)
RX_SHIELD = re.compile(r"lá chắn|giáp ảo|lớp khiên|tạo khiên|nhận khiên|\bshield\b", re.I)
RX_PHYS_DMG = re.compile(r"sát thương vật lý", re.I)
RX_MAGIC_DMG = re.compile(r"sát thương phép", re.I)
RX_TRUE_DMG = re.compile(r"sát thương chuẩn", re.I)
RX_PCT_MAX_HP = re.compile(r"%\s*máu tối đa|máu tối đa.*sát thương|target_max_hp", re.I)
RX_PCT_CUR_HP = re.compile(r"%\s*máu hiện tại|target_current_hp", re.I)
RX_PCT_MISS_HP = re.compile(r"%\s*máu đã mất|máu đã mất.*sát thương|target_missing_hp", re.I)
RX_FIXED_DMG = re.compile(r"cố định", re.I)
RX_SUPPRESSION = re.compile(r"(?:gây\s+áp chế|bị\s+áp chế|hiệu ứng\s+áp chế|áp chế\s+kẻ địch|áp chế\s+mục tiêu)", re.I)
RX_DISPLACE = re.compile(r"hất tung|hất văng|đẩy lùi|kéo\s+lại|kéo\s+trúng|quật|hút\s+vào", re.I)
RX_STUN = re.compile(r"làm\s+choáng|gây\s+choáng|choáng\b", re.I)
RX_FREEZE = re.compile(r"đóng băng|hóa đá|hóa thạch", re.I)
RX_TAUNT = re.compile(r"khiêu khích", re.I)
RX_AS_SLOW = re.compile(r"giảm tốc đánh", re.I)
RX_SOFT_CC = re.compile(r"làm chậm|giảm tốc chạy|trói chân|bất động|câm lặng", re.I)
RX_CC_IMMUNE = re.compile(r"miễn khống|miễn hiệu ứng khống chế|không thể bị ngăn cản|không thể bị khống chế|không thể bị đánh ngắt", re.I)
RX_CLEANSE = re.compile(r"giải hiệu ứng|giải khống|xóa bỏ hiệu ứng|xóa làm chậm|loại bỏ.*khống chế", re.I)
RX_DMG_IMMUNE = re.compile(r"bất tử|miễn sát thương|miễn tử|vô địch", re.I)
RX_DMG_REDUCT = re.compile(r"miễn thương|giảm sát thương phải chịu|giảm sát thương nhận vào", re.I)
RX_CAMOUFLAGE = re.compile(r"ngụy trang", re.I)
RX_STEALTH_NOISE = re.compile(
    r"(?:nhận diện|phát hiện|vô hiệu hóa|nhìn thấy|soi|kẻ địch)[^.;]{0,30}tàng hình|"
    r"(?:cái\s*)?bẫy[^.;]{0,50}(?:tàng hình|ẩn)|tầm nhìn[^.;]{0,25}tàng hình",
    re.I,
)
RX_STEALTH = re.compile(r"tàng hình|ẩn thân", re.I)
RX_UNTARGET = re.compile(r"không thể bị chọn|không bị chọn làm mục tiêu|không thể chọn làm mục tiêu|không thể tác động", re.I)
RX_ARMOR_PEN = re.compile(r"xuyên giáp(?!\s*phép)", re.I)
RX_ARMOR_REDUCT = re.compile(r"giảm giáp(?!\s*phép)|trừ giáp", re.I)
RX_MAGIC_PEN = re.compile(r"xuyên giáp phép|giảm giáp phép|giảm kháng phép", re.I)
RX_TRANSFORM = re.compile(
    r"(?<!chuyển\s)(?:hóa thành|biến thành|biến thân)|chuyển sang hình thái|đổi sang hình thái|chuyển dạng|hoán đổi dạng",
    re.I,
)
RX_STACK = re.compile(r"tích lũy|tích tầng|tích tụ|dấu ấn|cộng dồn", re.I)
RX_EMPOWER = re.compile(r"cường hóa đòn đánh|cường hóa chiêu|đòn đánh cường hóa|trạng thái cường hóa", re.I)
RX_RECAST = re.compile(r"tái kích hoạt|tung lại|kích hoạt lần hai|lướt lần", re.I)
RX_RESET_CD = re.compile(r"đặt lại hồi chiêu|làm mới hồi chiêu|hồi ngay lập tức|trả lại.*hồi chiêu", re.I)
RX_REDUCE_CD = re.compile(r"giảm\s+\d+(?:[.,]\d+)?\s*(?:giây|s|%)\s*(?:thời gian\s*)?hồi chiêu|giảm hồi tất cả các chiêu", re.I)
RX_COOLDOWN_INLINE = re.compile(r"hồi chiêu[:\s]*(\d+(?:[.,]\d+)?)(?:\s*[/–-]\s*\d+(?:[.,]\d+)?)*\s*s|giây", re.I)
RX_ALLY_INTER = re.compile(r"đồng minh", re.I)
RX_OBJ_INTER = re.compile(r"quái rừng|tà thần|caesar|\brồng\b|công trình|\btrụ\b|mục tiêu lớn", re.I)

# Known multi-form / stance heroes and canonical form breakdown
FORM_DEFINITIONS: dict[str, list[dict[str, str]]] = {
    "edras": [
        {"form_id": "base", "name_vi": "Dạng Thường (Trước cấp 4)", "trigger": "Đầu trận trước khi học Chiêu 4"},
        {"form_id": "light", "name_vi": "Hóa thân Quang minh", "trigger": "Kích hoạt Thánh quang xuất thế hoặc chọn lúc cấp 4"},
        {"form_id": "dark", "name_vi": "Hóa thân Hắc ám", "trigger": "Kích hoạt Hắc ám xuất thế hoặc chọn lúc cấp 4"},
    ],
    "liliana": [
        {"form_id": "human", "name_vi": "Dạng Người", "trigger": "Đánh xa phép cấu rỉa, dùng Biến ảnh hoán hình để đổi"},
        {"form_id": "fox", "name_vi": "Dạng Hồ ly", "trigger": "Sau Chiêu 3 tăng giáp/giáp phép và cận chiến"},
    ],
    "yena": [
        {"form_id": "dual", "name_vi": "Song đao", "trigger": "Dạng cơ động cao và tích dấu Nguyệt trảm"},
        {"form_id": "crescent", "name_vi": "Viên đao", "trigger": "Sau Chiêu 3 nhận miễn khống/miễn thương khi tụ lực"},
    ],
    "sinestrea": [
        {"form_id": "melee", "name_vi": "Cận chiến (Kiếm)", "trigger": "Đánh cận chiến tích dấu hồi máu và kết liễu"},
        {"form_id": "ranged", "name_vi": "Đánh xa (Thức tỉnh/Tầm xa)", "trigger": "Đánh xa tiêu hao máu gây thêm sát thương"},
    ],
    "capheny": [
        {"form_id": "pulse", "name_vi": "Đại liên", "trigger": "Bắn liên thanh tốc đánh cao"},
        {"form_id": "laser", "name_vi": "Đại bác / Xuyên thấu", "trigger": "Bật Chiêu 1 tầm xa sát thương lớn"},
    ],
    "maloch": [
        {"form_id": "base", "name_vi": "Thường", "trigger": "Chưa kích hoạt Ma Vương"},
        {"form_id": "enchanted", "name_vi": "Ma Vương (Cường hóa)", "trigger": "Chiêu 1 hoặc Chiêu 3 trúng tướng địch -> đánh chuẩn + hồi máu"},
    ],
    "superman": [
        {"form_id": "walking", "name_vi": "Bộ hành", "trigger": "Khi chưa đầy thanh năng lượng"},
        {"form_id": "flight", "name_vi": "Phi hành", "trigger": "Di chuyển đủ tốc độ -> kỹ năng đẩy/hất tung"},
    ],
    "volkath": [
        {"form_id": "base", "name_vi": "Dưới đất", "trigger": "Trạng thái trước/sau Chiêu 3"},
        {"form_id": "mounted", "name_vi": "Chiến mã & Bất tử", "trigger": "Bật Chiêu 3 nhận bất tử/tốc đánh/hồi phục"},
    ],
    "cresht": [
        {"form_id": "base", "name_vi": "Dạng Thường", "trigger": "Tích nộ trước khi hóa khổng lồ"},
        {"form_id": "transformed", "name_vi": "Thủy thần (Chiêu 3)", "trigger": "Đầy nộ bật Chiêu 3 tạo lá chắn khổng lồ + hất văng"},
    ],
    "biron": [
        {"form_id": "base", "name_vi": "Thường", "trigger": "Nội năng chưa đạt 30"},
        {"form_id": "empowered", "name_vi": "Cường hóa nội năng", "trigger": "Tiêu hao nội năng cường hóa sát thương/hồi máu/lá chắn"},
    ],
    "bright": [
        {"form_id": "ranged", "name_vi": "Cung (Đánh xa)", "trigger": "Đánh xa kèm sát thương chuẩn tích tầng"},
        {"form_id": "melee", "name_vi": "Kiếm & Bất tử (Chiêu 3)", "trigger": "Tách tầm giữ bất tử tạm thời khi bật Chiêu 3"},
    ],
    "heino": [
        {"form_id": "ranged", "name_vi": "Viễn chiến (Trượng)", "trigger": "Cấu rỉa tầm xa đặt dấu Định mệnh"},
        {"form_id": "melee", "name_vi": "Cận chiến (Kiếm)", "trigger": "Lướt cận chiến nhận giáp/giáp phép và hồi phục"},
    ],
    "dirak": [
        {"form_id": "base", "name_vi": "Cơ bản", "trigger": "Bộ 3 chiêu khống chế & đẩy lùi"},
        {"form_id": "skill-4", "name_vi": "Cổng thời không / Lô cốt", "trigger": "Kỹ năng đặc biệt trên bản đồ"},
    ],
    "aya": [
        {"form_id": "base", "name_vi": "Độc lập", "trigger": "Di chuyển độc lập và cấu rỉa/hóa sóc"},
        {"form_id": "attached", "name_vi": "Ký sinh (Chiêu 3)", "trigger": "Bám đồng minh không thể bị chọn và buff lá chắn"},
    ],
}

EMPOWERED_STANCE_HEROES = ("charlotte", "darcy", "bolt-baron", "omen", "preyta", "stuart", "yan", "yue", "zill", "aoi", "tachi")


def _parse_garena_skill_blocks(raw_html: str) -> list[dict[str, str]]:
    blocks = re.split(r'(?=<div[^>]*id="heroSkill-\d+")', raw_html)
    skills: list[dict[str, str]] = []
    for b in blocks[1:6]:
        end = b.find('<div class="st-hero-skin')
        sub = b[:end] if end != -1 else b[:6000]
        legal_idx = sub.find("CÔNG TY CỔ PHẦN")
        if legal_idx != -1:
            sub = sub[:legal_idx]
        name_m = re.search(r"<h3[^>]*>(.*?)</h3>", sub, re.S)
        name = html.unescape(re.sub(r"<[^>]+>", " ", name_m.group(1))).strip() if name_m else "Kỹ năng"
        clean = html.unescape(re.sub(r"<[^>]+>", " ", sub))
        clean = re.sub(r"\s+", " ", clean).strip()
        if clean:
            skills.append({"name": re.sub(r"\s+", " ", name), "description": clean})
    return skills[:4]


def _fetch_one_garena_hero(client: httpx.Client, hid: str, url: str) -> tuple[str, dict[str, Any]]:
    try:
        r = client.get(url, timeout=12.0, follow_redirects=True)
        r.raise_for_status()
        skills = _parse_garena_skill_blocks(r.text)
        return hid, {
            "hero_id": hid,
            "url": url,
            "http_status": r.status_code,
            "skills": skills,
        }
    except Exception as exc:
        return hid, {
            "hero_id": hid,
            "url": url,
            "http_status": 0,
            "error": str(exc)[:120],
            "skills": [],
        }


def _fetch_or_load_garena_roster(hero_ids: list[str], *, refresh: bool = False) -> dict[str, Any]:
    """Fetch or load all 130 official Garena VN hero pages (undated -> official_undated_or_unresolved)."""
    if GARENA_ROSTER_CACHE_PATH.exists() and not refresh:
        try:
            cached = json.loads(GARENA_ROSTER_CACHE_PATH.read_text(encoding="utf-8"))
            if isinstance(cached.get("heroes"), dict) and len(cached["heroes"]) >= 120:
                return cached
        except Exception:
            pass

    heroes_out: dict[str, Any] = {}
    url_by_hid: dict[str, str] = {}
    index_status = 0
    try:
        with httpx.Client(headers={"User-Agent": "item-build-v3-auditor/1.0"}) as client:
            idx_resp = client.get(GARENA_ROSTER_INDEX_URL, timeout=15.0, follow_redirects=True)
            index_status = idx_resp.status_code
            idx_resp.raise_for_status()
            slugs = set(re.findall(r"/hoc-vien/tuong-skin/d/([a-zA-Z0-9_-]+)/?", idx_resp.text))
            for hid in hero_ids:
                g_slug = "11596" if hid == "edras" else hid
                if g_slug in slugs or hid == "edras":
                    url_by_hid[hid] = f"https://lienquan.garena.vn/hoc-vien/tuong-skin/d/{g_slug}/"
                else:
                    url_by_hid[hid] = f"https://lienquan.garena.vn/hoc-vien/tuong-skin/d/{hid}/"

            with ThreadPoolExecutor(max_workers=6) as pool:
                futures = [pool.submit(_fetch_one_garena_hero, client, hid, url) for hid, url in url_by_hid.items()]
                for fut in as_completed(futures):
                    hid, rec = fut.result()
                    heroes_out[hid] = rec
    except Exception as exc:
        # Preserve any cached data cleanly if blocked/offline
        if GARENA_ROSTER_CACHE_PATH.exists():
            try:
                return json.loads(GARENA_ROSTER_CACHE_PATH.read_text(encoding="utf-8"))
            except Exception:
                pass
        return {"index_status": index_status, "error": str(exc)[:160], "heroes": {}}

    # Keep dedicated edras cache synchronized
    if heroes_out.get("edras", {}).get("skills"):
        GARENA_EDRAS_CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
        GARENA_EDRAS_CACHE_PATH.write_text(
            json.dumps({"url": EDRAS_GARENA_URL, "skills": heroes_out["edras"]["skills"]}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    payload = {
        "index_url": GARENA_ROSTER_INDEX_URL,
        "index_status": index_status,
        "heroes_fetched_ok": sum(1 for v in heroes_out.values() if v.get("skills")),
        "heroes": dict(sorted(heroes_out.items())),
    }
    GARENA_ROSTER_CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    GARENA_ROSTER_CACHE_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return payload


def _load_vn_patch_history() -> dict[str, list[dict[str, Any]]]:
    """Index all dated VN official patch notes from patches/*.json per hero."""
    by_hero: dict[str, list[dict[str, Any]]] = {}
    if not PATCHES_DIR.exists():
        return by_hero
    for pfile in sorted(PATCHES_DIR.glob("*.json")):
        try:
            pdata = json.loads(pfile.read_text(encoding="utf-8"))
        except Exception:
            continue
        pid = str(pdata.get("id") or pfile.stem)
        eff_from = str(pdata.get("effective_from") or "")
        p_status = str(pdata.get("status") or "UNKNOWN")
        for ch in pdata.get("changes", []):
            ent = str(ch.get("entity") or "")
            if not ent.startswith("heroes/"):
                continue
            hid = ent.split("/", 1)[1]
            by_hero.setdefault(hid, []).append(
                {
                    "patch_id": pid,
                    "effective_from": eff_from,
                    "property": str(ch.get("property") or ""),
                    "classification": str(ch.get("classification") or ""),
                    "status": p_status,
                }
            )
    return by_hero


def _fetch_or_load_edras_garena(refresh: bool = False) -> dict[str, Any] | None:
    if GARENA_EDRAS_CACHE_PATH.exists() and not refresh:
        try:
            return json.loads(GARENA_EDRAS_CACHE_PATH.read_text(encoding="utf-8"))
        except Exception:
            pass
    try:
        r = httpx.get(EDRAS_GARENA_URL, timeout=12.0, follow_redirects=True)
        r.raise_for_status()
        skills = _parse_garena_skill_blocks(r.text)
        payload = {"url": EDRAS_GARENA_URL, "skills": skills}
        GARENA_EDRAS_CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
        GARENA_EDRAS_CACHE_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return payload
    except Exception:
        return None


def _slot_from_upstream(sk: dict[str, Any], idx: int) -> str:
    raw = str(sk.get("slot") or "").lower().strip()
    if raw in {"passive", "0"}:
        return "passive"
    if raw in {"1", "skill-1"}:
        return "skill-1"
    if raw in {"2", "skill-2"}:
        return "skill-2"
    if raw in {"3", "skill-3"}:
        return "skill-3"
    if raw in {"4", "skill-4"}:
        return "skill-4"
    return {0: "passive", 1: "skill-1", 2: "skill-2", 3: "skill-3", 4: "skill-4"}.get(idx, f"skill-{idx}")


def _form_for_repo_prop(hero_id: str, prop: str) -> tuple[str, str]:
    parts = prop.split(".")
    if parts[0] in {"light", "dark", "melee", "ranged", "crescent", "dual", "skill-4"}:
        form_id = "skill-4" if parts[0] == "skill-4" else parts[0]
        base_slot = "skill-4" if parts[0] == "skill-4" else (parts[1] if len(parts) > 1 else parts[0])
        return form_id, base_slot
    return "base", parts[0]


def _scope_bucket(target_scope: str) -> str:
    t = (target_scope or "unknown").lower()
    if "allies" in t or "team" in t:
        return "team_allies"
    if "ally" in t:
        return "ally"
    if "self" in t:
        return "self"
    if "objective" in t:
        return "objectives"
    return "enemies"


def _infer_trigger_kind(text: str, raw_prop: str = "") -> str:
    raw_low = (raw_prop or "").lower()
    t_low = (text or "").lower()
    if "empowered" in raw_low or "cường hóa:" in t_low or "cường hóa đòn" in t_low:
        return "empowered"
    if re.search(
        r"(?:ngoài giao tranh|rời\s+(?:khỏi\s+)?giao tranh)[^.;]{0,35}(?:hồi|tự hồi)|"
        r"(?:hồi\s*(?:phục|máu)|tự hồi)[^.;]{0,35}(?:ngoài giao tranh|rời\s+(?:khỏi\s+)?giao tranh)",
        t_low,
    ):
        return "out_of_combat"
    if re.search(r"mỗi\s*(?:\d+(?:[.,]\d+)?\s*)?giây|trong\s+\d+(?:[.,]\d+)?\s*giây.*hồi", t_low):
        return "periodic"
    if re.search(r"hạ\s*gục|hạ\s*tướng|tham\s*gia\s*hạ", t_low):
        return "on_kill_assist"
    if re.search(
        r"mỗi\s*lần[^.;]{0,50}trúng|mỗi\s*đòn\s*đánh[^.;]{0,50}(?:hồi|tạo)|"
        r"đòn\s*đánh[^.;]{0,35}trúng[^.;]{0,35}(?:hồi|tạo)|nhặt\s*hoa|"
        r"mỗi\s*(?:tướng|mục\s*tiêu|kẻ\s*địch)\s*trúng|cú\s*đâm\s*trúng|"
        r"trúng\s*tướng\s*địch.*hồi|chém\s*trúng.*hồi",
        t_low,
    ):
        return "on_hit"
    if re.search(
        r"kích\s*hoạt|bật\s*chiêu|khi\s*sử\s*dụng|khi\s*tung|"
        r"cường\s*hóa\s*bản\s*thân[^.;]{0,70}hồi",
        t_low,
    ):
        return "on_cast"
    return "base"


def _compute_condition_key(
    raw_prop: str,
    trigger_kind: str,
    timing: dict[str, Any] | None = None,
    formula: dict[str, Any] | None = None,
) -> str:
    if raw_prop:
        parts = raw_prop.split(".")
        tail = re.sub(r"[^a-z0-9_-]", "", parts[-1].lower()) if len(parts) >= 2 else ""
        if tail and tail not in {"heal", "shield", "damage", "physical", "magic", "true", "stun", "slow", "hard_cc", "soft_cc", "passive", "skill-1", "skill-2", "skill-3"}:
            return tail
    if trigger_kind != "base":
        return trigger_kind
    if timing and timing.get("interval_s") is not None:
        return f"periodic_{timing['interval_s']}s"
    if formula and isinstance(formula, dict) and formula.get("terms"):
        bases = "_".join(sorted({str(t.get("basis", "")) for t in formula["terms"] if isinstance(t, dict)}))
        if bases:
            return f"formula_{bases}"[:40]
    return "base"


def _extract_effects_from_prose(
    hero_id: str,
    form_id: str,
    skill_id: str,
    text: str,
    evidence_layer: str,
    sources: list[str],
    effective_from: str | None = None,
) -> list[dict[str, Any]]:
    """Losslessly extract all concurrent and multi-condition effects in Vietnamese prose."""
    effects: list[dict[str, Any]] = []
    if not text.strip():
        return effects

    seen_keys: set[tuple[str, str, str, str]] = set()

    def _add(
        kind: str,
        subtype: str,
        *,
        damage_type: str = "none",
        damage_basis: str = "none",
        target_scope: str = "unknown",
        trigger_kind: str = "base",
        condition_key: str = "base",
        trigger: str = "",
        detail: str = "",
    ) -> None:
        sb = _scope_bucket(target_scope)
        dedup_k = (kind, subtype, condition_key, sb)
        if dedup_k in seen_keys:
            return
        seen_keys.add(dedup_k)
        effects.append(
            {
                "effect_id": f"{hero_id}:{form_id}:{skill_id}:{kind}:{subtype}:{condition_key}",
                "effect_kind": kind,
                "subtype": subtype,
                "damage_type": damage_type,
                "damage_basis": damage_basis,
                "target_scope": target_scope,
                "trigger_kind": trigger_kind,
                "condition_key": condition_key,
                "trigger": trigger or f"Kích hoạt {skill_id} ({trigger_kind})",
                "detail": (detail or text)[:240],
                "status": "LIVE_VN" if evidence_layer == "LIVE_VN" else "UNVERIFIED",
                "evidence_layer": evidence_layer,
                "effective_from": effective_from,
                "sources": list(sources),
                "confidence": LAYER_CONFIDENCE_WEIGHT.get(evidence_layer, 0.70),
            }
        )

    # Split "Cường hóa:" sections so empowered variants keep separate condition keys
    sections = re.split(r"(?=Cường\s*hóa\s*:)", text)
    for sec in sections:
        sec_clean = sec.strip()
        if not sec_clean:
            continue
        is_emp_sec = bool(re.match(r"^Cường\s*hóa\s*:", sec_clean, re.I))
        # Also evaluate sentence-by-sentence for multi-trigger sustain/shield/damage
        sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", sec_clean) if s.strip()]
        if not sentences:
            sentences = [sec_clean]

        for sent in sentences:
            tk = "empowered" if is_emp_sec else _infer_trigger_kind(sent)
            ck = _compute_condition_key("", tk)
            # Basis detection per clause
            if RX_PCT_MAX_HP.search(sent):
                inferred_basis = "target_max_hp"
            elif RX_PCT_MISS_HP.search(sent):
                inferred_basis = "target_missing_hp"
            elif RX_PCT_CUR_HP.search(sent):
                inferred_basis = "target_current_hp"
            elif RX_FIXED_DMG.search(sent):
                inferred_basis = "fixed"
            else:
                inferred_basis = "attack_scaled"

            if RX_PHYS_DMG.search(sent):
                _add("damage", "physical", damage_type="physical", damage_basis=inferred_basis, target_scope="enemies", trigger_kind=tk, condition_key=ck, detail=sent)
            if RX_MAGIC_DMG.search(sent):
                _add("damage", "magic", damage_type="magic", damage_basis=inferred_basis, target_scope="enemies", trigger_kind=tk, condition_key=ck, detail=sent)
            if RX_TRUE_DMG.search(sent):
                _add("damage", "true", damage_type="true", damage_basis=inferred_basis, target_scope="enemies", trigger_kind=tk, condition_key=ck, detail=sent)

            cleaned_for_heal = RX_ANTI_HEAL.sub(" ", sent)
            cleaned_for_heal = re.sub(
                r"\bthu\s+hồi\b|hồi\s*(?:phục\s*|lại\s*)?(?:[\d.,/%+\s]{0,20})?(?:năng lượng|ma lực|nội năng|nộ|chiêu|phút|giây|tầng|thời gian|khí lực|điểm|linh lực)",
                " ",
                cleaned_for_heal,
                flags=re.I,
            )
            if RX_SHIELD_TO_HEAL.search(sent):
                _add("heal", "shield_to_heal", target_scope="self", trigger_kind=tk, condition_key=ck, detail=sent)
            if RX_LIFESTEAL.search(cleaned_for_heal):
                _add("heal", "lifesteal", target_scope="self", trigger_kind=tk, condition_key=ck, detail=sent)
            if RX_HEAL_PURE.search(cleaned_for_heal):
                scope = "team_allies" if RX_ALLY_INTER.search(cleaned_for_heal) else "self"
                subtype = "team_heal" if scope == "team_allies" else "self_heal"
                _add("heal", subtype, target_scope=scope, trigger_kind=tk, condition_key=ck, detail=sent)
            if RX_SHIELD.search(sent):
                scope = "team_allies" if RX_ALLY_INTER.search(sent) else "self"
                subtype = "mana_shield" if "năng lượng" in sent.lower() and "chặn" in sent.lower() else ("team_shield" if scope == "team_allies" else "self_shield")
                _add("shield", subtype, target_scope=scope, trigger_kind=tk, condition_key=ck, detail=sent)
            if RX_ANTI_HEAL.search(sent):
                _add("modifier", "heal_reduction", target_scope="enemies", trigger_kind=tk, condition_key=ck, detail=sent)

            if RX_SUPPRESSION.search(sent) and hero_id in {"aleister", "arum"}:
                _add("cc", "suppression", target_scope="single_enemy", trigger_kind=tk, condition_key=ck, detail=sent)
            if RX_DISPLACE.search(sent):
                _add("cc", "displacement_knockup", target_scope="enemies", trigger_kind=tk, condition_key=ck, detail=sent)
            if RX_STUN.search(sent):
                _add("cc", "stun", target_scope="enemies", trigger_kind=tk, condition_key=ck, detail=sent)
            if RX_FREEZE.search(sent):
                _add("cc", "freeze", target_scope="enemies", trigger_kind=tk, condition_key=ck, detail=sent)
            if RX_TAUNT.search(sent):
                _add("cc", "taunt", target_scope="enemies", trigger_kind=tk, condition_key=ck, detail=sent)
            if RX_AS_SLOW.search(sent):
                _add("modifier", "attack_speed_slow", target_scope="enemies", trigger_kind=tk, condition_key=ck, detail=sent)
            if RX_SOFT_CC.search(re.sub(r"xóa làm chậm|giải.*làm chậm|miễn.*làm chậm", " ", sent, flags=re.I)):
                _add("cc", "soft_cc", target_scope="enemies", trigger_kind=tk, condition_key=ck, detail=sent)

            if RX_DMG_IMMUNE.search(sent):
                _add("defense", "damage_immunity", target_scope="self", trigger_kind=tk, condition_key=ck, detail=sent)
            if RX_DMG_REDUCT.search(sent):
                _add("defense", "damage_reduction", target_scope="self", trigger_kind=tk, condition_key=ck, detail=sent)
            if RX_CC_IMMUNE.search(sent):
                _add("defense", "cc_immunity", target_scope="self", trigger_kind=tk, condition_key=ck, detail=sent)
            if RX_CLEANSE.search(sent):
                _add("defense", "cleanse", target_scope="team_allies" if RX_ALLY_INTER.search(sent) else "self", trigger_kind=tk, condition_key=ck, detail=sent)
            cleaned_for_stealth = RX_STEALTH_NOISE.sub(" ", sent)
            if RX_CAMOUFLAGE.search(cleaned_for_stealth):
                _add("concealment", "camouflage", target_scope="self", trigger_kind=tk, condition_key=ck, detail=sent)
            elif RX_STEALTH.search(cleaned_for_stealth) or (hero_id == "sinestrea" and "chìm vào giấc ngủ" in sent.lower()):
                c_sub = "camouflage" if hero_id in {"elsu", "krizzix", "moren"} else "true_stealth"
                _add("concealment", c_sub, target_scope="self", trigger_kind=tk, condition_key=ck, detail=sent)
            if RX_UNTARGET.search(sent):
                _add("concealment", "untargetable", target_scope="self", trigger_kind=tk, condition_key=ck, detail=sent)

            if RX_ARMOR_PEN.search(sent):
                _add("modifier", "armor_pen", target_scope="self", trigger_kind=tk, condition_key=ck, detail=sent)
            if RX_ARMOR_REDUCT.search(sent):
                _add("modifier", "armor_reduction", target_scope="enemies", trigger_kind=tk, condition_key=ck, detail=sent)
            if RX_MAGIC_PEN.search(sent):
                _add("modifier", "magic_pen", target_scope="self", trigger_kind=tk, condition_key=ck, detail=sent)
            if RX_TRANSFORM.search(sent):
                _add("mechanic", "transform", target_scope="self", trigger_kind=tk, condition_key=ck, detail=sent)
            if RX_STACK.search(sent):
                _add("mechanic", "accrue_stack", target_scope="self", trigger_kind=tk, condition_key=ck, detail=sent)
            if RX_EMPOWER.search(sent):
                _add("mechanic", "empowered_attack", target_scope="self", trigger_kind=tk, condition_key=ck, detail=sent)
            if RX_RECAST.search(sent):
                _add("mechanic", "recast", target_scope="self", trigger_kind=tk, condition_key=ck, detail=sent)
            if RX_RESET_CD.search(sent):
                _add("mechanic", "reset_cooldown", target_scope="self", trigger_kind=tk, condition_key=ck, detail=sent)
            if RX_REDUCE_CD.search(sent):
                _add("mechanic", "reduce_cooldown", target_scope="self", trigger_kind=tk, condition_key=ck, detail=sent)
            if RX_ALLY_INTER.search(sent) and "team_heal" not in {e["subtype"] for e in effects} and "team_shield" not in {e["subtype"] for e in effects}:
                _add("interaction", "ally_interaction", target_scope="team_allies", trigger_kind=tk, condition_key=ck, detail=sent)
            if RX_OBJ_INTER.search(sent):
                _add("interaction", "objective_interaction", target_scope="objectives", trigger_kind=tk, condition_key=ck, detail=sent)

    return effects


def _effects_from_repo_claim(
    hero_id: str,
    form_id: str,
    skill_id: str,
    prop: str,
    val: dict[str, Any],
    evidence_layer: str,
    effective_from: str | None,
    sources: list[str],
) -> list[dict[str, Any]]:
    """Extract primary structured effect + any concurrent embedded effects from a canonical L3 claim."""
    effects: list[dict[str, Any]] = []
    detail = f"{val.get('trigger', '')} {val.get('detail', '')}".strip()
    eff = str(val.get("effect", ""))
    dtype = val.get("damage_type") if val.get("damage_type") in {"physical", "magic", "true"} else "none"
    basis = str(val.get("basis") or "")
    formula = val.get("formula") if isinstance(val.get("formula"), dict) else None

    if not basis and formula:
        t_bases = {str(t.get("basis", "")) for t in formula.get("terms", []) if isinstance(t, dict)}
        if any("target_max_hp" in b or t.get("multiply_by_target_max_hp") for b, t in zip(t_bases, formula.get("terms", []), strict=False) if isinstance(t, dict)):
            basis = "target_max_hp"
        elif "target_missing_hp" in t_bases:
            basis = "target_missing_hp"
        elif "target_current_hp" in t_bases:
            basis = "target_current_hp"
        elif "caster_max_hp" in t_bases or "caster_bonus_hp" in t_bases:
            basis = "caster_hp"
        elif t_bases & {"ad", "bonus_ad", "unspecified_ad", "ap"}:
            basis = "attack_scaled"
    if not basis and dtype != "none":
        if RX_PCT_MAX_HP.search(detail):
            basis = "target_max_hp"
        elif RX_PCT_MISS_HP.search(detail):
            basis = "target_missing_hp"
        elif RX_PCT_CUR_HP.search(detail):
            basis = "target_current_hp"
        elif RX_FIXED_DMG.search(detail):
            basis = "fixed"
        else:
            basis = "unknown"

    timing = val.get("timing") if isinstance(val.get("timing"), dict) else {}
    target_scope = str(val.get("target") or "unknown")
    tk = _infer_trigger_kind(detail, prop)
    ck = _compute_condition_key(prop, tk, timing, formula)
    base_record = {
        "status": "LIVE_VN" if evidence_layer == "LIVE_VN" else "UNVERIFIED",
        "evidence_layer": evidence_layer,
        "effective_from": effective_from,
        "sources": list(sources),
        "confidence": LAYER_CONFIDENCE_WEIGHT.get(evidence_layer, 0.70),
        "trigger": str(val.get("trigger") or f"Thuộc tính {prop}"),
        "trigger_kind": tk,
        "condition_key": ck,
        "detail": detail,
        "timing": timing,
        "formula": formula,
        "exceptions": list(val.get("exceptions", [])) if isinstance(val.get("exceptions"), list) else [],
        "raw_prop": prop,
    }

    if dtype in {"physical", "magic", "true"}:
        effects.append(
            {
                **base_record,
                "effect_id": f"{hero_id}:{form_id}:{skill_id}:damage:{dtype}:{ck}",
                "effect_kind": "damage",
                "subtype": dtype,
                "damage_type": dtype,
                "damage_basis": basis or "unknown",
                "target_scope": target_scope,
            }
        )

    # Map primary effect field
    if eff == "heal":
        sub = "team_heal" if ("ally" in target_scope or "đồng minh" in detail.lower()) else "self_heal"
        if RX_SHIELD_TO_HEAL.search(detail):
            sub = "shield_to_heal"
        effects.append({**base_record, "effect_id": f"{hero_id}:{form_id}:{skill_id}:heal:{sub}:{ck}", "effect_kind": "heal", "subtype": sub, "damage_type": "none", "damage_basis": "none", "target_scope": target_scope})
    elif eff == "lifesteal":
        effects.append({**base_record, "effect_id": f"{hero_id}:{form_id}:{skill_id}:heal:lifesteal:{ck}", "effect_kind": "heal", "subtype": "lifesteal", "damage_type": "none", "damage_basis": "none", "target_scope": "self"})
    elif eff == "shield":
        sub = "team_shield" if "allies" in target_scope else ("ally_shield" if "ally" in target_scope else "self_shield")
        effects.append({**base_record, "effect_id": f"{hero_id}:{form_id}:{skill_id}:shield:{sub}:{ck}", "effect_kind": "shield", "subtype": sub, "damage_type": "none", "damage_basis": "none", "target_scope": target_scope})
    elif eff == "hard_cc":
        if hero_id in {"aleister", "arum"} and skill_id == "skill-3":
            sub = "suppression"
        elif re.search(r"hất|đẩy|kéo", detail, re.I):
            sub = "displacement_knockup"
        elif re.search(r"đóng băng|hóa thạch", detail, re.I):
            sub = "freeze"
        elif re.search(r"khiêu khích", detail, re.I):
            sub = "taunt"
        elif re.search(r"câm lặng", detail, re.I) and not re.search(r"choáng|trói", detail, re.I):
            sub = "soft_cc"
        else:
            sub = "stun"
        effects.append({**base_record, "effect_id": f"{hero_id}:{form_id}:{skill_id}:cc:{sub}:{ck}", "effect_kind": "cc", "subtype": sub, "damage_type": "none", "damage_basis": "none", "target_scope": target_scope})
    elif eff == "soft_cc":
        sub = "attack_speed_slow" if RX_AS_SLOW.search(detail) else "soft_cc"
        kind = "modifier" if sub == "attack_speed_slow" else "cc"
        effects.append({**base_record, "effect_id": f"{hero_id}:{form_id}:{skill_id}:{kind}:{sub}:{ck}", "effect_kind": kind, "subtype": sub, "damage_type": "none", "damage_basis": "none", "target_scope": target_scope})
    elif eff in {"stealth", "camouflage", "untargetable"}:
        sub = "camouflage" if (eff == "camouflage" or hero_id in {"elsu", "krizzix"}) else ("true_stealth" if eff == "stealth" else "untargetable")
        effects.append({**base_record, "effect_id": f"{hero_id}:{form_id}:{skill_id}:concealment:{sub}:{ck}", "effect_kind": "concealment", "subtype": sub, "damage_type": "none", "damage_basis": "none", "target_scope": "self"})
    elif eff in {"cc_immunity", "cleanse", "damage_reduction", "damage_immunity"}:
        effects.append({**base_record, "effect_id": f"{hero_id}:{form_id}:{skill_id}:defense:{eff}:{ck}", "effect_kind": "defense", "subtype": eff, "damage_type": "none", "damage_basis": "none", "target_scope": target_scope})
    elif eff in {"heal_reduction", "armor_pen", "armor_reduction", "magic_pen", "critical"}:
        sub = "crit_modifier" if eff == "critical" else eff
        effects.append({**base_record, "effect_id": f"{hero_id}:{form_id}:{skill_id}:modifier:{sub}:{ck}", "effect_kind": "modifier", "subtype": sub, "damage_type": "none", "damage_basis": "none", "target_scope": target_scope})
    elif eff in {"transform", "accrue_stack", "empowered_attack", "reset_cooldown", "reduce_cooldown", "dash"}:
        effects.append({**base_record, "effect_id": f"{hero_id}:{form_id}:{skill_id}:mechanic:{eff}:{ck}", "effect_kind": "mechanic", "subtype": eff, "damage_type": "none", "damage_basis": "none", "target_scope": target_scope})

    # Also merge concurrent secondary effects mentioned in the same claim's trigger/detail
    existing_keys = {(e["effect_kind"], e["subtype"], e.get("condition_key", "base"), _scope_bucket(e.get("target_scope", "unknown"))) for e in effects}
    for extra in _extract_effects_from_prose(hero_id, form_id, skill_id, detail, evidence_layer, sources, effective_from):
        k = (extra["effect_kind"], extra["subtype"], extra.get("condition_key", "base"), _scope_bucket(extra.get("target_scope", "unknown")))
        if k not in existing_keys:
            extra["raw_prop"] = prop
            effects.append(extra)
            existing_keys.add(k)
    return effects


def _layer_rank(layer: str) -> int:
    return {
        "LIVE_VN": 4,
        "official_undated_or_unresolved": 3,
        "community_or_unverified": 2,
        "inference": 1,
        "conflict": 0,
        "unknown": 0,
    }.get(layer, 1)


def _eff_merge_key(e: dict[str, Any]) -> tuple[str, str, str, str]:
    return (
        str(e["effect_kind"]),
        str(e["subtype"]),
        str(e.get("condition_key") or "base"),
        _scope_bucket(str(e.get("target_scope") or "unknown")),
    )


def _merge_effects(existing: list[dict[str, Any]], incoming: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Condition-aware lossless effect merger: keeps distinct conditions/triggers/scopes separate."""
    by_key: dict[tuple[str, str, str, str], dict[str, Any]] = {
        _eff_merge_key(e): dict(e) for e in existing
    }
    for inc in incoming:
        key = _eff_merge_key(inc)
        if key not in by_key:
            by_key[key] = dict(inc)
            continue
        cur = by_key[key]
        cur_rank = (_layer_rank(cur["evidence_layer"]), str(cur.get("effective_from") or ""))
        inc_rank = (_layer_rank(inc["evidence_layer"]), str(inc.get("effective_from") or ""))
        merged_sources = sorted(set(cur.get("sources", [])) | set(inc.get("sources", [])))
        if inc_rank > cur_rank:
            chosen = dict(inc)
            if not chosen.get("formula") and cur.get("formula"):
                chosen["formula"] = cur["formula"]
            if not chosen.get("timing") and cur.get("timing"):
                chosen["timing"] = cur["timing"]
            chosen["sources"] = merged_sources
            by_key[key] = chosen
        else:
            if not cur.get("formula") and inc.get("formula"):
                cur["formula"] = inc["formula"]
            if not cur.get("timing") and inc.get("timing"):
                cur["timing"] = inc["timing"]
            cur["sources"] = merged_sources
    return sorted(by_key.values(), key=lambda x: x["effect_id"])


def _norm_skills_prose(skills: list[dict[str, Any]]) -> str:
    parts: list[str] = []
    for sk in skills:
        nm = _norm_vn(str(sk.get("name") or ""))
        desc = _norm_vn(str(sk.get("description") or ""))
        if nm and desc.startswith(nm):
            desc = desc[len(nm) :].strip()
        desc = re.sub(r"^(?:nội tại|chiêu\s*[1234]|passive)\s*:\s*", "", desc).strip()
        parts.append(desc)
    return " ".join(parts).strip()


def _norm_vn(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").replace("\xa0", " ")).strip().lower()


def _extract_crit_mech_tags(text: str) -> set[str]:
    tags: set[str] = set()
    cleaned_h = RX_ANTI_HEAL.sub(" ", text)
    cleaned_h = re.sub(
        r"hồi\s*(?:phục\s*|lại\s*)?(?:[\d.,/%+\s]{0,20})?(?:năng lượng|ma lực|nội năng|nộ|chiêu|phút|giây|tầng|thời gian|khí lực|điểm|linh lực)",
        " ",
        cleaned_h,
        flags=re.I,
    )
    if RX_HEAL_PURE.search(cleaned_h) or RX_LIFESTEAL.search(cleaned_h):
        tags.add("heal")
    if RX_SHIELD.search(text):
        tags.add("shield")
    if RX_TRUE_DMG.search(text):
        tags.add("true_dmg")
    if RX_PCT_MAX_HP.search(text) or RX_PCT_MISS_HP.search(text) or RX_PCT_CUR_HP.search(text):
        tags.add("pct_hp")
    if RX_DISPLACE.search(text) or RX_STUN.search(text) or RX_FREEZE.search(text) or RX_TAUNT.search(text):
        tags.add("hard_cc")
    if RX_DMG_REDUCT.search(text) or RX_DMG_IMMUNE.search(text) or RX_CC_IMMUNE.search(text):
        tags.add("defense_immune")
    if RX_ARMOR_PEN.search(text) or RX_ARMOR_REDUCT.search(text):
        tags.add("armor_pen")
    if RX_ANTI_HEAL.search(text):
        tags.add("anti_heal")
    return tags


def build_knowledge_v3(*, refresh_garena: bool = False) -> dict[str, Any]:
    knowledge = KnowledgeAdapter(ROOT)
    evidence_index = json.loads(EVIDENCE_PATH.read_text(encoding="utf-8"))
    mg_v2 = json.loads(MG_V2_PATH.read_text(encoding="utf-8")).get("heroes", {})
    upstream_by_slug: dict[str, dict[str, Any]] = {}
    if UPSTREAM_HEROES_PATH.exists():
        for h in json.loads(UPSTREAM_HEROES_PATH.read_text(encoding="utf-8")):
            upstream_by_slug[h["slug"]] = h
    all_hero_ids = sorted(knowledge.repo.groups["heroes"])
    garena_roster = _fetch_or_load_garena_roster(all_hero_ids, refresh=refresh_garena)
    garena_heroes = garena_roster.get("heroes", {})
    edras_garena = _fetch_or_load_edras_garena(refresh=refresh_garena)
    vn_patches_by_hero = _load_vn_patch_history()

    # User client evidence in Dataset D (Thane observations)
    thane_client_obs = []
    if DATASET_D_PATH.exists():
        for line in DATASET_D_PATH.read_text(encoding="utf-8").splitlines():
            if line.strip():
                obj = json.loads(line)
                if obj.get("hero") == "thane":
                    thane_client_obs.append(obj.get("trial_id"))

    heroes_out: dict[str, Any] = {}
    totals: dict[str, Any] = {
        "heroes": 0,
        "heroes_with_4plus_skills": 0,
        "skills": 0,
        "effects": 0,
        "live_vn_effects": 0,
        "official_undated_effects": 0,
        "historical_superseded_claims": 0,
        "heroes_with_stats": 0,
        "garena_live_fetched_ok": garena_roster.get("heroes_fetched_ok", 0),
        "vn_patch_changes_indexed": sum(len(v) for v in vn_patches_by_hero.values()),
    }
    recon_counts = {
        "new_from_garena": 0,
        "updated_vs_upstream": 0,
        "matched_upstream": 0,
        "upstream_fallback_only": 0,
        "conflict_with_l3": 0,
        "unverified_quant_only": 0,
    }
    updated_heroes_list: list[dict[str, Any]] = []
    conflict_heroes_list: list[dict[str, Any]] = []

    for hid in all_hero_ids:
        l3 = knowledge.get_hero_canonical(hid) or {}
        uh = upstream_by_slug.get(hid)
        gh = garena_heroes.get(hid) or {}
        prior = mg_v2.get(hid, {})
        patch_hist = vn_patches_by_hero.get(hid, [])

        # 1. Base stats
        base_stats: dict[str, Any] = {"status": "UNKNOWN", "evidence_layer": "unknown", "sources": [], "values": {}}
        if hid == "thane" and thane_client_obs:
            base_stats = {
                "status": "LIVE_VN",
                "evidence_layer": "LIVE_VN",
                "sources": ["evaluations/dataset_d/vn_client_observations_m4_2.jsonl"],
                "values": {"note": f"{len(thane_client_obs)} calibrated Dataset D trials"},
            }
        elif uh and uh.get("stats"):
            base_stats = {
                "status": "UNVERIFIED",
                "evidence_layer": "community_or_unverified",
                "sources": [uh.get("sources", {}).get("garena", "upstream/heroes.json")],
                "values": {s["id"]: s["value"] for s in uh["stats"] if isinstance(s, dict) and "id" in s},
            }
        if base_stats["status"] != "UNKNOWN":
            totals["heroes_with_stats"] += 1

        # 2. Forms catalog
        if hid in FORM_DEFINITIONS:
            forms = list(FORM_DEFINITIONS[hid])
        elif hid in EMPOWERED_STANCE_HEROES:
            forms = [
                {"form_id": "base", "name_vi": "Thường", "trigger": "Chưa kích hoạt cường hóa"},
                {"form_id": "empowered", "name_vi": "Cường hóa", "trigger": "Đạt điều kiện tích tầng/chiêu cường hóa"},
            ]
        else:
            forms = [{"form_id": "base", "name_vi": "Tiêu chuẩn", "trigger": "Trạng thái mặc định"}]

        # 3. Skills dict keyed by (form_id, skill_id)
        skills_map: dict[tuple[str, str], dict[str, Any]] = {}

        def _ensure_skill(
            f_id: str, s_id: str, target_map: dict[tuple[str, str], dict[str, Any]] = skills_map
        ) -> dict[str, Any]:
            if (f_id, s_id) not in target_map:
                target_map[(f_id, s_id)] = {
                    "form_id": f_id,
                    "skill_id": s_id,
                    "skill_name": s_id,
                    "original_description": "",
                    "cooldown_status": "NOT_APPLICABLE" if s_id == "passive" else "UNKNOWN",
                    "cooldown_s": None,
                    "formula_status": "UNKNOWN",
                    "effects": [],
                    "sources": [],
                }
            return target_map[(f_id, s_id)]

        # 3a. Ingest live official Garena VN pages (all 130) & reconcile with upstream snapshot
        gh_skills = gh.get("skills") or (edras_garena.get("skills") if hid == "edras" and edras_garena else [])
        uh_skills = (uh or {}).get("skills") or []
        g_url = gh.get("url") or (EDRAS_GARENA_URL if hid == "edras" else f"https://lienquan.garena.vn/hoc-vien/tuong-skin/d/{hid}/")

        garena_prose_all = " ".join(str(s.get("description") or "") for s in gh_skills)
        upstream_prose_all = " ".join(str(s.get("description") or "") for s in uh_skills)
        g_tags = _extract_crit_mech_tags(garena_prose_all)
        u_tags = _extract_crit_mech_tags(upstream_prose_all)
        changed_mech_tags = sorted(g_tags ^ u_tags) if (gh_skills and uh_skills) else []

        if not uh_skills and gh_skills:
            recon_status = "new_from_garena"
            recon_counts["new_from_garena"] += 1
        elif gh_skills and uh_skills:
            if _norm_skills_prose(gh_skills) != _norm_skills_prose(uh_skills) or changed_mech_tags:
                recon_status = "updated_vs_upstream"
                recon_counts["updated_vs_upstream"] += 1
                updated_heroes_list.append(
                    {
                        "hero_id": hid,
                        "url": g_url,
                        "changed_critical_mechanisms": changed_mech_tags,
                        "garena_tags": sorted(g_tags),
                        "upstream_tags": sorted(u_tags),
                    }
                )
            else:
                recon_status = "matched_upstream"
                recon_counts["matched_upstream"] += 1
        else:
            recon_status = "upstream_fallback_only"
            recon_counts["upstream_fallback_only"] += 1

        if hid == "edras" and gh_skills:
            edras_src = [g_url]
            for idx, sk in enumerate(gh_skills):
                desc = str(sk.get("description") or "")
                if idx == 0:
                    rec = _ensure_skill("base", "passive")
                    rec["skill_name"] = sk["name"]
                    rec["original_description"] = desc
                    rec["sources"] = list(edras_src)
                    rec["effects"] = _merge_effects(
                        rec["effects"],
                        _extract_effects_from_prose(hid, "base", "passive", desc, "official_undated_or_unresolved", edras_src),
                    )
                elif idx == 1:
                    rec = _ensure_skill("base", "skill-1")
                    rec["skill_name"] = sk["name"]
                    rec["original_description"] = desc
                    rec["sources"] = list(edras_src)
                    rec["effects"] = _merge_effects(
                        rec["effects"],
                        _extract_effects_from_prose(hid, "base", "skill-1", desc, "official_undated_or_unresolved", edras_src),
                    )
                elif idx in {2, 3}:
                    f_id = "light" if idx == 2 else "dark"
                    seg_pat = re.compile(r"(Nội tại\s*[–-]|Chiêu\s*[1234]\s*[–-])")
                    parts = seg_pat.split(desc)
                    sub_chunks: list[tuple[str, str]] = []
                    if len(parts) > 1:
                        for i in range(1, len(parts), 2):
                            sub_chunks.append((parts[i], parts[i] + (parts[i + 1] if i + 1 < len(parts) else "")))
                    else:
                        sub_chunks.append(("Nội tại", desc))
                    for hdr, ctext in sub_chunks:
                        if "Nội tại" in hdr:
                            s_id = "passive"
                        elif "Chiêu 1" in hdr:
                            s_id = "skill-1"
                        elif "Chiêu 2" in hdr:
                            s_id = "skill-2"
                        elif "Chiêu 3" in hdr:
                            s_id = "skill-3"
                        else:
                            s_id = "skill-4"
                        rec = _ensure_skill(f_id, s_id)
                        title_m = re.match(r"[^:]+", ctext)
                        rec["skill_name"] = title_m.group(0).strip() if title_m else f"{sk['name']} ({s_id})"
                        rec["original_description"] = ctext.strip()
                        rec["sources"] = list(edras_src)
                        rec["effects"] = _merge_effects(
                            rec["effects"],
                            _extract_effects_from_prose(hid, f_id, s_id, ctext, "official_undated_or_unresolved", edras_src),
                        )
        elif gh_skills:
            g_src = [g_url]
            for idx, sk in enumerate(gh_skills):
                s_id = {0: "passive", 1: "skill-1", 2: "skill-2", 3: "skill-3"}.get(idx, f"skill-{idx}")
                desc = str(sk.get("description") or "").strip()
                rec = _ensure_skill("base", s_id)
                rec["skill_name"] = str(sk.get("name") or s_id).strip()
                rec["original_description"] = desc
                rec["sources"] = list(g_src)
                if uh and uh_skills:
                    u_src = str(uh.get("sources", {}).get("fandomVi") or "upstream/heroes.json")
                    if u_src not in rec["sources"]:
                        rec["sources"].append(u_src)
                # Official Garena VN hero page is undated -> strict official_undated_or_unresolved (never fake LIVE_VN)
                rec["effects"] = _merge_effects(
                    rec["effects"],
                    _extract_effects_from_prose(hid, "base", s_id, desc, "official_undated_or_unresolved", g_src),
                )
        elif uh_skills:
            g_src = [uh.get("sources", {}).get("garena") or "upstream/heroes.json"]
            for idx, sk in enumerate(uh_skills):
                s_id = _slot_from_upstream(sk, idx)
                desc = str(sk.get("description") or "").strip()
                rec = _ensure_skill("base", s_id)
                rec["skill_name"] = str(sk.get("name") or s_id).strip()
                rec["original_description"] = desc
                rec["sources"] = list(g_src)
                rec["effects"] = _merge_effects(
                    rec["effects"],
                    _extract_effects_from_prose(hid, "base", s_id, desc, "community_or_unverified", g_src),
                )

        # 3b. Merge all canonical L3 skill claims (preserving SUPERSEDED separately!)
        historical_effects: list[dict[str, Any]] = []
        facts = l3.get("facts", {})
        l3_active_tags: set[str] = set()
        for prop, claims in facts.items():
            if prop == "identity.roster" or prop.startswith(("tactics.", "stat.", "base.")) or not isinstance(claims, list):
                continue
            form_id, skill_id = _form_for_repo_prop(hid, prop)
            if not any(f["form_id"] == form_id for f in forms):
                forms.append({"form_id": form_id, "name_vi": form_id, "trigger": f"Từ nhánh {prop}"})
            rec = _ensure_skill(form_id, skill_id)

            for cl in claims:
                st = str(cl.get("status", "UNKNOWN"))
                ev_keys = list(cl.get("evidence", []))
                eff_from = cl.get("effective_from")
                if not eff_from and ev_keys and ev_keys[0] in evidence_index:
                    eff_from = evidence_index[ev_keys[0]].get("effective_from")
                if st == "SUPERSEDED":
                    historical_effects.append(
                        {
                            "prop": prop,
                            "effective_from": eff_from,
                            "superseded_at": cl.get("superseded_at"),
                            "evidence": ev_keys,
                            "value": cl.get("value"),
                        }
                    )
                    totals["historical_superseded_claims"] += 1
                    continue

                ev_layer = "LIVE_VN" if st == "LIVE_VN" else str(cl.get("evidence_layer") or (
                    "official_undated_or_unresolved" if any("patch-" in k or "vn-" in k or "official" in k for k in ev_keys) else "community_or_unverified"
                ))
                val = cl.get("value")
                if not isinstance(val, dict):
                    continue
                if isinstance(val.get("formula"), dict):
                    rec["formula_status"] = "KNOWN"
                timing = val.get("timing")
                if isinstance(timing, dict) and timing.get("cooldown_s") is not None:
                    cd = timing["cooldown_s"]
                    rec["cooldown_status"] = "KNOWN"
                    rec["cooldown_s"] = cd.get("base") if isinstance(cd, dict) else cd
                extracted = _effects_from_repo_claim(hid, form_id, skill_id, prop, val, ev_layer, eff_from, ev_keys)
                for ex in extracted:
                    if ex["effect_kind"] == "heal":
                        l3_active_tags.add("heal")
                    elif ex["effect_kind"] == "shield":
                        l3_active_tags.add("shield")
                    elif ex["effect_kind"] == "damage" and ex["subtype"] == "true":
                        l3_active_tags.add("true_dmg")
                rec["effects"] = _merge_effects(rec["effects"], extracted)
                for s in ev_keys:
                    if s not in rec["sources"]:
                        rec["sources"].append(s)

        # Check conflict between Garena official narrative and explicit L3 active claims on Thane-critical mechanisms
        l3_conflicts: list[str] = []
        if "true_dmg" in g_tags and "true_dmg" not in l3_active_tags and any("damage" in str(p) for p in facts):
            l3_conflicts.append("garena_has_true_dmg_missing_in_l3_active")
        if "heal" in g_tags and "heal" not in l3_active_tags and any("heal" in str(p) for p in facts) is False:
            # Garena describes heal not yet structured in L3 (recovered via V3 prose)
            pass
        if l3_conflicts:
            recon_counts["conflict_with_l3"] += 1
            conflict_heroes_list.append({"hero_id": hid, "conflicts": l3_conflicts, "url": g_url})

        # Distinguish NOT_APPLICABLE vs UNKNOWN cleanly on skills without damage/cooldown
        for rec in skills_map.values():
            dmg_effs = [e for e in rec["effects"] if e["effect_kind"] == "damage"]
            if rec["formula_status"] == "UNKNOWN" and not dmg_effs and rec["skill_id"] == "passive":
                heal_or_sh = [e for e in rec["effects"] if e["effect_kind"] in {"heal", "shield"}]
                if not heal_or_sh:
                    rec["formula_status"] = "NOT_APPLICABLE"

        skills_list = sorted(skills_map.values(), key=lambda x: (x["form_id"], x["skill_id"]))
        all_hero_effects = [e for sk in skills_list for e in sk["effects"]]
        live_vn_effects = sum(1 for e in all_hero_effects if e["evidence_layer"] == "LIVE_VN")
        official_undated_effects = sum(1 for e in all_hero_effects if e["evidence_layer"] == "official_undated_or_unresolved")
        if live_vn_effects == 0:
            recon_counts["unverified_quant_only"] += 1

        totals["heroes"] += 1
        if len({sk["skill_id"] for sk in skills_list}) >= 4:
            totals["heroes_with_4plus_skills"] += 1
        totals["skills"] += len(skills_list)
        totals["effects"] += len(all_hero_effects)
        totals["live_vn_effects"] += live_vn_effects
        totals["official_undated_effects"] += official_undated_effects

        heroes_out[hid] = {
            "hero_id": hid,
            "name": l3.get("name") or prior.get("name") or hid,
            "patch_id": knowledge.patch_id,
            "base_stats": base_stats,
            "forms": forms,
            "skills": skills_list,
            "historical_effects": historical_effects,
            "vn_patch_history": patch_hist,
            "reconciliation": {
                "status_vs_upstream": recon_status,
                "garena_url": g_url,
                "garena_skills_fetched": len(gh_skills),
                "changed_critical_mechanisms": changed_mech_tags,
                "l3_conflicts": l3_conflicts,
            },
            "unknowns": list(l3.get("unknown", [])),
            "effect_counts": {
                "total": len(all_hero_effects),
                "live_vn": live_vn_effects,
                "official_undated": official_undated_effects,
                "unverified": len(all_hero_effects) - live_vn_effects,
                "superseded_historical": len(historical_effects),
            },
        }

    totals["reconciliation"] = {
        **recon_counts,
        "updated_vs_upstream_heroes": updated_heroes_list,
        "conflict_with_l3_heroes": conflict_heroes_list,
    }

    payload = {
        "schema_version": "knowledge_v3_1_lossless_2026_11_30",
        "patch_id": knowledge.patch_id,
        "summary": totals,
        "heroes": heroes_out,
    }
    OUT_V3_PATH.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return payload


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Build lossless Hero Knowledge V3.1 corpus")
    parser.add_argument("--refresh-garena", action="store_true", help="Refresh all 130 live Garena VN hero pages")
    args = parser.parse_args()
    out = build_knowledge_v3(refresh_garena=args.refresh_garena)
    s = dict(out["summary"])
    recon = dict(s.get("reconciliation", {}))
    print("KNOWLEDGE V3.1 BUILT:", json.dumps({k: v for k, v in s.items() if k != "reconciliation"}, indent=2, ensure_ascii=False))
    print("RECONCILIATION:", json.dumps({k: v for k, v in recon.items() if k != "updated_vs_upstream_heroes"}, indent=2, ensure_ascii=False))
    print("UPDATED VS UPSTREAM COUNT:", len(recon.get("updated_vs_upstream_heroes", [])))
    for row in recon.get("updated_vs_upstream_heroes", [])[:15]:
        print("  updated:", row)
