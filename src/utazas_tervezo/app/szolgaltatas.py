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
import sqlite3
import threading
from datetime import date, datetime, timedelta
from importlib import resources
from pathlib import Path
from typing import Any, Callable, Mapping, Optional, Sequence
from zoneinfo import ZoneInfo

from home_common.cache import Cache, CachedFetcher
from home_common.fetch import DailyCounter, FetchError, Fetcher, QuotaExceeded, Source, format_ts, utc_now

from .. import CELIAC_DISCLAIMER, TRANSLATION_NOTICE_HU, __version__, haztartas, idonezet, kisherceg, linkek, napiterv, packing, pontozas, ruha, szabadsag, utvonal
from ..cards import get_card
from ..forras import elorejelzes as ej, helyek as hy, kozlekedes as koz, lekerok as lk, serpapi as sp
from ..models import TripSpec
from ..tarolo import Tarolo
from .foglalas_ut import FoglalasMixin
from .folyam_ut import FolyamMixin
from .kaland_ut import KalandMixin
from .korut_ut import KorutMixin
from .naptar_ut import NaptarMixin
from .kozos import (BUDAPEST, MAX_UT_NAP, Hiba, NincsMeg, _D, _datum, _datumido, _egesz, _hh_perc, _hhmm, _https, _perc,
                    _perc_hhmm, _szoveg, _telefon, repter)

ADATK_ENV = "UTAZAS_ADATKONYVTAR"
HOMERSEKLET_ENV = "UTAZAS_HOMERSEKLET"
KISHERCEG_ENV = kisherceg.KATALOGUS_ENV
MELEG_ETEL = frozenset({"restaurant", "fast_food", "pub", "food_court"})
RESZEK = ("ut", "szallas", "napok")
TEMPOK = ("laza", "kozepes", "feszes")
ATSZAMOLT_TRANSIT_KORLAT = 10  # egy terv legfeljebb ennyi Transitous-kérést indíthat (a két reptéri út felett); a többi becslés
UJRATERVEZES = 3
KISZALLAS = 30  # perc a leszállástól a repülőtér kijáratáig
CSOMAG_LE = 15  # perc a szálláson, mielőtt az első program indul
FOLDI_RAHAGYAS = 30  # perc: ennyivel a vonat vagy busz indulása előtt ér véget a nap
JELOLT_NAPONTA = {"laza": 6, "kozepes": 9, "feszes": 13}  # ennyi legismertebb hely kerül szóba; a többi csak ötlet
OTLET_MAX = 12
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
POGGYASZ = {"FR": ("Ryanair", "40×30×20 cm", "https://www.ryanair.com/"), "W4": ("Wizz Air", "40×30×20 cm", "https://wizzair.com/"),
            "W6": ("Wizz Air", "40×30×20 cm", "https://wizzair.com/")}


