"""
Chametiger - Wallpaper scheduler per ora + giorno della settimana
Ogni fascia oraria pesca fra le immagini che hanno certi tag, filtrate dalla
stagione e dagli eventi del giorno.
Richiede: pystray, Pillow, pywin32
"""

import sys
import os
import json
import re
import hashlib
import random
import ctypes
import threading
import subprocess
import winreg
import socket
from datetime import date, datetime, timedelta
from functools import lru_cache
from pathlib import Path

import date_mobili
import meteo
import sfondo_attuale
import sun
from versione import VERSIONE
from posizione_config import leggi_config_e_impronta

try:
    import pystray
    from pystray import MenuItem as Item
    from PIL import Image
except ImportError:
    print("Dipendenze mancanti. Esegui: pip install pystray Pillow pywin32")
    sys.exit(1)

# ── Percorsi ─────────────────────────────────────────────────────────────────
BASE_DIR = Path(__file__).parent.resolve()
APP_NAME = "Chametiger"
REGISTRY_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
LOG_FILE = BASE_DIR / "chametiger.log"
MAX_LOG_BYTES = 200_000
HISTORY_FILE = BASE_DIR / "log.json"
IPC_HOST = "127.0.0.1"
IPC_PORT = 48621
# Per quanti giorni tenere le voci di log.json. Al memo della finestra servono
# solo quelle di oggi, piu' quelle di ieri per una fascia a cavallo della
# mezzanotte: una settimana e' margine abbondante. Non ha effetto su quale
# immagine esce - la scelta viene dal mazzo e non legge lo storico.
DEFAULT_HISTORY_DAYS = 7
# Se config.json non si legge (all'avvio Drive puo' non aver ancora montato la
# cartella) si riprova dopo questi secondi, non dopo l'intervallo intero.
RIPROVA_CONFIG_S = 30
# Lo scheduler si sveglia questi secondi dopo l'inizio della finestra nuova: un
# timer che scatta un attimo prima la troverebbe ancora chiusa.
MARGINE_RISVEGLIO_S = 1
# Origine del conteggio delle finestre. NON cambiarla mai dopo il primo avvio:
# spostarla trasla l'intero mazzo e i PC gia' allineati si disallineano.
EPOCH = date(2026, 1, 1)

# log.json e' scritto sia dal thread dello scheduler sia da quello del menu tray
_history_lock = threading.Lock()


