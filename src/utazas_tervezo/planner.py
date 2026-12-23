"""Terv-összeállító és fájl-kiíró/betöltő (CLI és szerver közös rétege)."""

from __future__ import annotations

import json
import os
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from . import CELIAC_DISCLAIMER
from .cards import CELIAC_CARDS
from .deadlines import build_deadlines
from .models import (
    PackingItem,
    PackingList,
    RadarInfo,
    TripPlan,
    TripSpec,
    WeatherSummary,
)
from .packing import fetch_open_meteo_summary, generate_packing_list, suggest_card_languages
from .radar import build_radar_info
from .render import render_cards_html, render_trip_html


def _atomic_write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(content, encoding="utf-8")
    os.replace(tmp, path)


def build_trip_plan(
    spec: TripSpec,
    radar_base_url: str | None = None,
    fetch_weather: bool = False,
    probe_radar: bool = False,
    profile: str = "home",
    generated_at: str | None = None,
) -> TripPlan:
    """Teljes TripPlan összeállítása offline-first módon."""
    ts = generated_at or datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    weather = fetch_open_meteo_summary(spec.destination, spec.start_date, spec.days) if fetch_weather else None
    packing = generate_packing_list(spec, weather=weather)
    radar = build_radar_info(spec.destination, base_url=radar_base_url, probe=probe_radar)
    deadlines = build_deadlines(spec, profile=profile, generated_at=ts)
    preferred = suggest_card_languages(spec.destination)
    return TripPlan(
        spec=spec,
        packing=packing,
        radar=radar,
        deadlines=deadlines,
        disclaimer=CELIAC_DISCLAIMER,
        weather=weather,
        generated_at=ts,
        preferred_languages=preferred,
    )


def write_trip_outputs(plan: TripPlan, out_dir: Path) -> dict[str, Path]:
    """`utazas.html`, `kartyak.html`, `utazas.json`, `deadlines.json` atomi kiírása."""
    out_dir.mkdir(parents=True, exist_ok=True)
    trip_html_path = out_dir / "utazas.html"
    cards_html_path = out_dir / "kartyak.html"
    trip_json_path = out_dir / "utazas.json"
    deadlines_json_path = out_dir / "deadlines.json"

    _atomic_write_text(trip_html_path, render_trip_html(plan, CELIAC_CARDS, interactive_server=False))
    _atomic_write_text(cards_html_path, render_cards_html(CELIAC_CARDS, trip_dest=plan.spec.destination))
    _atomic_write_text(trip_json_path, json.dumps(plan.to_dict(), ensure_ascii=False, indent=2) + "\n")
    _atomic_write_text(deadlines_json_path, json.dumps(plan.deadlines, ensure_ascii=False, indent=2) + "\n")

    return {
        "utazas.html": trip_html_path,
        "kartyak.html": cards_html_path,
        "utazas.json": trip_json_path,
        "deadlines.json": deadlines_json_path,
    }


def load_trip_plan_from_json(path: Path) -> TripPlan:
    """Korábban elmentett `utazas.json` visszatöltése TripPlan objektummá."""
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    t = data["trip"]
    spec = TripSpec(
        destination=t["destination"],
        start_date=date.fromisoformat(t["start_date"]),
        days=int(t["days"]),
        transport=t["transport"],
        season=t.get("season"),
        activities=tuple(t.get("activities") or ()),
        temp_c=t.get("temp_c"),
    )
    w_raw = data.get("weather")
    weather = WeatherSummary(**w_raw) if isinstance(w_raw, dict) else None
    r_raw = data["radar"]
    radar = RadarInfo(
        base_url=r_raw["base_url"],
        search_url=r_raw["search_url"],
        city=r_raw["city"],
        reachable=r_raw.get("reachable"),
        status_note=r_raw.get("status_note", ""),
    )
    items: list[PackingItem] = []
    for cat in data["packing"]["categories"]:
        for it in cat["items"]:
            items.append(
                PackingItem(
                    id=it["id"],
                    name=it["name"],
                    category=it["category"],
                    quantity=int(it["quantity"]),
                    unit=it.get("unit", "db"),
                    note=it.get("note", ""),
                    essential=bool(it.get("essential", False)),
                    tags=tuple(it.get("tags") or ()),
                )
            )
    return TripPlan(
        spec=spec,
        packing=PackingList(items=tuple(items)),
        radar=radar,
        deadlines=data["deadlines"],
        disclaimer=data.get("disclaimer", CELIAC_DISCLAIMER),
        weather=weather,
        generated_at=data.get("generated_at", ""),
        preferred_languages=tuple(data.get("preferred_languages") or ()),
    )
