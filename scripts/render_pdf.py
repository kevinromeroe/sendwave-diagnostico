#!/usr/bin/env python3
"""render_pdf.py — Renderiza los informes HTML a PDF limpio con Chromium.

Genera un PDF por cuenta del período indicado (ej. 2026-11/reporte-ig_latam.pdf) con los gráficos
ya dibujados: cada pestaña es una página igual a la web (como un print), con el enlace al sitio al pie.
Resuelve el "PDF deforme" que produce el diálogo de impresión del navegador.

Por defecto renderiza el mes actual (zona Bogotá) y, en los primeros 7 días
del mes, también el anterior (cierre de mes). Se pueden pasar períodos
explícitos para regenerar meses viejos puntualmente.

Requiere un servidor HTTP sirviendo la raíz del repo en localhost:8000
(el workflow lo levanta con `python -m http.server 8000`).

Uso:
    python scripts/render_pdf.py            # AUTO: mes actual (+ anterior los días 1–7)
    python scripts/render_pdf.py 2026-07    # un mes específico
    python scripts/render_pdf.py 2026-06 2026-07 diagnostico   # varios (backfill)
"""
import os
import sys
import datetime
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = os.environ.get("PDF_BASE_URL", "http://localhost:8000")


def periodos_auto():
    """Mes actual (Bogotá) + el anterior si estamos en los primeros 7 días.

    Mismo criterio que la ingesta (cierre de mes), con la fecha de hace 12 h
    para absorber los retrasos del cron de GitHub. Los meses sin carpeta
    (p. ej. antes del primer reporte mensual) se saltan en render().
    """
    tz = datetime.timezone(datetime.timedelta(hours=-5))  # America/Bogota, sin DST
    ref = datetime.datetime.now(tz) - datetime.timedelta(hours=12)
    periods = [ref.strftime("%Y-%m")]
    if ref.day <= 7:
        prev = ref.replace(day=1) - datetime.timedelta(days=1)
        periods.insert(0, prev.strftime("%Y-%m"))
    return periods


def _open(page, url):
    try:
        page.goto(url, wait_until="networkidle", timeout=60000)
    except Exception as exc:
        print(f"  ⚠ networkidle timeout ({exc}); continúo igual")
    page.wait_for_timeout(3000)  # dejar que Chart.js dibuje la pestaña inicial


SITIO = "https://sendwave.datalitica.com.co"
CLIENTE = "sendwave"
sys.path.insert(0, str(Path(__file__).resolve().parent))
import render_ejecutivo  # noqa: E402
ANCHO, MARGEN = 1400, 40

# Kevin, 7-dic-2026: el PDF debe verse IGUAL a la web, como un print (el contrato pide enviar el PDF).
# Cada pestaña = una página del alto de su contenido, capturada tal como se ve en pantalla, con la cabecera
# de la marca arriba y al pie «Para más información, visite <enlace>» (el enlace se puede abrir).
# El generador anterior (A4 en modo impresión) está en el historial de git (commit anterior a este cambio).
PREPARAR = """([tabs, labels, link, pie]) => {
  const top = document.querySelector('.topbar'), acc = document.querySelector('.account-bar'), main = document.getElementById('main');
  tabs.forEach((t, i) => {
    const s = document.getElementById('tab-' + t);
    s.style.display = 'block'; s.classList.add('active');
    const head = document.createElement('div'); head.className = 'pp-head';
    head.appendChild(top.cloneNode(true)); head.appendChild(acc.cloneNode(true));
    head.querySelectorAll('.pdf-btn, .lang-switch, .period-selector, .menu-toggle').forEach(e => e.remove());
    const crumb = document.createElement('div'); crumb.className = 'pp-crumb'; crumb.textContent = labels[i]; head.appendChild(crumb);
    s.prepend(head);
    const foot = document.createElement('div'); foot.className = 'pp-foot';
    foot.innerHTML = `${pie[0]} <a href="${link}">${link.replace('https://', '').split('?')[0]}</a> · ${pie[1]} ${i + 1} ${pie[2]} ${tabs.length} · ${labels[i]}`;
    s.appendChild(foot);
  });
  [...document.body.children].forEach(e => { if (e !== main && e.tagName !== 'SCRIPT' && e.tagName !== 'STYLE') e.style.display = 'none'; });
  [...main.children].forEach(e => { if (!e.classList.contains('tab')) e.style.display = 'none'; });
  tabs.forEach(t => main.appendChild(document.getElementById('tab-' + t)));
  document.querySelectorAll('section.tab').forEach(e => { if (!tabs.includes(e.id.slice(4))) e.style.display = 'none'; });
  const css = document.createElement('style');
  css.textContent = `.pp-head{margin:-1px 0 24px} .pp-head>.topbar,.pp-head>.account-bar{position:static!important;top:auto!important;z-index:auto!important}
    .pp-crumb{font:600 12px Inter,sans-serif;letter-spacing:.12em;text-transform:uppercase;color:#808080;padding:18px 0 0}
    .pp-foot{margin-top:36px;padding:14px 0 6px;border-top:1px solid #ECE6DA;font:13px Inter,sans-serif;color:#555}
    .pp-foot a{color:#3C0F19;font-weight:700} main{padding-top:0!important;padding-bottom:0!important;margin-bottom:0!important}
    body{padding:0!important} section.tab{margin:0 auto!important;padding-bottom:0!important}`;
  document.body.appendChild(css);
  document.querySelectorAll('canvas').forEach(cv => { try { const c = Chart.getChart(cv); if (c) { c.resize(); c.update('none'); } } catch (e) {} });
}"""
ESPERAR_IMAGENES = """() => { document.querySelectorAll('img[loading=lazy]').forEach(i => i.loading = 'eager');
  return Promise.race([Promise.all([...document.images].map(i => i.complete ? null : new Promise(r => { i.onload = i.onerror = r; }))),
                       new Promise(r => setTimeout(r, 20000))]); }"""


