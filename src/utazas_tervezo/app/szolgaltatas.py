"""A Wander app szolgáltatás-rétege: a kész modulok összekötése és az út állapota a tárolóban.

  - semmi nem indít külső lekérést magától: az ötletek, a heti három út és a városok a tárolt ajánlatokból jönnek; külső
    lekérés csak a névvel jelölt műveleteknél van (`szallas`, `jarat`: SerpApi, csak gombra; `napok`, `etel`, `herceg`, `ma`:
    gyorsítótáras források), és mind a `home_common.fetch` kapuján át;
  - hiányzó adat `None` vagy kimarad, soha nem becslés; az ár mellett mindig ott a lekérés ideje;
  - személyes adat (név, életkor, étkezés) külső kérésbe nem kerül: a kérésekbe csak hely, dátum és létszám megy;
  - az út állapota a tárolóban: `ut`, `elem` (utazás, szállás, fix program), `megkotes` (kulcs-érték: `jarat`, `tempo`,
    `kesz:napok`, `antik:*`, `pipa:*`, `megvan:*`); nincs DELETE, a régi érték archiválódik;
  - az SQLite-kapcsolatok szálanként készülnek (lustán), így a szolgáltatás bármely szálból használható.
"""

from __future__ import annotations

import json
import os
import re
import threading
from datetime import date, datetime, timedelta
from importlib import resources
from pathlib import Path
from typing import Any, Callable, Mapping, Optional, Sequence
from zoneinfo import ZoneInfo

from home_common.cache import Cache, CachedFetcher
from home_common.fetch import DailyCounter, FetchError, Fetcher, QuotaExceeded, Source, format_ts, utc_now

from .. import CELIAC_DISCLAIMER, TRANSLATION_NOTICE_HU, __version__, kisherceg, linkek, napiterv, packing, pontozas
from ..cards import get_card
from ..forras import helyek as hy, kozlekedes as koz, lekerok as lk, serpapi as sp
from ..models import TripSpec
from ..tarolo import Tarolo

ADATK_ENV = "UTAZAS_ADATKONYVTAR"
HOMERSEKLET_ENV = "UTAZAS_HOMERSEKLET"
KISHERCEG_ENV = kisherceg.KATALOGUS_ENV
MELEG_ETEL = frozenset({"restaurant", "fast_food", "pub", "food_court"})
BUDAPEST = "Europe/Budapest"
RESZEK = ("ut", "szallas", "napok")
TEMPOK = ("laza", "kozepes", "feszes")
MAX_UT_NAP = 21
ATSZAMOLT_TRANSIT_KORLAT = 10  # egy terv legfeljebb ennyi Transitous-kérést indíthat (a két reptéri út felett); a többi becslés
UJRATERVEZES = 3
KISZALLAS = 30  # perc a leszállástól a repülőtér kijáratáig
CSOMAG_LE = 15  # perc a szálláson, mielőtt az első program indul
JELOLT_NAPONTA = {"laza": 6, "kozepes": 9, "feszes": 13}  # ennyi legismertebb hely kerül szóba; a többi csak ötlet
OTLET_MAX = 12
_DT = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d$")
_D = re.compile(r"^\d{4}-\d\d-\d\d$")
_IATA = re.compile(r"^[A-Z]{3}$")
_AZON = re.compile(r"^[A-Za-z0-9_.:-]{1,48}$")
ETEL_TIPUSOK = frozenset({"restaurant", "cafe", "fast_food", "pub", "food_court", "bistro", "ice_cream"})
KARTYA_NYELV = {"pl": "PL", "de": "DE", "at": "DE", "ch": "DE", "it": "IT", "fr": "FR", "be": "FR", "es": "ES", "hr": "HR",
                "cz": "CZ", "gb": "EN", "ie": "EN"}
BOLT_SZAVAK = {"pl": ("antykwariat", "księgarnia"), "de": ("antiquariat", "buchhandlung"), "at": ("antiquariat", "buchhandlung"),
               "ch": ("antiquariat", "buchhandlung"), "fr": ("bouquiniste", "librairie"), "be": ("bouquiniste", "librairie"),
               "it": ("libreria antiquaria", "libreria")}
ALAP_BOLT_SZAVAK = ("antiquarian bookshop", "bookstore")
ARANY_NELKUL = 10 ** 9


class Hiba(Exception):
    """Hiba a hívó felé: `status` HTTP-állapot, `uzenet` érthető magyar mondat (személyes adat nélkül)."""
    status = 400

    def __init__(self, uzenet: str, status: Optional[int] = None) -> None:
        super().__init__(uzenet)
        self.uzenet = uzenet
        if status is not None:
            self.status = status


class NincsMeg(Hiba):
    status = 404


def _hhmm(perc: int) -> str:
    return f"{perc // 60:02d}:{perc % 60:02d}"


def _perc(ido: str) -> int:
    return int(ido[11:13]) * 60 + int(ido[14:16])


def _hh_perc(szoveg: Any) -> Optional[int]:
    if isinstance(szoveg, str) and re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", szoveg):
        return int(szoveg[:2]) * 60 + int(szoveg[3:5])
    return None


def _datum(szoveg: Any) -> Optional[date]:
    if isinstance(szoveg, str) and _D.match(szoveg):
        try:
            return date.fromisoformat(szoveg)
        except ValueError:
            return None
    return None


def _datumido(szoveg: Any) -> Optional[datetime]:
    if isinstance(szoveg, str) and _DT.match(szoveg):
        try:
            return datetime.fromisoformat(szoveg)
        except ValueError:
            return None
    return None


def _https(url: Any) -> Optional[str]:
    return url if isinstance(url, str) and url.startswith("https://") and len(url) <= 500 and url.isascii() \
        and not any(c.isspace() for c in url) else None


def _szoveg(x: Any, max_hossz: int, mezo: str, kotelezo: bool = False) -> Optional[str]:
    if x is None or x == "":
        if kotelezo:
            raise Hiba(f"A(z) {mezo} megadása kötelező.")
        return None
    if not isinstance(x, str):
        raise Hiba(f"A(z) {mezo} szöveg legyen.")
    x = " ".join(x.split())
    if not x and kotelezo:
        raise Hiba(f"A(z) {mezo} megadása kötelező.")
    if len(x) > max_hossz:
        raise Hiba(f"A(z) {mezo} legfeljebb {max_hossz} karakter lehet.")
    return x or None


def _egesz(x: Any, mezo: str, lo: int, hi: int) -> int:
    if isinstance(x, str) and re.fullmatch(r"\s*\d[\d\s.]*(Ft)?\s*", x, re.IGNORECASE):
        x = int(re.sub(r"[\s.]|Ft", "", x, flags=re.IGNORECASE))
    if isinstance(x, bool) or not isinstance(x, int) or not lo <= x <= hi:
        raise Hiba(f"A(z) {mezo} számmal legyen megadva ({lo}–{hi}).")
    return x


