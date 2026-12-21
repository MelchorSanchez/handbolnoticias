import logging
import re
from pathlib import Path

import yaml

logger = logging.getLogger(__name__)

CONFIG_DIR = Path(__file__).parent.parent / "config"
_rules = None
_teams = None

# Hashtags from CatHandbol that mark purely regional Catalan competitions.
# When present, team-name matches must not pull the article into Spanish national sections.
_CATALAN_ONLY = re.compile(
    r'#?(1acathfem|2acathfem|3acathfem|3acath|2acath|'
    r'lligacatargm|lligacatorm|lligacatorf|lligacatargf|'
    r'ligacatargm|ligacatorm|ligacatorf|ligacatargf)',
    re.IGNORECASE,
)
# Names the IHF (Men's/Women's) Club World Championship explicitly enough that a
# headline containing it is reliably ABOUT that tournament (as opposed to a domestic
# match report that only mentions it in passing as scheduling context, which happens
# in the body/summary, never the headline, for every real-world case seen so far).
_IHF_CLUB_WORLD_TITLE = re.compile(
    r"mundial de clube?s|mundial de balonmano de clubes|"
    r"campeonato (?:del )?mundo de clubes|copa mundial de clubes|"
    r"ihf (?:men|women)('|’)?s club|ihf club world",
    re.IGNORECASE,
)
# LanzaCiudadReal (lanzadigital.com) publishes a recurring weekly roundup, under one of a
# few fixed titles, that lists results/standings/top-scorers across EVERY category where a
# Ciudad Real province team plays (ASOBAL, Primera Nacional, Guerreras...) — never about a
# single league. Team-name matching picks up whichever club happens to be mentioned that
# particular week and mislabels the whole roundup into that one league's section.
_LANZA_ROUNDUP_TITLE = re.compile(
    r"resultados y clasificaciones balonmano|"
    r"m[aá]ximos goleadores balonmano|"
    r"horarios y resultados en directo balonmano",
    re.IGNORECASE,
)
_SPAIN_NATIONAL = frozenset({
    "spain/asobal", "spain/dhp", "spain/primera-nacional-masc",
    "spain/guerreras", "spain/dho-fem", "spain/dhp-fem",
    "spain/seleccion-masc", "spain/seleccion-fem",
})

# Base sections exclude domestic adult leagues (but can coexist with European/world sections)
_BASE_SECTIONS = frozenset({"spain/base-masc", "spain/base-fem"})
_DOMESTIC_ADULT = frozenset({
    "spain/asobal", "spain/guerreras", "spain/dhp",
    "spain/dho-fem", "spain/dhp-fem", "spain/primera-nacional-masc",
    "germany/bundesliga", "germany/bundesliga2", "germany",
    "germany/bundesliga-fem", "germany/bundesliga2-fem",
    "france/starligue", "france/pro-d2", "france",
    "france/d1f", "france/d2f",
})

# Within each group, if multiple sections are present keep only the highest-priority one.
# Order = priority (first = highest). Cross-group sections can coexist normally.
_PRIORITY_GROUPS = [
    ["spain/asobal", "spain/dhp", "spain/primera-nacional-masc"],
    ["spain/guerreras", "spain/dho-fem", "spain/dhp-fem"],
    ["germany/bundesliga", "germany/bundesliga2", "germany"],
    ["germany/bundesliga-fem", "germany/bundesliga2-fem"],
    ["france/starligue", "france/pro-d2", "france"],
    ["france/d1f", "france/d2f"],
]

# Specific EHF sections suppress the catch-all europe/other
# Transfer detection — positive and negative keywords
_TRANSFER_POS = re.compile(
    r'\b(ficha(?:je|jes)?|renueva|renov[aá](?:ci[oó]n)?|traspa[sz]o|'
    r'se incorpora|se une al?(?!\s+grupo\b)\b|jugará en|refuerza|primer contrato|contrato hasta|'
    r'cedi(?:do|da|ón)|cesi[oó]n|'
    r'signs?|verpflichtet|signe|prolonge|rejoint)\b',
    re.IGNORECASE,
)
_TRANSFER_NEG = re.compile(
    r'\b(rumor|rumores|podría|interesa en|en la [oó]rbita|pourrait|'
    r'linked with|could join|interested in|cerca de|'
    r'forces|partnership|partenariat|sponsoring|presencia|'
    # A federation signing a protocol/agreement is institutional, not a transfer:
    # "Mediterranean Handball Confederation signs cooperation protocol with ICMG".
    r'protocol|protocolo|memorandum|cooperation|cooperaci[oó]n|convenio|'
    # ...or a declaration/charter: "EHF signs Helsinki Declaration in support of
    # gender equality in sport".
    r'declaration|declaraci[oó]n|d[eé]claration|charter|pledge|manifesto|manifiesto|'
    r'se jugar[aá])\b|'
    # "refuerza"/"renueva" only mean a signing when the object is the squad or a
    # contract ("refuerza su portería", "renueva su contrato"). With an abstract
    # object it is a sponsor or a TV deal: "EITB refuerza su apuesta por el
    # balonmano", "Occident renueva su alianza con Bera Bera".
    # El complemento puede llevar un ordinal delante ("refuerza su segunda plaza").
    r'\b(?:refuerzan?|renuevan?|prolongan?|ampl[ií]an?)\s+(?:su|la|el|sus)?\s*'
    r'(?:(?:primera|segunda|tercera|cuarta|quinta|[uú]ltima|buena|mala)\s+)?'
    r'(?:apuesta|compromiso|proyecto|imagen|v[ií]nculo|alianza|acuerdo|'
    r'presencia|liderazgo|liderato|candidatura|'
    r'plaza|posici[oó]n|puesto|racha|din[aá]mica|'
    r'moral|[aá]nimo|autoestima|confianza|ilusi[oó]n)\b|'
    # "ficha" is also the squad slot a club has for a competition, and losing one
    # is the opposite of a signing: "Carlos Ortega pierde una ficha para la
    # Champions".
    r'\b(?:pierde|pierda|pierden|perder|perdi[oó])\s+(?:una|la|su|dos|\d+)?\s*fichas?\b|'
    # "de/tras/desde su fichaje" mira hacia atrás a un fichaje ya hecho: el tema
    # es el rendimiento del jugador, no un traspaso. "Seif Elderaa está mostrando
    # por fin el porqué de su fichaje".
    r'\b(?:de|tras|desde|despu[eé]s de)\s+su\s+fichaje\b|'
    # Bajar o subir de categoría no es un fichaje: el complemento de "jugará en"
    # es una división, no un club. "Polvorines descendió y jugará en la segunda
    # categoría del handball metropolitano".
    r'\b(?:descendi[oó]|descend[ei]r[aá]?|descenso|descendid[oa]s?|'
    r'ascendi[oó]|ascender[aá]?|ascenso|perdi[oó] la categor[ií]a)\b'
    r'.*\bjugar[aá] en\b|'
    # A club "se une a" another one in the knockout stage — both qualified, nobody
    # moved: "El BM Granollers se une al Flensburg en las eliminatorias". The
    # stage can also come before the verb: "Irudek Bidasoa Irun pasa de ronda
    # en EHF European League y se une a Torrelavega y Granollers".
    r'\bse une a\w*\b.*\b(?:eliminatorias|cruces|octavos|cuartos|semifinales|'
    r'fase de grupos|play-?off)\b|'
    r'\b(?:pasa|pasan|pas[oó]) de ronda\b.*\bse une a\w*\b',
    re.IGNORECASE,
)

