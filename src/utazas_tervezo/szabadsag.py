"""Szabadságtervező: mikor érdemes kivenni a szabadnapokat. Tiszta függvények, hálózat nélkül, determinisztikusan.

Időszak: egymást követő kivett munkanapok a körülöttük lévő összes szabad nappal (hétvége, ünnep) együtt.
Tömeg: országonként a régiók hány részében van iskolai szünet, ezek átlaga az adatot adó országokra.
"""

from __future__ import annotations

from bisect import bisect_left
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Mapping, Optional, Sequence

EGY = timedelta(days=1)

# -- súlyok. Az éves terv pontszáma egy útra:
#    100 * PIHENO * (összes nap - ALAP_HETVEGE) + 100 * UNNEP * (hétköznapra eső ünnepek) - TOMEG * tömeg% * összes nap
PIHENO = 1  # minden pihenőnap ér valamit: a maradék szabadnap a hosszabb utat nyújtja
ALAP_HETVEGE = 2  # egy hétvége amúgy is megvan; nélküle a sok péntekre kivett nap mindent kiszorítana
UNNEP = 2  # az ünnepet hasznosító (hídnapos) út sokat ér: kevés napból hosszú pihenés
TOMEG = 1  # 100%-os tömegnél egy pihenőnap teljes értéke elvész
ISMERETLEN_TOMEG = 35  # ha nincs elég adat: közepes körüli érték, se nem jutalom, se nem büntetés
HOSSZU_NAP = (9, 16)  # a hosszabb út összes napja
ROVID_NAP = (3, 5)  # a hosszú hétvége összes napja
SZUNET_UT_KOZT = 21  # legalább ennyi nap telik el két út között
MAX_KIVETT_TERVBEN = 14
# "kellemes idő": a hosszú út egésze ezekben a hónapokban; a homerseklet.json 101 városának átlagos nappali maximuma itt 18-29 fok, máskor 9-14
KELLEMES_HO = range(4, 11)

CSENDES_ALATT, TELE_TOL = 20, 50  # százalék
MIN_LEFEDETT = 0.5  # ennél kisebb lefedettségnél az ország "nincs adat"
MIN_ORSZAG = 3  # ennél kevesebb országból nem mondunk tömeget

# Német tartományok népessége (millió fő, kerekített): a nagy tartomány szünete több utazót jelent. Más országban a régiók egyenlők.
NEPESSEG = {"DE-NW": 18.0, "DE-BY": 13.4, "DE-BW": 11.3, "DE-NI": 8.1, "DE-HE": 6.4, "DE-RP": 4.2, "DE-SN": 4.1, "DE-BE": 3.8,
            "DE-SH": 3.0, "DE-BB": 2.6, "DE-ST": 2.2, "DE-TH": 2.1, "DE-HH": 1.9, "DE-MV": 1.6, "DE-SL": 1.0, "DE-HB": 0.7}


@dataclass(frozen=True)
class Naptar:
    ev: int
    elso: date
    utolso: date  # az év utáni első munkanap előtti nap
    unnepek: Mapping[date, str]
    ellenorizendo: frozenset  # bizonytalan ünnepek: munkanapnak számítanak, a felület jelzi
    munkanapra: frozenset  # áthelyezett munkanapok (hétvégén)
    pihenonapra: frozenset  # áthelyezett pihenőnapok

    def szabad(self, nap: date) -> bool:
        if nap in self.munkanapra:
            return False
        return nap.weekday() >= 5 or nap in self.unnepek or nap in self.pihenonapra

    def kivehetok(self, tol: date) -> list[date]:
        """Az év még el nem múlt munkanapjai."""
        nap, ki = max(tol, self.elso), []
        while nap.year <= self.ev:
            if not self.szabad(nap):
                ki.append(nap)
            nap += EGY
        return ki


def naptar(adat: Mapping) -> Naptar:
    ev = int(adat["ev"])
    biztos = {date.fromisoformat(u["nap"]): u["nev"] for u in adat["unnepek"] if u["allapot"] == "biztos"}
    bizonytalan = frozenset(date.fromisoformat(u["nap"]) for u in adat["unnepek"] if u["allapot"] != "biztos")
    at = adat.get("athelyezett") or {}
    munka = frozenset(date.fromisoformat(x) for x in at.get("munkanap", []))
    pihen = frozenset(date.fromisoformat(x) for x in at.get("pihenonap", []))
    n = Naptar(ev, date(ev, 1, 1), date(ev, 12, 31), biztos, bizonytalan, munka, pihen)
    veg = date(ev, 12, 31)
    while n.szabad(veg + EGY):
        veg += EGY
    return Naptar(ev, n.elso, veg, biztos, bizonytalan, munka, pihen)


