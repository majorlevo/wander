"""`otletek --szaraz`: heti három út a fixture-ből, hálózat nélkül."""
import contextlib
import io
import socket
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from utazas_tervezo.cli import main  # noqa: E402


def futtat(*args):
    ki, hiba = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(ki), contextlib.redirect_stderr(hiba):
        rc = main(list(args))
    return rc, ki.getvalue(), hiba.getvalue()


class OtletekTest(unittest.TestCase):
    def test_dry_run_prints_three_trips_without_network(self):
        def tilos(*a, **k):
            raise AssertionError("hálózati hívás a száraz futásban")
        with mock.patch.object(socket.socket, "connect", tilos), mock.patch("socket.create_connection", tilos):
            rc, ki, hiba = futtat("otletek", "--szaraz", "--ma", "2026-12-22")
        self.assertEqual((rc, hiba), (0, ""))
        sorok = [s for s in ki.splitlines() if s.startswith(("Hétvégi", "Hosszabb", "Meleg"))]
        self.assertEqual([s.split(":")[0] for s in sorok], ["Hétvégi", "Hosszabb", "Meleg"])
        cel = [s.split("(")[1].split(")")[0] for s in sorok]
        self.assertEqual(len(set(cel)), 3)  # három különböző város
        self.assertIn("hasznos óra", ki)
        self.assertIn("ár lekérve:", ki)  # az ár a lekérés idejével

    def test_needs_dry_flag_for_now(self):
        rc, ki, hiba = futtat("otletek")
        self.assertEqual(rc, 2)
        self.assertIn("--szaraz", hiba)

    def test_bad_inputs(self):
        self.assertEqual(futtat("otletek", "--szaraz", "--ma", "nem-datum")[0], 2)
        self.assertEqual(futtat("otletek", "--szaraz", "--fixture", "nincs-ilyen.json")[0], 2)

    def test_no_temperature_file_means_no_warm_group(self):
        rc, ki, _ = futtat("otletek", "--szaraz", "--ma", "2026-12-22", "--homerseklet", "nincs-ilyen.json")
        self.assertEqual(rc, 0)
        self.assertNotIn("Meleg:", ki)


if __name__ == "__main__":
    unittest.main()
