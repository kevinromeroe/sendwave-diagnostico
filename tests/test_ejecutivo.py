"""Informe ejecutivo: el contenido de noviembre está completo en los dos idiomas y la presentación se arma (Kevin, 14-dic-2026)."""
import unittest
import scripts.render_ejecutivo as r


class Pruebas(unittest.TestCase):
    def test_noviembre_latam_y_brasil_en_dos_idiomas(self):
        for cuenta in ("ig_latam", "ig_brasil"):
            d = r.contenido("sendwave", "2026-11", cuenta)
            for lang in ("es", "en"):
                html = r.deck(d, lang, "https://x/")
                self.assertGreaterEqual(html.count('<section class="s'), 7)
                self.assertNotIn("Para validar", html)                          # lámina interna, quitada (14-dic)
                self.assertIn('class="ct"', html)                               # competencia con tabla
                self.assertLess(html.index('class="ct"'), html.rindex("<table>"))  # el plan de acción va al final
                self.assertEqual(html.count('class="post '), 6)          # 3 mejores + 3 peores, con imagen
        self.assertIsNone(r.contenido("sendwave", "2026-11", "ig_rd"))  # RD: sigue el print del dashboard

    def test_ventana_9nov_9dic_solo_propias(self):
        for cuenta in ("ig_latam", "ig_brasil"):
            d = r.contenido("sendwave", "2026-11", cuenta)
            for lang in ("es", "en"):
                self.assertNotIn("colab", d[lang]["kpis"])                     # sin colaboraciones (cliente, 14-dic)
                html = r.deck(d, lang, "https://x/")
                self.assertIn("9", d[lang]["periodo"]); self.assertIn('class="nota vent"', html)
                self.assertNotIn("franknarra", html.split("SendWave frente")[0] if lang == "es" else html.split("SendWave versus")[0])

    def test_solo_latam_lleva_meta(self):
        self.assertTrue(r.contenido("sendwave", "2026-11", "ig_latam")["es"]["meta"])
        self.assertFalse(r.contenido("sendwave", "2026-11", "ig_brasil")["es"].get("meta"))


if __name__ == "__main__":
    unittest.main()