# Joining a national team is a call-up, never a transfer: "se incorpora a la
# convocatoria de los Hispanos", "se une a los 'Hispanos' para el duelo ante
# Portugal". The weak join verbs in _TRANSFER_POS ("se une a", "se incorpora")
# match those titles, so call-up vocabulary has to veto them. Checked against the
# raw title, before scare-quote stripping, because the nickname itself is often
# quoted ("se une a los 'Hispanos'").
_CALLUP = re.compile(
    r'\bconvocatoria\b|\bconvocad[oa]s?\b|\blista de convocados\b|'
    r'se (?:une|incorpora) a (?:(?:los|las|la)\s+)?[\'‘"“«]?'
    r'(?:hispanos|guerreras|selecci[oó]n)',
    re.IGNORECASE,
)

# A single word in quotes is used figuratively: "El Barça 'ficha' por fin a un
# jugador..." is a player back from injury, not a signing. Strip such words
# before looking for transfer keywords.
_SCARE_QUOTED_WORD = re.compile(r"(?<!\w)['‘\"“«]\w+['’\"”»](?!\w)")

_SPECIFIC_EHF = frozenset({
    "europe/champions", "europe/champions-women",
    "europe/european-league", "europe/european-league-women",
    "europe/cup-men", "europe/cup-women",
    "europe/euro-men", "europe/euro-women",
})

# handnews.fr uses structured URL slugs that reliably identify the competition.
# Ordered: most-specific patterns first.
_HANDNEWS_URL_RULES = [
    ("/ldc-m-", "europe/champions"),
    ("/ldc-f-", "europe/champions-women"),
    ("/el-m-", "europe/european-league"),
    ("/el-f-", "europe/european-league-women"),
    ("/lms-", "france/starligue"),
    ("/proligue-", "france/pro-d2"),
    ("/lbe-", "france/d1f"),
    ("/d2f-", "france/d2f"),
    ("/ldc-", "europe/champions-women"),   # plain ldc- = women's CL
    ("/all-", "germany/bundesliga"),
    ("/esp-", "spain/asobal"),
    ("/hon-", "hungary"),
    ("/nor-", "norway"),
    ("/pol-", "poland"),
    ("/sui-", "switzerland"),
    ("/rom-", "romania"),
    ("/dan-", "denmark"),
    ("/ihf-", "ihf/other"),
    ("/ehf-", "europe/other"),
]


def _handnews_section(url):
    """Return section from handnews.fr URL slug pattern, or None."""
    if "handnews.fr" not in url:
        return None
    for slug_prefix, section in _HANDNEWS_URL_RULES:
        if slug_prefix in url:
            return section
    return None

# cathandbol.cat's women's-division URL paths reliably identify the exact competition —
# needed because several Catalan clubs with a women's team in these divisions
# (Granollers, Lleida...) also have a men's first team of the same bare name in a
# *different* domestic group (spain/asobal etc.), so team-name matching alone drags
# in the wrong (men's) section alongside, or instead of, the real one. Substring match
# (not a fixed prefix) because the site has published the same categories under two
# different URL schemes over time ("handbol-femeni/..." and "handbol-2/...").
_CATHANDBOL_FEM_URL_RULES = [
    ("/divisio-dhonor-femenina/", "spain/guerreras"),
    ("/divisio-or/", "spain/dho-fem"),
    ("/divisio-plata/", "spain/dhp-fem"),
    ("/lliga-catalana-femenina/", "spain/catalonia"),
    ("/1a-catalana-femenina/", "spain/catalonia"),
    ("/2a-catalana-femenina/", "spain/catalonia"),
]


def _cathandbol_section(url):
    """Return section from cathandbol.cat women's-division URL path, or None."""
    if "cathandbol.cat" not in url:
        return None
    for slug, section in _CATHANDBOL_FEM_URL_RULES:
        if slug in url:
            return section
    return None

# balonmano.info only covers women's handball, and its URL slugs name the exact
# competition ("jornada-5-dho-resultados", "...-division-honor-oro", "...-liga-
# guerreras-..."). Team-name matching alone misses DHO roundups that only cite
# club nicknames, and drags in the men's first team of clubs with the same bare
# name (spain/asobal, spain/primera-nacional-masc).
_BALONMANOINFO_URL_RULES = [
    (re.compile(r'(?:^|[/-])dho(?:[/-]|$)|division-honor-oro'), "spain/dho-fem"),
    (re.compile(r'(?:^|[/-])dhp(?:[/-]|$)|division-honor-plata'), "spain/dhp-fem"),
    (re.compile(r'liga-guerreras'), "spain/guerreras"),
]


def _balonmanoinfo_section(url):
    """Return section from balonmano.info URL slug, or None."""
    if "balonmano.info" not in url:
        return None
    for pattern, section in _BALONMANOINFO_URL_RULES:
        if pattern.search(url):
            return section
    return None

_EUROPE_CLUB = frozenset({
    "europe/champions", "europe/champions-women",
    "europe/european-league", "europe/european-league-women",
    "europe/cup-men", "europe/cup-women",
})

