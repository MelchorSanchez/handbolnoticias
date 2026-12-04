import logging
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import httpx
from bs4 import BeautifulSoup

from classifier import resolve_sections
from db import get_connection, init_db, insert_article, is_title_duplicate, article_exists
from fetcher import fetch_all, load_sources, _parse_date_text, _now, HEADERS, TIMEOUT
from renderer import render_all
from translator import translate_article, retranslate_pending, translate_pending_with_claude
from podcasts import main as render_podcasts
from results import main as render_results
from source_health import report as report_source_health
from audit_articles import GARBAGE_RE

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger(__name__)


_BLACKLIST_PATH = Path(__file__).resolve().parent.parent / "config" / "url_blacklist.txt"

# URL fragments that signal commercial/non-editorial content — filtered for ALL sources
_COMMERCIAL_URL_FRAGMENTS = (
    "/abono", "/abonos", "/abonnement", "/campagne-abonnement",
    "/billetterie", "/dauerkarte", "/fanshop", "/fan-shop",
    "/merchandise", "/tienda-oficial", "/shop/",
    "/sponsor", "/patrocin",
    "/ticketverkauf", "/einzelticket", "/tickets/", "/ticket-",
    "/entradas/", "/venta-entradas", "/compra-entradas",
    "/billetes/", "/taquilla",
    "/campus/", "/campus-balonmano", "/campus-handball",
    "/summer-camp", "/verano-handball",
)

# Title keywords that signal commercial/promotional content — filtered for CLUB sources only
_CLUB_COMMERCIAL_TITLE_KWS = (
    "abono", "abonado", "abonados", "hazte abonado", "renueva tu abono",
    "campaña de abonos", "campagne abonnement", "dauerkarte",
    "patrocinador", "patrocina ", "nuevo patrocinador", "acuerdo de patrocinio",
    "sponsor oficial", "esponsor", "naming rights",
    "abonnement", "abonnements",
    "venta de entradas", "compra tus entradas", "entradas ya disponibles",
    "ticketverkauf", "einzelticket", "tickets available", "buy tickets",
    "billetterie ouverte", "billetes disponibles",
    "campus de balonmano", "campus de handball", "campus de verano",
    "campus handball", "summer camp", "handball camp",
    "clinic de balonmano", "clínica de balonmano",
    "jornada de puertas abiertas", "puertas abiertas",
    "fiesta fin de temporada", "cena de gala", "gala de",
    "inscripcion al campus", "inscripción al campus",
    "asamblea general", "convocatoria de asamblea", "junta directiva",
    "junta general", "hauptversammlung", "assemblée générale",
)

# URL fragments that signal routine weekend result roundups — filtered for CLUB sources only
# Keep narrow: only clearly routine report patterns, NOT general youth/base content
_CLUB_BASE_URL_FRAGMENTS = (
    "/akademie-rueckblick", "/akademie-ruckblick",
    "/wochenrueckblick", "/wochenruckblick",
    "/nachwuchs-wochenende",
)

# Title keywords that signal routine weekend result roundups — filtered for CLUB sources only
_CLUB_BASE_TITLE_KWS = (
    "rueckblick zum wochenende", "rückblick zum wochenende",
    "nachwuchs-wochenende", "wochenendbericht nachwuchs",
)

# Title keywords that signal sorteos/regalos, donaciones benéficas o patrocinios —
# filtrado global (no solo clubes). Se evita la palabra "sorteo" a secas porque en
# balonmano casi siempre se refiere al sorteo oficial de una competición (Champions,
# Mundial, Copa...), que sí es noticia editorial real.
import re as _re

# Title pattern that signals a weekend fixture-listing post (calendario del próximo
# fin de semana para todos los equipos del club, no crónica de un partido concreto)
# — filtrado para fuentes de club. Visto repetidamente en HCEivissa-web: "Partidos
# del 17 y 18 de Octubre", "Partidos de la base 16 y 17 de Mayo"...
_CLUB_FIXTURE_LIST_TITLE_RE = _re.compile(
    r"^partidos (del|de la base) \d{1,2} y \d{1,2} de ", _re.IGNORECASE
)

