"""10 nyelvű cöliákia éttermi kártyák tesztjei."""

from __future__ import annotations

import unittest

from utazas_tervezo.cards import CELIAC_CARDS, LANGUAGE_CODES, get_card, list_cards


class CardsTests(unittest.TestCase):
    def test_exact_ten_languages_present(self) -> None:
        expected = {"HU", "EN", "DE", "IT", "FR", "ES", "PL", "HR", "CZ", "JA"}
        self.assertEqual(len(CELIAC_CARDS), 10)
        self.assertEqual({c.code for c in CELIAC_CARDS}, expected)
        self.assertEqual(set(LANGUAGE_CODES), expected)

    def test_all_card_fields_non_empty(self) -> None:
        for card in CELIAC_CARDS:
            for field_name in (
                "code",
                "language_name_hu",
                "language_name_native",
                "headline",
                "greeting",
                "body",
                "avoid_label",
                "contamination_label",
                "contamination_text",
                "question",
                "thanks",
            ):
                val = getattr(card, field_name)
                self.assertIsInstance(val, str)
                self.assertTrue(val.strip(), f"üres mező: {card.code}.{field_name}")
            self.assertGreaterEqual(len(card.avoid_items), 6, f"kevés tiltott alapanyag: {card.code}")
            for item in card.avoid_items:
                self.assertTrue(item.strip())

    def test_beer_and_hidden_gluten_on_every_card(self) -> None:
        """A sör és a rejtett glutén (leveskocka, pác, fűszerkeverék) minden nyelven szerepel (audit, 2026-12-19)."""
        beer = {"HU": "Sör", "EN": "Beer", "DE": "Bier", "IT": "Birra", "FR": "Bière", "ES": "Cerveza", "PL": "Piwo",
                "HR": "Pivo", "CZ": "Pivo", "JA": "ビール"}
        stock = {"HU": "Leveskocka", "EN": "Stock cubes", "DE": "Brühwürfel", "IT": "Dadi da brodo", "FR": "Bouillons en cube",
                 "ES": "Cubitos de caldo", "PL": "Kostki rosołowe", "HR": "Kocke za juhu", "CZ": "Bujónové kostky", "JA": "固形ブイヨン"}
        for card in CELIAC_CARDS:
            text = " | ".join(card.avoid_items)
            self.assertIn(beer[card.code], text, card.code)
            self.assertIn(stock[card.code], text, card.code)
        japanese = " ".join(get_card("JA").avoid_items)
        self.assertIn("うどん", japanese)
        self.assertIn("麦味噌", japanese)

    def test_only_hungarian_is_marked_verified(self) -> None:
        for card in CELIAC_CARDS:
            if card.code == "HU":
                self.assertTrue(card.verified)
            else:
                self.assertFalse(card.verified, f"{card.code} nem jelölhető ellenőrzöttnek")

    def test_list_and_get_cards(self) -> None:
        subset = list_cards(["ja", "DE", "hu"])
        self.assertEqual([c.code for c in subset], ["JA", "DE", "HU"])
        self.assertEqual(get_card("it").language_name_native, "Italiano")
        with self.assertRaises(ValueError):
            get_card("XX")


if __name__ == "__main__":
    unittest.main()
