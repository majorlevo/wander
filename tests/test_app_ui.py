"""Közös UI: „‹ Haven”, főképernyős ikon és manifest kiszolgálva, mozgás kikapcsolható."""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

sys.path.insert(0, str(ROOT / "tests"))
from utazas_tervezo.app.api import STATIKUS, Api  # noqa: E402

STATIC = ROOT / "src" / "utazas_tervezo" / "app" / "static"


class KozosUiTest(unittest.TestCase):
    def test_haven_vissza(self):
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        self.assertIn("data-haven", html)
        self.assertIn('src="/haven.js"', html)
        self.assertIn("/haven.js", STATIKUS)

    def test_ikon_es_manifest(self):
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        self.assertIn('rel="apple-touch-icon"', html)
        adat = json.loads((STATIC / "wander.webmanifest").read_text(encoding="utf-8"))
        for ut in ["/wander.webmanifest"] + [i["src"] for i in adat["icons"]]:
            self.assertIn(ut, STATIKUS)
            self.assertTrue((STATIC / STATIKUS[ut][0]).is_file(), ut)

    def test_haven_cim_beallitasbol(self):
        import tempfile, app_seged
        for env, var in (({}, "OTTHON = ''"), ({"UTAZAS_HAVEN_URL": "https://kezdo.example.test/", "UTAZAS_HAVEN_URL_TAVOLI": "https://t.example.test:8447/"},
                                              "OTTHON = 'https://kezdo.example.test/'"), ({"UTAZAS_HAVEN_URL": "https://x/';alert(1)//"}, "OTTHON = ''")):
            with tempfile.TemporaryDirectory() as d:
                sz = app_seged.szolgaltatas(d, env_extra=env)
                v = Api(sz, {"w.test"}).kezel("GET", "/haven.js", {"host": "w.test"})
                sz.close()
            self.assertEqual(v.status, 200)
            self.assertIn(var, v.torzs.decode())
            self.assertNotIn("__", v.torzs.decode())

    def test_nincs_belso_cim_a_csomagban(self):
        for f in (ROOT / "src").rglob("*"):
            if f.suffix in (".py", ".js", ".json", ".css", ".html", ".sql", ".webmanifest"):
                self.assertNotRegex(f.read_text(encoding="utf-8"), "|".join((r"\.ho" + r"me\b", r"192\.16" + r"8\.", r"ts\.net\b", "/ho" + "me/")), str(f))

    def test_mozgas_kikapcsol(self):
        self.assertIn("prefers-reduced-motion", (STATIC / "app.css").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