_AFFILIATE_RE = _re.compile(
    r"an[aá]lisis y compar(ativa|aci[oó]n) de l(os|as) (\w+ )?mejores",
    _re.IGNORECASE,
)
_GIVEAWAY_RE = _re.compile(
    r"gana \d* ?entradas|gana entradas|sorteamos (un|una|entradas)|"
    r"n[uú]mero premiado|boleto premiado|billete premiado",
    _re.IGNORECASE,
)
# Programa de iniciación para los más pequeños (babyhand en Francia, de 3 a 5
# años): murales de valores, "mes del babyhand", jornadas de psicomotricidad.
# Es promoción y dinamización de la federación, no noticia deportiva — filtrado
# global, lo publican las federaciones, no solo los clubes. Se deja fuera
# "minihand"/"minibalonmano": ahí sí hay torneos con crónica.
_GRASSROOTS_PROMO_RE = _re.compile(
    r"baby ?-? ?hand(ball)?|baby ?balonmano",
    _re.IGNORECASE,
)
_CHARITY_RE = _re.compile(
    r"donan |donaci[oó]n de|donaciones|acto ben[eé]fico|gala ben[eé]fica|"
    r"recaudaci[oó]n ben[eé]fica|solidari|refugio para mujeres",
    _re.IGNORECASE,
)
# Tramos de URL de la sección de otro deporte en un diario. NO se incluye
# /futbol/: en Mundo Deportivo los artículos del balonmano del Barça viven en
# /futbol/fc-barcelona/.
_OTHER_SPORT_URL_FRAGMENTS = (
    "/ciclismo/", "/cyclisme/", "/tenis/", "/golf/", "/motogp/", "/motor/",
    "/formula-1/", "/formula1/", "/atletismo/", "/natacion/", "/nataci",
    "/padel/", "/p-del/", "/baloncesto/", "/basket/", "/rugby/", "/beisbol/",
    "/voleibol/", "/waterpolo/", "/boxeo/", "/mma/",
    # ojo: NO "/esports/" — es "deportes" en catalán (eixdiari.cat/esports/...)
)
_HANDBALL_RE = _re.compile(
    r"balonmano|handball|handbol|handboll|h[aá]ndbol|hentbol|h[aá]zen|asobal|"
    r"guerreras iberdrola|bundesliga de balonmano",
    _re.IGNORECASE,
)

_SPONSOR_RE = _re.compile(
    r"patrocinador|patrocina |patrocinio|nuevo patrocinador|acuerdo de patrocinio|"
    r"sponsor oficial|esponsor|naming rights|title sponsor|hauptsponsor|trikotsponsor",
    _re.IGNORECASE,
)


def _should_skip_article(article: dict) -> bool:
    """Return True if the article should be dropped before inserting."""
    url = article.get("url", "").lower()
    title_raw = article.get("title_orig") or article.get("title") or ""
    title = title_raw.lower()
    is_club = article.get("source_name", "").lower().endswith("-web")

    # Global: scrape corrupto (páginas de error 500/404, captcha, "just a moment"...)
    if GARBAGE_RE.search(title_raw) or GARBAGE_RE.search(article.get("summary") or ""):
        return True

    # Global: commercial URL patterns
    if any(frag in url for frag in _COMMERCIAL_URL_FRAGMENTS):
        return True

    # Global: artículo de otro deporte. Los scrapers de secciones de diario
    # arrastran recomendados del lateral ("Impactante fichaje de Primoz Roglic"
    # entró desde mundodeportivo.com/balonmano), y "fichaje" o "renueva" en el
    # titular los clasifica como si fueran de balonmano. Solo se descarta si
    # además el texto no menciona el deporte: /futbol/fc-barcelona/ y /canarias/
    # son la ruta de artículos de balonmano reales en Mundo Deportivo.
    if (any(frag in url for frag in _OTHER_SPORT_URL_FRAGMENTS)
            and not _HANDBALL_RE.search(f"{title_raw} {article.get('summary') or ''}")):
        return True

    # Global: sorteos/regalos, donaciones benéficas, patrocinios
    if _GIVEAWAY_RE.search(title_raw) or _CHARITY_RE.search(title_raw) or _SPONSOR_RE.search(title_raw):
        return True

    # Global: promoción del programa de iniciación infantil (babyhand)
    if _GRASSROOTS_PROMO_RE.search(title_raw):
        return True

    # Global: listicle SEO/afiliado ("análisis y comparativa de los mejores productos...")
    if _AFFILIATE_RE.search(title_raw):
        return True

    # Club sources: commercial title keywords
    if is_club and any(kw in title for kw in _CLUB_COMMERCIAL_TITLE_KWS):
        return True

    # Club sources: base/youth routine report URL patterns
    if is_club and any(frag in url for frag in _CLUB_BASE_URL_FRAGMENTS):
        return True

    # Club sources: base/youth routine report title keywords
    if is_club and any(kw in title for kw in _CLUB_BASE_TITLE_KWS):
        return True

    # Club sources: weekend fixture-listing post (calendario, no crónica)
    if is_club and _CLUB_FIXTURE_LIST_TITLE_RE.search(title):
        return True

    return False


