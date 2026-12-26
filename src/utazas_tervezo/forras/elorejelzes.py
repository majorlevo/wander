"""Open-Meteo napra bontott adatok egy úthoz: előrejelzés, levegő/UV/pollen, és a múlt évek azonos napjai.

  - kulcs nincs; minden hívás a `home_common.fetch` kapuján és a gyorsítótáron megy, forrásonkénti napi kerettel;
  - a kérésbe CSAK a 2 tizedesre kerekített koordináta, dátum és a kért mezők neve kerül;
  - `csak_tarolt`: hálózat nélkül, a gyorsítótárból (a csomaglistához: az nem indíthat külső lekérést);
  - hiba esetén nincs kivétel: `Lekeres.hiba`. Adatforrás: Open-Meteo (CC BY 4.0), levegő és pollen: Copernicus CAMS.
"""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Mapping, Optional

from home_common.cache import Cache, CachedFetcher
from home_common.fetch import DailyCounter, FetchError, Source, utc_now

from .lekerok import Lekeres, _hiba_szoveg

ELOREJELZES, LEVEGO, ARCHIVUM = "om-elorejelzes", "om-levego", "om-archivum"
ELOREJELZES_URL = "https://api.open-meteo.com/v1/forecast"
LEVEGO_URL = "https://air-quality-api.open-meteo.com/v1/air-quality"
ARCHIVUM_URL = "https://archive-api.open-meteo.com/v1/archive"
NAPI_KERET = {ELOREJELZES: 200, LEVEGO: 200, ARCHIVUM: 100}

ELOREJELZES_NAP = 16  # ennyi napra előre jön előrejelzés (a mai nappal együtt)
LEVEGO_NAP = 7  # a levegő-API legfeljebb ennyi napot ad (a pollen ennél is rövidebb lehet)
ELOREJELZES_TTL = 3 * 3600
SZOKASOS_TTL = 90 * 24 * 3600
TAROLT_ELOREJELZES_MAX = timedelta(hours=48)  # a csomaglista ennél régebbi előrejelzésre nem épít

POLLENEK = ("alder_pollen", "birch_pollen", "grass_pollen", "mugwort_pollen", "olive_pollen", "ragweed_pollen")
NAPI_MEZOK = ("temperature_2m_max,temperature_2m_min,precipitation_probability_max,precipitation_sum,snowfall_sum,"
              "wind_speed_10m_max,wind_gusts_10m_max,uv_index_max")
ORAS_MEZOK = "apparent_temperature,precipitation_probability,uv_index"
LEVEGO_MEZOK = "uv_index,european_aqi,pm2_5,ozone," + ",".join(POLLENEK)
ARCHIV_NAPI = "temperature_2m_max,temperature_2m_min,precipitation_sum,snowfall_sum,wind_speed_10m_max"


def forrasok(adatk: "str | Path", *, ora: Callable[[], datetime] = utc_now) -> dict[str, Source]:
    d = Path(adatk) / "keretek"
    url = {ELOREJELZES: ELOREJELZES_URL, LEVEGO: LEVEGO_URL, ARCHIVUM: ARCHIVUM_URL}
    return {k: Source(k, url[k], quota=DailyCounter(d / f"{k}.json", n, clock=ora)) for k, n in NAPI_KERET.items()}


def _hely(lat: float, lon: float) -> dict:
    return {"latitude": f"{float(lat):.2f}", "longitude": f"{float(lon):.2f}", "timezone": "auto"}


class Idojaras:
    def __init__(self, fetcher: CachedFetcher, cache: Cache, *, csak_tarolt: bool = False,
                 ora: Callable[[], datetime] = utc_now) -> None:
        self.f, self.cache, self.csak_tarolt, self.ora = fetcher, cache, csak_tarolt, ora

    def _kerel(self, forras: str, url: str, params: Mapping[str, Any], ttl: int) -> Lekeres:
        try:
            if self.csak_tarolt:
                e = self.cache.get(forras, url, params, allow_stale=True)
                if e is None:
                    return Lekeres(None, None, False, "nincs mentett adat")
                ido = datetime.strptime(e.fetched_at, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
                if forras != ARCHIVUM and ttl == ELOREJELZES_TTL and self.ora() - ido > TAROLT_ELOREJELZES_MAX:
                    return Lekeres(None, None, False, "a mentett adat túl régi")
                adat, lekerve, regi = json.loads(e.body.decode("utf-8")), e.fetched_at, e.expired
            else:
                r = self.f.get(url, forras, params, ttl_s=ttl)
                adat, lekerve, regi = r.json(), r.fetched_at, bool(r.stale)
            if not isinstance(adat, dict) or not isinstance(adat.get("hourly"), dict):
                raise ValueError
            return Lekeres(adat, lekerve, regi)
        except (FetchError, ValueError, AttributeError) as exc:
            return Lekeres(None, None, False, _hiba_szoveg(exc) if isinstance(exc, FetchError) else "a válasz nem értelmezhető")

    def elorejelzes(self, lat: float, lon: float) -> Lekeres:
        return self._kerel(ELOREJELZES, ELOREJELZES_URL, {**_hely(lat, lon), "daily": NAPI_MEZOK, "hourly": ORAS_MEZOK,
                                                          "forecast_days": ELOREJELZES_NAP}, ELOREJELZES_TTL)

    def levego(self, lat: float, lon: float) -> Lekeres:
        return self._kerel(LEVEGO, LEVEGO_URL, {**_hely(lat, lon), "hourly": LEVEGO_MEZOK, "forecast_days": LEVEGO_NAP},
                           ELOREJELZES_TTL)

    def mult_ido(self, lat: float, lon: float, tol: date, ig: date) -> Lekeres:
        return self._kerel(ARCHIVUM, ARCHIVUM_URL, {**_hely(lat, lon), "daily": ARCHIV_NAPI, "hourly": "apparent_temperature",
                                                    "start_date": tol.isoformat(), "end_date": ig.isoformat()}, SZOKASOS_TTL)

    def mult_levego(self, lat: float, lon: float, tol: date, ig: date) -> Lekeres:
        return self._kerel(LEVEGO, LEVEGO_URL, {**_hely(lat, lon), "hourly": LEVEGO_MEZOK,
                                                "start_date": tol.isoformat(), "end_date": ig.isoformat()}, SZOKASOS_TTL)
