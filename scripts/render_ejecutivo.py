#!/usr/bin/env python3
"""render_ejecutivo.py — Informe ejecutivo en formato presentación (láminas 16:9) para el botón PDF.

Kevin, 14-dic-2026: el PDF de cada cuenta es SOLO la presentación ejecutiva (resultados frente al mes anterior con
publicaciones propias y colaboraciones, meta, hallazgos, mejores y peores publicaciones, plan de acción, competencia y
temas a validar). El contenido de cada cuenta vive en ejecutivo/<cliente>/<período>-<cuenta>.json (es/en).
Si una cuenta no tiene ese archivo (p. ej. RD), su PDF sigue siendo el print del dashboard (render_pdf.py).
"""
import html
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
E = html.escape
W, H = 1600, 900
UI = {
    "es": dict(conf="Confidencial para SendWave", mas="Para más información", res="Resultados", vs="frente al mes anterior",
               seg="Seguidores al 9 dic", prop="Publicaciones propias (todas, incluye atípicas)", col="Colaboraciones con creadores",
               meta="Meta de diciembre", porconf="Por confirmar", meta_d="seguidores al 31 de diciembre", hoy="Seguidores al 9 dic",
               faltan="Faltan", nec="Ritmo necesario", ritmo="Ritmo de noviembre", hz="Hallazgos", bien="Lo que funcionó", frena="Lo que frena",
               mp="Mejores y peores", mpr="Publicaciones propias", mejores="Las 3 mejores publicaciones", peores="Las 3 peores publicaciones",
               inter="interacciones", plan="Plan de acción", plan_r="Diciembre y enero", acc="Acción", dato="Dato", cuando="Cuándo", mide="Cómo se mide",
               comp="Competencia", val="Para validar", val_t="Lo que necesitamos confirmar", tapa="{n}: qué pasó y qué hacemos",
               periodo="1 al 30 de noviembre de 2026", interacc="Interacciones = me gusta + comentarios.",
               comp_t="SendWave frente a su competencia en noviembre", cnota="Perfiles públicos, noviembre", cta="Cuenta", cseg="Seguidores", cpub="Publicaciones",
               cint="Interacción típica", ctasa="Tasa", cvis="Vistas típicas por reel",
               ctnota="Perfiles leídos el {f}. Para comparar igual contra igual, incluye todo lo publicado en cada perfil, también colaboraciones."),
    "en": dict(conf="Confidential for SendWave", mas="For more information", res="Results", vs="versus the previous month",
               seg="Followers on Dec 9", prop="Own posts (all, including outliers)", col="Creator collaborations",
               meta="December goal", porconf="To be confirmed", meta_d="followers by December 31", hoy="Followers on Dec 9",
               faltan="Remaining", nec="Required pace", ritmo="November pace", hz="Findings", bien="What worked", frena="What holds it back",
               mp="Best and worst", mpr="Own posts", mejores="Top 3 posts", peores="Bottom 3 posts",
               inter="interactions", plan="Action plan", plan_r="December and January", acc="Action", dato="Data point", cuando="When", mide="How it is measured",
               comp="Competitors", val="To validate", val_t="What we need to confirm", tapa="{n}: what happened and what we do",
               periodo="November 1 to 30, 2026", interacc="Interactions = likes + comments.",
               comp_t="SendWave versus its competitors in November", cnota="Public profiles, November", cta="Account", cseg="Followers", cpub="Posts",
               cint="Typical engagement", ctasa="Rate", cvis="Typical views per reel",
               ctnota="Profiles read on {f}. To compare like for like, it includes everything posted on each profile, collaborations too."),
}
CSS = """
*{box-sizing:border-box} body{margin:0;background:#fff;font-family:'Inter',-apple-system,Arial,sans-serif;color:#111}
@page{size:%dpx %dpx;margin:0}
.s{width:%dpx;height:%dpx;padding:64px 80px 40px;display:flex;flex-direction:column;gap:26px;break-after:page;position:relative;overflow:hidden;background:#fff}
.s:last-child{break-after:auto}
.run{display:flex;justify-content:space-between;align-items:center;border-bottom:4px solid #FFEC00;padding-bottom:12px;font-size:16px;letter-spacing:.08em;text-transform:uppercase;color:#3C0F19;font-weight:700}
.foot{margin-top:auto;display:flex;justify-content:space-between;font-size:16px;color:#6f6a63;border-top:1px solid #ECE6DA;padding-top:12px}
.foot a{color:#3C0F19;font-weight:700}
h1{font:64px/1.02 'Anton',Impact,sans-serif;margin:0;color:#3C0F19;letter-spacing:.5px}
.cover{background:#3C0F19;color:#fff;justify-content:space-between}
.cover .eb{color:#FFEC00;font-weight:700;letter-spacing:.14em;font-size:18px;text-transform:uppercase}
.cover h1{color:#fff;font-size:96px;max-width:1300px} .cover p{margin:10px 0 0;font-size:24px;color:#eadfe1}
.cover .band{background:#FFEC00;color:#3C0F19;font-weight:700;padding:12px 18px;border-radius:6px;align-self:flex-start;font-size:20px;text-decoration:none}
.kg{display:grid;grid-template-columns:330px 1fr;gap:18px;flex:1}
.ks{background:#3C0F19;color:#fff;border-radius:16px;padding:28px;display:flex;flex-direction:column;gap:8px;justify-content:center}
.ks small{font-size:16px;letter-spacing:.08em;text-transform:uppercase;color:#f0d9dc;font-weight:600} .ks b{font:72px/1 'Anton',Impact,sans-serif} .ks span{font-size:20px;color:#f0d9dc}
.grp{display:flex;flex-direction:column;gap:10px} .lab{font-size:16px;letter-spacing:.08em;text-transform:uppercase;color:#3C0F19;font-weight:700}
.k3{display:grid;grid-template-columns:repeat(3,1fr);gap:14px}
.k{border:1px solid #ECE6DA;border-radius:14px;padding:18px 20px;display:flex;flex-direction:column;gap:4px}
.k small{font-size:15px;letter-spacing:.08em;text-transform:uppercase;color:#7a7570;font-weight:600} .k b{font:44px/1.05 'Anton',Impact,sans-serif}
.k span{font-size:17px;font-weight:600} .up{color:#1e6b2a} .down{color:#b3261e}
.res{font-size:20px;line-height:1.5;color:#333;margin:0}
.big{font:150px/1 'Anton',Impact,sans-serif;color:#3C0F19}
.two{display:grid;grid-template-columns:1fr 1fr;gap:40px;align-items:center;flex:1}
.mb{background:#FAF6EC;border-radius:18px;padding:32px;display:flex;flex-direction:column;gap:16px}
.row{display:flex;justify-content:space-between;font-size:24px} .row b{font-weight:700}
.bar{height:22px;background:#e4ddcf;border-radius:11px;overflow:hidden} .bar i{display:block;height:100%%;background:#3C0F19}
.tag{display:inline-block;background:#FFEC00;color:#3C0F19;font-size:15px;font-weight:700;padding:4px 10px;border-radius:5px;letter-spacing:.04em;text-transform:uppercase}
ul.hz{margin:0;padding-left:30px;display:flex;flex-direction:column;gap:22px;font-size:30px;line-height:1.35} ul.hz li::marker{color:#3C0F19}
.mp{display:grid;grid-template-columns:1fr 1fr;gap:28px} .mp>div{display:flex;flex-direction:column;gap:14px}
.mp h4{margin:0;font-size:22px} .mp h4.b{color:#1e6b2a} .mp h4.w{color:#b3261e}
.post{display:grid;grid-template-columns:110px 90px 1fr;gap:16px;align-items:center;border:1px solid #ECE6DA;border-radius:14px;padding:12px 16px;text-decoration:none;color:inherit}
.post.b{border-left:6px solid #1e6b2a} .post.w{border-left:6px solid #b3261e}
.post img{width:110px;height:110px;object-fit:cover;border-radius:10px;background:#FAF6EC}
.post .n{font:40px/1 'Anton',Impact,sans-serif;color:#3C0F19;text-align:center}
.post .c{font-size:18px;color:#444} .post .c b{display:block;color:#111;font-size:16px} .post .c em{display:block;font-style:normal;color:#6f6a63;font-size:16px}
.nota{font-size:17px;color:#555;margin:0}
table{border-collapse:collapse;width:100%%;font-size:20px} th,td{padding:14px 16px;border-bottom:1px solid #ECE6DA;text-align:left;vertical-align:top}
thead th{background:#3C0F19;color:#fff;font-size:16px;letter-spacing:.06em;text-transform:uppercase;font-weight:600}
.hil{display:flex;flex-direction:column;gap:18px}
.hi{display:grid;grid-template-columns:1fr auto;gap:28px;align-items:center;border:1px solid #ECE6DA;border-left:6px solid #1e6b2a;border-radius:14px;padding:14px 20px}
.hi p{margin:0;font-size:28px;line-height:1.3} .hims{display:flex;gap:10px} .hims img{width:120px;height:120px;object-fit:cover;border-radius:10px;display:block;background:#FAF6EC}
h1.sm{font-size:48px}
.hvl{display:flex;flex-direction:column;gap:12px;flex:1}
.hv{display:grid;grid-template-columns:400px 1fr;gap:24px;align-items:center;border:1px solid #ECE6DA;border-left:6px solid #b3261e;border-radius:14px;padding:12px 18px}
.hv p{margin:0;font-size:23px;line-height:1.3}
.vc{display:flex;gap:18px;align-items:center} .vg{flex:1;display:flex;flex-direction:column;gap:3px;min-width:0}
.vtt{font-size:15px;letter-spacing:.06em;text-transform:uppercase;color:#7a7570;font-weight:600;margin-bottom:2px}
.vb{display:grid;grid-template-columns:170px 1fr 80px;gap:10px;align-items:center;font-size:17px}
.vl{color:#444;white-space:nowrap;overflow:hidden;text-overflow:ellipsis} .vt{height:14px;background:#F2EDE3;border-radius:7px;overflow:hidden}
.vt i{display:block;height:100%%;background:#c4bbb0;border-radius:7px} .vt i.hl{background:#3C0F19} .vb b{font-size:17px;text-align:right}
.sp{width:100%%;height:130px} .sp text{font-size:15px;fill:#7a7570;font-family:Inter,Arial,sans-serif} .sp text.sv{fill:#3C0F19;font-weight:700}
.vi{display:flex;flex-direction:column;gap:4px;align-items:flex-end} .vi .hims img{width:84px;height:84px} .vn{font-size:14px;color:#7a7570;max-width:270px;text-align:right}
table.ct{font-size:18px} table.ct td,table.ct th{padding:9px 14px} table.ct .r{text-align:right} table.ct tr.sw td{background:#fffbd6} table.ct td span{color:#6f6a63;font-size:15px}
ul.chz{margin:0;padding-left:24px;display:flex;flex-direction:column;gap:8px;font-size:18px;line-height:1.35} ul.chz b{color:#3C0F19}
.res{font-size:19px} .nota.vent{font-size:15px;color:#6f6a63;border-top:1px solid #ECE6DA;padding-top:8px}
.txt{font-size:26px;line-height:1.5;color:#333;margin:0}
.val{border:3px dashed #FFEC00;background:#fffbe0;border-radius:16px;padding:24px 28px;font-size:26px;line-height:1.5}
""" % (W, H, W, H)


