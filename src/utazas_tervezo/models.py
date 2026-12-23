"""Adatmodellek és segédfüggvények az utazás-tervezőhöz."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta
from typing import Any

TRANSPORTS: tuple[str, ...] = ("vonat", "repulo", "auto", "busz")
SEASONS: tuple[str, ...] = ("tel", "tavasz", "nyar", "osz")
ACTIVITIES: tuple[str, ...] = (
    "varosnezes",
    "tura",
    "strand",
    "uzleti",
    "otthoni_fozes",
)

TRANSPORT_LABELS: dict[str, str] = {
    "vonat": "Vonat",
    "repulo": "Repülő",
    "auto": "Autó",
    "busz": "Busz",
}

SEASON_LABELS: dict[str, str] = {
    "tel": "Tél",
    "tavasz": "Tavasz",
    "nyar": "Nyár",
    "osz": "Ősz",
}

ACTIVITY_LABELS: dict[str, str] = {
    "varosnezes": "Városnézés",
    "tura": "Túra",
    "strand": "Strand / vízpart",
    "uzleti": "Üzleti / munka",
    "otthoni_fozes": "Saját főzés (apartman)",
}


def slugify(text: str) -> str:
    """Ékezet-eltávolító, stabil URL/fájl-azonosító."""
    normalized = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-z0-9]+", "-", normalized.lower()).strip("-")
    return slug or "utazas"


def infer_season(day: date) -> str:
    """Északi féltekei évszak becslése dátumból."""
    if day.month in (12, 1, 2):
        return "tel"
    if day.month in (3, 4, 5):
        return "tavasz"
    if day.month in (6, 7, 8):
        return "nyar"
    return "osz"


@dataclass(frozen=True)
class TripSpec:
    destination: str
    start_date: date
    days: int
    transport: str = "vonat"
    season: str | None = None
    activities: tuple[str, ...] = ("varosnezes",)
    temp_c: float | None = None

    def __post_init__(self) -> None:
        dest = self.destination.strip()
        if not dest:
            raise ValueError("Az úti cél nem lehet üres.")
        if len(dest) > 120:
            raise ValueError("Az úti cél legfeljebb 120 karakter lehet.")
        object.__setattr__(self, "destination", dest)

        if self.days < 1 or self.days > 90:
            raise ValueError("Az utazás hossza 1 és 90 nap között legyen.")

        if self.transport not in TRANSPORTS:
            raise ValueError(f"Ismeretlen közlekedési mód: {self.transport!r}")

        resolved_season = self.season if self.season else infer_season(self.start_date)
        if resolved_season not in SEASONS:
            raise ValueError(f"Ismeretlen évszak: {resolved_season!r}")
        object.__setattr__(self, "season", resolved_season)

        cleaned_acts = tuple(dict.fromkeys(a.strip() for a in self.activities if a.strip()))
        for act in cleaned_acts:
            if act not in ACTIVITIES:
                raise ValueError(f"Ismeretlen program/tevékenység: {act!r}")
        object.__setattr__(self, "activities", cleaned_acts)

    @property
    def end_date(self) -> date:
        return self.start_date + timedelta(days=self.days - 1)

    @property
    def trip_id(self) -> str:
        return f"{slugify(self.destination)}-{self.start_date.isoformat()}"

    def to_dict(self) -> dict[str, Any]:
        return {
            "trip_id": self.trip_id,
            "destination": self.destination,
            "start_date": self.start_date.isoformat(),
            "end_date": self.end_date.isoformat(),
            "days": self.days,
            "transport": self.transport,
            "transport_label": TRANSPORT_LABELS[self.transport],
            "season": self.season,
            "season_label": SEASON_LABELS[self.season or "tavasz"],
            "activities": list(self.activities),
            "activity_labels": [ACTIVITY_LABELS[a] for a in self.activities],
            "temp_c": self.temp_c,
        }


@dataclass(frozen=True)
class WeatherSummary:
    source: str
    temp_min_c: float | None
    temp_max_c: float | None
    temp_avg_c: float | None
    precipitation_mm: float | None = None
    note: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class PackingItem:
    id: str
    name: str
    category: str
    quantity: int = 1
    unit: str = "db"
    note: str = ""
    essential: bool = False
    tags: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class PackingList:
    items: tuple[PackingItem, ...]

    @property
    def categories(self) -> list[str]:
        return list(dict.fromkeys(item.category for item in self.items))

    def by_category(self) -> dict[str, list[PackingItem]]:
        grouped: dict[str, list[PackingItem]] = {}
        for item in self.items:
            grouped.setdefault(item.category, []).append(item)
        return grouped

    def to_dict(self) -> dict[str, Any]:
        return {
            "total_items": len(self.items),
            "categories": [
                {
                    "name": cat,
                    "items": [it.to_dict() for it in items],
                }
                for cat, items in self.by_category().items()
            ],
        }


@dataclass(frozen=True)
class CeliacCard:
    code: str
    language_name_hu: str
    language_name_native: str
    headline: str
    greeting: str
    body: str
    avoid_label: str
    avoid_items: tuple[str, ...]
    contamination_label: str
    contamination_text: str
    question: str
    thanks: str
    verified: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class RadarInfo:
    base_url: str
    search_url: str
    city: str
    reachable: bool | None = None
    status_note: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class TripPlan:
    spec: TripSpec
    packing: PackingList
    radar: RadarInfo
    deadlines: dict[str, Any]
    disclaimer: str
    weather: WeatherSummary | None = None
    generated_at: str = ""
    preferred_languages: tuple[str, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, Any]:
        return {
            "generated_at": self.generated_at,
            "disclaimer": self.disclaimer,
            "trip": self.spec.to_dict(),
            "weather": self.weather.to_dict() if self.weather else None,
            "radar": self.radar.to_dict(),
            "preferred_languages": list(self.preferred_languages),
            "packing": self.packing.to_dict(),
            "deadlines": self.deadlines,
        }