def log(msg: str):
    """Scrive a schermo e su file, troncando il log quando diventa grosso."""
    line = f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {msg}"
    print(line)
    try:
        if LOG_FILE.exists() and LOG_FILE.stat().st_size > MAX_LOG_BYTES:
            old = LOG_FILE.read_text(encoding="utf-8", errors="replace")
            LOG_FILE.write_text(old[-MAX_LOG_BYTES // 2 :], encoding="utf-8")
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


# ── Costanti giorno ──────────────────────────────────────────────────────────
WEEKDAYS = [
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
    "sunday",
]
WEEKEND = {"saturday", "sunday"}

# Coordinate di default: Napoli. Servono agli orari solari (alba, tramonto,
# crepuscolo); si cambiano dalle impostazioni della GUI.
DEFAULT_LAT = 40.8518
DEFAULT_LON = 14.2681


# ═══════════════════════════════════════════════════════════════════════════════
#  Config
# ═══════════════════════════════════════════════════════════════════════════════


def ensure_defaults(cfg: dict) -> dict:
    """Aggiunge le chiavi nuove se mancano, cosi' i config vecchi restano validi."""
    cfg.setdefault("tags", [])
    cfg.setdefault("image_library", {})
    cfg.setdefault("seasons", [])
    cfg.setdefault("events", [])
    cfg.setdefault("latitude", DEFAULT_LAT)
    cfg.setdefault("longitude", DEFAULT_LON)
    cfg.setdefault(
        "meteo",
        {
            "attivo": True,
            "aggiorna_ore": meteo.DEFAULT_ORE,
            "minimo": meteo.DEFAULT_MINIMO,
            "fonte": meteo.MET_NORWAY,
        },
    )

    rules = cfg.setdefault("random_rules", {})
    rules.setdefault("weekday", [])
    rules.setdefault("weekend", [])
    rules.setdefault("overrides", {})
    for day in WEEKDAYS:
        rules["overrides"].setdefault(day, [])

    return cfg


def load_config() -> dict:
    """
    Il config.json condiviso, nella cartella indicata da cartella_config.json.
    Solleva un'eccezione se manca o non e' completo, mai un config vuoto.
    """
    return load_config_e_impronta()[0]


def load_config_e_impronta() -> tuple[dict, str]:
    """Come load_config, con le prime cifre dello SHA-256 del file letto."""
    cfg, impronta = leggi_config_e_impronta()
    return ensure_defaults(cfg), impronta


def is_absolute_path(p: str) -> bool:
    """True per /percorso, C:/percorso e \\\\server/share (non dipende dall'OS)."""
    s = str(p).replace("\\", "/")
    return s.startswith("/") or (len(s) > 1 and s[1] == ":")


def resolve_path(config: dict, filename: str) -> str:
    """
    Risolve il percorso dell'immagine.
    - Percorso relativo -> concatenato alla cartella base del PC corrente
    - Percorso assoluto -> ri-mappato sulla cartella base del PC corrente,
                           se inizia con una delle basi conosciute
    """
    hostname = socket.gethostname()
    path_map = config.get("path_map", {})
    default_base = config.get("base_path", "")
    base_path = path_map.get(hostname, default_base)

    if not is_absolute_path(filename):
        return str(Path(base_path) / filename)

    normalized = filename.replace("\\", "/")
    known_bases = [default_base] + list(path_map.values())
    for kb in known_bases:
        if not kb:
            continue
        kb_norm = kb.replace("\\", "/").rstrip("/") + "/"
        if normalized.lower().startswith(kb_norm.lower()):
            relative = normalized[len(kb_norm) :]
            return str(Path(base_path) / relative)

    return filename


# ═══════════════════════════════════════════════════════════════════════════════
#  Orari
# ═══════════════════════════════════════════════════════════════════════════════


def parse_time(t: str) -> tuple[int, int]:
    """Converte 'HH:MM' in (hour, minute). Solo orari di orologio."""
    h, m = t.split(":")
    return int(h), int(m)


@lru_cache(maxsize=16384)
def _resolve_minuti(t: str, giorno: date, lat: float, lon: float) -> int:
    """
    L'orario in minuti dalla mezzanotte di quel giorno.

    Accetta sia l'orologio ('09:00') sia le ancore solari ('sunset-40m'), cosi'
    le fasce astronomiche seguono il sole giorno per giorno invece di restare
    inchiodate a un'ora fissa che e' giusta due settimane l'anno.

    In cache perche' `_scelta_giornaliera` ricostruisce la giornata minuto per
    minuto e rivaluta gli stessi confini centinaia di volte.
    """
    if sun.is_minmax(t):
        # 'min(sunset+2m, 18:00)': il primo degli orari, giorno per giorno. Una
        # fascia cosi' non scavalca la mezzanotte, vedi sun.fascia_assente
        minuti = sun.minmax_minutes(t, giorno, lat, lon)
        return 0 if minuti is None else minuti
    ancora = sun.parse_anchor(t)
    if ancora:
        minuti = sun.solar_minutes(ancora[0], ancora[1], giorno, lat, lon)
        if minuti is not None:
            return minuti % 1440
        return 0  # evento assente (latitudini polari): la fascia parte a mezzanotte
    h, m = parse_time(t)
    return (h * 60 + m) % 1440


def slot_bounds(
    slot: dict, giorno: date, config: dict, coord: tuple[float, float] | None = None
) -> tuple[int, int]:
    """
    (inizio, fine) dello slot in minuti dalla mezzanotte, per quel giorno.
    Entrambi normalizzati in [0, 1440): se fine <= inizio la fascia scavalca la
    mezzanotte, come ha sempre fatto "22:00 -> 06:00".

    Alle coordinate di questo dispositivo, o a quelle date in `coord`.
    """
    lat, lon = coord or sun.coords(config)
    return (
        _resolve_minuti(str(slot.get("from", "00:00")), giorno, lat, lon),
        _resolve_minuti(str(slot.get("to", "00:00")), giorno, lat, lon),
    )


def _window(slot: dict, giorno: date | None = None, config: dict | None = None) -> str:
    """
    Fascia oraria dello slot, come appare nel log. Con giorno e config, le ancore
    solari mostrano anche l'orario reale: 'sunset-40m (16:58)-dusk (17:29)'.
    Senza l'orario accanto una regola solare non e' verificabile a occhio.
    """
    frm, to = slot.get("from", "?"), slot.get("to", "?")
    if giorno is not None and config is not None:
        lat, lon = sun.coords(config)
        frm = sun.describe(frm, giorno, lat, lon)
        to = sun.describe(to, giorno, lat, lon)
    return f"{frm}-{to}"


def _tags_of(rule: dict) -> str:
    """Tag della regola casuale, in coda alla categoria. Vuoto se non ce ne sono."""
    parts = []
    if rule.get("include"):
        joiner = "/" if rule.get("match", "all") == "any" else "+"
        parts.append(joiner.join(rule["include"]))
    if rule.get("exclude"):
        parts.append("-" + ",-".join(rule["exclude"]))
    if rule.get("veto"):
        parts.append("!" + ",!".join(rule["veto"]))
    if rule.get("prefer"):
        parts.append("~" + ",~".join(rule["prefer"]))
    if rule.get("meteo") in _STATI_METEO:  # il sereno e' la norma, non lo si scrive
        parts.append("@" + rule["meteo"])
    return f" [{' '.join(parts)}]" if parts else ""


# ═══════════════════════════════════════════════════════════════════════════════
#  Stagioni ed eventi
# ═══════════════════════════════════════════════════════════════════════════════
#
#  Due livelli di periodi, entrambi intervalli di date che si ripetono ogni anno
#  ("09-10" -> "10-10", anche a cavallo del capodanno). Una data puo' anche
#  essere relativa a Pasqua ("pasqua-5" -> "pasqua+2"), e si ricalcola ogni
#  anno: vedi date_mobili.py.
#
#    seasons  coprono l'anno intero. Dove due si sovrappongono c'e' una
#             transizione, e valgono tutte e due
#    events   facoltativi, si appoggiano sopra la stagione e si annidano come
#             matrioske: Capodanno dentro Natale dentro l'Inverno
#
#  Ogni periodo dichiara i suoi tag (`tags`). L'insieme dei tag di tutti i
#  periodi e' il vocabolario "stagionale": un tag cosi' vale solo nei giorni del
#  suo periodo. Il divieto e' per insieme, non per tag: un'immagine cade solo se
#  TUTTI i suoi tag stagionali sono fuori periodo, quindi una taggata
#  inverno+primavera esce in entrambe le stagioni, e una senza tag stagionali
#  esce sempre.
#
#  Un giorno e' una pila di strati, dall'evento piu' interno alla stagione.
#  Ogni strato puo' portarsi fasce proprie (`random_rules`): se nessuna copre
#  l'ora si scende allo strato sotto, e in fondo alle regole di base. Ogni
#  fascia pesca coi tag ammessi dal SUO strato, cioe' i suoi e quelli di tutti
#  gli strati sotto: nelle ore che Natale non copre si torna all'Inverno, coi
#  divieti dell'Inverno.
#
#  Fra gli eventi sta sopra il piu' corto, che e' il piu' specifico; a parita'
#  di durata, quello che viene prima nell'elenco.
#
#  Un periodo puo' anche avere:
#    veto     tag vietati senza appello: basta averne uno e l'immagine e' fuori,
#             qualunque altro tag porti. Vale nei giorni del periodo, nel suo
#             strato e in tutti quelli sotto: il "no horror" di Natale tiene
#             anche nelle ore che si scende all'Inverno. Uno strato sopra
#             (Capodanno) non lo eredita e decide per conto suo, cosi' un
#             "no horror" sull'Autunno non svuota le fasce di Halloween
#    prefer   tag preferiti: se nel pool ce n'e' almeno uno il pool si restringe
#             a quelli, altrimenti resta intero (per non rimanere a secco)
#    require  tag obbligatori, si sommano all'include (in AND) - raro

# Anno bisestile di comodo per contare i giorni: il 29 febbraio deve esistere.
_ANNO_BISESTILE = 2024


def period_active(period: dict, giorno: date) -> bool:
    """
    True se il periodo copre quella data. Il salto di capodanno ("10-11" ->
    "01-03") si gestisce come le fasce a cavallo della mezzanotte: confronto
    invertito, nessun caso speciale sull'anno. Le date relative a Pasqua si
    risolvono nell'anno della data chiesta.
    """
    start = date_mobili.ordinale(str(period.get("from", "")), giorno.year)
    end = date_mobili.ordinale(str(period.get("to", "")), giorno.year)
    if start is None or end is None:
        return False
    oggi = giorno.month * 100 + giorno.day
    if start <= end:
        return start <= oggi <= end
    return oggi >= start or oggi <= end


def durata_periodo(period: dict, anno: int = _ANNO_BISESTILE) -> int:
    """
    Quanti giorni copre il periodo, contati su un anno bisestile. `anno` serve
    solo a risolvere le date relative a Pasqua.
    """
    start = date_mobili.ordinale(str(period.get("from", "")), anno)
    end = date_mobili.ordinale(str(period.get("to", "")), anno)
    if start is None or end is None:
        return 0
    try:
        a = date(_ANNO_BISESTILE, start // 100, start % 100)
        b = date(_ANNO_BISESTILE, end // 100, end % 100)
    except ValueError:
        return 0
    return (b - a).days % 366 + 1


def tag_del_periodo(period: dict) -> list[str]:
    return list(period.get("tags") or [])


def tag_stagionali(config: dict) -> set:
    """
    Quali tag contano come "stagione": quelli dichiarati da stagioni ed eventi.

    Si ricava dai periodi invece di essere una lista fissa, cosi' chi aggiunge
    un evento proprio (`carnevale`) non deve toccare il codice. Serve a
    distinguere i tag di stagione dagli altri: `tramonto` non rende invernale
    un'immagine, `inverno` si.
    """
    vocabolario = set()
    for chiave in ("seasons", "events"):
        for period in config.get(chiave, []) or []:
            vocabolario.update(tag_del_periodo(period))
    return vocabolario


def stagioni_attive(config: dict, giorno: date) -> list[dict]:
    """Le stagioni che coprono la data: una, o due in una transizione."""
    return [s for s in config.get("seasons", []) or [] if period_active(s, giorno)]


def eventi_attivi(config: dict, giorno: date) -> list[dict]:
    """Gli eventi che coprono la data, dal piu' interno (il piu' corto) in giu'."""
    attivi = [
        (durata_periodo(e, giorno.year), i, e)
        for i, e in enumerate(config.get("events", []) or [])
        if period_active(e, giorno)
    ]
    return [e for _, _, e in sorted(attivi, key=lambda x: (x[0], x[1]))]


def strati_del_giorno(config: dict, giorno: date) -> list[dict]:
    """
    La pila del giorno, dall'evento piu' interno alla stagione. Ogni strato:

      nome      come appare nel log ("Natale", "Inverno/Primavera")
      tipo      "evento" o "stagione"
      periodi   i periodi dello strato: uno per un evento, una o due stagioni
      ammessi   i tag stagionali che lo strato lascia passare: i suoi e quelli
                di tutti gli strati sotto
      veto      i tag vietati senza appello: i suoi e quelli di tutti gli strati
                SOPRA, che valgono anche quando si scende fin qui

    Un giorno che nessuna stagione copre ammette tutti i tag di stagione, come
    se non ci fossero stagioni: e' un buco nel config, la GUI lo segnala.
    """
    stagioni = stagioni_attive(config, giorno)
    if stagioni:
        ammessi = set().union(*(tag_del_periodo(s) for s in stagioni))
        nome = "/".join(s.get("name", "?") for s in stagioni)
    else:
        ammessi = set().union(
            *(tag_del_periodo(s) for s in config.get("seasons", []) or [])
        )
        nome = "nessuna stagione"

    strati = [
        {"nome": nome, "tipo": "stagione", "periodi": stagioni, "ammessi": ammessi}
    ]
    for evento in reversed(eventi_attivi(config, giorno)):
        ammessi = ammessi | set(tag_del_periodo(evento))
        strati.append(
            {
                "nome": evento.get("name", "?"),
                "tipo": "evento",
                "periodi": [evento],
                "ammessi": ammessi,
            }
        )
    strati.reverse()

    # Il veto scende: dall'alto verso il basso ogni strato somma il suo a
    # quelli degli strati sopra.
    veto: set = set()
    for strato in strati:
        for period in strato["periodi"]:
            veto |= set(period.get("veto") or [])
        strato["veto"] = set(veto)
    return strati


def festivo_del_giorno(config: dict, giorno: date) -> str | None:
    """
    Il nome del festivo di quel giorno: uno personale (config["festivi"]
    ["personali"]) o una festa nazionale, se config["festivi"] e' attivo.

    Un festivo personale vale sempre, anche con le feste nazionali spente e
    dentro un evento: chi segna il 24 dicembre vuole un giorno di festa, e
    prende le fasce Festivi di Natale. Una festa nazionale invece no: se un
    evento copre il giorno vince l'evento, e il giorno resta quello che e'
    (feriale o weekend), come senza festivi.

    Senza la chiave i festivi sono spenti: i config vecchi danno le stesse
    immagini di prima.
    """
    impostazioni = config.get("festivi")
    if not isinstance(impostazioni, dict):
        return None
    personale = date_mobili.festivo_personale(giorno, impostazioni.get("personali"))
    if personale is not None:
        return personale
    if not impostazioni.get("attivo"):
        return None
    nome = date_mobili.festivo(giorno, str(impostazioni.get("paese") or "IT"))
    if nome is None or eventi_attivi(config, giorno):
        return None
    return nome


def nome_del_giorno(config: dict, giorno: date) -> str:
    """
    Il giorno della settimana per le regole: un festivo personale, o una festa
    nazionale senza evento, conta come domenica, quindi fasce del weekend e override della domenica.
    """
    if festivo_del_giorno(config, giorno) is not None:
        return "sunday"
    return WEEKDAYS[giorno.weekday()]


def descrivi_giorno(config: dict, giorno: date) -> str:
    """'Inverno > Natale > Capodanno': la pila letta dal basso."""
    return " > ".join(s["nome"] for s in reversed(strati_del_giorno(config, giorno)))


def patch_rule(rule: dict, strato: dict | None, config: dict) -> dict:
    """
    La regola vista attraverso uno strato. Ritorna sempre una COPIA:
    `_scelta_giornaliera` ripassa le stesse regole centinaia di volte e un dict
    mutato in place si porterebbe dietro le patch dei giri precedenti.
    """
    if not strato:
        return rule

    patched = dict(rule)

    # Le due esclusioni restano separate perche' sono due cose diverse:
    # quella della regola e' un divieto secco per immagine ("niente -smart"),
    # quella dello strato riguarda le stagioni e si applica all'insieme dei tag
    # stagionali dell'immagine. Fonderle era il motivo per cui un'immagine
    # taggata autunno+primavera non usciva in nessuna delle due stagioni.
    vocabolario = tag_stagionali(config)
    vietate = vocabolario - strato["ammessi"]
    if vietate:
        patched["season_exclude"] = sorted(vietate)
        patched["seasonal"] = sorted(vocabolario)

    # Il veto invece e' secco come l'exclude della regola, ma resta in un campo
    # suo: viene dal periodo e non dalla regola, e il log li distingue.
    if strato.get("veto"):
        patched["veto"] = sorted(strato["veto"])

    # Gli eventi vengono prima del meteo: col brutto tempo nelle loro fasce
    # entrano solo le loro immagini, prima quelle col tempo che fa e poi le
    # altre (vedi _prima_il_meteo). Prima una qualunque immagine di nuvole o
    # di pioggia col momento giusto spesso vinceva su quelle di Natale.
    if strato.get("tipo") == "evento":
        propri = set()
        for period in strato["periodi"]:
            propri |= set(tag_del_periodo(period))
        if propri:
            patched["meteo_con"] = sorted(propri)

    richiesti, preferiti, minimo = [], list(rule.get("prefer", [])), 0
    for period in strato["periodi"]:
        richiesti += list(period.get("require", []) or [])
        preferiti += list(period.get("prefer", []) or [])
        minimo = max(minimo, int(period.get("prefer_min") or 0))

    if richiesti:
        patched["include"] = sorted(set(list(rule.get("include", [])) + richiesti))
    if preferiti:
        patched["prefer"] = sorted(set(preferiti))
        if minimo:
            patched["prefer_min"] = minimo

    # Marca la provenienza: entra nella firma della regola, cosi' la stessa
    # fascia in due strati diversi non condivide il memo in log.json.
    patched["_period"] = strato["nome"]

    return patched


# ═══════════════════════════════════════════════════════════════════════════════
#  Estrazione per tag
# ═══════════════════════════════════════════════════════════════════════════════


def image_matches_rule(image_tags, rule: dict) -> bool:
    """
    include: tag che l'immagine deve avere
    exclude: tag che l'immagine non deve avere
    match:   "all" (default) = deve avere tutti gli include
             "any"           = ne basta uno

    `veto` (i tag vietati dai periodi del giorno) e' secco come `exclude`.

    `season_exclude` (le stagioni vietate dal periodo attivo) non e' un divieto
    per tag ma per insieme: l'immagine cade solo se OGNI stagione che dichiara e'
    vietata. Una taggata inverno+primavera esce in entrambe le stagioni; una
    taggata solo primavera resta fuori dall'inverno come prima; una senza tag
    stagionali esce sempre. Col divieto secco, invece, bastava un tag di troppo
    perche' l'immagine non si vedesse in tutto l'anno.

    Lo stesso vale per i momenti della giornata (TAG_ORARI) nell'`exclude`:
    una taggata alba+tramonto esce al tramonto anche se la fascia esclude
    `alba`, e una mattino+pomeriggio esce sia di mattina sia di pomeriggio.
    Cade solo se OGNI suo momento e' escluso: con `-alba` una taggata solo
    alba resta fuori. Le fasce si escludono a vicenda i tag orari, e col
    divieto secco un'immagine doveva averne uno solo. Gli altri esclusi
    (`smart`, `weekend`...) restano secchi.

    Quando piove (`meteo` pioggia o temporale), un'immagine di pioggia entra anche senza i tag che la
    fascia richiede, purche' abbia uno dei suoi `momenti` (vedi _momenti_meteo);
    lo stesso col nuvoloso per le immagini `nuvole`:
    alle 10 del venerdi' la fascia jolly/sport prende le immagini di pioggia
    del mattino. Nelle fasce degli eventi invece entrano col tempo solo le
    immagini coi tag dell'evento (`meteo_con`, da patch_rule): le sue fasce
    restano sue, e quelle col tempo che fa passano avanti (vedi _prima_il_meteo).
    """
    tags = set(image_tags or [])

    escluse = set(rule.get("exclude", []))
    if tags & (escluse - TAG_ORARI):
        return False
    orari = tags & TAG_ORARI
    if orari and orari <= escluse:
        return False
    if tags & set(rule.get("veto") or ()):
        return False

    vietate = set(rule.get("season_exclude") or ())
    if vietate:
        stagioni = tags & set(rule.get("seasonal") or vietate)
        if stagioni and stagioni <= vietate:
            return False

    include = rule.get("include", [])
    if not include:
        return True

    if rule.get("match", "all") == "any":
        if any(t in tags for t in include):
            return True
    elif all(t in tags for t in include):
        return True

    stato = rule.get("meteo")
    if stato in _TAG_METEO:
        entra = bool(tags & _TAG_METEO)
    else:
        entra = stato == meteo.NUVOLOSO and _TAG_NUVOLE in tags
    if rule.get("meteo_con") and not tags & set(rule["meteo_con"]):
        return False
    return entra and bool(tags & set(rule.get("momenti") or ()))


# Esistenza dei file, memorizzata per un giro di scheduler. Su una cartella di
# rete o Google Drive ogni isfile costa, e le regole della giornata chiedono le
# stesse immagini decine di volte. Si svuota a ogni giro, cosi' un'immagine
# aggiunta o rimossa viene notata al controllo successivo come prima.
_esiste_cache: dict[str, bool] = {}


def invalida_cache_file():
    """Svuota la cache di esistenza. Da chiamare a ogni giro dello scheduler."""
    _esiste_cache.clear()


def _esiste(percorso: str) -> bool:
    if percorso not in _esiste_cache:
        _esiste_cache[percorso] = os.path.isfile(percorso)
    return _esiste_cache[percorso]


def candidates_for_rule(config: dict, rule: dict, su_disco: bool = True) -> list[str]:
    """
    Immagini della libreria che soddisfano la regola e che esistono su disco.
    Con su_disco=False il disco non si guarda: e' il pool come lo vede il
    telefono, che usa la libreria del config.

    `prefer` si applica qui e non in `image_matches_rule` perche' e' una scelta
    sul POOL, non un filtro per immagine: se almeno una candidata ha uno dei tag
    preferiti si tengono solo quelle, altrimenti il pool resta intero. E' cosi'
    che "a dicembre voglio il Natale" non lascia fasce vuote alle tre di notte.
    """
    library = config.get("image_library", {})
    out = []
    for image, tags in library.items():
        if not image_matches_rule(tags, rule):
            continue
        if not su_disco or _esiste(resolve_path(config, image)):
            out.append(image)

    prefer = set(rule.get("prefer", []))
    if prefer:
        try:
            minimo = max(1, int(rule.get("prefer_min", 1)))
        except (TypeError, ValueError):
            minimo = 1
        scelti = [i for i in out if prefer & set(library.get(i) or [])]
        # Si restringe solo se ne resta abbastanza: con pochi tag preferiti il
        # pool si ridurrebbe a una o due immagini e la fascia diventerebbe fissa.
        if len(scelti) >= minimo:
            out = scelti

    return _secondo_meteo(
        out,
        rule.get("meteo"),
        library,
        meteo.minimo(config),
        bool(rule.get("nuvole")),
        bool(rule.get("meteo_con")),
    )


_TAG_METEO = {meteo.TEMPORALE, meteo.PIOGGIA}
_TAG_NUVOLE = meteo.TAG_NUVOLE
# Gli stati in cui le immagini del tempo entrano nella fascia coi `momenti`,
# e che si scrivono accanto alla regola.
_STATI_METEO = _TAG_METEO | {meteo.NUVOLOSO}

# I momenti della giornata: nell'exclude valgono per insieme, come le stagioni
# (vedi image_matches_rule).
TAG_ORARI = {
    "alba",
    "mattino",
    "giorno",
    "pranzo",
    "pomeriggio",
    "tramonto",
    "crepuscolo",
    "sera",
    "notte",
}


def _secondo_meteo(
    pool: list[str],
    stato: str | None,
    library: dict,
    minimo: int,
    solo_nuvole: bool = False,
    evento: bool = False,
) -> list[str]:
    """
    Il pool visto attraverso il tempo che fa, sopra `prefer`.

    Con la pioggia hanno la precedenza le immagini taggate `pioggia`. Col
    temporale quelle `temporale`, e se non bastano quelle `temporale` o
    `pioggia` insieme. Col bel tempo le immagini di pioggia, temporale e
    nuvole si mettono da parte.

    Il nuvoloso non restringe: mette da parte solo pioggia e temporale, e le
    immagini `nuvole` stanno nel pool accanto a quelle di sempre. Sono poche,
    e cosi' in una giornata coperta escono ogni tanto, non a ogni finestra.
    Con `solo_nuvole` (la priorita' delle prime ore nuvolose, vedi
    _priorita_nuvole) restano solo quelle, se ce n'e' almeno una.

    Come con `prefer_min`, il pool si restringe solo se restano almeno `minimo`
    immagini: con una sola, la fascia resterebbe ferma su quella per tutte le
    ore di pioggia.

    Nelle fasce di un evento (`evento`) pioggia, temporale e priorita' delle
    nuvole non restringono: le immagini dell'evento col tempo che fa passano
    avanti nell'ordine della finestra (_prima_il_meteo), e quando sono uscite
    tutte escono le altre dell'evento. Un evento dura pochi giorni, e cosi' le
    sue immagini si vedono anche quando il brutto tempo dura.

    Col meteo disattivato (stato None) non si tocca niente: i tag del meteo
    contano come tutti gli altri. Senza previsioni lo stato e' asciutto (vedi
    meteo.del_giorno).
    """
    if not stato:
        return pool
    if stato == meteo.ASCIUTTO:
        da_parte = _TAG_METEO | {_TAG_NUVOLE}
        scelti = [i for i in pool if not da_parte & set(library.get(i) or [])]
        return scelti if len(scelti) >= minimo else pool
    if stato == meteo.NUVOLOSO:
        if solo_nuvole and not evento:
            scelti = [i for i in pool if _TAG_NUVOLE in (library.get(i) or [])]
            if scelti:
                return scelti
        scelti = [
            i
            for i in pool
            if _TAG_NUVOLE in (tag := set(library.get(i) or [])) or not _TAG_METEO & tag
        ]
        return scelti if len(scelti) >= minimo else pool
    if evento:
        return pool
    gruppi = (
        [{meteo.TEMPORALE}, _TAG_METEO]
        if stato == meteo.TEMPORALE
        else [{meteo.PIOGGIA}]
    )
    for tag in gruppi:
        scelti = [i for i in pool if tag & set(library.get(i) or [])]
        if len(scelti) >= minimo:
            return scelti
    return pool


def _con_meteo(
    rule: dict, stato: str | None, momenti: list | None = None, nuvole: bool = False
) -> dict:
    """La regola col tempo dell'ora. Una COPIA, come in patch_rule."""
    if not stato:
        return rule
    patched = dict(rule)
    patched["meteo"] = stato
    if momenti:
        patched["momenti"] = momenti
    if nuvole:
        patched["nuvole"] = True
    return patched


def _priorita_nuvole(config: dict, ore_meteo: dict, ora: int) -> int:
    """
    La probabilita' (%) che in quell'ora nuvolosa una finestra peschi solo fra
    le immagini di nuvole: dipende da quante ore nuvolose di fila ci sono fino
    a quella, lei compresa (meteo.priorita_nuvole). 0 dopo le prime, e se l'ora
    non e' nuvolosa. Il conto riparte a mezzanotte e dopo ogni ora non nuvolosa.
    """
    if ore_meteo.get(ora) != meteo.NUVOLOSO:
        return 0
    n = 1
    while ore_meteo.get(ora - n) == meteo.NUVOLOSO:
        n += 1
    percento = meteo.priorita_nuvole(config)
    return percento[n - 1] if n <= len(percento) else 0


def _estratta_nuvole(rule: dict, ordinale: int, percento: int) -> bool:
    """
    Il tiro della finestra, fisso: sha256("nuvole|fascia|ordinale") in
    centesimi, sotto `percento`. Lo stesso su ogni dispositivo, e lo stesso
    numero per tutta la finestra: se questa passa da un'ora al 100% a una al
    60% il tiro non cambia.
    """
    if percento <= 0:
        return False
    testo = f"nuvole|{_chiave_fascia(rule)}|{ordinale}"
    tiro = int.from_bytes(hashlib.sha256(testo.encode("utf-8")).digest()[:4], "big")
    return tiro % 100 < percento


def _ha_nuvole(config: dict, pool: list[str]) -> bool:
    """Se nel pool c'e' un'immagine di nuvole."""
    library = config.get("image_library", {})
    return any(_TAG_NUVOLE in (library.get(i) or []) for i in pool)


def _momenti_meteo(regole: list[dict], pos: int) -> list:
    """
    Quando piove o e' nuvoloso, i momenti con cui le immagini del tempo entrano nella regola
    `regole[pos]` anche senza i suoi tag. `regole` sono quelle che coprono lo
    stesso istante, in ordine di priorita'.

    Sono i tag orari che la fascia richiede. Se non ne richiede (la fascia del
    venerdi' vuole jolly/sport, Halloween vuole horror) quelli della prima
    regola sotto di lei che ne richiede: e' lei che dice che ora e', senza che
    il codice debba conoscere gli orari di nessuno.
    """
    for rule in regole[pos:]:
        momenti = TAG_ORARI & set(rule.get("include") or [])
        if momenti:
            return sorted(momenti)
    return []


def _rule_signature(rule: dict) -> str:
    """
    Identita' della regola: indicizza i memo in log.json, e fa da seme al mazzo
    quando la regola ne usa uno suo (vedi _ricerca_finestra).

    `prefer` e il periodo si aggiungono solo se presenti, cosi' le regole che non
    li usano conservano la firma che avevano prima dei periodi e lo storico
    gia' scritto resta valido.
    """
    parti = [
        str(rule.get("from", "")),
        str(rule.get("to", "")),
        ",".join(sorted(rule.get("include", []))),
        ",".join(sorted(rule.get("exclude", []))),
        str(rule.get("match", "all")),
    ]
    if rule.get("season_exclude"):
        parti.append("se:" + ",".join(sorted(rule["season_exclude"])))
    if rule.get("veto"):
        parti.append("v:" + ",".join(sorted(rule["veto"])))
    if rule.get("prefer"):
        parti.append("p:" + ",".join(sorted(rule["prefer"])))
        if rule.get("prefer_min"):
            parti.append("pm:" + str(rule["prefer_min"]))
    if rule.get("_period"):
        parti.append("s:" + str(rule["_period"]))
    # Il tempo cambia il pool, quindi il mazzo: pioggia e sereno hanno ognuno il
    # suo. Col meteo disattivato la firma resta quella di prima.
    if rule.get("meteo"):
        parti.append("m:" + rule["meteo"])
    if rule.get("momenti"):
        parti.append("mo:" + ",".join(rule["momenti"]))
    if rule.get("nuvole"):
        parti.append("nu:1")
    return "|".join(parti)


# ═══════════════════════════════════════════════════════════════════════════════
#  Memoria della finestra corrente (log.json)
# ═══════════════════════════════════════════════════════════════════════════════
#
#  Lo storico e' scritto solo da questo processo, mai dalla GUI: config.json e'
#  quello che decidi tu, log.json e' quello che e' successo.
#
#  ATTENZIONE, non e' piu' quello che il nome suggerisce. Una versione precedente
#  scegliva l'immagine contando quante volte era uscita negli ultimi giorni, e
#  log.json era la fonte di quel conteggio. Oggi la scelta viene dal mazzo
#  (mazzo della fascia + ordinale della finestra), che e' deterministico e non guarda lo
#  storico: e' questo che permette a due PC di restare allineati senza parlarsi.
#
#  Cio' che resta a log.json e' solo:
#    1. il memo della finestra corrente, perche' lo sfondo non cambi a ogni giro
#       dello scheduler;
#    2. il ricordo di un'estrazione forzata, valida fino a fine finestra.
#
#  Per entrambe servono le voci di oggi (e quelle di ieri, per una finestra a
#  cavallo della mezzanotte). Tutto il resto e' solo cronologia leggibile.


def history_days(config: dict) -> int:
    """
    Per quanti giorni conservare le voci di log.json prima di potarle.

    NON influenza quale immagine esce: la scelta non legge lo storico. Alzarlo
    conserva solo piu' cronologia sul disco.
    """
    try:
        days = int(config.get("history_days", DEFAULT_HISTORY_DAYS))
    except (TypeError, ValueError):
        return DEFAULT_HISTORY_DAYS
    return days if days >= 1 else DEFAULT_HISTORY_DAYS


def load_history() -> list[dict]:
    """Un log.json rovinato non deve impedire all'app di partire."""
    try:
        with open(HISTORY_FILE, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, list) else []
    except FileNotFoundError:
        return []
    except (json.JSONDecodeError, OSError) as e:
        log(f"[WARN] log.json illeggibile, riparto da zero: {e}")
        return []


def _save_history(entries: list[dict]):
    try:
        with open(HISTORY_FILE, "w", encoding="utf-8") as f:
            json.dump(entries, f, indent=1, ensure_ascii=False)
    except OSError as e:
        log(f"[WARN] Impossibile scrivere log.json: {e}")


def _prune_history(entries: list[dict], days: int, now: datetime) -> list[dict]:
    """Butta le voci piu' vecchie della finestra. Le date ISO si ordinano da sole."""
    limit = (now - timedelta(days=days)).strftime("%Y-%m-%d")
    return [e for e in entries if e.get("day", "") >= limit]


def _window_entry(entries: list[dict], day: str, sig: str, bucket: int) -> dict | None:
    """L'estrazione gia' decisa per questa finestra di rotazione, se esiste."""
    for e in entries:
        if e.get("day") == day and e.get("rule") == sig and e.get("bucket") == bucket:
            return e
    return None


def _senza_meteo(sig: str) -> str:
    """La firma senza le parti del meteo: la stessa fascia, con qualunque tempo."""
    return "|".join(p for p in sig.split("|") if not p.startswith(("m:", "mo:")))


def _gemella_meteo(entries: list[dict], day: str, sig: str, bucket: int) -> dict | None:
    """
    La stessa finestra di rotazione registrata con un altro tempo, la piu'
    recente. L'ordinale della finestra non dipende dal meteo, solo da orari e
    rotazione, quindi il bucket coincide.
    """
    base = _senza_meteo(sig)
    for e in reversed(entries):
        if (
            e.get("day") == day
            and e.get("bucket") == bucket
            and e.get("rule") != sig
            and _senza_meteo(str(e.get("rule", ""))) == base
        ):
            return e
    return None


def _lunghezza(start: int, end: int) -> int:
    """Durata della fascia in minuti. Inizio e fine uguali: tutto il giorno."""
    return (end - start) % 1440 or 1440


def _finestre_del_giorno(rule: dict, giorno: date, rotate: int, config: dict) -> int:
    """
    Quante finestre di rotazione ha la regola in quel giorno.

    Arrotondato, non per eccesso: la fascia si divide in parti uguali di durata
    vicina a `rotate`. Per eccesso, una fascia solare di 66 minuti con rotate=60
    aveva una seconda finestra di 6 minuti, e lo sfondo cambiava per niente.

    Si contano alle coordinate di RIFERIMENTO (sun.coords_riferimento), non a
    quelle del dispositivo: il conteggio decide il numero della finestra e
    quindi la carta del mazzo, e deve essere lo stesso ovunque. Contato sul
    posto, a 6 km di distanza la fascia della sera era gia' 22 finestre avanti:
    un PC che cambia sede, o il telefono in giro, saltavano avanti e indietro
    nel mazzo e rivedevano le stesse carte. Gli orari delle finestre restano
    locali: vedi _window_ordinal.
    """
    start, end = slot_bounds(rule, giorno, config, sun.coords_riferimento(config))
    if sun.fascia_assente(rule.get("from"), rule.get("to"), start, end):
        return 0  # quel giorno la fascia non c'e': il mazzo non deve avanzare
    return max(1, int(_lunghezza(start, end) / rotate + 0.5))


# Le finestre di ogni giorno da EPOCH e le loro somme, per non ripercorrere
# l'anno a ogni chiamata. Chiave: (from, to, rotate, lat, lon di riferimento) -
# e' tutto cio' che determina il numero delle finestre. Non il periodo: le patch
# sui tag non cambiano gli orari, cosi' un cambio di periodo non invalida la
# tabella. Tre liste, indice = giorni da EPOCH:
#   per[i]  finestre del giorno i
#   cum[i]  finestre dei giorni prima di i
#   gru[i]  finestre dei giorni prima di i che hanno il gruppo di i (vedi GRUPPI)
_TABELLE: dict[tuple, tuple[list[int], list[int], list[int]]] = {}


def _tabella(
    rule: dict, rotate: int, config: dict, fino: int
) -> tuple[list[int], list[int], list[int]]:
    """Le tre liste della regola, calcolate almeno fino all'indice `fino` compreso."""
    lat, lon = sun.coords_riferimento(config)
    chiave = (str(rule.get("from", "")), str(rule.get("to", "")), rotate, lat, lon)
    tabella = _TABELLE.get(chiave)
    if tabella is None:
        tabella = _TABELLE[chiave] = ([], [0], [0])
    per, cum, gru = tabella
    while len(per) < fino:
        i = len(per)
        per.append(
            _finestre_del_giorno(rule, EPOCH + timedelta(days=i), rotate, config)
        )
        cum.append(cum[i] + per[i])
        k = i + 1
        gru.append(gru[k - GRUPPI] + per[k - GRUPPI] if k >= GRUPPI else 0)
    return tabella


def _finestre_fino_a(rule: dict, giorno: date, rotate: int, config: dict) -> int:
    """
    Quante finestre ha avuto la regola da EPOCH al giorno PRECEDENTE a `giorno`.

    Somma cumulativa, non moltiplicazione. Con le fasce ancorate al sole la
    durata cambia ogni giorno - la fascia 'notte' passa da 7 finestre a giugno a
    13 a dicembre - e la vecchia formula `giorni * per_giorno` farebbe saltare il
    mazzo di centinaia di posizioni il primo giorno in cui per_giorno cambia,
    bruciando immagini che non si vedrebbero mai.

    Per le regole a orario fisso per_giorno e' costante e il risultato coincide
    con la vecchia formula: storico e posizione nel mazzo non si spostano.
    """
    if giorno <= EPOCH:
        return 0
    indice = (giorno - EPOCH).days
    return _tabella(rule, rotate, config, indice)[1][indice]


def _finestre_del_gruppo_fino_a(
    rule: dict, giorno: date, gruppo: int, rotate: int, config: dict
) -> int:
    """
    Come _finestre_fino_a, contando solo i giorni di quel gruppo: e' il numero
    della finestra nel mazzo del gruppo (vedi GRUPPI).
    """
    indice = max(0, (giorno - EPOCH).days)
    # il primo giorno del gruppo da `giorno` in poi: prima non ce ne sono altri
    indice += (gruppo - indice) % GRUPPI
    return _tabella(rule, rotate, config, indice)[2][indice]


def _giorno_dell_ordinale(
    rule: dict, ordinale: int, rotate: int, config: dict, vicino: date
) -> tuple[int, int]:
    """
    Il giorno a cui appartiene la finestra numero `ordinale` (in giorni da
    EPOCH) e la sua posizione fra le finestre di quel giorno. `vicino` e' da
    dove cominciare a cercare: il giorno stesso, o quello dopo per la coda di
    una fascia che scavalca la mezzanotte.
    """
    i = max(0, (vicino - EPOCH).days)
    cum = _tabella(rule, rotate, config, i + 1)[1]
    while i > 0 and cum[i] > ordinale:
        i -= 1
    # In avanti finche' la finestra non cade nel giorno. Il limite serve solo a
    # una fascia min/max che dal riferimento non si vede piu' per mesi.
    for _ in range(800):
        if _tabella(rule, rotate, config, i + 1)[1][i + 1] > ordinale:
            break
        i += 1
    return i, ordinale - cum[i]


def _window_ordinal(rule: dict, now: datetime, rotate: int, config: dict) -> int:
    """
    Numero progressivo della finestra, contando solo quelle che la regola copre.
    Se contassimo il tempo assoluto, le ore in cui la regola non e' attiva
    farebbero avanzare il mazzo e salterebbero delle immagini.
    """
    giorno = now.date()
    start, end = slot_bounds(rule, giorno, config)
    cur = now.hour * 60 + now.minute

    if start >= end and cur < end:
        # Coda dopo la mezzanotte: la finestra e' iniziata ieri e al conteggio
        # di ieri appartiene.
        giorno -= timedelta(days=1)
        start, end = slot_bounds(rule, giorno, config)
        cur += 1440
    elif cur < start:
        cur = start  # fuori fascia: si resta sulla prima finestra

    # Finestre di uguale durata: la fascia, coi suoi orari locali, e' divisa in
    # tante parti quante sono le finestre del giorno alle coordinate di
    # riferimento. Cosi' ogni dispositivo ha lo stesso numero di finestre, con
    # gli stessi numeri, e cambia solo l'ora in cui passa dall'una all'altra.
    # Almeno una: se al riferimento oggi la fascia non c'e' (min/max) ma qui si',
    # resta sulla prima finestra di domani.
    per_giorno = max(1, _finestre_del_giorno(rule, giorno, rotate, config))
    offset = min((cur - start) * per_giorno // _lunghezza(start, end), per_giorno - 1)
    return _finestre_fino_a(rule, giorno, rotate, config) + offset


#  Il mazzo
#
#  Il mazzo e' della FASCIA ORARIA, non della regola: tutte le regole con lo
#  stesso orario e la stessa rotazione (l'override del lunedi', quello del
#  mercoledi', le feriali, con qualunque tempo) pescano dallo stesso mazzo.
#  Prima ognuna aveva il suo, e tre mazzi con quasi le stesse immagini davano
#  la stessa carta lunedi', mercoledi' e giovedi'.
#
#  Il mazzo della fascia contiene l'UNIVERSO della fascia: l'unione dei pool di
#  tutte le sue regole, di ogni giorno della settimana, viste attraverso gli
#  strati del giorno. Ogni finestra prende la carta di turno se la regola che
#  vince la ammette, altrimenti una lontana nel mazzo (vedi _ordine_di_ricerca).
#
#  I giri si contano dall'inizio (EPOCH), e un'immagine con una data di
#  ingresso (config["ingressi"]) entra nei giri solo da quel giorno: se arriva a
#  giro iniziato si accoda in fondo a quel giro, senza spostare le altre carte.
#  Senza le date, passare da 13 a 14 immagini spostava giro e posizione di
#  ordinale // n e rimescolava tutto. Le immagini senza data ci sono da sempre.


#  I gruppi
#
#  Ogni fascia ha il suo mazzo e i mazzi non si conoscono. Le fasce della sera
#  (16-18, crepuscolo-20, 20-23, quelle del weekend) pescano quasi dalle stesse
#  immagini: la carta uscita ieri alle 19 in una fascia poteva essere quella di
#  turno oggi alle 20 in un'altra, e di sera una finestra su quattro mostrava
#  un'immagine vista nei tre giorni prima.
#
#  Per questo le immagini sono divise in GRUPPI gruppi fissi, per
#  sha256("gruppo|immagine"), e i giorni girano sui gruppi a turno da EPOCH: in
#  un giorno escono le immagini del suo gruppo, in qualunque fascia. Un'immagine
#  torna quindi dopo almeno GRUPPI giorni. Ogni fascia ha un mazzo per gruppo,
#  con le sole carte di quel gruppo e un suo conteggio delle finestre (quelle
#  dei giorni del gruppo), e per il resto funziona come prima.
#
#  E' senza stato come tutto il resto: non serve sapere cosa e' uscito ieri, lo
#  dicono il giorno e il nome dell'immagine. Per questo vale uguale su ogni
#  dispositivo, con qualunque tempo e in qualunque posto.
#
#  Se il pool della finestra non ha (piu') carte del gruppo di oggi si passa al
#  mazzo intero della fascia, quello di prima, cominciando dai gruppi piu'
#  lontani dal giorno di oggi: succede coi pool piccoli e nelle fasce degli
#  eventi, e li' la distanza fra due uscite non e' garantita.

# In quanti gruppi sono divise le immagini, cioe' dopo quanti giorni un'immagine
# puo' tornare. NON cambiarlo mai: come EPOCH, sposta tutti i mazzi.
GRUPPI = 5


@lru_cache(maxsize=None)
def _gruppo_immagine(img: str) -> int:
    """Il gruppo dell'immagine, fisso: dipende solo dal suo nome."""
    impronta = hashlib.sha256(f"gruppo|{img}".encode("utf-8")).digest()
    return int.from_bytes(impronta[:4], "big") % GRUPPI


def _distanza_gruppi(a: int, b: int) -> int:
    """Quanti giorni separano, in un senso o nell'altro, i giorni di due gruppi."""
    return min((a - b) % GRUPPI, (b - a) % GRUPPI)


def _chiave_fascia(rule: dict) -> str:
    """
    L'identita' della fascia: orari e rotazione, senza spazi. 'sunset - 58m' e
    'sunset -58m' sono la stessa fascia e hanno lo stesso mazzo.
    """
    da = "".join(str(rule.get("from", "")).split())
    a = "".join(str(rule.get("to", "")).split())
    return f"{da}|{a}|{_rotate_of(rule)}"


def _hash_carta(seme: str, giro: int, img: str) -> bytes:
    """
    sha256("seme|giro|immagine"). Non random.Random: il suo shuffle dipende dagli
    interni di CPython, che nessuno garantisce stabili fra una versione e
    l'altra. SHA-256 da' gli stessi byte in qualunque linguaggio, ed e' questo
    che permette all'app Android di calcolare lo stesso mazzo dei PC.
    """
    return hashlib.sha256(f"{seme}|{giro}|{img}".encode("utf-8")).digest()


def _ordine_membri(
    membri: list[str], seme: str, giro: int, in_fondo: list[str] = ()
) -> list[str]:
    """
    Le carte che erano nel mazzo all'inizio del giro, nell'ordine di quel giro.

    Il mazzo e' diviso in due meta' fisse, per sha256("seme|immagine"): a ogni
    giro si rimescola ciascuna per conto suo e la prima va sempre davanti. Cosi'
    una carta torna dopo almeno mezzo giro: rimescolando tutto insieme, quella
    uscita per ultima poteva essere la prima del giro dopo, e una su otto
    tornava prima di mezzo giro.

    `in_fondo` sono le carte entrate a giro iniziato nel giro prima, quindi
    uscite per ultime: per questo giro stanno nella seconda meta'.

    Con una o due immagini l'unica sequenza sensata e' l'alternanza.
    """
    if len(membri) <= 2:
        return sorted(membri)
    per_rango = sorted(
        membri, key=lambda img: hashlib.sha256(f"{seme}|{img}".encode("utf-8")).digest()
    )
    davanti = set(per_rango[: (len(membri) + 1) // 2]) - set(in_fondo)
    prima = [c for c in membri if c in davanti]
    seconda = [c for c in membri if c not in davanti]

    def chiave(img):
        return _hash_carta(seme, giro, img)

    return sorted(prima, key=chiave) + sorted(seconda, key=chiave)


_RE_DATA = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


def _date_ingresso(config: dict) -> dict[str, date]:
    """
    config["ingressi"]: {immagine: "AAAA-MM-GG"}, il giorno in cui l'immagine e'
    entrata nella libreria. La scrive la GUI. Le date non valide si ignorano.
    """
    voci = config.get("ingressi")
    if not isinstance(voci, dict):
        return {}
    out = {}
    for img, testo in voci.items():
        if isinstance(testo, str) and _RE_DATA.fullmatch(testo):
            try:
                out[img] = date.fromisoformat(testo)
            except ValueError:
                pass
    return out


def _giro_di(
    carte: list[str], ingresso: dict[str, int], seme: str, ordinale: int
) -> tuple[list[str], int]:
    """
    Il mazzo del giro che contiene l'ordinale, e la posizione dell'ordinale nel
    giro.

    `ingresso` da' per ogni carta l'ordinale della prima finestra del giorno in
    cui e' entrata (0 o assente: da sempre). I giri si ripercorrono da EPOCH:
    un giro dura quante carte ha, e una carta che entra a giro iniziato si
    accoda in fondo e lo allunga di una finestra. Fra un ingresso e l'altro i
    giri hanno tutti la stessa durata e si saltano in blocco, quindi il costo
    dipende dal numero di ingressi, non dal tempo passato.
    """
    attese = sorted((ingresso[c], c) for c in carte if ingresso.get(c, 0) > 0)
    membri = [c for c in carte if ingresso.get(c, 0) <= 0]
    k = 0
    giro = inizio = 0
    recenti: list[str] = []  # entrate a giro iniziato nel giro prima

    while True:
        while k < len(attese) and attese[k][0] <= inizio:
            membri.append(attese[k][1])
            k += 1
        n = len(membri)
        if n == 0:
            if k >= len(attese) or attese[k][0] > ordinale:
                return [], 0  # nessuna carta ancora entrata
            inizio = attese[k][0]
            continue

        # Giri interi senza ingressi, prima di quello dell'ordinale
        salto = (ordinale - inizio) // n
        if k < len(attese):
            salto = min(salto, (attese[k][0] - inizio) // n)
        if salto > 0:
            giro += salto
            inizio += salto * n
            recenti = []
            continue

        fine = inizio + n
        tardive = []
        while k < len(attese) and attese[k][0] < fine:
            tardive.append(attese[k][1])
            k += 1
            fine += 1

        if ordinale < fine:
            return (
                _ordine_membri(membri, seme, giro, recenti) + tardive,
                ordinale - inizio,
            )

        membri += tardive
        recenti = tardive
        giro += 1
        inizio = fine


def _ordine_di_ricerca(mazzo: list[str], pos: int) -> list[str]:
    """
    In che ordine cercare la carta della finestra: prima quella di turno, poi a
    partire da meta' mazzo.

    Serve quando la carta di turno non va bene (la regola del giorno non la
    ammette, o e' gia' uscita oggi). Quella subito dopo sarebbe la carta della
    finestra successiva, e uscirebbe due volte di fila; a meta' mazzo la carta
    e' uscita, o uscira', a mezzo giro di distanza.
    """
    n = len(mazzo)
    if n == 0:
        return []
    meta = (n + 1) // 2
    altre = [(pos + meta + k) % n for k in range(n)]
    return [mazzo[pos]] + [mazzo[i] for i in altre if i != pos]


def _rotate_of(rule: dict) -> int:
    """La finestra di rotazione della regola, con i valori assurdi normalizzati."""
    try:
        r = int(rule.get("rotate_minutes", 60))
    except (TypeError, ValueError):
        return 60
    return r if r >= 1 else 60


def _regole_del_giorno(config: dict, giorno: date) -> list[tuple[dict, str, int, int]]:
    """
    Le regole casuali di quel giorno in ordine di priorita', ognuna con i confini
    (inizio, fine) gia' risolti in minuti.

    UNICO posto in cui l'ordine di priorita' e' definito. Prima era ripetuto in
    resolve_random, _regola_attiva e _shuffle_now: tre copie da tenere allineate
    a mano.

    Ordine, strato per strato dall'evento piu' interno alla stagione:
      1. fasce dello strato, override del giorno
      2. fasce dello strato, feriali / weekend
      3. fasce dello strato, ripiego su feriali quando il weekend non copre
    I festivi contano come domenica (nome_del_giorno).
    E in fondo le regole di base, con la stessa sequenza, filtrate dalla
    stagione. Un evento quindi cambia solo le ore che copre con le sue fasce:
    nelle altre si scende allo strato sotto, fino alla stagione.

    I confini si risolvono una volta per giorno e non per minuto: la ricostruzione
    della giornata interroga queste regole 1440 volte, e con le ancore solari
    ricalcolare alba e tramonto ogni volta costava piu' di tutto il resto.
    """
    day_name = nome_del_giorno(config, giorno)
    key = "weekend" if day_name in WEEKEND else "weekday"
    strati = strati_del_giorno(config, giorno)

    def fonti_di(regole: dict, etichetta: str) -> list[tuple[list | None, str]]:
        fonti = [
            (
                (regole.get("overrides") or {}).get(day_name),
                f"{etichetta}override {day_name}",
            ),
            (regole.get(key), f"{etichetta}{key}"),
        ]
        if key == "weekend":
            fonti.append((regole.get("weekday"), f"{etichetta}fallback weekday"))
        return fonti

    out = []

    def aggiungi(fonti, strato, suffisso=""):
        for regole, origine in fonti:
            for rule in regole or []:
                start, end = slot_bounds(rule, giorno, config)
                if sun.fascia_assente(rule.get("from"), rule.get("to"), start, end):
                    continue
                out.append(
                    (patch_rule(rule, strato, config), origine + suffisso, start, end)
                )

    for strato in strati:
        for period in strato["periodi"]:
            proprie = period.get("random_rules") or {}
            if proprie:
                etichetta = f"{strato['tipo']} {period.get('name', '?')} "
                aggiungi(fonti_di(proprie, etichetta), strato)

    stagione = strati[-1]
    aggiungi(
        fonti_di(config.get("random_rules", {}) or {}, ""),
        stagione,
        f" [{stagione['nome']}]",
    )
    return out


def _universi_del_giorno(config: dict, giorno: date) -> dict[str, set[str]]:
    """
    Per ogni fascia, l'unione dei pool di tutte le sue regole: di ogni giorno
    della settimana (feriali, weekend, tutti gli override), viste attraverso gli
    strati di quel giorno, senza meteo. E' il contenuto del mazzo della fascia.

    Tutti i giorni della settimana e non solo quello di oggi, cosi' l'universo
    resta lo stesso per l'intera stagione: cambia solo con gli strati (un
    evento, il cambio di stagione) o col config.

    Dalla libreria, senza guardare il disco: un file che manca su un PC non
    deve cambiare il mazzo, che e' lo stesso su tutti i dispositivi. La carta di
    un file mancante semplicemente non entra nel pool, e si passa alla prossima.
    """
    strati = strati_del_giorno(config, giorno)
    out: dict[str, set[str]] = {}
    pools: dict[str, list[str]] = {}  # molte regole sono uguali in piu' giorni

    def aggiungi(regole: dict, strato: dict):
        liste = [regole.get("weekday"), regole.get("weekend")]
        liste += [(regole.get("overrides") or {}).get(g) for g in WEEKDAYS]
        for lista in liste:
            for rule in lista or []:
                patched = patch_rule(rule, strato, config)
                sig = _rule_signature(patched)
                if sig not in pools:
                    pools[sig] = candidates_for_rule(config, patched, su_disco=False)
                out.setdefault(_chiave_fascia(rule), set()).update(pools[sig])

    for strato in strati:
        for period in strato["periodi"]:
            proprie = period.get("random_rules") or {}
            if proprie:
                aggiungi(proprie, strato)
    aggiungi(config.get("random_rules", {}) or {}, strati[-1])
    return out


# Universi gia' calcolati: (impronta del config, strati del giorno) -> universi.
# Calcolarli costa quanto il resto della giornata, ed e' lo stesso risultato per
# tutti i giorni di una stagione: senza cache la verifica dell'anno raddoppiava.
# L'impronta e' sul contenuto, perche' la GUI modifica il config sul posto.
_universi_cache: dict[tuple, dict[str, set[str]]] = {}


def _universi(config: dict, giorno: date) -> dict[str, set[str]]:
    impronta = hashlib.sha1(
        json.dumps(config, sort_keys=True, default=str).encode("utf-8")
    ).digest()
    chiave = (impronta, tuple(s["nome"] for s in strati_del_giorno(config, giorno)))
    if chiave not in _universi_cache:
        if len(_universi_cache) > 64:
            _universi_cache.clear()
        _universi_cache[chiave] = _universi_del_giorno(config, giorno)
    return _universi_cache[chiave]


def _prima_il_meteo(config: dict, rule: dict, ordine: list[str]) -> list[str]:
    """
    Nella fascia di un evento, col brutto tempo: l'ordine di ricerca con
    davanti le sue immagini col tempo che fa, ognuna nel suo ordine di mazzo.
    Con la pioggia prima le `pioggia`; col temporale le `temporale`, poi le
    `pioggia`; nelle ore con la priorita' delle nuvole le `nuvole`. Quando sono
    uscite tutte oggi escono le altre immagini dell'evento, e per ultime
    quelle senza i suoi tag che la fascia ammette coi propri (`match: any`):
    le immagini del tempo senza i tag dell'evento non entrano proprio (vedi
    image_matches_rule). Fuori dagli eventi, col sereno e nelle ore nuvolose
    senza priorita' l'ordine non cambia.
    """
    if not rule.get("meteo_con"):
        return ordine
    stato = rule.get("meteo")
    if stato == meteo.TEMPORALE:
        gruppi = [{meteo.TEMPORALE}, {meteo.PIOGGIA}]
    elif stato == meteo.PIOGGIA:
        gruppi = [{meteo.PIOGGIA}]
    elif stato == meteo.NUVOLOSO and rule.get("nuvole"):
        gruppi = [{_TAG_NUVOLE}]
    else:
        return ordine
    library = config.get("image_library", {})
    propri = set(rule["meteo_con"])
    sue = [c for c in ordine if propri & set(library.get(c) or [])]
    davanti: list[str] = []
    presi: set[str] = set()
    for gruppo in gruppi + [None]:
        for c in sue:
            if c not in presi and (gruppo is None or gruppo & set(library.get(c) or [])):
                davanti.append(c)
                presi.add(c)
    return davanti + [c for c in ordine if c not in presi]


def _ricerca_finestra(
    config: dict,
    universi: dict[str, set[str]],
    rule: dict,
    sig: str,
    pool: list[str],
    ordinale: int,
    giorno: date,
) -> list[str]:
    """
    Le immagini del pool nell'ordine in cui la finestra le cerca: la prima non
    ancora uscita oggi e' la sua. `giorno` e' quello della sequenza.

    Il mazzo e' quello della fascia se il pool ci sta dentro. Non ci sta quando
    piove e la regola ammette immagini di pioggia che nessuna regola della
    fascia ha nei tag: allora la regola usa un mazzo suo, col seme della firma.

    Prima le carte del gruppo del giorno, dal mazzo di quel gruppo (vedi
    GRUPPI). Poi le altre, dal mazzo intero, cominciando dai gruppi piu' lontani
    da oggi. In fondo, ordinate per nome, le immagini con una data di ingresso
    futura.

    Con la priorita' delle nuvole (`nuvole`) il pool e' di poche immagini in
    un mazzo di decine, e di solito una sola sta nel gruppo del giorno: sarebbe
    sempre la prima, e nei giorni misti, dove le "gia' uscite" sono quelle
    della giornata di riferimento, usciva a ogni finestra. Allora il mazzo e'
    solo quello delle nuvole, col seme della firma e senza gruppi: le finestre
    di fila prendono carte diverse, e una torna solo a giro finito.
    """
    rotate = _rotate_of(rule)
    date_ingresso = _date_ingresso(config)

    if rule.get("nuvole"):
        ingresso = {
            c: _finestre_fino_a(rule, date_ingresso[c], rotate, config)
            for c in pool
            if c in date_ingresso
        }
        mazzo, pos = _giro_di(list(pool), ingresso, sig, ordinale)
        ordine = _ordine_di_ricerca(mazzo, pos)
        visti = set(ordine)
        return _prima_il_meteo(config, rule, ordine + [c for c in pool if c not in visti])

    chiave = _chiave_fascia(rule)
    universo = universi.get(chiave, set())
    nel_pool = set(pool)
    if nel_pool <= universo:
        seme, carte = chiave, sorted(universo)
    else:
        seme, carte = sig, list(pool)

    # Il gruppo e' quello del giorno di calendario, anche per la coda dopo la
    # mezzanotte di una fascia notturna: cosi' tutte le finestre di una
    # giornata pescano dallo stesso gruppo, e quelle di ieri da un altro. Il
    # posto nel mazzo del gruppo si conta invece dal giorno a cui la finestra
    # appartiene: le finestre dei giorni del gruppo prima di quello, piu' il
    # suo posto nel giorno.
    gruppo = (giorno - EPOCH).days % GRUPPI
    indice, posto = _giorno_dell_ordinale(rule, ordinale, rotate, config, giorno)
    del_gruppo = [c for c in carte if _gruppo_immagine(c) == gruppo]
    ingresso = {
        c: _finestre_del_gruppo_fino_a(rule, date_ingresso[c], gruppo, rotate, config)
        for c in del_gruppo
        if c in date_ingresso
    }
    nel_gruppo = posto + _finestre_del_gruppo_fino_a(
        rule, EPOCH + timedelta(days=indice), gruppo, rotate, config
    )
    mazzo, pos = _giro_di(del_gruppo, ingresso, seme, nel_gruppo)
    ordine = [c for c in _ordine_di_ricerca(mazzo, pos) if c in nel_pool]
    visti = set(ordine)

    ingresso = {
        c: _finestre_fino_a(rule, date_ingresso[c], rotate, config)
        for c in carte
        if c in date_ingresso
    }
    mazzo, pos = _giro_di(carte, ingresso, seme, ordinale)
    altre = [
        c for c in _ordine_di_ricerca(mazzo, pos) if c in nel_pool and c not in visti
    ]
    # sorted e' stabile: a pari distanza resta l'ordine del mazzo
    altre.sort(key=lambda c: -_distanza_gruppi(_gruppo_immagine(c), gruppo))
    ordine += altre
    visti.update(altre)
    return _prima_il_meteo(config, rule, ordine + [c for c in pool if c not in visti])


def _copre(start: int, end: int, minuto: int) -> bool:
    """
    Se la fascia (in minuti) contiene quel minuto. Gestisce la mezzanotte.

    La fine e' esclusa: con 10:00-13:00 e 13:00-14:00 il minuto 13:00 e' della
    seconda. Inclusa, vinceva la fascia uscente e il cambio slittava alle 13:01.
    """
    if start == end:
        return True  # come in _lunghezza: tutto il giorno
    if start < end:
        return start <= minuto < end
    return minuto >= start or minuto < end


def regole_candidate(config: dict, quando: datetime) -> list[tuple[dict, str]]:
    """Le regole che coprono quell'istante, in ordine di priorita', col meteo dell'ora."""
    minuto = quando.hour * 60 + quando.minute
    ore_meteo = meteo.del_giorno(config, quando.date()) or {}
    stato = ore_meteo.get(quando.hour)
    coprono = [
        (rule, origine)
        for rule, origine, start, end in _regole_del_giorno(config, quando.date())
        if _copre(start, end, minuto)
    ]
    if stato not in _STATI_METEO:
        return [(_con_meteo(rule, stato), origine) for rule, origine in coprono]
    regole = [rule for rule, _ in coprono]
    percento = _priorita_nuvole(config, ore_meteo, quando.hour)
    out = []
    for i, (rule, origine) in enumerate(coprono):
        momenti = _momenti_meteo(regole, i)
        variante = _con_meteo(rule, stato, momenti)
        # La priorita' delle nuvole, come in sequenza_giornaliera ma senza
        # sapere cosa e' gia' uscito oggi ne' cosa ha deciso la finestra al suo
        # inizio: l'immagine la decide comunque lei.
        if percento and _estratta_nuvole(
            rule, _window_ordinal(rule, quando, _rotate_of(rule), config), percento
        ):
            if _ha_nuvole(config, candidates_for_rule(config, variante)):
                variante = _con_meteo(rule, stato, momenti, nuvole=True)
        out.append((variante, origine))
    return out


def _regola_attiva(config: dict, quando: datetime) -> dict | None:
    """La regola casuale a priorita' piu' alta che copre quell'istante."""
    candidate = regole_candidate(config, quando)
    return candidate[0][0] if candidate else None


def sequenza_giornaliera(config: dict, giorno: date, fino_a: int = 1439) -> list[dict]:
    """
    Tutte le finestre di rotazione della giornata, dalla mezzanotte, con
    l'immagine assegnata a ognuna.

    Ripercorre il giorno e assegna un'immagine a ogni finestra saltando quelle
    gia' uscite nelle fasce precedenti, cosi' nella stessa giornata non si
    ripetono.

    Non legge e non scrive nulla: ogni PC ricalcola la stessa sequenza dagli
    stessi ingressi, quindi l'unicita' giornaliera vale su tutte le macchine
    senza che debbano parlarsi. E' questa proprieta' che vieta di memorizzare la
    posizione nel mazzo: va sempre ricalcolata.

    Il meteo delle ore passate NON e' fra quegli ingressi: ogni dispositivo ne
    ha un ricordo suo (chi era spento non ce l'ha, chi era acceso ha le
    previsioni scaricate a un'altra ora). Per questo le immagini "gia' uscite"
    prima di una finestra non sono quelle uscite davvero col tempo che ha
    fatto, ma quelle di una giornata di riferimento che ha da mezzanotte il
    tempo di quest'ora: tutta asciutta per una finestra asciutta, tutta di
    pioggia per una di pioggia. E' uguale per tutti. Prima un PC acceso a
    mezzogiorno rifaceva la mattina asciutta, il telefono l'aveva vissuta con
    la pioggia, e alle 12 mostravano due immagini diverse.

    Da sola pero' lasciava tornare, dopo un cambio di tempo, le immagini uscite
    col tempo di prima. Allora una finestra salta anche le immagini uscite
    davvero oggi col meteo che il dispositivo conosce (vedi _sequenza). Due
    dispositivi con lo stesso meteo danno sempre la stessa immagine; con un
    passato diverso possono divergere, ma solo quando la carta di turno era
    gia' uscita su uno dei due.

    La usa sia lo scheduler (che ne vuole solo l'ultima) sia l'anteprima della
    GUI (che le vuole tutte): una passata sola invece di una per fascia.
    """
    ore_meteo = meteo.del_giorno(config, giorno) or {}
    stati = {ore_meteo.get(ora) for ora in range(min(fino_a, 1439) // 60 + 1)}
    riferimenti = {
        stato: _sequenza(config, giorno, fino_a, dict.fromkeys(range(24), stato))
        for stato in stati
        if stato
    }
    if not riferimenti:
        return _sequenza(config, giorno, fino_a, ore_meteo)
    if (
        len(riferimenti) == 1
        and len(set(ore_meteo.values())) == 1
        and len(ore_meteo) == 24
    ):
        return next(iter(riferimenti.values()))
    return _sequenza(config, giorno, fino_a, ore_meteo, riferimenti)


def _sequenza(
    config: dict,
    giorno: date,
    fino_a: int,
    ore_meteo: dict[int, str],
    riferimenti: dict[str, list[dict]] | None = None,
) -> list[dict]:
    """
    La passata di sequenza_giornaliera col meteo `ore_meteo`, ora per ora.

    Senza `riferimenti` ogni finestra salta le immagini uscite in quelle prima:
    cosi' si fanno le giornate di riferimento, con lo stesso tempo a tutte le
    ore. Con `riferimenti` (stato -> la sua giornata) una finestra salta le
    immagini che la giornata del suo stato ha dato alle finestre gia' finite,
    e anche quelle uscite davvero, qui, nelle finestre prima. Senza queste,
    un'immagine mostrata col sole tornava nella finestra di pioggia o di
    nuvoloso dopo (atletica_ostacoli il 14/11): la giornata di pioggia non
    l'aveva mai data. Se le immagini libere finiscono, si rinuncia prima a
    quelle uscite qui, poi a tutte: la giornata del proprio stato decide, ed
    e' la stessa su ogni dispositivo.
    """
    regole = _regole_del_giorno(config, giorno)
    if not regole:
        return []

    # Il meteo e' per ora: ogni regola ha al piu' una variante per stato, non
    # una per minuto.
    varianti: dict[tuple, dict] = {}
    # Per stato: le finestre della sua giornata di riferimento cominciate fin
    # qui, e le immagini di quelle gia' finite
    iniziate: dict[str, int] = dict.fromkeys(riferimenti or {}, 0)
    uscite: dict[str, set[str]] = {stato: set() for stato in riferimenti or {}}

    pools: dict[str, list[str]] = {}  # una volta per regola, non per finestra
    universi = None  # i mazzi delle fasce, alla prima finestra
    usate: set[str] = set()
    # Con `riferimenti`: le immagini date qui alle finestre gia' assegnate, e
    # quelle che la giornata del proprio stato ha dato alle finestre finite
    vere: set[str] = set()
    proprie: set[str] = set()
    sequenza: list[dict] = []
    ultima_finestra = None
    # La priorita' delle nuvole: se la finestra pesca solo fra le immagini di
    # nuvole. Lo decide una volta, al suo primo minuto nuvoloso con priorita',
    # e resta cosi' finche' e' nuvoloso: non cambia idea dopo aver preso
    # l'ultima immagine di nuvole, ne' quando l'ora dopo ha un'altra percentuale.
    solo_nuvole: dict[tuple, bool] = {}

    for minuto in range(min(fino_a, 1439) + 1):
        t = datetime(giorno.year, giorno.month, giorno.day) + timedelta(minutes=minuto)

        stato = ore_meteo.get(minuto // 60)
        if riferimenti is not None:
            # Uscita, nella giornata di riferimento, e' l'immagine di una
            # finestra finita: quella della finestra in corso resta libera
            for s, giornata in riferimenti.items():
                i = iniziate[s]
                while i < len(giornata) and giornata[i]["minuto"] <= minuto:
                    if i:
                        uscite[s].add(giornata[i - 1]["image"])
                    i += 1
                iniziate[s] = i
            proprie = uscite.get(stato, set())
            usate = proprie | vere

        # Prima regola per priorita' che copra il minuto E abbia immagini: lo
        # stesso criterio di resolve_random, cosi' l'anteprima e lo scheduler non
        # possono divergere su una regola dal pool vuoto.
        scelto = None
        percento = _priorita_nuvole(config, ore_meteo, minuto // 60)
        coprono = [
            k
            for k, (_, _, start, end) in enumerate(regole)
            if _copre(start, end, minuto)
        ]
        for pos, k in enumerate(coprono):
            rule, origine, _, _ = regole[k]
            base = rule
            momenti = None
            if stato:
                if stato in _STATI_METEO:
                    momenti = _momenti_meteo([regole[j][0] for j in coprono], pos)
                chiave = (k, stato, repr(momenti))
                if chiave not in varianti:
                    varianti[chiave] = _con_meteo(rule, stato, momenti)
                rule = varianti[chiave]
            sig = _rule_signature(rule)
            if sig not in pools:
                pools[sig] = sorted(candidates_for_rule(config, rule))
            if not pools[sig]:
                continue
            if stato == meteo.NUVOLOSO and (percento or solo_nuvole):
                # Le prime ore nuvolose: la finestra tira, e se le va bene (e
                # nel pool c'e' un'immagine di nuvole) pesca solo fra quelle
                n_finestra = _window_ordinal(base, t, _rotate_of(base), config)
                if percento and (k, n_finestra) not in solo_nuvole:
                    solo_nuvole[(k, n_finestra)] = _ha_nuvole(
                        config, pools[sig]
                    ) and _estratta_nuvole(base, n_finestra, percento)
                if solo_nuvole.get((k, n_finestra)):
                    chiave = (k, stato, repr(momenti), True)
                    if chiave not in varianti:
                        varianti[chiave] = _con_meteo(base, stato, momenti, nuvole=True)
                    rule = varianti[chiave]
                    sig = _rule_signature(rule)
                    if sig not in pools:
                        pools[sig] = sorted(candidates_for_rule(config, rule))
            scelto = (rule, origine, sig, pools[sig])
            break
        if scelto is None:
            continue

        rule, origine, sig, pool = scelto
        rotate = _rotate_of(rule)
        ordinale = _window_ordinal(rule, t, rotate, config)
        finestra = (sig, ordinale)
        if finestra == ultima_finestra:
            continue  # stessa finestra del minuto precedente, gia' assegnata
        ultima_finestra = finestra

        n = len(pool)
        if universi is None:
            universi = _universi(config, giorno)
        ricerca = _ricerca_finestra(config, universi, rule, sig, pool, ordinale, giorno)
        # la prima non ancora uscita oggi; se sono uscite tutte, la carta di turno.
        # Con la priorita' delle nuvole decide solo il loro mazzo (vedi
        # _ricerca_finestra): nei giorni misti le "uscite" sono quelle della
        # giornata di riferimento, che le nuvole le ha date nelle sue prime ore,
        # non in queste, e lasciava libera sempre la stessa. Negli eventi invece
        # il pool e' quello intero, con davanti le immagini di nuvole (vedi
        # _prima_il_meteo): si cerca la prima non uscita, come sempre.
        if rule.get("nuvole") and not rule.get("meteo_con"):
            scelta = ricerca[0]
        else:
            scelta = next((c for c in ricerca if c not in usate), None) or next(
                (c for c in ricerca if c not in proprie), ricerca[0]
            )
        if riferimenti is None:
            usate.add(scelta)
        else:
            vere.add(scelta)

        sequenza.append(
            {
                "minuto": minuto,
                "rule": rule,
                "origine": origine,
                "ordinale": ordinale,
                "image": scelta,
                "pool": n,
            }
        )

    return sequenza


def _scelta_giornaliera(config: dict, now: datetime) -> str | None:
    """L'immagine che tocca alla finestra corrente, o None se nessuna regola copre."""
    if not regole_candidate(config, now):
        return None
    sequenza = sequenza_giornaliera(config, now.date(), now.hour * 60 + now.minute)
    return sequenza[-1]["image"] if sequenza else None


def prossimo_cambio(config: dict, adesso: datetime) -> datetime:
    """
    L'inizio della prossima finestra di rotazione dopo `adesso`, anche di
    un'altra fascia o di un'altra ora di meteo, o la mezzanotte se oggi non ce
    ne sono piu'. Le finestre sono quelle di sequenza_giornaliera, la stessa
    passata che decide l'immagine, quindi lo scheduler si sveglia esattamente
    quando lo sfondo deve cambiare e non fino a check_interval_minutes dopo.
    """
    oggi = adesso.date()
    mezzanotte = datetime(oggi.year, oggi.month, oggi.day)
    minuto = adesso.hour * 60 + adesso.minute
    for voce in sequenza_giornaliera(config, oggi):
        if voce["minuto"] > minuto:
            return mezzanotte + timedelta(minutes=voce["minuto"])
    return mezzanotte + timedelta(days=1)


def pick_from_rule(
    config: dict, rule: dict, now: datetime, force_new: bool = False
) -> str | None:
    """
    L'immagine che tocca alla finestra di rotazione corrente.

    La sceglie `sequenza_giornaliera`, dal mazzo: qui non si conta nulla e non si
    guarda lo storico. Questa funzione ci mette solo la persistenza intorno.

    La scelta viene registrata in log.json per la finestra corrente, cosi' i giri
    successivi dello scheduler la ritrovano invece di riscrivere lo sfondo. Il
    calcolo e' deterministico e darebbe comunque lo stesso risultato: il memo
    serve a non toccare il desktop per niente, e a far durare un'estrazione
    forzata fino alla fine della sua finestra.

    force_new=True ignora la memoria ed estrae di nuovo, escludendo la corrente
    e le immagini che la sequenza del giorno assegna ad altre finestre.
    """
    pool = sorted(candidates_for_rule(config, rule))
    if not pool:
        return None

    try:
        rotate = int(rule.get("rotate_minutes", 60))
    except (TypeError, ValueError):
        rotate = 60
    if rotate < 1:
        rotate = 60

    day = now.strftime("%Y-%m-%d")
    sig = _rule_signature(rule)
    # Chiave del memo: l'ordinale della finestra. Col vecchio bucket d'orologio
    # una fascia solare (che non parte su un multiplo di rotate) poteva cambiare
    # finestra senza cambiare bucket, e lo sfondo restava fermo.
    bucket = _window_ordinal(rule, now, rotate, config)

    scelta = _scelta_giornaliera(config, now)
    if scelta is None:
        return None

    with _history_lock:
        entries = load_history()
        memo = _window_entry(entries, day, sig, bucket)

        if force_new:
            corrente = memo.get("image") if memo else scelta
            rest = [i for i in pool if i != corrente]
            # Escluse le immagini che la sequenza del giorno assegna ad altre
            # finestre: gia' uscite o in arrivo. Si usa la sequenza e non lo
            # storico locale perche' e' identica su tutti i PC; l'estrazione
            # resta casuale e vale solo qui, come prima. Se le esclusioni
            # svuotano il pool si rinuncia prima a quelle future, poi a tutte.
            sequenza = sequenza_giornaliera(config, now.date())
            minuto = now.hour * 60 + now.minute
            passate = {s["image"] for s in sequenza if s["minuto"] <= minuto}
            giornata = {s["image"] for s in sequenza}
            for escluse in (giornata, passate, set()):
                libere = [i for i in rest if i not in escluse]
                if libere:
                    scelta = random.choice(libere)
                    break
            if memo:
                entries.remove(memo)
            forzata = True
        else:
            forzata = False
            if memo:
                # un'estrazione manuale vale fino alla fine della sua finestra
                if memo.get("forced") and memo.get("image") in pool:
                    return memo["image"]
                # finestra gia' registrata con la stessa immagine: niente da scrivere
                if memo.get("image") == scelta:
                    return scelta
                entries.remove(memo)
            else:
                # Il meteo entra nella firma, quindi nel mazzo: quando il tempo
                # dell'ora cambia, la finestra passa all'immagine del mazzo
                # nuovo, la stessa che danno gli altri PC con quel tempo.
                # Tenere quella vecchia perche' il pool nuovo la ammette ancora
                # lasciava i PC disallineati fino a fine finestra (Gossamer su
                # uno, daffy_bugs sugli altri). Resta solo un'estrazione
                # manuale, che e' gia' di quel PC e basta.
                gemella = _gemella_meteo(entries, day, sig, bucket)
                if gemella and gemella.get("forced") and gemella.get("image") in pool:
                    scelta = gemella["image"]
                    forzata = True

        voce = {
            "ts": now.strftime("%Y-%m-%d %H:%M:%S"),
            "day": day,
            "image": scelta,
            "rule": sig,
            "bucket": bucket,
            "forced": forzata,
        }
        entries.append(voce)
        _save_history(_prune_history(entries, history_days(config), now))

    return scelta


def resolve_random(config: dict, now: datetime) -> tuple[str | None, str]:
    """
    Ritorna (percorso, categoria). La categoria dice quale regola ha vinto, e
    finisce nel log.

    Le regole arrivano gia' in ordine di priorita' da `_regole_del_giorno`:
    vince la prima che copre l'ora e ha almeno un'immagine.
    """
    giorno = now.date()
    for rule, origine in regole_candidate(config, now):
        image = pick_from_rule(config, rule, now)
        if image:
            cat = f"{origine} {_window(rule, giorno, config)}{_tags_of(rule)}"
            return resolve_path(config, image), cat
        log(f"[WARN] Regola '{origine}' senza immagini valide, proseguo.")
    return None, ""


def resolve_wallpaper(config: dict) -> tuple[str | None, str]:
    """Ritorna (percorso, categoria) della regola attiva adesso."""
    return resolve_random(config, datetime.now())


# ═══════════════════════════════════════════════════════════════════════════════
#  Cambio sfondo Windows
# ═══════════════════════════════════════════════════════════════════════════════

SPI_SETDESKWALLPAPER = 20
SPIF_UPDATEINIFILE = 0x01
SPIF_SENDCHANGE = 0x02

_last_wallpaper: str = ""


def set_wallpaper(path: str, category: str = "", forza: bool = False) -> bool:
    """
    Imposta lo sfondo. Se e' gia' quello impostato da qui non fa niente, cosi'
    lo scheduler non riscrive il desktop a ogni giro; forza=True lo reimposta
    comunque, per "Applica adesso": lo sfondo di Windows puo' essere stato
    cambiato da altro (un tema sincronizzato, a mano) senza che il tray lo sappia.
    """
    global _last_wallpaper
    if not path or not os.path.isfile(path):
        log(f"[WARN] Immagine non trovata: {path}")
        return False
    if path == _last_wallpaper and not forza:
        return False  # nessun cambiamento necessario
    stessa = path == _last_wallpaper
    result = ctypes.windll.user32.SystemParametersInfoW(
        SPI_SETDESKWALLPAPER, 0, path, SPIF_UPDATEINIFILE | SPIF_SENDCHANGE
    )
    if result:
        _last_wallpaper = path
        suffix = f" ({category})" if category else ""
        log(f"[OK] Sfondo {'riapplicato' if stessa else 'impostato'}{suffix}: {path}")
        # L'impronta del file applicato: la GUI la confronta col file su Drive
        # per accorgersi di una versione nuova con lo stesso nome
        try:
            sfondo_attuale.registra(path)
        except OSError as e:
            log(f"[WARN] Impronta dello sfondo non salvata: {e}")
    else:
        log(f"[ERR] Impossibile impostare lo sfondo: {path}")
    return bool(result)


# ═══════════════════════════════════════════════════════════════════════════════
#  Avvio automatico con Windows
# ═══════════════════════════════════════════════════════════════════════════════


def _target_path() -> Path:
    """File che l'avvio automatico deve lanciare: l'exe o questo script."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve()
    return Path(__file__).resolve()


def get_exe_path() -> str:
    """Comando da registrare per l'avvio automatico."""
    if getattr(sys, "frozen", False):
        return f'"{_target_path()}"'
    # pythonw evita la finestra della console a ogni accensione
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    interprete = pythonw if pythonw.exists() else Path(sys.executable)
    return f'"{interprete}" "{_target_path()}"'


def _voci_autostart(key) -> list[str]:
    """
    Nomi di tutte le voci Run che lanciano questa app, comunque si chiamino.

    Le versioni precedenti si registravano con nomi diversi ("ChamerTiger",
    " chameTiger", "   Chametiger"...) e ogni rinomina lasciava una voce in piu'.
    Riconoscerle dal comando, non dal nome, permette di ripulirle.
    """
    target = os.path.normcase(str(_target_path()))
    nomi = []
    i = 0
    while True:
        try:
            nome, valore, _ = winreg.EnumValue(key, i)
        except OSError:
            break
        if isinstance(valore, str) and target in os.path.normcase(valore):
            nomi.append(nome)
        i += 1
    return nomi


def is_autostart_enabled() -> bool:
    try:
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, REGISTRY_KEY, 0, winreg.KEY_READ)
        winreg.QueryValueEx(key, APP_NAME)
        winreg.CloseKey(key)
        return True
    except FileNotFoundError:
        return False


def enable_autostart():
    """
    Registra l'avvio automatico sotto APP_NAME e rimuove le voci duplicate.
    Si puo' chiamare a ogni avvio: logga solo quando cambia qualcosa.
    """
    comando = get_exe_path()
    with winreg.OpenKey(
        winreg.HKEY_CURRENT_USER,
        REGISTRY_KEY,
        0,
        winreg.KEY_READ | winreg.KEY_SET_VALUE,
    ) as key:
        for nome in _voci_autostart(key):
            if nome != APP_NAME:
                winreg.DeleteValue(key, nome)
                log(f"[OK] Rimossa voce di avvio duplicata: {nome!r}")

        try:
            attuale = winreg.QueryValueEx(key, APP_NAME)[0]
        except FileNotFoundError:
            attuale = None
        if attuale != comando:
            winreg.SetValueEx(key, APP_NAME, 0, winreg.REG_SZ, comando)
            log("[OK] Avvio automatico abilitato.")


def disable_autostart():
    """Rimuove tutte le voci che lanciano l'app, anche quelle con nomi vecchi."""
    with winreg.OpenKey(
        winreg.HKEY_CURRENT_USER,
        REGISTRY_KEY,
        0,
        winreg.KEY_READ | winreg.KEY_SET_VALUE,
    ) as key:
        nomi = _voci_autostart(key)
        for nome in nomi:
            winreg.DeleteValue(key, nome)
    if nomi:
        log("[OK] Avvio automatico disabilitato.")


# ═══════════════════════════════════════════════════════════════════════════════
#  System Tray
# ═══════════════════════════════════════════════════════════════════════════════


def make_tray_icon() -> Image.Image:
    return Image.open(BASE_DIR / "icon.ico")


def acquisisci_istanza_unica() -> bool:
    """
    True se siamo la prima istanza, False se un'altra e' gia' in esecuzione.

    Il mutex va tenuto in una variabile globale: se il riferimento viene
    raccolto dal garbage collector, Windows lo rilascia e il blocco sparisce.
    Non serve chiuderlo all'uscita, ci pensa il sistema anche in caso di crash.
    """
    global _mutex

    ERROR_ALREADY_EXISTS = 183
    _mutex = ctypes.windll.kernel32.CreateMutexW(
        None, False, "Chametiger_SingleInstance"
    )

    if ctypes.windll.kernel32.GetLastError() == ERROR_ALREADY_EXISTS:
        return False
    return _mutex != 0


_mutex = None


class ChametigerTray:
    def __init__(self):
        # None finche' non c'e' una configurazione letta con successo: mai un
        # config vuoto al suo posto. Lo scheduler riprova a leggerla.
        self.config = None
        self._config_illeggibile = False
        # L'impronta dell'ultimo config letto: va nel log quando cambia, e il
        # telefono mostra la stessa per lo stesso file
        self._impronta = None
        # L'ultima posizione scritta nel log: col calendario cambia a mezzanotte
        self._posizione = None
        self._rileggi_config()
        self._stop_event = threading.Event()
        self._icon = None
        self._no_slot_logged = False

    def _ascolta_richieste(self):
        """Riceve comandi locali dalla GUI e li inoltra all'istanza del tray."""
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as server:
                server.bind((IPC_HOST, IPC_PORT))
                server.listen()
                server.settimeout(1)
                # log("[INFO] Server IPC locale pronto.")

                while not self._stop_event.is_set():
                    try:
                        connessione, _ = server.accept()
                    except socket.timeout:
                        continue

                    with connessione:
                        try:
                            connessione.settimeout(2)
                            richiesta = bytearray()
                            while b"\n" not in richiesta and len(richiesta) <= 128:
                                blocco = connessione.recv(129 - len(richiesta))
                                if not blocco:
                                    break
                                richiesta.extend(blocco)

                            risposta = "Comando non riconosciuto"
                            if len(richiesta) <= 128:
                                comando = bytes(richiesta).decode("utf-8", "replace")
                                risposta = self._esegui_comando(comando.strip())
                            connessione.sendall(risposta.encode("utf-8") + b"\n")
                        except OSError as e:
                            log(f"[ERR] Richiesta IPC: {e}")
        except OSError as e:
            log(f"[ERR] Server IPC: {e}")

    def _esegui_comando(self, comando: str) -> str:
        """
        I comandi della GUI: le stesse voci del menu del tray. Le azioni lunghe
        vanno in un thread e rispondono subito OK: la GUI aspetta al massimo
        un paio di secondi, e il risultato lo legge nel log o sullo schermo.
        """
        azioni = {
            "carica_meteo": self._carica_meteo_ora,
            "applica": lambda: self._apply_now(None, None),
            "cambia": lambda: self._shuffle_now(None, None),
            "riapplica": self._riapplica_sfondo,
        }
        if comando == "ping":
            return f"OK {VERSIONE}"
        if comando in azioni:
            threading.Thread(target=azioni[comando], daemon=True).start()
            return "OK"
        if comando == "esci":
            # Dopo aver risposto: chiudere subito taglierebbe la risposta
            threading.Timer(0.5, self._quit, args=(self._icon, None)).start()
            return "OK"
        return "Comando non riconosciuto"

    def _riapplica_sfondo(self):
        """
        Rilegge dalla cartella il file dello sfondo attuale e lo reimposta,
        anche se il percorso e' lo stesso: serve quando su Drive e' arrivata
        una versione nuova dell'immagine con lo stesso nome.
        """
        try:
            percorso = sfondo_attuale.sfondo_di_windows() or _last_wallpaper
            if not percorso:
                log("[INFO] Nessuno sfondo da riapplicare.")
                return
            set_wallpaper(percorso, "versione aggiornata da Drive", forza=True)
        except Exception as e:
            log(f"[ERR] Riapplica sfondo: {e}")

    def _report_no_slot(self, always: bool = False):
        """
        Logga l'assenza di slot attivi.

        Lo scheduler passa always=False: la riga compare una volta sola e non si
        ripete a ogni ciclo, finche' non torna attivo uno slot. Le azioni manuali
        passano always=True, perche' un click vuole sempre un riscontro.
        """
        if always or not self._no_slot_logged:
            log("[INFO] Nessuno slot attivo al momento.")
        self._no_slot_logged = True

    def _rileggi_config(self) -> bool:
        """
        Rilegge config.json. Se non si legge, perche' Drive non ha montato la
        cartella, lo sta scrivendo o il file e' troncato, tiene l'ultima
        configurazione letta con successo: ripartire da zero vorrebbe dire
        restare senza regole, e quindi senza sfondo. Come per log.json, ma con
        "tengo la precedente" al posto di "riparto da zero".

        False solo se una configurazione buona non c'e' ancora mai stata.
        """
        try:
            self.config, impronta = load_config_e_impronta()
        except Exception as e:
            if not self._config_illeggibile:
                if self.config is None:
                    log(
                        f"[WARN] config.json non leggibile, riprovo ogni "
                        f"{RIPROVA_CONFIG_S} s: {e}"
                    )
                else:
                    log(
                        f"[WARN] config.json non leggibile, continuo con "
                        f"l'ultima configurazione letta: {e}"
                    )
            self._config_illeggibile = True
            return self.config is not None
        if self._config_illeggibile:
            log("[INFO] config.json di nuovo leggibile.")
            self._config_illeggibile = False
        if impronta != self._impronta:
            log(f"[INFO] Config {impronta}{' (cambiato)' if self._impronta else ''}.")
            self._impronta = impronta
        self._log_posizione()
        return True

    def _log_posizione(self):
        """
        Le coordinate di oggi nel log, quando cambiano: all'avvio, a mezzanotte
        col calendario settimanale, o quando le cambia il config. Come la riga
        [INFO] del telefono, per capire a colpo d'occhio se due dispositivi
        fanno i conti dallo stesso posto.
        """
        lat, lon = sun.coords(self.config)
        voce = sun.posizione_del_calendario(self.config)
        if voce is not None:
            giorno = sun.GIORNI_IT[date.today().weekday()]
            nome = str(voce.get("name") or "").strip()
            origine = f"calendario, {giorno}" + (f" {nome}" if nome else "")
        elif sun.HOSTNAME in (self.config.get("position_map") or {}):
            origine = f"position_map {sun.HOSTNAME}"
        else:
            origine = "latitude/longitude"
        posizione = (lat, lon, origine)
        if posizione != self._posizione:
            log(f"[INFO] Posizione {lat:.4f},{lon:.4f} ({origine}).")
            self._posizione = posizione

    # ── Thread principale del polling ────────────────────────────────────────
    def _run_scheduler(self):
        while not self._stop_event.is_set():
            if not self._rileggi_config():  # rilegge la config ad ogni ciclo
                self._stop_event.wait(RIPROVA_CONFIG_S)
                continue
            try:
                invalida_cache_file()
                # Si scarica agli orari fissi (meteo.ultimo_orario), anche al
                # primo giro: un download all'avvio darebbe al PC una
                # previsione diversa da quella del telefono fino all'orario
                # dopo. Se all'avvio meteo.json e' di prima dell'ultimo orario
                # scarica subito. Qui nel thread e non prima del tray, cosi'
                # l'icona compare subito anche con la rete lenta. Il primo
                # sfondo aspetta il download (al massimo i timeout di curl):
                # senza rete si sceglie come col sereno.
                meteo.aggiorna_se_serve(self.config, log)
                wallpaper, category = resolve_wallpaper(self.config)
                if wallpaper:
                    self._no_slot_logged = False
                    set_wallpaper(wallpaper, category)
                else:
                    self._report_no_slot()
            except Exception as e:
                log(f"[ERR] Scheduler: {e}")

            self._stop_event.wait(self._attesa())

    def _attesa(self) -> float:
        """
        I secondi fino al prossimo giro: all'inizio della prossima finestra o
        al prossimo download del meteo, se vengono prima dell'intervallo del
        config. L'intervallo resta come rete di sicurezza, per il config
        cambiato su Drive, i download falliti, il PC uscito dalla sospensione o
        un orologio spostato.
        """
        attesa = self.config.get("check_interval_minutes", 5) * 60
        try:
            adesso = datetime.now()
            sveglie = [prossimo_cambio(self.config, adesso)]
            download = meteo.prossimo_orario(self.config, adesso)
            if download is not None:
                sveglie.append(download)
            fra = (min(sveglie) - adesso).total_seconds() + MARGINE_RISVEGLIO_S
            attesa = min(attesa, max(fra, MARGINE_RISVEGLIO_S))
        except Exception as e:
            log(f"[ERR] Prossimo cambio: {e}")
        return attesa

    # ── Azioni menu tray ─────────────────────────────────────────────────────
    def _open_editor(self, icon, item):
        editor_path = BASE_DIR / "gui.py"
        subprocess.Popen([sys.executable, str(editor_path)])

    def _apply_now(self, icon, item):
        try:
            if not self._rileggi_config():
                return
            invalida_cache_file()
            wallpaper, category = resolve_wallpaper(self.config)
            if wallpaper:
                self._no_slot_logged = False
                set_wallpaper(wallpaper, category, forza=True)
            else:
                self._report_no_slot(always=True)
        except Exception as e:
            log(f"[ERR] Apply now: {e}")

    def _shuffle_now(self, icon, item):
        """Forza una nuova estrazione ignorando la finestra di rotazione."""
        try:
            if not self._rileggi_config():
                return
            invalida_cache_file()

            now = datetime.now()
            candidate = regole_candidate(self.config, now)
            if not candidate:
                log("[INFO] Nessuna regola attiva adesso.")
                return

            for rule, origine in candidate:
                image = pick_from_rule(self.config, rule, now, force_new=True)
                if image:
                    category = (
                        f"estrazione forzata, {origine} "
                        f"{_window(rule, now.date(), self.config)}{_tags_of(rule)}"
                    )
                    set_wallpaper(resolve_path(self.config, image), category)
                    return

            log("[WARN] Nessuna immagine valida per la regola attiva.")
        except Exception as e:
            log(f"[ERR] Shuffle: {e}")

    def _carica_meteo(self, icon, item):
        """Callback del tray per avviare il caricamento meteo."""
        self.carica_meteo()

    def carica_meteo(self):
        """Avvia il caricamento meteo senza bloccare l'interfaccia chiamante."""
        threading.Thread(target=self._carica_meteo_ora, daemon=True).start()

    def _carica_meteo_ora(self):
        """
        Riscarica subito le previsioni e riapplica lo sfondo. Cambia solo se il
        meteo dell'ora ha cambiato pool: la firma della regola contiene lo
        stato del tempo, quindi un memo preso col tempo vecchio non vale piu'.
        """
        try:
            if not self._rileggi_config():
                return
            if not meteo.aggiorna_se_serve(self.config, log, forza=True):
                return
            invalida_cache_file()
            wallpaper, category = resolve_wallpaper(self.config)
            if not wallpaper:
                self._report_no_slot(always=True)
            elif wallpaper == _last_wallpaper:
                log("[METEO] Lo sfondo attuale va gia' bene col meteo.")
            else:
                self._no_slot_logged = False
                set_wallpaper(wallpaper, category)
        except Exception as e:
            log(f"[ERR] Carica meteo: {e}")

    def _toggle_autostart(self, icon, item):
        if is_autostart_enabled():
            disable_autostart()
        else:
            enable_autostart()

    def _quit(self, icon, item):
        self._stop_event.set()
        if icon is not None:
            icon.stop()

    # ── Build menu ───────────────────────────────────────────────────────────
    def _build_menu(self):
        def autostart_label(item):
            return (
                "* Avvio con Windows"
                if is_autostart_enabled()
                else "  Avvio con Windows"
            )

        return pystray.Menu(
            Item(f"Chametiger {VERSIONE}", None, enabled=False),
            pystray.Menu.SEPARATOR,
            Item("Applica adesso", self._apply_now),
            Item("Cambia immagine adesso", self._shuffle_now),
            Item("Carica meteo", self._carica_meteo),
            Item("Apri editor config", self._open_editor),
            pystray.Menu.SEPARATOR,
            Item(autostart_label, self._toggle_autostart),
            pystray.Menu.SEPARATOR,
            Item("Esci", self._quit),
        )

    # ── Entry point ──────────────────────────────────────────────────────────
    def run(self):
        if not acquisisci_istanza_unica():
            log("[INFO] Chametiger e' gia' in esecuzione, questa istanza si chiude.")
            return
        enable_autostart()

        log(f"Avvio Chametiger {VERSIONE}.")
        threading.Thread(target=self._ascolta_richieste, daemon=True).start()

        # Niente sfondo qui: lo imposta il primo giro dello scheduler, dopo aver
        # scaricato il meteo. Applicarlo prima faceva il calcolo due volte e
        # poteva cambiare l'immagine dopo un paio di secondi.

        t = threading.Thread(target=self._run_scheduler, daemon=True)
        t.start()

        self._icon = pystray.Icon(
            APP_NAME, make_tray_icon(), f"{APP_NAME} {VERSIONE}", self._build_menu()
        )
        self._icon.run()


# ═══════════════════════════════════════════════════════════════════════════════
if __name__ == "__main__":
    app = ChametigerTray()
    app.run()
