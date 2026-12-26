"""Az „Idő és ruha” nézet összerakása: napról napra előrejelzés VAGY „ilyenkor szokásos”, sosem keverve egy napon belül.

  - előrejelzés: a mai naptól `ELOREJELZES_NAP` napig; azon túl (vagy ha az előrejelzés hiányzik) az utolsó `EVEK` év
    azonos napjai (±`ABLAK` nap) alapján „szokásos”: mediánok, sávok, esőnél csak esély;
  - hiányzó adat None, sosem nulla; a pollen hiánya „nincs adat”, nem „nincs pollen”;
  - a „ma” a város időzónájában értendő (a hívó adja).
"""

from __future__ import annotations

from datetime import date, timedelta
from statistics import median
from typing import Any, Mapping, Optional, Sequence

from . import ruha
from .forras import elorejelzes as ej

EVEK = 3
ABLAK = 5  # ± nap a múlt évekből
MIN_MINTA = 10  # ennél kevesebb mintanapból nem mondunk „szokásost”
ARCHIV_KESES = 7  # az archívum ennyi nappal jár a mai nap mögött
ESOS_NAP_MM = 1.0
NAPSZAKOK = {"reggel": range(7, 11), "delutan": range(12, 17), "este": range(18, 22)}
SZABADBAN = range(8, 21)  # ezek az órák jöhetnek szóba a legjobb idősávnál
ABLAK_MIN_ORA = 3
HOSEG, ROSSZ_LEVEGO, ESOS_ORA = 30, 60, 50

# WHO UV-index kategóriák (a kerekített indexre): (eddig, név)
UV_KATEGORIAK = ((2, "alacsony"), (5, "mérsékelt"), (7, "erős"), (10, "nagyon erős"), (999, "extrém"))
# Európai levegőminőségi index és a két szennyező sávjai (µg/m³): (eddig, szó)
AQI_SAVOK = ((20, "jó"), (40, "megfelelő"), (60, "közepes"), (80, "rossz"), (100, "nagyon rossz"), (1e9, "rendkívül rossz"))
PM25_SAVOK = ((10, "jó"), (20, "megfelelő"), (25, "közepes"), (50, "rossz"), (75, "nagyon rossz"), (1e9, "rendkívül rossz"))
OZON_SAVOK = ((50, "jó"), (100, "megfelelő"), (130, "közepes"), (240, "rossz"), (380, "nagyon rossz"), (1e9, "rendkívül rossz"))
# Pollen (szem/m³): faj -> (név, „számottevő” küszöb, „magas” küszöb). Tájékoztató, általános küszöbök.
POLLEN = {"alder_pollen": ("éger", 10, 100), "birch_pollen": ("nyír", 10, 100), "grass_pollen": ("pázsitfű", 10, 50),
          "mugwort_pollen": ("üröm", 10, 50), "olive_pollen": ("olajfa", 50, 200), "ragweed_pollen": ("parlagfű", 5, 20)}


def _sz(x: Any) -> Optional[float]:
    return float(x) if isinstance(x, (int, float)) and not isinstance(x, bool) else None


def _sav_szo(x: Optional[float], savok) -> Optional[str]:
    return None if x is None else next(sz for eddig, sz in savok if x <= eddig)


def uv_kategoria(x: Optional[float]) -> Optional[str]:
    return None if x is None else next(n for eddig, n in UV_KATEGORIAK if int(x + 0.5) <= eddig)


def aqi_szo(x: Optional[float]) -> Optional[str]:
    return _sav_szo(x, AQI_SAVOK)


def pollen_szint(faj: str, x: Optional[float]) -> Optional[str]:
    """„közepes” vagy „magas”, ha számottevő; különben None."""
    if x is None:
        return None
    _, kozepes, magas = POLLEN[faj]
    return "magas" if x >= magas else "közepes" if x >= kozepes else None


def _napi(adat: Optional[Mapping]) -> dict[str, dict]:
    d = (adat or {}).get("daily") or {}
    ki: dict[str, dict] = {}
    for i, nap in enumerate(d.get("time") or []):
        ki[str(nap)] = {k: _sz(v[i]) if i < len(v) else None for k, v in d.items() if k != "time"}
    return ki


def _oras(adat: Optional[Mapping]) -> dict[str, dict[str, dict[int, float]]]:
    """nap -> mező -> óra -> érték (a None kimarad)."""
    d = (adat or {}).get("hourly") or {}
    ki: dict[str, dict[str, dict[int, float]]] = {}
    for i, ido in enumerate(d.get("time") or []):
        nap, ora = str(ido)[:10], int(str(ido)[11:13])
        for k, v in d.items():
            if k != "time" and i < len(v) and _sz(v[i]) is not None:
                ki.setdefault(nap, {}).setdefault(k, {})[ora] = float(v[i])
    return ki


