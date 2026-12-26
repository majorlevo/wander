"""SQLite tároló: utas, út, megkötés, elem (utazás/szállás/program/étkezés), árelőzmény. Verziózott migráció, nincs DELETE.

A séma a `schema.sql` (1. verzió), az ajánlat-tár a `schema_2.sql` (2.), az óra nélküli ajánlat és a légitársaság a `schema_3.sql` (3.), a személyek gluténmentes és tempó mezője a `schema_4.sql` (4.), a megállók, az egyirányú árak és a kaland-napló a `schema_5.sql` (5.); a verziót a `PRAGMA user_version` őrzi. Új verzió: új elem a `MIGRACIOK` listában.
Ár mindig a lekérés idejével (`ar_ideje`); hiányzó adat None, nem becslés. Eltávolítás helyett `archivald`.
"""

from __future__ import annotations

import sqlite3
import threading
from datetime import datetime, timezone
from importlib import resources
from pathlib import Path
from typing import TYPE_CHECKING, Callable, Optional, Sequence

if TYPE_CHECKING:
    from .forras.ryanair import Ajanlat

TIPUSOK = ("utazas", "szallas", "program", "etkezes")
TABLAK = ("utas", "ut", "ut_utas", "megkotes", "elem", "megallo")
MIGRACIOK = ["schema.sql", "schema_2.sql", "schema_3.sql", "schema_4.sql", "schema_5.sql"]  # az i. elem hozza létre az (i+1). verziót
_MIGRAL_ZAR = threading.Lock()
# A megnyitott, de még el nem mentett út `archived_at` értéke: minden listázás (a Térképé is) kihagyja, és séma-változás sem kell.
ELONEZET = "elonezet"


def _most() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")