# Gender signal patterns for Spanish handball text
_MALE_WORDS = re.compile(
    r'\bjugadores?\b|\bporteros?\b|\bmasculinos?\b|\bentrenadores?\b'
    r'|\bpivots? masc|\bel jugador\b|\bun jugador\b|\bel portero\b|\bel pivot\b'
    r'|\bel lateral\b|\bel central\b|\bel extremo\b|\bel entrenador\b'
)
_FEMALE_WORDS = re.compile(
    r'\bjugadoras?\b|\bporteras?\b|\bfemenin[ao]s?\b|\bentrenadoras?\b'
    r'|\bla jugadora\b|\buna jugadora\b|\bla portera\b|\bla pivot\b'
    r'|\bla lateral\b|\bla entrenadora\b'
    # German feminine handball vocabulary
    r'|\bspielerin(nen)?\b|\bhandballerin(nen)?\b|\btorfrau\b|\btrainerin\b'
    r'|\bfrauen.?bundesliga\b|\bdamen.?bundesliga\b|\bfrauen.?handball\b'
    r'|\bhbf\b'
)

# Common unambiguously male/female Spanish & Basque first names in handball context
# Used only when no positional vocabulary is found (e.g. empty summary)
_MALE_NAMES = re.compile(
    r'\b(?:Pablo|Carlos|Sergio|Antonio|Mario|Luis|Javier|David|Miguel|Angel'
    r'|Manuel|Roberto|Fernando|Rafael|Alejandro|Alberto|Pedro|Jorge|Raul'
    r'|Ivan|Ruben|Adrian|Daniel|Victor|Eduardo|Gonzalo'
    r'|Rodrigo|Alvaro|Diego|Juan|Tomas|Dani|Juanin'
    r'|Iker|Mikel|Jon|Ander|Unai|Julen|Aitor|Gorka|Joseba|Eneko|Xabi'
    r'|Xavier|Alex|Ferran|Marc|Pau|Arnau|Jordi|Josep|Carles|Joan)\b',
    re.IGNORECASE,
)
_FEMALE_NAMES = re.compile(
    r'\b(?:Maria|Ana|Laura|Carmen|Marta|Sara|Elena|Cristina|Isabel'
    r'|Patricia|Rosa|Lucia|Silvia|Nerea|Itziar|Almudena|Rocio'
    r'|Amaia|Ane|Leire|Miren|Ainhoa|Uxue|Eider|Maite|Miriam|Sandra|Raquel'
    r'|Noelia|Beatriz|Bea|Estela|Irene|Paula|Sheila|Jennifer|Darly'
    r'|Mireya|Aileen|Alexandrina|Yuliya|Katarina|Eduarda|Bruna)\b',
    re.IGNORECASE,
)
# "Clara" excluded: text is lowercased before this regex runs, and "clara"/"claramente"
# is an extremely common Spanish sports-report adjective/adverb ("una clara victoria"),
# so it false-triggers female-name detection far more often than it matches the real name.


def _gender_signal(text):
    """Return 'masc', 'fem', or None based on gendered handball vocabulary in the text.
    Falls back to first-name detection when no positional vocabulary is present."""
    masc = len(_MALE_WORDS.findall(text))
    fem = len(_FEMALE_WORDS.findall(text))
    if masc != fem:
        return 'masc' if masc > fem else 'fem'
    # Fall back to first-name detection
    masc_names = len(_MALE_NAMES.findall(text))
    fem_names = len(_FEMALE_NAMES.findall(text))
    if masc_names > fem_names:
        return 'masc'
    if fem_names > masc_names:
        return 'fem'
    return None


def _load_rules():
    global _rules
    if _rules is None:
        with open(CONFIG_DIR / "classifier_rules.yaml") as f:
            _rules = yaml.safe_load(f)["rules"]
    return _rules


def _load_teams():
    global _teams
    if _teams is None:
        path = CONFIG_DIR / "teams.yaml"
        if path.exists():
            with open(path) as f:
                _teams = yaml.safe_load(f).get("teams", {})
        else:
            _teams = {}
    return _teams


def _extract_tags(article):
    raw = article.get("_raw_tags", [])
    return [t.lower().strip() for t in raw if t]


def _text(article):
    return (
        (article.get("title_orig") or "")
        + " "
        + (article.get("summary") or "")
    ).lower()


def _matches_rule(rule, text, tags, source_name=""):
    excludes = [e.lower() for e in rule.get("exclude", [])]

    # Tag match (RSS tags — very specific, bypass require_any)
    rule_tags = [t.lower() for t in rule.get("tags", [])]
    if any(rt in tag for tag in tags for rt in rule_tags):
        return not any(ex in text for ex in excludes)

    # Keyword match
    keywords = [k.lower() for k in rule.get("keywords", [])]
    if not any(kw in text for kw in keywords):
        return False

    if any(ex in text for ex in excludes):
        return False

    require_any = [r.lower() for r in rule.get("require_any", [])]
    if require_any and not any(r in text for r in require_any):
        return False

    # Source filter: if rule specifies sources, article source must match
    rule_sources = [s.lower() for s in rule.get("sources", [])]
    if rule_sources and source_name.lower() not in rule_sources:
        return False

    return True


# Sections with many short city-name entries: require longer names to avoid false positives
_MIN_NAME_LEN = {
    "spain/primera-nacional-masc": 8,
    "spain/dhp-fem": 7,
}
_DEFAULT_MIN_NAME_LEN = 5


