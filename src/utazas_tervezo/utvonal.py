"""Ajtótól ajtóig: menetidők, „innen még elérhető”, repülő nélkül, és a módok összevetése egy célvárosra.

  - a menetidő „jellemző menetidő”: egy átlagos szerda 12 órás ablakának leggyorsabb útja a Transitous szerint; a saját
    `menetido.sqlite` fájlban 30 napig friss, hibánál a régi adat a dátumával marad (nincs DELETE);
  - a város–reptér és a reptér–város menetidőt egyformának vesszük (egy lekérés);
  - a földi szakasz ára ismeretlen: nem becsüljük, és nem számoljuk nullának;
  - hiányzó rész: None, nem becslés;
  - külső kérésbe csak két koordináta és egy időpont kerül; a „Budapest” egy semleges belvárosi pont (Deák tér).
A modul maga nem nyit hálózatot: a `home_common` Fetchert a hívó adja.
"""

from __future__ import annotations

import re
import sqlite3
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Mapping, Optional, Sequence
from zoneinfo import ZoneInfo

from home_common.fetch import FetchError, QuotaExceeded, format_ts, utc_now

from . import pontozas
from .forras import kozlekedes as koz
from .forras.serpapi import tavolsag_km

BELVAROS = (47.4975, 19.0545)  # Budapest, Deák Ferenc tér
BUD = (47.4394, 19.2618)
BUDAPEST = "Europe/Budapest"
BP, BUDREP = "bp", "rep:BUD"

REPTER_ELOTTE = 120  # perc: ennyivel a repülő indulása előtt a reptéren
REPTER_UTAN = 30  # perc: leszállástól a reptér kijáratáig
TOVABB_KM, TOVABB_MAX_PERC = 220, 200  # „innen még”: légvonalban előszűrve, legfeljebb kb. 3 óra
FOLDI_KM, FOLDI_MAX_PERC = 700, 570  # repülő nélkül: legfeljebb kb. 9 óra
FOLDI_INDUL, FOLDI_HAZAER = 8, 22  # a vonatos változat órái: indulás otthonról, hazaérés (budapesti idő)
KESON_TOL, KESON_IG = 21, 4  # ilyen érkezésnél az utolsó járat kérdéses
VARAKOZAS_MAX = 120  # perc: ha az érkezés után ennyin belül indul jármű, még el lehet jutni a városba

ERVENYES_NAP = 30
TARTALEK = 100  # a gyűjtés ennyi napi kérést mindig meghagy a felületnek
KATTINTAS_MAX, KATTINTAS_MP = 4, 12.0  # egy kattintás legfeljebb ennyi kérés, és ennyi idő után nem indít újat
ELORE_NAP = 14
EGYMAS_UTANI_HIBA = 3
ADATFAJL = "menetido.sqlite"


# ---------------------------------------------------------------------------
# városok és pontok
# ---------------------------------------------------------------------------
def rovid_nev(nev: str) -> str:
    return re.sub(r"\s*\(.*\)$", "", nev)


class Terkep:
    """A `varosok.json` városai: az azonos központú repterek (pl. FCO, CIA) egy város, a kódja az első IATA."""

    def __init__(self, varosok: Mapping[str, Mapping]) -> None:
        self.varosok = varosok
        elso: dict[tuple, str] = {}
        self.varos_kod = {k: elso.setdefault((v["lat"], v["lon"]), k) for k, v in sorted(varosok.items())}

    def nev(self, iata: str) -> str:
        return rovid_nev(self.varosok[iata]["nev"])

    def repterek(self, kod: str) -> list[str]:
        return [k for k, v in self.varos_kod.items() if v == kod]

    def pont(self, kulcs: str) -> tuple:
        if kulcs == BP:
            return BELVAROS
        if kulcs == BUDREP:
            return BUD
        fajta, iata = kulcs.split(":")
        v = self.varosok[iata]
        return (v["rlat"], v["rlon"]) if fajta == "rep" else (v["lat"], v["lon"])

    def tovabb(self, iata: str) -> list[str]:
        """Az érkezési reptérről szóba jövő MÁSIK városok (légvonalban), közelség szerint."""
        v = self.varosok.get(iata)
        if not v or v.get("rlat") is None:
            return []
        innen = (v["rlat"], v["rlon"])
        jok = [(tavolsag_km(innen, self.pont(f"kp:{c}")), c) for c in set(self.varos_kod.values()) if c != self.varos_kod[iata]]
        return [c for t, c in sorted(jok) if t <= TOVABB_KM]

    def ide_repterek(self, kod: str) -> list[str]:
        """Más városok repterei, ahonnan a `kod` város földön elérhető lehet."""
        return sorted(k for k in self.varosok if self.varos_kod[k] != kod and kod in self.tovabb(k))

    def foldi_celok(self) -> list[str]:
        jok = [(tavolsag_km(BELVAROS, self.pont(f"kp:{c}")), c) for c in set(self.varos_kod.values())]
        return [c for t, c in sorted(jok) if t <= FOLDI_KM]


