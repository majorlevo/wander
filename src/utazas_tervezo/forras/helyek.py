"""Látnivalók: OSM (Overpass) és Wikivoyage (see/do sablonok) kinyerése, összefésülése, átalakítása a napi tervezőnek.

Hálózat nincs itt: a bemenet a már lekért Overpass-válasz (`elements`) és a Wikivoyage `wikitext`.

Összefésülés: egy Wikivoyage-hely és egy OSM-hely akkor ugyanaz, ha a nevük egyezik (ékezet-, kis-nagybetű-független,
az OSM `name`, `name:en`, `name:pl`, `name:de`, `int_name`, `alt_name` és a Wikivoyage `name`, `alt` közt; azonos
Wikidata-azonosító is névegyezésnek számít) ÉS legfeljebb 150 m-re vannak (koordináta nélküli Wikivoyage-hely nem fésülődik).
A legközelebbi párok párosodnak előbb; egy OSM-helyhez legfeljebb egy Wikivoyage-hely tartozik.
Ellentmondó nyitvatartásnál (a két kiértékelt szöveg egy évnyi napon eltér) a frissebb nyer, jelöléssel: mindkét
dátum ismert -> a későbbi (egyenlőnél az OSM); az OSM-nek nincs dátuma (`check_date`) és a Wikivoyage `lastedit`-je legfeljebb
egy éves -> a Wikivoyage; egyébként az OSM. Ha csak az egyik értelmezhető, az érvényes (nincs ellentmondás).

Fontosság (1-5): `ismertseg_szerint` a Wikidatából: hány nyelvű Wikipédiában van cikk a helyről, a városon belüli arányban
(a viszonyítás az 5. legismertebb hely, legalább 5 nyelv), +1, ha a Wikivoyage is ajánlja; stadion legfeljebb 2 (külön érdeklődés).
Wikidata nélkül a tartalék képlet (`fontossag`): 1 alap; +2 Wikivoyage; +1 Wikidata-azonosító vagy Wikipedia-címke; +1 múzeum, vár,
állatkert. (Mérve 2026-12-23, Gdańsk: a tartalék képlet a városkaput a II. világháborús Múzeum elé tette.)

Megjelenített név: magyar, ha a Wikidatában van, különben angol, különben helyi; a helyi név a `nev_helyi`-ben marad (útbaigazításhoz).

Alap időtartam típusonként (perc): múzeum 60-120 a fontosság szerint, galéria 60, templom 30, kilátó 20, emlékmű/szobor/kút 15,
kapu/torony/bástya 15, vár/erőd/rom 40, állatkert 150, egyéb látnivaló 45, Wikivoyage `do` program 90.

Nyitvatartás kora: Wikivoyage `lastedit`, OSM `check_date`; 3 évnél régebbi (az utazás napjához képest nem, a `ma`-hoz
képest) -> `regi_adat`. Az ismeretlen nyitvatartás eredeti szövege megmarad (`nyitva_eredeti`).
"""

from __future__ import annotations

import difflib
import math
import re
import unicodedata
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from typing import Any, Mapping, Optional, Sequence

from utazas_tervezo import napiterv
from utazas_tervezo import nyitvatartas as ny

OSSZEFESULES_TAVOLSAG_M = 150
REGI_ADAT_EV = 3
MUZEUM_PERC = {5: 120, 4: 90, 3: 75}  # ennél kisebb fontosság: 60
IDOTARTAM = {"muzeum": 90, "kapu": 15, "stadion": 60, "galeria": 60, "templom": 30, "kilato": 20, "emlekmu": 15, "erod": 40,
             "allatkert": 150, "latnivalo": 45, "program": 90}
KULTERI_TIPUS = frozenset({"kilato", "emlekmu", "erod", "kapu"})
NAGY_TIPUS = frozenset({"muzeum", "erod", "allatkert"})
_ERODOK = frozenset({"castle", "fort", "ruins"})
_KAPUK = frozenset({"city_gate", "bastion", "fortification", "tower", "city_wall"})
_ALTALANOS_SZAVAK = frozenset({
    "muzeum", "museum", "museo", "muzeu", "kosciol", "church", "bazylika", "basilica", "kosciola", "dom", "house", "haus",
    "brama", "gate", "tor", "wieza", "tower", "turm", "of", "the", "w", "we", "im", "von", "der", "de", "pw", "sw", "swietego",
    "swietej", "sw", "saint", "st", "old", "new", "city", "town", "hall", "centrum", "centre", "center", "park", "pomnik",
    "monument", "fort", "latarnia", "lighthouse", "gdansk", "gdanska", "gdanskiego", "gdansku"})
