"""Napi tervező tesztek: példa-esetek és tulajdonság-jellegű (fix magú véletlen bemenetek) ellenőrzés."""
import random
import sys
from dataclasses import replace
import unittest
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from utazas_tervezo.napiterv import (BUFFER, ISMERETLEN_NYITVA, Etkezes, Fix, Hely, Nap, gyalog_utido, hhmm, tervez)  # noqa: E402

D1 = date(2027, 1, 15)  # péntek (weekday 4)
D2 = date(2027, 1, 16)  # szombat (5)


def ido(a, b):
    """Teszt-utazási idő: koordinátától függetlenül névből számolt, determinisztikus 5-25 perc; kiinduló nélkül 0."""
    if a is None:
        return 0, ""
    p = 5 + (sum(map(ord, a.nev)) * 7 + sum(map(ord, b.nev)) * 13) % 21
    return p, f"{p} perc"


def mind_elem(terv):
    return [(n.datum, e) for n in terv.napok for e in n.elemek]


def nyitva_ellenorzes(case, helyek, terv):
    """Nyitvatartáson kívüli program nincs; ismeretlen jelölt."""
    by = {h.nev: h for h in helyek}
    for n in terv.napok:
        for e in n.elemek:
            if e.tipus != "program":
                continue
            h = by[e.nev]
            if h.nyitva == "kulter":
                case.assertEqual(e.nyitva, "kulter")
            elif h.nyitva is None:
                case.assertTrue(e.ismeretlen_nyitva)
                case.assertEqual(e.nyitva, "ismeretlen")
                case.assertTrue(ISMERETLEN_NYITVA[0] <= e.kezd and e.veg <= ISMERETLEN_NYITVA[1])
            else:
                nyit, zar = h.nyitva[n.datum.weekday()]
                case.assertTrue(nyit <= e.kezd and e.veg <= zar, (e, nyit, zar))
                case.assertFalse(e.ismeretlen_nyitva)


def garanciak(case, helyek, napok, fixek, etkezesek, terv):
    for n in terv.napok:  # nincs átfedés
        for a, b in zip(n.elemek, n.elemek[1:]):
            case.assertLessEqual(a.veg, b.kezd, (n.datum, a, b))
        for e in n.elemek:
            case.assertLess(e.kezd, e.veg)
    nyitva_ellenorzes(case, helyek, terv)
    benne = {(d, e.nev, e.kezd, e.veg) for d, e in mind_elem(terv) if e.tipus == "fix"}  # fix a helyén
    for f in fixek:
        case.assertIn((f.nap, f.nev, f.kezd, f.veg), benne)
    case.assertEqual(sum(1 for _, e in mind_elem(terv) if e.tipus == "fix"), len(fixek))
    kert = {(e.nap, e.nev): e for e in etkezesek}
    for d, e in mind_elem(terv):  # étkezés: legfeljebb 45 perc csúszás
        if e.tipus == "etkezes":
            k = kert[(d, e.nev)]
            case.assertGreaterEqual(e.kezd, k.kezd)
            case.assertLessEqual(e.kezd - k.kezd, 45)
            case.assertEqual(e.csuszas, e.kezd - k.kezd)
            case.assertEqual(e.veg - e.kezd, k.perc)
    # minden hely legfeljebb egyszer; ami nincs beosztva, a kimaradtban van
    beosztott = sorted(e.nev for _, e in mind_elem(terv) if e.tipus == "program")
    case.assertEqual(len(beosztott), len(set(beosztott)))
    nevek = sorted(h.nev for h in helyek)
    case.assertEqual(sorted(beosztott + [x for x in terv.kimaradt if x in {h.nev for h in helyek}]), nevek)
    # minden étkezés vagy beosztva, vagy kimaradt
    for k in etkezesek:
        szerepel = any(e.tipus == "etkezes" and d == k.nap and e.nev == k.nev for d, e in mind_elem(terv))
        case.assertTrue(szerepel or f"{k.nev} ({k.nap.isoformat()})" in terv.kimaradt)


