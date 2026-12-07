#!/usr/bin/env python3
"""Build del dashboard: lee Supabase, calcula las métricas de cada canal y
escribe un HTML estático por período (DATA embebida, sin llamadas en el front).

Salidas:
  /diagnostico/index.html      línea base
  /YYYY-MM/index.html          un reporte por mes
  /index.html                  redirige al período más reciente

Cada cuenta (canal del YAML) es un reporte independiente: el dashboard tiene
un selector de cuenta y nada se suma ni se compara entre cuentas.

Reglas de negocio (iguales al dashboard de Comapan):
  - Atípico = engagement > Q3 + 3×IQR de la cuenta en el período (ver split_outliers).
    Las métricas de cabecera, gráficas, ranking y tabla comparada usan SOLO
    publicaciones típicas (orgánico); las atípicas se listan aparte.
  - Deltas vs mes anterior: % en los KPIs, cambio absoluto en el ranking.
  - Zona horaria: America/Bogota.

Uso:
    python scripts/build_dashboard.py                  # todos los períodos
    python scripts/build_dashboard.py --period 2026-11
"""
from __future__ import annotations

import argparse
import html
import json
import os
import statistics
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pipeline.load.supabase_client import Supabase
from pipeline.transform import hallazgos_llm
from pipeline.util import periods as P
from pipeline.util.config import load_client
from pipeline.util.log import get_logger

log = get_logger("build")
ROOT = Path(__file__).resolve().parent.parent
TEMPLATE = ROOT / "templates" / "dashboard.html"
DOW = ["Lun", "Mar", "Mié", "Jue", "Vie", "Sáb", "Dom"]

# ─────────────────────────────────────────────────────────────
# Taxonomía de contenido (12 categorías) para una app de remesas
# ─────────────────────────────────────────────────────────────
TAG_TAXONOMY = {
    "promocion":    "tasa de cambio, descuento, envío gratis, código o bono",
    "producto":     "funcionalidad de la app, cómo funciona, seguridad, rapidez, destinos",
    "tutorial":     "paso a paso para enviar, registrarse o usar la app",
    "educacion":    "educación financiera, ahorro, tips de dinero, datos útiles",
    "testimonio":   "historia o reseña de un usuario real, UGC, caso de éxito",
    "comunidad":    "migración, identidad, familia a la distancia, cultura del país de origen",
    "estacional":   "fecha especial: día de la madre, navidad, fiestas patrias, black friday",
    "tendencia":    "meme, trend, audio viral, humor o cultura pop",
    "concurso":     "sorteo, giveaway, dinámica con premio",
    "interaccion":  "pregunta o encuesta a la audiencia sin premio",
    "marca":        "institucional: misión, valores, logros, equipo",
    "alianza":      "colaboración con influencer, creador u otra marca",
}

_KEYWORDS = [  # fallback cuando Gemini falla; español y portugués
    ("concurso",    ["sorteo", "giveaway", "sorteio", "concurso", "gana ", "ganhe", "premio", "prêmio"]),
    ("promocion",   ["tasa", "taxa", "descuento", "desconto", "gratis", "grátis", "código", "codigo",
                     "cupón", "cupom", "bono", "bônus", "promo", "oferta", "% "]),
    ("tutorial",    ["paso a paso", "passo a passo", "cómo enviar", "como enviar", "aprende a", "aprenda a",
                     "tutorial", "así de fácil", "simples assim"]),
    ("estacional",  ["día de la madre", "dia das mães", "navidad", "natal", "año nuevo", "ano novo",
                     "black friday", "independencia", "independência", "día del padre", "dia dos pais"]),
    ("testimonio",  ["testimonio", "depoimento", "historia de", "história de", "nos cuenta", "conta pra gente"]),
    ("educacion",   ["tip", "dica", "ahorr", "econom", "finanzas", "finanças", "sabías", "você sabia"]),
    ("interaccion", ["cuéntanos", "cuentanos", "comenta", "comente", "¿cuál", "qual ", "responde", "responda"]),
    ("comunidad",   ["familia", "família", "migrante", "imigrante", "distancia", "distância", "hogar", "lar"]),
    ("alianza",     ["colab", "parceria", "alianza", "junto a @", "junto com @"]),
    ("producto",    ["app", "envía", "envia", "transfer", "seguro", "rápido", "rapido"]),
]


def _guess_tag(caption: str) -> str:
    c = (caption or "").lower()
    for tag, words in _KEYWORDS:
        if any(w in c for w in words):
            return tag
    return "marca"