_NEM_NYELVI_WIKI = frozenset({"commonswiki", "specieswiki", "metawiki", "wikidatawiki", "mediawikiwiki", "sourceswiki"})
_EMLEKMUVEK = frozenset({"monument", "memorial", "fountain", "artwork", "statue"})


@dataclass(frozen=True)
class Latnivalo:
    nev: str
    lat: Optional[float]
    lon: Optional[float]
    tipus: str
    nevek: tuple = ()  # az összes ismert név (összefésüléshez)
    nev_en: str = ""
    forrasok: tuple = ()  # ("osm",), ("wikivoyage",) vagy mindkettő
    wikidata: str = ""
    wikipedia: bool = False
    ar: Optional[str] = None
    weboldal: str = ""
    telefon: str = ""
    leiras: str = ""
    nyitva_forras: Optional[str] = None  # "osm" | "wikivoyage" | None
    nyitva_eredeti: Optional[str] = None  # a nyitvatartás nyers szövege (az ismeretlené is megmarad)
    nyitva_osm: Optional[str] = None  # a kiértékelhető OSM-formájú szöveg, ha van
    nyitva_kora: Optional[date] = None
    regi_adat: bool = False
    nyitva_ellentmondas: bool = False
    fontossag: int = 1
    jelzesek: tuple = ()
    nev_helyi: str = ""  # a helyi név, ha a megjelenített név ettől eltér
    nyelvek: Optional[int] = None  # hány nyelvű Wikipédiában van cikk róla (None: nem ismert)

    @property
    def kulteri(self) -> bool:
        return self.tipus in KULTERI_TIPUS

    @property
    def ido_perc(self) -> int:
        if self.tipus == "muzeum" and self.nyelvek is not None:
            return MUZEUM_PERC.get(self.fontossag, 60)
        return IDOTARTAM.get(self.tipus, 45)


# ---------------------------------------------------------------------------
# nevek, távolság
# ---------------------------------------------------------------------------
def _norm(szoveg: str) -> str:
    s = szoveg.replace("ł", "l").replace("Ł", "L").replace("ø", "o").replace("ß", "ss")
    s = "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^a-z0-9]+", " ", s.lower()).split())


def nev_egyezik(nevek_a: Sequence[str], nevek_b: Sequence[str]) -> bool:
    """Név-hasonlóság: azonos normalizált név, szó-tartalmazás (legalább 2 szó, vagy egy 6+ betűs szó) vagy 0,88 feletti hasonlóság."""
    a = {n for n in (_norm(x) for x in nevek_a) if n}
    b = {n for n in (_norm(x) for x in nevek_b) if n}
    for x in a:
        for y in b:
            if x == y:
                return True
            tx, ty = set(x.split()) - _ALTALANOS_SZAVAK, set(y.split()) - _ALTALANOS_SZAVAK
            kicsi, nagy = (tx, ty) if len(tx) <= len(ty) else (ty, tx)
            if kicsi and kicsi <= nagy and (len(kicsi) >= 2 or max(len(t) for t in kicsi) >= 7):
                return True
            if difflib.SequenceMatcher(None, x, y).ratio() >= 0.88:
                return True
    return False


def tavolsag_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def _datum(szoveg: Any) -> Optional[date]:
    try:
        return date.fromisoformat(str(szoveg).strip()[:10])
    except ValueError:
        return None


# ---------------------------------------------------------------------------
# OSM
# ---------------------------------------------------------------------------
def _osm_tipus(t: Mapping[str, str]) -> str:
    tur, tort, kom, szab = t.get("tourism"), t.get("historic"), t.get("amenity"), t.get("leisure")
    if tur == "museum":
        return "muzeum"
    if tur == "gallery":
        return "galeria"
    if tur == "zoo":
        return "allatkert"
    if tur == "viewpoint":
        return "kilato"
    if kom == "place_of_worship":
        return "templom"
    if szab == "stadium" or t.get("building") == "stadium":
        return "stadion"
    if tort in _KAPUK:
        return "kapu"
    if tort in _ERODOK:
        return "erod"
    if tort in _EMLEKMUVEK or tur == "artwork" or kom == "fountain":
        return "emlekmu"
    return "latnivalo"


