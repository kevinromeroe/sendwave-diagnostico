"""Pestaña Competencia: el build carga benchmark/<cliente>/<período>.json (Kevin aprobó el 7-dic-2026)."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import scripts.build_dashboard as b


class Pruebas(unittest.TestCase):
    def test_carga_el_archivo_del_periodo(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "benchmark" / "sendwave"; p.mkdir(parents=True)
            (p / "2026-11.json").write_text(json.dumps({"cuentas": [{"handle": "x"}]}))
            with mock.patch.object(b, "ROOT", Path(d)):
                self.assertEqual(b.competencia("sendwave", "2026-11"), {"cuentas": [{"handle": "x"}]})
                self.assertIsNone(b.competencia("sendwave", "2026-10"))   # sin archivo: la pestaña no aparece


if __name__ == "__main__":
    unittest.main()
