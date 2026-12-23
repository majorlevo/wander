"""Open-Meteo havi átlagos napi maximum (az utolsó 3 év archívumából), 180 napos gyorsítótárral.

Külső kérésbe csak a cél koordinátája (2 tizedesre kerekítve, ~1 km) és a dátumtartomány megy. Hiányzó adat None.
A dátumtartomány a hónap első napjához igazodik (a gyorsítótár-kulcs egy hónapig állandó, a TTL 180 nap).
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from typing import Any, Mapping, Optional

from home_common.cache import CachedFetcher
from home_common.fetch import Source

FORRAS_ID = "open-meteo"
ALAP_URL = "https://archive-api.open-meteo.com/v1/archive"
GYORSITOTAR_MASODPERC = 180 * 24 * 3600
EVEK = 3


def forras() -> Source:
    return Source(FORRAS_ID, ALAP_URL)


def tartomany(ma: date, evek: int = EVEK) -> tuple[date, date]:
    """Az utolsó `evek` év: a hónap első napjától `evek` évvel korábbi első naptól az előző hónap végéig."""
    elso = ma.replace(day=1)
    return elso.replace(year=elso.year - evek), elso - timedelta(days=1)


def havi_atlag(adat: Mapping[str, Any]) -> dict[int, Optional[float]]:
    """Az Open-Meteo `daily` blokkjából hónap (1-12) -> átlagos napi maximum (°C, 1 tizedes); adat nélküli hónap: None."""
    napi = adat.get("daily") or {}
    gyujto: dict[int, list[float]] = defaultdict(list)
    for nap, ertek in zip(napi.get("time") or [], napi.get("temperature_2m_max") or []):
        if isinstance(ertek, (int, float)) and not isinstance(ertek, bool):
            gyujto[int(str(nap)[5:7])].append(float(ertek))
    return {h: (round(sum(gyujto[h]) / len(gyujto[h]), 1) if gyujto.get(h) else None) for h in range(1, 13)}


def lekerdez(fetcher: CachedFetcher, lat: float, lon: float, ma: date) -> dict[int, Optional[float]]:
    """Havi átlag egy helyre (hálózat a fetcher kapuján át, 180 napos gyorsítótárral)."""
    tol, ig = tartomany(ma)
    r = fetcher.get(ALAP_URL, FORRAS_ID, {
        "latitude": round(lat, 2), "longitude": round(lon, 2),
        "start_date": tol.isoformat(), "end_date": ig.isoformat(),
        "daily": "temperature_2m_max", "timezone": "auto"}, ttl_s=GYORSITOTAR_MASODPERC)
    return havi_atlag(r.json())
