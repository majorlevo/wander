"""A Wander statikus fájljai: nincs CDN, nincs beágyazott script és stílus, nincs tiltott szó, a service worker csak GET-et és csak a saját eredetet kezeli."""
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from utazas_tervezo import FORBIDDEN_WORDS  # noqa: E402

STATIC = ROOT / "src" / "utazas_tervezo" / "app" / "static"


class StaticTest(unittest.TestCase):
    def olvas(self, nev):
        return (STATIC / nev).read_text(encoding="utf-8")

    def test_nincs_beagyazott_script_stilus_es_cdn(self):
        html = self.olvas("index.html")
        self.assertIsNone(re.search(r"<script(?![^>]*\bsrc=)", html))
        self.assertIsNone(re.search(r"<style|\sstyle=|\sonclick=|\sonload=", html))
        for f in STATIC.iterdir():
            if f.suffix in (".html", ".css", ".js"):
                t = f.read_text(encoding="utf-8")
                self.assertIsNone(re.search(r"""(src|href)=["']https?://""", t), f.name)
                self.assertNotIn("@import", t)
                self.assertNotIn("cdn.", t.lower())

    def test_tiltott_szavak_sehol_nincsenek(self):
        # a CSS `safe-area` nem szerepel; a szó-ellenőrzés a teljes statikus szövegre fut
        for f in STATIC.iterdir():
            if f.suffix in (".html", ".css", ".js", ".svg"):
                kis = f.read_text(encoding="utf-8").lower()
                for szo in FORBIDDEN_WORDS:
                    self.assertNotIn(szo, kis, f"{f.name}: {szo}")

    def test_a_szint_es_a_figyelmeztetes_egy_helyen_keszul(self):
        js = self.olvas("app.js")
        self.assertEqual(len(re.findall(r"szint a \$\{", js)), 1)  # csak a gmJel írja ki a szintet
        self.assertIn("⚠", js)

    def test_service_worker_get_es_sajat_eredet(self):
        sw = self.olvas("sw.js")
        self.assertIn('r.method !== "GET"', sw)
        self.assertIn("u.origin !== location.origin", sw)
        self.assertIn("X-Wander-Mentett", sw)
        kod = "\n".join(l for l in sw.splitlines() if not l.lstrip().startswith("//"))
        self.assertNotIn("POST", kod)  # iráshoz nincs offline mód: a service worker csak GET-et fog

    def test_kulso_link_csak_https(self):
        js = self.olvas("app.js")
        self.assertIn('url.startsWith("https://")', js)
        self.assertIn("noopener noreferrer", js)


if __name__ == "__main__":
    unittest.main()