def tag_posts(posts: list[dict], cfg: dict, sb: Supabase | None, batch_size: int = 15) -> None:
    """Etiqueta con Gemini las publicaciones que aún no tienen categoría y la
    persiste en Supabase (cada publicación se clasifica una sola vez).

    Si Gemini falla, el lote usa el clasificador por palabras clave SOLO para este
    build (no se persiste), así el siguiente build vuelve a intentar con Gemini."""
    pending = [p for p in posts if not p.get("tag_primary")]
    print(f"  Categorías: {len(posts) - len(pending)} ya etiquetadas, {len(pending)} por etiquetar")
    if not pending:
        return

    api_key = os.environ.get("GEMINI_API_KEY")
    call = None
    if api_key:
        from pipeline.transform.llm_providers import gemini
        call = gemini.call
    else:
        print("  ⚠ Sin GEMINI_API_KEY: se usa el clasificador por palabras clave")

    labels = {ch["key"]: ch["label"] for ch in cfg["channels"]}
    taxonomy = "\n".join(f"- {k}: {v}" for k, v in TAG_TAXONOMY.items())
    system = (
        f"Clasificas publicaciones de redes sociales de {cfg['client']['descripcion_llm']}. "
        "Los captions pueden estar en español o portugués. "
        "Asigna a cada publicación UNA categoría primaria y entre 0 y 2 secundarias, "
        "usando SOLO esta taxonomía cerrada:\n" + taxonomy + "\n"
        "Usa 'marca' solo para contenido institucional; si habla de la app o de enviar dinero, "
        "prefiere 'producto', 'tutorial' o 'promocion'. "
        'Devuelve SOLO JSON: {"items":[{"i":0,"primary":"promocion","secondary":["tutorial"]}]}'
    )

    now_iso = datetime.now(timezone.utc).isoformat()
    fallos_seguidos = 0
    for start in range(0, len(pending), batch_size):
        batch = pending[start:start + batch_size]
        parsed = None
        if call and fallos_seguidos >= 2:
            print("  ⚠ Gemini no responde: el resto de lotes usa palabras clave en este build")
            call = None
        if call:
            lines = [f"#{i} [{labels.get(p['platform'], p['platform'])} · {p['type']}] "
                     f"{(p.get('caption') or '')[:400]}" for i, p in enumerate(batch)]
            try:
                parsed = json.loads(call(system, "Publicaciones:\n" + "\n".join(lines),
                                         max_tokens=8000, temperature=0.1))
                fallos_seguidos = 0
            except Exception as exc:
                fallos_seguidos += 1
                print(f"  ⚠ Lote {start // batch_size + 1}: Gemini falló ({str(exc)[:120]}); uso palabras clave")
        answers = {it.get("i"): it for it in (parsed or {}).get("items", []) if isinstance(it, dict)}

        rows = []
        for i, p in enumerate(batch):
            it = answers.get(i) or {}
            primary = str(it.get("primary") or "").lower().strip()
            de_gemini = primary in TAG_TAXONOMY
            if not de_gemini:
                primary = _guess_tag(p.get("caption"))
            secondary = [str(t).lower().strip() for t in (it.get("secondary") or [])]
            secondary = [t for t in secondary if t in TAG_TAXONOMY and t != primary][:2]
            p["tags"], p["tag_primary"] = [primary] + secondary, primary
            if de_gemini:
                rows.append({"id": p["id"], "tags": p["tags"], "tag_primary": primary, "tagged_at": now_iso})
        if sb is not None and rows:
            for r in rows:
                sb.update("posts", f"id=eq.{r['id']}",
                          {"tags": r["tags"], "tag_primary": r["tag_primary"], "tagged_at": r["tagged_at"]})
        print(f"  ✓ Lote {start // batch_size + 1}: {len(rows)}/{len(batch)} con Gemini (guardadas)")


# ─────────────────────────────────────────────────────────────
# Lectura
# ─────────────────────────────────────────────────────────────
def load_posts(sb: Supabase, client_id: str) -> list[dict]:
    # Supabase devuelve máximo 1000 filas por consulta: se pagina
    rows, page = [], 1000
    while True:
        chunk = sb.select("posts", filter=f"client_id=eq.{client_id}&order=id.asc&offset={len(rows)}",
                          columns="id,platform,url,type,caption,hashtags,likes,comments,shares,views,"
                                  "engagement,media_url,media_url_local,tags,tag_primary,posted_at,"
                                  "dueno:raw->>dueno,likes_ocultos:raw->>likes_ocultos",
                          limit=page)
        rows += chunk
        if len(chunk) < page:
            break
    out = []
    for r in rows:
        ts = P.to_bogota(r.get("posted_at"))
        if not ts:
            continue
        out.append({
            "id": r["id"], "platform": r.get("platform"), "url": r.get("url") or "",
            "type": r.get("type") or "post", "caption": r.get("caption") or "",
            "hashtags": r.get("hashtags") or [], "likes": r.get("likes") or 0,
            "comments": r.get("comments") or 0, "shares": r.get("shares") or 0,
            "views": r.get("views"), "engagement": r.get("engagement") or 0,
            "media_url": r.get("media_url_local") or r.get("media_url") or "",
            "tags": r.get("tags"), "tag_primary": r.get("tag_primary"), "ts": ts,
            "dueno": r.get("dueno"), "likes_ocultos": r.get("likes_ocultos") == "true",
        })
    return out


def _colaboraciones_previas(cfg: dict) -> set:
    path = ROOT / "config" / "clients" / f"{cfg['client']['id']}_colaboraciones_previas.json"
    return set(json.loads(path.read_text(encoding="utf-8")).get("codigos", {})) if path.exists() else set()


def comparables(posts: list[dict], cfg: dict, period: str) -> list[dict]:
    """Desde el cambio de método (separar_desde) los meses anteriores se comparan con la misma regla:
    las colaboraciones de antes pasan a <cuenta>_creadores. Kevin, 7-dic-2026: comparar SIEMPRE contra el mes anterior."""
    desde = (cfg.get("influencer_marketing") or {}).get("separar_desde")
    if not desde or period < desde:
        return posts
    previas, keys = _colaboraciones_previas(cfg), {ch["key"] for ch in cfg["channels"]}
    codigo = lambda p: p["url"].rstrip("/").rsplit("/", 1)[-1]
    return [{**p, "platform": f"{p['platform']}_creadores"} if p["platform"] in keys and codigo(p) in previas else p
            for p in posts]


def in_window(posts: list[dict], start, end) -> list[dict]:
    return [p for p in posts if start <= p["ts"] <= end]


