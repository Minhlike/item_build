from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from ..progressive import THANE_SUPPORT_PACK
from ..retrieval import HeroLookupError, Repository, normalize

EvidenceLayer = Literal[
    "LIVE_VN",
    "official_undated_or_unresolved",
    "community_or_unverified",
    "inference",
    "conflict",
    "unknown",
]

LAYER_CONFIDENCE_WEIGHT: dict[str, float] = {
    "LIVE_VN": 1.0,
    "official_undated_or_unresolved": 0.85,
    "community_or_unverified": 0.70,
    "inference": 0.55,
    "conflict": 0.35,
    "unknown": 0.0,
}

# Verified VN CDR cap (40% max cooldown reduction) referenced in enchantment/item facts.
CDR_CAP = 0.40


class SourcedValue(BaseModel):
    """A numeric or categorical fact with explicit verification status and provenance."""

    value: float | int | str | bool | None = None
    unit: str | None = None
    status: str = "UNKNOWN"
    evidence_layer: EvidenceLayer = "unknown"
    sources: list[str] = Field(default_factory=list)
    note: str | None = None

    @property
    def is_known(self) -> bool:
        return self.value is not None and self.evidence_layer != "unknown"

    @property
    def confidence(self) -> float:
        return LAYER_CONFIDENCE_WEIGHT.get(self.evidence_layer, 0.0)


@dataclass(frozen=True)
class ItemRecord:
    """Structured item metadata preserving LIVE_VN vs candidate provenance."""

    id: str
    name: str
    shop_group: str
    activation: str
    tier: int | None
    dot: str
    icon_color: str | None
    icon_source: str | None
    price: SourcedValue
    hp: SourcedValue
    armor: SourcedValue
    magic_defense: SourcedValue
    cdr: SourcedValue
    move_speed_ratio: SourcedValue
    move_speed_flat: SourcedValue
    regen_per_5s: SourcedValue
    unique_groups: tuple[str, ...]
    live_mechanics: dict[str, Any] = field(default_factory=dict)
    candidate_mechanics: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    unknowns: tuple[str, ...] = ()

    @property
    def is_completed_support(self) -> bool:
        return self.shop_group == "support" and self.tier == 3

    @property
    def is_completed_boots(self) -> bool:
        return self.shop_group == "boots" and self.tier == 2

    @property
    def is_component(self) -> bool:
        return self.activation == "stats_only" or self.id in {
            "giap-hiep-si",
            "dai-khang-phep",
            "tim-incubus",
            "nguyen-to-bao-thach",
            "tho-he-bao-thach",
            "hoa-he-bao-thach",
            "phieu-tieu",
        }


@dataclass(frozen=True)
class RuneOption:
    id: str
    name: str
    color: Literal["red", "purple", "green"]
    tier: int
    stats: dict[str, SourcedValue]


@dataclass(frozen=True)
class EnchantmentBranch:
    id: str
    name: str
    tiers: dict[int, list[str]]


