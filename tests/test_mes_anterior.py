"""Noviembre se compara contra octubre con el mismo método: sin colaboraciones (Kevin, 7-dic-2026)."""
import unittest
from unittest import mock

import scripts.build_dashboard as b

CFG = {"client": {"id": "sendwave"}, "influencer_marketing": {"separar_desde": "2026-11"},
       "channels": [{"key": "ig_latam"}]}


def pub(code, plat="ig_latam"):
    return {"platform": plat, "url": f"https://www.instagram.com/p/{code}/"}


class Pruebas(unittest.TestCase):
    def test_colaboraciones_previas_salen_de_la_cuenta(self):
        with mock.patch.object(b, "_colaboraciones_previas", return_value={"COLAB"}):
            r = b.comparables([pub("PROPIA"), pub("COLAB")], CFG, "2026-11")
        self.assertEqual([p["platform"] for p in r], ["ig_latam", "ig_latam_creadores"])

    def test_antes_del_cambio_no_se_toca(self):
        with mock.patch.object(b, "_colaboraciones_previas", return_value={"COLAB"}):
            r = b.comparables([pub("COLAB")], CFG, "2026-10")
        self.assertEqual(r[0]["platform"], "ig_latam")


if __name__ == "__main__":
    unittest.main()