def hely_garancia(case, helyek, fixek, terv, utido=ido):
    """Helyes fix esemény: az előtte lévő program/étkezés vége + odaút nem lóg bele a kezdetébe; utána az odaút a fix helyéről jön."""
    by = {h.nev: h for h in helyek}
    for f in fixek:
        if f.lat is None:
            continue
        fh = Hely(f.nev, 1, 3, "kulter", f.lat, f.lon)
        elemek = next(n for n in terv.napok if n.datum == f.nap).elemek
        i = next(k for k, e in enumerate(elemek) if e.tipus == "fix" and e.nev == f.nev and e.kezd == f.kezd)
        if i > 0 and elemek[i - 1].tipus in ("program", "etkezes"):
            el = elemek[i - 1]
            origo = None  # az étkezés helye: az előtte lévő utolsó program (vagy fix hely) helye
            for x in reversed(elemek[:i - 1] if el.tipus == "etkezes" else elemek[:i]):
                if x.tipus == "program":
                    origo = by[x.nev]
                    break
            if el.tipus == "program":
                origo = by[el.nev]
            case.assertLessEqual(el.veg + utido(origo, fh)[0], f.kezd, (f, el))
            if el.tipus == "program":
                case.assertLessEqual(el.veg + utido(origo, fh)[0] + BUFFER, f.kezd, (f, el))
        # a fix utáni első program odaútja a fix helyéről számolódik (étkezés közben a hely marad)
        for e in elemek[i + 1:]:
            if e.tipus == "program":
                case.assertEqual(e.odaut_perc, utido(fh, by[e.nev])[0], (f, e))
                break
            if e.tipus == "fix":
                break


HELYEK = [
    Hely("Neptunusz-kút", 45, 5, "kulter"),
    Hely("Templom", 60, 5, {4: (660, 1080), 5: (600, 1080)}),
    Hely("Múzeum", 150, 5, {4: (600, 1020), 5: (600, 1080)}),
    Hely("Mariacka utca", 30, 4, "kulter"),
    Hely("Artus-udvar", 60, 3, None),
    Hely("Zárt ház", 60, 2, {0: (600, 900)}),  # csak hétfőn nyitva
]


def allando_utido(a, b):
    return (0, "") if a is None else (30, "30 perc")


class HelyesFixTest(unittest.TestCase):
    KUT = [Hely("Kút", 60, 5, "kulter")]

    def terv(self, fix, helyek=None):
        return tervez(self.KUT if helyek is None else helyek, [Nap(D1, 12 * 60)], fixek=[fix], utido=allando_utido)

    def test_travel_to_located_fix_is_counted(self):
        # 12:00-13:00 Kút, a fix 13:35: hely nélkül belefér (13:00 + 10), hellyel az odaút (30) miatt nem
        hely_nelkul = self.terv(Fix("Orvos", D1, 13 * 60 + 35, 15 * 60))
        self.assertEqual([e.nev for e in hely_nelkul.napok[0].elemek], ["Kút", "Orvos"])
        hellyel = self.terv(Fix("Orvos", D1, 13 * 60 + 35, 15 * 60, 54.35, 18.65))
        self.assertEqual(hellyel.napok[0].elemek[0].nev, "Orvos")  # a Kút csak a fix után kerül be
        self.assertEqual([e.nev for e in hellyel.napok[0].elemek if e.kezd < 13 * 60 + 35], [])

    def test_next_program_travel_starts_from_fix_location(self):
        fix = Fix("Orvos", D1, 10 * 60, 11 * 60, 54.35, 18.65)
        t = tervez(self.KUT, [Nap(D1, 9 * 60)], fixek=[fix], utido=allando_utido)
        kut = next(e for e in t.napok[0].elemek if e.nev == "Kút")
        self.assertEqual(kut.odaut_perc, 30)
        nelkul = tervez(self.KUT, [Nap(D1, 9 * 60)], fixek=[replace(fix, lat=None, lon=None)], utido=allando_utido)
        self.assertEqual(next(e for e in nelkul.napok[0].elemek if e.nev == "Kút").odaut_perc, 0)

    def test_meal_before_located_fix_needs_travel_time(self):
        et = [Etkezes("Ebéd", D1, 12 * 60, 60)]
        fix = Fix("Orvos", D1, 13 * 60 + 15, 14 * 60, 54.35, 18.65)
        t = tervez([], [Nap(D1, 9 * 60)], fixek=[fix], etkezesek=et, utido=allando_utido)
        self.assertEqual(t.kimaradt, ())  # 12:00-13:00 + 0 odaút (nincs előző hely) belefér
        # Kút 11:00-12:00, az ebéd legkorábban 12:10-13:10, onnan 30 perc a fixig: 13:40 > 13:15, az ebéd kimarad
        t = tervez(self.KUT, [Nap(D1, 11 * 60)], fixek=[fix], etkezesek=et, utido=allando_utido)
        self.assertIn("Ebéd (2027-01-15)", t.kimaradt)
        nelkul = tervez(self.KUT, [Nap(D1, 11 * 60)], fixek=[replace(fix, lat=None, lon=None)], etkezesek=et,
                        utido=allando_utido)
        self.assertNotIn("Ebéd (2027-01-15)", nelkul.kimaradt)  # hely nélkül a mai viselkedés

    def test_half_location_refused(self):
        with self.assertRaises(ValueError):
            self.terv(Fix("x", D1, 600, 700, 54.3, None))
        with self.assertRaises(ValueError):
            self.terv(Fix("x", D1, 600, 700, 154.3, 18.6))


