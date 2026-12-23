"""Csomagoláslista-generátor tesztek (évszakok, közlekedés, programok, hőmérséklet)."""

from __future__ import annotations

import unittest
from datetime import date

from utazas_tervezo.models import ACTIVITIES, SEASONS, TRANSPORTS, TripSpec, WeatherSummary
from utazas_tervezo.packing import (
    CAT_GF,
    generate_packing_list,
    suggest_card_languages,
)


class PackingTests(unittest.TestCase):
    def test_all_seasons_produce_valid_lists(self) -> None:
        for season in SEASONS:
            spec = TripSpec("Bécs", date(2027, 1, 15), 3, "vonat", season)
            pl = generate_packing_list(spec)
            ids = {it.id for it in pl.items}
            self.assertGreater(len(pl.items), 20, f"túl kevés elem: {season}")
            self.assertIn(CAT_GF, pl.categories)
            if season == "tel":
                self.assertIn("cl-coat", ids)
                self.assertIn("cl-gloves", ids)
            elif season == "nyar":
                self.assertIn("cl-shorts", ids)
                self.assertIn("hyg-sunscreen", ids)
            else:
                self.assertIn("cl-jacket", ids)

    def test_all_transports_apply_specific_rules(self) -> None:
        expected = {
            "vonat": "tr-thermos",
            "repulo": "tr-liquid-bag",
            "auto": "tr-cooler",
            "busz": "tr-bus-pillow",
        }
        for transport in TRANSPORTS:
            spec = TripSpec("Prága", date(2027, 4, 10), 2, transport, "tavasz")
            pl = generate_packing_list(spec)
            ids = {it.id for it in pl.items}
            self.assertIn(expected[transport], ids)

    def test_all_activities_apply_specific_items(self) -> None:
        expected = {
            "varosnezes": "act-city-tote",
            "tura": "act-hike-boots",
            "strand": "act-beach-swim",
            "uzleti": "act-biz-laptop",
            "otthoni_fozes": "act-cook-sponge",
        }
        for act in ACTIVITIES:
            spec = TripSpec("Róma", date(2027, 5, 1), 3, "repulo", "tavasz", activities=(act,))
            pl = generate_packing_list(spec)
            ids = {it.id for it in pl.items}
            self.assertIn(expected[act], ids)

    def test_temperature_override_and_rain_trigger_items(self) -> None:
        cold_summer = TripSpec("Reykjavík", date(2027, 7, 1), 4, "repulo", "nyar", temp_c=5.0)
        pl_cold = generate_packing_list(cold_summer)
        self.assertIn("cl-coat", {it.id for it in pl_cold.items})

        rainy_summer = TripSpec("Milánó", date(2027, 7, 10), 2, "vonat", "nyar")
        weather = WeatherSummary(source="test", temp_min_c=20.0, temp_max_c=26.0, temp_avg_c=23.0, precipitation_mm=12.0)
        pl_rain = generate_packing_list(rainy_summer, weather=weather)
        self.assertIn("gear-umbrella", {it.id for it in pl_rain.items})

    def test_quantities_scale_with_days(self) -> None:
        short = {it.id: it.quantity for it in generate_packing_list(TripSpec("Bécs", date(2027, 1, 15), 2)).items}
        long = {it.id: it.quantity for it in generate_packing_list(TripSpec("Bécs", date(2027, 1, 15), 10)).items}
        self.assertGreater(long["cl-underwear"], short["cl-underwear"])
        self.assertGreater(long["gf-crackers"], short["gf-crackers"])
        self.assertGreater(long["gf-bread"], short["gf-bread"])

    def test_no_duplicate_ids(self) -> None:
        spec = TripSpec("Split", date(2027, 7, 1), 7, "auto", "nyar", activities=ACTIVITIES)
        pl = generate_packing_list(spec)
        ids = [it.id for it in pl.items]
        self.assertEqual(len(ids), len(set(ids)))

    def test_suggest_card_languages(self) -> None:
        self.assertEqual(suggest_card_languages("Bécs")[0], "DE")
        self.assertEqual(suggest_card_languages("Tokió")[0], "JA")
        self.assertEqual(suggest_card_languages("Ismeretlen Város")[0], "EN")


if __name__ == "__main__":
    unittest.main()