# Short club prefixes that are not distinctive on their own.
_CLUB_PREFIXES = frozenset({
    'fc', 'bm', 'mt', 'rk', 'hc', 'sc', 'tv', 'tsv', 'vfl', 'sg', 'tbv',
    'thw', 'bsv', 'hsv', 'ska', 'hbc', 'mks', 'tus', 'tsg', 'ssv', 'dhc',
    'mkb', 'asc', 'bsc', 'dsc', 'hvg', 'spvg', 'rkb', 'skm', 'tkh', 'ahc',
    'cb', 'sd', 'cd', 'bm', 'rcd', 'cdb', 'cem', 'bmj',
    # Generic sport words that appear in many team names but are not distinctive
    'handball', 'handbal', 'handbol', 'balonmano', 'andebol', 'handebol', 'sport', 'sports', 'sporting', 'club', 'elite', 'united',
    # Generic words too common in Spanish/Portuguese text to be distinctive team identifiers
    'cantera',  # "cantera" = youth academy, too common to use as team keyword
    'universitario', 'universidad', 'atletico', 'atlético', 'atlética', 'atlètic',
    'deportivo', 'deportiva', 'municipal', 'municipalidad', 'municipio',
    'selección', 'seleccion', 'seleção', 'selecao', 'nacional', 'central', 'general',
    'defensa', 'instituto', 'colegio', 'cultural', 'nuestra',
    'asociación', 'asociacion', 'federación', 'federacion',
    'alianza',  # "Alianza Villa María" (Argentina) vs. the common noun: an
                # agreement between a TV channel and a league is "una alianza"
    'prestigio',  # "Elda Prestigio" (Liga Guerreras) vs. the common noun — and
                  # word matching is substring-based, so it also fired on
                  # "el torneo más prestigioso del handball europeo"
    'confederación', 'fundación', 'fundació', 'escolinha', 'escola',
    'escolar',  # "Asociación Escolar Goethe" (Argentina) vs. "vacaciones
                # escolares": el campus de Navidad del Balonmano Zamora salía
                # en Argentina
    # Common Spanish words that appear in Argentine team names but are not distinctive
    'estrella', 'corazón', 'corazon', 'federal', 'lorenzo', 'sagrado',
    'polideportivo', 'argentina', 'juniors', 'juvenil', 'juventud',
    'atlante', 'talleres', 'circulos', 'círculo', 'circulo',
    # City/country names too generic or shared across regions
    'córdoba', 'cordoba',   # city in Spain AND Argentina
    'cologne',              # city in Germany (EHF venue) AND Italian team name
    'luanda',               # Angolan capital — appears in Portuguese handball context
    'panorama', 'colores',             # common Spanish/English word, also "AEP Panorama" (Greece)
    'alicante',             # city with multiple clubs in different divisions (ASOBAL's
                             # "Horneo BM Alicante" vs. DHP's "Agustinos Alicante")
    'antonio',              # common Spanish first name, also "Portland San Antonio" (ASOBAL)
    'asturiano', 'asturianos',  # demonym for people from Asturias, also "Centro Asturiano"
                                 # (Argentine clubs named after the immigrant community)
    'igualada',             # common Spanish adjective ("temporada igualada" = close season),
                             # also the Catalan town/club "Handbol Igualada"
    'justicia',             # common Spanish noun ("hacer justicia a..."), also the
                             # Argentine (football) club "Defensa y Justicia"
    'vicente',              # common Spanish first/place name (e.g. "Vicente Trueba",
                             # Torrelavega's venue), also "Municipalidad de Vicente López" (Argentina)
})
# Minimum word length for partial (word-level) team name matching.
_WORD_MATCH_MIN_LEN = 7

# Bare team-name aliases that are too generic to use for full-name matching on
# their own — they collide with an unrelated club of the same nickname in a
# different country's list (e.g. germany/bundesliga's bare "Füchse" alias for
# Füchse Berlin vs. austria's bare "Fuchse" alias for BT Füchse Wels). Multi-word
# entries like "Füchse Berlin" or "BT Füchse" are unaffected and keep matching.
_AMBIGUOUS_BARE_TEAM_NAMES = frozenset({"füchse", "fuchse"})

# Bare aliases that are also an ordinary lowercase word in some language. They
# only count as the club when written with a capital: "Sporting" (portugal) is
# the club, but "the Mediterranean sporting movement" in an IHF news item is an
# English adjective and was putting the article in Portugal.
_CAPITALIZED_ONLY_TEAM_NAMES = frozenset({"sporting"})


def _capitalized_in(raw_text, name):
    """True if `name` appears in raw_text starting with an upper-case letter."""
    return any(_contains_as_word_start(raw_text, v)
               for v in (name.capitalize(), name.upper()))


def _key_words(team_name):
    """Extract distinctive words from a team name for partial matching."""
    return [
        w for w in re.split(r'[\s\-]+', team_name.lower())
        if len(w) >= _WORD_MATCH_MIN_LEN and w not in _CLUB_PREFIXES
    ]


# Letters that can precede a match, i.e. that mean the "team name" is really the
# tail of a longer word.
_WORD_TAIL = re.compile(r'[^\W\d_]$', re.UNICODE)


# Grafías alternativas de un nombre de equipo que no empiezan por el nombre en
# sí. Hacen falta porque el nombre se busca desde el principio de palabra: "el
# Oporto", como llama la prensa española al FC Porto, ya no casaría con "porto".
_NAME_VARIANTS = {"porto": ("oporto",)}


def _name_in_text(text, name):
    """True if the team name, or una grafía alternativa suya, aparece en text."""
    if _contains_as_word_start(text, name):
        return True
    return any(_contains_as_word_start(text, v) for v in _NAME_VARIANTS.get(name, ()))


# Arroba de una cuenta social seguida de las siglas del club: en "@bmguadalajara"
# el nombre del equipo no empieza palabra, pero la mención es igual de buena.
_HANDLE_PREFIX = re.compile(r'@[^\W\d_]{1,4}$', re.UNICODE)


def _contains_as_word_start(text, needle):
    """True if `needle` appears in `text` starting at a word boundary.

    The match is still open-ended on the right: the German names are matched as
    a prefix on purpose, so that the key word "flensburg" keeps matching
    "Flensburger". But a name that starts in the middle of a word is never the
    club: "Gradec" (Slovenj Gradec, slovenia) was matching inside "agradeció",
    which put an article about the Paraguayan referees' committee in Slovenia.
    """
    start = 0
    while True:
        i = text.find(needle, start)
        if i < 0:
            return False
        if i == 0 or not _WORD_TAIL.match(text[i - 1]) or _HANDLE_PREFIX.search(text[:i]):
            return True
        start = i + 1


_RESERVE_TEAM_SUFFIX = re.compile(
    r'^(?P<base>.+?)\s+(atl[eè]tic[oa]?|b|ii|promesas|filial)$', re.IGNORECASE
)