def osm_kinyer(adat: Mapping[str, Any], ma: date) -> list:
    """Overpass-válasz (`elements`, `out center`) -> [Latnivalo]; név nélküli elem kimarad."""
    out = []
    for e in adat.get("elements") or []:
        t = e.get("tags") or {}
        nev = (t.get("name") or t.get("name:en") or "").strip()
        pont = e if "lat" in e else (e.get("center") or {})
        if not nev or "lat" not in pont or "lon" not in pont:
            continue
        nevek = tuple(dict.fromkeys(n.strip() for k in ("name", "name:pl", "name:en", "name:de", "int_name", "alt_name")
                                    for n in str(t.get(k, "")).split(";") if n.strip()))
        szoveg = t.get("opening_hours")
        kor = _datum(t.get("check_date")) if t.get("check_date") else None
        tipus = _osm_tipus(t)
        out.append(_kesz(Latnivalo(
            nev=nev, lat=float(pont["lat"]), lon=float(pont["lon"]), tipus=tipus, nevek=nevek,
            nev_en=t.get("name:en", ""), forrasok=("osm",), wikidata=t.get("wikidata", ""), wikipedia=bool(t.get("wikipedia")),
            ar=t.get("charge") or ("ingyenes" if t.get("fee") == "no" else None), weboldal=t.get("website") or t.get("contact:website") or "",
            telefon=t.get("phone") or t.get("contact:phone") or "",
            leiras=(t.get("description") or "")[:200], nyitva_forras="osm" if szoveg else None,
            nyitva_eredeti=szoveg, nyitva_osm=szoveg if szoveg and ny.ertelmez(szoveg).ismert else None,
            nyitva_kora=kor), ma))
    return out


# ---------------------------------------------------------------------------
# Wikivoyage
# ---------------------------------------------------------------------------
def _sablon_vege(szoveg: str, kezd: int) -> int:
    """A `{{` (kezd) párjának vége utáni index; -1, ha nincs lezárva."""
    mely, i = 0, kezd
    while i < len(szoveg) - 1:
        ketto = szoveg[i:i + 2]
        if ketto == "{{":
            mely += 1
            i += 2
        elif ketto == "}}":
            mely -= 1
            i += 2
            if mely == 0:
                return i
        else:
            i += 1
    return -1


def _felso_szintu_felbontas(tartalom: str) -> list:
    reszek, akt, kapcsos, szogletes, i = [], [], 0, 0, 0
    while i < len(tartalom):
        ketto = tartalom[i:i + 2]
        if ketto == "{{":
            kapcsos += 1
        elif ketto == "}}":
            kapcsos -= 1
        elif ketto == "[[":
            szogletes += 1
        elif ketto == "]]":
            szogletes -= 1
        if ketto in ("{{", "}}", "[[", "]]"):
            akt.append(ketto)
            i += 2
            continue
        if tartalom[i] == "|" and kapcsos == 0 and szogletes == 0:
            reszek.append("".join(akt))
            akt = []
        else:
            akt.append(tartalom[i])
        i += 1
    reszek.append("".join(akt))
    return reszek


def _tisztit(szoveg: str, max_hossz: int = 0) -> str:
    s = re.sub(r"<ref[^>]*?/>|<ref[^>]*>.*?</ref>", "", szoveg, flags=re.S)
    s = re.sub(r"<[^>]+>", "", s)
    for _ in range(3):
        s = re.sub(r"\{\{[^{}]*\}\}", "", s)
    s = re.sub(r"\[\[(?:[^\]|]*\|)?([^\]]*)\]\]", r"\1", s)
    s = re.sub(r"\[https?://\S+\s+([^\]]+)\]", r"\1", s)
    s = re.sub(r"\[https?://\S+\]", "", s)
    s = s.replace("'''", "").replace("''", "")
    s = " ".join(s.split())
    if max_hossz and len(s) > max_hossz:
        s = s[:max_hossz].rsplit(" ", 1)[0].rstrip(",;:") + "…"
    return s


def _szam(szoveg: str) -> Optional[float]:
    try:
        return float(szoveg.strip())
    except ValueError:
        return None