def par(a: str, b: str) -> str:
    return f"{a}>{b}"


HAZAI = par(BP, BUDREP)


def erkezo(terkep: Terkep, iata: str, kod: Optional[str] = None) -> str:
    """Az `iata` reptérről a `kod` város központjába (alap: a saját városa)."""
    return par(f"rep:{iata}", f"kp:{kod or terkep.varos_kod[iata]}")


def foldi(kod: str) -> str:
    return par(BP, f"kp:{kod}")


def fontossagi_lista(terkep: Terkep, ajanlatok: Sequence) -> list[str]:
    """A gyűjtendő párok, a legfontosabbal kezdve: haza–BUD, reptér–város az ajánlatos célokra, vonattal elérhető
    városok, végül a „továbbutazás” párjai. Cél-sorrend: több ajánlat, majd olcsóbb."""
    db: dict[str, list] = {}
    for a in ajanlatok:
        if a.cel in terkep.varosok:
            d = db.setdefault(a.cel, [0, 10 ** 9])
            d[0], d[1] = d[0] + 1, min(d[1], a.ar if a.ar is not None else 10 ** 9)
    celok = sorted(db, key=lambda c: (-db[c][0], db[c][1], c))
    ki = [HAZAI] + [erkezo(terkep, c) for c in celok] + [foldi(k) for k in terkep.foldi_celok()]
    ki += [erkezo(terkep, c, k) for c in celok for k in terkep.tovabb(c)]
    return list(dict.fromkeys(ki))


# ---------------------------------------------------------------------------
# tárolás
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Menet:
    perc: Optional[int]  # None: a menetrendben nem találtunk utat
    leiras: str
    lekerve: str  # az adat ideje
    probalva: str  # az utolsó sikeres kérdezés ideje


class Menetidok:
    def __init__(self, fajl: "str | Path", *, ora: Callable[[], datetime] = utc_now) -> None:
        Path(fajl).parent.mkdir(parents=True, exist_ok=True)
        self.ora = ora
        self.conn = sqlite3.connect(str(fajl), timeout=10)
        with self.conn:
            self.conn.execute("CREATE TABLE IF NOT EXISTS menetido (kulcs TEXT PRIMARY KEY, perc INTEGER, leiras TEXT NOT NULL, "
                              "lekerve TEXT NOT NULL, probalva TEXT NOT NULL)")

    def close(self) -> None:
        self.conn.close()

    def mind(self) -> dict[str, Menet]:
        return {r[0]: Menet(*r[1:]) for r in self.conn.execute("SELECT kulcs, perc, leiras, lekerve, probalva FROM menetido")}

    def ment(self, kulcs: str, perc: Optional[int], leiras: str) -> None:
        """Üres válasz (`perc` None) a meglévő menetidőt nem írja felül, csak a kérdezés idejét jegyzi."""
        most = format_ts(self.ora())
        with self.conn:
            self.conn.execute(
                "INSERT INTO menetido (kulcs, perc, leiras, lekerve, probalva) VALUES (?,?,?,?,?) ON CONFLICT(kulcs) DO UPDATE SET "
                "perc = COALESCE(excluded.perc, perc), leiras = CASE WHEN excluded.perc IS NULL THEN leiras ELSE excluded.leiras END, "
                "lekerve = CASE WHEN excluded.perc IS NULL AND perc IS NOT NULL THEN lekerve ELSE excluded.lekerve END, "
                "probalva = excluded.probalva", (kulcs, perc, leiras, most, most))

    def lejart(self, m: Optional[Menet]) -> bool:
        return m is None or m.probalva < format_ts(self.ora() - timedelta(days=ERVENYES_NAP))