def _atlag(orak: Mapping[int, float], melyik) -> Optional[float]:
    l = [orak[o] for o in melyik if o in orak]
    return sum(l) / len(l) if l else None


def _ker(x: Optional[float], jegy: int = 0):
    if x is None:
        return None
    return round(x, jegy) if jegy else int(round(x))


def _med(l: Sequence[Optional[float]]) -> Optional[float]:
    l = [x for x in l if x is not None]
    return median(l) if l else None


def _kvantilis(l: Sequence[Optional[float]], q: float) -> Optional[float]:
    l = sorted(x for x in l if x is not None)
    if not l:
        return None
    h = (len(l) - 1) * q
    a = int(h)
    return l[a] + (l[min(a + 1, len(l) - 1)] - l[a]) * (h - a)


def _tartomany(orak: Sequence[int]) -> Optional[list[int]]:
    return [min(orak), max(orak) + 1] if orak else None


def legjobb_ablak(oras_ido: Mapping[str, Mapping[int, float]], oras_levego: Mapping[str, Mapping[int, float]]) -> Optional[dict]:
    """A leghosszabb zavartalan sáv a szabadban, CSAK ha van zavaró óra is (erős UV, hőség, rossz levegő, eső)."""
    uv = oras_ido.get("uv_index") or {}
    hom = oras_ido.get("apparent_temperature") or {}
    eso = oras_ido.get("precipitation_probability") or {}
    aqi = oras_levego.get("european_aqi") or {}
    okok, jok = [], []
    for o in SZABADBAN:
        baj = [n for n, rossz in (("erős napsütés", uv.get(o, 0) >= ruha.UV_KALAP - 0.5), ("hőség", hom.get(o, 0) >= HOSEG),
                                  ("rosszabb levegő", aqi.get(o, 0) > ROSSZ_LEVEGO), ("eső", eso.get(o, 0) >= ESOS_ORA)) if rossz]
        okok += [b for b in baj if b not in okok]
        if not baj and o in hom:
            jok.append(o)
    if not okok:
        return None
    futamok: list[list[int]] = []
    for o in jok:
        if futamok and futamok[-1][-1] == o - 1:
            futamok[-1].append(o)
        else:
            futamok.append([o])
    best = max(futamok, key=len, default=[])
    if len(best) < ABLAK_MIN_ORA:
        return None
    return {"tol": best[0], "ig": best[-1] + 1, "miert": okok}


def _uv(x: Optional[float], kerulendo: Sequence[int]) -> Optional[dict]:
    if x is None:
        return None
    return {"max": round(x, 1), "kategoria": uv_kategoria(x), "kerulendo": _tartomany(kerulendo)}


def _levego(aqi: Optional[float], pm: Optional[float], ozon: Optional[float]) -> Optional[dict]:
    if aqi is None and pm is None and ozon is None:
        return None
    return {"aqi": _ker(aqi), "szo": aqi_szo(aqi), "pm25": _ker(pm), "pm25_szo": _sav_szo(pm, PM25_SAVOK),
            "ozon": _ker(ozon), "ozon_szo": _sav_szo(ozon, OZON_SAVOK)}


def _pollen(ertekek: Mapping[str, Optional[float]]) -> dict:
    mert = {k: v for k, v in ertekek.items() if v is not None}
    if not mert:
        return {"allapot": "nincs_adat", "fajok": []}
    fajok = [{"nev": POLLEN[k][0], "szint": pollen_szint(k, v)} for k, v in mert.items() if pollen_szint(k, v)]
    return {"allapot": "adat", "fajok": fajok, "hianyzik": [POLLEN[k][0] for k in POLLEN if k not in mert]}


def _napi_max(orak: Mapping[str, Mapping[int, float]], mezo: str) -> Optional[float]:
    l = list((orak.get(mezo) or {}).values())
    return max(l) if l else None


