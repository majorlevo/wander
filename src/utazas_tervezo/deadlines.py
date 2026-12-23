"""`deadlines.json` export az `emlekezteto-motor` `DeadlinesJsonSource` sémája szerint."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from .models import TRANSPORT_LABELS, TripSpec


def build_deadlines(
    spec: TripSpec,
    profile: str = "home",
    generated_at: str | None = None,
) -> dict[str, Any]:
    """Határidő-elemek generálása (`load_deadlines_json` kompatibilis `{"items": [...]}`)."""
    ts = generated_at or datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    start = spec.start_date
    tid = spec.trip_id
    dest = spec.destination
    transport_hu = TRANSPORT_LABELS.get(spec.transport, spec.transport)

    items: list[dict[str, Any]] = [
        {
            "id": f"utazas:{tid}:okmany",
            "title": f"Utazás ({dest}): személyi / útlevél és EK-kártya ellenőrzése",
            "due_date": (start - timedelta(days=14)).isoformat(),
            "kind": "okmany",
            "lead_days": "7,3,1,0",
            "profile": profile,
            "source": "utazas-tervezo",
            "note": f"Indulás: {start.isoformat()} ({spec.days} nap, {transport_hu}).",
        },
        {
            "id": f"utazas:{tid}:biztositas",
            "title": f"Utazás ({dest}): utasbiztosítás megkötése / ellenőrzése",
            "due_date": (start - timedelta(days=7)).isoformat(),
            "kind": "hatarido",
            "lead_days": "3,1,0",
            "profile": profile,
            "source": "utazas-tervezo",
            "note": "Kötvény és segélyhívó offline mentése.",
        },
        {
            "id": f"utazas:{tid}:gm-ellatmany",
            "title": f"Utazás ({dest}): gluténmentes útravaló és kártyák előkészítése",
            "due_date": (start - timedelta(days=2)).isoformat(),
            "kind": "hatarido",
            "lead_days": "2,1,0",
            "profile": profile,
            "source": "utazas-tervezo",
            "note": "GM kenyér, keksz, zip-tasakok, nyomtatott kártyák; összetevők és keresztszennyeződés ellenőrzése szükséges (cöliákia).",
        },
        {
            "id": f"utazas:{tid}:indulas",
            "title": f"Indulás: {dest} ({spec.days} nap, {transport_hu})",
            "due_date": start.isoformat(),
            "kind": "hatarido",
            "lead_days": "1,0",
            "profile": profile,
            "source": "utazas-tervezo",
            "note": f"Visszatérés: {spec.end_date.isoformat()}.",
        },
    ]

    return {
        "schema": "emlekezteto-deadlines-v1",
        "source": "utazas-tervezo",
        "generated_at": ts,
        "trip_id": tid,
        "items": items,
    }