class PeldaTest(unittest.TestCase):
    def terv(self, **kw):
        return tervez(kw.pop("helyek", HELYEK), kw.pop("napok", [Nap(D1, 14 * 60), Nap(D2, 10 * 60)]), utido=ido, **kw)

    def test_closed_place_never_scheduled_and_listed(self):
        t = self.terv()
        self.assertIn("Zárt ház", t.kimaradt)
        self.assertNotIn("Zárt ház", [e.nev for _, e in mind_elem(t)])

    def test_opening_hours_respected(self):
        t = self.terv()
        nyitva_ellenorzes(self, HELYEK, t)
        # péntek 14:00-tól a Templom (11-18) beférhet, a Múzeum (150 perc) is
        self.assertTrue(any(e.nev == "Templom" for _, e in mind_elem(t)))

    def test_unknown_marked(self):
        t = self.terv()
        art = next(e for _, e in mind_elem(t) if e.nev == "Artus-udvar")
        self.assertTrue(art.ismeretlen_nyitva)

    def test_fix_event_stays_and_blocks(self):
        fix = Fix("A te programod", D2, 15 * 60, 17 * 60)
        t = self.terv(fixek=[fix])
        garanciak(self, HELYEK, None, [fix], [], t)

    def test_meal_slips_at_most_45(self):
        et = [Etkezes("Ebéd", D2, 13 * 60, 60)]
        t = self.terv(etkezesek=et)
        garanciak(self, HELYEK, None, [], et, t)

    def test_meal_dropped_when_it_cannot_fit(self):
        fix = Fix("Orvos", D1, 12 * 60 + 30, 15 * 60)  # lefedi az egész ebédidőt és a csúszást
        et = [Etkezes("Ebéd", D1, 13 * 60, 60)]
        t = self.terv(fixek=[fix], etkezesek=et, napok=[Nap(D1, 9 * 60)])
        self.assertIn("Ebéd (2027-01-15)", t.kimaradt)
        garanciak(self, HELYEK, None, [fix], et, t)

    def test_overlapping_fixes_refused(self):
        with self.assertRaises(ValueError):
            self.terv(fixek=[Fix("a", D1, 600, 700), Fix("b", D1, 650, 800)])

    def test_tempo_changes_amount(self):
        laza = len([e for _, e in mind_elem(self.terv(tempo="laza")) if e.tipus == "program"])
        feszes = len([e for _, e in mind_elem(self.terv(tempo="feszes")) if e.tipus == "program"])
        self.assertLessEqual(laza, feszes)
        with self.assertRaises(ValueError):
            self.terv(tempo="rohano")

    def test_too_much_goes_to_leftovers(self):
        sok = [Hely(f"Hely {i}", 120, 3, "kulter") for i in range(30)]
        t = tervez(sok, [Nap(D1, 9 * 60)], utido=ido)
        self.assertTrue(len(t.kimaradt) > 20)

    def test_importance_first(self):
        h = [Hely("Kicsi", 60, 1, "kulter"), Hely("Fontos", 60, 5, "kulter")]
        t = tervez(h, [Nap(D1, 17 * 60)], utido=ido, tempo="laza")  # 17-18 közt egy 60 perces fér be
        self.assertEqual([e.nev for _, e in mind_elem(t)], ["Fontos"])
        self.assertEqual(t.kimaradt, ("Kicsi",))

    def test_bad_input(self):
        with self.assertRaises(ValueError):
            tervez([Hely("x", 0, 3, "kulter")], [Nap(D1)])
        with self.assertRaises(ValueError):
            tervez([Hely("x", 30, 9, "kulter")], [Nap(D1)])
        with self.assertRaises(ValueError):
            tervez([], [Nap(D1)], fixek=[Fix("f", D1, 700, 600)])

    def test_empty_inputs(self):
        t = tervez([], [Nap(D1)])
        self.assertEqual((t.napok[0].elemek, t.kimaradt), ((), ()))