def elorejelzett_nap(nap: str, napi: Mapping[str, dict], oras: Mapping, levego: Mapping) -> Optional[dict]:
    """Egy előrejelzett nap; None, ha nincs hozzá hőmérséklet (akkor a „szokásos” jöhet)."""
    d, o, l = napi.get(nap) or {}, oras.get(nap) or {}, levego.get(nap) or {}
    lo, hi = d.get("temperature_2m_min"), d.get("temperature_2m_max")
    if lo is None or hi is None:
        return None
    fazis = {k: _atlag(o.get("apparent_temperature") or {}, r) for k, r in NAPSZAKOK.items()}
    van = [v for v in fazis.values() if v is not None]
    hideg = min(van) if van else None
    meleg = fazis["delutan"] if fazis["delutan"] is not None else (max(van) if van else None)
    uv = d.get("uv_index_max")
    eso, szel, ho = d.get("precipitation_probability_max"), d.get("wind_speed_10m_max"), (d.get("snowfall_sum") or 0) >= 0.5
    pm = list((l.get("pm2_5") or {}).values())
    return {"datum": nap, "tipus": "elorejelzes", "min": _ker(lo), "max": _ker(hi),
            "hoerzet": {k: _ker(v) for k, v in fazis.items()},
            "hideg": _ker(hideg, 1), "pakol_hideg": _ker(hideg, 1), "meleg": _ker(meleg, 1),
            "eso_esely": _ker(eso), "eso_mm": _ker(d.get("precipitation_sum"), 1), "ho": ho,
            "szel": _ker(szel), "lokes": _ker(d.get("wind_gusts_10m_max")),
            "uv": _uv(uv, [h for h, v in (o.get("uv_index") or {}).items() if int(v + 0.5) >= ruha.UV_KALAP]),
            "levego": _levego(_napi_max(l, "european_aqi"), sum(pm) / len(pm) if pm else None, _napi_max(l, "ozone")),
            "pollen": _pollen({k: _napi_max(l, k) for k in POLLEN}),
            "ablak": legjobb_ablak(o, l),
            "ruha": ruha.nap_ruha(hideg, meleg, eso=eso, szel=szel, uv=uv, havazas=ho)}


def _eltol(d: date, evvel: int) -> date:
    try:
        return d.replace(year=d.year - evvel)
    except ValueError:  # február 29.
        return d.replace(year=d.year - evvel, day=28)


def mult_ablakok(elso: date, utolso: date, ma: date) -> list[tuple[int, date, date]]:
    """Az utolsó `EVEK` olyan év ablaka (évkülönbség, tól, ig), amely már teljes egészében az archívumban van."""
    ki: list[tuple[int, date, date]] = []
    k = 1
    while len(ki) < EVEK and k < 10:
        tol, ig = _eltol(elso, k) - timedelta(days=ABLAK), _eltol(utolso, k) + timedelta(days=ABLAK)
        if ig <= ma - timedelta(days=ARCHIV_KESES):
            ki.append((k, tol, ig))
        k += 1
    return ki


def szokasos_nap(nap: date, evek: Sequence[tuple[int, Mapping, Mapping, Mapping]]) -> Optional[dict]:
    """`evek`: (évkülönbség, napi, órás, levegő-órás) a múltbeli ablakokra. Mediánok és sávok a ±`ABLAK` napokból."""
    lo, hi, eso, ho, szel, uvk, aqik, pmk, ozk = [], [], [], [], [], [], [], [], []
    fazis: dict[str, list] = {k: [] for k in NAPSZAKOK}
    hidegek, uv_orak, pollenek = [], {}, {k: [] for k in POLLEN}
    for k, napi, oras, levego in evek:
        kozep = _eltol(nap, k)
        for i in range(-ABLAK, ABLAK + 1):
            d = (kozep + timedelta(days=i)).isoformat()
            x, o, l = napi.get(d) or {}, oras.get(d) or {}, levego.get(d) or {}
            if x.get("temperature_2m_min") is not None and x.get("temperature_2m_max") is not None:
                lo.append(x["temperature_2m_min"])
                hi.append(x["temperature_2m_max"])
                szel.append(x.get("wind_speed_10m_max"))
                if x.get("precipitation_sum") is not None:
                    eso.append(x["precipitation_sum"] >= ESOS_NAP_MM)
                if x.get("snowfall_sum") is not None:
                    ho.append(x["snowfall_sum"] >= 0.5)
                f = {n: _atlag(o.get("apparent_temperature") or {}, r) for n, r in NAPSZAKOK.items()}
                for n, v in f.items():
                    fazis[n].append(v)
                van = [v for v in f.values() if v is not None]
                if van:
                    hidegek.append(min(van))
            uvk.append(_napi_max(l, "uv_index"))
            for h, v in (l.get("uv_index") or {}).items():
                uv_orak.setdefault(h, []).append(v)
            aqik.append(_napi_max(l, "european_aqi"))
            pm = list((l.get("pm2_5") or {}).values())
            pmk.append(sum(pm) / len(pm) if pm else None)
            ozk.append(_napi_max(l, "ozone"))
            for faj in POLLEN:
                pollenek[faj].append(_napi_max(l, faj))
    if len(lo) < MIN_MINTA:
        return None
    med = {n: _med(v) for n, v in fazis.items()}
    van = [v for v in med.values() if v is not None]
    hideg = min(van) if van else None
    meleg = med["delutan"] if med["delutan"] is not None else (max(van) if van else None)
    esely = round(100 * sum(eso) / len(eso)) if eso else None
    uv, sz = _med(uvk), _med(szel)
    havas = bool(ho) and sum(ho) / len(ho) >= 0.25
    return {"datum": nap.isoformat(), "tipus": "szokasos", "mintanap": len(lo),
            "min": _ker(_med(lo)), "max": _ker(_med(hi)),
            "min_sav": [_ker(_kvantilis(lo, .1)), _ker(_kvantilis(lo, .9))],
            "max_sav": [_ker(_kvantilis(hi, .1)), _ker(_kvantilis(hi, .9))],
            "hoerzet": {k: _ker(v) for k, v in med.items()},
            "hideg": _ker(hideg, 1), "pakol_hideg": _ker(_kvantilis(hidegek, .2), 1), "meleg": _ker(meleg, 1),
            "eso_esely": esely, "eso_mm": None, "ho": havas, "szel": _ker(sz), "lokes": None,
            "uv": _uv(uv, [h for h, v in uv_orak.items() if int(median(v) + 0.5) >= ruha.UV_KALAP]),
            "levego": _levego(_med(aqik), _med(pmk), _med(ozk)),
            "pollen": _pollen({k: _med(v) for k, v in pollenek.items()}),
            "ablak": None,
            "ruha": ruha.nap_ruha(hideg, meleg, eso=esely, szel=sz, uv=uv, havazas=havas)}


