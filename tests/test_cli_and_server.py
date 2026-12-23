"""CLI, radar URL és helyi HTTP szerver tesztek."""

from __future__ import annotations

import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

from utazas_tervezo.cli import main
from utazas_tervezo.radar import RADAR_ENV, build_radar_info, build_radar_url, radar_alap_url
from utazas_tervezo.server import create_server


class CliAndServerTests(unittest.TestCase):
    def test_radar_url_encoding(self) -> None:
        url = build_radar_url("Bécs", "http://radar.example:8193")
        self.assertEqual(url, "http://radar.example:8193/?q=B%C3%A9cs&l2=1")
        url_no_l2 = build_radar_url("Róma", base_url="http://10.0.0.5:8193/", include_l2=False)
        self.assertEqual(url_no_l2, "http://10.0.0.5:8193/?q=R%C3%B3ma")

    def test_radar_url_from_env_or_missing(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop(RADAR_ENV, None)
            self.assertIsNone(radar_alap_url())
            info = build_radar_info("Bécs")
            self.assertEqual((info.base_url, info.search_url), ("", ""))  # nincs beállítva: nincs link
            self.assertIn(RADAR_ENV, info.status_note)
        with mock.patch.dict(os.environ, {RADAR_ENV: " http://radar.example:8193/ "}):
            self.assertEqual(radar_alap_url(), " http://radar.example:8193/ ".strip())
            self.assertEqual(build_radar_info("Bécs").search_url, "http://radar.example:8193/?q=B%C3%A9cs&l2=1")
            self.assertEqual(build_radar_info("Bécs", base_url="http://masik.example").base_url, "http://masik.example")
        with mock.patch.dict(os.environ, {RADAR_ENV: "   "}):
            self.assertIsNone(radar_alap_url())

    def test_cli_plan_and_cards(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            rc = main([
                "--out", tmp,
                "plan",
                "--dest", "Bécs",
                "--start", "2027-01-15",
                "--days", "3",
                "--transport", "vonat",
                "--season", "tel",
            ])
            self.assertEqual(rc, 0)
            for fname in ("utazas.html", "kartyak.html", "utazas.json", "deadlines.json"):
                self.assertTrue((Path(tmp) / fname).is_file(), f"hiányzó fájl: {fname}")

            rc_cards = main(["cards", "--lang", "HU,DE,EN", "--out", tmp])
            self.assertEqual(rc_cards, 0)
            cards_text = (Path(tmp) / "kartyak.html").read_text(encoding="utf-8")
            self.assertIn('data-lang="DE"', cards_text)
            self.assertNotIn('data-lang="JA"', cards_text)

    def test_cli_invalid_date_returns_2(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            rc = main(["plan", "--dest", "Bécs", "--start", "nem-datum", "--days", "3", "--out", tmp])
            self.assertEqual(rc, 2)

    def test_server_endpoints_and_api_plan(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            srv = create_server("127.0.0.1", 0, out_dir)
            port = srv.server_address[1]
            thread = threading.Thread(target=srv.serve_forever, daemon=True)
            thread.start()
            try:
                base = f"http://127.0.0.1:{port}"
                with urllib.request.urlopen(f"{base}/healthz", timeout=3) as resp:
                    self.assertEqual(resp.status, 200)
                    self.assertEqual(json.loads(resp.read().decode("utf-8"))["status"], "ok")

                # Üres állapot
                with urllib.request.urlopen(f"{base}/", timeout=3) as resp:
                    self.assertIn("new-trip-form", resp.read().decode("utf-8"))

                # POST /api/plan
                body = json.dumps({
                    "destination": "Prága",
                    "start_date": "2027-03-20",
                    "days": 2,
                    "transport": "vonat",
                    "season": "tavasz",
                    "activities": ["varosnezes"],
                }).encode("utf-8")
                req = urllib.request.Request(
                    f"{base}/api/plan",
                    data=body,
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=3) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                    self.assertTrue(data["ok"])

                # Frissített kezdőoldal tartalmazza a + Új utazás gombot és Prágát
                with urllib.request.urlopen(f"{base}/", timeout=3) as resp:
                    html_body = resp.read().decode("utf-8")
                    self.assertIn("Prága", html_body)
                    self.assertIn("open-new-trip", html_body)

                # JSON végpontok
                with urllib.request.urlopen(f"{base}/deadlines.json", timeout=3) as resp:
                    dl = json.loads(resp.read().decode("utf-8"))
                    self.assertEqual(len(dl["items"]), 4)
            finally:
                srv.shutdown()
                srv.server_close()
                thread.join(timeout=2)


if __name__ == "__main__":
    unittest.main()