class Tarolo:
    def __init__(self, ut: "str | Path" = ":memory:", *, ora: Callable[[], str] = _most) -> None:
        if str(ut) != ":memory:":
            Path(ut).parent.mkdir(parents=True, exist_ok=True)
        self.ora = ora
        self.utvonal = str(ut)
        self.conn = sqlite3.connect(str(ut))
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.migral()

    def close(self) -> None:
        self.conn.close()

    # -- migráció ---------------------------------------------------------------
    def verzio(self) -> int:
        return int(self.conn.execute("PRAGMA user_version").fetchone()[0])

    def migral(self) -> int:
        """A hiányzó migrációk lefuttatása sorban; a későbbi (ismeretlen) verziót megtagadja."""
        with _MIGRAL_ZAR:   # friss adatkönyvtárnál a párhuzamos első kérések különben egymást zárják ki
            return self._migral()

    def _migral(self) -> int:
        akt = self.verzio()
        if akt > len(MIGRACIOK):
            raise RuntimeError(f"az adatbázis verziója ({akt}) újabb, mint amit ez a kód ismer ({len(MIGRACIOK)})")
        # A táblát újraépítő migráció (3.) idegen kulcs nélkül fut (a PRAGMA tranzakcióban hatástalan), különben az átnevezés
        # a gyermektábla hivatkozását is átírná; utána a kulcs-ellenőrzés visszakapcsol, és egy teljes ellenőrzés fut.
        if 0 < akt < len(MIGRACIOK) and self.utvonal != ":memory:":  # meglévő adat átalakítása előtt másolat
            self._mentes(akt)
        self.conn.execute("PRAGMA foreign_keys = OFF")
        try:
            for i in range(akt, len(MIGRACIOK)):
                sql = resources.files("utazas_tervezo").joinpath(MIGRACIOK[i]).read_text(encoding="utf-8")
                self.conn.executescript("BEGIN IMMEDIATE;\n" + sql + f"\nPRAGMA user_version = {i + 1};\nCOMMIT;")
            hibak = self.conn.execute("PRAGMA foreign_key_check").fetchall()
            if hibak:
                raise RuntimeError(f"a migráció után sérült idegen kulcsok: {len(hibak)}")
        finally:
            if self.conn.in_transaction:   # félbemaradt migráció ne hagyjon zárat
                self.conn.rollback()
            self.conn.execute("PRAGMA foreign_keys = ON")
        return self.verzio()

    def _mentes(self, verzio: int) -> None:
        cel = f"{self.utvonal}.v{verzio}-mentes"
        if Path(cel).exists():
            return
        masolat = sqlite3.connect(cel)
        try:
            self.conn.backup(masolat)
        finally:
            masolat.close()
        Path(cel).chmod(0o600)

    # -- megállók, szakaszok ------------------------------------------------------
    def megallo_hozzaad(self, ut_id: int, sorrend: int, cel: Optional[str], tol: Optional[str], ig: Optional[str],
                        nev: Optional[str] = None) -> int:
        """A `nev` a város magyar neve: ebből találja meg a Térkép a megállót."""
        return self._beszur("INSERT INTO megallo (ut_id, sorrend, cel, nev, tol, ig, created_at) VALUES (?,?,?,?,?,?,?)",
                            (ut_id, sorrend, cel, nev, tol, ig, self.ora()))

    def megallok(self, ut_id: int) -> list[dict]:
        return self._sorok("SELECT id, sorrend, cel, tol, ig FROM megallo WHERE ut_id = ? AND archived_at IS NULL ORDER BY sorrend, id", (ut_id,))

    def elem_allit(self, elem_id: int, **mezok) -> None:
        """A szakasz-mezők (megallo_id, honnan, hova, mod) és az időpontok beállítása."""
        jok = {k: v for k, v in mezok.items() if k in ("megallo_id", "honnan", "hova", "mod", "kezdet", "veg", "cim", "link")}
        if not jok:
            return
        with self.conn:
            self.conn.execute(f"UPDATE elem SET {', '.join(f'{k} = ?' for k in jok)} WHERE id = ?", (*jok.values(), elem_id))

    # -- egyirányú árak ------------------------------------------------------------
    def egyiranyu_ment(self, forras: str, sorok: Sequence[dict]) -> int:
        """Egy (forrás, honnan, hová, nap) ár a legutóbbi lekérésé marad."""
        with self.conn:
            for s in sorok:
                self.conn.execute(
                    "INSERT INTO egyiranyu (forras, honnan, hova, nap, indul, erkezik, ar, penznem, jarat, lekerve) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?) ON CONFLICT (forras, honnan, hova, nap) DO UPDATE SET "
                    "indul = excluded.indul, erkezik = excluded.erkezik, ar = excluded.ar, penznem = excluded.penznem, "
                    "jarat = excluded.jarat, lekerve = excluded.lekerve WHERE excluded.lekerve >= lekerve",
                    (forras, s["honnan"], s["hova"], s["indul"][:10], s["indul"], s.get("erkezik"), s.get("ar"),
                     s.get("penznem"), s.get("jarat"), s["lekerve"]))
        return len(sorok)

    def egyiranyu(self, tol: str, lekerve_tol: str = "") -> list[dict]:
        return self._sorok("SELECT forras, honnan, hova, nap, indul, erkezik, ar, penznem, jarat, lekerve FROM egyiranyu "
                           "WHERE nap >= ? AND lekerve >= ? ORDER BY indul, honnan, hova", (tol, lekerve_tol))

    # -- kaland-napló --------------------------------------------------------------
    def kaland_ment(self, kulcs: str, adat: str, ar_per_nap: int) -> Optional[int]:
        """Új ajánlat a naplóba; None, ha ugyanez a lánc már kiment egyszer."""
        with self.conn:
            c = self.conn.execute("INSERT OR IGNORE INTO kaland (kulcs, adat, ar_per_nap, kiadva) VALUES (?,?,?,?)",
                                  (kulcs, adat, ar_per_nap, self.ora()))
        return int(c.lastrowid) if c.rowcount else None

    def kaland_lista(self) -> list[dict]:
        return self._sorok("SELECT id, kulcs, adat, ar_per_nap, kiadva, allapot, ut_id, kartyan FROM kaland ORDER BY id")

    def kaland_allit(self, kaland_id: int, *, allapot: Optional[str] = None, ut_id: Optional[int] = None,
                     kartyan: Optional[str] = None) -> None:
        with self.conn:
            self.conn.execute("UPDATE kaland SET allapot = COALESCE(?, allapot), ut_id = COALESCE(?, ut_id), "
                              "kartyan = COALESCE(?, kartyan) WHERE id = ?", (allapot, ut_id, kartyan, kaland_id))

    # -- írás -------------------------------------------------------------------
    def _beszur(self, sql: str, args: tuple) -> int:
        with self.conn:
            return int(self.conn.execute(sql, args).lastrowid)

    def utas_hozzaad(self, nev: str, eletkor: Optional[int] = None, etkezes: Optional[str] = None,
                     megjegyzes: Optional[str] = None, *, gluten: Optional[bool] = None, tempo: Optional[str] = None) -> int:
        return self._beszur("INSERT INTO utas (nev, eletkor, etkezes, megjegyzes, created_at, gluten, tempo) VALUES (?,?,?,?,?,?,?)",
                            (nev, eletkor, etkezes, megjegyzes, self.ora(), None if gluten is None else int(gluten), tempo))

    def utas_gluten(self, utas_id: int, gluten: bool) -> None:
        with self.conn:
            self.conn.execute("UPDATE utas SET gluten = ? WHERE id = ?", (int(gluten), utas_id))

    def ut_letrehoz(self, cim: str, cel: Optional[str] = None, kezdet: Optional[str] = None,
                    veg: Optional[str] = None, *, megallo: bool = True) -> int:
        ut_id = self._beszur("INSERT INTO ut (cim, cel, kezdet, veg, created_at) VALUES (?,?,?,?,?)",
                             (cim, cel, kezdet, veg, self.ora()))
        if megallo:  # minden útnak legalább egy megállója van; körútnál a hívó adja őket
            self.megallo_hozzaad(ut_id, 1, cel, kezdet, veg)
        return ut_id

    def ut_elonezetbe(self, ut_id: int) -> None:
        with self.conn:
            self.conn.execute("UPDATE ut SET archived_at = ? WHERE id = ? AND archived_at IS NULL", (ELONEZET, ut_id))

    def ut_ment(self, ut_id: int) -> None:
        """Az előnézetből mentett út lesz; mentett vagy eltett úton nem változtat."""
        with self.conn:
            self.conn.execute("UPDATE ut SET archived_at = NULL WHERE id = ? AND archived_at = ?", (ut_id, ELONEZET))

    def ut_visszahoz(self, ut_id: int) -> None:
        with self.conn:
            self.conn.execute("UPDATE ut SET archived_at = NULL WHERE id = ?", (ut_id,))

    def elonezetek(self) -> list[dict]:
        return self._sorok("SELECT id, cim, cel, kezdet, veg FROM ut WHERE archived_at = ? ORDER BY id", (ELONEZET,))

    def eltett_utak(self) -> list[dict]:
        return self._sorok("SELECT id, cim, cel, kezdet, veg FROM ut WHERE archived_at IS NOT NULL AND archived_at != ? "
                           "ORDER BY kezdet, id", (ELONEZET,))

    def utas_az_uton(self, ut_id: int, utas_id: int) -> None:
        with self.conn:
            self.conn.execute("INSERT INTO ut_utas (ut_id, utas_id) VALUES (?,?) "
                              "ON CONFLICT (ut_id, utas_id) DO UPDATE SET archived_at = NULL", (ut_id, utas_id))

    def megkotes_hozzaad(self, ut_id: int, kulcs: str, ertek: Optional[str] = None, utas_id: Optional[int] = None) -> int:
        return self._beszur("INSERT INTO megkotes (ut_id, utas_id, kulcs, ertek, created_at) VALUES (?,?,?,?,?)",
                            (ut_id, utas_id, kulcs, ertek, self.ora()))

    def elem_hozzaad(self, ut_id: int, tipus: str, cim: str, *, kezdet: Optional[str] = None, veg: Optional[str] = None,
                     rogzitett: bool = False, ar: Optional[int] = None, ar_ideje: Optional[str] = None,
                     forras: Optional[str] = None, link: Optional[str] = None) -> int:
        """Ár csak a lekérés idejével adható (ar_ideje kötelező, ha van ar); különben ValueError."""
        if tipus not in TIPUSOK:
            raise ValueError(f"ismeretlen elemtípus: {tipus}")
        if ar is not None and not ar_ideje:
            raise ValueError("az ár a lekérés ideje nélkül nem tárolható (ar_ideje kell)")
        return self._beszur(
            "INSERT INTO elem (ut_id, tipus, cim, kezdet, veg, rogzitett, ar, ar_ideje, forras, link, created_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (ut_id, tipus, cim, kezdet, veg, int(rogzitett), ar, ar_ideje if ar is not None else None, forras, link, self.ora()))

    def rogzit(self, elem_id: int, rogzitett: bool = True) -> None:
        with self.conn:
            self.conn.execute("UPDATE elem SET rogzitett = ? WHERE id = ?", (int(rogzitett), elem_id))

    def ar_frissit(self, elem_id: int, ar: int, ar_ideje: str, forras: Optional[str] = None) -> None:
        """Új ár a lekérés idejével; a régi ár az árelőzménybe kerül (ha volt)."""
        if not ar_ideje:
            raise ValueError("az ár a lekérés ideje nélkül nem tárolható (ar_ideje kell)")
        with self.conn:
            reg = self.conn.execute("SELECT ar, ar_ideje, forras FROM elem WHERE id = ?", (elem_id,)).fetchone()
            if reg is None:
                raise KeyError(elem_id)
            if reg[0] is not None:
                self.conn.execute("INSERT INTO ar_elozmeny (elem_id, ar, ar_ideje, forras) VALUES (?,?,?,?)",
                                  (elem_id, reg[0], reg[1], reg[2]))
            self.conn.execute("UPDATE elem SET ar = ?, ar_ideje = ?, forras = COALESCE(?, forras) WHERE id = ?",
                              (ar, ar_ideje, forras, elem_id))

    def archivald(self, tabla: str, azonosito: "int | tuple[int, int]") -> None:
        """Törlés helyett: archived_at beállítása (ut_utas: (ut_id, utas_id))."""
        if tabla not in TABLAK:
            raise ValueError(f"ismeretlen tábla: {tabla}")
        with self.conn:
            if tabla == "ut_utas":
                self.conn.execute("UPDATE ut_utas SET archived_at = ? WHERE ut_id = ? AND utas_id = ?",
                                  (self.ora(), *azonosito))  # type: ignore[misc]
            else:
                self.conn.execute(f"UPDATE {tabla} SET archived_at = ? WHERE id = ?", (self.ora(), azonosito))

    # -- olvasás ----------------------------------------------------------------
    def elemek(self, ut_id: int, *, archivalt: bool = False) -> list[dict]:
        felt = "" if archivalt else " AND archived_at IS NULL"
        self.conn.row_factory = sqlite3.Row
        try:
            return [dict(r) for r in self.conn.execute(
                f"SELECT * FROM elem WHERE ut_id = ?{felt} ORDER BY kezdet, id", (ut_id,))]
        finally:
            self.conn.row_factory = None

    def ar_elozmeny(self, elem_id: int) -> list[tuple]:
        return self.conn.execute("SELECT ar, ar_ideje, forras FROM ar_elozmeny WHERE elem_id = ? ORDER BY id",
                                 (elem_id,)).fetchall()

    # -- ajánlat-tár --------------------------------------------------------------
    def ajanlat_ment(self, forras: str, honnan: str, ajanlatok: "Sequence[Ajanlat]") -> dict[str, int]:
        """Ajánlatok mentése (upsert a forrás+honnan+cél+oda+vissza kulcson). Újra látott ajánlatnál frissül az ár és az
        `utolso_latas`; ha az ár változott, a régi az `ajanlat_ar_elozmeny`-be kerül. A látás ideje az ajánlat `lekerve`
        mezője (a forrás lekérésének ideje): a gyorsítótárból jövő régi adat nem írhat felül újabbat, és nem vihet
        előre időt. Hiányzó (None) új ár nem írja felül az ismertet. Visszaad: {"uj", "frissult", "valtozott_ar"}."""
        szam = {"uj": 0, "frissult": 0, "valtozott_ar": 0}
        with self.conn:
            for a in ajanlatok:
                sor = self.conn.execute(
                    "SELECT id, ar, penznem, lekerve, elso_latas, utolso_latas FROM ajanlat "
                    "WHERE forras = ? AND honnan = ? AND cel = ? AND oi = ? AND vi = ?",
                    (forras, honnan, a.cel, a.oi, a.vi)).fetchone()
                if sor is None:
                    self.conn.execute(
                        "INSERT INTO ajanlat (forras, honnan, cel, varos, orszag, oi, oe, vi, ve, ar, penznem, jarat_oda, "
                        "jarat_vissza, lekerve, elso_latas, utolso_latas, legitarsasag) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (forras, honnan, a.cel, a.varos, a.orszag, a.oi, a.oe, a.vi, a.ve, a.ar, a.penznem,
                         a.jaratok[0], a.jaratok[1], a.lekerve, a.lekerve, a.lekerve, a.legitarsasag))
                    szam["uj"] += 1
                    continue
                aid, regi_ar, regi_pn, regi_lek, elso, utolso = sor
                elso, utolso = min(elso, a.lekerve), max(utolso, a.lekerve)
                if a.lekerve >= regi_lek and a.ar is not None:  # az új adat az újabb, és van ára
                    if regi_ar is not None and (regi_ar != a.ar or regi_pn != a.penznem):
                        self.conn.execute("INSERT INTO ajanlat_ar_elozmeny (ajanlat_id, ar, penznem, ar_ideje) VALUES (?,?,?,?)",
                                          (aid, regi_ar, regi_pn, regi_lek))
                        szam["valtozott_ar"] += 1
                    self.conn.execute(
                        "UPDATE ajanlat SET ar = ?, penznem = ?, lekerve = ?, oe = ?, ve = ?, varos = ?, orszag = ?, "
                        "jarat_oda = ?, jarat_vissza = ?, legitarsasag = COALESCE(?, legitarsasag), elso_latas = ?, utolso_latas = ? "
                        "WHERE id = ?",
                        (a.ar, a.penznem, a.lekerve, a.oe, a.ve, a.varos, a.orszag, a.jaratok[0], a.jaratok[1],
                         a.legitarsasag, elso, utolso, aid))
                else:
                    self.conn.execute("UPDATE ajanlat SET elso_latas = ?, utolso_latas = ? WHERE id = ?", (elso, utolso, aid))
                szam["frissult"] += 1
        return szam

    def ajanlat_ar_elozmeny(self, forras: str, honnan: str, cel: str, oi: str, vi: str) -> list[tuple]:
        """Egy ajánlat korábbi árai (ár, pénznem, mikori), időrendben."""
        return self.conn.execute(
            "SELECT h.ar, h.penznem, h.ar_ideje FROM ajanlat_ar_elozmeny h JOIN ajanlat a ON a.id = h.ajanlat_id "
            "WHERE a.forras = ? AND a.honnan = ? AND a.cel = ? AND a.oi = ? AND a.vi = ? ORDER BY h.id",
            (forras, honnan, cel, oi, vi)).fetchall()

    def ajanlatok(self, *, ma: "str | None" = None, tol: "str | None" = None, ig: "str | None" = None,
                  ejszaka: "tuple[int, int] | None" = None, max_ar: "int | None" = None, cel: "str | None" = None,
                  forras: "str | None" = None, honnan: "str | None" = None) -> "list[Ajanlat]":
        """Tárolt ajánlatok. `ma` (ÉÉÉÉ-HH-NN): az ennél korábban induló (elavult) nem jön vissza; `tol`/`ig`: az oda-indulás
        napja ebben az ablakban (zárt); `ejszaka`: (min, max); `max_ar`; `cel` (IATA). Az `Ajanlat.lekerve` mindig az ár
        ideje. Ár nélküli ajánlat `max_ar` szűrésnél kimarad. Sorrend: oda-indulás, cél, vissza-indulás."""
        from .forras.ryanair import Ajanlat
        felt, arg = [], []
        for ertek, sql in ((ma, "substr(oi,1,10) >= ?"), (tol, "substr(oi,1,10) >= ?"), (ig, "substr(oi,1,10) <= ?"),
                           (cel, "cel = ?"), (forras, "forras = ?"), (honnan, "honnan = ?")):
            if ertek is not None:
                felt.append(sql)
                arg.append(ertek)
        if max_ar is not None:
            felt.append("ar IS NOT NULL AND ar <= ?")
            arg.append(max_ar)
        if ejszaka is not None:
            felt.append("CAST(julianday(substr(vi,1,10)) - julianday(substr(oi,1,10)) AS INTEGER) BETWEEN ? AND ?")
            arg += [ejszaka[0], ejszaka[1]]
        sql = ("SELECT cel, varos, orszag, oi, oe, vi, ve, ar, penznem, jarat_oda, jarat_vissza, lekerve, legitarsasag FROM ajanlat"
               + (" WHERE " + " AND ".join(felt) if felt else "") + " ORDER BY oi, cel, vi")
        return [Ajanlat(c, v, o, oi, oe, vi, ve, ar, pn, (jo, jv), lek, lt)
                for c, v, o, oi, oe, vi, ve, ar, pn, jo, jv, lek, lt in self.conn.execute(sql, arg)]

    def ismert_celok(self, orszag: str, forras: str = "ryanair") -> set[str]:
        """Az országhoz tárolt ajánlatokból megismert úti célok (IATA): ezekhez mérjük az országos válasz teljességét."""
        return {c for (c,) in self.conn.execute("SELECT DISTINCT cel FROM ajanlat WHERE forras = ? AND orszag = ?",
                                                (forras, orszag.lower()))}

    # -- az app által használt olvasás és állapot ------------------------------------
    def _sorok(self, sql: str, args: tuple = ()) -> list[dict]:
        self.conn.row_factory = sqlite3.Row
        try:
            return [dict(r) for r in self.conn.execute(sql, args)]
        finally:
            self.conn.row_factory = None

    def utasok(self) -> list[dict]:
        """A nem archivált mentett személyek (azonosító szerint)."""
        return self._sorok("SELECT id, nev, eletkor, gluten, tempo FROM utas WHERE archived_at IS NULL ORDER BY id")

    def utas(self, utas_id: int) -> Optional[dict]:
        s = self._sorok("SELECT id, nev, eletkor, gluten, tempo FROM utas WHERE id = ? AND archived_at IS NULL", (utas_id,))
        return s[0] if s else None

    def ut(self, ut_id: int) -> Optional[dict]:
        """Mentett vagy előnézeti út (`elonezet` mező); eltett út None."""
        s = self._sorok("SELECT id, cim, cel, kezdet, veg, created_at, archived_at IS NOT NULL AS elonezet FROM ut "
                        "WHERE id = ? AND (archived_at IS NULL OR archived_at = ?)", (ut_id, ELONEZET))
        return s[0] if s else None

    def utak(self) -> list[dict]:
        return self._sorok("SELECT id, cim, cel, kezdet, veg, created_at FROM ut WHERE archived_at IS NULL ORDER BY kezdet, id")

    def ut_utasai(self, ut_id: int) -> list[int]:
        return [r["utas_id"] for r in self._sorok(
            "SELECT uu.utas_id FROM ut_utas uu JOIN utas u ON u.id = uu.utas_id "
            "WHERE uu.ut_id = ? AND uu.archived_at IS NULL AND u.archived_at IS NULL ORDER BY uu.utas_id", (ut_id,))]

    def utasok_beallit(self, ut_id: int, utas_idk: Sequence[int]) -> None:
        """Az út utasainak teljes cseréje: aki kimarad, archivált (nem törlődik); aki visszakerül, újra aktív."""
        kell = set(utas_idk)
        for regi in set(self.ut_utasai(ut_id)) - kell:
            self.archivald("ut_utas", (ut_id, regi))
        for uj in sorted(kell):
            self.utas_az_uton(ut_id, uj)

    def megkotes_allit(self, ut_id: int, kulcs: str, ertek: Optional[str]) -> None:
        """Kulcs-érték állapot az úthoz: a kulcs korábbi aktív sorai archiválódnak, az új érték új sor (az előzmény megmarad).
        `ertek` None: csak archiválás (a kulcs megszűnik)."""
        most = self.ora()
        with self.conn:
            self.conn.execute("UPDATE megkotes SET archived_at = ? WHERE ut_id = ? AND kulcs = ? AND archived_at IS NULL",
                              (most, ut_id, kulcs))
            if ertek is not None:
                self.conn.execute("INSERT INTO megkotes (ut_id, utas_id, kulcs, ertek, created_at) VALUES (?,?,?,?,?)",
                                  (ut_id, None, kulcs, ertek, most))

    def megkotesek(self, ut_id: int) -> dict[str, str]:
        """Az út aktív kulcs-érték állapota."""
        return {r["kulcs"]: r["ertek"] for r in self._sorok(
            "SELECT kulcs, ertek FROM megkotes WHERE ut_id = ? AND archived_at IS NULL AND ertek IS NOT NULL ORDER BY id", (ut_id,))}