class Szolgaltatas(NaptarMixin, FolyamMixin, FoglalasMixin, KalandMixin, KorutMixin):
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
        self.radar_link = _https(self.env.get("UTAZAS_RADAR_LINK"))  # ahová a telefon megy: itthoni és távoli cím
        self.radar_link_tavoli = _https(self.env.get("UTAZAS_RADAR_LINK_TAVOLI"))
        self.elerhetoseg = (self.env.get(koz.ELERHETOSEG_KORNYEZETI_VALTOZO) or "").strip() or None
        self.sp_forras = sp.forras(self.adatk / "serpapi-havi-szamlalo.json", ora=ora)
        kw = dict(fetcher_kw or {})
        if transport is not None:
            kw["transport"] = transport
        kw.setdefault("now", ora)
        forrasok = {**lk.forrasok(self.adatk, radar_url=self.radar_url, ora=ora), sp.FORRAS_ID: self.sp_forras,
                    **ej.forrasok(self.adatk, ora=ora)}
        self.fetcher = Fetcher(f"utazas-tervezo/{__version__}", forrasok, **kw)
        self.terkep = utvonal.Terkep(self.varosok)
        self.kozl_fetcher: Optional[Fetcher] = None
        self.utv_fetcher: Optional[Fetcher] = None
        ugynok = koz.ugynok(self.elerhetoseg)
        if ugynok:
            kvota = DailyCounter(self.adatk / "keretek" / "transitous.json", koz.NAPI_KORLAT, clock=ora)
            forras = {koz.FORRAS_ID: Source(koz.FORRAS_ID, koz.ALAP_URL, quota=kvota)}
            self.kozl_fetcher = Fetcher(ugynok, forras, **kw)
            # az útvonalhoz: ne lógjon a kattintás, és a hosszú utak válasza nagy lehet
            self.utv_fetcher = Fetcher(ugynok, forras, **{**kw, "timeout_s": 8.0, "retries": 0, "max_bytes": 15_000_000})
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
            r.ido = ej.Idojaras(cf, r.cache, ora=self.ora)
            r.ido_tarolt = ej.Idojaras(cf, r.cache, csak_tarolt=True, ora=self.ora)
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
            if getattr(r, "menet", None) is not None:
                r.menet.close()
            self._t.r = None

    def _menet(self) -> "utvonal.Menetidok":
        r = self._r()
        if getattr(r, "menet", None) is None:
            r.menet = utvonal.Menetidok(self.adatk / utvonal.ADATFAJL, ora=self.ora)
        return r.menet

    def _menetek(self) -> dict:
        try:
            return self._menet().mind()
        except (sqlite3.Error, OSError):  # sérült menetidő-fájl ne vigye el az ötleteket
            return {}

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
        ut_ido = utvonal.kartya(self.terkep, self._menetek(), a)
        if ut_ido:
            d["ut_ido"] = ut_ido
        return d

    def otletek(self, *, tol: str = "", ig: str = "", ho: int = 0, ej: int = 0, max_ar: Optional[int] = None, fok: float = 0, rend: str = "arany",
                limit: int = 30) -> dict:
        ma = self.ma()
        lista = []
        for a in pontozas.egyesit(self.tarolo.ajanlatok(ma=ma.isoformat())):
            d = self._aj_dict(a)
            if ho and int(a.oi[5:7]) != ho:
                continue
            if tol and a.oi[:10] < tol or ig and a.vi[:10] > ig:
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
        foldon = [{**x, "orszag": self.varosok[x["iata"]]["orszag"]} for x in utvonal.foldon(self.terkep, self._menetek())]
        return {"ma": ma.isoformat(), "db": len(lista), "utak": lista[:limit], "levagva": len(lista) > limit, "foldon": foldon}

    def hogyan(self, cel: str) -> dict:
        """Az összes mód egy célvárosba egymás mellett. A hiányzó menetidőkből pár kérést indít (részeredmény lehet)."""
        if not _IATA.match(cel or "") or cel not in self.varosok:
            raise Hiba("Válassz várost a listából.")
        ma, t = self.ma(), self.terkep
        kod = t.varos_kod[cel]
        ajanlatok = pontozas.egyesit(self.tarolo.ajanlatok(ma=ma.isoformat()))
        tar = self._menet()
        parok = utvonal.hianyzo_parok(t, kod, ajanlatok)
        uzenet = None
        if self.utv_fetcher is None:
            uzenet = "A menetrend-lekérés ki van kapcsolva."
        else:  # késői érkezés a közvetlen gépnél: konkrét időpontra is rákérdezünk
            keso = []
            for k in t.repterek(kod):
                a = utvonal.valaszt_ajanlatot([x for x in ajanlatok if x.cel == k])
                if a is not None and utvonal.keson(a.oe):
                    keso.append((utvonal.erkezo(t, k, kod), a.oe, self.varosok[k]["zona"]))
            uzenet = utvonal.kattintas(self.utv_fetcher, tar, t, parok, ma, keso)
        van = tar.mind()
        lista = sorted(utvonal.pareto(utvonal.valtozatok(t, van, kod, ajanlatok)),
                       key=lambda x: (x.ido is None, x.ido or 0, x.hiany is not None, x.ar))
        return {"cel": cel, "varos": t.nev(kod),
                "valtozatok": [{**x.adat, "mod": x.mod, "ido": x.ido, "ar": None if x.mod == "fold" else x.ar,
                                "vonatjegy": x.hiany is not None, "ora": None if x.ora is None else round(x.ora),
                                "ejszaka": x.ejszaka} for x in lista],
                "hianyzik": sum(k not in van for k in parok), "uzenet": uzenet}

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

    # -- szabadságtervező ------------------------------------------------------------------
    def szabadsag(self, *, nap: int = 20, hosszu: int = 1, kellemes: bool = True) -> dict:
        """A csomagban tárolt naptárból és szünetadatból; internetet nem hív. Az ismert ajánlat csak tájékoztatás."""
        gyoker = resources.files("utazas_tervezo")
        nyers = json.loads(gyoker.joinpath("munkanaptar.json").read_text(encoding="utf-8"))
        szun = json.loads(gyoker.joinpath("szunetek.json").read_text(encoding="utf-8"))
        n, tomeg, ma = szabadsag.naptar(nyers), szabadsag.Tomeg(szun), self.ma()
        ajanlatok = [a for a in pontozas.egyesit(self.tarolo.ajanlatok(ma=ma.isoformat()))
                     if a.ar is not None and a.ejszaka >= 2]

        def kifejt(p: szabadsag.Idoszak) -> dict:
            pct, hiany = tomeg.idoszak(p)
            tol, ig = p.kezdet.isoformat(), p.veg.isoformat()
            d = {"kezdet": tol, "veg": ig, "osszes": p.osszes, "kivett": [x.isoformat() for x in p.kivett],
                 "szorzo": round(p.szorzo, 2), "unnepek": szabadsag.hetkoznapi_unnepek(n, p),
                 "tomeg": {"fokozat": szabadsag.fokozat(pct), "szazalek": pct, "hianyzo": list(hiany)}}
            jok = [a for a in ajanlatok if tol <= a.oi[:10] and a.vi[:10] <= ig]
            if jok:
                a = min(jok, key=lambda a: (a.ar, a.oi, a.cel))
                v = self.varos(a.cel)
                d["ajanlat"] = {"varos": v["nev"] if v else a.varos, "oi": a.oi, "vi": a.vi, "ar": a.ar, "lekerve": a.lekerve}
            return d

        terv = szabadsag.eves_terv(n, tomeg, ma, nap, hosszu, kellemes)
        felhasznalt = sum(len(p.kivett) for p in terv)
        return {"ma": ma.isoformat(), "ev": n.ev, "nap": nap, "hosszu": hosszu, "kellemes": kellemes,
                "hosszu_kapott": sum(p.osszes >= szabadsag.HOSSZU_NAP[0] for p in terv),
                "felhasznalt": felhasznalt, "maradek": nap - felhasznalt,
                "pihenonap": sum(p.osszes for p in terv), "terv": [kifejt(p) for p in terv],
                "idoszakok": [kifejt(p) for p in szabadsag.legjobb(n, tomeg, ma)],
                "munkarend_megjelent": bool(nyers.get("munkarend_megjelent")),
                "bizonytalan": [d.isoformat() for d in sorted(n.ellenorizendo)],
                "nincs_adat": list(szun.get("nincs_adat", [])),
                "forras": {"szunetek": szun.get("forras"), "licenc": szun.get("licenc"), "lekerve": szun.get("lekerve")}}

    # -- személyek ---------------------------------------------------------------------------
    def _haztartas_szinkron(self) -> "tuple[list[int], bool]":
        """A háztartás tagjai a mentett személyek közé kerülnek (név szerint); a gluténmentes jelölést csak szigorítja.
        (tagok azonosítói, hibás-e a fájl)."""
        tagok, hibas = haztartas.olvas(self.env)
        t = self.tarolo
        nevek = {u["nev"].casefold(): u for u in t.utasok()}
        idk = []
        for tag in tagok:
            u = nevek.get(tag["nev"].casefold())
            if u is None:
                idk.append(t.utas_hozzaad(tag["nev"], gluten=tag["gm"]))
                continue
            if tag["gm"] and not u["gluten"]:
                t.utas_gluten(u["id"], True)
            idk.append(u["id"])
        return idk, hibas

    def _alap_utasok(self) -> list[int]:
        idk, hibas = self._haztartas_szinkron()
        return idk or ([u["id"] for u in self.tarolo.utasok()] if hibas else [])

    def szemelyek(self) -> dict:
        self._haztartas_szinkron()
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
        idk = self._utasok_ellenoriz(adat.get("utasok")) or self._alap_utasok()
        t = self.tarolo
        ma_ido = format_ts(self.ora())
        if "megallok" in adat:
            return self.korut_letrehoz(adat, idk)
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
            elonezet = adat.get("elonezet") is True
            ugyanaz = lambda u: u["cel"] == a.cel and u["kezdet"] == (a.oe or a.oi)[:10] and u["veg"] == a.vi[:10]  # noqa: E731
            van = next((u for u in t.utak() if ugyanaz(u)), None)
            if van is not None:  # ugyanarra az útra nem készül második: a meglévő nyílik meg
                return self.ut_reszletek(van["id"])
            van = next((u for u in t.elonezetek() if ugyanaz(u)), None)
            if van is not None:  # a korábbi előnézet nyílik meg, a mostani árral és társasággal
                for e in t.elemek(van["id"]):
                    if e["tipus"] == "utazas" and not e["rogzitett"] and a.ar is not None and e["ar"] != a.ar:
                        t.ar_frissit(e["id"], a.ar, a.lekerve)
                t.utasok_beallit(van["id"], idk)
                if not elonezet:
                    t.ut_ment(van["id"])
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
            van = next((u for u in t.utak() if u["cel"] == cel and u["kezdet"] == erk.date().isoformat() and u["veg"] == haza.date().isoformat()), None)
            if van is not None:  # ugyanaz az út kétszer: a meglévő nyílik meg
                return self.ut_reszletek(van["id"])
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
        if adat.get("elonezet") is True and isinstance(adat.get("ajanlat"), Mapping):  # a kézi jegy megadása már mentés
            t.ut_elonezetbe(ut_id)
        return self.ut_reszletek(ut_id)

    def _jarat(self, mk: Mapping[str, str]) -> dict:
        try:
            return json.loads(mk.get("jarat") or "{}")
        except ValueError:
            return {}

    def _ut_alap(self, ut_id: int, megallo: Optional[int] = None) -> dict:
        """Az út nyers adatai: út-sor, állapot, járat, elemek, város, utasok. Körútnál egy megálló látszat-útja (a megadott,
        különben a mai vagy az első); a teljes körút: `_ut_egesz`."""
        a = self._ut_egesz(ut_id)
        return self._megallo_alap(a, megallo) if len(a["megallok"]) > 1 else a

    def _ut_egesz(self, ut_id: int) -> dict:
        ut = self._ut_vagy_404(ut_id)
        mk = self.tarolo.megkotesek(ut_id)
        elemek = self.tarolo.elemek(ut_id)
        utasok = self.tarolo.ut_utasai(ut_id)
        return {"ut": ut, "mk": mk, "jarat": self._jarat(mk), "elemek": elemek, "varos": self.varos(ut["cel"]),
                "utasok": utasok, "fo": max(1, len(utasok)), "megallok": self.tarolo.megallok(ut_id)}

    def _gm_kell(self, idk: Sequence[int]) -> bool:
        _, hibas = haztartas.olvas(self.env)
        return haztartas.gm_kell(hibas, [self.tarolo.utas(i) for i in idk])

    def _tudnivalo(self, v: Mapping, legitarsasag: Optional[str]) -> dict:
        """Pénznem, aljzat és a díjmentes kis táska mérete: rögzített táblából, nem lekérésből."""
        o = json.loads(resources.files("utazas_tervezo").joinpath("orszagok.json").read_text(encoding="utf-8")).get(v.get("cc") or "")
        ki = dict(o or {})
        t = POGGYASZ.get(legitarsasag or "")
        if t:
            ki["poggyasz"] = {"legitarsasag": t[0], "meret": t[1], "link": t[2]}
        return ki

    def _utkozesek(self, ut: Mapping) -> list[dict]:
        """A többi mentett út, amelynek a napjai ezzel átfednek (ugyanaz a város is jelölve)."""
        if not (ut["kezdet"] and ut["veg"]):
            return []
        return [{"id": u["id"], "cim": u["cim"], "kezdet": u["kezdet"], "veg": u["veg"], "ugyanaz": u["cel"] == ut["cel"]}
                for u in self.tarolo.utak() if u["id"] != ut["id"] and u["kezdet"] and u["veg"]
                and u["kezdet"] < ut["veg"] and ut["kezdet"] < u["veg"]]

    def _tempo(self, alap: Mapping) -> str:
        t = alap["mk"].get("tempo")
        if t in TEMPOK:
            return t
        sz = [u["tempo"] for u in (self.tarolo.utas(i) for i in alap["utasok"]) if u and u["tempo"] in TEMPOK]
        return min(sz, key=TEMPOK.index) if sz else "kozepes"

    def ut_reszletek(self, ut_id: int) -> dict:
        a = self._ut_egesz(ut_id)
        if len(a["megallok"]) > 1:
            d = self.korut_reszletek(a)
            d.update({"teendok": self.teendok(a["ut"], a["utasok"]), "utkozes": self._utkozesek(a["ut"]), "gm_utas": self._gm_kell(a["utasok"]), "megyunk": a["mk"].get("megyunk") == "1"})
            return d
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
        d = {"teendok": self.teendok(a["ut"], a["utasok"]), "megyunk": mk.get("megyunk") == "1", "elonezet": bool(ut["elonezet"]), "id": ut["id"], "cim": ut["cim"], "cel": ut["cel"], "orszag": (v or {}).get("orszag"), "zona": (v or {}).get("zona", BUDAPEST),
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
            d["linkek"] = linkek.mind(repter(v, ut["cel"]), hely, be, ki, fo)
        if v and self.radar_link:
            d["radar_link"] = linkek.radar(self.radar_link, hely)
            d["radar_link_tavoli"] = linkek.radar(self.radar_link_tavoli, hely)
        fok = self.fok(ut["cel"], int(be[5:7])) if ut["cel"] and be else None
        if fok is not None:
            d["fok"] = fok
        if v:
            d["tudnivalo"] = self._tudnivalo(v, j.get("legitarsasag"))
        d["utkozes"] = self._utkozesek(ut)
        d["gm_utas"] = self._gm_kell(a["utasok"])
        return d

    def utak(self) -> dict:
        ki = []
        for u in self.tarolo.utak():
            v = self.varos(u["cel"])
            zona = ZoneInfo((v or {}).get("zona", BUDAPEST))
            ma = self.ora().astimezone(zona).date().isoformat()
            ki.append({"id": u["id"], "cim": u["cim"], "cel": u["cel"], "kezdet": u["kezdet"], "veg": u["veg"], "zona": (v or {}).get("zona", BUDAPEST),
                       "ma_van": bool(u["kezdet"] and u["veg"] and u["kezdet"] <= ma <= u["veg"]), "elmult": bool(u["veg"] and u["veg"] < ma)})
        eltett = [{k: u[k] for k in ("id", "cim", "kezdet", "veg")} for u in self.tarolo.eltett_utak()]
        return {"utak": ki, "eltett": eltett}

    def ut_ment(self, ut_id: int) -> dict:
        self._ut_vagy_404(ut_id)
        self.tarolo.ut_ment(ut_id)
        return self.ut_reszletek(ut_id)

    def ut_visszahoz(self, ut_id: int) -> dict:
        if not any(u["id"] == ut_id for u in self.tarolo.eltett_utak()):
            raise NincsMeg("Nincs ilyen eltett út.")
        self.tarolo.ut_visszahoz(ut_id)
        return self.utak()

    def ut_archival(self, ut_id: int) -> dict:
        self._ut_vagy_404(ut_id)
        self.tarolo.archivald("ut", ut_id)
        return self.utak()

    # -- választás, fix program, utasok, csomag ---------------------------------------------------
    def _szallas_rogzit(self, ut_id: int, adat: Mapping, most: str, megallo: Optional[dict] = None) -> None:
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
        megallo = megallo or (t.megallok(ut_id) or [None])[0]
        for e in t.elemek(ut_id):
            if e["tipus"] == "szallas" and (megallo is None or e["megallo_id"] == megallo["id"]):
                t.archivald("elem", e["id"])
        eid = t.elem_hozzaad(ut_id, "szallas", nev, ar=ar, ar_ideje=ar_ideje, forras=forras, link=link or None)
        t.rogzit(eid, True)
        if megallo:
            t.elem_allit(eid, megallo_id=megallo["id"])
        self._szallas_hely_ment(ut_id, eid, adat, megallo)

    def _szallas_hely_ment(self, ut_id: int, elem_id: int, adat: Mapping, megallo: Optional[dict] = None) -> None:
        """A szállás helye: koordinátából (javaslat), különben a megadott címből. Ha egyik sincs, a központ marad."""
        v = self.varos(megallo["cel"] if megallo else self.tarolo.ut(ut_id)["cel"])
        if v is None:
            return
        cim = _szoveg(adat.get("cim"), 200, "cím")
        lat, lon = adat.get("lat"), adat.get("lon")
        pont = None
        if all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in (lat, lon)) and -90 <= lat <= 90 and -180 <= lon <= 180:
            pont = (float(lat), float(lon))
        elif cim:
            pont = self._cim_hely(cim, v)
        if pont:
            self.tarolo.megkotes_allit(ut_id, f"szallashely:{elem_id}", json.dumps({"lat": pont[0], "lon": pont[1], "cim": cim}, ensure_ascii=False))

    def valaszt(self, ut_id: int, adat: Mapping) -> dict:
        t = self.tarolo
        resz, igen = adat.get("resz"), adat.get("igen", True)
        a = self._ut_alap(ut_id, adat.get("megallo") if isinstance(adat.get("megallo"), int) else None)
        if not isinstance(igen, bool):
            raise Hiba("Az igen/nem érték hibás.")
        most = format_ts(self.ora())
        if resz == "megyunk":
            self.megyunk_allit(ut_id, igen)
        elif resz == "szakasz":
            self.szakasz_valaszt(self._ut_egesz(ut_id), adat, igen)
        elif resz == "ut":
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
                self._szallas_rogzit(ut_id, adat, most, a.get("megallo"))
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
        if igen or adat.get("oe"):  # az első valódi választás (vagy a pontos jegyidő megadása) menti az utat
            t.ut_ment(ut_id)
        return self.ut_reszletek(ut_id)

    def fix_hozzaad(self, ut_id: int, adat: Mapping) -> dict:
        a = self._ut_egesz(ut_id)
        if len(a["megallok"]) > 1:  # a nap megállója dönti el, mikor érkezünk és indulunk
            jok = [m for m in a["megallok"] if m["tol"] <= str(adat.get("nap")) <= m["ig"]]
            a = {**self._megallo_alap(a, (jok or a["megallok"])[-1]["id"]), "ut": a["ut"]}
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
        self.tarolo.ut_ment(ut_id)
        return self.ut_reszletek(ut_id)

    def fix_ki(self, ut_id: int, elem_id: int) -> dict:
        a = self._ut_egesz(ut_id)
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
        a = self._ut_egesz(ut_id)
        ut = a["ut"]
        elso, utolso = _datum(ut["kezdet"]), _datum(ut["veg"])
        if not (elso and utolso):
            raise Hiba("Az úthoz nincs dátum.")
        korut = len(a["megallok"]) > 1
        celok = [m["cel"] for m in a["megallok"]] if korut else [ut["cel"]]
        fokok = [f for f in (self.fok(c, elso.month) for c in celok if c) if f is not None]
        fok = min(fokok) if fokok else None  # körútnál a leghidegebb megállóhoz
        repul = not korut or any(e["mod"] == "repulo" for e in a["elemek"] if e["tipus"] == "utazas")
        spec = TripSpec(ut["cim"], elso, max(1, min(90, (utolso - elso).days + 1)), "repulo" if repul else "vonat", temp_c=fok)
        pipak = {k[5:] for k in a["mk"] if k.startswith("pipa:")}
        lista = packing.generate_packing_list(spec, gm=self._gm_kell(a["utasok"])).to_dict()
        # az időadat szerinti pontosítás csak mentett adatból: a csomaglista nem indít külső lekérést
        ido = self._ido_egesz(a, self._r().ido_tarolt)
        igazitva = bool(ido) and ruha.csomag_pontosit(lista, ido["napok"], pipak, spec.days)
        for azon in sorted(pipak & ruha.POTOLHATO.keys()):  # kipipált tétel akkor sem tűnik el, ha az időadat már nincs meg
            if not any(it["id"] == azon for kat in lista["categories"] for it in kat["items"]):
                ruha.potol(lista, azon, spec.days)
                lista["total_items"] += 1
        darab = ruha.ruha_darab(spec.days)
        for kat in lista["categories"]:
            for it in kat["items"]:
                it["quantity"] = darab.get(it["id"], it["quantity"])
                it["kesz"] = it["id"] in pipak
        return {"csomag": lista, "fok": fok, "ido_alapjan": igazitva}

    def csomag_pipa(self, ut_id: int, adat: Mapping) -> dict:
        self._ut_vagy_404(ut_id)
        azon, kesz = adat.get("id"), adat.get("kesz")
        if not isinstance(azon, str) or not isinstance(kesz, bool):
            raise Hiba("A csomag-tétel jelölése hibás.")
        ids = {it["id"] for kat in self.csomag_lista(ut_id)["csomag"]["categories"] for it in kat["items"]}
        if azon not in ids:
            raise NincsMeg("Nincs ilyen csomag-tétel.")
        self.tarolo.megkotes_allit(ut_id, f"pipa:{azon}", "1" if kesz else None)
        if kesz:
            self.tarolo.ut_ment(ut_id)
        return self.csomag_lista(ut_id)

    # -- idő és ruha ---------------------------------------------------------------------------------
    def _ido_nezet(self, a: Mapping, forras: "ej.Idojaras") -> Optional[dict]:
        """Az út napjainak időadata; None, ha a városhoz nincs koordináta vagy az útnak nincs dátuma. A „ma” a város
        időzónájában értendő."""
        v, ut = a["varos"], a["ut"]
        elso, utolso = _datum(ut["kezdet"]), _datum(ut["veg"])
        if v is None or v.get("lat") is None or not (elso and utolso):
            return None
        ma = self.ora().astimezone(ZoneInfo(v.get("zona", BUDAPEST))).date()
        d = idonezet.osszeallit(forras, v["lat"], v["lon"], elso, utolso, ma)
        d.update({"ma": ma.isoformat(), "zona": v.get("zona", BUDAPEST)})
        return d

    def _ido_egesz(self, a: Mapping, forras: "ej.Idojaras") -> Optional[dict]:
        """Körútnál megállónként, a napok egymás után; egyvárosos útnál a város adata."""
        if len(a["megallok"]) < 2:
            return self._ido_nezet(a, forras)
        ossz = None
        for i, m in enumerate(a["megallok"]):
            b = self._megallo_alap(a, m["id"])
            if i < len(a["megallok"]) - 1:  # a továbbindulás napja a következő városé
                b["ut"] = {**b["ut"], "veg": (date.fromisoformat(m["ig"]) - timedelta(days=1)).isoformat()}
            d = self._ido_nezet(b, forras)
            if d is None:
                continue
            for n in d["napok"]:
                n["varos"] = b["ut"]["cim"]
            if ossz is None:
                ossz = d
                continue
            ossz["napok"] += d["napok"]
            ossz["uzenetek"] = list(dict.fromkeys([*ossz["uzenetek"], *d["uzenetek"]]))
            ossz["lekerve"] = {**d["lekerve"], **ossz["lekerve"]}
        if ossz:
            ossz["osszegzes"] = ruha.ut_ruha(ossz["napok"])
        return ossz

    def idojaras(self, ut_id: int) -> dict:
        a = self._ut_egesz(ut_id)
        d = self._ido_egesz(a, self._r().ido)
        if d is None:
            return {"id": ut_id, "elerheto": False, "uzenet": "Ehhez a városhoz vagy úthoz nincs időadat."}
        return {"id": ut_id, "elerheto": True, "varos": a["ut"]["cim"], **d}

    # -- szállás és járat (SerpApi, csak gombra) ------------------------------------------------------
    def _serpapi_elo(self, ut_id: int, megallo: Optional[int] = None) -> tuple:
        a = self._ut_alap(ut_id, megallo)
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

    def szallas(self, ut_id: int, megallo: Optional[int] = None) -> dict:
        a, be, ki = self._serpapi_elo(ut_id, megallo)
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
                               "tavolsag_km": s.tavolsag_km, "lat": s.lat, "lon": s.lon, "csillag": s.csillag, "lekerve": s.lekerve})
        return {"elerheto": True, "javaslatok": javaslatok, "db": len(lista), "regi": regi, "fo": a["fo"],
                "keret": {"maradek": self.sp_forras.quota.remaining()}}

    def jarat(self, ut_id: int) -> dict:
        a, be, ki = self._serpapi_elo(ut_id)
        kliens = self._r().kliens
        if kliens is None:
            return self._nem_elerheto("A járatkeresés kulcs nélkül nem érhető el. Használd a Ryanair vagy a Google Flights linket.")
        try:
            valasz, regi = kliens.jaratok(repter(a["varos"], a["ut"]["cel"]), be, ki, a["fo"])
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
    def _szallas_hely(self, a: Mapping) -> Optional[dict]:
        """A választott szállás koordinátája, ha ismert és a város közelében van."""
        v = a["varos"]
        sz = next((e for e in reversed(a["elemek"]) if e["tipus"] == "szallas" and e["rogzitett"]), None)
        try:
            h = json.loads(a["mk"].get(f"szallashely:{sz['id']}") or "") if sz else None
            return h if h and sp.tavolsag_km((v["lat"], v["lon"]), (h["lat"], h["lon"])) <= sp.MAX_TAVOLSAG_KM else None
        except (ValueError, KeyError, TypeError):
            return None

    def _cim_hely(self, cim: str, v: Mapping) -> Optional[tuple]:
        """Cím -> koordináta (Photon, gyorsítótárral); csak a cím és a város megy ki. Nincs találat: None."""
        r = self._r().lek.photon(cim, v["angol"], (v["lat"], v["lon"]))
        for f in (r.adat or {}).get("features") or []:
            try:
                lon, lat = (float(x) for x in f["geometry"]["coordinates"][:2])
            except (KeyError, TypeError, ValueError):
                continue
            if sp.tavolsag_km((v["lat"], v["lon"]), (lat, lon)) <= sp.MAX_TAVOLSAG_KM:
                return lat, lon
        return None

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
        # amit a napi tervező nem visz tovább: belépő, weboldal, telefon (név szerint)
        adatok = {l.nev: {k: x for k, x in (("belepo", (l.ar or "")[:120]), ("weboldal", _https(l.weboldal)),
                                            ("telefon", _telefon(l.telefon))) if x} for l in fest}
        return hy.hely_lista(fest, list(napok)), jelzesek, adatok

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

    def napok(self, ut_id: int, tempo: Optional[str] = None, megallo: Optional[int] = None) -> dict:
        a = self._ut_alap(ut_id, megallo)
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
        utolso_megallo = a.get("utolso", True)
        if not utolso_megallo:
            utolso -= timedelta(days=1)  # a továbbindulás napja a következő megállóé
        napok = [elso + timedelta(days=i) for i in range((utolso - elso).days + 1)]
        repulve_jon, repulve_megy = a.get("erk_mod", "repulo") == "repulo", a.get("haza_mod", "repulo") == "repulo"
        oe, vi = j.get("oe"), j.get("vi") if utolso_megallo else None
        erk_perc = _perc(oe) if oe and "T" in oe else None
        haza_perc = _perc(vi) if vi and "T" in vi else None
        hl, jelzesek, adatok = self._latnivalok(a, napok)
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
        szh = self._szallas_hely(a)
        if szh:  # a választott szállásról indul a nap
            kozep = napiterv.Hely("Szállás", 1, 3, "kulter", szh["lat"], szh["lon"])
        be = self._repteri_ut(v, elso, erk_perc + KISZALLAS, False) if erk_perc is not None and repulve_jon else None
        ki = None
        if haza_perc is not None and repulve_megy:
            becs = napiterv.gyalog_utido(napiterv.Hely("r", 1, 1, "kulter", v.get("rlat"), v.get("rlon")), kozep)[0]
            ki = self._repteri_ut(v, utolso, haza_perc - pontozas.INDULAS_ELOTT - becs, True)
        fixek = [napiterv.Fix(e["cim"], date.fromisoformat(e["kezdet"][:10]), _perc(e["kezdet"]), _perc(e["veg"]))
                 for e in a["elemek"] if e["tipus"] == "program" and e["rogzitett"]]
        nap_objektumok, etkezesek = [], []
        for i, d in enumerate(napok):
            kezd = 9 * 60
            veg = None
            if i == 0 and erk_perc is not None:
                kezd = napiterv._rács(erk_perc + (KISZALLAS + be[0] + CSOMAG_LE if be else pontozas.ERKEZES_UTAN if repulve_jon else CSOMAG_LE))
            elif i == 0 and a.get("be_szakasz"):
                kezd = 12 * 60  # az átutazás hossza ismeretlen: délutáni programmal számolunk
            if i == len(napok) - 1 and haza_perc is not None:
                veg = haza_perc - (pontozas.INDULAS_ELOTT if repulve_megy else FOLDI_RAHAGYAS) - (ki[0] if ki else 0)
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
            elemek, elozo = [], (kozep.lat, kozep.lon)
            sz = a.get("be_szakasz")
            if nt.datum == elso and sz and sz["mod"] != "repulo":
                elemek.append({"nev": f"Átutazás: {self.varos_nev(sz['honnan'])} → {self.varos_nev(sz['hova'])}", "tipus": "atutazas",
                               "kezd": sz["kezdet"][11:16] or None, "veg": oe[11:16] if oe else None})
            elif nt.datum == elso and oe:
                elemek.append({"nev": "Érkezés", "tipus": "erkezes", "kezd": oe[11:16] if "T" in oe else None, "veg": None})
                if be and erk_perc + KISZALLAS + be[0] < 24 * 60:
                    elemek.append({"nev": "Repülőtér → belváros", "tipus": "repter", "kezd": _hhmm(erk_perc + KISZALLAS), "veg": None,
                                   "perc": be[0], "leiras": be[1], "lat": v["rlat"], "lon": v["rlon"]})
            for e in nt.elemek:
                d: dict[str, Any] = {"nev": e.nev, "tipus": e.tipus, "kezd": _hhmm(e.kezd), "veg": _hhmm(e.veg), "perc": e.veg - e.kezd,
                                     "odaut": e.odaut, "odaut_perc": e.odaut_perc, "nyitva": e.nyitva, "ismeretlen_nyitva": e.ismeretlen_nyitva,
                                     "csuszas": e.csuszas, "sajat": e.tipus == "fix"}
                if e.tipus == "etkezes":
                    d["etel"] = self._jelolt(jelolt_lista, elozo)
                if e.nev in koord and koord[e.nev][0] is not None:
                    elozo = koord[e.nev]
                    d["lat"], d["lon"] = koord[e.nev]
                if e.tipus == "program":
                    d.update(adatok.get(e.nev) or {})
                if elemek and elemek[-1].get("veg") and d["kezd"] and (e.kezd - _perc_hhmm(elemek[-1]["veg"])) >= 75 and elemek[-1]["tipus"] != "erkezes":
                    elemek.append({"tipus": "szabad", "kezd": elemek[-1]["veg"], "veg": d["kezd"], "nev": "Szabad idő"})
                elemek.append(d)
            if nt.datum == utolso and ki and haza_perc - pontozas.INDULAS_ELOTT - ki[0] >= 0:
                elemek.append({"nev": "Indulj a repülőtérre", "tipus": "repter", "kezd": _hhmm(haza_perc - pontozas.INDULAS_ELOTT - ki[0]),
                               "veg": None, "perc": ki[0], "leiras": ki[1], "lat": v["rlat"], "lon": v["rlon"]})
            if nt.datum == utolso and vi:
                elemek.append({"nev": "Hazaút: a repülő indul" if repulve_megy else "Hazaút indul", "tipus": "indulas", "kezd": vi[11:16] if "T" in vi else None, "veg": None})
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
    def etel(self, ut_id: int, megallo: Optional[int] = None) -> dict:
        a = self._ut_alap(ut_id, megallo)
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
    def herceg(self, ut_id: int, megallo: Optional[int] = None) -> dict:
        a = self._ut_alap(ut_id, megallo)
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
        megallo = a.get("megallo")
        terv = self.napok(ut_id, megallo=megallo["id"] if megallo else None)
        ut = self._ut_vagy_404(ut_id)
        egesz = self._ut_egesz(ut_id)
        atutazas = next(({"honnan": self.varos_nev(e["honnan"]), "hova": self.varos_nev(e["hova"]), "mod": e["mod"], "kezd": e["kezdet"][11:16] or None,
                          "linkek": self._szakasz_linkek(e, egesz["fo"])} for e in egesz["elemek"]
                         if e["tipus"] == "utazas" and e["honnan"] and e["kezdet"][:10] == most.date().isoformat()), None)
        return {"id": ut_id, "zona": zona, "atutazas": atutazas, "megallo": megallo and megallo["id"], "varos": v and self.varos_nev(a["ut"]["cel"]), "most": most.strftime("%Y-%m-%dT%H:%M"),
                "ut_napja": bool(ut["kezdet"] and ut["veg"] and ut["kezdet"] <= most.date().isoformat() <= ut["veg"]),
                "terv": terv, "kartya": self._kartya((v or {}).get("cc")), "cim": ut["cim"], "felirat": CELIAC_DISCLAIMER}