def wikivoyage_kinyer(wikitext: str, ma: date) -> list:
    """A `see` és `do` sablonokból [Latnivalo]. Az angol szabad szöveges `hours` csak akkor értelmezett, ha egyértelmű."""
    out = []
    i = 0
    while True:
        i = wikitext.find("{{", i)
        if i < 0:
            break
        veg = _sablon_vege(wikitext, i)
        if veg < 0:
            break
        reszek = _felso_szintu_felbontas(wikitext[i + 2:veg - 2])
        i = veg
        sablon = reszek[0].strip().lower()
        if sablon not in ("see", "do"):
            continue
        p: dict = {}
        for resz in reszek[1:]:
            if "=" in resz:
                k, v = resz.split("=", 1)
                p[k.strip().lower()] = v.strip()
        nev = _tisztit(p.get("name", ""))
        if not nev:
            continue
        alt = _tisztit(p.get("alt", ""))
        lat, lon = _szam(p.get("lat", "")), _szam(p.get("long", ""))
        if lat is None or lon is None:
            lat = lon = None
        ora = _tisztit(p.get("hours", ""))
        osm_forma = ny.angol_szovegbol_osm(ora) if ora else None
        if osm_forma and not ny.ertelmez(osm_forma).ismert:
            osm_forma = None
        tipus = "program" if sablon == "do" else "latnivalo"
        out.append(_kesz(Latnivalo(
            nev=nev, lat=lat, lon=lon, tipus=tipus, nevek=tuple(n for n in (nev, alt) if n), forrasok=("wikivoyage",),
            wikidata=p.get("wikidata", "").strip(), ar=_tisztit(p.get("price", "")) or None,
            weboldal=p.get("url", "").strip(), telefon=_tisztit(p.get("phone", "")),
            leiras=_tisztit(p.get("content", ""), 220), nyitva_forras="wikivoyage" if ora else None,
            nyitva_eredeti=ora or None, nyitva_osm=osm_forma, nyitva_kora=_datum(p.get("lastedit", "")) if p.get("lastedit", "").strip() else None), ma))
    return out


# ---------------------------------------------------------------------------
# összefésülés, fontosság
# ---------------------------------------------------------------------------
def _regi(kor: Optional[date], ma: date) -> bool:
    if kor is None:
        return False
    try:
        hatar = ma.replace(year=ma.year - REGI_ADAT_EV)
    except ValueError:  # február 29.
        hatar = ma.replace(year=ma.year - REGI_ADAT_EV, day=28)
    return kor < hatar


def fontossag(l: Latnivalo) -> int:
    pont = 1
    if "wikivoyage" in l.forrasok:
        pont += 2
    if l.wikidata or l.wikipedia:
        pont += 1
    if l.tipus in NAGY_TIPUS:
        pont += 1
    return min(5, pont)


def wikidata_kinyer(adat: Mapping[str, Any]) -> dict:
    """`wbgetentities` (`sitelinks|labels`, hu és en) -> {azonosító: (nyelvek száma, magyar név, angol név)}."""
    ki = {}
    for q, e in (adat.get("entities") or {}).items():
        if not isinstance(e, Mapping) or "missing" in e:
            continue
        oldalak = [s for s in (e.get("sitelinks") or {}) if s.endswith("wiki") and s not in _NEM_NYELVI_WIKI]
        cimke = e.get("labels") or {}
        ki[q] = (len(oldalak), (cimke.get("hu") or {}).get("value") or "", (cimke.get("en") or {}).get("value") or "")
    return ki


def _varos_nelkul(nev: str, varos: str) -> str:
    """'High Gate in Gdańsk' -> 'High Gate' (a város az út oldalán úgyis látszik)."""
    for veg in (f" in {varos}", f", {varos}", f" ({varos})"):
        if varos and nev.endswith(veg) and len(nev) > len(veg) + 2:
            return nev[: -len(veg)]
    return nev


def _egyszer(latnivalok: Sequence[Latnivalo]) -> list:
    """Azonos Wikidata-azonosító (pl. egy múzeum épülete és bejárata): egy marad, az, amelyikről többet tudunk."""
    legjobb: dict = {}
    for l in latnivalok:
        kulcs = l.wikidata.split(";")[0] or f"{l.nev}|{l.lat}|{l.lon}"
        ertek = (l.lat is not None, l.nyitva_osm is not None, "wikivoyage" in l.forrasok, l.tipus != "latnivalo", len(l.nevek))
        if kulcs not in legjobb or ertek > legjobb[kulcs][0]:
            legjobb[kulcs] = (ertek, l)
    return [l for _, l in legjobb.values()]


def nevekkel(latnivalok: Sequence[Latnivalo], wikidata: Mapping[str, tuple]) -> list:
    """A Wikidata magyar és angol neve is az összefésülés nevei közé kerül: enélkül a 'Fontanna Neptuna' (OSM) és a
    'Neptune Fountain' (Wikivoyage) két külön hely lenne."""
    ki = []
    for l in latnivalok:
        _, hu, en = wikidata.get(l.wikidata.split(";")[0]) or (0, "", "")
        ki.append(replace(l, nevek=tuple(dict.fromkeys((l.nevek or (l.nev,)) + tuple(n for n in (hu, en) if n)))))
    return ki


