"""
L'impronta dello sfondo applicato, per accorgersi quando su Drive arriva una
versione diversa dell'immagine con lo stesso nome (una risoluzione piu' alta,
un ritocco).

Windows, quando imposta uno sfondo, ne fa una copia sua (TranscodedWallpaper)
e non rilegge piu' il file. Se poi Drive sostituisce il file con uno nuovo con
lo stesso nome, lo schermo continua a mostrare quello vecchio, e il tray non lo
riapplica perche' il percorso non e' cambiato.

Il tray, quando applica uno sfondo, scrive qui md5, dimensione e risoluzione
del file in quel momento (sfondo_attuale.json, accanto a app.py, uno per PC).
La GUI rilegge il file dalla cartella di Drive e confronta: se l'md5 e'
diverso, l'immagine su Drive non e' piu' quella sullo schermo.

Lo usano sia il tray (app.py) sia l'editor (gui.py). Niente pystray qui.
"""

import ctypes
import hashlib
import json
import os
from datetime import datetime
from pathlib import Path

BASE_DIR = Path(__file__).parent.resolve()
FILE_IMPRONTA = BASE_DIR / "sfondo_attuale.json"

SPI_GETDESKWALLPAPER = 0x0073
SPI_SETDESKWALLPAPER = 20
SPIF_UPDATEINIFILE = 0x01
SPIF_SENDCHANGE = 0x02

# La copia che Windows fa dello sfondo quando lo imposta
TRANSCODED = (
    Path(os.environ.get("APPDATA", ""))
    / "Microsoft"
    / "Windows"
    / "Themes"
    / "TranscodedWallpaper"
)

# Esiti di controlla()
UGUALE = "uguale"
DIVERSO = "diverso"
FORSE_DIVERSO = "forse_diverso"  # senza impronta: dalle date dei file
FORSE_UGUALE = "forse_uguale"
MANCANTE = "mancante"  # il file non c'e' piu' nella cartella
NESSUNO = "nessuno"  # non si sa quale sia lo sfondo


def stesso_percorso(a: str | None, b: str | None) -> bool:
    if not a or not b:
        return False
    return os.path.normcase(os.path.normpath(a)) == os.path.normcase(
        os.path.normpath(b)
    )


def md5_file(percorso: str) -> str:
    h = hashlib.md5()
    with open(percorso, "rb") as f:
        for blocco in iter(lambda: f.read(1 << 20), b""):
            h.update(blocco)
    return h.hexdigest()


def risoluzione(percorso: str) -> tuple[int, int] | None:
    try:
        from PIL import Image

        with Image.open(percorso) as img:
            return img.size
    except Exception:
        return None


def impronta(percorso: str) -> dict:
    """md5, byte, risoluzione e data di modifica del file, letti adesso."""
    st = os.stat(percorso)
    voce = {
        "percorso": str(percorso),
        "md5": md5_file(percorso),
        "byte": st.st_size,
        "modificato": datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds"),
    }
    dim = risoluzione(percorso)
    if dim:
        voce["larghezza"], voce["altezza"] = dim
    return voce


def registra(percorso: str) -> dict:
    """Scrive l'impronta dello sfondo appena applicato. Solleva OSError."""
    voce = impronta(percorso)
    voce["applicato"] = datetime.now().isoformat(timespec="seconds")
    tmp = FILE_IMPRONTA.with_suffix(".tmp")
    tmp.write_text(json.dumps(voce, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, FILE_IMPRONTA)
    return voce


def leggi() -> dict | None:
    try:
        voce = json.loads(FILE_IMPRONTA.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return voce if isinstance(voce, dict) and voce.get("percorso") else None


def sfondo_di_windows() -> str | None:
    """Il file che Windows dice di avere come sfondo, o None."""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        if not ctypes.windll.user32.SystemParametersInfoW(
            SPI_GETDESKWALLPAPER, len(buf), buf, 0
        ):
            return None
    except (AttributeError, OSError):
        return None  # non Windows
    valore = buf.value.strip()
    # Alcune versioni di Windows rispondono con la loro copia: non serve
    if not valore or "TranscodedWallpaper" in valore:
        return None
    return valore


def imposta(percorso: str) -> bool:
    """
    Imposta lo sfondo e ne registra l'impronta. Per la GUI quando il tray non
    e' in esecuzione: il tray usa app.set_wallpaper, che fa lo stesso.
    """
    try:
        ok = bool(
            ctypes.windll.user32.SystemParametersInfoW(
                SPI_SETDESKWALLPAPER,
                0,
                str(percorso),
                SPIF_UPDATEINIFILE | SPIF_SENDCHANGE,
            )
        )
    except (AttributeError, OSError):
        return False
    if ok:
        try:
            registra(percorso)
        except OSError:
            pass
    return ok


def controlla() -> dict:
    """
    Confronta il file dello sfondo, com'e' adesso nella cartella di Drive, con
    quello che era quando e' stato applicato.

    Ritorna {"esito", "percorso", "prima", "adesso", "nota"}: "prima" e'
    l'impronta registrata al momento dell'applicazione (None se manca),
    "adesso" quella del file oggi (None se il file non c'e').

    Senza impronta (sfondo applicato da una versione che non la scriveva, o
    da altro) si confrontano le date: se il file e' piu' recente della copia
    di Windows, e' arrivato dopo.
    """
    registrata = leggi()
    windows = sfondo_di_windows()
    nota = ""

    if windows and registrata and not stesso_percorso(windows, registrata["percorso"]):
        nota = "Lo sfondo di Windows non e' l'ultimo applicato da Chametiger."
        registrata = None
    percorso = windows or (registrata or {}).get("percorso")
    esito = {
        "esito": NESSUNO,
        "percorso": percorso,
        "prima": registrata,
        "adesso": None,
        "nota": nota,
    }
    if not percorso:
        return esito
    if not os.path.isfile(percorso):
        esito["esito"] = MANCANTE
        return esito

    adesso = impronta(percorso)
    esito["adesso"] = adesso
    if registrata and registrata.get("md5"):
        esito["esito"] = UGUALE if adesso["md5"] == registrata["md5"] else DIVERSO
        return esito

    esito["nota"] = (nota + " " if nota else "") + (
        "Manca l'impronta del momento in cui e' stato applicato: confronto le date dei file."
    )
    try:
        copia = TRANSCODED.stat().st_mtime
        file = os.stat(percorso).st_mtime
    except OSError:
        esito["esito"] = FORSE_DIVERSO
        return esito
    # 2 secondi di margine: il file e la copia si scrivono quasi insieme
    esito["esito"] = FORSE_DIVERSO if file > copia + 2 else FORSE_UGUALE
    return esito