def _pdf_de_capturas(browser, paginas, link, out):
    """Arma el PDF: una hoja por captura, del tamaño exacto de la captura, con margen blanco y el enlace del pie encima."""
    q = browser.new_page(viewport={"width": ANCHO, "height": 1000})
    css = "body{margin:0;background:#fff} .pg{position:relative;overflow:hidden;background:#fff} .pg img{display:block;width:100%;height:100%} .pg a{position:absolute;display:block}"
    css += "".join(f"@page p{i} {{ size: {w + 2 * MARGEN:.0f}px {h + 2 * MARGEN:.0f}px; margin: 0; }} "
                   f".pg{i}{{page:p{i}; width:{w:.0f}px; height:{h:.0f}px; padding:{MARGEN}px}}"
                   for i, (_, w, h, *_r) in enumerate(paginas))
    cuerpo = "".join(f'<div class="pg pg{i}"><img src="data:image/jpeg;base64,{d}"><a href="{link}" '
                     f'style="left:{x + MARGEN:.0f}px;top:{y + MARGEN:.0f}px;width:{lw:.0f}px;height:{lh:.0f}px"></a></div>'
                     for i, (d, w, h, x, y, lw, lh) in enumerate(paginas))
    q.set_content(f"<style>{css}</style>{cuerpo}")
    q.wait_for_timeout(1500)
    q.pdf(path=str(out), print_background=True, prefer_css_page_size=True)
    q.close()


def render(periods):
    """Un PDF por período, cuenta e idioma: <período>/reporte-<cuenta>[-en].pdf"""
    import base64
    with sync_playwright() as p:
        browser = p.chromium.launch(args=["--no-sandbox", "--disable-dev-shm-usage"])
        for per in periods:
            if not (Path(per) / "index.html").exists():
                print(f"  ⚠ {per}/index.html no existe — lo salto")
                continue
            page = browser.new_page(viewport={"width": ANCHO, "height": 1000})
            _open(page, f"{BASE}/{per}/")
            accounts = page.evaluate("() => CLIENT.channels.map(c => c.key)")
            page.close()
            for acc, lang in [(a, lg) for a in accounts for lg in ("es", "en")]:
                q = f"?cuenta={acc}" + ("&lang=en" if lang == "en" else "")
                url, link = f"{BASE}/{per}/{q}", f"{SITIO}/{per}/{q}"
                pie = (["For more information, visit", "Page", "of"] if lang == "en"
                       else ["Para más información, visite", "Página", "de"])
                out = Path(per) / f"reporte-{acc}{'-en' if lang == 'en' else ''}.pdf"
                # Kevin, 14-dic-2026: si la cuenta tiene informe ejecutivo para el período, el PDF es SOLO la presentación
                if render_ejecutivo.pdf(browser, BASE, CLIENTE, per, acc, lang, link, out):
                    print(f"  ✓ {out} ({out.stat().st_size // 1024} KB, presentación ejecutiva)")
                    continue
                print(f"→ Renderizando {url}")
                page = browser.new_page(viewport={"width": ANCHO, "height": 1000}, device_scale_factor=1.5)
                page.emulate_media(media="screen")
                _open(page, url)
                tabs = page.eval_on_selector_all("nav.tabs button[data-tab]:not([hidden])", "els => els.map(e => e.dataset.tab)")
                labels = page.eval_on_selector_all("nav.tabs button[data-tab]:not([hidden])", "els => els.map(e => e.textContent.trim())")
                for tab in tabs:   # cada pestaña activa como en la web, para que sus gráficos se dibujen
                    try:
                        page.click(f'nav.tabs button[data-tab="{tab}"]', timeout=4000)
                        page.wait_for_timeout(900)
                    except Exception as exc:
                        print(f"  ⚠ no pude activar pestaña '{tab}': {exc}")
                page.evaluate(ESPERAR_IMAGENES)
                page.evaluate(PREPARAR, [tabs, labels, link, pie])
                page.wait_for_timeout(2500)
                paginas = []
                for t in tabs:
                    el = page.locator(f"#tab-{t}")
                    box, lk = el.bounding_box(), page.locator(f"#tab-{t} .pp-foot a").bounding_box()
                    img = el.screenshot(type="jpeg", quality=82)
                    paginas.append((base64.b64encode(img).decode(), box["width"], box["height"],
                                    lk["x"] - box["x"], lk["y"] - box["y"], lk["width"], lk["height"]))
                page.close()
                out = Path(per) / f"reporte-{acc}{'-en' if lang == 'en' else ''}.pdf"
                _pdf_de_capturas(browser, paginas, link, out)
                print(f"  ✓ {out} ({out.stat().st_size // 1024} KB, {len(paginas)} páginas)")
        browser.close()


def main():
    periods = sys.argv[1:] or periodos_auto()
    print(f"Períodos a renderizar: {periods}")
    render(periods)
    print("\n[DONE] PDF(s) generado(s).")


if __name__ == "__main__":
    main()