def _load_blacklist() -> set:
    if not _BLACKLIST_PATH.exists():
        return set()
    urls = set()
    for line in _BLACKLIST_PATH.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            urls.add(line.rstrip("/"))
    return urls


_DETAIL_DATE_SELECTORS = [
    "time[datetime]",
    "meta[property='article:published_time']",
    "span.artdate",
    "span.span-date",
    ".itemDateCreated",
    ".entry-date",
    ".lte-post-date",
]

_DETAIL_DATE_SOURCES = {"BalonmanoInfo", "MiBalonmano", "CatHandbol", "Porrino-web", "PallamanoItalia", "HCEivissa-web"}


def _fix_detail_dates(conn):
    """For newly inserted articles without real dates, fetch the detail page."""
    rows = conn.execute("""
        SELECT id, url, source_name FROM articles
        WHERE source_name IN ('BalonmanoInfo','MiBalonmano','CatHandbol','MundoDeportivo-Balonmano','HCEivissa-web','CeskaTelevize-Hazena','PlzenskyDenik-Hazena','MBL-Handbolti','NTVSpor-Hentbol','AjansSpor-Hentbol')
          AND substr(published, 1, 10) = substr(fetched_at, 1, 10)
          AND fetched_at > datetime('now', '-48 hours')
    """).fetchall()
    if not rows:
        return
    logger.info("Fixing dates for %d recently inserted articles via detail pages", len(rows))
    now_date = _now()[:10]
    fixed = 0
    for row in rows:
        try:
            resp = httpx.get(row["url"], headers=HEADERS, timeout=TIMEOUT, follow_redirects=True)
            resp.raise_for_status()
            soup = BeautifulSoup(resp.text, "lxml")
            for sel in _DETAIL_DATE_SELECTORS:
                el = soup.select_one(sel)
                if el:
                    dt_attr = (el.get("datetime") or el.get("content") or "").strip()
                    text = dt_attr if dt_attr else el.get_text().strip()
                    if text:
                        real_date = _parse_date_text(text)
                        if real_date[:10] != now_date:
                            conn.execute("UPDATE articles SET published=? WHERE id=?",
                                         (real_date, row["id"]))
                            conn.commit()
                            fixed += 1
                            break
        except Exception as exc:
            logger.debug("Detail date fetch failed %s: %s", row["url"], exc)
        time.sleep(0.2)
    logger.info("Detail date fix: corrected %d/%d articles", fixed, len(rows))


def main():
    logger.info("=== HandbolNoticias pipeline iniciado ===")
    init_db()
    conn = get_connection()

    sources = load_sources()
    logger.info("Fuentes cargadas: %d", len(sources))

    health = []
    articles = fetch_all(sources, health)
    logger.info("Artículos obtenidos: %d", len(articles))

    blacklist = _load_blacklist()

    new_count = 0
    classified_count = 0
    dup_count = 0
    skipped_commercial = 0
    error_count = 0
    new_by_source = {}
    for article in articles:
        try:
            if article.get("url", "").rstrip("/") in blacklist:
                continue
            if _should_skip_article(article):
                skipped_commercial += 1
                continue
            original_section = article["section"]
            primary, extras = resolve_sections(article)
            if primary != original_section:
                classified_count += 1
            article["section"] = primary
            article["extra_sections"] = "|".join(extras)

            article.pop("_raw_tags", None)

            # Skip title-dup check for already-known articles (let the UPDATE run normally)
            if not article_exists(conn, article["id"]):
                orig_title = article.get("title_orig") or article.get("title", "")
                if is_title_duplicate(conn, orig_title):
                    dup_count += 1
                    continue

            article = translate_article(conn, article)
            if insert_article(conn, article):
                new_count += 1
                new_by_source[article["source_name"]] = new_by_source.get(article["source_name"], 0) + 1
        except Exception as exc:
            error_count += 1
            logger.error("Fallo procesando artículo %r: %s", article.get("url"), exc)
            continue

    logger.info("Artículos comerciales/base/corruptos omitidos: %d", skipped_commercial)
    logger.info("Artículos reclasificados: %d", classified_count)
    logger.info("Artículos duplicados omitidos: %d", dup_count)
    logger.info("Artículos con error de procesamiento: %d", error_count)
    logger.info("Artículos nuevos insertados: %d", new_count)

    try:
        report_source_health(conn, health, new_by_source)
    except Exception as exc:
        logger.error("Informe de salud de fuentes falló: %s", exc)

    _fix_detail_dates(conn)
    if translate_pending_with_claude(conn) is None:
        retranslate_pending(conn)
    render_all(conn)
    conn.close()
    render_podcasts()
    render_results()
    logger.info("=== Pipeline completado ===")


if __name__ == "__main__":
    main()
