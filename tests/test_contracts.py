"""Szerződés-tesztek (`glutenmentes-radar/CONTRACTS.md` tiltott szavak és figyelmeztetés)."""

from __future__ import annotations

import json
import re
import unittest
from datetime import date
from pathlib import Path

from utazas_tervezo import CELIAC_DISCLAIMER, FORBIDDEN_WORDS, TRANSLATION_NOTICE_HU
from utazas_tervezo.cards import CELIAC_CARDS
from utazas_tervezo.models import ACTIVITIES, SEASONS, TRANSPORTS, TripSpec
from utazas_tervezo.planner import build_trip_plan
from utazas_tervezo.render import render_cards_html, render_empty_index_html, render_trip_html

REPO_ROOT = Path(__file__).resolve().parents[1]


def _find_forbidden(text: str) -> list[str]:
    lowered = text.lower()
    hits: list[str] = []
    for word in FORBIDDEN_WORDS:
        if word in lowered:
            hits.append(word)
    return hits


def _strip_csp_unsafe_inline(html_text: str) -> str:
    return re.sub(r"'unsafe-inline'", "", html_text)


class ContractTests(unittest.TestCase):
    def test_cards_have_no_forbidden_words(self) -> None:
        for card in CELIAC_CARDS:
            blob = json.dumps(card.to_dict(), ensure_ascii=False)
            self.assertEqual(_find_forbidden(blob), [], f"Tiltott szó a kártyában: {card.code}")

    def test_rendered_outputs_have_no_forbidden_words_and_contain_disclaimer(self) -> None:
        for season in SEASONS:
            for transport in TRANSPORTS:
                spec = TripSpec("Bécs", date(2027, 1, 15), 4, transport, season, activities=ACTIVITIES)
                plan = build_trip_plan(spec)
                trip_html = render_trip_html(plan, interactive_server=True)
                self.assertEqual(_find_forbidden(_strip_csp_unsafe_inline(trip_html)), [])
                self.assertIn(CELIAC_DISCLAIMER, trip_html)
                self.assertIn(TRANSLATION_NOTICE_HU, trip_html)

                plan_json = json.dumps(plan.to_dict(), ensure_ascii=False)
                self.assertEqual(_find_forbidden(plan_json), [])
                self.assertIn(CELIAC_DISCLAIMER, plan_json)

                deadlines_json = json.dumps(plan.deadlines, ensure_ascii=False)
                self.assertEqual(_find_forbidden(deadlines_json), [])

        cards_html = render_cards_html(CELIAC_CARDS, trip_dest="Bécs")
        self.assertEqual(_find_forbidden(_strip_csp_unsafe_inline(cards_html)), [])
        self.assertIn(CELIAC_DISCLAIMER, cards_html)
        self.assertIn(TRANSLATION_NOTICE_HU, cards_html)

        empty_html = render_empty_index_html()
        self.assertEqual(_find_forbidden(_strip_csp_unsafe_inline(empty_html)), [])
        self.assertIn(CELIAC_DISCLAIMER, empty_html)

    def test_readme_has_no_forbidden_words(self) -> None:
        readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
        self.assertEqual(_find_forbidden(readme), [])
        self.assertIn(CELIAC_DISCLAIMER, readme)


if __name__ == "__main__":
    unittest.main()