@dataclass(frozen=True)
class Idoszak:
    kezdet: date
    veg: date
    kivett: tuple  # a kivett munkanapok

    @property
    def osszes(self) -> int:
        return (self.veg - self.kezdet).days + 1

    @property
    def szorzo(self) -> float:
        return self.osszes / len(self.kivett)


def idoszakok(n: Naptar, db: int, tol: date) -> list[Idoszak]:
    """Minden időszak pontosan `db` kivett nappal, a `tol` naptól (ami elmúlt, az nem része semminek)."""
    mn = n.kivehetok(tol)
    elso = max(tol, n.elso)
    ki = []
    for i in range(len(mn) - db + 1):
        kezdet = mn[i - 1] + EGY if i else elso
        veg = mn[i + db] - EGY if i + db < len(mn) else n.utolso
        ki.append(Idoszak(kezdet, veg, tuple(mn[i:i + db])))
    return ki


def hetkoznapi_unnepek(n: Naptar, p: Idoszak) -> list[str]:
    return [nev for nap, nev in sorted(n.unnepek.items()) if p.kezdet <= nap <= p.veg and nap.weekday() < 5]


def erdemes(n: Naptar, p: Idoszak) -> bool:
    """Nem triviális: hétköznapra eső ünnep is segít (a sima hétvégéhez toldott nap nem hídnap)."""
    return p.osszes - len(p.kivett) >= 2 and bool(hetkoznapi_unnepek(n, p))


def _fedi(a: Idoszak, b: Idoszak) -> bool:
    return a.kezdet <= b.veg and b.kezdet <= a.veg


def _hasonlo(a: Idoszak, b: Idoszak) -> bool:
    """Egymást fedő változatok, amelyek közül egyik sem legalább másfélszer hosszabb a másiknál."""
    return _fedi(a, b) and 2 * a.osszes < 3 * b.osszes and 2 * b.osszes < 3 * a.osszes


def szur_lefedes(rendezett: Sequence[Idoszak]) -> list[Idoszak]:
    """A sorrendben előrébb álló marad; a hozzá hasonló (lefedő) változat kimarad."""
    ki: list[Idoszak] = []
    for p in rendezett:
        if not any(_hasonlo(p, k) for k in ki):
            ki.append(p)
    return ki


class Tomeg:
    def __init__(self, adat: Mapping, orszagok: Optional[Sequence[str]] = None) -> None:
        forras = adat.get("orszagok", {})
        self.orszagok = tuple(orszagok if orszagok is not None else forras)
        self._regiok: dict[str, list] = {}
        for cc in self.orszagok:
            sorok = []
            for kod, idok in forras.get(cc, {}).items():
                iv = [(date.fromisoformat(a), date.fromisoformat(b)) for a, b in idok]
                if iv:  # a régióról a legutolsó ismert szünete végéig tudunk bármit
                    sorok.append((NEPESSEG.get(kod, 1.0), max(b for _, b in iv), iv))
            self._regiok[cc] = sorok
        self._gyors: dict[date, tuple] = {}

    def orszag(self, cc: str, nap: date) -> Optional[float]:
        """A szünetben lévő rész 0..1 között; None: nincs adat (nem nulla!)."""
        regiok = self._regiok.get(cc) or []
        ossz = sum(s for s, _, _ in regiok)
        ismert = [(s, iv) for s, ig, iv in regiok if nap <= ig]
        sulyok = sum(s for s, _ in ismert)
        if not ossz or sulyok < MIN_LEFEDETT * ossz:
            return None
        return sum(s for s, iv in ismert if any(a <= nap <= b for a, b in iv)) / sulyok

    def nap(self, nap: date) -> tuple[Optional[float], tuple]:
        """(0..100 vagy None, adat nélküli országok)."""
        x = self._gyors.get(nap)
        if x is None:
            ertekek, hianyzo = [], []
            for cc in self.orszagok:
                r = self.orszag(cc, nap)
                if r is None:
                    hianyzo.append(cc)
                else:
                    ertekek.append(r)
            x = self._gyors[nap] = (100 * sum(ertekek) / len(ertekek) if len(ertekek) >= MIN_ORSZAG else None, tuple(hianyzo))
        return x

    def idoszak(self, p: Idoszak) -> tuple[Optional[int], tuple]:
        """Az időszak napjainak átlaga; None, ha a napok többségére nincs adat. A második elem: amely országról
        az időszak napjainak legalább felében nem tudunk semmit."""
        napok = [self.nap(p.kezdet + i * EGY) for i in range(p.osszes)]
        ert = [v for v, _ in napok if v is not None]
        hiany = tuple(cc for cc in self.orszagok if 2 * sum(cc in h for _, h in napok) >= p.osszes)
        return (round(sum(ert) / len(ert)) if 2 * len(ert) > p.osszes else None), hiany


