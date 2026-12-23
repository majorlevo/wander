"""`app` parancs: hiányzó beállításnál érthető hiba, kulcs/radar/elérhetőség nélkül is indul."""
import contextlib
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from utazas_tervezo import cli  # noqa: E402
from utazas_tervezo.app import szerver  # noqa: E402


class AppCliTest(unittest.TestCase):
    def test_adatkonyvtar_nelkul_2_es_ertheto_uzenet(self):
        err = io.StringIO()
        with mock.patch.dict(os.environ, {}, clear=True), contextlib.redirect_stderr(err):
            self.assertEqual(cli.main(["app"]), 2)
        self.assertIn("UTAZAS_ADATKONYVTAR", err.getvalue())

    def test_kulcs_radar_es_elerhetoseg_nelkul_is_indul_es_jelzi(self):
        ki = io.StringIO()
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"UTAZAS_ADATKONYVTAR": d}, clear=True), \
                mock.patch.object(szerver.Szerver, "serve_forever", lambda self: None), contextlib.redirect_stdout(ki):
            self.assertEqual(cli.main(["app", "--port", "0"]), 0)
        s = ki.getvalue()
        self.assertIn("SerpApi-kulcs: nincs", s)
        self.assertIn("radar: nincs", s)
        self.assertIn("közlekedés: nincs", s)
        self.assertIn("Engedélyezett Host: 127.0.0.1:", s)
        self.assertNotIn("TESZTKULCS", s)

    def test_parser_ismeri_a_kapcsolokat(self):
        a = cli.build_parser().parse_args(["app", "--host", "0.0.0.0", "--port", "9000"])
        self.assertEqual((a.command, a.host, a.port), ("app", "0.0.0.0", 9000))


if __name__ == "__main__":
    unittest.main()