def _suppressed_short_names(text):
    """Bare-name matches suppressed in favor of a same-text, same-priority-group
    match for that club's explicitly-marked reserve team (e.g. "Barça",
    spain/asobal, suppressed when "Barça Atlètic", spain/dhp, ALSO matches).

    Deliberately narrow: only fires when the longer name is the short name
    plus a recognized reserve-team marker (Atlètic/B/II/Promesas/Filial), and
    only within the same domestic priority group (see _PRIORITY_GROUPS).
    A plain "longer name contains the short one" rule is NOT safe in general —
    e.g. "Ademar" (spain/asobal, the actual first team) is a literal substring
    of "Ademar León" (a separate spain/primera-nacional-masc entry), but
    "León" is not a reserve marker, it's part of how the first team itself is
    commonly named in headlines — suppressing "Ademar" there produced wrong
    results (real ASOBAL articles reclassified as primera-nacional-masc).
    """
    teams = _load_teams()
    matches_by_section = {}
    for section, team_list in teams.items():
        min_len = _MIN_NAME_LEN.get(section, _DEFAULT_MIN_NAME_LEN)
        for team in team_list:
            if not team:
                continue
            team_lower = team.lower()
            if (team_lower not in _AMBIGUOUS_BARE_TEAM_NAMES
                    and len(team) >= min_len
                    and _name_in_text(text, team_lower)):
                matches_by_section.setdefault(section, set()).add(team_lower)

    suppressed = set()
    for group in _PRIORITY_GROUPS:
        group_matches = [
            (sec, name)
            for sec in group
            for name in matches_by_section.get(sec, ())
        ]
        for sec_a, name_a in group_matches:
            for sec_b, name_b in group_matches:
                if sec_a == sec_b or name_a == name_b:
                    continue
                m = _RESERVE_TEAM_SUFFIX.match(name_b)
                if m and m.group('base') == name_a:
                    suppressed.add(name_a)
    return suppressed


def _sections_from_teams(text, raw_text=None):
    """Return sections matched by team names (ordered, no duplicates).

    Tries full-name match first; falls back to word-level match using
    distinctive words (len >= 7, not a common club prefix) so that
    'Melsungen' matches 'MT Melsungen' and vice versa.
    """
    teams = _load_teams()
    suppressed = _suppressed_short_names(text)
    matched = []
    for section, team_list in teams.items():
        min_len = _MIN_NAME_LEN.get(section, _DEFAULT_MIN_NAME_LEN)
        for team in team_list:
            if not team:
                continue
            team_lower = team.lower()
            # Full-name match
            if (team_lower not in _AMBIGUOUS_BARE_TEAM_NAMES
                    and team_lower not in suppressed
                    and len(team) >= min_len
                    and _name_in_text(text, team_lower)
                    and (raw_text is None
                         or team_lower not in _CAPITALIZED_ONLY_TEAM_NAMES
                         or _capitalized_in(raw_text, team_lower))):
                if section not in matched:
                    matched.append(section)
                break
            # Word-level match: any long distinctive word from the team name
            kws = _key_words(team)
            if kws and any(_contains_as_word_start(text, kw) for kw in kws):
                if section not in matched:
                    matched.append(section)
                break
    return matched


