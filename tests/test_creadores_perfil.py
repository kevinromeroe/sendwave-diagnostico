"""Fichas de creadores con foto, seguidores y nombre (Kevin aprobó el diseño el 7-dic-2026)."""
import datetime as dt
import unittest
from unittest import mock

import scripts.build_dashboard as b


def pub(dueno, code, likes=10):
    return {"dueno": dueno, "url": f"https://www.instagram.com/p/{code}/", "likes": likes, "comments": 1, "shares": 0,
            "views": 100, "ts": dt.datetime(2026, 11, 5), "type": "Video", "caption": ""}


class Pruebas(unittest.TestCase):
    def test_ficha_y_publicacion_llevan_el_perfil(self):
        perf = {"ana": {"seguidores": 1200, "nombre": "Ana", "foto": "/assets/creadores/ana.jpg"}}
        with mock.patch.object(b, "_creators_perfiles", return_value=perf):
            r = b.creators_block([pub("ana", "AAA"), pub("beto", "BBB", 5)], {"client": {"id": "x"}})
        self.assertEqual(r["fichas"][0]["perfil"], perf["ana"])
        self.assertEqual(r["fichas"][1]["perfil"], {})          # sin foto: la plantilla pone la inicial
        self.assertEqual(r["publicaciones"][0]["foto"], "/assets/creadores/ana.jpg")
        self.assertIsNone(r["publicaciones"][1]["foto"])


if __name__ == "__main__":
    unittest.main()