# ---------------------------------------------------------------------------
# lekérés
# ---------------------------------------------------------------------------
def jellemzo_idopont(ma: date) -> datetime:
    """Az első szerda legalább két héttel előre, 08:00 budapesti idő."""
    d = ma + timedelta(days=ELORE_NAP)
    d += timedelta(days=(2 - d.weekday()) % 7)
    return datetime(d.year, d.month, d.day, 8, tzinfo=ZoneInfo(BUDAPEST))


def _kerdez(fetcher: Any, terkep: Terkep, kulcs: str, kero: datetime) -> Mapping:
    a, b = kulcs.split("@")[0].split(">")
    params = koz.jellemzo_params(*terkep.pont(a), *terkep.pont(b), kero)
    valasz = fetcher.get(koz.ALAP_URL, koz.FORRAS_ID, params).json()
    if not isinstance(valasz, Mapping) or not isinstance(valasz.get("itineraries"), list):
        raise ValueError("váratlan válasz")
    return valasz


def lekerdez(fetcher: Any, tar: Menetidok, terkep: Terkep, kulcs: str, ma: date) -> None:
    """Egy pár jellemző menetideje a tárba. Hiba: FetchError vagy ValueError, a tár változatlan."""
    ut = koz.leggyorsabb(_kerdez(fetcher, terkep, kulcs, jellemzo_idopont(ma)))
    tar.ment(kulcs, *(ut or (None, "")))


def gyujt(fetcher: Any, tar: Menetidok, terkep: Terkep, parok: Sequence[str], ma: date, max_db: int) -> tuple:
    """A hiányzó, majd a lejárt párok, legfeljebb `max_db` kérés. (sikeres db, hátralévő db, hibaszöveg vagy None).
    Egy-egy hibás párt átlép (különben egy tartósan rossz pár minden nap elakasztaná a sort); elfogyott vagy leállított
    keretnél azonnal, `EGYMAS_UTANI_HIBA` egymást követő hibánál megáll."""
    van = tar.mind()
    kell = [k for k in parok if k not in van] + [k for k in parok if k in van and tar.lejart(van[k])]
    db, hibak, gond = 0, 0, None
    for kulcs in kell[:max(0, max_db)]:
        try:
            lekerdez(fetcher, tar, terkep, kulcs, ma)
        except (FetchError, ValueError, KeyError, TypeError, AttributeError) as exc:
            hibak, gond = hibak + 1, str(exc) if isinstance(exc, FetchError) else type(exc).__name__
            if hibak >= EGYMAS_UTANI_HIBA or isinstance(exc, QuotaExceeded):
                return db, len(kell) - db, gond
            continue
        db, hibak = db + 1, 0
    return db, len(kell) - db, None if db else gond


def keso_kulcs(kulcs: str, erkezes: str) -> str:
    return f"{kulcs}@{erkezes[:13]}"


def keson(ido: Optional[str]) -> bool:
    """Helyi `...THH:PP` érkezés: este 9 után vagy hajnali 4 előtt."""
    return bool(ido and "T" in ido and not KESON_IG <= int(ido[11:13]) < KESON_TOL)