def ismertseg_szerint(latnivalok: Sequence[Latnivalo], wikidata: Mapping[str, tuple], varos: str = "") -> list:
    """A fontosság és a megjelenített név a Wikidata alapján. Üres `wikidata` (nem elérhető): változatlan lista."""
    if not wikidata:
        return list(latnivalok)
    latnivalok = _egyszer(latnivalok)
    szam = {id(l): (wikidata.get(l.wikidata.split(";")[0]) or (0, "", "")) for l in latnivalok}
    rend = sorted((v[0] for v in szam.values()), reverse=True)
    alap = max(5, rend[min(4, len(rend) - 1)] if rend else 0)
    ki = []
    for l in latnivalok:
        n, hu, en = szam[id(l)]
        arany = n / alap
        pont = 5 if arany >= 1 else 4 if arany >= 0.6 else 3 if arany >= 0.3 else 2 if arany >= 0.1 else 1
        pont = min(5, pont + (1 if "wikivoyage" in l.forrasok else 0))
        if l.tipus == "stadion":
            pont = min(2, pont)
        nev = hu or _varos_nelkul(l.nev_en or en, varos) or l.nev
        ki.append(replace(l, fontossag=pont, nyelvek=n, nev=nev, nev_helyi=l.nev if nev != l.nev else ""))
    return ki


def _kesz(l: Latnivalo, ma: date) -> Latnivalo:
    """Származtatott mezők (régi adat, fontosság, jelzések) a végleges adatokból."""
    jel = []
    regi = _regi(l.nyitva_kora, ma) if l.nyitva_eredeti else False
    if regi:
        jel.append(f"régi adat: a nyitvatartás utolsó szerkesztése {l.nyitva_kora.isoformat()}")
    if l.nyitva_eredeti and l.nyitva_osm is None:
        jel.append(f"nyitvatartás ismeretlen (nem egyértelmű szöveg: {l.nyitva_eredeti})")
    if l.nyitva_osm and ny.ertelmez(l.nyitva_osm).unnep:
        jel.append("ünnepnapi (PH) szabály nincs kiértékelve")
    if l.nyitva_ellentmondas:
        jel.append("a források nyitvatartása eltér; a frissebb szerepel")
    return replace(l, regi_adat=regi, fontossag=fontossag(l), jelzesek=tuple(jel))


def _eltero_nyitva(a: str, b: str, ma: date) -> bool:
    ea, eb = ny.ertelmez(a), ny.ertelmez(b)
    for n in range(366):
        nap = ma + timedelta(days=n)
        x, y = ny.nap_nyitva(ea, nap), ny.nap_nyitva(eb, nap)
        if (x.allapot, x.savok) != (y.allapot, y.savok):
            return True
    return False


def _wv_nyer(osm: Latnivalo, wv: Latnivalo, ma: date) -> bool:
    if osm.nyitva_kora and wv.nyitva_kora:
        return wv.nyitva_kora > osm.nyitva_kora
    if osm.nyitva_kora is None and wv.nyitva_kora is not None:
        return wv.nyitva_kora >= ma - timedelta(days=365)
    return False


def _egyesit(osm: Latnivalo, wv: Latnivalo, ma: date) -> Latnivalo:
    nyer, ellentmondas = osm, False
    if osm.nyitva_osm and wv.nyitva_osm:
        if _eltero_nyitva(osm.nyitva_osm, wv.nyitva_osm, ma):
            ellentmondas = True
            if _wv_nyer(osm, wv, ma):
                nyer = wv
    elif wv.nyitva_osm and not osm.nyitva_osm:
        nyer = wv
    elif not osm.nyitva_eredeti and wv.nyitva_eredeti:
        nyer = wv  # csak a Wikivoyage-nak van (ismeretlen) szövege: az eredeti megmarad
    return _kesz(replace(
        osm, nevek=tuple(dict.fromkeys(osm.nevek + wv.nevek)), nev_en=osm.nev_en or wv.nev,
        forrasok=("osm", "wikivoyage"), wikidata=osm.wikidata or wv.wikidata, ar=wv.ar or osm.ar, weboldal=osm.weboldal or wv.weboldal, telefon=osm.telefon or wv.telefon,
        leiras=wv.leiras or osm.leiras, nyitva_forras=nyer.nyitva_forras, nyitva_eredeti=nyer.nyitva_eredeti,
        nyitva_osm=nyer.nyitva_osm, nyitva_kora=nyer.nyitva_kora, nyitva_ellentmondas=ellentmondas), ma)