def veletlen_bemenet(rng):
    napok_szama = rng.randint(1, 3)
    napok = [Nap(D1 + timedelta(days=i), rng.choice([8, 9, 10, 12, 14]) * 60 + rng.choice([0, 15, 30, 45])) for i in range(napok_szama)]
    helyek = []
    for i in range(rng.randint(0, 12)):
        tipus = rng.choice(["kulter", "nyitva", "nyitva", None])
        if tipus == "nyitva":
            ny = {}
            for wd in range(7):
                if rng.random() < 0.8:
                    o = rng.choice([480, 540, 600, 660])
                    ny[wd] = (o, o + rng.choice([180, 300, 480, 600]))
            tipus = ny
        helyek.append(Hely(f"H{i:02d}", rng.choice([20, 30, 45, 60, 90, 150, 180]), rng.randint(1, 5), tipus))
    fixek, etkezesek = [], []
    for n in napok:
        szabad = []
        for _ in range(rng.randint(0, 2)):
            k = rng.randint(8 * 60, 20 * 60)
            v = k + rng.choice([30, 60, 120])
            if all(v <= a or k >= b for a, b in szabad):
                szabad.append((k, v))
                fixek.append(Fix(f"F{len(fixek)}", n.datum, k, v))
        for nev, k in (("Ebéd", 12 * 60 + rng.choice([0, 30, 60])), ("Vacsora", 18 * 60 + rng.choice([0, 30, 60]))):
            if rng.random() < 0.9:
                etkezesek.append(Etkezes(nev, n.datum, k, rng.choice([45, 60, 75])))
    return helyek, napok, fixek, etkezesek, rng.choice(["laza", "kozepes", "feszes"])


class TulajdonsagTest(unittest.TestCase):
    def test_random_inputs_keep_all_guarantees(self):
        rng = random.Random(20261222)
        for eset in range(400):
            helyek, napok, fixek, etk, tempo = veletlen_bemenet(rng)
            with self.subTest(eset=eset):
                terv = tervez(helyek, napok, fixek=fixek, etkezesek=etk, tempo=tempo, utido=ido)
                garanciak(self, helyek, napok, fixek, etk, terv)

    def test_deterministic(self):
        rng = random.Random(7)
        for eset in range(60):
            helyek, napok, fixek, etk, tempo = veletlen_bemenet(rng)
            ugyanaz = [tervez(list(helyek), list(napok), fixek=list(fixek), etkezesek=list(etk), tempo=tempo, utido=ido)
                       for _ in range(3)]
            self.assertEqual(ugyanaz[0], ugyanaz[1])
            self.assertEqual(ugyanaz[1], ugyanaz[2])
            # a bemenet sorrendje sem számít
            fordit = tervez(list(reversed(helyek)), list(reversed(napok)), fixek=list(reversed(fixek)),
                            etkezesek=list(reversed(etk)), tempo=tempo, utido=ido)
            self.assertEqual(fordit, ugyanaz[0], eset)

    def test_buffer_before_next_fix(self):
        rng = random.Random(99)
        for eset in range(200):
            helyek, napok, fixek, etk, tempo = veletlen_bemenet(rng)
            terv = tervez(helyek, napok, fixek=fixek, etkezesek=etk, tempo=tempo, utido=ido)
            for n in terv.napok:
                for a, b in zip(n.elemek, n.elemek[1:]):
                    if a.tipus == "program" and b.tipus == "fix":
                        self.assertLessEqual(a.veg + BUFFER, b.kezd, (eset, a, b))

    def test_located_fix_properties(self):
        """Véletlen bemenet, a fix események egy része helyes: a SPEC 5. garanciái és a hely-garancia is tartanak."""
        rng = random.Random(20261223)
        koord = random.Random(5)
        volt_helyes = 0
        for eset in range(400):
            helyek, napok, fixek, etk, tempo = veletlen_bemenet(rng)
            fixek = [replace(f, lat=54.3 + koord.random() / 50, lon=18.6 + koord.random() / 50) if koord.random() < 0.7 else f
                     for f in fixek]
            volt_helyes += sum(f.lat is not None for f in fixek)
            with self.subTest(eset=eset):
                terv = tervez(helyek, napok, fixek=fixek, etkezesek=etk, tempo=tempo, utido=ido)
                garanciak(self, helyek, napok, fixek, etk, terv)
                hely_garancia(self, helyek, fixek, terv)
                self.assertEqual(terv, tervez(list(reversed(helyek)), list(reversed(napok)), fixek=list(reversed(fixek)),
                                              etkezesek=list(reversed(etk)), tempo=tempo, utido=ido))
        self.assertGreater(volt_helyes, 100)  # tényleg volt mit ellenőrizni

    def test_hhmm(self):
        self.assertEqual(hhmm(735), "12:15")



