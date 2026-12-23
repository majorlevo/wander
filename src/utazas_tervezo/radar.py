"""Kapcsolat (deep link + opcionális csak-olvasó ellenőrzés) a glutenmentes-radar felé."""

from __future__ import annotations

import os
import urllib.error
import urllib.parse
import urllib.request

from .models import RadarInfo

RADAR_ENV = "UTAZAS_RADAR_URL"


def radar_alap_url() -> str | None:
    """A radar alap URL-je a környezeti változóból; ha nincs beállítva, None (a radar-link ilyenkor kimarad)."""
    ertek = os.environ.get(RADAR_ENV, "").strip()
    return ertek or None


def build_radar_url(city: str, base_url: str, include_l2: bool = True) -> str:
    """Deep link összeállítása a glutenmentes-radar keresőjéhez."""
    clean_base = base_url.rstrip("/")
    params: dict[str, str] = {"q": city.strip()}
    if include_l2:
        params["l2"] = "1"
    return f"{clean_base}/?{urllib.parse.urlencode(params)}"


def build_radar_info(
    city: str,
    base_url: str | None = None,
    probe: bool = False,
    timeout: int = 2,
) -> RadarInfo:
    """RadarInfo létrehozása; `probe=True` esetén csak-olvasó GET /healthz.
    Alap URL nélkül (nincs megadva, és nincs `UTAZAS_RADAR_URL`) nincs link: a `search_url` üres."""
    if base_url is None:
        base_url = radar_alap_url()
    if not base_url:
        return RadarInfo(base_url="", search_url="", city=city.strip(), reachable=None,
                         status_note=f"A glutenmentes-radar címe nincs beállítva ({RADAR_ENV}), ezért nincs link.")
    search_url = build_radar_url(city, base_url=base_url, include_l2=True)
    if not probe:
        return RadarInfo(
            base_url=base_url.rstrip("/"),
            search_url=search_url,
            city=city.strip(),
            reachable=None,
            status_note="Offline link (elérhetőség nem ellenőrzött). Helyi hálózaton nyisd meg közvetlenül.",
        )

    health_url = f"{base_url.rstrip('/')}/healthz"
    req = urllib.request.Request(
        health_url,
        headers={"User-Agent": "utazas-tervezo/0.1", "Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            ok = 200 <= int(getattr(resp, "status", 200)) < 400
        return RadarInfo(
            base_url=base_url.rstrip("/"),
            search_url=search_url,
            city=city.strip(),
            reachable=ok,
            status_note="A glutenmentes-radar elérhető." if ok else "A glutenmentes-radar váratlan választ adott.",
        )
    except (urllib.error.URLError, TimeoutError, OSError):
        return RadarInfo(
            base_url=base_url.rstrip("/"),
            search_url=search_url,
            city=city.strip(),
            reachable=False,
            status_note="A glutenmentes-radar jelenleg nem elérhető (a link ettől még elmentve).",
        )