def _apply_priority_rules(sections, keyword_sections=frozenset(), text="", source_section=""):
    """Post-process section list:
    1. Base articles must not appear alongside adult domestic leagues.
    2. Within each domestic group:
       - Keyword-matched sections are always kept.
       - If keyword + team sections coexist in the same group, keep both the
         keyword-matched one(s) and the best team-matched one (promotion articles).
       - If only team matches, keep the highest-priority one.
    3. Specific EHF sections suppress the europe/other catch-all.
    4. Cross-gender Spanish club resolution uses keyword source priority, then
       gender vocabulary signals, then falls back to keeping both sections.
    """
    s = set(sections)

    # Rule 1: base vs adult domestic (and European club via team-name only).
    # Youth CDE articles should not inherit Champions League merely because a club
    # that happens to play in Europe is mentioned by name.
    if s & _BASE_SECTIONS:
        sections = [x for x in sections if x not in _DOMESTIC_ADULT]
        s = set(sections)
        team_only_europe = (s & _EUROPE_CLUB) - keyword_sections
        if team_only_europe:
            sections = [x for x in sections if x not in team_only_europe]
            s = set(sections)

    # Rule 2: domestic league hierarchy within same gender/country group.
    for group in _PRIORITY_GROUPS:
        in_group = [sec for sec in sections if sec in group]
        if len(in_group) > 1:
            kw_in_group = [sec for sec in in_group if sec in keyword_sections]
            team_in_group = [sec for sec in in_group if sec not in keyword_sections]

            if kw_in_group and team_in_group:
                # Article explicitly names a competition (keyword) AND a team from a
                # different level (e.g. "Anaitasuna quiere subir a Asobal").
                # Keep keyword-matched + team-matched only if it's at most 1 step below
                # the best keyword section (direct promotion context).
                # This prevents city-name coincidences 2+ levels away from firing.
                best_kw_idx = min(group.index(sec) for sec in kw_in_group)
                adjacent_team = [sec for sec in team_in_group
                                 if group.index(sec) <= best_kw_idx + 1]
                keep = set(kw_in_group)
                if adjacent_team:
                    keep.add(min(adjacent_team, key=lambda sec: group.index(sec)))
                sections = [sec for sec in sections if sec not in in_group or sec in keep]
            elif len(team_in_group) > 1:
                # Multiple team-only matches → keep highest priority (lowest index)
                best = min(team_in_group, key=lambda sec: group.index(sec))
                sections = [sec for sec in sections if sec not in team_in_group or sec == best]
            # Single section or only keyword matches → keep as-is
        s = set(sections)

    # Rule 3: specific EHF section suppresses europe/other
    if s & _SPECIFIC_EHF and "europe/other" in s:
        sections = [sec for sec in sections if sec != "europe/other"]
        s = set(sections)

    # Rule 3c: regional catch-alls suppressed by specific country sections
    _AFRICA_SPECIFIC = frozenset({"egypt", "angola", "tunisia"})
    _ASIA_SPECIFIC = frozenset({"japan", "qatar", "kuwait", "uae"})
    _SOUTHAMERICA_SPECIFIC = frozenset({"argentina", "brazil", "uruguay", "paraguay", "chile"})
    _NORTHAMERICA_SPECIFIC = frozenset({"usa"})
    _EUROPE_COUNTRY_SPECIFIC = frozenset({
        "denmark", "sweden", "norway", "portugal", "austria", "switzerland",
        "iceland", "faroe-islands", "hungary", "poland", "croatia", "serbia",
        "slovakia", "slovenia", "romania", "greece", "italy", "north-macedonia",
        "turkey", "czech-republic",
        "germany", "germany/bundesliga", "germany/bundesliga2",
        "germany/bundesliga-fem", "germany/bundesliga2-fem",
        "france", "france/starligue", "france/pro-d2", "france/d1f", "france/d2f",
    })
    if "africa" in s and s & _AFRICA_SPECIFIC:
        sections = [sec for sec in sections if sec != "africa"]
        s = set(sections)
    if "asia" in s and s & _ASIA_SPECIFIC:
        sections = [sec for sec in sections if sec != "asia"]
        s = set(sections)
    if "southamerica" in s and s & _SOUTHAMERICA_SPECIFIC:
        sections = [sec for sec in sections if sec != "southamerica"]
        s = set(sections)
    if "northamerica" in s and s & _NORTHAMERICA_SPECIFIC:
        sections = [sec for sec in sections if sec != "northamerica"]
        s = set(sections)
    if "europe/other-countries" in s and s & _EUROPE_COUNTRY_SPECIFIC:
        sections = [sec for sec in sections if sec != "europe/other-countries"]
        s = set(sections)

    # Rule 3d: EHF Euro (national team) sections are incompatible with non-European countries.
    # Argentina, Brazil, etc. never participate in the EHF European Championship.
    _NON_EUROPEAN = (
        _SOUTHAMERICA_SPECIFIC | _NORTHAMERICA_SPECIFIC | _AFRICA_SPECIFIC | _ASIA_SPECIFIC
        | frozenset({"southamerica", "northamerica", "africa", "asia"})
    )
    _EHF_EURO = frozenset({"europe/euro-men", "europe/euro-women"})
    if s & _NON_EUROPEAN and s & _EHF_EURO:
        sections = [sec for sec in sections if sec not in _EHF_EURO]
        s = set(sections)

    # Rule 3b: EHF gendered-pair resolution.
    # When a section was keyword-matched (gender ambiguous) AND the opposing-gender
    # version was team-matched (gender precise), trust the team signal.
    _EHF_PAIRS = [
        ("europe/cup-men", "europe/cup-women"),
        ("europe/european-league", "europe/european-league-women"),
        ("europe/champions", "europe/champions-women"),
        ("europe/euro-men", "europe/euro-women"),
    ]
    _FEM_DOMESTIC = frozenset({
        "spain/guerreras", "spain/dho-fem", "spain/dhp-fem",
        "germany/bundesliga-fem", "germany/bundesliga2-fem",
        "france/d1f", "france/d2f",
    })
    _MASC_DOMESTIC = frozenset({
        "spain/asobal", "spain/dhp", "spain/primera-nacional-masc",
        "germany/bundesliga", "germany/bundesliga2",
        "france/starligue", "france/pro-d2",
    })
    for masc_sec, fem_sec in _EHF_PAIRS:
        if masc_sec in s and fem_sec in s:
            masc_kw = masc_sec in keyword_sections
            fem_kw = fem_sec in keyword_sections
            if masc_kw and not fem_kw:
                sections = [sec for sec in sections if sec != masc_sec]
                s = set(sections)
            elif fem_kw and not masc_kw:
                sections = [sec for sec in sections if sec != fem_sec]
                s = set(sections)
            else:
                # Both keyword-matched (generic term like "ehf european cup"):
                # use gender vocabulary, then domestic sections as tiebreaker.
                gender = _gender_signal(text)
                if gender is None:
                    if s & _FEM_DOMESTIC:
                        gender = 'fem'
                    elif s & _MASC_DOMESTIC:
                        gender = 'masc'
                if gender == 'fem':
                    sections = [sec for sec in sections if sec != masc_sec]
                    s = set(sections)
                elif gender == 'masc':
                    sections = [sec for sec in sections if sec != fem_sec]
                    s = set(sections)

    # Rule 4a: Suppress European club sections that come only from team-name matching
    # when any domestic section is present AND the article comes from a domestic source.
    # Logic: "Barça beats Bidasoa in ASOBAL" should not inherit Champions League just
    # because Barça also plays there.
    # Exception: if the source is itself an international/European feed, European team
    # matches are meaningful — "HC Ohrid wins EHF Cup" from handball-planet should keep
    # both cup-men and north-macedonia even though both are team-matched.
    _DOMESTIC_ANY = _SPAIN_NATIONAL | frozenset({
        "france/starligue", "france/pro-d2", "france", "france/d1f", "france/d2f",
        "germany/bundesliga", "germany/bundesliga2", "germany",
        "germany/bundesliga-fem", "germany/bundesliga2-fem",
        "portugal", "denmark", "sweden", "norway", "austria", "switzerland",
        "iceland", "faroe-islands", "hungary", "poland", "croatia", "serbia",
        "slovakia", "slovenia", "romania", "greece", "italy", "north-macedonia",
        "argentina", "brazil", "uruguay", "paraguay", "chile",
        "japan", "turkey", "czech-republic",
        "egypt", "angola", "tunisia", "qatar", "kuwait", "uae",
        "africa", "asia", "northamerica", "southamerica", "europe/other-countries",
    })
    # All European club competitions are suppressed when only matched by team name
    # and a domestic section is also present. Keyword-matched European sections are
    # always kept regardless (e.g. an article explicitly mentioning "EHF Cup final").
    domestic_present = s & _DOMESTIC_ANY
    europe_team_only = (s & _EUROPE_CLUB) - keyword_sections
    if domestic_present and europe_team_only:
        sections = [sec for sec in sections if sec not in europe_team_only]
        s = set(sections)

    # Rule 4: cross-gender domestic incompatibility for Spanish club sections.
    # Priority: (a) keyword source, (b) gender vocabulary signals, (c) keep both.
    _SPAIN_CLUB_MASC = {"spain/asobal", "spain/dhp", "spain/primera-nacional-masc"}
    _SPAIN_CLUB_FEM = {"spain/guerreras", "spain/dho-fem", "spain/dhp-fem"}
    has_fem = bool(s & _SPAIN_CLUB_FEM)
    has_masc = bool(s & _SPAIN_CLUB_MASC)
    if has_fem and has_masc:
        masc_from_kw = s & _SPAIN_CLUB_MASC & keyword_sections
        fem_from_kw = s & _SPAIN_CLUB_FEM & keyword_sections
        if masc_from_kw and not fem_from_kw:
            sections = [sec for sec in sections if sec not in _SPAIN_CLUB_FEM]
        elif fem_from_kw and not masc_from_kw:
            sections = [sec for sec in sections if sec not in _SPAIN_CLUB_MASC]
        else:
            gender = _gender_signal(text)
            if gender is None and source_section in _SPAIN_CLUB_MASC:
                gender = 'masc'
            elif gender is None and source_section in _SPAIN_CLUB_FEM:
                gender = 'fem'
            if gender == 'masc':
                sections = [sec for sec in sections if sec not in _SPAIN_CLUB_FEM]
            elif gender == 'fem':
                sections = [sec for sec in sections if sec not in _SPAIN_CLUB_MASC]

    # Rule 4b: cross-gender domestic incompatibility for German club sections.
    _GERMANY_CLUB_MASC = {"germany/bundesliga", "germany/bundesliga2"}
    _GERMANY_CLUB_FEM = {"germany/bundesliga-fem", "germany/bundesliga2-fem"}
    has_masc_g = bool(s & _GERMANY_CLUB_MASC)
    has_fem_g = bool(s & _GERMANY_CLUB_FEM)
    if has_masc_g and has_fem_g:
        masc_from_kw = s & _GERMANY_CLUB_MASC & keyword_sections
        fem_from_kw = s & _GERMANY_CLUB_FEM & keyword_sections
        if masc_from_kw and not fem_from_kw:
            sections = [sec for sec in sections if sec not in _GERMANY_CLUB_FEM]
            s = set(sections)
        elif fem_from_kw and not masc_from_kw:
            sections = [sec for sec in sections if sec not in _GERMANY_CLUB_MASC]
            s = set(sections)
        else:
            gender = _gender_signal(text)
            if gender is None and source_section in _GERMANY_CLUB_MASC:
                gender = 'masc'
            elif gender is None and source_section in _GERMANY_CLUB_FEM:
                gender = 'fem'
            if gender == 'masc':
                sections = [sec for sec in sections if sec not in _GERMANY_CLUB_FEM]
            elif gender == 'fem':
                sections = [sec for sec in sections if sec not in _GERMANY_CLUB_MASC]
            # If truly ambiguous, keep both

    # Rule 5: Spanish national team sections (keyword-matched) suppress same-gender
    # domestic club sections that come only from team-name matching.
    # Prevents "las guerreras júnior" articles from inheriting spain/asobal just
    # because a Barça or Granollers player is mentioned.
    _SPAIN_SEL_MASC = frozenset({"spain/seleccion-masc"})
    _SPAIN_SEL_FEM = frozenset({"spain/seleccion-fem"})
    _SPAIN_CLUB_MASC_ALL = frozenset({"spain/asobal", "spain/dhp", "spain/primera-nacional-masc"})
    _SPAIN_CLUB_FEM_ALL = frozenset({"spain/guerreras", "spain/dho-fem", "spain/dhp-fem"})
    if s & _SPAIN_SEL_MASC & keyword_sections:
        team_only = (s & _SPAIN_CLUB_MASC_ALL) - keyword_sections
        if team_only:
            sections = [sec for sec in sections if sec not in team_only]
            s = set(sections)
    if s & _SPAIN_SEL_FEM & keyword_sections:
        team_only = (s & _SPAIN_CLUB_FEM_ALL) - keyword_sections
        if team_only:
            sections = [sec for sec in sections if sec not in team_only]
            s = set(sections)

    return sections