def fokozat(pct: Optional[int]) -> str:
    if pct is None:
        return "nincs adat"
    return "csendes" if pct < CSENDES_ALATT else "tele" if pct >= TELE_TOL else "közepes"


def legjobb(n: Naptar, t: Tomeg, tol: date, max_kivett: int = 10, db: int = 10) -> list[Idoszak]:
    """A legjobb hídnapos időszakok 1..`max_kivett` kivett napra: szorzó, majd hossz, majd kisebb tömeg, majd korábbi."""
    osszes = [p for k in range(1, max_kivett + 1) for p in idoszakok(n, k, tol) if erdemes(n, p)]

    def kulcs(p: Idoszak) -> tuple:
        pct = t.idoszak(p)[0]
        return (-p.szorzo, -p.osszes, ISMERETLEN_TOMEG if pct is None else pct, p.kezdet, p.veg)
    return szur_lefedes(sorted(osszes, key=kulcs))[:db]


def pont(p: Idoszak, pct: Optional[int], unnepek: int) -> int:
    pct = ISMERETLEN_TOMEG if pct is None else pct
    return 100 * (PIHENO * (p.osszes - ALAP_HETVEGE) + UNNEP * unnepek) - TOMEG * pct * p.osszes


def valaszt(jeloltek: Sequence[tuple], keret: int, hosszu: int) -> list[Idoszak]:
    """Dinamikus programozás. `jeloltek`: (időszak, pont, hosszú-e). Legfeljebb `keret` kivett nap, legfeljebb `hosszu`
    hosszabb út (amennyi belefér, annyi), az utak közt legalább SZUNET_UT_KOZT nap. Először a hosszú utak száma, utána a
    pontösszeg a legnagyobb; egyenlőségnél a korábbi út."""
    j = sorted(jeloltek, key=lambda x: (x[0].kezdet, x[0].veg, x[0].kivett))
    n = len(j)
    kov = []
    kezdetek = [x[0].kezdet for x in j]
    for p, _, _ in j:
        kov.append(bisect_left(kezdetek, p.veg + (SZUNET_UT_KOZT + 1) * EGY))
    # t[i][b][h] = (hosszú utak száma, pont) az i. jelölttől, b napos kerettel, még h hosszú út engedélyezett
    ures = [[(0, 0)] * (hosszu + 1) for _ in range(keret + 1)]
    t = [ures] * (n + 1)
    vesz = [None] * n
    for i in range(n - 1, -1, -1):
        p, ertek, h_e = j[i]
        k = len(p.kivett)
        sor = [list(r) for r in t[i + 1]]
        jel = [[False] * (hosszu + 1) for _ in range(keret + 1)]
        for b in range(k, keret + 1):
            for h in range(1 if h_e else 0, hosszu + 1):
                db, osszeg = t[kov[i]][b - k][h - h_e]
                uj = (db + h_e, osszeg + ertek)
                if uj >= sor[b][h] and (h_e or ertek > 0):
                    sor[b][h], jel[b][h] = uj, True
        t[i], vesz[i] = sor, jel
    ki, i, b, h = [], 0, keret, hosszu
    while i < n:
        p, _, h_e = j[i]
        if vesz[i][b][h]:
            ki.append(p)
            b, h, i = b - len(p.kivett), h - h_e, kov[i]
        else:
            i += 1
    return ki


def eves_terv(n: Naptar, t: Tomeg, tol: date, keret: int, hosszu: int, kellemes: bool = True) -> list[Idoszak]:
    """A hosszú hétvége csak hétköznapi ünnep mellé kerül: ünnep nélkül nem nyereség, a kimaradt nap szabadon marad.
    `kellemes`: a hosszabb út csak áprilistól októberig."""
    jeloltek = []
    for k in range(1, min(keret, MAX_KIVETT_TERVBEN) + 1):
        for p in idoszakok(n, k, tol):
            h_e = HOSSZU_NAP[0] <= p.osszes <= HOSSZU_NAP[1]
            unnepek = len(hetkoznapi_unnepek(n, p))
            if h_e and kellemes and not (p.kezdet.month in KELLEMES_HO and p.veg.month in KELLEMES_HO):
                continue
            if h_e or (unnepek and ROVID_NAP[0] <= p.osszes <= ROVID_NAP[1]):
                jeloltek.append((p, pont(p, t.idoszak(p)[0], unnepek), int(h_e)))
    return valaszt(jeloltek, keret, hosszu)
