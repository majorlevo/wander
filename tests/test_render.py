"""HTML renderelő tesztek (zero-CDN, XSS escape, localStorage, A4 print, modal)."""

from __future__ import annotations

import os
import re
import unittest
from datetime import date
from unittest import mock

from utazas_tervezo.cards import CELIAC_CARDS
from utazas_tervezo.models import TripSpec
from utazas_tervezo.planner import build_trip_plan
from utazas_tervezo.radar import RADAR_ENV
from utazas_tervezo.render import render_cards_html, render_trip_html


class RenderTests(unittest.TestCase):
    def test_zero_cdn_in_rendered_html(self) -> None:
        spec = TripSpec("Bécs", date(2027, 1, 15), 3, "vonat", "tel")
        plan = build_trip_plan(spec)
        for doc in (render_trip_html(plan), render_cards_html(CELIAC_CARDS, "Bécs")):
            self.assertIsNone(re.search(r"<(?:script|link|img)[^>]*(?:src|href)=[\"']https?://", doc, re.I))
            self.assertNotIn("fonts.googleapis.com", doc)
            self.assertNotIn("cdn.", doc.lower())

    def test_xss_escaping_in_destination(self) -> None:
        evil = 'Bécs"><script>alert(1)</script>'
        spec = TripSpec(evil, date(2027, 1, 15), 2, "vonat", "tel")
        plan = build_trip_plan(spec)
        doc = render_trip_html(plan, interactive_server=True)
        self.assertNotIn("<script>alert(1)</script>", doc)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", doc)

        cards_doc = render_cards_html(CELIAC_CARDS, trip_dest=evil)
        self.assertNotIn("<script>alert(1)</script>", cards_doc)

    def test_local_storage_and_radar_link_and_modal(self) -> None:
        spec = TripSpec("Bécs", date(2027, 1, 15), 3, "vonat", "tel")
        with mock.patch.dict(os.environ, {RADAR_ENV: "http://radar.example:8193"}):
            plan = build_trip_plan(spec)
        static_doc = render_trip_html(plan, interactive_server=False)
        self.assertIn("localStorage", static_doc)
        self.assertIn("http://radar.example:8193/?q=B%C3%A9cs&amp;l2=1", static_doc)
        self.assertNotIn('id="open-new-trip"', static_doc)

        server_doc = render_trip_html(plan, interactive_server=True)
        self.assertIn('id="open-new-trip"', server_doc)
        self.assertIn("+ Új utazás", server_doc)
        self.assertIn('id="new-trip-modal"', server_doc)

    def test_radar_link_omitted_when_not_configured(self) -> None:
        spec = TripSpec("Bécs", date(2027, 1, 15), 3, "vonat", "tel")
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop(RADAR_ENV, None)
            plan = build_trip_plan(spec)
        doc = render_trip_html(plan, interactive_server=False)
        self.assertNotIn("Megnyitás a glutenmentes-radarban", doc)
        self.assertNotIn("?q=B%C3%A9cs", doc)
        self.assertEqual(plan.radar.search_url, "")
        self.assertIn(RADAR_ENV, doc)  # a státusz-sor megmondja, mi hiányzik

    def test_cards_html_has_a4_print_and_all_10_langs(self) -> None:
        doc = render_cards_html(CELIAC_CARDS)
        self.assertIn("A4", doc)
        for card in CELIAC_CARDS:
            self.assertIn(f'data-lang="{card.code}"', doc)


if __name__ == "__main__":
    unittest.main()
