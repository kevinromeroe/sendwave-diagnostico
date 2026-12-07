"""Cada vista del dashboard compara solo su cuenta de SendWave (Kevin, 7-dic-2026)."""
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class Pruebas(unittest.TestCase):
    def test_segmentos_de_noviembre(self):
        d = json.loads((ROOT / "benchmark/sendwave/2026-11.json").read_text(encoding="utf-8"))
        handles = {c["handle"] for c in d["cuentas"]}
        for vista, seg in d["segmentos"].items():
            self.assertIn(seg["cuenta"], handles)
            self.assertTrue(seg["hallazgos"] and len(seg["hallazgos_en"]) == len(seg["hallazgos"]))
        self.assertEqual(d["segmentos"]["ig_latam"]["cuenta"], "sendwaveapp_latam")
        self.assertEqual(d["segmentos"]["ig_brasil"]["cuenta"], "sendwaveappbrasil")
        for seg in d["segmentos"].values():   # cada competidor del segmento tiene sus datos
            self.assertTrue(set(seg["competidores"]) <= handles)
        self.assertIn("taptapsendlatam", d["segmentos"]["ig_latam"]["competidores"])
        self.assertIn("westernunionbrasil", d["segmentos"]["ig_brasil"]["competidores"])


if __name__ == "__main__":
    unittest.main()