def kattintas(fetcher: Any, tar: Menetidok, terkep: Terkep, parok: Sequence[str], ma: date,
              keso: Sequence[tuple] = (), *, ora: Callable[[], float] = time.monotonic) -> Optional[str]:
    """A felület egy kattintása: a hiányzó (majd lejárt) párokból legfeljebb `KATTINTAS_MAX`, időkorláttal; ha marad hely,
    a `keso` (kulcs, helyi érkezés, zóna) esetekre konkrét időpontos kérés. Hibaszöveg vagy None."""
    van, kezd, db = tar.mind(), ora(), 0
    kell = [k for k in parok if k not in van] + [k for k in parok if k in van and tar.lejart(van[k])]
    esti = [x for x in keso if tar.lejart(van.get(keso_kulcs(x[0], x[1])))]
    for kulcs, erkezes, zona in [(k, None, None) for k in kell] + esti:
        if db >= KATTINTAS_MAX or ora() - kezd >= KATTINTAS_MP:
            break
        db += 1
        try:
            if erkezes is None:
                lekerdez(fetcher, tar, terkep, kulcs, ma)
            else:
                kero = datetime.fromisoformat(erkezes).replace(tzinfo=ZoneInfo(zona)) + timedelta(minutes=REPTER_UTAN)
                ind = koz.elso_indulas(_kerdez(fetcher, terkep, kulcs, kero))
                jo = ind is not None and (ind - kero).total_seconds() <= VARAKOZAS_MAX * 60
                tar.ment(keso_kulcs(kulcs, erkezes), round((ind - kero).total_seconds() / 60) if jo else None,
                         ind.astimezone(ZoneInfo(zona)).strftime("%H:%M") if jo else "")
        except QuotaExceeded:
            return "A mai menetrend-keret elfogyott."
        except (FetchError, ValueError, KeyError, TypeError, AttributeError):
            return "A menetrend most nem érhető el."
    return None


# ---------------------------------------------------------------------------
# ajtótól ajtóig
# ---------------------------------------------------------------------------
def repules_perc(indul: Optional[str], honnan: str, erkezik: Optional[str], hova: str) -> Optional[int]:
    """A repülés hossza a két helyi időből és zónából; hiányzó óra vagy hihetetlen érték: None."""
    if not (indul and erkezik and "T" in indul and "T" in erkezik):
        return None
    a = datetime.fromisoformat(indul).replace(tzinfo=ZoneInfo(honnan))
    b = datetime.fromisoformat(erkezik).replace(tzinfo=ZoneInfo(hova))
    perc = round((b.timestamp() - a.timestamp()) / 60)
    return perc if 0 < perc < 24 * 60 else None


def ajtotol_ajtoig(a: Any, zona: str, hazai: Optional[int], foldi_perc: Optional[int]) -> tuple:
    """(oda, vissza) percben egy ajánlatra; ha valamelyik rész ismeretlen, az az irány None."""
    def egesz(rep: Optional[int]) -> Optional[int]:
        if None in (rep, hazai, foldi_perc):
            return None
        return hazai + REPTER_ELOTTE + rep + REPTER_UTAN + foldi_perc
    return (egesz(repules_perc(a.oi, BUDAPEST, a.oe, zona)), egesz(repules_perc(a.vi, zona, a.ve, BUDAPEST)))


def _perc_of(van: Mapping[str, Menet], kulcs: str, max_perc: Optional[int] = None) -> Optional[int]:
    m = van.get(kulcs)
    if m is None or m.perc is None or (max_perc is not None and m.perc > max_perc):
        return None
    return m.perc


def innen_meg(terkep: Terkep, van: Mapping[str, Menet], iata: str) -> list[dict]:
    ki = []
    for kod in terkep.tovabb(iata):
        p = _perc_of(van, erkezo(terkep, iata, kod), TOVABB_MAX_PERC)
        if p is not None:
            ki.append({"iata": kod, "varos": terkep.nev(kod), "perc": p})
    return sorted(ki, key=lambda x: (x["perc"], x["varos"]))


def foldon(terkep: Terkep, van: Mapping[str, Menet]) -> list[dict]:
    """A repülő nélkül elérhető városok, menetidő szerint."""
    ki = []
    for kod in terkep.foldi_celok():
        p = _perc_of(van, foldi(kod), FOLDI_MAX_PERC)
        if p is not None:
            m = van[foldi(kod)]
            ki.append({"iata": kod, "varos": terkep.nev(kod), "perc": p, "leiras": m.leiras, "lekerve": m.lekerve})
    return sorted(ki, key=lambda x: (x["perc"], x["varos"]))