def classify(article):
    """Return list of matching section slugs (empty = keep source default).
    First element is the primary section; the article appears in all of them."""
    text = _text(article)
    tags = _extract_tags(article)
    rules = _load_rules()

    source_name = article.get("source_name", "")
    url = article.get("url", "")
    url_sec = _handnews_section(url) or _cathandbol_section(url) or _balonmanoinfo_section(url)
    keyword_sections = [url_sec] if url_sec else []
    for rule in rules:
        if _matches_rule(rule, text, tags, source_name):
            sec = rule["section"]
            if sec not in keyword_sections:
                keyword_sections.append(sec)
                logger.debug("Rule '%s' → %s", article.get("title_orig", "")[:60], sec)

    team_sections = []
    raw_text = (article.get("title_orig") or "") + " " + (article.get("summary") or "")
    for sec in _sections_from_teams(text, raw_text):
        if sec not in keyword_sections and sec not in team_sections:
            team_sections.append(sec)
            logger.debug("Team '%s' → %s", article.get("title_orig", "")[:60], sec)

    sections = keyword_sections + team_sections

    # handnews.fr URL slugs (lbe-, lms-, proligue-...) reliably identify the exact
    # competition — never let team-name matching in the body add a *different*
    # french/* competition on top (e.g. an LBE preview mentioning a Pro D2 or D2F
    # club shouldn't also get tagged into those leagues).
    if url_sec and url_sec.startswith("france/"):
        sections = [s for s in sections if not s.startswith("france/") or s == url_sec]

    # "Proffskollen" is a Swedish-only column about Swedish players abroad — always sweden only
    if re.search(r'\bproffskollen\b', text, re.I):
        sections = ["sweden"]
        return sections

    # Wheelchair handball is its own discipline, unrelated to any domestic league —
    # country/team-name matches on generic mentions in these articles are always noise.
    if re.search(r'\bwheelchair\b', text, re.I) or re.search(r'silla de ruedas', text, re.I):
        return ["ihf/other"]

    # LanzaCiudadReal's weekly multi-category roundup — never a single-league article,
    # regardless of which club's team-name match happens to fire that week.
    if source_name == "LanzaCiudadReal" and _LANZA_ROUNDUP_TITLE.search(article.get("title_orig", "") or ""):
        return ["spain"]

    # If a Catalan-only competition hashtag is present, drop any Spanish national sections
    # that crept in via team-name matching (e.g. a B-team from a national-level club).
    if _CATALAN_ONLY.search(text):
        sections = [s for s in sections if s not in _SPAIN_NATIONAL]

    # A headline that names the "Mundial de Clubes"/"IHF Club World Championship" confirms
    # the article is about the global IHF tournament, not any domestic league — drop
    # Spanish/European club sections that only came from a participating club's bare
    # team-name match (e.g. a "Barça" match at the Mundial de Clubes still matches the
    # ASOBAL and EHF Champions League bare aliases, but the article isn't league news).
    # Deliberately checked against the TITLE only, not the full text: articles that are
    # actually about a domestic match sometimes mention the Mundial de Clubes only in
    # passing, in the summary, as scheduling context (e.g. "el partido se retrasa por el
    # Mundial de Clubes") — that must not steal the article away from its real section.
    # Sections independently confirmed by their own keyword (e.g. a real "Liga ASOBAL"
    # mention) are always left alone.
    ihf_club_world = bool(_IHF_CLUB_WORLD_TITLE.search(article.get("title_orig", "") or ""))
    if ihf_club_world or "ihf/other" in keyword_sections:
        if ihf_club_world and "ihf/other" not in sections:
            sections.append("ihf/other")
        _ihf_kw_set = frozenset(keyword_sections) | ({"ihf/other"} if ihf_club_world else set())
        team_only = {s for s in sections
                     if (s in _SPAIN_NATIONAL or s in _EUROPE_CLUB) and s not in _ihf_kw_set}
        if team_only:
            sections = [s for s in sections if s not in team_only]

    # Territorial Spanish sections (Cataluña, Navarra, Euskadi) must come from keyword
    # or source match — never from team-name matching alone — UNLESS there is also a
    # Spanish national handball section (ASOBAL, DHp, Guerreras…) in the result.
    # This prevents foreign articles (e.g. Swedish site mentioning Granollers) from
    # picking up spain/catalonia as an extra section.
    _SPAIN_TERRITORIAL = frozenset({"spain/catalonia", "spain/navarra", "spain/euskadi"})
    kw_set = frozenset(keyword_sections) | ({"ihf/other"} if ihf_club_world else set())
    source_section = article.get("section", "")
    territorial_team_only = (
        {sec for sec in sections if sec in _SPAIN_TERRITORIAL} - kw_set
        - ({source_section} if source_section in _SPAIN_TERRITORIAL else set())
    )
    non_territorial_spanish = [sec for sec in sections
                                if sec not in _SPAIN_TERRITORIAL and sec in _SPAIN_NATIONAL]
    # A confirmed Mundial de Clubes headline is itself a valid anchor: it already
    # explains why a Spanish club's territorial section (e.g. spain/catalonia for
    # Barça) shows up, without needing a national-league section alongside it.
    if territorial_team_only and not non_territorial_spanish and "ihf/other" not in kw_set:
        sections = [sec for sec in sections if sec not in territorial_team_only]

    # cathandbol.cat's / balonmano.info's own URL path is authoritative — drop any other
    # _SPAIN_NATIONAL section that only came from team-name matching (e.g. the men's
    # first team of the same club bare-matching into a different domestic group).
    if url_sec in _SPAIN_NATIONAL:
        team_only_national = (set(sections) & _SPAIN_NATIONAL) - {url_sec} - kw_set
        if team_only_national:
            sections = [sec for sec in sections if sec not in team_only_national]

    sections = _apply_priority_rules(sections, kw_set, text,
                                     source_section=source_section)

    # A Spanish national-team section is an unambiguous gender signal — if the generic
    # "mundialista"/"mundial de balonmano"-type keywords also matched the *wrong*-gender
    # IHF World Championship section (because the article never spells out "femenino"/
    # "masculino" explicitly, e.g. it only says "las guerreras"), trust the national-team
    # signal and swap the IHF section to match.
    if "spain/seleccion-fem" in sections and "ihf/world-men" in sections and "ihf/world-women" not in sections:
        sections = ["ihf/world-women" if s == "ihf/world-men" else s for s in sections]
    if "spain/seleccion-masc" in sections and "ihf/world-women" in sections and "ihf/world-men" not in sections:
        sections = ["ihf/world-men" if s == "ihf/world-women" else s for s in sections]

    # "spain/guerreras" (women's domestic league) is an unambiguous gender signal — if the
    # article matched the men's "europe/european-league" default (because the title never
    # spells out "femenina" explicitly) and there's no men's domestic league signal
    # (spain/asobal) alongside it, trust the women's signal and swap to the women's section.
    # Mixed roundups that mention both spain/asobal and spain/guerreras cover both genders
    # at once and are left untouched — there's no single correct swap for those.
    if ("spain/guerreras" in sections and "europe/european-league" in sections
            and "europe/european-league-women" not in sections
            and "spain/asobal" not in sections):
        sections = ["europe/european-league-women" if s == "europe/european-league" else s for s in sections]

    # If the source is a non-Spanish foreign country, strip Spanish domestic sections
    # that came only from team-name matching. Prevents short team names in dhp-fem/dhp
    # lists from falsely tagging Swedish, Icelandic, Norwegian, etc. articles.
    _FOREIGN_COUNTRY_PREFIXES = frozenset({
        "sweden", "iceland", "norway", "denmark", "france", "germany",
        "portugal", "croatia", "slovenia", "serbia", "hungary", "poland",
        "romania", "greece", "turkey", "czech-republic", "austria",
        "switzerland", "slovakia", "north-macedonia", "faroe-islands",
    })
    if any(source_section == p or source_section.startswith(p + "/") for p in _FOREIGN_COUNTRY_PREFIXES):
        sections = [
            sec for sec in sections
            if not sec.startswith("spain/") or sec in kw_set
        ]

    # Transfer detection: add fichajes as extra section if title matches
    title = article.get("title_orig") or article.get("title") or ""
    transfer_title = _SCARE_QUOTED_WORD.sub(" ", title)
    is_transfer = (_TRANSFER_POS.search(transfer_title)
                   and not _TRANSFER_NEG.search(transfer_title)
                   and not _CALLUP.search(title))
    # todohandball.com's own URL slug for its transfer-market section is a reliable
    # source-specific signal, for titles ("deja X rumbo a Y") that don't match the
    # generic keyword regex above.
    is_transfer = is_transfer or "/mercado-de-pases/" in url
    # ...and its refereeing slug is the reverse signal: "La EHF renueva su estructura
    # arbitral" matches "renueva" without anyone changing clubs.
    if "/arbitraje/" in url:
        is_transfer = False
    if is_transfer:
        if "fichajes" not in sections:
            sections.append("fichajes")

    return sections


# Territorial sections are always kept as extra even when article is reclassified
_TERRITORIAL_PRESERVE = frozenset({"spain/catalonia", "spain/navarra", "spain/euskadi"})
# IHF source defaults are preserved as extra when classifier finds a more specific section
_IHF_PRESERVE = frozenset({"ihf/other", "ihf/world-men", "ihf/world-women"})


def resolve_sections(article):
    """Final (primary, extras) as stored in the DB. `article["section"]` must hold the
    source's default section; it is kept when classify() finds nothing."""
    original_section = article["section"]
    sections = classify(article)
    if not sections:
        return original_section, []
    if original_section not in sections and original_section in _TERRITORIAL_PRESERVE:
        sections.append(original_section)
    if original_section not in sections and original_section in _IHF_PRESERVE:
        sections.append(original_section)
    return sections[0], sections[1:]