class Szolgaltatas:
    def __init__(self, adatk: "str | Path", *, env: Optional[Mapping[str, str]] = None,
                 ora: Callable[[], datetime] = utc_now, transport: Any = None, fetcher_kw: Optional[Mapping] = None,
                 katalogus: Optional[Sequence[Mapping]] = None, homerseklet: Optional[Callable[[str, int], Optional[float]]] = None) -> None:
        self.env = dict(os.environ if env is None else env)
        self.adatk = Path(adatk).expanduser()
        self.adatk.mkdir(parents=True, exist_ok=True)
        self.ora = ora
        self._katalogus = None if katalogus is None else list(katalogus)
        self._hom = homerseklet
        self.varosok: dict[str, dict] = json.loads(
            resources.files("utazas_tervezo").joinpath("varosok.json").read_text(encoding="utf-8"))
        try:
            self.kulcs: Optional[sp.Kulcs] = sp.kulcs_betolt(self.env)
        except sp.NincsKulcs:
            self.kulcs = None
        self.radar_url = lk.radar_url_env(self.env)
        self.elerhetoseg = (self.env.get(koz.ELERHETOSEG_KORNYEZETI_VALTOZO) or "").strip() or None
        self.sp_forras = sp.forras(self.adatk / "serpapi-havi-szamlalo.json", ora=ora)
        kw = dict(fetcher_kw or {})
        if transport is not None:
            kw["transport"] = transport
        kw.setdefault("now", ora)
        forrasok = {**lk.forrasok(self.adatk, radar_url=self.radar_url, ora=ora), sp.FORRAS_ID: self.sp_forras}
        self.fetcher = Fetcher(f"utazas-tervezo/{__version__}", forrasok, **kw)
        self.kozl_fetcher: Optional[Fetcher] = None
        ugynok = koz.ugynok(self.elerhetoseg)
        if ugynok:
            kvota = DailyCounter(self.adatk / "keretek" / "transitous.json", koz.NAPI_KORLAT, clock=ora)
            self.kozl_fetcher = Fetcher(ugynok, {koz.FORRAS_ID: Source(koz.FORRAS_ID, koz.ALAP_URL, quota=kvota)}, **kw)
        self._t = threading.local()

    # -- erőforrások (szálanként, lustán) ----------------------------------------------
    def _r(self) -> Any:
        r = getattr(self._t, "r", None)
        if r is None:
            class R:
                pass
            r = R()
            r.tarolo = Tarolo(self.adatk / "utazas.sqlite", ora=lambda: format_ts(self.ora()))
            r.cache = Cache(self.adatk / "gyorsitotar.sqlite", ttl_s=24 * 3600, clock=self.ora)
            cf = CachedFetcher(self.fetcher, r.cache, stale_if_error=True)
            r.lek = lk.Lekerok(cf, radar_url=self.radar_url)
            r.kliens = sp.Kliens(self.fetcher, r.cache, self.kulcs) if self.kulcs else None
            r.kozl = koz.Kozlekedes(CachedFetcher(self.kozl_fetcher, r.cache, stale_if_error=True) if self.kozl_fetcher else None,
                                    elerhetoseg_szoveg=self.elerhetoseg)
            self._t.r = r
        return r

    @property
    def tarolo(self) -> Tarolo:
        return self._r().tarolo

    def close(self) -> None:
        r = getattr(self._t, "r", None)
        if r is not None:
            r.tarolo.close()
            r.cache.close()
            self._t.r = None

    # -- közös segédek ------------------------------------------------------------------
    def ma(self) -> date:
        return self.ora().astimezone(ZoneInfo(BUDAPEST)).date()

    def katalogus(self) -> list:
        if self._katalogus is not None:
            return self._katalogus
        return kisherceg.katalogus_betolt(self.env.get(KISHERCEG_ENV) or "") if self.env.get(KISHERCEG_ENV) else []

    def fok(self, cel: str, honap: int) -> Optional[float]:
        if self._hom is None:
            from ..cli import ALAP_HOMERSEKLET, CSOMAG_GYOKER, _homerseklet_fuggveny
            ut = self.env.get(HOMERSEKLET_ENV)
            self._hom = _homerseklet_fuggveny(Path(ut) if ut else CSOMAG_GYOKER / ALAP_HOMERSEKLET)
        return self._hom(cel, honap)

    def varos(self, iata: Optional[str]) -> Optional[dict]:
        return self.varosok.get((iata or "").upper())

    def _herceg_cimkek(self, cel: str) -> list[dict]:
        return [{"magyar": v["magyar"], "birtoklas": v["birtoklas"]} for v in kisherceg.varos_valtozatok(cel, self.katalogus())]

    def keret(self) -> dict:
        return {"kulcs": self.kulcs is not None, "serpapi_maradek": self.sp_forras.quota.remaining() if self.kulcs else None}

    def allapot(self) -> dict:
        return {"verzio": __version__, "ma": self.ma().isoformat(), "kulcs": self.kulcs is not None,
                "serpapi_maradek": self.sp_forras.quota.remaining() if self.kulcs else None,
                "radar": self.radar_url is not None, "katalogus": bool(self.katalogus()),
                "kozlekedes": self.kozl_fetcher is not None}

    # -- ötletek, heti három, városok, mikor ----------------------------------------------
    def _aj_dict(self, a: Any) -> dict:
        v = self.varos(a.cel)
        ora = round(pontozas.hasznos_ora(a.oe, a.vi), 1) if a.van_ora else None
        d = {"cel": a.cel, "varos": v["nev"] if v else a.varos, "orszag": v["orszag"] if v else None, "oi": a.oi, "oe": a.oe,
             "vi": a.vi, "ve": a.ve, "ejszaka": a.ejszaka, "ar": a.ar, "penznem": a.penznem, "lekerve": a.lekerve,
             "legitarsasag": a.legitarsasag, "jaratok": list(a.jaratok), "ora": ora, "ora_ismeretlen": not a.van_ora,
             "herceg": self._herceg_cimkek(a.cel)}
        fok = self.fok(a.cel, int(a.oi[5:7]))
        if fok is not None:  # hiányzó hőmérséklet: a mező kimarad
            d["fok"] = fok
        return d

    def otletek(self, *, ho: int = 0, ej: int = 0, max_ar: Optional[int] = None, fok: float = 0, rend: str = "arany",
                limit: int = 30) -> dict:
        ma = self.ma()
        lista = []
        for a in pontozas.egyesit(self.tarolo.ajanlatok(ma=ma.isoformat())):
            d = self._aj_dict(a)
            if ho and int(a.oi[5:7]) != ho:
                continue
            if ej == 2 and a.ejszaka > 3 or ej == 4 and a.ejszaka < 4:
                continue
            if max_ar is not None and (a.ar is None or a.ar > max_ar):
                continue
            if fok and d.get("fok") is None or fok and d["fok"] < fok:
                continue
            if rend == "kh" and not d["herceg"]:
                continue
            lista.append(d)

        def arany(d: dict) -> tuple:
            if d["ora"] and d["ar"] is not None:
                return (0, d["ar"] / d["ora"], d["ar"], d["cel"], d["oi"])
            return (1, d["ar"] if d["ar"] is not None else ARANY_NELKUL, 0, d["cel"], d["oi"])
        if rend == "ar":
            lista.sort(key=lambda d: (d["ar"] if d["ar"] is not None else ARANY_NELKUL, d["cel"], d["oi"]))
        else:
            lista.sort(key=arany)
        return {"ma": ma.isoformat(), "db": len(lista), "utak": lista[:limit], "levagva": len(lista) > limit}

    def hetiharom(self) -> dict:
        ma = self.ma()
        ki = []
        for j in pontozas.heti_harom(self.tarolo.ajanlatok(ma=ma.isoformat()), ma, self.fok):
            d = self._aj_dict(j.ut.ajanlat)
            d["csoport"] = j.csoport
            d["ft_ora"] = round(j.ut.ft_ora)
            d["ora_min"] = round(j.ut.ora) if j.ut.legalabb else None  # ismeretlen menetrend: ennyi biztosan megvan
            ki.append(d)
        return {"ma": ma.isoformat(), "utak": ki}

    def varosok_lista(self) -> dict:
        return {"varosok": sorted(({"iata": k, "nev": v["nev"], "orszag": v["orszag"], "herceg": self._herceg_cimkek(k)}
                                   for k, v in self.varosok.items()), key=lambda x: x["nev"].casefold())}

    def mikor(self, cel: str) -> dict:
        if not _IATA.match(cel or ""):
            raise Hiba("Az úti cél hárombetűs repülőtér-kód legyen (például GDN).")
        ma = self.ma()
        hetek: dict[str, Any] = {}
        for a in pontozas.egyesit(self.tarolo.ajanlatok(ma=ma.isoformat(), cel=cel)):
            if a.ar is None:
                continue
            nap = date.fromisoformat(a.oi[:10])
            het = (nap - timedelta(days=nap.weekday())).isoformat()
            if het not in hetek or (a.ar, a.oi) < (hetek[het].ar, hetek[het].oi):
                hetek[het] = a
        sor = sorted(hetek.items(), key=lambda kv: (kv[1].ar, kv[1].oi))
        legolcsobb = sor[0][1].ar if sor else None
        v = self.varos(cel)
        return {"cel": cel, "varos": v["nev"] if v else None,
                "idoszakok": [{**self._aj_dict(a), "het": het, "kulonbseg": a.ar - legolcsobb} for het, a in sor], "db": len(sor)}

    # -- személyek ---------------------------------------------------------------------------
    def szemelyek(self) -> dict:
        return {"szemelyek": [{"id": u["id"], "nev": u["nev"], "eletkor": u["eletkor"],
                               "gluten": None if u["gluten"] is None else bool(u["gluten"]), "tempo": u["tempo"]}
                              for u in self.tarolo.utasok()]}

    def szemely_hozzaad(self, adat: Mapping) -> dict:
        nev = _szoveg(adat.get("nev"), 60, "név", True)
        eletkor = adat.get("eletkor")
        eletkor = None if eletkor in (None, "") else _egesz(eletkor, "életkor", 0, 120)
        gluten = adat.get("gluten")
        if gluten is not None and not isinstance(gluten, bool):
            raise Hiba("A gluténmentes jelölés igen vagy nem legyen.")
        tempo = adat.get("tempo")
        if tempo not in (None, "") and tempo not in TEMPOK:
            raise Hiba("A tempó laza, közepes vagy feszes lehet.")
        self.tarolo.utas_hozzaad(nev, eletkor, gluten=gluten, tempo=tempo or None)
        return self.szemelyek()

    def szemely_archival(self, utas_id: int) -> dict:
        if self.tarolo.utas(utas_id) is None:
            raise NincsMeg("Nincs ilyen személy.")
        self.tarolo.archivald("utas", utas_id)
        return self.szemelyek()

    # -- az út létrehozása és adatai ------------------------------------------------------------
    def _ut_vagy_404(self, ut_id: int) -> dict:
        ut = self.tarolo.ut(ut_id)
        if ut is None:
            raise NincsMeg("Nincs ilyen út.")
        return ut

    def _utasok_ellenoriz(self, idk: Any) -> list[int]:
        if idk is None:
            return []
        if not isinstance(idk, list) or len(idk) > 20 or any(isinstance(i, bool) or not isinstance(i, int) for i in idk):
            raise Hiba("Az utasok azonosítóinak listája hibás.")
        for i in idk:
            if self.tarolo.utas(i) is None:
                raise Hiba("Ismeretlen utas.")
        return sorted(set(idk))

    def ut_letrehoz(self, adat: Mapping) -> dict:
        idk = self._utasok_ellenoriz(adat.get("utasok"))
        t = self.tarolo
        ma_ido = format_ts(self.ora())
        if isinstance(adat.get("ajanlat"), Mapping):
            k = adat["ajanlat"]
            cel, oi, vi = k.get("cel"), k.get("oi"), k.get("vi")
            if not (isinstance(cel, str) and isinstance(oi, str) and isinstance(vi, str)):
                raise Hiba("Az ajánlat azonosítása hibás.")
            tal = [a for a in t.ajanlatok(cel=cel) if a.oi[:10] == oi[:10] and a.vi[:10] == vi[:10]]
            if not tal:
                raise NincsMeg("Ez az ajánlat már nincs a tárolóban.")
            a = pontozas.egyesit(tal)[0]
            v = self.varos(a.cel)
            van = next((u for u in t.utak() if u["cel"] == a.cel and u["kezdet"] == (a.oe or a.oi)[:10] and u["veg"] == a.vi[:10]), None)
            if van is not None:  # ugyanarra az útra nem készül második: a meglévő nyílik meg
                return self.ut_reszletek(van["id"])
            ut_id = t.ut_letrehoz(v["nev"] if v else a.varos, a.cel, (a.oe or a.oi)[:10], a.vi[:10])
            jarat = {"oi": a.oi, "oe": a.oe, "vi": a.vi, "ve": a.ve, "jaratok": list(a.jaratok),
                     "legitarsasag": a.legitarsasag, "penznem": a.penznem}
            cim = "Ryanair, közvetlen" if a.legitarsasag == "FR" else "Légi út"
            if a.ar is not None:
                t.elem_hozzaad(ut_id, "utazas", cim, kezdet=a.oi, veg=a.vi, ar=a.ar, ar_ideje=a.lekerve, forras=a.legitarsasag)
            else:
                t.elem_hozzaad(ut_id, "utazas", cim, kezdet=a.oi, veg=a.vi, forras=a.legitarsasag)
        else:
            cel = (adat.get("cel") or "").upper() if isinstance(adat.get("cel"), str) else ""
            v = self.varos(cel)
            if v is None:
                raise Hiba("Válassz várost a listából.")
            erk, haza = _datumido(adat.get("erkezes")), _datumido(adat.get("hazaindulas"))
            if erk is None or haza is None:
                raise Hiba("Add meg az érkezés és a hazaindulás időpontját.")
            if haza <= erk:
                raise Hiba("A hazaindulás legyen az érkezés után.")
            if (haza.date() - erk.date()).days > MAX_UT_NAP:
                raise Hiba(f"Legfeljebb {MAX_UT_NAP} napos utat tervezek.")
            ut_id = t.ut_letrehoz(v["nev"], cel, erk.date().isoformat(), haza.date().isoformat())
            jarat = {"oi": adat["erkezes"], "oe": adat["erkezes"], "vi": adat["hazaindulas"], "ve": None, "jaratok": [None, None],
                     "legitarsasag": None, "penznem": None, "kezi": True}
            e = t.elem_hozzaad(ut_id, "utazas", "Meglévő jegy", kezdet=adat["erkezes"], veg=adat["hazaindulas"], forras="kézi")
            t.rogzit(e, True)
            sz = adat.get("szallas")
            if isinstance(sz, Mapping) and sz.get("ar") not in (None, ""):
                self._szallas_rogzit(ut_id, sz, ma_ido)
        t.megkotes_allit(ut_id, "jarat", json.dumps(jarat, ensure_ascii=False))
        t.utasok_beallit(ut_id, idk)
        return self.ut_reszletek(ut_id)

    def _jarat(self, mk: Mapping[str, str]) -> dict:
        try:
            return json.loads(mk.get("jarat") or "{}")
        except ValueError:
            return {}

    def _ut_alap(self, ut_id: int) -> dict:
        """Az út nyers adatai: út-sor, állapot, járat, elemek, város, utasok."""
        ut = self._ut_vagy_404(ut_id)
        mk = self.tarolo.megkotesek(ut_id)
        elemek = self.tarolo.elemek(ut_id)
        utasok = self.tarolo.ut_utasai(ut_id)
        return {"ut": ut, "mk": mk, "jarat": self._jarat(mk), "elemek": elemek, "varos": self.varos(ut["cel"]),
                "utasok": utasok, "fo": max(1, len(utasok))}

    def _tempo(self, alap: Mapping) -> str:
        t = alap["mk"].get("tempo")
        if t in TEMPOK:
            return t
        sz = [u["tempo"] for u in (self.tarolo.utas(i) for i in alap["utasok"]) if u and u["tempo"] in TEMPOK]
        return min(sz, key=TEMPOK.index) if sz else "kozepes"

    def ut_reszletek(self, ut_id: int) -> dict:
        a = self._ut_alap(ut_id)
        ut, j, v, mk, fo = a["ut"], a["jarat"], a["varos"], a["mk"], a["fo"]
        utaz = next((e for e in a["elemek"] if e["tipus"] == "utazas"), None)
        szall = next((e for e in reversed(a["elemek"]) if e["tipus"] == "szallas"), None)
        oe, vi = j.get("oe"), j.get("vi")
        ora = round(pontozas.hasznos_ora(oe, vi), 1) if oe and vi and "T" in oe and "T" in vi else None
        be = (oe or j.get("oi") or ut["kezdet"] or "")[:10]
        ki = (vi or ut["veg"] or "")[:10]
        hely = (v or {}).get("angol") or ut["cim"]
        ut_kesz = bool(utaz and utaz["rogzitett"])
        sz_kesz = bool(szall and szall["rogzitett"])
        napok_kesz = mk.get("kesz:napok") == "1"
        r_ar = utaz["ar"] if utaz else None
        s_ar = szall["ar"] if szall else None
        reszek = {
            "ut": {"kesz": ut_kesz, "cim": utaz["cim"] if utaz else None, "ar": r_ar, "ar_ideje": utaz["ar_ideje"] if utaz else None},
            "szallas": {"kesz": sz_kesz, "nev": szall["cim"] if szall else None, "ar": s_ar, "link": szall["link"] if szall else None,
                        "ar_ideje": szall["ar_ideje"] if szall else None, "forras": szall["forras"] if szall else None},
            "napok": {"kesz": napok_kesz}}
        nev = {"ut": "Utazás", "szallas": "Szállás", "napok": "Napok"}
        kesz = {"ut": ut_kesz, "szallas": sz_kesz, "napok": napok_kesz}
        ossz = (r_ar * fo if ut_kesz and r_ar is not None else 0) + (s_ar if sz_kesz and s_ar is not None else 0)
        ismeretlen = [nev[k] for k in ("ut", "szallas") if kesz[k] and reszek[k]["ar"] is None]
        fixek = [{"id": e["id"], "nev": e["cim"], "nap": e["kezdet"][:10], "kezd": e["kezdet"][11:16], "veg": e["veg"][11:16]}
                 for e in a["elemek"] if e["tipus"] == "program" and e["rogzitett"]]
        antik = []
        for kulcs, ertek in mk.items():
            if kulcs.startswith("antik:"):
                try:
                    antik.append({"azon": kulcs[6:], **json.loads(ertek)})
                except ValueError:
                    continue
        d = {"id": ut["id"], "cim": ut["cim"], "cel": ut["cel"], "orszag": (v or {}).get("orszag"), "zona": (v or {}).get("zona", BUDAPEST),
             "kezdet": ut["kezdet"], "veg": ut["veg"], "oi": j.get("oi"), "oe": oe, "vi": vi, "ve": j.get("ve"),
             "jaratok": j.get("jaratok"), "legitarsasag": j.get("legitarsasag"), "kezi": bool(j.get("kezi")),
             "ejszaka": (date.fromisoformat(ki) - date.fromisoformat(be)).days if be and ki else None,
             "ora": ora, "ora_ismeretlen": ora is None, "fo": fo, "utasok": a["utasok"], "tempo": self._tempo(a),
             "reszek": reszek, "fixek": fixek, "antik": antik,
             "megvan": sorted(k[6:] for k in mk if k.startswith("megvan:")),
             "herceg": self._herceg_cimkek(ut["cel"]) if ut["cel"] else [],
             "osszes": {"ossz": ossz, "kivalasztott": [nev[k] for k in RESZEK if kesz[k]], "nyitott": [nev[k] for k in RESZEK if not kesz[k]],
                        "ismeretlen_ar": ismeretlen, "fo": fo},
             "keret": self.keret()}
        if v and be:
            d["linkek"] = linkek.mind(ut["cel"], hely, be, ki, fo)
        fok = self.fok(ut["cel"], int(be[5:7])) if ut["cel"] and be else None
        if fok is not None:
            d["fok"] = fok
        return d

    def utak(self) -> dict:
        ki = []
        for u in self.tarolo.utak():
            v = self.varos(u["cel"])
            zona = ZoneInfo((v or {}).get("zona", BUDAPEST))
            ma = self.ora().astimezone(zona).date().isoformat()
            ki.append({"id": u["id"], "cim": u["cim"], "cel": u["cel"], "kezdet": u["kezdet"], "veg": u["veg"], "zona": (v or {}).get("zona", BUDAPEST),
                       "ma_van": bool(u["kezdet"] and u["veg"] and u["kezdet"] <= ma <= u["veg"]), "elmult": bool(u["veg"] and u["veg"] < ma)})
        return {"utak": ki}

    def ut_archival(self, ut_id: int) -> dict:
        self._ut_vagy_404(ut_id)
        self.tarolo.archivald("ut", ut_id)
        return self.utak()

    # -- választás, fix program, utasok, csomag ---------------------------------------------------
    def _szallas_rogzit(self, ut_id: int, adat: Mapping, most: str) -> None:
        ar = _egesz(adat.get("ar"), "teljes ár", 100, 99_999_999) if adat.get("ar") not in (None, "") else None
        if ar is None:
            raise Hiba("Írd be a teljes árat számmal, például 60000.")
        nev = _szoveg(adat.get("nev"), 120, "szállás neve") or "Saját szállás"
        link = adat.get("link")
        if link not in (None, "") and _https(link) is None:
            raise Hiba("A link https:// címmel kezdődjön.")
        forras = adat.get("forras") if adat.get("forras") in ("booking", "kézi") else "kézi"
        ar_ideje = adat.get("ar_ideje") if forras == "booking" and isinstance(adat.get("ar_ideje"), str) \
            and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", adat["ar_ideje"]) else most
        t = self.tarolo
        for e in t.elemek(ut_id):
            if e["tipus"] == "szallas":
                t.archivald("elem", e["id"])
        eid = t.elem_hozzaad(ut_id, "szallas", nev, ar=ar, ar_ideje=ar_ideje, forras=forras, link=link or None)
        t.rogzit(eid, True)

    def valaszt(self, ut_id: int, adat: Mapping) -> dict:
        a = self._ut_alap(ut_id)
        t = self.tarolo
        resz, igen = adat.get("resz"), adat.get("igen", True)
        if not isinstance(igen, bool):
            raise Hiba("Az igen/nem érték hibás.")
        most = format_ts(self.ora())
        if resz == "ut":
            utaz = next((e for e in a["elemek"] if e["tipus"] == "utazas"), None)
            if utaz is None:
                raise NincsMeg("Ehhez az úthoz nincs utazás-elem.")
            j = dict(a["jarat"])
            for kulcs in ("oe", "ve"):  # a pontos idő megadása (óra nélküli ajánlatnál)
                if adat.get(kulcs) not in (None, ""):
                    ido = _datumido(adat[kulcs])
                    if ido is None:
                        raise Hiba("Az időpont ÉÉÉÉ-HH-NNTÓÓ:PP alakú legyen.")
                    j[kulcs] = adat[kulcs]
            if "vi" in adat and adat["vi"] not in (None, ""):
                if _datumido(adat["vi"]) is None or adat["vi"][:10] != (j.get("vi") or "")[:10]:
                    raise Hiba("A hazaindulás napja nem változhat; időpontja ÉÉÉÉ-HH-NNTÓÓ:PP alakú legyen.")
                j["vi"] = adat["vi"]
            if j != a["jarat"]:
                oe_, vi_ = _datumido(j.get("oe")), _datumido(j.get("vi"))
                if oe_ and vi_ and vi_ <= oe_:
                    raise Hiba("A hazaindulás legyen az érkezés után.")
                t.megkotes_allit(ut_id, "jarat", json.dumps(j, ensure_ascii=False))
            t.rogzit(utaz["id"], igen)
        elif resz == "szallas":
            if igen:
                self._szallas_rogzit(ut_id, adat, most)
            else:
                for e in a["elemek"]:
                    if e["tipus"] == "szallas":
                        t.rogzit(e["id"], False)
        elif resz == "napok":
            t.megkotes_allit(ut_id, "kesz:napok", "1" if igen else None)
        elif resz == "antik":
            azon = adat.get("azon")
            if not isinstance(azon, str) or not _AZON.match(azon):
                raise Hiba("A hely azonosítója hibás.")
            if igen:
                lat, lon = adat.get("lat"), adat.get("lon")
                v = a["varos"]
                if any(isinstance(x, bool) or not isinstance(x, (int, float)) for x in (lat, lon)) or not (-90 <= lat <= 90 and -180 <= lon <= 180):
                    raise Hiba("A hely koordinátája hibás.")
                if v and sp.tavolsag_km((v["lat"], v["lon"]), (lat, lon)) > sp.MAX_TAVOLSAG_KM:
                    raise Hiba("A hely túl messze van a várostól.")
                ertek = {"nev": _szoveg(adat.get("nev"), 120, "hely neve", True), "cim": _szoveg(adat.get("cim"), 200, "cím"),
                         "lat": float(lat), "lon": float(lon)}
                t.megkotes_allit(ut_id, f"antik:{azon}", json.dumps(ertek, ensure_ascii=False))
            else:
                t.megkotes_allit(ut_id, f"antik:{azon}", None)
        elif resz == "megvan":
            azon = adat.get("azon")
            if not isinstance(azon, str) or not _AZON.match(azon):
                raise Hiba("A kiadás azonosítója hibás.")
            t.megkotes_allit(ut_id, f"megvan:{azon}", "1" if igen else None)
        else:
            raise Hiba("Ismeretlen rész.")
        return self.ut_reszletek(ut_id)

    def fix_hozzaad(self, ut_id: int, adat: Mapping) -> dict:
        a = self._ut_alap(ut_id)
        nev = _szoveg(adat.get("nev"), 80, "program neve") or "Fix program"
        nap = _datum(adat.get("nap"))
        k, v = _hh_perc(adat.get("kezd")), _hh_perc(adat.get("veg"))
        if nap is None or k is None or v is None:
            raise Hiba("Add meg a napot, a kezdetét és a végét.")
        if v <= k:
            raise Hiba("A vége legyen a kezdete után.")
        elso, utolso = _datum(a["ut"]["kezdet"]), _datum(a["ut"]["veg"])
        if not (elso and utolso and elso <= nap <= utolso):
            raise Hiba("A nap essen az utazás napjai közé.")
        j = a["jarat"]
        if nap == elso and j.get("oe") and "T" in j["oe"] and k < _perc(j["oe"]) + pontozas.ERKEZES_UTAN:
            raise Hiba(f"Érkezés napján legkorábban {_hhmm(_perc(j['oe']) + pontozas.ERKEZES_UTAN)}-kor kezdődhet.")
        if nap == utolso and j.get("vi") and "T" in j["vi"] and v > _perc(j["vi"]) - pontozas.INDULAS_ELOTT:
            raise Hiba(f"Hazaindulás napján legkésőbb {_hhmm(_perc(j['vi']) - pontozas.INDULAS_ELOTT)}-kor érhet véget.")
        for e in a["elemek"]:
            if e["tipus"] == "program" and e["rogzitett"] and e["kezdet"][:10] == nap.isoformat() \
                    and k < _perc(e["veg"]) and _perc(e["kezdet"]) < v:
                raise Hiba("Ekkorra már van fix programod.")
        self.tarolo.elem_hozzaad(ut_id, "program", nev, kezdet=f"{nap.isoformat()}T{_hhmm(k)}", veg=f"{nap.isoformat()}T{_hhmm(v)}",
                                       rogzitett=True, forras="fix")
        return self.ut_reszletek(ut_id)

    def fix_ki(self, ut_id: int, elem_id: int) -> dict:
        a = self._ut_alap(ut_id)
        e = next((e for e in a["elemek"] if e["id"] == elem_id and e["tipus"] == "program" and e["rogzitett"]), None)
        if e is None:
            raise NincsMeg("Nincs ilyen fix program.")
        self.tarolo.archivald("elem", elem_id)
        return self.ut_reszletek(ut_id)

    def utasok_beallit(self, ut_id: int, adat: Mapping) -> dict:
        self._ut_vagy_404(ut_id)
        idk = self._utasok_ellenoriz(adat.get("utasok"))
        self.tarolo.utasok_beallit(ut_id, idk)
        return self.ut_reszletek(ut_id)

    def csomag_lista(self, ut_id: int) -> dict:
        a = self._ut_alap(ut_id)
        ut = a["ut"]
        elso, utolso = _datum(ut["kezdet"]), _datum(ut["veg"])
        if not (elso and utolso):
            raise Hiba("Az úthoz nincs dátum.")
        fok = self.fok(ut["cel"], elso.month) if ut["cel"] else None
        spec = TripSpec(ut["cim"], elso, max(1, min(90, (utolso - elso).days + 1)), "repulo", temp_c=fok)
        pipak = {k[5:] for k in a["mk"] if k.startswith("pipa:")}
        lista = packing.generate_packing_list(spec).to_dict()
        for kat in lista["categories"]:
            for it in kat["items"]:
                it["kesz"] = it["id"] in pipak
        return {"csomag": lista, "fok": fok}

    def csomag_pipa(self, ut_id: int, adat: Mapping) -> dict:
        self._ut_vagy_404(ut_id)
        azon, kesz = adat.get("id"), adat.get("kesz")
        if not isinstance(azon, str) or not isinstance(kesz, bool):
            raise Hiba("A csomag-tétel jelölése hibás.")
        ids = {it["id"] for kat in self.csomag_lista(ut_id)["csomag"]["categories"] for it in kat["items"]}
        if azon not in ids:
            raise NincsMeg("Nincs ilyen csomag-tétel.")
        self.tarolo.megkotes_allit(ut_id, f"pipa:{azon}", "1" if kesz else None)
        return self.csomag_lista(ut_id)

    # -- szállás és járat (SerpApi, csak gombra) ------------------------------------------------------
    def _serpapi_elo(self, ut_id: int) -> tuple:
        a = self._ut_alap(ut_id)
        if a["varos"] is None:
            raise Hiba("Ehhez a városhoz nincs keresési adat.")
        j, ut = a["jarat"], a["ut"]
        be = _datum((j.get("oe") or j.get("oi") or ut["kezdet"] or "")[:10])
        ki = _datum((j.get("vi") or ut["veg"] or "")[:10])
        if not (be and ki and be < ki):
            raise Hiba("Az úthoz nincs érvényes dátum.")
        return a, be, ki

    def _nem_elerheto(self, ok: str) -> dict:
        return {"elerheto": False, "uzenet": ok, "keret": {"maradek": self.sp_forras.quota.remaining() if self.kulcs else None}}

    def szallas(self, ut_id: int) -> dict:
        a, be, ki = self._serpapi_elo(ut_id)
        kliens = self._r().kliens
        if kliens is None:
            return self._nem_elerheto("A szállás-keresés kulcs nélkül nem érhető el. Használd a Booking vagy az Airbnb linket.")
        v = a["varos"]
        try:
            lista, regi = kliens.szallas(v["angol"], be, ki, (v["lat"], v["lon"]), felnott=a["fo"])
        except QuotaExceeded:
            return self._nem_elerheto("A havi keresési keret elfogyott. Használd a Booking vagy az Airbnb linket.")
        except FetchError as exc:
            raise Hiba("A szállás-keresés most nem sikerült. Próbáld újra később, vagy használd a Booking linket.", 502) from None
        javaslatok = []
        for jv in sp.harom_javaslat(lista, ejszaka=max(1, (ki - be).days)):
            s = jv.szallas
            javaslatok.append({"kategoria": jv.kategoria, "indok": jv.indok, "nev": s.nev, "link": _https(s.link), "tipus": s.tipus,
                               "ar": s.ar, "ado": s.ado, "fizetendo": s.fizetendo, "ado_ismeretlen": s.ado_ismeretlen,
                               "penznem": s.penznem, "ertekeles": s.ertekeles, "ertekeles_db": s.ertekeles_db,
                               "tavolsag_km": s.tavolsag_km, "csillag": s.csillag, "lekerve": s.lekerve})
        return {"elerheto": True, "javaslatok": javaslatok, "db": len(lista), "regi": regi, "fo": a["fo"],
                "keret": {"maradek": self.sp_forras.quota.remaining()}}

    def jarat(self, ut_id: int) -> dict:
        a, be, ki = self._serpapi_elo(ut_id)
        kliens = self._r().kliens
        if kliens is None:
            return self._nem_elerheto("A járatkeresés kulcs nélkül nem érhető el. Használd a Ryanair vagy a Google Flights linket.")
        try:
            valasz, regi = kliens.jaratok(a["ut"]["cel"], be, ki, a["fo"])
        except QuotaExceeded:
            return self._nem_elerheto("A havi keresési keret elfogyott. Használd a Ryanair vagy a Google Flights linket.")
        except FetchError:
            raise Hiba("A járatkeresés most nem sikerült. Próbáld újra később.", 502) from None
        sav = valasz.arsav
        return {"elerheto": True, "regi": regi, "lekerve": valasz.lekerve, "fo": a["fo"],
                "jaratok": [{"legitarsasag": x.legitarsasag, "jaratszamok": list(x.jaratszamok), "indul": x.indul, "erkezik": x.erkezik,
                             "atszallas": x.atszallas, "ar": x.ar, "legjobb": x.legjobb} for x in valasz.jaratok[:12]],
                "arsav": None if sav is None else {"legalacsonyabb": sav.legalacsonyabb, "szint": sav.szint,
                                                  "tipikus_tol": sav.tipikus_tol, "tipikus_ig": sav.tipikus_ig},
                "keret": {"maradek": self.sp_forras.quota.remaining()}}

    # -- napok ---------------------------------------------------------------------------------
    def _latnivalok(self, a: Mapping, napok: Sequence[date]) -> tuple:
        v, ma = a["varos"], self.ma()
        lek = self._r().lek
        jelzesek: dict[str, str] = {}
        osm_l = lek.overpass(v["wikidata"], v["lat"], v["lon"])
        osm = hy.osm_kinyer(osm_l.adat or {"elements": []}, ma)
        if osm_l.hiba:
            jelzesek["osm"] = osm_l.hiba
        wv_l = lek.wikivoyage(v["wikivoyage"])
        wv = hy.wikivoyage_kinyer(wv_l.adat, ma) if wv_l.adat else []
        if wv_l.hiba:
            jelzesek["wikivoyage"] = wv_l.hiba
        ids = sorted({l.wikidata.split(";")[0] for l in [*osm, *wv] if l.wikidata})
        wd_l = lek.wikidata(ids) if ids else lk.Lekeres()
        wd = hy.wikidata_kinyer(wd_l.adat) if wd_l.adat else {}
        if wd_l.hiba:
            jelzesek["wikidata"] = wd_l.hiba
        fest = hy.ismertseg_szerint(hy.osszefesul(hy.nevekkel(osm, wd), wv, ma), wd, v["angol"])
        return hy.hely_lista(fest, list(napok)), jelzesek

    def _tervez_menetrenddel(self, helyek: Sequence[napiterv.Hely], napok: Sequence[napiterv.Nap], **kw) -> napiterv.Terv:
        """Előbb becsült útidőkkel tervez, aztán CSAK a tervbe került hosszú utakhoz kér menetrendet, és azokkal újratervez
        (legfeljebb `UJRATERVEZES` kör, összesen `ATSZAMOLT_TRANSIT_KORLAT` kérés). Minden jelölthöz kérni egy percig tartott."""
        kozl, valos, kert = self._r().kozl, {}, 0
        hely = {h.nev: h for h in helyek}

        def utido(a: Optional[napiterv.Hely], b: napiterv.Hely) -> tuple:
            return valos.get((a.nev, b.nev)) if a is not None and (a.nev, b.nev) in valos else napiterv.gyalog_utido(a, b)

        terv = napiterv.tervez(helyek, napok, utido=utido, **kw)
        for _ in range(UJRATERVEZES if kozl.aktiv else 0):
            uj = False
            for nt in terv.napok:
                elozo = kw.get("kiindulas")
                for e in nt.elemek:
                    b = hely.get(e.nev) if e.tipus == "program" else None
                    if b is None:
                        continue
                    if elozo is not None and (elozo.nev, b.nev) not in valos and "tömegközlekedés" in e.odaut and kert < ATSZAMOLT_TRANSIT_KORLAT:
                        valos[(elozo.nev, b.nev)] = kozl.utido_fuggveny(nt.datum, e.kezd)(elozo, b)
                        kert, uj = kert + 1, True
                    elozo = b
            if not uj:
                break
            terv = napiterv.tervez(helyek, napok, utido=utido, **kw)
        return terv

    def _repteri_ut(self, v: Mapping, nap: date, perc: int, kifele: bool) -> Optional[tuple]:
        """A repülőtér és a belváros közti út: (perc, leírás). Menetrend, ha elérhető, különben jelölt becslés."""
        if v.get("rlat") is None:
            return None
        r = napiterv.Hely("Repülőtér", 1, 1, "kulter", v["rlat"], v["rlon"])
        k = napiterv.Hely("Központ", 1, 1, "kulter", v["lat"], v["lon"])
        a, b = (k, r) if kifele else (r, k)
        kozl = self._r().kozl
        return kozl.utido_fuggveny(nap, max(0, min(24 * 60 - 1, perc)))(a, b) if kozl.aktiv else napiterv.gyalog_utido(a, b)

    def _radar(self, a: Mapping) -> lk.Lekeres:
        return self._r().lek.radar(a["varos"]["angol"] if a["varos"] else a["ut"]["cim"])

    def _kartya(self, cc: Optional[str]) -> dict:
        kod = KARTYA_NYELV.get((cc or "").lower())
        k = get_card(kod or "EN").to_dict()
        k.update({"helyi": kod is not None, "ellenorizetlen": not k["verified"], "felirat": None if k["verified"] else TRANSLATION_NOTICE_HU})
        return k

    def napok(self, ut_id: int, tempo: Optional[str] = None) -> dict:
        a = self._ut_alap(ut_id)
        t = self.tarolo
        if a["varos"] is None:
            raise Hiba("Ehhez a városhoz nincs napi terv.")
        if tempo is not None:
            if tempo not in TEMPOK:
                raise Hiba("A tempó laza, közepes vagy feszes lehet.")
            if a["mk"].get("tempo") != tempo:
                t.megkotes_allit(ut_id, "tempo", tempo)
                a["mk"]["tempo"] = tempo
        tempo = self._tempo(a)
        v, j, ut = a["varos"], a["jarat"], a["ut"]
        elso, utolso = _datum(ut["kezdet"]), _datum(ut["veg"])
        if not (elso and utolso):
            raise Hiba("Az úthoz nincs dátum.")
        napok = [elso + timedelta(days=i) for i in range((utolso - elso).days + 1)]
        oe, vi = j.get("oe"), j.get("vi")
        erk_perc = _perc(oe) if oe and "T" in oe else None
        haza_perc = _perc(vi) if vi and "T" in vi else None
        hl, jelzesek = self._latnivalok(a, napok)
        helyek = list(hl.helyek)
        koord = {h.nev: (h.lat, h.lon) for h in helyek}
        for k, ertek in a["mk"].items():
            if k.startswith("antik:"):
                try:
                    b = json.loads(ertek)
                    h = napiterv.Hely(f"{b['nev']} (Kis herceg)", kisherceg.BOLT_PERC, 5, None, b["lat"], b["lon"], 25.0)  # a saját választás a leghíresebb látnivalót is megelőzi
                except (ValueError, KeyError, TypeError):
                    continue
                helyek.append(h)
                koord[h.nev] = (h.lat, h.lon)
        # csak a legismertebbek kerülnek szóba, különben a közeli kis tornyok töltik meg a napot; a boltok és a saját választás marad
        sajat = [h for h in helyek if h.nev.endswith("(Kis herceg)")]
        # ismeretlen helyű látnivaló csak ötlet lehet: az útidejét nem tudjuk
        rangsor = sorted((h for h in helyek if h not in sajat and h.lat is not None), key=lambda h: (-h.fontossag, -h.elony, h.nev))
        keret = JELOLT_NAPONTA[tempo] * len(napok)
        helyek, otletek = rangsor[:keret] + sajat, [h.nev for h in rangsor[keret:] + [h for h in helyek if h not in sajat and h.lat is None]][:OTLET_MAX]
        kozep = napiterv.Hely("Központ", 1, 3, "kulter", v["lat"], v["lon"])
        be = self._repteri_ut(v, elso, erk_perc + KISZALLAS, False) if erk_perc is not None else None
        ki = None
        if haza_perc is not None:
            becs = napiterv.gyalog_utido(napiterv.Hely("r", 1, 1, "kulter", v.get("rlat"), v.get("rlon")), kozep)[0]
            ki = self._repteri_ut(v, utolso, haza_perc - pontozas.INDULAS_ELOTT - becs, True)
        fixek = [napiterv.Fix(e["cim"], date.fromisoformat(e["kezdet"][:10]), _perc(e["kezdet"]), _perc(e["veg"]))
                 for e in a["elemek"] if e["tipus"] == "program" and e["rogzitett"]]
        nap_objektumok, etkezesek = [], []
        for i, d in enumerate(napok):
            kezd = 9 * 60
            veg = None
            if i == 0 and erk_perc is not None:
                kezd = napiterv._rács(erk_perc + (KISZALLAS + be[0] + CSOMAG_LE if be else pontozas.ERKEZES_UTAN))
            if i == len(napok) - 1 and haza_perc is not None:
                veg = haza_perc - pontozas.INDULAS_ELOTT - (ki[0] if ki else 0)
            nap_objektumok.append(napiterv.Nap(d, kezd, veg))
            for nev, nom, perc in (("Ebéd", 12 * 60 + 30, 60), ("Vacsora", 19 * 60, 75)):
                k = napiterv._rács(max(nom, kezd))
                if k > nom + 120 or (veg is not None and k + perc > veg) or k + perc > 24 * 60:
                    continue
                etkezesek.append(napiterv.Etkezes(nev, d, k, perc))
        try:
            terv = self._tervez_menetrenddel(helyek, nap_objektumok, fixek=fixek, etkezesek=etkezesek, tempo=tempo, kiindulas=kozep)
        except ValueError:
            raise Hiba("A napi terv nem állítható össze ezekkel a fix programokkal.", 422) from None
        radar = self._radar(a)
        jelolt_lista = [h for h in (radar.adat or {}).get("helyek", []) if h["szint"] >= 2 and (h["tipus"] or "") in ETEL_TIPUSOK]
        etk_nevek = {f"{e.nev} ({e.nap.isoformat()})" for e in etkezesek}
        napok_ki = []
        for nt in terv.napok:
            elemek, elozo = [], (v["lat"], v["lon"])
            if nt.datum == elso and oe:
                elemek.append({"nev": "Érkezés", "tipus": "erkezes", "kezd": oe[11:16] if "T" in oe else None, "veg": None})
                if be and erk_perc + KISZALLAS + be[0] < 24 * 60:
                    elemek.append({"nev": "Repülőtér → belváros", "tipus": "repter", "kezd": _hhmm(erk_perc + KISZALLAS), "veg": None,
                                   "perc": be[0], "leiras": be[1]})
            for e in nt.elemek:
                d: dict[str, Any] = {"nev": e.nev, "tipus": e.tipus, "kezd": _hhmm(e.kezd), "veg": _hhmm(e.veg), "perc": e.veg - e.kezd,
                                     "odaut": e.odaut, "odaut_perc": e.odaut_perc, "nyitva": e.nyitva, "ismeretlen_nyitva": e.ismeretlen_nyitva,
                                     "csuszas": e.csuszas, "sajat": e.tipus == "fix"}
                if e.tipus == "etkezes":
                    d["etel"] = self._jelolt(jelolt_lista, elozo)
                if e.nev in koord and koord[e.nev][0] is not None:
                    elozo = koord[e.nev]
                    d["lat"], d["lon"] = koord[e.nev]
                if elemek and elemek[-1].get("veg") and d["kezd"] and (e.kezd - _perc_hhmm(elemek[-1]["veg"])) >= 75 and elemek[-1]["tipus"] != "erkezes":
                    elemek.append({"tipus": "szabad", "kezd": elemek[-1]["veg"], "veg": d["kezd"], "nev": "Szabad idő"})
                elemek.append(d)
            if nt.datum == utolso and ki and haza_perc - pontozas.INDULAS_ELOTT - ki[0] >= 0:
                elemek.append({"nev": "Indulj a repülőtérre", "tipus": "repter", "kezd": _hhmm(haza_perc - pontozas.INDULAS_ELOTT - ki[0]),
                               "veg": None, "perc": ki[0], "leiras": ki[1]})
            if nt.datum == utolso and vi:
                elemek.append({"nev": "Hazaút: a repülő indul", "tipus": "indulas", "kezd": vi[11:16] if "T" in vi else None, "veg": None})
            napok_ki.append({"datum": nt.datum.isoformat(), "elemek": elemek})
        return {"id": ut_id, "tempo": tempo, "napok": napok_ki,
                "kimaradt": [n for n in terv.kimaradt if n not in etk_nevek], "otletek": otletek,
                "etkezes_kimaradt": [n for n in terv.kimaradt if n in etk_nevek],
                "kizart": [{"nev": k.nev, "ok": k.ok} for k in hl.kizart],
                "latnivalok_db": len(hl.helyek), "jelzesek": jelzesek,
                "idopontok": {"erkezes_ismert": erk_perc is not None, "hazaindulas_ismert": haza_perc is not None},
                "radar": {"elerheto": radar.adat is not None and radar.adat["forras_elerheto"], "uzenet": radar.hiba},
                "zona": v["zona"], "forrasok": "OpenStreetMap, Wikivoyage, Wikidata"}

    def _jelolt(self, lista: Sequence[Mapping], innen: tuple) -> Optional[dict]:
        """A legközelebbi gluténmentes jelölt (a radar szintjével és figyelmeztetésével együtt) a megadott ponthoz. Ha van
        meleg ételt adó hely (`MELEG_ETEL`), abból: ebédre, vacsorára ne cukrászdát vagy pékséget ajánljon."""
        lista = [h for h in lista if h["tipus"] in MELEG_ETEL] or list(lista)
        if not lista:
            return None
        def tav(h: Mapping) -> float:
            return hy.tavolsag_m(innen[0], innen[1], h["lat"], h["lon"])
        h = min(lista, key=lambda x: (tav(x), -x["szint"], x["nev"]))
        perc = max(3, round(tav(h) / 1000 * 1.3 / 4.6 * 60))
        return {"nev": h["nev"], "szint": h["szint"], "szint_max": h["szint_max"], "jelentes": h["jelentes"],
                "figyelmeztetes": h["figyelmeztetes"], "tipus": h["tipus"], "tavolsag_m": round(tav(h)),
                "ut": f"gyalog kb. {perc} perc" if tav(h) <= napiterv.GYALOG_MAX_KM * 1000 else "tömegközlekedéssel",
                "lat": h["lat"], "lon": h["lon"]}

    # -- étel ------------------------------------------------------------------------------------
    def etel(self, ut_id: int) -> dict:
        a = self._ut_alap(ut_id)
        v = a["varos"]
        kartya = self._kartya((v or {}).get("cc"))
        alap = {"kartya": kartya, "felirat": CELIAC_DISCLAIMER}
        if v is None:
            return {**alap, "elerheto": False, "uzenet": "Ehhez a városhoz nincs gluténmentes adat."}
        r = self._radar(a)
        if r.adat is None:
            return {**alap, "elerheto": False, "uzenet": r.hiba or "A gluténmentes radar most nem elérhető."}
        if not r.adat["forras_elerheto"]:
            return {**alap, "elerheto": False, "uzenet": r.adat["megjegyzes"] or "A radar forrása most nem elérhető.", "lekerve": r.lekerve}
        helyek_ = []
        for h in r.adat["helyek"]:
            tav = hy.tavolsag_m(v["lat"], v["lon"], h["lat"], h["lon"])
            helyek_.append({**h, "tavolsag_km": round(tav / 1000, 1)})
        helyek_.sort(key=lambda h: (-h["szint"], h["tavolsag_km"], h["nev"]))
        return {**alap, "elerheto": True, "helyek": helyek_, "rejtett": r.adat["rejtett"], "megjeloles": r.adat["megjeloles"],
                "lekerve": r.lekerve, "regi": r.regi}

    # -- Kis herceg -----------------------------------------------------------------------------------
    def herceg(self, ut_id: int) -> dict:
        a = self._ut_alap(ut_id)
        v, mk = a["varos"], a["mk"]
        if v is None or not a["ut"]["cel"]:
            raise Hiba("Ehhez a városhoz nincs keresési adat.")
        katalogus = self.katalogus()
        valtozatok = list(kisherceg.varos_valtozatok(a["ut"]["cel"], katalogus))
        for x in valtozatok:  # a helyi jelölés csak az adott úton látszik; a katalógus birtoklását nem írja át
            x["azon"] = re.sub(r"[^A-Za-z0-9_.-]", "_", x["katalogus_nev"])[:40]
            x["megvan_jel"] = f"megvan:{x['azon']}" in mk
        szavak = BOLT_SZAVAK.get(v["cc"], ALAP_BOLT_SZAVAK)
        lek = self._r().lek
        boltok: dict[tuple, dict] = {}
        jelzesek, lekerve, regi = [], None, False
        kivalasztott = {k[6:] for k in mk if k.startswith("antik:")}
        for szo in szavak:
            r = lek.photon(szo, v["angol"], (v["lat"], v["lon"]))
            if r.hiba and r.adat is None:
                jelzesek.append(r.hiba)
                continue
            lekerve, regi = r.lekerve or lekerve, regi or r.regi
            for b in kisherceg.boltok_ertelmez(r.adat, v["angol"], (v["lat"], v["lon"])):
                kulcs = (b.nev, round(b.lat, 4), round(b.lon, 4))
                if kulcs in boltok:
                    continue
                azon = f"b{abs(b.lat):.4f}_{abs(b.lon):.4f}".replace(".", "")
                boltok[kulcs] = {"azon": azon, "nev": b.nev, "cim": b.cim, "lat": b.lat, "lon": b.lon, "tipus": b.tipus,
                                 "tavolsag_km": round(sp.tavolsag_km((v["lat"], v["lon"]), (b.lat, b.lon)), 1),
                                 "nyitva": None, "telefon": None, "a_tervben": azon in kivalasztott}
        lista = sorted(boltok.values(), key=lambda b: (b["tavolsag_km"], b["nev"]))
        return {"cel": a["ut"]["cel"], "katalogus": bool(katalogus), "valtozatok": valtozatok,
                "antikvariumok": [b for b in lista if b["tipus"] == "antikvarium"][:12],
                "konyvesboltok": [b for b in lista if b["tipus"] != "antikvarium"][:12],
                "kiadasok": [], "kiadasok_megjegyzes": "A kiadások és árak keresője még nincs bekötve.",
                "jelzesek": jelzesek, "lekerve": lekerve, "regi": regi}

    # -- Ma nézet -------------------------------------------------------------------------------------
    def ma_nezet(self, ut_id: int) -> dict:
        a = self._ut_alap(ut_id)
        v = a["varos"]
        zona = (v or {}).get("zona", BUDAPEST)
        most = self.ora().astimezone(ZoneInfo(zona))
        terv = self.napok(ut_id)
        ut = a["ut"]
        return {"id": ut_id, "zona": zona, "most": most.strftime("%Y-%m-%dT%H:%M"),
                "ut_napja": bool(ut["kezdet"] and ut["veg"] and ut["kezdet"] <= most.date().isoformat() <= ut["veg"]),
                "terv": terv, "kartya": self._kartya((v or {}).get("cc")), "cim": ut["cim"], "felirat": CELIAC_DISCLAIMER}


def _perc_hhmm(s: str) -> int:
    return int(s[:2]) * 60 + int(s[3:5])