def kartya(terkep: Terkep, van: Mapping[str, Menet], a: Any) -> Optional[dict]:
    """Az ajánlatkártya sora, csak tárolt adatból; None, ha nincs mit mondani."""
    v = terkep.varosok.get(a.cel)
    if not v:
        return None
    oda, vissza = ajtotol_ajtoig(a, v["zona"], _perc_of(van, HAZAI), _perc_of(van, erkezo(terkep, a.cel)))
    tovabb = innen_meg(terkep, van, a.cel)[:2]
    if oda is None and vissza is None and not tovabb:
        return None
    return {"oda": oda, "vissza": vissza, "tovabb": tovabb, "keso": keson(a.oe)}


# ---------------------------------------------------------------------------
# a módok egymás mellett
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Valtozat:
    mod: str  # repulo | repulo_fold | fold
    ido: Optional[int]  # oda + vissza, perc
    ar: int  # az ár ISMERT része, Ft/fő oda-vissza (csak földi útnál 0)
    hiany: Optional[str]  # az ismeretlen árú rész azonosítója; None: nincs ilyen
    ora: Optional[float]  # 8–22 közti óra a városban
    ejszaka: Optional[int]
    adat: Optional[Mapping] = None


def _jobb_vagy_egyenlo(a: Valtozat, b: Valtozat) -> bool:
    """`b` semmiben sem jobb `a`-nál. Ami nem összevethető (ismeretlen idő vagy óra, más hosszú út, ismeretlen ár), az nem
    zár ki. Ár: az ismeretlen rész csak drágíthat, ezért `a` akkor sem drágább, ha neki nincs ismeretlen része (vagy
    ugyanaz, mint `b`-é), és az ismert ára nem nagyobb. Ismeretlen árú változat mást nem győz le."""
    if None in (a.ido, b.ido, a.ora, b.ora) or a.ejszaka != b.ejszaka:
        return False
    return a.ido <= b.ido and a.ora >= b.ora and a.hiany in (None, b.hiany) and a.ar <= b.ar


def pareto(valtozatok: Sequence[Valtozat]) -> list[Valtozat]:
    """Kiesik, amelyiknél van nem rosszabb és valamiben jobb; a teljesen egyformákból az első marad."""
    def kiesik(i: int, b: Valtozat) -> bool:
        return any(j != i and _jobb_vagy_egyenlo(a, b) and (not _jobb_vagy_egyenlo(b, a) or j < i)
                   for j, a in enumerate(valtozatok))
    return [b for i, b in enumerate(valtozatok) if not kiesik(i, b)]


def _varosi_ora(erkezes: datetime, indulas: datetime) -> float:
    """8–22 óra közti órák a városba érkezéstől a városból indulásig (helyi idő)."""
    if indulas <= erkezes:
        return 0.0
    return pontozas.hasznos_ora((erkezes - timedelta(minutes=pontozas.ERKEZES_UTAN)).isoformat(),
                                (indulas + timedelta(minutes=pontozas.INDULAS_ELOTT)).isoformat())


def _nap(szoveg: str) -> tuple:
    return szoveg[:10]


def valaszt_ajanlatot(ajanlatok: Sequence, minta: Any = None) -> Any:
    """Egy reptér ajánlatai közül: a mintával azonos hosszú, lehetőleg azonos napú, órát is tartalmazó, legolcsóbb."""
    def kulcs(a: Any) -> tuple:
        mas = (False, False) if minta is None else (a.ejszaka != minta.ejszaka, (_nap(a.oi), _nap(a.vi)) != (_nap(minta.oi), _nap(minta.vi)))
        return (*mas, not a.van_ora, a.ar, a.oi)
    return min((a for a in ajanlatok if a.ar is not None), key=kulcs, default=None)