def load_accounts(sb: Supabase, client_id: str, period: str, fallback: str) -> dict:
    rows = sb.select("accounts", filter=f"client_id=eq.{client_id}&period_id=eq.{period}")
    if not rows and period != fallback:
        rows = sb.select("accounts", filter=f"client_id=eq.{client_id}&period_id=eq.{fallback}")
    return {
        a["platform"]: {
            "username": a.get("username") or "",
            "nombre": a.get("display_name") or "",
            "bio": a.get("bio") or "",
            "seguidores": a.get("followers"),
            "siguiendo": a.get("following_n"),
            "posts_totales": a.get("posts_total"),
            "snapshot_fecha": (a.get("snapshot_at") or "")[:10],
        }
        for a in rows
    }


def followers_by_month(sb: Supabase, client_id: str) -> dict[str, dict[str, int]]:
    """{canal: {YYYY-MM: seguidores}}: la última medición disponible de cada mes.

    Instagram no expone el histórico de seguidores; la serie se arma con
      - followers_history: captura semanal + un punto por cada ingesta,
      - accounts: la captura de perfil de cada período,
      - config/clients/<cliente>_seguidores_extra.json: mediciones recuperadas
        de fuentes públicas (p. ej. archive.org) para meses sin captura propia.
    """
    points: list[tuple[str, str, int]] = []   # (canal, fecha ISO, seguidores)
    extra = ROOT / "config" / "clients" / f"{client_id}_seguidores_extra.json"
    if extra.exists():
        for pt in json.loads(extra.read_text(encoding="utf-8")).get("puntos", []):
            points.append((pt["cuenta"], pt["fecha"], int(pt["seguidores"])))
    for a in sb.select("accounts", filter=f"client_id=eq.{client_id}",
                       columns="platform,followers,snapshot_at"):
        if a.get("followers") is not None and a.get("snapshot_at"):
            ts = P.to_bogota(a["snapshot_at"])
            points.append((a["platform"], ts.date().isoformat(), a["followers"]))
    try:
        for h in sb.select("followers_history", filter=f"client_id=eq.{client_id}",
                           columns="platform,captured_on,followers", limit=10000):
            points.append((h["platform"], h["captured_on"], h["followers"]))
    except Exception as exc:  # la tabla se agregó después del esquema inicial
        print(f"  ⚠ followers_history no disponible: {str(exc)[:80]}")

    out: dict[str, dict[str, int]] = defaultdict(dict)
    for key, day, value in sorted(points, key=lambda p: p[1]):
        out[key][day[:7]] = value   # en orden de fecha: queda la última del mes
    return out


