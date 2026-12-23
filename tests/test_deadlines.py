"""`deadlines.json` séma- és `DeadlinesJsonSource`-kompatibilitási tesztek."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

from utazas_tervezo.deadlines import build_deadlines
from utazas_tervezo.models import TripSpec

ALLOWED_KINDS = {
    "garancia", "szerzodes", "tanusitvany", "karbantartas",
    "okmany", "kapcsolat", "elofizetes", "hatarido", "egyeb",
}


class DeadlinesTests(unittest.TestCase):
    def test_deadlines_dates_and_schema(self) -> None:
        spec = TripSpec("Bécs", date(2027, 1, 15), 3, "vonat", "tel")
        data = build_deadlines(spec, profile="home", generated_at="2026-12-17T18:00:00+00:00")
        self.assertIn("items", data)
        items = data["items"]
        self.assertEqual(len(items), 4)

        by_due = {it["due_date"]: it for it in items}
        self.assertEqual(
            set(by_due.keys()),
            {"2027-01-01", "2027-01-08", "2027-01-13", "2027-01-15"},
        )
        self.assertEqual(by_due["2027-01-01"]["kind"], "okmany")
        self.assertEqual(by_due["2027-01-08"]["kind"], "hatarido")
        self.assertEqual(by_due["2027-01-13"]["kind"], "hatarido")
        self.assertEqual(by_due["2027-01-15"]["kind"], "hatarido")

        seen_ids: set[str] = set()
        for it in items:
            self.assertIsInstance(it["title"], str)
            self.assertTrue(it["title"].strip())
            date.fromisoformat(it["due_date"])
            self.assertIn(it["kind"], ALLOWED_KINDS)
            self.assertEqual(it["source"], "utazas-tervezo")
            self.assertEqual(it["profile"], "home")
            self.assertNotIn(it["id"], seen_ids)
            seen_ids.add(it["id"])
            lead_parts = [int(p.strip()) for p in it["lead_days"].split(",")]
            self.assertTrue(all(v >= 0 for v in lead_parts))

    def test_emlekezteto_deadlines_json_source_if_importable(self) -> None:
        # az emlékeztető-motor src mappája a környezeti változóból (nincs beállítva: a teszt kimarad)
        em_raw = os.environ.get("EMLEKEZTETO_MOTOR_SRC", "")
        em_src = Path(em_raw) if em_raw else None
        if em_src is None or not em_src.is_dir():
            self.skipTest("EMLEKEZTETO_MOTOR_SRC nincs beállítva vagy nem mappa")
        try:
            sys.path.insert(0, str(em_src))
            from emlekezteto.sources import DeadlinesJsonSource  # type: ignore[import-not-found]
        except Exception:
            self.skipTest("emlekezteto-motor függőség (pl. yaml) nem elérhető ebben a környezetben")
        finally:
            if str(em_src) in sys.path:
                sys.path.remove(str(em_src))

        spec = TripSpec("Bécs", date(2027, 1, 15), 3, "vonat", "tel")
        data = build_deadlines(spec)
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "deadlines.json"
            p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            loaded = DeadlinesJsonSource(str(p), profile="home", optional=False).fetch()
            self.assertEqual(len(loaded), 4)
            self.assertEqual({it.kind for it in loaded}, {"okmany", "hatarido"})


if __name__ == "__main__":
    unittest.main()