def valtozatok(terkep: Terkep, van: Mapping[str, Menet], kod: str, ajanlatok: Sequence) -> list[Valtozat]:
    """Minden mód a `kod` városba: közvetlen repülő, repülő közeli városba + vonat/busz, csak vonat/busz."""
    repterenkent: dict[str, list] = {}
    for a in ajanlatok:
        repterenkent.setdefault(a.cel, []).append(a)
    kozvetlen = [k for k in terkep.repterek(kod) if k in repterenkent]
    kerulo = [k for k in terkep.ide_repterek(kod) if k in repterenkent]
    minta = valaszt_ajanlatot([a for k in (kozvetlen or kerulo) for a in repterenkent[k]])
    zona = terkep.varosok[kod]["zona"]
    hazai = _perc_of(van, HAZAI)
    ki = []
    for mod, lista in (("repulo", kozvetlen), ("repulo_fold", kerulo)):
        for iata in lista:
            kulcs = erkezo(terkep, iata, kod)
            perc = _perc_of(van, kulcs, TOVABB_MAX_PERC if mod == "repulo_fold" else None)
            if mod == "repulo_fold" and perc is None:
                continue
            a = valaszt_ajanlatot(repterenkent[iata], minta)
            if a is None:
                continue
            rz = terkep.varosok[iata]["zona"]
            oda, vissza = ajtotol_ajtoig(a, rz, hazai, perc)
            ora = None
            if perc is not None and a.van_ora:
                erk = datetime.fromisoformat(a.oe) + timedelta(minutes=REPTER_UTAN + perc)
                ind = datetime.fromisoformat(a.vi) - timedelta(minutes=REPTER_ELOTTE + perc)
                ora = _varosi_ora(erk, ind)
            esti = van.get(keso_kulcs(kulcs, a.oe)) if keson(a.oe) else None
            m = van.get(kulcs)
            ki.append(Valtozat(mod, None if None in (oda, vissza) else oda + vissza, a.ar,
                               None if mod == "repulo" else kulcs, ora, a.ejszaka, {
                                   "iata": iata, "repter_varos": terkep.nev(iata), "oda": oda, "vissza": vissza, "oi": a.oi,
                                   "vi": a.vi, "lekerve": a.lekerve, "foldi_perc": perc,
                                   "foldi_leiras": m.leiras if m and perc is not None else None,
                                   "menetido_lekerve": m.lekerve if m and perc is not None else None, "keso": keson(a.oe),
                                   "utolso_indul": esti.leiras if esti and esti.perc is not None else None}))
    perc = _perc_of(van, foldi(kod), FOLDI_MAX_PERC)
    if perc is not None and kod in terkep.foldi_celok():
        ora = erk = None
        if minta is not None:
            bp, hely = ZoneInfo(BUDAPEST), ZoneInfo(zona)
            be, haza = date.fromisoformat(minta.oi[:10]), date.fromisoformat(minta.vi[:10])
            erk = (datetime(be.year, be.month, be.day, FOLDI_INDUL, tzinfo=bp) + timedelta(minutes=perc)).astimezone(hely)
            ind = (datetime(haza.year, haza.month, haza.day, FOLDI_HAZAER, tzinfo=bp) - timedelta(minutes=perc)).astimezone(hely)
            ora = _varosi_ora(erk.replace(tzinfo=None), ind.replace(tzinfo=None))
        m = van[foldi(kod)]
        ki.append(Valtozat("fold", 2 * perc, 0, foldi(kod), ora, minta.ejszaka if minta else None, {
            "oda": perc, "vissza": perc, "oi": minta.oi[:10] if minta else None, "vi": minta.vi[:10] if minta else None,
            "foldi_perc": perc, "foldi_leiras": m.leiras, "menetido_lekerve": m.lekerve,
            "keso": bool(erk and keson(erk.strftime("%Y-%m-%dT%H:%M")))}))
    return ki


def hianyzo_parok(terkep: Terkep, kod: str, ajanlatok: Sequence) -> list[str]:
    """A `kod` város összevetéséhez kellő párok, fontossági sorrendben."""
    van_aj = {a.cel for a in ajanlatok}
    kozvetlen = [k for k in terkep.repterek(kod) if k in van_aj]
    ki = [HAZAI] + [erkezo(terkep, k, kod) for k in kozvetlen]
    if kod in terkep.foldi_celok():
        ki.append(foldi(kod))
    return ki + [erkezo(terkep, k, kod) for k in terkep.ide_repterek(kod) if k in van_aj]