class KnowledgeAdapter:
    """Single-source-of-truth adapter over the compiled packs & canonical repository."""

    def __init__(self, root: Path):
        self.root = root.resolve()
        self.repo = Repository(self.root)
        self.version = self.repo.version
        self.patch_id: str = self.version["patch_id"]
        self.as_of: str = self.version["as_of"]
        self.thane_pack: dict[str, Any] = self.repo.read_file(THANE_SUPPORT_PACK)
        self.preference: dict[str, Any] = self.thane_pack["personal_preference"]
        self.items: dict[str, ItemRecord] = {}
        self.runes: dict[str, RuneOption] = {}
        self.enchantments: dict[str, EnchantmentBranch] = {}
        self.spells: dict[str, dict[str, Any]] = {}
        self._hero_cache: dict[str, dict[str, Any]] = {}
        self._hero_l2_cache: dict[str, dict[str, Any] | None] = {}
        self._hero_l3_cache: dict[str, dict[str, Any] | None] = {}
        self._load_catalogs()

    def _extract_stat(
        self,
        entry: dict[str, Any],
        prop_names: tuple[str, ...],
        expected_unit: str | None = None,
    ) -> SourcedValue:
        live = entry.get("live", {})
        candidates = entry.get("candidates", {})
        academy = entry.get("academy_candidates", {})

        for prop in prop_names:
            if prop in live:
                fact = live[prop]
                val = fact.get("value")
                if isinstance(val, dict) and "amount" in val:
                    if expected_unit is None or val.get("unit") == expected_unit:
                        return SourcedValue(
                            value=float(val["amount"]),
                            unit=val.get("unit"),
                            status="LIVE_VN",
                            evidence_layer="LIVE_VN",
                            sources=list(fact.get("evidence", [])),
                        )

        for prop in prop_names:
            claims = candidates.get(prop, [])
            if claims:
                valid_vals: list[tuple[float, str, list[str], str | None]] = []
                has_conflict = False
                for claim in claims:
                    layer = claim.get("evidence_layer", "community_or_unverified")
                    if layer == "conflict":
                        has_conflict = True
                    val = claim.get("value")
                    if isinstance(val, dict) and "amount" in val:
                        if expected_unit is None or val.get("unit") == expected_unit:
                            valid_vals.append(
                                (
                                    float(val["amount"]),
                                    layer,
                                    list(claim.get("evidence", [])),
                                    val.get("unit"),
                                )
                            )
                distinct = {round(v[0], 6) for v in valid_vals}
                if len(distinct) == 1 and not has_conflict:
                    amt, layer, srcs, unit = valid_vals[0]
                    return SourcedValue(
                        value=amt,
                        unit=unit,
                        status="UNVERIFIED",
                        evidence_layer=layer,  # type: ignore[arg-type]
                        sources=srcs,
                    )
                if len(distinct) > 1 or has_conflict:
                    return SourcedValue(
                        value=None,
                        unit=expected_unit,
                        status="CONFLICT",
                        evidence_layer="conflict",
                        sources=[s for v in valid_vals for s in v[2]],
                        note="Các nguồn chưa thống nhất giá trị.",
                    )

        for prop in prop_names:
            val = academy.get(prop)
            if isinstance(val, dict) and "amount" in val:
                if expected_unit is None or val.get("unit") == expected_unit:
                    return SourcedValue(
                        value=float(val["amount"]),
                        unit=val.get("unit"),
                        status="UNVERIFIED",
                        evidence_layer="official_undated_or_unresolved",
                        sources=["academy-items"],
                    )

        return SourcedValue(value=None, unit=expected_unit, status="UNKNOWN", evidence_layer="unknown")

    def _extract_icon(self, item_id: str, entry: dict[str, Any]) -> tuple[str, str | None, str | None]:
        shortlist = self.thane_pack.get("shortlist", {})
        if item_id in shortlist and "icon_reference" in shortlist[item_id]:
            ref = shortlist[item_id]["icon_reference"]
            return ref.get("dot", "⚪"), ref.get("color"), ref.get("source")
        color = None
        src = None
        for key in ("identity.official-icon-color", "identity.official-artwork-color"):
            claims = entry.get("candidates", {}).get(key, [])
            if claims:
                color = claims[0].get("value")
                src = ",".join(claims[0].get("evidence", []))
                break
        dot_map = {
            "do": "🔴",
            "cam": "🟠",
            "vang": "🟡",
            "luc": "🟢",
            "xanh-ngoc": "🟢",
            "lam": "🔵",
            "tim": "🟣",
            "xam": "⚪",
            "hong": "🩷",
        }
        return dot_map.get(str(color), "⚪"), color, src

    def _load_catalogs(self) -> None:
        for group in ("support", "boots", "defense"):
            path = self.repo.catalogs[group]
            entries = self.repo.read_file(path)["entries"]
            for item_id, entry in entries.items():
                tier_sv = self._extract_stat(entry, ("shop.tier",), "count")
                tier = int(tier_sv.value) if tier_sv.value is not None else None
                dot, icon_color, icon_src = self._extract_icon(item_id, entry)
                unique_groups: set[str] = set()
                live_mech: dict[str, Any] = {}
                cand_mech: dict[str, list[dict[str, Any]]] = {}
                for prop, fact in entry.get("live", {}).items():
                    val = fact.get("value")
                    if isinstance(val, dict):
                        if "unique_group" in val:
                            unique_groups.add(val["unique_group"])
                        if "effect" in val:
                            live_mech[prop] = val
                for prop, claims in entry.get("candidates", {}).items():
                    for claim in claims:
                        val = claim.get("value")
                        if isinstance(val, dict):
                            if "unique_group" in val and claim.get("evidence_layer") != "conflict":
                                unique_groups.add(val["unique_group"])
                            if "effect" in val:
                                cand_mech.setdefault(prop, []).append(claim)
                self.items[item_id] = ItemRecord(
                    id=item_id,
                    name=entry["name"],
                    shop_group=entry["shop_group"],
                    activation=entry.get("activation", "unknown"),
                    tier=tier,
                    dot=dot,
                    icon_color=icon_color,
                    icon_source=icon_src,
                    price=self._extract_stat(entry, ("stat.price",), "gold"),
                    hp=self._extract_stat(entry, ("stat.hp",), "hp"),
                    armor=self._extract_stat(entry, ("stat.armor",), "armor"),
                    magic_defense=self._extract_stat(entry, ("stat.magic-defense",), "magic_defense"),
                    cdr=self._extract_stat(entry, ("stat.cooldown-reduction", "stat.cdr"), "ratio"),
                    move_speed_ratio=self._extract_stat(entry, ("stat.move",), "ratio"),
                    move_speed_flat=self._extract_stat(entry, ("stat.move-speed", "stat.move"), "move_speed"),
                    regen_per_5s=self._extract_stat(entry, ("stat.hp-regen", "stat.regen"), "hp_per_5_seconds"),
                    unique_groups=tuple(sorted(unique_groups)),
                    live_mechanics=live_mech,
                    candidate_mechanics=cand_mech,
                    unknowns=tuple(entry.get("unknown", ())),
                )

        runes_data = self.repo.read_file(self.repo.catalogs["runes"])["entries"]
        for rune_id, entry in runes_data.items():
            cands = entry.get("candidates", {})
            tier_val = cands.get("rune.tier", [{}])[0].get("value", {}).get("amount", 0)
            color_val = cands.get("rune.color", [{}])[0].get("value")
            if color_val not in {"red", "purple", "green"}:
                continue
            stats: dict[str, SourcedValue] = {}
            for prop in cands:
                if prop.startswith("stat."):
                    sv = self._extract_stat(entry, (prop,))
                    if sv.is_known:
                        stats[prop] = sv
            self.runes[rune_id] = RuneOption(
                id=rune_id,
                name=entry["name"],
                color=color_val,
                tier=int(tier_val),
                stats=stats,
            )

        ench_data = self.repo.read_file(self.repo.catalogs["enchantments"])["entries"]
        for branch_id, entry in ench_data.items():
            tiers: dict[int, list[str]] = {1: [], 2: [], 3: []}
            all_keys = set(entry.get("live", {}).keys()) | set(entry.get("candidates", {}).keys())
            for prop in sorted(all_keys):
                if prop.startswith("tier-"):
                    parts = prop.split(".")
                    if len(parts) >= 2 and parts[0].startswith("tier-"):
                        tier_num = int(parts[0].split("-")[1])
                        node_id = parts[1]
                        if tier_num in tiers and node_id not in tiers[tier_num]:
                            tiers[tier_num].append(node_id)
            self.enchantments[branch_id] = EnchantmentBranch(
                id=branch_id, name=entry["name"], tiers=tiers
            )

        self.spells = self.repo.read_file(self.repo.catalogs["spells"])["entries"]

    def identify_hero(self, name: str) -> str:
        return self.repo.identify(name)

    def parse_hero_list(self, raw_names: list[str] | str) -> list[str]:
        """Parse comma-separated or list hero names, preserving strict lookup & preventing duplicates."""
        if isinstance(raw_names, str):
            tokens = [tok.strip() for tok in raw_names.split(",") if tok.strip()]
        else:
            tokens = []
            for item in raw_names:
                for tok in item.split(","):
                    cleaned = tok.strip()
                    if cleaned:
                        tokens.append(cleaned)
        if not tokens:
            raise HeroLookupError("Cần nhập ít nhất 1 tướng địch (tối đa 5).")
        resolved: list[str] = []
        seen: set[str] = set()
        duplicates: list[str] = []
        for token in tokens:
            hero_id = self.identify_hero(token)
            if hero_id in seen:
                duplicates.append(self.hero_name(hero_id))
            else:
                seen.add(hero_id)
                resolved.append(hero_id)
        if duplicates:
            raise HeroLookupError(f"Danh sách tướng bị trùng: {', '.join(duplicates)}.")
        if len(resolved) > 5:
            raise HeroLookupError(f"Tối đa 5 tướng địch, đã nhận {len(resolved)}.")
        return resolved

    def suggest_heroes(self, prefix: str, limit: int = 8) -> list[tuple[str, str]]:
        """Autocomplete helper matching Vietnamese diacritic or ASCII hero names/aliases."""
        q = normalize(prefix)
        if not q:
            return []
        matches: list[tuple[int, str, str]] = []
        for hero_id, (name, _, _, labels) in self.repo.groups["heroes"].items():
            best = 0
            for label in (name, hero_id, *labels):
                nl = normalize(label)
                if nl.startswith(q):
                    best = max(best, 100 - len(nl))
                elif q in nl:
                    best = max(best, 50 - len(nl))
            if best > 0:
                matches.append((best, name, hero_id))
        matches.sort(key=lambda row: (-row[0], row[1]))
        return [(hero_id, name) for _, name, hero_id in matches[:limit]]

    def hero_name(self, hero_id: str) -> str:
        return self.repo.groups["heroes"][hero_id][0]

    def get_hero_l1(self, hero_id: str) -> dict[str, Any]:
        if hero_id not in self._hero_cache:
            self._hero_cache[hero_id] = self.repo.read_file(f"packs/l1/heroes/{hero_id}.json")
        return self._hero_cache[hero_id]

    def get_hero_l2(self, hero_id: str) -> dict[str, Any] | None:
        if hero_id not in self._hero_l2_cache:
            path = self.root / "packs" / "heroes" / f"{hero_id}.json"
            if path.exists():
                self._hero_l2_cache[hero_id] = self.repo.read_file(f"packs/heroes/{hero_id}.json")
            else:
                self._hero_l2_cache[hero_id] = None
        return self._hero_l2_cache[hero_id]

    def get_hero_canonical(self, hero_id: str) -> dict[str, Any] | None:
        if hero_id not in self._hero_l3_cache:
            path = self.root / "knowledge" / "heroes" / f"{hero_id}.json"
            if path.exists():
                self._hero_l3_cache[hero_id] = self.repo.read_file(f"knowledge/heroes/{hero_id}.json")
            else:
                self._hero_l3_cache[hero_id] = None
        return self._hero_l3_cache[hero_id]

    def legal_support_items(self) -> list[ItemRecord]:
        """Return legal Tier-3 support items (defaulting to Earth/Fire core for Thane SP)."""
        order = [
            "dai-dia-mo-troi",
            "dai-dia-than-khien",
            "dai-dia-ma-nhan",
            "dai-dia-hoi-huyet",
            "dai-dia-than-toc",
            "liet-hoa-mo-troi",
            "liet-hoa-than-khien",
            "liet-hoa-ma-nhan",
            "liet-hoa-hoi-huyet",
            "liet-hoa-than-toc",
        ]
        return [self.items[i] for i in order if i in self.items]

    def legal_boots(self) -> list[ItemRecord]:
        return [
            self.items[i]
            for i in ("giay-kien-cuong", "giay-ho-ve", "giay-thuat-si", "giay-hermes")
            if i in self.items
        ]

    def legal_defense_items(self) -> list[ItemRecord]:
        excluded = set(self.preference.get("excluded_items", []))
        manual_ok = self.preference.get("manual_activation", {}).get("defense", False)
        out: list[ItemRecord] = []
        for item_id, item in self.items.items():
            if item.shop_group != "defense" or item.is_component:
                continue
            if item_id in excluded:
                continue
            if item.activation in {"manual", "mixed"} and not manual_ok:
                continue
            out.append(item)
        return sorted(out, key=lambda it: it.id)


def resolve_engine_data_path(filename: str) -> Path:
    """Resolve data file path under engine/data across source tree and PyInstaller frozen bundle."""
    import sys

    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        meipass_candidate = Path(sys._MEIPASS).resolve() / "item_build" / "engine" / "data" / filename
        if meipass_candidate.exists():
            return meipass_candidate
    return Path(__file__).resolve().parent / "data" / filename