class LongDistanceTest(unittest.TestCase):
    """Távoli fix eseménynél az alap útidő nem gyaloglás: 9 km miatt nem eshet ki az ebéd."""

    def test_far_fix_does_not_drop_lunch(self):
        d = date(2027, 1, 16)
        helyek = [Hely("Múzeum", 120, 5, {5: (600, 1080)}, 54.356, 18.6609)]
        t = tervez(helyek, [Nap(d, 600)], fixek=[Fix("Koncert", d, 900, 1020, 54.411, 18.5587)],
                      etkezesek=[Etkezes("Ebéd", d, 780, 60)])
        self.assertIn("Ebéd", [e.nev for e in t.napok[0].elemek])
        self.assertEqual(t.kimaradt, ())

    def test_sight_never_pushes_out_a_meal_before_a_fix(self):
        """400 eset: ha programok nélkül az étkezés belefér a fix elé, programokkal is bele kell férnie."""
        rnd, d, vizsgalt = random.Random(20261222), date(2027, 1, 16), 0
        for n in range(400):
            hely = [Hely(f"h{i}", rnd.choice((30, 60, 90, 120, 180)), rnd.randint(1, 5), "kulter",
                         54.33 + rnd.random() * .09, 18.55 + rnd.random() * .12) for i in range(rnd.randint(1, 7))]
            kezd = rnd.randrange(840, 1020, 5)
            van = rnd.random() < .6
            fix = [Fix("F", d, kezd, kezd + 90, *((54.411, 18.5587) if van else ()))]
            etk = [Etkezes("Ebéd", d, rnd.randrange(720, 800, 5), 60)]
            nap, ovaros = [Nap(d, 600)], Hely("szállás", 1, 1, "kulter", 54.3492, 18.6530)
            ures = tervez([], nap, fixek=fix, etkezesek=etk, kiindulas=ovaros)
            if ures.kimaradt:
                continue
            tele = tervez(hely, nap, fixek=fix, etkezesek=etk, kiindulas=ovaros)
            if etk[0].kezd + 60 + max(gyalog_utido(h, Hely("F", 1, 1, "kulter", 54.411, 18.5587))[0] for h in hely) > kezd:
                continue  # egy távolabbi látnivalótól az odaút hosszabb: ez nem összevethető
            vizsgalt += 1
            self.assertIn("Ebéd", [e.nev for e in tele.napok[0].elemek], f"{n}. eset")
        self.assertGreater(vizsgalt, 150)

    def test_estimate_near_measured_and_labelled(self):
        ovaros, oliwa = Hely("a", 1, 1, "kulter", 54.3490, 18.6530), Hely("b", 1, 1, "kulter", 54.4100, 18.5610)
        perc, felirat = gyalog_utido(ovaros, oliwa)
        self.assertAlmostEqual(perc, 44, delta=5)  # a Transitous 2026-12-22-én 44 percet adott
        self.assertIn("becslés", felirat)


if __name__ == "__main__":
    unittest.main()