def visual(v: dict) -> str:
    """Gráfica pequeña (barras horizontales o serie) y, si hay, las publicaciones que la ilustran."""
    g = ""
    if v.get("barras"):
        mx = max(b[1] for b in v["barras"]) or 1
        g = "".join(f'<div class="vb"><span class="vl">{E(b[0])}</span><span class="vt"><i class="{"hl" if b[3] else ""}" style="width:{max(1.5, b[1] / mx * 100):.1f}%"></i></span>'
                    f'<b>{E(b[2])}</b></div>' for b in v["barras"])
    elif v.get("serie"):
        ys = [y for _, y in v["serie"]]; lo, hi = min(ys), max(ys); w, h = 620, 130
        pts = [(20 + i * (w - 40) / (len(ys) - 1), 30 + (hi - y) / ((hi - lo) or 1) * (h - 60)) for i, y in enumerate(ys)]
        poly = " ".join(f"{x:.1f},{y:.1f}" for x, y in pts)
        labs = "".join(f'<text x="{x:.1f}" y="{h - 4}" text-anchor="middle">{E(v["serie"][i][0])}</text>' for i, (x, _) in enumerate(pts) if i in (0, len(pts) - 1) or i % 2 == 0)
        vals = "".join(f'<text x="{x:.1f}" y="{y - 8:.1f}" text-anchor="middle" class="sv">{v["serie"][i][1]:,}</text>'.replace(",", ".") for i, (x, y) in enumerate(pts) if i in (0, 1, len(pts) - 1))
        g = (f'<svg viewBox="0 0 {w} {h}" class="sp"><polyline points="{poly}" fill="none" stroke="#3C0F19" stroke-width="3"/>'
             + "".join(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="4" fill="#3C0F19"/>' for x, y in pts) + labs + vals + "</svg>")
    ims = "".join(f'<a href="https://www.instagram.com/p/{E(i["codigo"])}/"><img src="{E(i["imagen"])}" alt=""></a>' for i in v.get("imagenes") or [])
    nota = f'<small class="vn">{E(v["img_nota"])}</small>' if v.get("img_nota") else ""
    return (f'<div class="vc"><div class="vg"><span class="vtt">{E(v.get("titulo", ""))}</span>{g}</div>'
            + (f'<div class="vi"><div class="hims">{ims}</div>{nota}</div>' if ims else "") + "</div>")


def deck(d: dict, lang: str, link: str) -> str:
    t, c = UI[lang], d[lang]
    foot = f'<div class="foot"><span>{t["conf"]}</span><span>{t["mas"]}: <a href="{E(link)}">sendwave.datalitica.com.co/2026-11/</a></span></div>'
    run = lambda a, b: f'<div class="run"><span>{a}</span><span>{b}</span></div>'
    sl = lambda a, b, inner: f'<section class="s">{run(a, b)}{inner}{foot}</section>'
    k = c["kpis"]
    fila = lambda xs: "".join(f'<div class="k"><small>{E(a)}</small><b>{b}</b><span class="{cl}">{E(dl)}</span></div>' for a, b, dl, cl in xs)
    out = [f'<section class="s cover"><div class="eb">SendWave · Datalítica</div><div><h1>{E(t["tapa"].format(n=c["nombre"]))}</h1>'
           f'<p>{E(c["handle"])} · {E(c.get("periodo") or t["periodo"])}</p></div><a class="band" href="{E(link)}">{t["mas"]}: sendwave.datalitica.com.co/2026-11/</a></section>']
    out.append(sl(f'1 · {t["res"]}', t["vs"], f'<h1>{E(c["titulos"][0])}</h1><div class="kg"><div class="ks"><small>{t["seg"]}</small><b>{k["seg"][0]}</b><span>{E(k["seg"][1])}</span></div>'
                  f'<div class="grp"><span class="lab">{E(k.get("lab1", t["prop"]))}</span><div class="k3">{fila(k["propias"])}</div><span class="lab">{E(k.get("lab2", t["col"]))}</span><div class="k3">{fila(k.get("reels") or k["colab"])}</div></div></div>'
                  f'<p class="res">{E(c["resumen"])}</p>' + (f'<p class="nota vent">{E(c["nota_ventana"])}</p>' if c.get("nota_ventana") else "")))
    n = 2
    if c.get("meta"):
        m = c["meta"]
        out.append(sl(f'{n} · {t["meta"]}', f'<span class="tag">{t["porconf"]}</span>', f'<div class="two"><div><div class="big">{m["meta"]}</div><p class="txt">{t["meta_d"]}</p></div>'
                      f'<div class="mb"><div class="row"><span>{t["hoy"]}</span><b>{m["hoy"]}</b></div><div class="bar"><i style="width:{m["pct"]}%"></i></div>'
                      f'<div class="row"><span>{t["faltan"]}</span><b>{m["faltan"]}</b></div><div class="row"><span>{t["nec"]}</span><b>{m["nec"]}</b></div>'
                      f'<div class="row"><span>{t["ritmo"]}</span><b>{m["ritmo"]}</b></div></div></div>'))
        n += 1
    for clave, lt, ti in (("bien", t["bien"], 1), ("frena", t["frena"], 2)):
        imgs = c.get(f"{clave}_imagenes")
        vis = c.get(f"{clave}_visual")
        if vis:   # Kevin, 14-dic-2026: el hallazgo con algo visual que lo respalde (gráfica y publicaciones)
            filas = "".join(f'<div class="hv"><p>{E(x)}</p>{visual(v)}</div>' for x, v in zip(c[clave], vis))
            out.append(sl(f'{n} · {t["hz"]}', lt, f'<h1 class="sm">{E(c["titulos"][ti])}</h1><div class="hvl">{filas}</div>'))
            n += 1
            continue
        if imgs:   # Kevin, 14-dic-2026: cada hallazgo con las imágenes de sus publicaciones
            filas = "".join(f'<div class="hi"><p>{E(x)}</p><div class="hims">' + "".join(
                f'<a href="https://www.instagram.com/p/{E(i["codigo"])}/"><img src="{E(i["imagen"])}" alt=""></a>' for i in g) + "</div></div>"
                for x, g in zip(c[clave], imgs))
            out.append(sl(f'{n} · {t["hz"]}', lt, f'<h1>{E(c["titulos"][ti])}</h1><div class="hil">{filas}</div>'))
        else:
            out.append(sl(f'{n} · {t["hz"]}', lt, f'<h1>{E(c["titulos"][ti])}</h1><ul class="hz">' + "".join(f"<li>{E(x)}</li>" for x in c[clave]) + "</ul>"))
        n += 1
    card = lambda p, cl: (f'<a class="post {cl}" href="https://www.instagram.com/p/{E(p["codigo"])}/"><img src="{E(p.get("imagen") or "")}" alt="">'
                          f'<span class="n">{p["interacciones"]}</span><span class="c"><b>{E(p["cuando"])}</b>{E(p["texto"])}<em>{E(p["extra"] or t["inter"])}</em></span></a>')
    out.append(sl(f'{n} · {t["mp"]}', t["mpr"], f'<h1 class="sm">{E(c["titulos"][3])}</h1><div class="mp"><div><h4 class="b">{t["mejores"]}</h4>' + "".join(card(p, "b") for p in c["mejores"]) +
                  f'</div><div><h4 class="w">{t["peores"]}</h4>' + "".join(card(p, "w") for p in c["peores"]) + f'</div></div><p class="nota">{E(c["mp_nota"])} {t["interacc"]}</p>'))
    n += 1
    # Competencia: tabla del segmento + hallazgos (Kevin, 14-dic-2026)
    bm_p = ROOT / "benchmark" / cliente_de(d) / f"{d.get('periodo', '2026-11')}.json"
    if bm_p.exists() and d.get("cuenta"):
        bm = json.loads(bm_p.read_text(encoding="utf-8")); seg = bm["segmentos"].get(d["cuenta"]) or {}
        filas = [next(x for x in bm["cuentas"] if x["handle"] == h) for h in [seg.get("cuenta"), *seg.get("competidores", [])] if any(x["handle"] == h for x in bm["cuentas"])]
        from decimal import Decimal, ROUND_HALF_UP
        red = lambda v, dec: Decimal(str(v)).quantize(Decimal(1).scaleb(-dec), rounding=ROUND_HALF_UP)   # 0,045 → 0,05 (igual que los textos)
        num = (lambda v, dec=0: "—" if v is None else (f"{red(v, dec):,.{dec}f}".replace(",", "X").replace(".", ",").replace("X", ".") if lang == "es" else f"{red(v, dec):,.{dec}f}"))
        tabla = (f'<table class="ct"><thead><tr><th>{t["cta"]}</th><th class="r">{t["cseg"]}</th><th class="r">{t["cpub"]}</th><th class="r">{t["cint"]}</th><th class="r">{t["ctasa"]}</th><th class="r">{t["cvis"]}</th></tr></thead><tbody>'
                 + "".join(f'<tr class="{"sw" if x["sendwave"] else ""}"><td><b>{E(x["nombre"])}</b> <span>@{E(x["handle"])}</span></td><td class="r">{num(x["seguidores"])}</td><td class="r">{x["publicaciones"]}</td>'
                           f'<td class="r">{num(x["interaccion_mediana"])}</td><td class="r">{num(x["tasa"], 2)} %</td><td class="r">{num(x["vistas_mediana"])}</td></tr>' for x in filas)
                 + "</tbody></table>")
        hz = "<ul class=\"chz\">" + "".join(f"<li><b>{E(h['titulo'])}</b> {E(h['texto'])}</li>" for h in c.get("comp_hz", [])) + "</ul>"
        out.append(sl(f'{n} · {t["comp"]}', t["cnota"], f'<h1 class="sm">{t["comp_t"]}</h1>{tabla}<p class="nota">{t["ctnota"].format(f=bm.get("leido", ""))}</p>{hz}'))
    else:
        out.append(sl(f'{n} · {t["comp"]}', t["comp"], f'<p class="txt">{E(c["comp"])}</p>'))
    n += 1
    # El plan de acción cierra la presentación (Kevin, 14-dic-2026); la lámina «Para validar» se quitó (es interna)
    out.append(sl(f'{n} · {t["plan"]}', t["plan_r"], f'<table><thead><tr><th>{t["acc"]}</th><th>{t["dato"]}</th><th>{t["cuando"]}</th><th>{t["mide"]}</th></tr></thead><tbody>' +
                  "".join(f"<tr><td>{E(a)}</td><td>{E(b)}</td><td>{E(cu)}</td><td>{E(me)}</td></tr>" for a, b, cu, me in c["plan"]) + "</tbody></table>"))
    fuentes = '<link href="https://fonts.googleapis.com/css2?family=Anton&family=Inter:wght@400;500;600;700&display=swap" rel="stylesheet">'
    return f'<!doctype html><html lang="{lang}"><head><meta charset="utf-8">{fuentes}<style>{CSS}</style></head><body>{"".join(out)}</body></html>'


def cliente_de(d: dict) -> str:
    return d.get("cliente", "sendwave")


def contenido(cliente: str, periodo: str, cuenta: str) -> dict | None:
    p = ROOT / "ejecutivo" / cliente / f"{periodo}-{cuenta}.json"
    if not p.exists():
        return None
    d = json.loads(p.read_text(encoding="utf-8"))
    return {**d, "cliente": cliente, "periodo": periodo, "cuenta": cuenta}


def pdf(browser, base: str, cliente: str, periodo: str, cuenta: str, lang: str, link: str, out: Path) -> bool:
    """Escribe el PDF de la presentación si la cuenta tiene contenido para el período. Devuelve False si no lo tiene."""
    d = contenido(cliente, periodo, cuenta)
    if not d or lang not in d:
        return False
    tmp = ROOT / f".ejecutivo-{periodo}-{cuenta}-{lang}.html"   # en la raíz para que las imágenes /assets/... carguen
    tmp.write_text(deck(d, lang, link), encoding="utf-8")
    try:
        page = browser.new_page(viewport={"width": W, "height": H})
        page.goto(f"{base}/{tmp.name}", wait_until="networkidle", timeout=60000)
        page.wait_for_timeout(1500)
        page.pdf(path=str(out), print_background=True, prefer_css_page_size=True)
        page.close()
    finally:
        tmp.unlink(missing_ok=True)
    return True
