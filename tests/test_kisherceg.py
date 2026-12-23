"""Kis herceg-modul tesztek: katalógus (kitalált minta), város-párosítás, birtoklás, rangsor, ISBN, Photon-boltok, kérés-építő."""
import json
import os
import re
import sys
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from utazas_tervezo import kisherceg as kh  # noqa: E402
from utazas_tervezo.napiterv import Nap, tervez  # noqa: E402

FIX = ROOT / "tests" / "fixtures"
MINTA = FIX / "kisherceg-minta.json"


def foto(nev):
    return json.loads((FIX / nev).read_text(encoding="utf-8"))


class KatalogusTest(unittest.TestCase):
    def test_unset_or_missing_env_gives_empty_not_error(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop(kh.KATALOGUS_ENV, None)
            self.assertEqual(kh.katalogus_betolt(), [])
            self.assertEqual(kh.varos_valtozatok("GDN"), [])
        with mock.patch.dict(os.environ, {kh.KATALOGUS_ENV: "/nincs/ilyen/fajl.json"}):
            self.assertEqual(kh.katalogus_betolt(), [])
            self.assertEqual(kh.varos_valtozatok("GDN"), [])

    def test_bad_file_gives_empty(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            for tartalom in ("nem json", '{"a": 1}', '[1, "x", {"language_name": 3}]'):
                p = Path(d) / "k.json"
                p.write_text(tartalom, encoding="utf-8")
                self.assertEqual(kh.katalogus_betolt(p), [])

    def test_env_path_is_used(self):
        with mock.patch.dict(os.environ, {kh.KATALOGUS_ENV: str(MINTA)}):
            self.assertEqual(len(kh.katalogus_betolt()), 5)
            self.assertEqual([v["katalogus_nev"] for v in kh.varos_valtozatok("GDN")], ["Kashubian"])

    def test_sample_is_small_and_invented(self):
        self.assertLessEqual(len(json.loads(MINTA.read_text(encoding="utf-8"))), 10)


class VarosTest(unittest.TestCase):
    def setUp(self):
        self.kat = kh.katalogus_betolt(MINTA)

    def test_city_pairing_and_ownership(self):
        v = kh.varos_valtozatok("gdn", self.kat)
        self.assertEqual(v, [{"katalogus_nev": "Kashubian", "magyar": "kasub", "birtoklas": "megvan"}])
        self.assertEqual(kh.varos_valtozatok("BRS", self.kat)[0]["birtoklas"], "hianyzik")

    def test_names_missing_from_catalog_are_left_out(self):
        # EDI: Scots és Gaelic Scottish nincs a mintában: üres, nem hiba
        self.assertEqual(kh.varos_valtozatok("EDI", self.kat), [])
        self.assertEqual(kh.varos_valtozatok("XXX", self.kat), [])

    def test_no_owned_at_all_means_unknown_not_missing(self):
        kat = [dict(s, owned=False) for s in self.kat]
        self.assertEqual(kh.varos_valtozatok("GDN", kat)[0]["birtoklas"], "ismeretlen")
        self.assertEqual(kh.birtoklas(kat, "Welsh"), "ismeretlen")
        self.assertEqual(kh.birtoklas(self.kat, "Welsh"), "hianyzik")
        self.assertEqual(kh.birtoklas(self.kat, "Nincs ilyen"), "ismeretlen")

    def test_table_shape_and_matches_the_sketch(self):
        tabla = kh.varos_tabla()
        self.assertEqual(len(tabla), 20)
        for iata, sorok in tabla.items():
            self.assertRegex(iata, r"^[A-Z]{3}$")
            for s in sorok:
                self.assertEqual(set(s), {"katalogus_nev", "magyar"})
                self.assertTrue(s["katalogus_nev"] and s["magyar"])
        sablon = ROOT / "vazlat" / "sablon.html"
        if sablon.exists():
            m = re.search(r"const KH=\{(.*?)\};", sablon.read_text(encoding="utf-8"))
            self.assertEqual(set(re.findall(r"([A-Z]{3}):\[", m.group(1))), set(tabla))


class KiadasTest(unittest.TestCase):
    def test_isbn_checksums(self):
        self.assertTrue(kh.isbn_ervenyes("978-3-16-148410-0"))
        self.assertTrue(kh.isbn_ervenyes("9783161484100"))
        self.assertTrue(kh.isbn_ervenyes("0-306-40615-2"))
        self.assertTrue(kh.isbn_ervenyes("080442957X"))
        self.assertFalse(kh.isbn_ervenyes("978-3-16-148410-1"))  # rossz ellenőrző számjegy
        self.assertFalse(kh.isbn_ervenyes("0-306-40615-3"))
        self.assertFalse(kh.isbn_ervenyes("12345"))
        self.assertFalse(kh.isbn_ervenyes(None))

    def test_verified_only_with_original_page_or_valid_isbn(self):
        self.assertFalse(kh.ellenorzott(kh.Kiadas("A")))
        self.assertFalse(kh.ellenorzott(kh.Kiadas("A", isbn="978-3-16-148410-1")))
        self.assertFalse(kh.ellenorzott(kh.Kiadas("A", oldal="a keresés szerint 1998-ban jelent meg")))
        self.assertTrue(kh.ellenorzott(kh.Kiadas("A", isbn="978-3-16-148410-0")))
        self.assertTrue(kh.ellenorzott(kh.Kiadas("A", oldal="https://kiado.example/konyv/1")))

    def test_types_and_ranking(self):
        helyi = {"Kashubian"}
        ki = [
            kh.Kiadas("egyéb új", ev=2015),
            kh.Kiadas("régi", ev=1975),
            kh.Kiadas("számozott", ev=2012, szamozott=True),
            kh.Kiadas("évfordulós régi", ev=1980, evfordulos=True),  # 2. rang, a régi (3.) előtt
            kh.Kiadas("kasub", valtozat="Kashubian", ev=2019),
            kh.Kiadas("más nyelvjárás", valtozat="Welsh", ev=2000),  # nem helyi: egyéb
        ]
        r = kh.rangsor(ki, helyi)
        self.assertEqual([e.kiadas.cim for e in r],
                         ["kasub", "évfordulós régi", "számozott", "régi", "más nyelvjárás", "egyéb új"])
        self.assertEqual([e.rang for e in r], [1, 2, 2, 3, 4, 4])
        self.assertEqual({e.kiadas.cim: e.tipus for e in r}["régi"], "regi")

    def test_verified_first_within_rank_and_order_is_deterministic(self):
        a = kh.Kiadas("X", ev=2010, isbn="978-3-16-148410-0")
        b = kh.Kiadas("X", ev=2010)
        c = kh.Kiadas("Y", ev=2010)
        for bemenet in ([a, b, c], [c, b, a], [b, a, c]):
            self.assertEqual([e.kiadas for e in kh.rangsor(bemenet, [])], [a, b, c])


class BoltTest(unittest.TestCase):
    def test_parse_antiquarian_filters_other_city(self):
        b = kh.boltok_ertelmez(foto("photon-gdansk-antykwariat.json"), "Gdańsk")
        self.assertEqual([x.nev for x in b], ["Antykwariat Naukowy", "Antykwariat Rejs", "Antykwariat Wajdeloty"])
        self.assertNotIn("Bydgoszcz", " ".join(x.cim for x in b))
        x = b[0]
        self.assertEqual((x.cim, x.tipus, x.nyitva), ("Piwna 54, 80-831 Gdańsk", "antikvarium", None))
        self.assertAlmostEqual(x.lat, 54.3501413)
        self.assertAlmostEqual(x.lon, 18.651239)

    def test_parse_bookshops_filters_other_cities_and_types(self):
        b = kh.boltok_ertelmez(foto("photon-gdansk-ksiegarnia.json"), "Gdańsk")
        self.assertEqual([x.nev for x in b],
                         ["Gdańska Księgarnia Naukowa", "Księgarnia katolicka", "Księgarnia Internetowa GWP.PL"])
        self.assertEqual({x.tipus for x in b}, {"konyvesbolt"})
        self.assertEqual(b[1].cim, "Elżbietańska, 80-881 Gdańsk")  # házszám nélkül is értelmes

    def test_garbage_and_duplicates(self):
        adat = foto("photon-gdansk-antykwariat.json")
        adat["features"] = adat["features"] + adat["features"][:1] + [None, {}, {"properties": {"name": "x"}}]
        self.assertEqual(len(kh.boltok_ertelmez(adat, "Gdańsk")), 3)
        self.assertEqual(kh.boltok_ertelmez({}, "Gdańsk"), [])

    def test_to_place_for_daily_planner(self):
        h = kh.bolt_hely(kh.boltok_ertelmez(foto("photon-gdansk-antykwariat.json"), "Gdańsk")[0])
        self.assertEqual((h.perc, h.nyitva, h.nev), (40, None, "Antykwariat Naukowy"))
        self.assertIsNotNone(h.lat)
        terv = tervez([h], [Nap(date(2027, 1, 15), 10 * 60)])
        e = terv.napok[0].elemek[0]
        self.assertEqual((e.nev, e.ismeretlen_nyitva, e.nyitva), ("Antykwariat Naukowy", True, "ismeretlen"))


class KeresesTest(unittest.TestCase):
    def test_request_has_only_word_and_city(self):
        self.assertEqual(kh.boltkereses_kerelem("antykwariat", "Gdańsk"), {"q": "antykwariat Gdańsk"})

    def test_collection_data_cannot_get_into_request(self):
        kat = kh.katalogus_betolt(MINTA)
        for s in kat:  # katalógusnév, régió, birtoklás: egyik sem lehet keresőszó
            for szo in (s["language_name"], f"{s['language_name']} Kis herceg", s["region"]):
                with self.subTest(szo=szo), self.assertRaises(ValueError):
                    kh.boltkereses_kerelem(szo, "Gdańsk")
        for rossz in ("Gdańsk&owned=1", "Gdańsk 1", "", "x" * 80):  # a város mezőbe nem csempészhető paraméter/adat
            with self.subTest(varos=rossz), self.assertRaises(ValueError):
                kh.boltkereses_kerelem("antykwariat", rossz)
        import inspect  # a kérés-építő nem is kaphat más bemenetet
        self.assertEqual(list(inspect.signature(kh.boltkereses_kerelem).parameters), ["szo", "varos"])
        for szo in kh.BOLT_SZAVAK:
            p = kh.boltkereses_kerelem(szo, "Gdańsk")
            self.assertEqual(set(p), {"q"})
            self.assertEqual(p["q"], f"{szo} Gdańsk")
            for s in kat:
                self.assertNotIn(s["language_name"].casefold(), p["q"].casefold())



class BoltTavolsagTest(unittest.TestCase):
    """Élőben (2026-12-23) a Photon angolul 'Gdansk'-ot ad: a név szerinti szűrő minden boltot kidobott."""

    def test_varosnev_irasmodja_nem_szamit_ha_van_kozeppont(self):
        adat = json.loads((FIX / "photon-gdansk-antykwariat.json").read_text(encoding="utf-8"))
        for f in adat["features"]:
            if f["properties"].get("city") == "Gdańsk":
                f["properties"]["city"] = "Gdansk"
        self.assertEqual(kh.boltok_ertelmez(adat, "Gdańsk"), [])
        nevek = [b.nev for b in kh.boltok_ertelmez(adat, "Gdańsk", (54.3483, 18.654))]
        self.assertEqual(nevek, ["Antykwariat Naukowy", "Antykwariat Rejs", "Antykwariat Wajdeloty"])  # a bydgoszczi nem


if __name__ == "__main__":
    unittest.main()