def osszeallit(idojaras: ej.Idojaras, lat: float, lon: float, elso: date, utolso: date, ma: date) -> dict:
    """Az út napjai. Csak azt kéri le, ami kell: elmúlt útra semmit, múlt éveket csak ha van előrejelzés nélküli nap."""
    napok = [elso + timedelta(days=i) for i in range(max(0, min(90, (utolso - elso).days + 1)))]
    hatar = ma + timedelta(days=ej.ELOREJELZES_NAP - 1)
    uzenetek: list[str] = []
    lekerve: dict[str, str] = {}

    def jegyez(nev: str, kulcs: str, l) -> None:
        if l.adat is None:
            uzenetek.append(f"{nev} most nem elérhető: {l.hiba}.")
            return
        lekerve[kulcs] = min(l.lekerve, lekerve.get(kulcs, l.lekerve))
        if l.regi:
            uzenetek.append(f"{nev} frissítése nem sikerült, régebbi adat látszik.")

    fc = lv = None
    if any(ma <= d <= hatar for d in napok):
        fc = idojaras.elorejelzes(lat, lon)
        jegyez("Az előrejelzés", "elorejelzes", fc)
    if any(ma <= d <= ma + timedelta(days=ej.LEVEGO_NAP - 1) for d in napok):
        lv = idojaras.levego(lat, lon)
        jegyez("A levegő- és pollenadat", "levego", lv)
    napi, oras, levego = _napi(fc and fc.adat), _oras(fc and fc.adat), _oras(lv and lv.adat)

    kesz: dict[date, dict] = {}
    for d in napok:
        if d < ma:
            kesz[d] = {"datum": d.isoformat(), "tipus": "elmult"}
        elif d <= hatar:
            x = elorejelzett_nap(d.isoformat(), napi, oras, levego)
            if x:
                kesz[d] = x
    hianyzo = [d for d in napok if d not in kesz]
    if hianyzo:
        evek, hibak = [], []
        for k, tol, ig in mult_ablakok(elso, utolso, ma):
            mi, ml = idojaras.mult_ido(lat, lon, tol, ig), idojaras.mult_levego(lat, lon, tol, ig)
            for nev, kulcs, l in (("A múlt évek időadata", "szokasos", mi), ("A múlt évek levegőadata", "szokasos", ml)):
                if l.adat is None:
                    hibak.append(f"{nev} most nem elérhető: {l.hiba}.")
                else:
                    jegyez(nev, kulcs, l)
            evek.append((k, _napi(mi.adat), _oras(mi.adat), _oras(ml.adat)))
        uzenetek += hibak
        for d in hianyzo:
            kesz[d] = szokasos_nap(d, evek) or {"datum": d.isoformat(), "tipus": "nincs"}
    lista = [kesz[d] for d in napok]
    return {"napok": lista, "osszegzes": ruha.ut_ruha(lista), "uzenetek": list(dict.fromkeys(uzenetek)), "lekerve": lekerve}