def osszefesul(osm: Sequence[Latnivalo], wv: Sequence[Latnivalo], ma: date) -> list:
    """OSM + Wikivoyage -> egy lista (név-hasonlóság és 150 m); a sorrend determinisztikus (név szerint)."""
    parok = []
    for j, w in enumerate(wv):
        if w.lat is None or w.lon is None:
            continue
        for i, o in enumerate(osm):
            d = tavolsag_m(o.lat, o.lon, w.lat, w.lon)
            if d > OSSZEFESULES_TAVOLSAG_M:
                continue
            if nev_egyezik(o.nevek or (o.nev,), w.nevek) or (o.wikidata and o.wikidata == w.wikidata):
                parok.append((d, j, i))
    parok.sort()
    hasznalt_o, hasznalt_w, egyesitve = set(), set(), {}
    for _, j, i in parok:
        if i in hasznalt_o or j in hasznalt_w:
            continue
        hasznalt_o.add(i)
        hasznalt_w.add(j)
        egyesitve[i] = _egyesit(osm[i], wv[j], ma)
    out = [egyesitve.get(i, o) for i, o in enumerate(osm)] + [w for j, w in enumerate(wv) if j not in hasznalt_w]
    return sorted(out, key=lambda l: (l.nev, l.lat or 0.0, l.lon or 0.0))


# ---------------------------------------------------------------------------
# átalakítás a napi tervezőnek
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Kizart:
    nev: str
    ok: str


@dataclass(frozen=True)
class HelyLista:
    helyek: tuple
    kizart: tuple
    jelzesek: Mapping = field(default_factory=dict)  # név -> jelzések


def latnivalo_nyitva(l: Latnivalo, nap: date) -> ny.Nyitva:
    return ny.opening_hours(l.nyitva_osm, nap)


def _nyitva_dict(l: Latnivalo, napok: Sequence[date]) -> Any:
    """A napi tervező `nyitva` mezője az utazás napjaira: {hétköznap: (nyit, zár)} (aznap több sáv: a leghosszabb;
    azonos hétköznapra eső eltérő napoknál a metszet; zárt nap kimarad) | "kulter" | None. Üres dict: minden nap zárva."""
    if not l.nyitva_osm:
        return "kulter" if l.kulteri else None
    savok: dict = {}
    for nap in napok:
        n = latnivalo_nyitva(l, nap)
        if n.ismeretlen:
            return "kulter" if l.kulteri else None
        sav = n.leghosszabb()
        savok.setdefault(nap.weekday(), []).append(sav)
    out = {}
    for het, lista in savok.items():
        if any(s is None for s in lista):
            continue
        a, b = max(s[0] for s in lista), min(s[1] for s in lista)
        if b > a:
            out[het] = (a, b)
    return out


def hely_lista(latnivalok: Sequence[Latnivalo], napok: Sequence[date]) -> HelyLista:
    """Latnivalók -> a napi tervező `Hely` listája az utazás napjaira. Az az üres nyitvatartású hely, amely az utazás
    minden napján zárva van (zárva jelölt vagy évszak miatt zárt), nem kerül a tervbe, hanem `kizart`. Az ismeretlen
    nyitvatartás `None` marad (a tervező jelöli)."""
    helyek, kizart, jelzesek = [], [], {}
    for l in sorted(latnivalok, key=lambda x: (x.nev, x.lat or 0.0, x.lon or 0.0)):
        nyitva = _nyitva_dict(l, napok)
        if nyitva == {}:
            evszak = l.nyitva_osm and any(latnivalo_nyitva(l, napok[0] + timedelta(days=k)).savok for k in range(0, 366, 7))
            kizart.append(Kizart(l.nev, "évszak miatt zárva" if evszak else "zárva"))
            continue
        helyek.append(napiterv.Hely(l.nev, l.ido_perc, l.fontossag, nyitva, l.lat, l.lon, 0.0 if l.tipus == "stadion" else min(20.0, 0.6 * (l.nyelvek or 0))))
        if l.jelzesek:
            jelzesek[l.nev] = l.jelzesek
    return HelyLista(tuple(helyek), tuple(kizart), jelzesek)