def monthly_trend(cfg: dict, key: str, all_posts: list[dict], followers: dict[str, int],
                  until: datetime, an: dict, max_months: int = 12) -> dict:
    """Serie mensual de una cuenta desde el inicio del diagnóstico hasta el fin del período."""
    d0 = datetime.fromisoformat(cfg["periods"]["diagnostico"]["starts_on"])
    months, y, m = [], d0.year, d0.month
    while (y, m) <= (until.year, until.month):
        months.append(f"{y:04d}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    months = months[-max_months:]

    now = datetime.now(P.BOGOTA)
    serie = {"labels": [], "parcial": [], "n_posts": [], "engagement_total": [],
             "engagement_promedio": [], "seguidores": [], "tasa": [], "tasa_aprox": []}
    known = sorted(followers.items())
    # El año solo se muestra cuando la serie cruza de un año a otro (Dic 26 → Ene 27)
    con_anio = len({m[:4] for m in months}) > 1
    for month in months:
        ms, me = P.window(cfg, month)
        b = channel_block([p for p in in_window(all_posts, ms, me) if p["platform"] == key], an, ms, me)
        seg = followers.get(month)
        # Tasa del mes: con los seguidores de ese mes o, si no hay captura, con la más cercana
        ref = seg if seg is not None else (min(known, key=lambda kv: abs(_month_diff(kv[0], month)))[1]
                                           if known else None)
        serie["labels"].append(MES_CORTO[int(month[5:])] + (f" {month[2:4]}" if con_anio else ""))
        serie["parcial"].append(ms <= now < me)
        serie["n_posts"].append(b["n_posts"])
        serie["engagement_total"].append(b["engagement_total"])
        serie["engagement_promedio"].append(b["engagement_promedio"])
        serie["seguidores"].append(seg)
        serie["tasa"].append(round(b["engagement_promedio"] / ref * 100, 3) if ref and b["n_posts"] else None)
        serie["tasa_aprox"].append(seg is None and ref is not None)
    return serie


def _month_diff(a: str, b: str) -> int:
    return (int(a[:4]) - int(b[:4])) * 12 + int(a[5:]) - int(b[5:])


# ─────────────────────────────────────────────────────────────
# Métricas por canal
# ─────────────────────────────────────────────────────────────
def _post_dict(p: dict) -> dict:
    return {
        "id": p["id"], "url": p["url"], "tipo": p["type"], "fecha": p["ts"].strftime("%Y-%m-%d"),
        "likes": p["likes"], "comentarios": p["comments"], "engagement": p["engagement"],
        "views": p.get("views"), "caption": p["caption"], "media_url": p["media_url"],
        "tags": p.get("tags"), "tag_primary": p.get("tag_primary"),
    }


def split_outliers(ps: list[dict], an: dict) -> tuple[list[dict], list[dict], float]:
    """(típicas, atípicas, umbral). Atípica = engagement > Q3 + k × IQR (k = 3 por defecto).

    Se usa el rango intercuartílico y no un múltiplo de la mediana porque el
    engagement de estas cuentas es muy disperso: con "5× mediana" LATAM marcaba
    el 25 % de sus piezas como atípicas. Con menos de 4 publicaciones no hay
    cuartiles fiables y no se marca ninguna.
    """
    if len(ps) < 4:
        return list(ps), [], 0
    e = sorted(p["engagement"] for p in ps)
    q1, q3 = e[int(0.25 * (len(e) - 1))], e[int(0.75 * (len(e) - 1))]
    threshold = max(q3 + an.get("outlier_iqr_k", 3) * (q3 - q1), an.get("outlier_floor", 5))
    atip = sorted([p for p in ps if p["engagement"] > threshold], key=lambda p: -p["engagement"])
    ids = {p["id"] for p in atip}
    return [p for p in ps if p["id"] not in ids], atip, threshold


def channel_block(ps: list[dict], an: dict, start, end) -> dict:
    typical, atip, threshold = split_outliers(ps, an)
    n = len(typical)
    engs = [p["engagement"] for p in typical]
    total = sum(engs)

    type_c, type_e = Counter(), Counter()
    day_c, day_e = [0] * 7, [0] * 7
    hour_c, hour_e = Counter(), Counter()
    week_c, week_e = Counter(), Counter()
    hm_c = [[0] * 24 for _ in range(7)]
    hm_e = [[0] * 24 for _ in range(7)]
    tag_c, tag_e = Counter(), Counter()
    hashtags = Counter()
    for p in typical:
        ts, e = p["ts"], p["engagement"]
        type_c[p["type"]] += 1; type_e[p["type"]] += e
        d, h = ts.weekday(), ts.hour
        day_c[d] += 1; day_e[d] += e
        hour_c[h] += 1; hour_e[h] += e
        hm_c[d][h] += 1; hm_e[d][h] += e
        wk = ts.date() - timedelta(days=ts.weekday())  # lunes de la semana
        week_c[wk] += 1; week_e[wk] += e
        if p.get("tag_primary"):
            tag_c[p["tag_primary"]] += 1; tag_e[p["tag_primary"]] += e
        for t in p.get("hashtags") or []:
            if t:
                hashtags[t.lower()] += 1

    types = sorted(type_c, key=lambda t: -type_c[t])
    hours = sorted(hour_c)
    # Todas las semanas del período, también las que no tuvieron publicaciones
    weeks, wk = [], start.date() - timedelta(days=start.weekday())
    while wk <= end.date():
        weeks.append(wk)
        wk += timedelta(days=7)
    views = [p["views"] for p in typical if p.get("views")]

    ranked = sorted(typical, key=lambda p: -p["engagement"])
    top_n = an.get("top_posts_n", 5)
    top = ranked[:top_n]
    rest = [p for p in ranked[top_n:] if p["engagement"] > 0]
    worst = sorted(rest, key=lambda p: p["engagement"])[:top_n]

    return {
        "n_posts": n,
        "n_atipicos": len(atip),
        "engagement_total": total,
        "engagement_promedio": round(total / n, 1) if n else 0,
        "engagement_mediana": sorted(engs)[n // 2] if n else 0,
        "likes_total": sum(p["likes"] for p in typical),
        "comentarios_total": sum(p["comments"] for p in typical),
        "views_total": sum(views) if views else None,
        "n_con_views": len(views),
        "by_type": {
            "labels": types,
            "counts": [type_c[t] for t in types],
            "engagement_promedio": [round(type_e[t] / type_c[t], 1) for t in types],
        },
        "by_day": {
            "labels": DOW, "counts": day_c,
            "engagement_promedio": [round(day_e[i] / day_c[i], 1) if day_c[i] else 0 for i in range(7)],
        },
        "by_hour": {
            "labels": [str(h) for h in hours],
            "counts": [hour_c[h] for h in hours],
            "engagement_promedio": [round(hour_e[h] / hour_c[h], 1) for h in hours],
        },
        "by_week": {"labels": week_labels(weeks, start.date()), "desde": [w.strftime("%d/%m") for w in weeks],
                    "counts": [week_c[w] for w in weeks], "engagement": [week_e[w] for w in weeks]},
        "by_day_hour": {
            "labels_dow": DOW,
            "matrix": [[round(hm_e[d][h] / hm_c[d][h], 1) if hm_c[d][h] else 0 for h in range(24)]
                       for d in range(7)],
            "counts": hm_c,
        },
        "tag_summary": dict(tag_c),
        "tag_engagement": {k: round(tag_e[k] / tag_c[k], 1) for k in tag_c},
        "top_hashtags": hashtags.most_common(an.get("top_hashtags_n", 10)),
        "captions_avg_len": round(sum(len(p["caption"]) for p in typical) / n, 1) if n else 0,
        "top5": [_post_dict(p) for p in top],
        "worst5": [_post_dict(p) for p in worst],
        # Solo las 5 atípicas con más engagement; el total va en n_atipicos
        "atipicos": [_post_dict(p) for p in atip[:top_n]],
        "outlier_threshold": threshold,
    }


MES_CORTO = ["", "Ene", "Feb", "Mar", "Abr", "May", "Jun", "Jul", "Ago", "Sep", "Oct", "Nov", "Dic"]


def _creators_extra(cfg: dict | None) -> dict:
    """Línea base y conversación de los creadores (config/clients/<cliente>_creadores.json), si existe."""
    if not cfg:
        return {}
    path = ROOT / "config" / "clients" / f"{cfg['client']['id']}_creadores.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def _creators_perfiles(cfg: dict | None) -> dict:
    """Foto, seguidores y nombre de cada creador (config/clients/<cliente>_perfiles.json; fotos en assets/creadores/).
    Se llenan desde el OptiPlex con el lector sin sesión (Instagram cambia los enlaces de sus fotos: se guardan aquí)."""
    if not cfg:
        return {}
    path = ROOT / "config" / "clients" / f"{cfg['client']['id']}_perfiles.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def competencia(client_id: str, period: str) -> dict | None:
    """Benchmark frente a la competencia (benchmark/<cliente>/<período>.json). Lo arma el OptiPlex sin Apify
    (~/ops/benchmark); si no hay archivo para el período, la pestaña Competencia no aparece."""
    path = ROOT / "benchmark" / client_id / f"{period}.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def creators_block(ps: list[dict], cfg: dict | None = None) -> dict:
    """Contenido de creadores: publicaciones de otras cuentas en colaboración con la cuenta.

    Va aparte de los KPIs de la cuenta (no se suma ni entra en promedios ni atípicas):
    una sola pieza de un creador grande movería todas las métricas propias.
    """
    rows = sorted(ps, key=lambda p: -(p["likes"] + p["comments"]))
    extra = _creators_extra(cfg)
    perfiles = _creators_perfiles(cfg)
    emv_v = ((cfg or {}).get("influencer_marketing") or {}).get("emv") or {}

    def emv(p):
        if not emv_v:
            return None
        return round(p["likes"] * emv_v.get("like", 0) + p["comments"] * emv_v.get("comentario", 0)
                     + p["shares"] * emv_v.get("compartido", 0))

    fichas: dict[str, dict] = {}
    for p in rows:
        h = p.get("dueno") or "—"
        f = fichas.setdefault(h, {"creador": h, "piezas": 0, "likes": 0, "comentarios": 0, "compartidos": 0,
                                  "vistas": 0, "comparacion": [], "conversacion": [], "perfil": perfiles.get(h, {})})
        f["piezas"] += 1
        f["likes"] += p["likes"]
        f["comentarios"] += p["comments"]
        f["compartidos"] += p["shares"]
        f["vistas"] += p.get("views") or 0
        code = p["url"].rstrip("/").rsplit("/", 1)[-1]
        for pz in (extra.get("creadores", {}).get(h, {}).get("piezas") or []):
            if pz["codigo"] == code and pz.get("veces") is not None:
                f["comparacion"].append({**pz, "url": p["url"]})
        f["conversacion"] += extra.get("conversacion", {}).get(code, [])
    for f in fichas.values():
        f["conversacion"] = sorted(f["conversacion"], key=lambda c: -c["likes"])[:3]
    total_emv = sum(emv(p) or 0 for p in rows) if emv_v else None
    return {
        "emv_total": total_emv,
        "emv_moneda": emv_v.get("moneda") if emv_v else None,
        "fichas": sorted(fichas.values(), key=lambda f: -(f["likes"] + f["comentarios"])),
        "n_publicaciones": len(rows),
        "n_creadores": len({p.get("dueno") for p in rows if p.get("dueno")}),
        "likes": sum(p["likes"] for p in rows),
        "comentarios": sum(p["comments"] for p in rows),
        "compartidos": sum(p["shares"] for p in rows),
        "con_likes_ocultos": sum(1 for p in rows if p.get("likes_ocultos")),
        "publicaciones": [{
            "creador": p.get("dueno"), "url": p["url"], "fecha": p["ts"].strftime("%Y-%m-%d"),
            "tipo": p["type"], "caption": p["caption"], "likes": None if p.get("likes_ocultos") else p["likes"],
            "comentarios": p["comments"], "compartidos": p["shares"], "views": p.get("views"), "emv": emv(p),
            "foto": (perfiles.get(p.get("dueno")) or {}).get("foto"),
        } for p in rows],
    }


def week_labels(mondays: list, period_start) -> list[str]:
    """'Jun S1', 'Jun S2', …: mes y número de semana dentro del mes (lunes a domingo)."""
    out, seen = [], Counter()
    for w in mondays:
        ref = max(w, period_start)
        seen[(ref.year, ref.month)] += 1
        out.append(f"{MES_CORTO[ref.month]} S{seen[(ref.year, ref.month)]}")
    return out


def category_analysis(ps: list[dict], an: dict) -> dict:
    """Mix y desempeño por categoría sobre las publicaciones típicas de UNA cuenta."""
    typical, _, _ = split_outliers(ps, an)
    rows = [{"cat": p["tag_primary"], "type": p["type"], "eng": p["engagement"]}
            for p in typical if p.get("tag_primary")]
    if not rows:
        return {}
    total = len(rows)
    global_mean = sum(r["eng"] for r in rows) / total
    counts = Counter(r["cat"] for r in rows)
    mix = [{"category": c, "count": k, "pct": round(k / total * 100, 1)} for c, k in counts.most_common()]
    cats = [m["category"] for m in mix]

    by_cat = defaultdict(list)
    for r in rows:
        by_cat[r["cat"]].append(r["eng"])
    perf = []
    for c, e in by_cat.items():
        perf.append({"category": c, "n": len(e), "mean": round(sum(e) / len(e), 1),
                     "median": statistics.median(e)})
    perf.sort(key=lambda x: -x["mean"])

    types = sorted({r["type"] for r in rows})
    cell = defaultdict(list)
    for r in rows:
        cell[(r["cat"], r["type"])].append(r["eng"])
    by_type = [[round(sum(cell[(c, t)]) / len(cell[(c, t)]), 1) if cell[(c, t)] else 0 for t in types]
               for c in cats]

    perf_by = {x["category"]: x["mean"] for x in perf}
    gaps = []
    for m in sorted([m for m in mix if m["pct"] < 10], key=lambda m: -perf_by[m["category"]])[:5]:
        avg = perf_by[m["category"]]
        if avg > global_mean:
            gaps.append({"category": m["category"], "pct_of_mix": m["pct"], "count": m["count"],
                         "avg_engagement": avg, "vs_global": round(avg / global_mean, 2)})
    return {
        "total_posts": total,
        "global_mean": round(global_mean, 1),
        "mix_global": mix,
        "performance": perf,
        "by_type": {"categories": cats, "cols": types, "matrix": by_type},
        "gaps": gaps,
    }


def _pct(cur, prev):
    if cur is None or prev is None:
        return None
    if prev == 0:
        return None if cur == 0 else 100.0
    return round((cur - prev) / prev * 100, 1)


def compute_deltas(b: dict, pb: dict, acc: dict, prev_acc: dict) -> dict:
    """Variación de UNA cuenta frente al mes anterior."""
    cf, pf = (acc or {}).get("seguidores"), (prev_acc or {}).get("seguidores")
    return {
        "n_posts_pct": _pct(b["n_posts"], pb["n_posts"]),
        "engagement_total_pct": _pct(b["engagement_total"], pb["engagement_total"]),
        "engagement_promedio_pct": _pct(b["engagement_promedio"], pb["engagement_promedio"]),
        "audience_pct": _pct(cf, pf),
        "audience_abs": (cf - pf) if (cf is not None and pf is not None) else None,
        # Los seguidores se comparan contra la medición anterior, no contra un tramo de días
        "audience_ref": (prev_acc or {}).get("snapshot_fecha") or None,
        "n_posts_abs": b["n_posts"] - pb["n_posts"],
        "engagement_total_abs": b["engagement_total"] - pb["engagement_total"],
        "engagement_promedio_abs": round(b["engagement_promedio"] - pb["engagement_promedio"], 1),
    }


def _fmt(n) -> str:
    return f"{n:,.0f}".replace(",", ".")


def resumen_html(ch: dict, b: dict, acc: dict, periodo: str) -> str:
    """Párrafo del resumen ejecutivo de UNA cuenta, solo con datos del período."""
    if not b["n_posts"]:
        return f"Sin publicaciones típicas de <strong>@{ch['handle']}</strong> en {periodo}."
    txt = (f"<strong>En {periodo}, @{ch['handle']} publicó {b['n_posts']} piezas orgánicas "
           f"({_fmt(b['engagement_total'])} interacciones, {_fmt(b['engagement_promedio'])} por publicación).</strong>")
    seg = (acc or {}).get("seguidores")
    if seg:
        er = f"{b['engagement_promedio'] / seg * 100:.2f}".replace(".", ",")
        txt += f" Con {_fmt(seg)} seguidores, su tasa de engagement es {er} %."
    tp = b["by_type"]
    if len(tp["labels"]) > 1:
        best = tp["labels"][tp["engagement_promedio"].index(max(tp["engagement_promedio"]))]
        txt += f" El formato que más conecta es {TYPE_ES.get(best, best).lower()}."
    if b["n_atipicos"]:
        n = b["n_atipicos"]
        txt += (f" {n} {'publicaciones atípicas' if n != 1 else 'publicación atípica'} "
                f"(posible pauta) se analiza{'n' if n != 1 else ''} aparte.")
    return txt


TYPE_ES = {"Image": "la foto", "Sidecar": "el carrusel", "Video": "el reel"}
TYPE_EN = {"Image": "photos", "Sidecar": "carousels", "Video": "reels"}


def _fmt_en(n) -> str:
    return f"{n:,.0f}"


def resumen_html_en(ch: dict, b: dict, acc: dict, periodo: str) -> str:
    """Versión en inglés del resumen automático de métricas."""
    if not b["n_posts"]:
        return f"No regular posts from <strong>@{ch['handle']}</strong> in {periodo}."
    txt = (f"<strong>In {periodo}, @{ch['handle']} published {b['n_posts']} organic posts "
           f"({_fmt_en(b['engagement_total'])} interactions, {_fmt_en(b['engagement_promedio'])} per post).</strong>")
    seg = (acc or {}).get("seguidores")
    if seg:
        txt += f" With {_fmt_en(seg)} followers, its engagement rate is {b['engagement_promedio'] / seg * 100:.2f}%."
    tp = b["by_type"]
    if len(tp["labels"]) > 1:
        best = tp["labels"][tp["engagement_promedio"].index(max(tp["engagement_promedio"]))]
        txt += f" The best-performing format is {TYPE_EN.get(best, best)}."
    if b["n_atipicos"]:
        n = b["n_atipicos"]
        txt += f" {n} outlier post{'s' if n != 1 else ''} (likely paid) {'are' if n != 1 else 'is'} analyzed separately."
    return txt


# ─────────────────────────────────────────────────────────────
# Render
# ─────────────────────────────────────────────────────────────
def _js(obj) -> str:
    # "</" escapado para que ningún caption cierre el <script>
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")


def client_meta(cfg: dict) -> dict:
    return {
        "name": cfg["client"]["name"],
        "brand": cfg["branding"],
        "diagnostico_id": cfg["periods"]["diagnostico"]["id"],
        "channels": [{k: ch.get(k) for k in ("key", "platform", "label", "label_en", "short", "handle", "url", "color")}
                     for ch in cfg["channels"]],
    }


def render(cfg: dict, data: dict, meta: dict, out: Path) -> None:
    html = TEMPLATE.read_text(encoding="utf-8")
    for marker, value in (("__CLIENT__", client_meta(cfg)), ("__REPORT_META__", meta), ("__DATA__", data)):
        if marker not in html:
            raise RuntimeError(f"Falta el marcador {marker} en {TEMPLATE.name}")
        html = html.replace(marker, _js(value), 1)
    html = (html.replace("{{CLIENT_NAME}}", cfg["client"]["name"])
                .replace("{{BRAND_PRIMARY}}", cfg["branding"]["primary"]))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8")
    print(f"  ✓ {out.relative_to(ROOT)} ({len(html) // 1024} KB)")


def active_channels(cfg: dict, period: str) -> list[dict]:
    """Canales que existen en el período: una cuenta con `desde: YYYY-MM` no aparece antes (ni en el diagnóstico)."""
    diag = cfg["periods"]["diagnostico"]["id"]
    return [ch for ch in cfg["channels"]
            if not ch.get("desde") or (period != diag and period >= ch["desde"])]


def build_period(cfg, sb, all_posts, period, available) -> bool:
    cfg = {**cfg, "channels": active_channels(cfg, period)}
    client_id = cfg["client"]["id"]
    diag_id = cfg["periods"]["diagnostico"]["id"]
    an = cfg.get("analytics", {})
    start, end = P.window(cfg, period)
    print(f"\n═══ {P.label(cfg, period)} ({start.date()} → {end.date()}) ═══")

    posts = in_window(all_posts, start, end)
    by_ch = {ch["key"]: [p for p in posts if p["platform"] == ch["key"]] for ch in cfg["channels"]}
    for ch in cfg["channels"]:
        print(f"  {ch['label']}: {len(by_ch[ch['key']])} publicaciones en el período")

    # Solo se etiquetan las publicaciones de las cuentas (no las de creadores)
    tag_posts([p for p in posts if p["platform"] in by_ch], cfg, sb)

    accounts = load_accounts(sb, client_id, period, diag_id)
    # En un mes en curso la cadencia se mide sobre los días transcurridos
    now = datetime.now(P.BOGOTA)
    corte = min(end, now) if now >= start else end
    days = (corte.date() - start.date()).days + 1
    semanas = round(days / 7, 1)

    prev = P.previous(cfg, period)
    prev_label = P.label(cfg, prev) if prev else None
    prev_label_en = P.label_en(cfg, prev) if prev else None
    parcial = None
    if prev:
        ps, pe = P.window(cfg, prev)
        if start <= now < end:
            # Mes en curso: se compara contra los mismos días del mes anterior (1 al N),
            # no contra el mes completo. N = último día con datos (fecha de la ingesta).
            fechas = [a["snapshot_fecha"] for a in accounts.values() if a.get("snapshot_fecha")]
            hasta = min(datetime.fromisoformat(max(fechas)).date(), now.date()) if fechas else now.date()
            dias = max((hasta - start.date()).days + 1, 1)
            pe = min(pe, ps + timedelta(days=dias) - timedelta(seconds=1))
            mes_es, mes_en = MES_CORTO[pe.month].lower(), P.MONTHS_EN[pe.month][:3]
            prev_label = f"1 {mes_es}" if pe.day == 1 else f"1–{pe.day} {mes_es}"
            prev_label_en = f"{mes_en} 1" if pe.day == 1 else f"{mes_en} 1–{pe.day}"
            parcial = {"hasta": hasta.isoformat(), "dias": dias}
        prev_posts = in_window(comparables(all_posts, cfg, period), ps, pe)
        prev_acc = load_accounts(sb, client_id, prev, diag_id)

    followers_hist = followers_by_month(sb, client_id)

    # Cada cuenta es un reporte independiente: nada se suma ni se mezcla entre cuentas
    channels = {}
    for ch in cfg["channels"]:
        key = ch["key"]
        b = channel_block(by_ch[key], an, start, end)
        b["account"] = accounts.get(key) or {}
        if b["account"].get("seguidores") is None:
            # Sin publicaciones en el período la ingesta no trae el perfil: se usa la
            # última medición de seguidores (captura semanal) hasta el fin del período
            hist = {m: v for m, v in followers_hist.get(key, {}).items() if m <= end.strftime("%Y-%m")}
            if hist:
                b["account"] = {**b["account"], "seguidores": hist[max(hist)]}
        b["tendencia"] = monthly_trend(cfg, key, comparables(all_posts, cfg, period), followers_hist.get(key, {}), end, an)
        b["category_analysis"] = category_analysis(by_ch[key], an)
        b["deltas"] = None
        if prev:
            pb = channel_block([p for p in prev_posts if p["platform"] == key], an, ps, pe)
            # Sin publicaciones el mes anterior (cuenta nueva, p. ej. RD) no hay contra qué comparar: no se muestra «+100 %»
            b["deltas"] = compute_deltas(b, pb, b["account"], prev_acc.get(key)) if pb.get("n_posts") else None
        if (cfg.get("influencer_marketing") or {}).get("separar_desde") == period and not _colaboraciones_previas(cfg):
            # Mes del cambio de método sin la lista de colaboraciones previas: la comparación sería ruido
            b["deltas"] = None
            b["cambio_metodo"] = True
        b["resumen_html"] = resumen_html(ch, b, b["account"], P.short_label(cfg, period))
        b["resumen_html_en"] = resumen_html_en(ch, b, b["account"], P.short_label_en(cfg, period))
        b["creadores"] = creators_block([p for p in posts if p["platform"] == f"{key}_creadores"], cfg)
        channels[key] = b

    data = {
        "generated_at": datetime.now(P.BOGOTA).strftime("%d/%m/%Y"),
        "periodo_id": period,
        "periodo_label": P.label(cfg, period),
        "periodo_short": P.short_label(cfg, period),
        "periodo_label_en": P.label_en(cfg, period),
        "periodo_short_en": P.short_label_en(cfg, period),
        "prev_label_en": prev_label_en,
        "comparacion_parcial": parcial,
        "is_baseline": period == diag_id,
        "prev_label": prev_label,
        "ventana": {"desde": start.date().isoformat(), "hasta": end.date().isoformat()},
        "semanas": semanas,
        "channels": channels,
        "competencia": competencia(client_id, period),
    }

    # Audiencia exportada de Instagram (edad, género, países, ciudades): archivo opcional por cliente
    aud_path = ROOT / "config" / "clients" / f"{client_id}_audiencia.json"
    if aud_path.exists():
        aud = json.loads(aud_path.read_text(encoding="utf-8"))
        for ch in cfg["channels"]:
            if aud.get(ch["key"]):
                channels[ch["key"]]["audiencia"] = {"edades": aud["edades"], **aud[ch["key"]]}

    # Hallazgos: los escritos por el analista (hallazgos/<cliente>/<período>.json)
    # tienen prioridad; si no hay, se generan con Gemini.
    manual_path = ROOT / "hallazgos" / client_id / f"{period}.json"
    manual = json.loads(manual_path.read_text(encoding="utf-8")) if manual_path.exists() else {}
    for ch in cfg["channels"]:
        if manual.get(ch["key"]):
            m = manual[ch["key"]]
            en = m.get("en") or {}
            # Los insights aprobados reemplazan el resumen automático de métricas
            if m.get("insights"):
                channels[ch["key"]]["resumen_html"] = insights_html(m["insights"])
            if en.get("insights"):
                channels[ch["key"]]["resumen_html_en"] = insights_html(en["insights"])
            # Kevin, 7-dic-2026: resumen ejecutivo compacto, un solo párrafo sin numeración (manda sobre la lista)
            if m.get("parrafo"):
                channels[ch["key"]]["resumen_html"] = parrafo_html(m["parrafo"])
            if en.get("parrafo"):
                channels[ch["key"]]["resumen_html_en"] = parrafo_html(en["parrafo"])
            # Puntos clave de las pestañas Publicaciones y Categorías
            for campo, clave in (("puntos_publicaciones", "puntos_pub"), ("puntos_categorias", "puntos_cat")):
                channels[ch["key"]][clave] = m.get(campo) or None
                channels[ch["key"]][f"{clave}_en"] = en.get(campo) or None
            omitir = ("en", "puntos_publicaciones", "puntos_categorias", "parrafo")
            channels[ch["key"]]["hallazgos_llm"] = {k: v for k, v in m.items() if k not in omitir} | {"_meta": {"model": "analista"}}
            channels[ch["key"]]["hallazgos_en"] = ({k: v for k, v in en.items() if k not in ("insights", *omitir)}
                                                  if en.get("hallazgos_top") else None)
            print(f"  ✓ hallazgos {ch['key']}: del archivo {manual_path.relative_to(ROOT)}")
            continue
        try:
            channels[ch["key"]]["hallazgos_llm"] = hallazgos_llm.generate(
                data, ch, cfg, os.environ.get("GEMINI_API_KEY"))
        except Exception as exc:
            print(f"  ⚠ hallazgos_llm {ch['key']} falló: {exc}")
            channels[ch["key"]]["hallazgos_llm"] = None

    meta = {"current": period, "available": available}
    folder = "diagnostico" if period == diag_id else period
    render(cfg, data, meta, ROOT / folder / "index.html")
    return True


def parrafo_html(texto: str) -> str:
    return f'<p class="insights-p">{html.escape(texto)}</p>'


def insights_html(insights: list[dict]) -> str:
    return "<ol class=\"insights\">" + "".join(
        f"<li><strong>{html.escape(i['titulo'])}.</strong> {html.escape(i['texto'])}</li>"
        for i in insights) + "</ol>"


def write_landing(latest_url: str) -> None:
    (ROOT / "index.html").write_text(
        '<!doctype html><html lang="es"><head><meta charset="utf-8">'
        f'<meta http-equiv="refresh" content="0; url={latest_url}">'
        '<meta name="robots" content="noindex"><title>Dashboard</title></head>'
        f'<body><a href="{latest_url}">Ir al reporte</a><script async src="/gc.js"></script></body></html>\n',
        encoding="utf-8")
    print(f"  ✓ index.html → {latest_url}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--client", default="sendwave")
    parser.add_argument("--period", default="all")
    args = parser.parse_args()

    cfg = load_client(args.client)
    client_id = cfg["client"]["id"]
    diag_id = cfg["periods"]["diagnostico"]["id"]
    sb = Supabase()

    period_ids = sorted({r["id"] for r in sb.select("periods", filter=f"client_id=eq.{client_id}")},
                        key=lambda p: P.sort_key(cfg, p))
    if not period_ids:
        print("✗ No hay períodos en Supabase. Corre primero la ingesta del diagnóstico.")
        return 1
    available = [{"id": p, "label": P.label(cfg, p), "label_en": P.label_en(cfg, p),
                  "url": "/diagnostico/" if p == diag_id else f"/{p}/"} for p in period_ids]
    targets = period_ids if args.period == "all" else [args.period]

    all_posts = load_posts(sb, client_id)
    print(f"Publicaciones en Supabase: {len(all_posts)} · períodos: {period_ids}")

    ok = 0
    for period in targets:
        try:
            ok += build_period(cfg, sb, all_posts, period, available)
        except Exception as exc:
            import traceback
            traceback.print_exc()
            print(f"  ✗ {period} falló: {exc}")
    # La raíz abre el período fijado en la configuración (landing_period) o, si no hay, el más reciente
    fijo = cfg["periods"].get("landing_period")
    landing = next((a for a in available if a["id"] == fijo), available[-1])
    write_landing(landing["url"])
    print(f"\n═══ {ok}/{len(targets)} períodos generados ═══")
    return 0 if ok == len(targets) else 1


if __name__ == "__main__":
    sys.exit(main())
