"""
Chametiger - Editor grafico della configurazione
Richiede: tkinter (stdlib), Pillow
"""

import copy
import json
import socket
import tkinter as tk
import subprocess
import sys
import threading
from tkinter import ttk, filedialog, messagebox, simpledialog
from pathlib import Path
from datetime import date, datetime, timedelta

import date_mobili
import meteo
import sfondo_attuale
import sun
from versione import VERSIONE
from posizione_config import ConfigIllegibile, leggi_config, percorso_config

try:
    from PIL import Image, ImageTk

    HAS_PIL = True
except ImportError:
    HAS_PIL = False

BASE_DIR = Path(__file__).parent.resolve()
ICON_FILE = BASE_DIR / "icon.ico"
LOG_FILE = BASE_DIR / "chametiger.log"
IPC_HOST = "127.0.0.1"
IPC_PORT = 48621

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".webp", ".gif"}

WEEKDAYS_IT = {
    "monday": "Lunedì",
    "tuesday": "Martedì",
    "wednesday": "Mercoledì",
    "thursday": "Giovedì",
    "friday": "Venerdì",
    "saturday": "Sabato",
    "sunday": "Domenica",
}
WEEKDAYS_ORDER = list(WEEKDAYS_IT.keys())

# Le citta' pronte di Impostazioni -> Posizione e del calendario delle posizioni
CITTA = {
    "Napoli": (40.856400, 14.283437),
    "Portici": (40.8192, 14.3469),
    "Pescopagano": (41.0566, 13.9252),
    "Manduria": (40.4028, 17.6343),
    "Roma": (41.9028, 12.4964),
    "Milano": (45.4642, 9.1900),
    "Padova": (45.4064, 11.8768),
}

# ── Colori tema scuro ────────────────────────────────────────────────────────
BG = "#1e1e2e"
BG2 = "#2a2a3e"
BG3 = "#313145"
ACCENT = "#7aa2f7"
ACCENT2 = "#bb9af7"
FG = "#cdd6f4"
FG2 = "#a6adc8"
DANGER = "#f38ba8"
SUCCESS = "#a6e3a1"
ENTRY_BG = "#1a1a2e"

# ── Colori tema chiaro ───────────────────────────────────────────────────────
BG_LIGHT = "#f5f5f0"
BG2_LIGHT = "#ebebe6"
BG3_LIGHT = "#ddddd8"
ACCENT_LIGHT = "#3d6fd4"
ACCENT2_LIGHT = "#7c4fb5"
FG_LIGHT = "#1e1e2e"
FG2_LIGHT = "#555570"
ENTRY_BG_LIGHT = "#ffffff"


# I valori di config["theme"]: "system" segue il tema di Windows di ogni PC.
TEMI = {"dark": "Scuro", "light": "Chiaro", "system": "Tema del dispositivo"}

# Ogni quanto controllare il tema di Windows quando la GUI lo segue (ms).
CONTROLLO_TEMA_MS = 2000

# Ogni quanto rileggere meteo.json nella sezione Meteo delle impostazioni (ms).
AGGIORNA_METEO_MS = 60_000


def tema_di_sistema_scuro() -> bool:
    """
    Se Windows usa il tema scuro per le app (Impostazioni > Personalizzazione >
    Colori). Scuro se non si riesce a leggerlo, che e' il default della GUI.
    """
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
        ) as chiave:
            return winreg.QueryValueEx(chiave, "AppsUseLightTheme")[0] == 0
    except (ImportError, OSError):
        return True


def tema_scuro(config: dict) -> bool:
    """Il tema da usare ora: quello scelto, o quello di Windows con "system"."""
    tema = config.get("theme", "dark")
    if tema == "system":
        return tema_di_sistema_scuro()
    return tema != "light"


def barra_del_titolo(finestra: tk.Misc, scura: bool):
    """La barra del titolo di Windows scura o chiara come la finestra (Windows 10 20H1+)."""
    try:
        import ctypes

        hwnd = ctypes.windll.user32.GetParent(finestra.winfo_id())
        valore = ctypes.c_int(1 if scura else 0)
        # 20 = DWMWA_USE_IMMERSIVE_DARK_MODE
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            hwnd, 20, ctypes.byref(valore), ctypes.sizeof(valore)
        )
    except Exception:
        pass


def apply_theme(dark: bool):
    global BG, BG2, BG3, ACCENT, ACCENT2, FG, FG2, ENTRY_BG
    if dark:
        BG, BG2, BG3 = "#1e1e2e", "#2a2a3e", "#313145"
        ACCENT, ACCENT2 = "#7aa2f7", "#bb9af7"
        FG, FG2 = "#cdd6f4", "#a6adc8"
        ENTRY_BG = "#1a1a2e"
    else:
        BG, BG2, BG3 = BG_LIGHT, BG2_LIGHT, BG3_LIGHT
        ACCENT, ACCENT2 = ACCENT_LIGHT, ACCENT2_LIGHT
        FG, FG2 = FG_LIGHT, FG2_LIGHT
        ENTRY_BG = ENTRY_BG_LIGHT


# ═══════════════════════════════════════════════════════════════════════════════
#  Helper condivisi
# ═══════════════════════════════════════════════════════════════════════════════


def current_base_path(config: dict) -> str:
    """Cartella base delle immagini per il PC su cui gira la GUI."""
    hostname = socket.gethostname()
    path_map = config.get("path_map", {})
    return path_map.get(hostname, config.get("base_path", ""))


def is_absolute_path(p: str) -> bool:
    """True per /percorso, C:/percorso e \\\\server/share (non dipende dall'OS)."""
    s = str(p).replace("\\", "/")
    return s.startswith("/") or (len(s) > 1 and s[1] == ":")


def segna_ingresso(config: dict, img: str):
    """
    Scrive in config["ingressi"] che l'immagine entra nei mazzi oggi.

    Si chiama quando un'immagine riceve il suo primo tag, non quando entra in
    libreria: una scansione aggiunge immagini senza tag, che non entrano in
    nessun pool finche' qualcuno non le tagga. Col giorno della scansione,
    taggarle giorni dopo cambierebbe i giri gia' passati.

    La data dice ai dispositivi da quando contarla nei giri: il giro in corso
    prosegue e l'immagine si accoda in fondo, invece di rimescolare il mazzo
    (vedi app._giro_di).
    """
    config.setdefault("ingressi", {})[img] = date.today().isoformat()


def togli_ingresso(config: dict, img: str):
    """La data di un'immagine tolta dalla libreria non serve piu'."""
    ingressi = config.get("ingressi")
    if isinstance(ingressi, dict):
        ingressi.pop(img, None)
        if not ingressi:
            config.pop("ingressi")


def resolve_image_path(config: dict, filename: str) -> str:
    """Stessa logica di app.resolve_path, duplicata per non importare il tray."""
    if not filename:
        return ""

    base_path = current_base_path(config)
    default_base = config.get("base_path", "")
    path_map = config.get("path_map", {})

    if not is_absolute_path(filename):
        return str(Path(base_path) / filename)

    normalized = filename.replace("\\", "/")
    for kb in [default_base] + list(path_map.values()):
        if not kb:
            continue
        kb_norm = kb.replace("\\", "/").rstrip("/") + "/"
        if normalized.lower().startswith(kb_norm.lower()):
            return str(Path(base_path) / normalized[len(kb_norm) :])

    return filename


def to_library_key(config: dict, absolute_path: str) -> str:
    """Converte un percorso assoluto in chiave relativa alla cartella base."""
    base = current_base_path(config).replace("\\", "/").rstrip("/")
    norm = str(absolute_path).replace("\\", "/")
    if base and norm.lower().startswith(base.lower() + "/"):
        return norm[len(base) + 1 :]
    return norm


def ensure_defaults(cfg: dict) -> dict:
    cfg.setdefault("tags", [])
    cfg.setdefault("image_library", {})
    # history_days NON viene piu' aggiunta qui: l'editor non la espone, e un
    # config che non la ha usa il default di app.py. Quelli che ce l'hanno la
    # conservano, cosi' il comportamento non cambia sotto i piedi a nessuno.
    cfg.setdefault("seasons", [])
    cfg.setdefault("events", [])
    cfg.setdefault("latitude", 40.8518)  # Napoli
    cfg.setdefault("longitude", 14.2681)

    rules = cfg.setdefault("random_rules", {})
    rules.setdefault("weekday", [])
    rules.setdefault("weekend", [])
    rules.setdefault("overrides", {})
    for day in WEEKDAYS_ORDER:
        rules["overrides"].setdefault(day, [])

    return cfg


def dump_config(obj, width: int = 120, level: int = 0) -> str:
    """
    JSON compatto ma leggibile: le liste di tag stanno sempre su una riga, gli
    oggetti (regole, stagioni...) su una riga se ci stanno in `width` colonne,
    altrimenti vanno a capo come con indent=2. json.load lo legge identico.
    """
    flat = json.dumps(obj, ensure_ascii=False)
    if not isinstance(obj, (dict, list)) or not obj:
        return flat
    if isinstance(obj, list) and not any(isinstance(v, (dict, list)) for v in obj):
        return flat
    if 2 * level + len(flat) <= width:
        return flat
    pad = "  " * (level + 1)
    if isinstance(obj, dict):
        righe = [
            f"{pad}{json.dumps(k, ensure_ascii=False)}: {dump_config(v, width, level + 1)}"
            for k, v in obj.items()
        ]
        return "{\n" + ",\n".join(righe) + "\n" + "  " * level + "}"
    righe = [pad + dump_config(v, width, level + 1) for v in obj]
    return "[\n" + ",\n".join(righe) + "\n" + "  " * level + "]"


# ═══════════════════════════════════════════════════════════════════════════════
#  Finestra principale
# ═══════════════════════════════════════════════════════════════════════════════


class ChametigerEditor(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(f"Chametiger {VERSIONE} - Editor Configurazione")
        self.geometry("1040x780")
        self.minsize(900, 600)

        try:
            self.iconbitmap(ICON_FILE)
        except Exception:
            pass

        self.config_data: dict = {}
        # Le impostazioni com'erano all'ultimo salvataggio, per segnare quelle
        # cambiate: qui e non nella tab, che il cambio di tema ricrea
        self._impostazioni_salvate: dict = {}
        self._sezione_impostazioni = None
        self._load_config()
        self._rebuild_ui()
        self.after(CONTROLLO_TEMA_MS, self._segui_tema)

    def _rebuild_ui(self):
        # I widget leggono i colori globali (BG, FG, ...) solo quando vengono creati,
        # quindi per cambiare tema bisogna ricrearli tutti.
        tab = None
        if getattr(self, "_nb", None) is not None:
            try:
                tab = self._nb.index("current")
            except tk.TclError:
                pass
        self._scuro = tema_scuro(self.config_data)
        apply_theme(self._scuro)
        for child in self.winfo_children():
            child.destroy()
        self.configure(bg=BG)
        self._apply_styles()
        self._build_ui()
        if tab is not None:
            self._nb.select(tab)  # resta sulla tab in cui si era
        self.update_idletasks()
        barra_del_titolo(self, self._scuro)

    def _segui_tema(self):
        """
        Col tema del dispositivo, ricrea la GUI quando Windows passa da chiaro a
        scuro o viceversa. Con una finestra di dialogo aperta aspetta che si
        chiuda: ricreare la GUI la distruggerebbe a meta' di una modifica.
        """
        try:
            if (
                self.config_data.get("theme") == "system"
                and tema_di_sistema_scuro() != self._scuro
                and not any(isinstance(w, tk.Toplevel) for w in self.winfo_children())
            ):
                self._rebuild_ui()
        finally:
            self.after(CONTROLLO_TEMA_MS, self._segui_tema)

    # ── Carica / Salva config ────────────────────────────────────────────────
    def _load_config(self):
        try:
            self.config_data = ensure_defaults(leggi_config())
        except OSError as e:
            # Anche la cartella su Drive non ancora montata: meglio chiudere che
            # aprire un config vuoto e poi salvarlo sopra quello vero.
            messagebox.showerror("Errore", f"config.json non leggibile:\n{e}")
            self.destroy()
        except ConfigIllegibile as e:
            # Troncato o a meta' di una sincronizzazione: aprirlo e salvarlo
            # sovrascriverebbe quello buono.
            messagebox.showerror("config.json non valido", str(e))
            self.destroy()

    def _save_config(self):
        imp = getattr(self, "_impostazioni", None)
        if imp is not None and not imp.applica():
            return  # un campo delle impostazioni non e' valido: l'errore e' gia' a schermo
        try:
            # Prima il testo, poi il file: se la serializzazione fallisce il
            # config.json su disco resta intatto invece che troncato a meta'.
            testo = dump_config(self.config_data) + "\n"
            with open(percorso_config(), "w", encoding="utf-8") as f:
                f.write(testo)
            if imp is not None:
                imp.salvato()
            messagebox.showinfo("Salvato", "Configurazione salvata con successo!")
        except Exception as e:
            messagebox.showerror("Errore salvataggio", str(e))

    def _reload(self):
        self._load_config()
        messagebox.showinfo(
            "Ricaricato",
            "Configurazione ricaricata. Riavvia la GUI per rivedere tutto.",
        )

    def _show_log(self):
        if not LOG_FILE.exists():
            messagebox.showinfo("Log", f"Nessun log ancora scritto:\n{LOG_FILE}")
            return

        try:
            text = LOG_FILE.read_text(encoding="utf-8", errors="replace")
        except Exception as e:
            messagebox.showerror("Errore", f"Impossibile leggere il log:\n{e}")
            return

        dlg = tk.Toplevel(self)
        dlg.title("Chametiger - Log")
        dlg.configure(bg=BG)
        dlg.geometry("820x480")

        box = tk.Text(
            dlg,
            bg=ENTRY_BG,
            fg=FG,
            insertbackground=FG,
            font=("Consolas", 9),
            wrap="none",
            borderwidth=0,
        )
        scroll = ttk.Scrollbar(dlg, orient="vertical", command=box.yview)
        box.configure(yscrollcommand=scroll.set)

        box.insert("1.0", text)
        box.see("end")
        box.configure(state="disabled")

        scroll.pack(side="right", fill="y")
        box.pack(side="left", fill="both", expand=True, padx=(8, 0), pady=8)

    # ── Stili ttk ────────────────────────────────────────────────────────────
    def _apply_styles(self):
        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure("TNotebook", background=BG, borderwidth=0)
        style.configure(
            "TNotebook.Tab",
            background=BG3,
            foreground=FG2,
            padding=[10, 6],
            font=("Segoe UI", 9),
        )
        style.map(
            "TNotebook.Tab",
            background=[("selected", BG2)],
            foreground=[("selected", ACCENT)],
        )
        style.configure("TFrame", background=BG)
        style.configure("TLabel", background=BG, foreground=FG, font=("Segoe UI", 9))
        style.configure(
            "TCheckbutton", background=BG, foreground=FG, font=("Segoe UI", 9)
        )
        style.map("TCheckbutton", background=[("active", BG)])
        style.configure(
            "TRadiobutton", background=BG, foreground=FG, font=("Segoe UI", 9)
        )
        style.map("TRadiobutton", background=[("active", BG)])
        style.configure(
            "TButton",
            background=BG3,
            foreground=FG,
            padding=[8, 4],
            font=("Segoe UI", 9),
        )
        style.map(
            "TButton",
            background=[("disabled", BG2), ("active", ACCENT)],
            foreground=[("disabled", FG2), ("active", BG)],
        )
        style.configure(
            "Accent.TButton",
            background=ACCENT,
            foreground=BG,
            font=("Segoe UI Semibold", 9),
        )
        style.map(
            "Accent.TButton",
            background=[("disabled", BG3), ("active", ACCENT2)],
            foreground=[("disabled", FG2)],
        )
        style.configure(
            "Danger.TButton", background=DANGER, foreground=BG, font=("Segoe UI", 9)
        )
        style.configure(
            "Treeview",
            background=BG2,
            foreground=FG,
            fieldbackground=BG2,
            rowheight=26,
            font=("Segoe UI", 9),
        )
        style.configure(
            "Treeview.Heading",
            background=BG3,
            foreground=ACCENT,
            font=("Segoe UI Semibold", 9),
        )
        style.map(
            "Treeview",
            background=[("selected", ACCENT)],
            foreground=[("selected", BG)],
        )

    # ── Layout principale ────────────────────────────────────────────────────
    def _build_ui(self):
        header = tk.Frame(self, bg=BG, pady=12)
        header.pack(fill="x", padx=16)

        if HAS_PIL and ICON_FILE.is_file():
            try:
                ico = Image.open(ICON_FILE).resize((32, 32))
                self._header_icon = ImageTk.PhotoImage(ico)
                tk.Label(header, image=self._header_icon, bg=BG).pack(side="left")
            except Exception:
                pass

        tk.Label(
            header,
            text="Chametiger",
            bg=BG,
            fg=ACCENT,
            font=("Segoe UI Semibold", 16),
        ).pack(side="left", padx=(6, 0))
        tk.Label(
            header,
            text=f"v{VERSIONE}",
            bg=BG,
            fg=FG2,
            font=("Segoe UI", 10),
        ).pack(side="left", padx=(6, 0), pady=(6, 0))
        tk.Label(
            header,
            text="Editor Configurazione Sfondi",
            bg=BG,
            fg=FG2,
            font=("Segoe UI", 10),
        ).pack(side="left", padx=12)

        # ── Immagine "mascotte" appoggiata sulla linea superiore delle tab ─────
        HEADER_BG_IMAGE_FILE = BASE_DIR / "mascotte.png"
        HEADER_BG_IMAGE_SCALE = 6  # 2 = dimezza, 3 = un terzo, ecc.

        mascot_width = 0
        if HAS_PIL and HEADER_BG_IMAGE_FILE.is_file():
            try:
                header_bg_img = Image.open(HEADER_BG_IMAGE_FILE)
                # crop() elimina i margini trasparenti del PNG, che altrimenti
                # occuperebbero spazio coprendo le ultime tab.
                header_bg_img = header_bg_img.crop(header_bg_img.getbbox())
                new_size = (
                    header_bg_img.width // HEADER_BG_IMAGE_SCALE,
                    header_bg_img.height // HEADER_BG_IMAGE_SCALE,
                )
                header_bg_img = header_bg_img.resize(new_size, Image.LANCZOS)
                # self._header_bg_image tiene un riferimento forte all'immagine:
                # senza, Tkinter la "garbage-collecta" e sparisce dallo schermo.
                self._header_bg_image = ImageTk.PhotoImage(header_bg_img)
                mascot_width = new_size[0]
            except Exception:
                self._header_bg_image = None

        nb = ttk.Notebook(self)
        nb.pack(fill="both", expand=True, padx=16, pady=(0, 8))
        self._nb = nb

        # place(in_=nb, ...) usa il Notebook come riferimento: relx=1.0 = bordo
        # destro, rely=0.0 = bordo superiore (la linea delle tab); anchor="se"
        # mette l'angolo in basso a destra dell'immagine su quel punto.
        if mascot_width:
            header_bg_label = tk.Label(self, image=self._header_bg_image, bg=BG, bd=0)
            header_bg_label.place(in_=nb, relx=1.0, rely=0.0, anchor="se")

        self._build_tags_tab(nb)
        self._build_library_tab(nb)
        self._build_periods_tab(nb)
        self._build_rule_tabs(nb)
        self._build_random_override_tab(nb)
        self._build_preview_tab(nb)
        self._build_settings_tab(nb)
        nb.select(nb.index("end") - 1)  # tab predefinita all'avvio: Impostazioni
        nb.bind("<<NotebookTabChanged>>", self._cambio_tab)

        footer = tk.Frame(self, bg=BG, pady=8)
        # before=nb: il footer riceve il suo spazio prima del Notebook, cosi'
        # non viene schiacciato quando il contenuto di una tab e' molto alto.
        footer.pack(side="bottom", fill="x", padx=16, before=nb)

        def open_terminal():
            try:
                subprocess.Popen(
                    ["cmd", "/k"],
                    cwd=str(BASE_DIR),
                    creationflags=subprocess.CREATE_NEW_CONSOLE,
                )
            except Exception as e:
                messagebox.showerror("Errore", f"Impossibile aprire il terminale:\n{e}")

        ttk.Button(footer, text="Apri terminale", command=open_terminal).pack(
            side="left"
        )
        ttk.Button(footer, text="Mostra log", command=self._show_log).pack(
            side="left", padx=6
        )
        ttk.Button(
            footer,
            text="Salva configurazione",
            style="Accent.TButton",
            command=self._save_config,
        ).pack(side="right")
        ttk.Button(footer, text="Ricarica", command=self._reload).pack(
            side="right", padx=8
        )

    def _build_rule_tabs(self, nb: ttk.Notebook):
        self._rule_editors = []
        hint = (
            "Le regole di base valgono tutto l'anno, filtrate dalla stagione del giorno.\n"
            "Ordine: fasce degli eventi, fasce della stagione, override del giorno, "
            "poi feriali/festivi. La prima che copre l'ora attuale vince.\n"
            "Festivi: sabato, domenica, i giorni festivi personali e, se attive nelle "
            "impostazioni, le feste nazionali che nessun evento copre."
        )

        for key, label in (("weekday", "Feriali"), ("weekend", "Festivi")):
            frame = ttk.Frame(nb)
            nb.add(frame, text=label)
            tk.Label(
                frame, text=hint, bg=BG, fg=FG2, font=("Segoe UI", 9), justify="left"
            ).pack(anchor="w", padx=12, pady=(10, 6))
            ed = RuleEditor(frame, self.config_data, ["random_rules", key])
            ed.pack(fill="both", expand=True, padx=12, pady=(0, 12))
            self._rule_editors.append(ed)

    def _build_periods_tab(self, nb: ttk.Notebook):
        frame = ttk.Frame(nb)
        nb.add(frame, text="Stagioni ed eventi")
        self._periods_tab = PeriodsTab(frame, self.config_data, self)
        self._periods_tab.pack(fill="both", expand=True)

    def _build_preview_tab(self, nb: ttk.Notebook):
        frame = ttk.Frame(nb)
        nb.add(frame, text="Anteprima")
        self._preview_tab = PreviewTab(frame, self.config_data, self)
        self._preview_tab.pack(fill="both", expand=True)

    def _build_random_override_tab(self, nb: ttk.Notebook):
        frame = ttk.Frame(nb)
        nb.add(frame, text="Override giorno")

        top = tk.Frame(frame, bg=BG, pady=8)
        top.pack(fill="x", padx=12)
        tk.Label(top, text="Giorno:", bg=BG, fg=FG, font=("Segoe UI", 9)).pack(
            side="left"
        )
        self._rnd_day_var = tk.StringVar(value="monday")
        cb = ttk.Combobox(
            top,
            textvariable=self._rnd_day_var,
            values=[f"{v} ({WEEKDAYS_IT[v]})" for v in WEEKDAYS_ORDER],
            width=24,
            state="readonly",
        )
        cb.pack(side="left", padx=8)
        cb.bind("<<ComboboxSelected>>", lambda e: self._refresh_random_day())

        tk.Label(
            top,
            text="Queste regole hanno la precedenza su feriali e festivi. "
            "Una festa nazionale usa quelle della domenica.",
            bg=BG,
            fg=FG2,
            font=("Segoe UI", 9),
        ).pack(side="left", padx=12)

        self._rnd_day_frame = tk.Frame(frame, bg=BG)
        self._rnd_day_frame.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        self._refresh_random_day()

    def _refresh_random_day(self):
        day = self._rnd_day_var.get().split(" ")[0]
        for w in self._rnd_day_frame.winfo_children():
            w.destroy()
        self._rnd_day_editor = RuleEditor(
            self._rnd_day_frame, self.config_data, ["random_rules", "overrides", day]
        )
        self._rnd_day_editor.pack(fill="both", expand=True)

    # ── Tab tag ──────────────────────────────────────────────────────────────
    def _build_tags_tab(self, nb: ttk.Notebook):
        frame = ttk.Frame(nb)
        nb.add(frame, text="Tag")
        self._tags_tab = TagsTab(frame, self.config_data, self)
        self._tags_tab.pack(fill="both", expand=True, padx=12, pady=12)

    # ── Tab libreria immagini ────────────────────────────────────────────────
    def _build_library_tab(self, nb: ttk.Notebook):
        frame = ttk.Frame(nb)
        nb.add(frame, text="Libreria")
        self._library_tab = LibraryTab(frame, self.config_data)
        self._library_tab.pack(fill="both", expand=True, padx=12, pady=12)

    # ── Tab regole casuali ───────────────────────────────────────────────────
    def _build_random_tab(self, nb: ttk.Notebook):
        frame = ttk.Frame(nb)
        nb.add(frame, text="Regole casuali")
        self._random_tab = RandomRulesTab(frame, self.config_data)
        self._random_tab.pack(fill="both", expand=True, padx=12, pady=12)

    # Chiamato dagli altri tab quando cambia l'elenco dei tag.
    # Era definita annidata dentro _build_random_tab, quindi non era un metodo e
    # ogni rinomina di tag finiva in AttributeError.
    def notify_tags_changed(self):
        if hasattr(self, "_library_tab"):
            self._library_tab.refresh_tag_widgets()
        for ed in getattr(self, "_rule_editors", []):
            ed.refresh_tree()
        if hasattr(self, "_rnd_day_editor"):
            self._rnd_day_editor.refresh_tree()
        if hasattr(self, "_random_tab"):
            self._random_tab.refresh_filters()
        if hasattr(self, "_periods_tab"):
            self._periods_tab.refresh()

    # ── Tab impostazioni ─────────────────────────────────────────────────────
    def _build_settings_tab(self, nb: ttk.Notebook):
        frame = ttk.Frame(nb)
        nb.add(frame, text="Impostazioni")
        self._impostazioni = ImpostazioniTab(frame, self.config_data, self)
        self._impostazioni.pack(fill="both", expand=True)

    def _cambio_tab(self, _event=None):
        # Cambiando tab i campi delle impostazioni passano nel config, senza
        # salvare: cosi' l'anteprima e le altre tab li vedono subito
        imp = getattr(self, "_impostazioni", None)
        if imp is not None:
            try:
                imp.applica(silenzioso=True)
            except tk.TclError:
                pass


# ═══════════════════════════════════════════════════════════════════════════════
#  Tab: impostazioni
# ═══════════════════════════════════════════════════════════════════════════════

# La risposta del tray a un comando che non conosce (versione precedente)
NON_RICONOSCIUTO = "Comando non riconosciuto"

# Le chiavi del config che toccano le impostazioni: per sapere se applica()
# ha cambiato qualcosa, e solo allora ricalcolare l'anteprima.
CHIAVI_IMPOSTAZIONI = (
    "check_interval_minutes",
    "festivi",
    "theme",
    "base_path",
    "path_map",
    "latitude",
    "longitude",
    "position_map",
    "position_schedule",
    "meteo",
)


def chiedi_al_tray(comando: str, timeout: float = 2) -> str | None:
    """La risposta del tray a un comando, o None se non risponde (non e' avviato)."""
    try:
        with socket.create_connection((IPC_HOST, IPC_PORT), timeout=timeout) as c:
            c.sendall(comando.encode("utf-8") + b"\n")
            with c.makefile("r", encoding="utf-8") as stream:
                return stream.readline().strip()
    except OSError:
        return None


def dimensione_leggibile(byte: int | None) -> str:
    if byte is None:
        return "?"
    if byte < 1024 * 1024:
        return f"{byte / 1024:.0f} KB"
    return f"{byte / 1024 / 1024:.1f} MB".replace(".", ",")


def descrivi_impronta(voce: dict | None) -> str:
    if not voce:
        return "?"
    parti = []
    if voce.get("larghezza"):
        parti.append(f"{voce['larghezza']}x{voce['altezza']}")
    parti.append(dimensione_leggibile(voce.get("byte")))
    try:
        quando = datetime.fromisoformat(voce["modificato"])
        parti.append(f"modificata il {quando:%d/%m/%Y alle %H:%M}")
    except (KeyError, ValueError):
        pass
    return ", ".join(parti)


class ImpostazioniTab(tk.Frame):
    """
    Le impostazioni divise in sezioni, scelte dalla colonna a sinistra: se ne
    vede una alla volta, senza scorrere una pagina lunga.

    Le sezioni della configurazione non hanno un "Applica" ciascuna: i campi
    passano nel config tutti insieme con "Salva configurazione", in basso
    (applica()), e anche cambiando tab, cosi' l'anteprima li vede subito.
    Una sezione con modifiche non ancora salvate ha un pallino accanto al nome.

    Le azioni dello sfondo e del tray (le voci del menu del tray) valgono
    subito e non toccano il config.json.
    """

    CONFIGURAZIONE = (
        ("generale", "Generale"),
        ("cartella", "Cartella immagini"),
        ("posizione", "Posizione"),
        ("calendario", "Calendario posizioni"),
        ("meteo", "Meteo"),
    )
    AZIONI = (
        ("sfondo", "Sfondo attuale"),
        ("tray", "Tray e avvio"),
    )
    LARGHEZZA_TESTO = 640

    def __init__(self, parent, config_data: dict, app):
        super().__init__(parent, bg=BG)
        self.config_data = config_data
        self.app = app
        self.hostname = socket.gethostname()
        # Ogni sezione della configurazione: stato() e' la fotografia dei suoi
        # campi, scrivi() li porta nel config e ritorna un errore o None.
        self._sezioni: dict[str, tuple] = {}
        self._pagine: dict[str, tk.Frame] = {}
        self._voci: dict[str, tk.Label] = {}
        self._attuale = None
        self._ultimo_controllo = None
        self._build()

    # ── Struttura ────────────────────────────────────────────────────────────
    def _build(self):
        lato = tk.Frame(self, bg=BG2, width=210)
        lato.pack(side="left", fill="y")
        lato.pack_propagate(False)

        def gruppo(testo, nota):
            tk.Label(
                lato,
                text=testo,
                bg=BG2,
                fg=FG2,
                font=("Segoe UI Semibold", 8),
                anchor="w",
            ).pack(fill="x", padx=14, pady=(16, 0))
            tk.Label(
                lato,
                text=nota,
                bg=BG2,
                fg=FG2,
                font=("Segoe UI", 8),
                anchor="w",
                justify="left",
                wraplength=180,
            ).pack(fill="x", padx=14, pady=(0, 4))

        gruppo("CONFIGURAZIONE", "si salva con Salva configurazione")
        for chiave, nome in self.CONFIGURAZIONE:
            self._voce(lato, chiave, nome)
        gruppo("AZIONI", "valgono subito")
        for chiave, nome in self.AZIONI:
            self._voce(lato, chiave, nome)

        self._avviso = tk.Label(
            lato,
            text="",
            bg=BG2,
            fg=ACCENT,
            font=("Segoe UI", 9),
            justify="left",
            anchor="w",
            wraplength=180,
        )
        self._avviso.pack(side="bottom", fill="x", padx=14, pady=14)

        # Area a destra, scorrevole solo se una sezione non ci sta
        destra = tk.Frame(self, bg=BG)
        destra.pack(side="left", fill="both", expand=True)
        canvas = tk.Canvas(destra, bg=BG, highlightthickness=0, borderwidth=0)
        sb = ttk.Scrollbar(destra, orient="vertical", command=canvas.yview)
        self._contenuto = tk.Frame(canvas, bg=BG)
        finestra = canvas.create_window((0, 0), window=self._contenuto, anchor="nw")
        canvas.configure(yscrollcommand=sb.set)
        canvas.pack(side="left", fill="both", expand=True)

        def adatta(_=None):
            # La barra solo quando la sezione non ci sta
            canvas.configure(scrollregion=canvas.bbox("all"))
            serve = self._contenuto.winfo_reqheight() > canvas.winfo_height() > 1
            if serve and not sb.winfo_ismapped():
                sb.pack(side="right", fill="y", before=canvas)
            elif not serve and sb.winfo_ismapped():
                sb.pack_forget()
                canvas.yview_moveto(0)

        def ridimensiona(e):
            canvas.itemconfigure(finestra, width=e.width)
            adatta()

        self._contenuto.bind("<Configure>", adatta)
        canvas.bind("<Configure>", ridimensiona)
        self._canvas = canvas

        def rotella(event):
            if canvas.bbox("all")[3] > canvas.winfo_height():
                canvas.yview_scroll(int(-event.delta / 120), "units")

        # bind_all solo col mouse sopra l'area, come nelle altre tab
        def esci(event):
            w = canvas.winfo_containing(*canvas.winfo_pointerxy())
            dentro = str(canvas)
            if w is None or not (str(w) == dentro or str(w).startswith(dentro + ".")):
                canvas.unbind_all("<MouseWheel>")

        canvas.bind("<Enter>", lambda e: canvas.bind_all("<MouseWheel>", rotella))
        canvas.bind("<Leave>", esci)

        for chiave, _ in self.CONFIGURAZIONE + self.AZIONI:
            pagina = tk.Frame(self._contenuto, bg=BG)
            getattr(self, f"_pagina_{chiave}")(pagina)
            self._pagine[chiave] = pagina

        # Le fotografie "salvate" stanno nella finestra principale, cosi'
        # sopravvivono al cambio di tema, che ricrea la tab
        salvate = self.app._impostazioni_salvate
        for chiave, (stato, _) in self._sezioni.items():
            salvate.setdefault(chiave, stato())
        self._segna()

        self.mostra(getattr(self.app, "_sezione_impostazioni", None) or "generale")

    def _voce(self, lato, chiave, nome):
        voce = tk.Label(
            lato,
            text=nome,
            bg=BG2,
            fg=FG,
            font=("Segoe UI", 10),
            anchor="w",
            padx=14,
            pady=6,
            cursor="hand2",
        )
        voce.pack(fill="x")
        voce.bind("<Button-1>", lambda e: self.mostra(chiave))
        voce.bind("<Enter>", lambda e: chiave != self._attuale and voce.config(bg=BG3))
        voce.bind("<Leave>", lambda e: chiave != self._attuale and voce.config(bg=BG2))
        voce.nome = nome
        self._voci[chiave] = voce

    def mostra(self, chiave: str):
        if chiave not in self._pagine:
            chiave = "generale"
        if self._attuale in self._pagine:
            self._pagine[self._attuale].pack_forget()
        self._attuale = chiave
        self.app._sezione_impostazioni = chiave
        self._pagine[chiave].pack(fill="both", expand=True, padx=24, pady=20)
        self._canvas.yview_moveto(0)
        for k, voce in self._voci.items():
            scelta = k == chiave
            voce.config(
                bg=BG if scelta else BG2,
                fg=ACCENT if scelta else FG,
                font=("Segoe UI Semibold", 10) if scelta else ("Segoe UI", 10),
            )
        if chiave == "sfondo":
            self._aggiorna_info_sfondo()
        elif chiave == "tray":
            self._aggiorna_stato_tray()
        elif chiave == "meteo":
            self._stato_meteo()

    # ── Mattoni delle pagine ─────────────────────────────────────────────────
    def _titolo(self, pagina, testo, sotto=""):
        tk.Label(
            pagina, text=testo, bg=BG, fg=ACCENT, font=("Segoe UI Semibold", 14)
        ).pack(anchor="w")
        if sotto:
            self._nota(pagina).config(text=sotto)

    def _riquadro(self, pagina, testo) -> tk.Frame:
        tk.Label(pagina, text=testo, bg=BG, fg=FG, font=("Segoe UI Semibold", 11)).pack(
            anchor="w", pady=(18, 4)
        )
        f = tk.Frame(pagina, bg=BG)
        f.pack(anchor="w", fill="x", padx=(10, 0))
        return f

    def _nota(self, parent, testo="", **pack) -> tk.Label:
        lbl = tk.Label(
            parent,
            text=testo,
            bg=BG,
            fg=FG2,
            font=("Segoe UI", 9),
            justify="left",
            anchor="w",
            wraplength=self.LARGHEZZA_TESTO,
        )
        pack.setdefault("anchor", "w")
        pack.setdefault("pady", (2, 0))
        lbl.pack(**pack)
        return lbl

    def _campo(self, parent, var, width, **kw) -> tk.Entry:
        return tk.Entry(
            parent,
            textvariable=var,
            bg=ENTRY_BG,
            fg=FG,
            insertbackground=FG,
            relief="flat",
            width=width,
            font=("Segoe UI", 10),
            **kw,
        )

    def _etichetta(self, parent, testo) -> tk.Label:
        return tk.Label(parent, text=testo, bg=BG, fg=FG, font=("Segoe UI", 10))

    def _sezione(self, chiave, stato, scrivi, variabili):
        """Registra una sezione della configurazione e ne segue le modifiche."""
        self._sezioni[chiave] = (stato, scrivi)
        for v in variabili:
            v.trace_add("write", lambda *_: self.after_idle(self._segna))

    # ── Salvataggio ──────────────────────────────────────────────────────────
    def applica(self, silenzioso: bool = False) -> bool:
        """
        Porta nel config i campi di tutte le sezioni. Con un campo non valido
        mostra la sezione e l'errore e ritorna False; silenzioso=True (al
        cambio di tab) salta quella sezione senza dire niente.

        Ogni scrivi() tocca il config solo se il valore e' davvero diverso,
        cosi' un salvataggio non riscrive chiavi che nessuno ha cambiato.
        """
        prima = json.dumps(
            {k: self.config_data.get(k) for k in CHIAVI_IMPOSTAZIONI}, sort_keys=True
        )
        for chiave, (_, scrivi) in self._sezioni.items():
            errore = scrivi()
            if errore and not silenzioso:
                self.app._nb.select(self.master)
                self.mostra(chiave)
                messagebox.showerror("Impostazioni", errore)
                return False
        dopo = json.dumps(
            {k: self.config_data.get(k) for k in CHIAVI_IMPOSTAZIONI}, sort_keys=True
        )
        if dopo != prima:
            self._stato_calendario()
            if hasattr(self.app, "_preview_tab"):
                self.app._preview_tab._calcola()
        return True

    def salvato(self):
        """Dopo il salvataggio su file: niente piu' pallini."""
        for chiave, (stato, _) in self._sezioni.items():
            self.app._impostazioni_salvate[chiave] = stato()
        self._segna()

    def _segna(self):
        """Il pallino accanto alle sezioni con modifiche non salvate."""
        try:
            salvate = self.app._impostazioni_salvate
            sporche = [
                k
                for k, (stato, _) in self._sezioni.items()
                if stato() != salvate.get(k)
            ]
            for k, voce in self._voci.items():
                voce.config(text=voce.nome + ("  ●" if k in sporche else ""))
            self._avviso.config(
                text=(
                    "● Modifiche non salvate: premi Salva configurazione, in basso a destra."
                    if sporche
                    else ""
                )
            )
        except tk.TclError:
            pass  # tab gia' distrutta (cambio di tema)

    # ── Generale ─────────────────────────────────────────────────────────────
    def _pagina_generale(self, p):
        self._titolo(p, "Generale")

        griglia = tk.Frame(p, bg=BG)
        griglia.pack(anchor="w", pady=(14, 0))

        self._etichetta(griglia, "Tema dell'editor:").grid(
            row=0, column=0, sticky="w", pady=6
        )
        self._tema_var = tk.StringVar(
            value=TEMI.get(self.config_data.get("theme"), TEMI["dark"])
        )
        cb = ttk.Combobox(
            griglia,
            textvariable=self._tema_var,
            values=list(TEMI.values()),
            width=22,
            state="readonly",
        )
        cb.grid(row=0, column=1, sticky="w", padx=12)
        cb.bind("<<ComboboxSelected>>", self._cambia_tema)

        self._etichetta(griglia, "Ricontrolla comunque ogni (minuti):").grid(
            row=1, column=0, sticky="w", pady=6
        )
        self._intervallo_var = tk.StringVar(
            value=str(self.config_data.get("check_interval_minutes", 5))
        )
        tk.Spinbox(
            griglia,
            from_=1,
            to=60,
            textvariable=self._intervallo_var,
            width=6,
            bg=ENTRY_BG,
            fg=FG,
            insertbackground=FG,
            buttonbackground=BG3,
            relief="flat",
            font=("Segoe UI", 10),
        ).grid(row=1, column=1, sticky="w", padx=12)

        self._nota(
            p,
            "Il tema cambia subito, per provarlo; resta ai prossimi avvii dopo "
            "Salva configurazione. Lo sfondo cambia all'inizio esatto di ogni "
            "finestra; l'intervallo dice ogni quanto il tray ricontrolla comunque, "
            "per accorgersi di un config cambiato su Drive o del PC uscito dalla "
            "sospensione.",
        )

        festivi0 = self.config_data.get("festivi")
        festivi0 = festivi0 if isinstance(festivi0, dict) else {}
        paese = str(festivi0.get("paese") or "IT").upper()
        if paese not in date_mobili.PAESI_FESTIVI:
            paese = "IT"
        self._festivi_var = tk.BooleanVar(value=bool(festivi0.get("attivo")))

        f = self._riquadro(p, "Festivi")
        ttk.Checkbutton(
            f,
            text=f"Feste nazionali come festivi ({date_mobili.PAESI_FESTIVI[paese]})",
            variable=self._festivi_var,
        ).pack(anchor="w")
        self._nota(
            f,
            'Nelle feste "rosse" (8 dicembre, 25 aprile, Pasquetta...) valgono le '
            "fasce Festivi e gli override della domenica, come di domenica. Se un evento "
            "copre il giorno (es. Natale) vince l'evento, come sempre. Accendile solo "
            "quando tutti i PC e il telefono sono aggiornati.",
        )

        # Voci {"data", "nota"}: la finestra lavora su una copia, e passano nel
        # config con le altre impostazioni (scrivi)
        personali0 = festivi0.get("personali")
        self._personali = [
            dict(v)
            for v in (personali0 if isinstance(personali0, list) else [])
            if isinstance(v, dict)
        ]
        ttk.Button(
            f, text="Giorni festivi personali...", command=self._apri_personali
        ).pack(anchor="w", pady=(14, 0))
        self._personali_lbl = self._nota(f)
        self._descrivi_personali()

        def stato():
            return (
                self._intervallo_var.get().strip(),
                self._festivi_var.get(),
                self._tema_var.get(),
                json.dumps(self._personali, sort_keys=True),
            )

        def scrivi():
            try:
                minuti = int(self._intervallo_var.get().strip())
            except ValueError:
                return "Generale: l'intervallo di controllo deve essere un numero di minuti."
            if not 1 <= minuti <= 60:
                return "Generale: l'intervallo di controllo va da 1 a 60 minuti."
            if self.config_data.get("check_interval_minutes", 5) != minuti:
                self.config_data["check_interval_minutes"] = minuti

            attivo = bool(self._festivi_var.get())
            vecchio = self.config_data.get("festivi")
            vecchio = vecchio if isinstance(vecchio, dict) else None
            if vecchio is None and not attivo and not self._personali:
                return None  # spente e mai accese: niente chiave nel config
            if (
                vecchio is None
                or bool(vecchio.get("attivo")) != attivo
                or vecchio.get("paese") != paese
                or (vecchio.get("personali") or []) != self._personali
            ):
                nuovo = dict(vecchio or {})
                nuovo.update(attivo=attivo, paese=paese)
                nuovo.pop("personali", None)
                if self._personali:
                    nuovo["personali"] = [dict(v) for v in self._personali]
                self.config_data["festivi"] = nuovo
            return None

        self._sezione(
            "generale",
            stato,
            scrivi,
            (self._intervallo_var, self._festivi_var, self._tema_var),
        )

    def _apri_personali(self):
        dlg = FestiviPersonaliDialog(self, self._personali)
        if dlg.result is not None:
            self._personali = dlg.result
            self._descrivi_personali()
            self._segna()

    def _descrivi_personali(self):
        """Sotto il pulsante, i giorni gia' impostati."""
        giorni = [
            gm_leggibile(v.get("data")) + (f" ({v['nota']})" if v.get("nota") else "")
            for v in self._personali
        ]
        self._personali_lbl.config(
            text=(
                "Contano come festivi ogni anno: " + ", ".join(giorni) + "."
                if giorni
                else "Nessun giorno impostato. Qui puoi segnare ferie, compleanni e altri "
                "giorni da trattare come festivi, anche durante un evento."
            )
        )

    def _cambia_tema(self, _=None):
        chiave = next(k for k, v in TEMI.items() if v == self._tema_var.get())
        if self.config_data.get("theme", "dark") == chiave:
            return
        # Il tema ricrea tutta la GUI: prima i campi delle altre sezioni nel
        # config, altrimenti le modifiche non salvate andrebbero perse
        self.applica(silenzioso=True)
        self.config_data["theme"] = chiave
        # after_idle: non distruggere la combobox mentre gestisce l'evento
        self.app.after_idle(self.app._rebuild_ui)

    # ── Cartella immagini ────────────────────────────────────────────────────
    def _pagina_cartella(self, p):
        self._titolo(
            p,
            "Cartella immagini",
            "La cartella dove stanno le immagini su questo PC: la copia sincronizzata da "
            "Google Drive. I nomi nella libreria sono relativi a questa cartella.",
        )
        f = self._riquadro(p, "Percorso")
        riga = tk.Frame(f, bg=BG)
        riga.pack(anchor="w", fill="x")
        self._base_var = tk.StringVar(value=current_base_path(self.config_data))
        self._campo(riga, self._base_var, 60).pack(side="left")

        def sfoglia():
            path = filedialog.askdirectory(
                title="Scegli la cartella base delle immagini",
                initialdir=self._base_var.get() or None,
            )
            if path:
                self._base_var.set(path)

        ttk.Button(riga, text="Sfoglia...", command=sfoglia).pack(side="left", padx=8)

        self._base_qui = tk.BooleanVar(
            value=self.hostname in (self.config_data.get("path_map") or {})
        )
        ttk.Checkbutton(
            f,
            text=f"Vale solo per questo PC ({self.hostname})",
            variable=self._base_qui,
        ).pack(anchor="w", pady=(8, 0))
        stato_cartella = self._nota(f, pady=(6, 0))
        self._nota(
            f,
            "Senza la casella si cambia la cartella comune (base_path), che vale per "
            "tutti i PC che non ne hanno una propria.",
            pady=(6, 0),
        )

        def normalizza(testo):
            return testo.strip().replace("\\", "/").rstrip("/")

        def controlla(*_):
            path = normalizza(self._base_var.get())
            if not path:
                stato_cartella.config(text="Percorso vuoto.", fg=DANGER)
            elif Path(path).is_dir():
                stato_cartella.config(
                    text="La cartella esiste su questo PC.", fg=SUCCESS
                )
            else:
                stato_cartella.config(
                    text="La cartella non esiste su questo PC.", fg=DANGER
                )

        self._base_var.trace_add("write", controlla)
        controlla()

        def stato():
            return (normalizza(self._base_var.get()), self._base_qui.get())

        def scrivi():
            path, qui = stato()
            if not path:
                return "Cartella immagini: il percorso e' vuoto."
            path_map = self.config_data.get("path_map") or {}
            attuale = (
                normalizza(current_base_path(self.config_data)),
                self.hostname in path_map,
            )
            if (path, qui) == attuale:
                return None
            path_map = self.config_data.setdefault("path_map", {})
            if qui:
                path_map[self.hostname] = path
            else:
                self.config_data["base_path"] = path
                path_map.pop(self.hostname, None)
            return None

        self._sezione("cartella", stato, scrivi, (self._base_var, self._base_qui))

    # ── Posizione ────────────────────────────────────────────────────────────
    def _pagina_posizione(self, p):
        self._titolo(
            p,
            "Posizione",
            "Per alba, tramonto e crepuscolo, e per il meteo. Servono alle fasce ancorate al "
            "sole (sunset-40m, dawn-20m): con le coordinate sbagliate le fasce serali cadono "
            "nell'ora sbagliata. In posti diversi le immagini restano le stesse e cambiano "
            "solo gli orari.",
        )
        f = self._riquadro(p, "Coordinate")
        riga = tk.Frame(f, bg=BG)
        riga.pack(anchor="w")

        # I campi mostrano le coordinate di QUESTO PC, comprese quelle proprie,
        # ma non quelle del calendario: scrivi() le salverebbe come fisse
        lat_pc, lon_pc = sun.coords(self.config_data, calendario=False)
        self._lat_var = tk.StringVar(value=str(lat_pc))
        self._lon_var = tk.StringVar(value=str(lon_pc))
        self._etichetta(riga, "Latitudine").pack(side="left")
        self._campo(riga, self._lat_var, 11).pack(side="left", padx=(6, 16))
        self._etichetta(riga, "Longitudine").pack(side="left")
        self._campo(riga, self._lon_var, 11).pack(side="left", padx=6)

        tk.Label(riga, text="oppure", bg=BG, fg=FG2, font=("Segoe UI", 9)).pack(
            side="left", padx=(16, 6)
        )
        citta_var = tk.StringVar()
        cb = ttk.Combobox(
            riga,
            textvariable=citta_var,
            values=sorted(CITTA),
            width=12,
            state="readonly",
        )
        cb.pack(side="left")

        def scegli_citta(_=None):
            if citta_var.get() in CITTA:
                lat, lon = CITTA[citta_var.get()]
                self._lat_var.set(str(lat))
                self._lon_var.set(str(lon))

        cb.bind("<<ComboboxSelected>>", scegli_citta)

        self._coord_qui = tk.BooleanVar(
            value=self.hostname in (self.config_data.get("position_map") or {})
        )
        ttk.Checkbutton(
            f,
            text=f"Vale solo per questo PC ({self.hostname})",
            variable=self._coord_qui,
        ).pack(anchor="w", pady=(8, 0))
        orari = self._nota(f, pady=(8, 0))
        self._nota(
            f,
            "Senza la casella si cambiano le coordinate comuni, che sono anche il "
            "riferimento del conteggio: i mazzi di tutti i dispositivi si spostano, una volta.",
            pady=(6, 0),
        )

        def leggi():
            lat = float(self._lat_var.get().strip().replace(",", "."))
            lon = float(self._lon_var.get().strip().replace(",", "."))
            return lat, lon

        def mostra_orari(*_):
            try:
                lat, lon = leggi()
            except ValueError:
                orari.config(text="Coordinate non numeriche.", fg=DANGER)
                return
            if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                orari.config(
                    text="Latitudine fra -90 e 90, longitudine fra -180 e 180.",
                    fg=DANGER,
                )
                return
            t = sun.sun_times(date.today(), lat, lon)

            def hm(k):
                v = t.get(k)
                return v.strftime("%H:%M") if v else "n.d."

            orari.config(
                text=f"Oggi qui: crepuscolo {hm('dawn')}, alba {hm('sunrise')}, mezzogiorno "
                f"solare {hm('noon')}, tramonto {hm('sunset')}, crepuscolo serale {hm('dusk')}. "
                "L'ora legale e' gia' compresa: la applica il sistema operativo.",
                fg=SUCCESS,
            )

        self._lat_var.trace_add("write", mostra_orari)
        self._lon_var.trace_add("write", mostra_orari)
        mostra_orari()

        def stato():
            return (
                self._lat_var.get().strip(),
                self._lon_var.get().strip(),
                self._coord_qui.get(),
            )

        def scrivi():
            try:
                lat, lon = leggi()
            except ValueError:
                return "Posizione: le coordinate devono essere numeri."
            if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                return "Posizione: latitudine fra -90 e 90, longitudine fra -180 e 180."
            qui = self._coord_qui.get()
            lat0, lon0 = sun.coords(self.config_data, calendario=False)
            gia_qui = self.hostname in (self.config_data.get("position_map") or {})
            if abs(lat - lat0) < 1e-9 and abs(lon - lon0) < 1e-9 and qui == gia_qui:
                return None
            posizioni = self.config_data.setdefault("position_map", {})
            if qui:
                posizioni[self.hostname] = {"latitude": lat, "longitude": lon}
            else:
                self.config_data["latitude"] = lat
                self.config_data["longitude"] = lon
                posizioni.pop(self.hostname, None)
            if not posizioni:
                self.config_data.pop("position_map")  # niente chiave vuota nel config
            return None

        self._sezione(
            "posizione", stato, scrivi, (self._lat_var, self._lon_var, self._coord_qui)
        )

    # ── Calendario delle posizioni ───────────────────────────────────────────
    def _pagina_calendario(self, p):
        self._titolo(
            p,
            "Calendario delle posizioni",
            "Una posizione per giorno della settimana, solo per questo PC: il telefono usa "
            "sempre la sua. Per i giorni scelti vale la posizione del calendario, per gli "
            "altri quella normale. Si passa alla posizione del giorno dopo a mezzanotte.",
        )
        cal = (self.config_data.get("position_schedule") or {}).get(self.hostname) or {}
        salvati = cal.get("days") or {}

        f = self._riquadro(p, "Giorni")
        self._cal_attivo = tk.BooleanVar(value=bool(cal.get("enabled")))
        ttk.Checkbutton(
            f,
            text=f"Usa il calendario su questo PC ({self.hostname})",
            variable=self._cal_attivo,
        ).pack(anchor="w")

        griglia = tk.Frame(f, bg=BG)
        griglia.pack(anchor="w", pady=(8, 0))

        NORMALE = "(posizione normale)"
        ALTRA = "Altra (coordinate)"
        scelte = [NORMALE] + sorted(CITTA) + [ALTRA]

        def nome_di(lat, lon):
            for nome, (la, lo) in CITTA.items():
                if abs(la - lat) < 1e-4 and abs(lo - lon) < 1e-4:
                    return nome
            return ALTRA

        for col, testo in ((1, "Posizione"), (2, "Latitudine"), (3, "Longitudine")):
            tk.Label(griglia, text=testo, bg=BG, fg=FG2, font=("Segoe UI", 9)).grid(
                row=0, column=col, sticky="w", padx=(8, 0)
            )

        righe = {}
        variabili = [self._cal_attivo]
        for i, chiave in enumerate(sun.GIORNI, start=1):
            voce = salvati.get(chiave) or {}
            try:
                lat0, lon0 = float(voce["latitude"]), float(voce["longitude"])
                scelta0, t_lat, t_lon = nome_di(lat0, lon0), str(lat0), str(lon0)
            except (KeyError, TypeError, ValueError):
                scelta0, t_lat, t_lon = NORMALE, "", ""

            self._etichetta(griglia, WEEKDAYS_IT[chiave]).grid(
                row=i, column=0, sticky="w", pady=2
            )
            v_scelta, v_lat, v_lon = (
                tk.StringVar(value=scelta0),
                tk.StringVar(value=t_lat),
                tk.StringVar(value=t_lon),
            )
            cb = ttk.Combobox(
                griglia,
                textvariable=v_scelta,
                values=scelte,
                width=18,
                state="readonly",
            )
            cb.grid(row=i, column=1, sticky="w", padx=(8, 0), pady=2)
            for col, var in ((2, v_lat), (3, v_lon)):
                self._campo(griglia, var, 11).grid(
                    row=i, column=col, sticky="w", padx=(8, 0), pady=2
                )

            def scelta_cambiata(_=None, v_scelta=v_scelta, v_lat=v_lat, v_lon=v_lon):
                nome = v_scelta.get()
                if nome in CITTA:
                    v_lat.set(str(CITTA[nome][0]))
                    v_lon.set(str(CITTA[nome][1]))
                elif nome == NORMALE:
                    v_lat.set("")
                    v_lon.set("")

            cb.bind("<<ComboboxSelected>>", scelta_cambiata)
            righe[chiave] = (v_scelta, v_lat, v_lon)
            variabili += [v_scelta, v_lat, v_lon]

        self._cal_stato = self._nota(f, pady=(8, 0))
        self._nota(
            f,
            "La posizione cambia gli orari delle fasce solari e il meteo, non le "
            "immagini: quelle sono le stesse in ogni posto.",
            pady=(6, 0),
        )

        def stato():
            return (self._cal_attivo.get(),) + tuple(
                (s.get(), la.get().strip(), lo.get().strip())
                for s, la, lo in righe.values()
            )

        def scrivi():
            giorni = {}
            for chiave, (v_scelta, v_lat, v_lon) in righe.items():
                t_lat = v_lat.get().strip().replace(",", ".")
                t_lon = v_lon.get().strip().replace(",", ".")
                if v_scelta.get() == NORMALE or (not t_lat and not t_lon):
                    continue
                try:
                    lat, lon = float(t_lat), float(t_lon)
                except ValueError:
                    return (
                        f"Calendario, {WEEKDAYS_IT[chiave]}: coordinate non numeriche."
                    )
                if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                    return (
                        f"Calendario, {WEEKDAYS_IT[chiave]}: latitudine fra -90 e 90, "
                        "longitudine fra -180 e 180."
                    )
                voce = {"latitude": lat, "longitude": lon}
                # Il nome solo se le coordinate sono ancora quelle della citta'
                if nome_di(lat, lon) != ALTRA:
                    voce["name"] = nome_di(lat, lon)
                giorni[chiave] = voce

            attivo = self._cal_attivo.get()
            nuovo = {"enabled": attivo, "days": giorni} if giorni or attivo else None
            calendari = self.config_data.get("position_schedule") or {}
            if calendari.get(self.hostname) == nuovo:
                return None
            calendari = self.config_data.setdefault("position_schedule", {})
            if nuovo:
                calendari[self.hostname] = nuovo
            else:
                calendari.pop(self.hostname, None)
            if not calendari:
                self.config_data.pop(
                    "position_schedule"
                )  # niente chiave vuota nel config
            return None

        self._sezione("calendario", stato, scrivi, variabili)
        self._stato_calendario()

    def _stato_calendario(self):
        lat, lon = sun.coords(self.config_data)
        voce = sun.posizione_del_calendario(self.config_data)
        oggi = WEEKDAYS_IT[sun.GIORNI[date.today().weekday()]].lower()
        if voce is not None:
            nome = str(voce.get("name") or "").strip()
            da_dove = f"dal calendario ({oggi}{' ' + nome if nome else ''})"
        else:
            da_dove = "posizione normale"
        self._cal_stato.config(
            text=f"Oggi questo PC usa {lat:.4f}, {lon:.4f}: {da_dove}."
        )

    # ── Meteo ────────────────────────────────────────────────────────────────
    def _pagina_meteo(self, p):
        self._titolo(
            p,
            "Meteo",
            "Le previsioni ora per ora scelgono le immagini di pioggia, nuvole e temporale. Valgono "
            "anche per il telefono, che legge lo stesso config.",
        )
        griglia = tk.Frame(p, bg=BG)
        griglia.pack(anchor="w", pady=(14, 0))

        _, ore = meteo.impostazioni(self.config_data)
        self._meteo_ore_var = tk.StringVar(value=str(int(ore)))
        self._etichetta(griglia, "Scarica le previsioni ogni (ore):").grid(
            row=0, column=0, sticky="w", pady=6
        )
        tk.Spinbox(
            griglia,
            from_=meteo.ORE_MIN,
            to=meteo.ORE_MAX,
            textvariable=self._meteo_ore_var,
            width=6,
            state="readonly",  # solo le frecce: niente valori fuori dai limiti
            readonlybackground=ENTRY_BG,
            fg=FG,
            buttonbackground=BG3,
            relief="flat",
            font=("Segoe UI", 10),
        ).grid(row=0, column=1, sticky="w", padx=12)

        self._etichetta(griglia, "Fonte delle previsioni:").grid(
            row=1, column=0, sticky="w", pady=6
        )
        self._meteo_fonte_var = tk.StringVar(
            value=meteo.FONTI[meteo.fonte(self.config_data)]
        )
        ttk.Combobox(
            griglia,
            textvariable=self._meteo_fonte_var,
            values=list(meteo.FONTI.values()),
            width=22,
            state="readonly",
        ).grid(row=1, column=1, sticky="w", padx=12)

        f = self._riquadro(p, f"Previsioni scaricate (prossime {meteo.ORE_PREVISTE} ore)")
        self._meteo_info = self._nota(f, pady=(0, 6))
        self._meteo_ore = tk.Frame(f, bg=BG)
        self._meteo_ore.pack(anchor="w")
        self._meteo_problema = self._nota(f, pady=(6, 0))
        self._nota(
            f,
            "Sono quelle che il tray ha scaricato e usa per scegliere le immagini. Si "
            "aggiornano da sole mentre questa pagina e' aperta.",
            pady=(6, 0),
        )

        f = self._riquadro(p, "Scarica adesso")
        ttk.Button(
            f,
            text="Carica meteo",
            command=lambda: self._azione_tray(
                "carica_meteo", "Carica meteo", self._stato_meteo
            ),
        ).pack(anchor="w")
        self._meteo_stato = self._nota(f, pady=(6, 0))
        self._nota(
            f,
            "Scarica subito le previsioni senza aspettare l'orario fisso, e adegua lo "
            "sfondo al tempo. Fino all'orario dopo questo PC avra' una previsione diversa "
            "dagli altri dispositivi.",
            pady=(6, 0),
        )
        self._stato_meteo()

        def stato():
            return (self._meteo_ore_var.get(), self._meteo_fonte_var.get())

        def scrivi():
            ore = int(self._meteo_ore_var.get())
            fonte = next(
                k for k, v in meteo.FONTI.items() if v == self._meteo_fonte_var.get()
            )
            if ore == meteo.impostazioni(self.config_data)[1] and fonte == meteo.fonte(
                self.config_data
            ):
                return None
            self.config_data.setdefault("meteo", {}).update(
                aggiorna_ore=ore, fonte=fonte
            )
            return None

        self._sezione(
            "meteo", stato, scrivi, (self._meteo_ore_var, self._meteo_fonte_var)
        )

    def _stato_meteo(self):
        # Un solo giro di aggiornamento alla volta, anche se lo chiamano in tanti
        if getattr(self, "_meteo_giro", None):
            self.after_cancel(self._meteo_giro)
            self._meteo_giro = None
        try:
            ultimo = meteo.ultimo_download()
            quando = ultimo.strftime("%d/%m alle %H:%M") if ultimo else "mai"
            self._meteo_stato.config(text=f"Ultimo download su questo PC: {quando}.")
            self._mostra_previsioni(ultimo)
        except tk.TclError:
            return  # pagina distrutta (cambio di tema): la nuova riparte da sola
        # Il tray riscarica a orari fissi e l'ora attuale avanza
        self._meteo_giro = self.after(AGGIORNA_METEO_MS, self._stato_meteo)

    def _mostra_previsioni(self, ultimo):
        ore, problema = meteo.previste(self.config_data)
        nome = meteo.nome_fonte_scaricata()
        if ultimo and nome:
            self._meteo_info.config(
                text=f"{nome}, scaricate il {ultimo.strftime('%d/%m alle %H:%M')}."
            )
        else:
            self._meteo_info.config(text="")
        self._meteo_problema.config(
            text=(
                f"Il tray non le usa: {problema}. Sceglie come col sereno fino al "
                "prossimo download."
                if problema and ore
                else (f"Niente da mostrare: {problema}." if problema else "")
            ),
            fg=DANGER if problema else FG2,
        )
        # Senza problemi la riga sparisce, cosi' non lascia un buco
        if problema:
            self._meteo_problema.pack(anchor="w", pady=(6, 0), after=self._meteo_ore)
        else:
            self._meteo_problema.pack_forget()
        for w in self._meteo_ore.winfo_children():
            w.destroy()
        if not ore and not problema:
            self._nota(
                self._meteo_ore, "Le ore scaricate sono gia' passate: aspetta il prossimo download."
            )
            return
        # Qui e non fra le costanti: i colori cambiano col tema
        colori = {
            meteo.ASCIUTTO: FG2,
            meteo.NUVOLOSO: FG,
            meteo.PIOGGIA: ACCENT,
            meteo.TEMPORALE: ACCENT2,
        }
        oggi = date.today()
        for riga, (inizio, stato) in enumerate(ore):
            giorno = inizio.date()
            if giorno == oggi:
                quando = "oggi"
            elif giorno == oggi + timedelta(days=1):
                quando = "domani"
            else:
                quando = giorno.strftime("%d/%m")
            tk.Label(
                self._meteo_ore,
                text=f"{quando} {inizio:%H}-{(inizio + timedelta(hours=1)):%H}",
                bg=BG,
                fg=FG2,
                font=("Segoe UI", 10),
            ).grid(row=riga, column=0, sticky="w", padx=(0, 16))
            tk.Label(
                self._meteo_ore,
                text=stato,
                bg=BG,
                fg=colori.get(stato, FG),
                font=(
                    "Segoe UI Semibold" if stato != meteo.ASCIUTTO else "Segoe UI",
                    10,
                ),
            ).grid(row=riga, column=1, sticky="w")

    # ── Comandi al tray ──────────────────────────────────────────────────────
    def _azione_tray(self, comando: str, nome: str, dopo=None) -> bool:
        """Manda una voce del menu al tray. Il risultato arriva nel log."""
        risposta = chiedi_al_tray(comando)
        if risposta is None:
            messagebox.showerror(
                nome,
                "Chametiger non e' in esecuzione nel tray.\n"
                "Avvialo da Impostazioni > Tray e avvio.",
            )
            return False
        if risposta != "OK":
            if risposta == NON_RICONOSCIUTO:
                risposta = (
                    "Il tray in esecuzione e' di una versione precedente.\n"
                    "Riavvialo da Impostazioni > Tray e avvio."
                )
            messagebox.showerror(nome, risposta)
            return False
        if dopo:
            # Il tray lavora in un suo thread: il risultato si vede fra poco
            self.after(3000, dopo)
        return True

    def _in_background(self, lavoro, fatto):
        """lavoro() in un thread, fatto(risultato, errore) di nuovo nel thread di Tk."""
        esito = {}

        def corri():
            try:
                esito["ok"] = lavoro()
            except Exception as e:
                esito["errore"] = e

        t = threading.Thread(target=corri, daemon=True)
        t.start()

        def attendi():
            if t.is_alive():
                self.after(100, attendi)
                return
            try:
                fatto(esito.get("ok"), esito.get("errore"))
            except tk.TclError:
                pass  # tab ricreata nel frattempo (cambio di tema)

        self.after(100, attendi)

    # ── Sfondo attuale ───────────────────────────────────────────────────────
    def _pagina_sfondo(self, p):
        self._titolo(
            p,
            "Sfondo attuale",
            "Le voci del menu del tray. Valgono subito e non "
            "toccano il config.json.",
        )

        f = self._riquadro(p, "Sullo schermo adesso")
        self._sfondo_info = self._nota(f)
        self._sfondo_info.config(fg=FG)
        riga = tk.Frame(f, bg=BG)
        riga.pack(anchor="w", pady=(10, 0))
        ttk.Button(
            riga,
            text="Applica adesso",
            command=lambda: self._azione_tray(
                "applica", "Applica adesso", self._aggiorna_info_sfondo
            ),
        ).pack(side="left")
        ttk.Button(
            riga,
            text="Cambia immagine adesso",
            command=lambda: self._azione_tray(
                "cambia", "Cambia immagine adesso", self._aggiorna_info_sfondo
            ),
        ).pack(side="left", padx=8)
        self._nota(
            f,
            "Applica adesso ricalcola la fascia attiva e reimposta lo sfondo, anche se "
            "nel frattempo Windows l'ha cambiato. Cambia immagine adesso fa una nuova "
            "estrazione dalla fascia attiva, senza aspettare la rotazione.",
            pady=(6, 0),
        )

        f = self._riquadro(p, "Versione su Drive")
        self._nota(
            f,
            "Se su Drive carichi una versione nuova di un'immagine con lo stesso nome "
            "(una risoluzione piu' alta, un ritocco), Windows continua a mostrare quella "
            "vecchia. Il controllo confronta byte per byte (md5) il file nella cartella "
            "di Drive con quello applicato come sfondo.",
        )
        riga = tk.Frame(f, bg=BG)
        riga.pack(anchor="w", pady=(10, 0))
        self._btn_controlla = ttk.Button(
            riga,
            text="Controlla se e' cambiata su Drive",
            style="Accent.TButton",
            command=self._controlla_drive,
        )
        self._btn_controlla.pack(side="left")
        self._btn_riapplica = ttk.Button(
            riga,
            text="Riapplica la versione di Drive",
            command=self._riapplica,
            state="disabled",
        )
        self._btn_riapplica.pack(side="left", padx=8)
        self._esito_drive = self._nota(f, pady=(8, 0))
        self._nota(
            f,
            "Conta la copia che Google Drive per desktop ha gia' sincronizzato su "
            "questo PC: se hai appena caricato il file, aspetta che finisca la "
            "sincronizzazione e ricontrolla.",
            pady=(6, 0),
        )

    def _aggiorna_info_sfondo(self):
        try:
            windows = sfondo_attuale.sfondo_di_windows()
            registrata = sfondo_attuale.leggi()
            percorso = windows or (registrata or {}).get("percorso")
            if not percorso:
                self._sfondo_info.config(
                    text="Non so quale sia: Windows non lo dice e Chametiger non ne ha "
                    "ancora registrato uno."
                )
                return
            righe = [Path(percorso).name, str(Path(percorso).parent)]
            if registrata and sfondo_attuale.stesso_percorso(
                registrata["percorso"], percorso
            ):
                try:
                    quando = datetime.fromisoformat(registrata["applicato"])
                    righe.append(
                        f"Applicato da Chametiger il {quando:%d/%m alle %H:%M} "
                        f"({descrivi_impronta(registrata)})."
                    )
                except (KeyError, ValueError):
                    pass
            self._sfondo_info.config(text="\n".join(righe))
        except tk.TclError:
            pass

    def _controlla_drive(self):
        self._btn_controlla.config(state="disabled")
        self._btn_riapplica.config(state="disabled")
        self._esito_drive.config(text="Controllo in corso...", fg=FG2)
        self._in_background(sfondo_attuale.controlla, self._mostra_controllo)

    def _mostra_controllo(self, esito, errore):
        self._btn_controlla.config(state="normal")
        self._ultimo_controllo = esito
        if errore is not None:
            self._esito_drive.config(
                text=f"Controllo non riuscito: {errore}", fg=DANGER
            )
            return
        prima, adesso = esito["prima"], esito["adesso"]
        nome = Path(esito["percorso"]).name if esito["percorso"] else ""
        nota = f"\n{esito['nota']}" if esito["nota"] else ""
        tipo = esito["esito"]
        if tipo == sfondo_attuale.UGUALE:
            testo, colore = (
                f"Uguale: {nome} su Drive e' identica a quella sullo schermo "
                f"({descrivi_impronta(adesso)})."
            ), SUCCESS
        elif tipo == sfondo_attuale.DIVERSO:
            testo, colore = (
                f"Diversa: su Drive c'e' una versione nuova di {nome}.\n"
                f"Sullo schermo: {descrivi_impronta(prima)}.\n"
                f"Su Drive: {descrivi_impronta(adesso)}."
            ), DANGER
        elif tipo == sfondo_attuale.FORSE_DIVERSO:
            testo, colore = (
                f"Probabilmente diversa: {nome} su Drive e' piu' recente dello "
                f"sfondo applicato ({descrivi_impronta(adesso)}).{nota}"
            ), DANGER
        elif tipo == sfondo_attuale.FORSE_UGUALE:
            testo, colore = (
                f"Probabilmente uguale: {nome} su Drive non e' cambiata dopo "
                f"l'applicazione ({descrivi_impronta(adesso)}).{nota}\n"
                "Riapplicandola il prossimo controllo sara' esatto."
            ), SUCCESS
        elif tipo == sfondo_attuale.MANCANTE:
            testo, colore = (
                f"Il file dello sfondo non c'e' piu' nella cartella:\n"
                f"{esito['percorso']}"
            ), DANGER
        else:
            testo, colore = (
                "Non so quale sia lo sfondo attuale: Windows non lo dice e "
                "Chametiger non ne ha ancora registrato uno."
            ), FG2
        self._esito_drive.config(text=testo, fg=colore)
        if adesso is not None and tipo != sfondo_attuale.UGUALE:
            self._btn_riapplica.config(state="normal")

    def _riapplica(self):
        esito = self._ultimo_controllo or {}
        percorso = esito.get("percorso")
        if not percorso:
            return
        self._btn_riapplica.config(state="disabled")
        risposta = chiedi_al_tray("riapplica")
        if risposta != "OK":
            # Tray spento o di una versione precedente: lo imposta l'editor.
            # Il tray, se c'e', lo lascia stare finche' non cambia fascia.
            if not sfondo_attuale.imposta(percorso):
                messagebox.showerror(
                    "Riapplica", f"Impossibile impostare lo sfondo:\n{percorso}"
                )
                return

        def dopo():
            self._aggiorna_info_sfondo()
            self._controlla_drive()

        self.after(2000 if risposta == "OK" else 200, dopo)

    # ── Tray e avvio ─────────────────────────────────────────────────────────
    def _pagina_tray(self, p):
        self._titolo(
            p,
            "Tray e avvio",
            "Chametiger nel tray e' il programma che cambia lo "
            "sfondo; questo editor ne modifica la configurazione.",
        )
        f = self._riquadro(p, "Stato")
        self._tray_stato = self._nota(f)
        riga = tk.Frame(f, bg=BG)
        riga.pack(anchor="w", pady=(10, 0))
        self._btn_avvia = ttk.Button(riga, text="Avvia", command=self._avvia_tray)
        self._btn_avvia.pack(side="left")
        self._btn_riavvia = ttk.Button(riga, text="Riavvia", command=self._riavvia_tray)
        self._btn_riavvia.pack(side="left", padx=8)
        self._btn_chiudi = ttk.Button(
            riga,
            text="Chiudi",
            command=lambda: messagebox.askyesno(
                "Chiudi Chametiger",
                "Chiudere Chametiger nel tray?\nLo sfondo smette di cambiare finche' non lo riavvii.",
            )
            and self._chiudi_tray(),
        )
        self._btn_chiudi.pack(side="left")
        ttk.Button(riga, text="Aggiorna stato", command=self._aggiorna_stato_tray).pack(
            side="left", padx=8
        )
        self._nota(
            f,
            "Dopo un aggiornamento del codice il tray va riavviato: fino ad allora "
            "lavora con la versione vecchia.",
            pady=(6, 0),
        )

        f = self._riquadro(p, "Avvio con Windows")
        self._avvio_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            f,
            text="Avvia Chametiger all'accensione del PC",
            variable=self._avvio_var,
            command=self._cambia_avvio,
        ).pack(anchor="w")
        self._nota(
            f,
            "Vale solo per questo PC e si applica subito. Se la spegni, Chametiger la "
            "riaccende la prossima volta che lo avvii.",
            pady=(6, 0),
        )

    def _aggiorna_stato_tray(self):
        risposta = chiedi_al_tray("ping", timeout=1)
        attivo = risposta is not None
        if not attivo:
            testo, colore = "Non in esecuzione: lo sfondo non cambia.", DANGER
        elif risposta.startswith("OK"):
            versione = risposta[2:].strip()
            if versione == VERSIONE:
                testo, colore = f"In esecuzione, versione {versione}.", SUCCESS
            else:
                testo, colore = (
                    f"In esecuzione con la versione {versione}, l'editor e' la "
                    f"{VERSIONE}: riavvialo."
                ), ACCENT
        else:
            testo, colore = (
                f"In esecuzione con una versione precedente alla 4.12.0: chiudilo "
                "dal menu del tray (Esci) e premi Avvia."
            ), ACCENT
        self._tray_stato.config(text=testo, fg=colore)
        self._btn_avvia.config(state="disabled" if attivo else "normal")
        self._btn_riavvia.config(state="normal" if attivo else "disabled")
        self._btn_chiudi.config(state="normal" if attivo else "disabled")

        motore = carica_motore()
        if motore is not None:
            try:
                self._avvio_var.set(motore.is_autostart_enabled())
            except Exception:
                pass

    def _avvia_tray(self):
        pythonw = Path(sys.executable).with_name("pythonw.exe")
        interprete = pythonw if pythonw.exists() else Path(sys.executable)
        try:
            subprocess.Popen(
                [str(interprete), str(BASE_DIR / "app.py")], cwd=str(BASE_DIR)
            )
        except OSError as e:
            messagebox.showerror("Avvia", f"Impossibile avviare Chametiger:\n{e}")
            return
        self._tray_stato.config(text="Avvio in corso...", fg=FG2)
        self.after(2500, self._aggiorna_stato_tray)

    def _chiudi_tray(self, poi=None) -> bool:
        risposta = chiedi_al_tray("esci")
        if risposta == NON_RICONOSCIUTO:
            messagebox.showinfo(
                "Chametiger",
                "Il tray in esecuzione e' di una versione precedente e non si "
                "chiude da qui: chiudilo dal menu del tray (Esci), poi premi Avvia.",
            )
            return False
        self._tray_stato.config(text="Chiusura in corso...", fg=FG2)
        inizio = datetime.now()

        def attendi():
            # Chiuso quando non risponde piu'; poi un attimo perche' il
            # processo finisca e liberi il blocco dell'istanza unica
            ancora = chiedi_al_tray("ping", timeout=1) is not None
            if ancora and (datetime.now() - inizio).total_seconds() < 8:
                self.after(300, attendi)
            elif poi and not ancora:
                self.after(1500, poi)
            else:
                self._aggiorna_stato_tray()

        self.after(300, attendi)
        return True

    def _riavvia_tray(self):
        self._chiudi_tray(poi=self._avvia_tray)

    def _cambia_avvio(self):
        motore = carica_motore()
        if motore is None:
            return
        try:
            if self._avvio_var.get():
                motore.enable_autostart()
            else:
                motore.disable_autostart()
        except Exception as e:
            messagebox.showerror("Avvio con Windows", str(e))
        self._avvio_var.set(motore.is_autostart_enabled())


class FestiviPersonaliDialog(tk.Toplevel):
    """
    I giorni da trattare come festivi scelti a mano: giorno, mese e un commento
    facoltativo. Lavora su una copia: `result` e' la lista nuova dopo OK, None
    con Annulla. In elenco e nei campi le date sono GG/MM, nel config MM-GG
    come quelle di stagioni ed eventi.
    """

    def __init__(self, parent, voci: list[dict]):
        super().__init__(parent)
        self.title("Chametiger - Giorni festivi personali")
        self.configure(bg=BG)
        self.resizable(False, False)
        self.transient(parent.winfo_toplevel())
        self.result: list[dict] | None = None
        self._voci = [dict(v) for v in voci]
        self._in_modifica: int | None = None

        tk.Label(
            self,
            text="In questi giorni valgono le fasce Festivi e gli override della domenica, "
            "ogni anno, anche durante un evento: a Natale si usano le fasce Festivi di Natale.",
            bg=BG,
            fg=FG2,
            font=("Segoe UI", 9),
            justify="left",
            wraplength=600,
        ).pack(anchor="w", padx=16, pady=(14, 10))

        campi = tk.Frame(self, bg=BG)
        campi.pack(fill="x", padx=16)
        self._giorno = tk.StringVar()
        self._nota = tk.StringVar()
        for testo, var, larghezza in (
            ("Giorno (GG/MM)", self._giorno, 7),
            ("Commento", self._nota, 24),
        ):
            tk.Label(campi, text=testo, bg=BG, fg=FG, font=("Segoe UI", 9)).pack(
                side="left"
            )
            campo = tk.Entry(
                campi,
                textvariable=var,
                bg=ENTRY_BG,
                fg=FG,
                insertbackground=FG,
                relief="flat",
                width=larghezza,
                font=("Segoe UI", 10),
            )
            campo.pack(side="left", padx=(6, 12))
            campo.bind("<Return>", lambda e: self._aggiungi())
            if var is self._giorno:
                self._campo_giorno = campo
        self._btn_aggiungi = ttk.Button(campi, text="Aggiungi", command=self._aggiungi)
        self._btn_aggiungi.pack(side="left")

        self._errore = tk.Label(
            self, bg=BG, fg=DANGER, font=("Segoe UI", 9), anchor="w"
        )
        self._errore.pack(fill="x", padx=16, pady=(4, 4))

        tabella = tk.Frame(self, bg=BG)
        tabella.pack(fill="both", expand=True, padx=16)
        self._tree = ttk.Treeview(
            tabella, columns=("giorno", "nota"), show="headings", height=8
        )
        for c, t, w in (("giorno", "Giorno", 90), ("nota", "Commento", 340)):
            self._tree.heading(c, text=t, anchor="w")
            self._tree.column(c, width=w, anchor="w")
        sb = ttk.Scrollbar(tabella, orient="vertical", command=self._tree.yview)
        self._tree.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self._tree.pack(side="left", fill="both", expand=True)
        self._tree.bind("<Double-1>", lambda e: self._modifica())
        self._tree.bind("<Delete>", lambda e: self._elimina())

        bar = tk.Frame(self, bg=BG)
        bar.pack(fill="x", padx=16, pady=12)
        ttk.Button(bar, text="Modifica", command=self._modifica).pack(side="left")
        ttk.Button(bar, text="Elimina", command=self._elimina).pack(side="left", padx=6)
        ttk.Button(bar, text="Annulla", command=self.destroy).pack(side="right")
        ttk.Button(bar, text="OK", style="Accent.TButton", command=self._ok).pack(
            side="right", padx=8
        )

        self._riempi()
        self._campo_giorno.focus_set()
        self.bind("<Escape>", lambda e: self.destroy())
        self.grab_set()
        self.wait_window()

    def _riempi(self):
        # In ordine di calendario; una data scritta male nel config va in fondo
        self._voci.sort(key=lambda v: md_ordinale(v.get("data")) or 9999)
        self._tree.delete(*self._tree.get_children())
        for i, v in enumerate(self._voci):
            self._tree.insert(
                "",
                "end",
                iid=str(i),
                values=(gm_leggibile(v.get("data")), v.get("nota") or ""),
            )

    def _fine_modifica(self):
        self._in_modifica = None
        self._giorno.set("")
        self._nota.set("")
        self._errore.config(text="")
        self._btn_aggiungi.config(text="Aggiungi")

    def _aggiungi(self) -> bool:
        """I campi nell'elenco, come voce nuova o al posto di quella in modifica."""
        data = gm_in_md(self._giorno.get())
        if data is None:
            self._errore.config(
                text="Scrivi il giorno come GG/MM, senza anno: per esempio 24/12."
            )
            return False
        for i, v in enumerate(self._voci):
            if i != self._in_modifica and md_ordinale(v.get("data")) == md_ordinale(data):
                self._errore.config(text=f"Il {gm_leggibile(data)} e' gia' in elenco.")
                return False
        voce = {"data": data}
        nota = self._nota.get().strip()
        if nota:
            voce["nota"] = nota
        if self._in_modifica is None:
            self._voci.append(voce)
        else:
            self._voci[self._in_modifica] = voce
        self._fine_modifica()
        self._riempi()
        self._campo_giorno.focus_set()
        return True

    def _scelta(self) -> int | None:
        sel = self._tree.selection()
        return int(sel[0]) if sel else None

    def _modifica(self):
        i = self._scelta()
        if i is None:
            return
        self._fine_modifica()
        self._in_modifica = i
        self._giorno.set(gm_leggibile(self._voci[i].get("data")))
        self._nota.set(self._voci[i].get("nota") or "")
        self._btn_aggiungi.config(text="Aggiorna")
        self._campo_giorno.focus_set()

    def _elimina(self):
        i = self._scelta()
        if i is None:
            return
        del self._voci[i]
        # Gli indici sono cambiati: una modifica a meta' non ha piu' la sua voce
        if self._in_modifica is not None:
            self._fine_modifica()
        self._riempi()

    def _ok(self):
        # Un giorno scritto senza premere Aggiungi conta lo stesso
        if self._giorno.get().strip() or self._nota.get().strip():
            if not self._aggiungi():
                return
        self.result = self._voci
        self.destroy()


# ═══════════════════════════════════════════════════════════════════════════════
#  Tab: gestione vocabolario tag
# ═══════════════════════════════════════════════════════════════════════════════


class TagsTab(tk.Frame):
    def __init__(self, parent, config_data: dict, app):
        super().__init__(parent, bg=BG)
        self.config_data = config_data
        self.app = app
        self._build()

    def _build(self):
        left = tk.Frame(self, bg=BG)
        left.pack(side="left", fill="y", padx=(0, 16))

        tk.Label(
            left,
            text="Tag disponibili",
            bg=BG,
            fg=ACCENT,
            font=("Segoe UI Semibold", 10),
        ).pack(anchor="w", pady=(0, 6))

        self._listbox = tk.Listbox(
            left,
            bg=BG2,
            fg=FG,
            selectbackground=ACCENT,
            selectforeground=BG,
            width=26,
            height=18,
            relief="flat",
            borderwidth=0,
            font=("Segoe UI", 10),
        )
        self._listbox.pack(fill="y", expand=True)

        btns = tk.Frame(left, bg=BG)
        btns.pack(fill="x", pady=6)
        ttk.Button(btns, text="Aggiungi", command=self._add).pack(side="left")
        ttk.Button(btns, text="Rinomina", command=self._rename).pack(
            side="left", padx=4
        )
        ttk.Button(
            btns, text="Elimina", style="Danger.TButton", command=self._delete
        ).pack(side="left")

        right = tk.Frame(self, bg=BG)
        right.pack(side="left", fill="both", expand=True)

        tk.Label(
            right,
            text="Come funzionano i tag",
            bg=BG,
            fg=ACCENT,
            font=("Segoe UI Semibold", 10),
        ).pack(anchor="w", pady=(0, 6))

        tk.Label(
            right,
            text=(
                "Un tag è un'etichetta libera: mattino, lavoro, smart, pranzo,\n"
                "tramonto, notte, pioggia, natale... decidi tu il vocabolario.\n\n"
                "Ogni immagine della Libreria può averne quanti ne vuoi.\n\n"
                "Nelle Regole casuali scegli quali tag devono esserci e quali\n"
                "no: da lì nasce l'estrazione.\n\n"
                "Rinominare un tag aggiorna anche tutte le immagini e le regole\n"
                "che lo usano. Eliminarlo lo toglie da tutto."
            ),
            bg=BG,
            fg=FG2,
            font=("Segoe UI", 9),
            justify="left",
        ).pack(anchor="w")

        self._usage_lbl = tk.Label(
            right, bg=BG, fg=SUCCESS, font=("Segoe UI", 9), justify="left"
        )
        self._usage_lbl.pack(anchor="w", pady=12)

        self._listbox.bind("<<ListboxSelect>>", lambda e: self._refresh_usage())
        self._refresh()

    def _tags(self) -> list:
        return self.config_data.setdefault("tags", [])

    def _refresh(self):
        self._listbox.delete(0, "end")
        for t in self._tags():
            self._listbox.insert("end", t)
        self._refresh_usage()

    def _refresh_usage(self):
        sel = self._listbox.curselection()
        if not sel:
            self._usage_lbl.config(text="")
            return
        tag = self._listbox.get(sel[0])
        library = self.config_data.get("image_library", {})
        count = sum(1 for tags in library.values() if tag in (tags or []))
        self._usage_lbl.config(text=f"Il tag '{tag}' è assegnato a {count} immagini.")

    def _selected_tag(self) -> str | None:
        sel = self._listbox.curselection()
        return self._listbox.get(sel[0]) if sel else None

    def _add(self):
        name = simpledialog.askstring("Nuovo tag", "Nome del tag:", parent=self)
        if not name:
            return
        name = name.strip()
        if not name:
            return
        if name in self._tags():
            messagebox.showinfo("Già presente", f"Il tag '{name}' esiste già.")
            return
        self._tags().append(name)
        self._refresh()
        self.app.notify_tags_changed()

    def _rename(self):
        old = self._selected_tag()
        if not old:
            return
        new = simpledialog.askstring(
            "Rinomina tag", "Nuovo nome:", initialvalue=old, parent=self
        )
        if not new:
            return
        new = new.strip()
        if not new or new == old:
            return
        if new in self._tags():
            messagebox.showinfo("Già presente", f"Il tag '{new}' esiste già.")
            return

        tags = self._tags()
        tags[tags.index(old)] = new

        for image, img_tags in self.config_data.get("image_library", {}).items():
            if img_tags and old in img_tags:
                img_tags[img_tags.index(old)] = new

        for rule in self._all_rules():
            for field in ("include", "exclude", "prefer"):
                lst = rule.get(field, [])
                if old in lst:
                    lst[lst.index(old)] = new

        self._refresh()
        self.app.notify_tags_changed()

    def _delete(self):
        tag = self._selected_tag()
        if not tag:
            return
        if not messagebox.askyesno(
            "Conferma", f"Eliminare il tag '{tag}' da tutte le immagini e regole?"
        ):
            return

        self._tags().remove(tag)

        for img_tags in self.config_data.get("image_library", {}).values():
            if img_tags and tag in img_tags:
                img_tags.remove(tag)

        for rule in self._all_rules():
            for field in ("include", "exclude", "prefer"):
                if tag in rule.get(field, []):
                    rule[field].remove(tag)

        self._refresh()
        self.app.notify_tags_changed()

    def _all_rules(self):
        """
        Tutte le regole che usano i tag, STAGIONI ED EVENTI COMPRESI: senza,
        rinominare o cancellare un tag lascerebbe i periodi che lo citano
        puntati su un tag che non esiste piu', in silenzio.
        """

        def raccogli(rules):
            out = list(rules.get("weekday", []) or []) + list(
                rules.get("weekend", []) or []
            )
            for day_rules in (rules.get("overrides", {}) or {}).values():
                out += list(day_rules or [])
            return out

        out = raccogli(self.config_data.get("random_rules", {}))
        periodi = list(self.config_data.get("seasons", []) or []) + list(
            self.config_data.get("events", []) or []
        )
        for period in periodi:
            # Il periodo stesso conta come utilizzo dei suoi tag. Le liste
            # vanno passate per RIFERIMENTO, non copiate: _rename e _delete le
            # modificano in place, e su una copia il rinomino non arriverebbe
            # mai al config.
            for chiave_periodo in ("require", "tags", "prefer", "veto"):
                lst = period.get(chiave_periodo)
                if isinstance(lst, list):
                    out.append({"include": lst})
            out += raccogli(period.get("random_rules", {}) or {})
        return out


# ═══════════════════════════════════════════════════════════════════════════════
#  Tab: libreria immagini e assegnazione tag
# ═══════════════════════════════════════════════════════════════════════════════


class TagPicker(ttk.Button):
    """Bottone a tendina che apre un pannello di spunte per scegliere più tag."""

    COLUMNS = 3
    MAX_TEXT = 32

    def __init__(self, parent, label: str, on_change, overlay: tk.Widget):
        super().__init__(parent, command=self._toggle_popup, width=self.MAX_TEXT + 6)
        self._label = label
        self._on_change = on_change
        # widget sopra cui si apre la tendina (deve contenere il bottone):
        # stando dentro la finestra non può finirle dietro e sparisce col tab
        self._overlay = overlay
        self._all: list[str] = []
        self.selected: set[str] = set()
        self._popup = None
        self._update_text()

        # click fuori dalla tendina o Esc la chiudono
        top = self.winfo_toplevel()
        top.bind("<Button-1>", self._on_click, add="+")
        top.bind("<Escape>", lambda e: self._close(), add="+")

    def set_tags(self, tags: list[str]):
        self._all = list(tags)
        self.selected &= set(tags)
        self._close()
        self._update_text()

    def set_selected(self, selected: set[str]):
        self.selected = set(selected)
        self._close()
        self._update_text()

    def _update_text(self):
        if not self.selected:
            summary = "(nessuno)"
        else:
            summary = ", ".join(sorted(self.selected, key=str.lower))
            if len(summary) > self.MAX_TEXT:
                summary = summary[: self.MAX_TEXT - 1] + "…"
        self.configure(text=f"{self._label}: {summary}  ▾")

    # ── Pannello ─────────────────────────────────────────────────────────────
    def _toggle_popup(self):
        if self._popup is not None:
            self._close()
        else:
            self._open()

    def _open(self):
        pop = tk.Frame(self._overlay, bg=ACCENT)
        self._popup = pop

        inner = tk.Frame(pop, bg=BG, padx=10, pady=8)
        inner.pack(padx=1, pady=1)

        if not self._all:
            tk.Label(
                inner,
                text="Nessun tag definito.",
                bg=BG,
                fg=FG2,
                font=("Segoe UI Italic", 9),
            ).grid(row=0, column=0, sticky="w")

        for i, tag in enumerate(self._all):
            var = tk.BooleanVar(value=tag in self.selected)
            ttk.Checkbutton(
                inner,
                text=tag,
                variable=var,
                command=lambda t=tag, v=var: self._on_check(t, v.get()),
            ).grid(
                row=i // self.COLUMNS, column=i % self.COLUMNS, sticky="w", padx=(0, 12)
            )

        bottom = tk.Frame(inner, bg=BG)
        bottom.grid(
            row=len(self._all) // self.COLUMNS + 1,
            column=0,
            columnspan=self.COLUMNS,
            sticky="e",
            pady=(8, 0),
        )
        ttk.Button(bottom, text="Nessuno", command=self._clear).pack(side="left")
        ttk.Button(bottom, text="Chiudi", command=self._close).pack(
            side="left", padx=(6, 0)
        )

        pop.place(
            x=self.winfo_rootx() - self._overlay.winfo_rootx(),
            y=self.winfo_rooty() - self._overlay.winfo_rooty() + self.winfo_height(),
        )
        pop.lift()

    def _on_click(self, event):
        pop = self._popup
        if pop is None or not isinstance(event.widget, tk.Misc):
            return
        # il bottone stesso gestisce apertura/chiusura col suo command
        path = str(event.widget)
        if event.widget is self or path == str(pop) or path.startswith(str(pop) + "."):
            return
        self._close()

    def _close(self):
        if self._popup is not None:
            self._popup.destroy()
            self._popup = None

    def _on_check(self, tag: str, checked: bool):
        if checked:
            self.selected.add(tag)
        else:
            self.selected.discard(tag)
        self._update_text()
        self._on_change()

    def _clear(self):
        if not self.selected:
            return
        self.selected.clear()
        self._close()
        self._update_text()
        self._on_change()


class LibraryTab(tk.Frame):
    def __init__(self, parent, config_data: dict):
        super().__init__(parent, bg=BG)
        self.config_data = config_data
        self._preview_photo = None
        self._tag_vars: dict[str, tk.BooleanVar] = {}
        self._suspend_events = False
        # immagini appena taggate: restano visibili anche se non rispettano più
        # il filtro, finché non si cambia filtro o ricerca
        self._pinned: set[str] = set()
        self._build()

    # ── Layout ───────────────────────────────────────────────────────────────
    def _build(self):
        # Barra superiore
        top = tk.Frame(self, bg=BG)
        top.pack(fill="x", pady=(0, 8))

        ttk.Button(top, text="Scansiona cartella base", command=self._scan_folder).pack(
            side="left"
        )
        ttk.Button(top, text="Aggiungi immagini...", command=self._add_files).pack(
            side="left", padx=6
        )
        ttk.Button(top, text="Rimuovi mancanti", command=self._clean_missing).pack(
            side="left"
        )
        ttk.Button(
            top,
            text="Togli dalla libreria",
            style="Danger.TButton",
            command=self._remove_selected,
        ).pack(side="left", padx=6)

        self._count_lbl = tk.Label(top, bg=BG, fg=FG2, font=("Segoe UI", 9))
        self._count_lbl.pack(side="right")

        # Filtri
        filt = tk.Frame(self, bg=BG)
        filt.pack(fill="x", pady=(0, 8))

        tk.Label(filt, text="Cerca:", bg=BG, fg=FG, font=("Segoe UI", 9)).pack(
            side="left"
        )
        self._search_var = tk.StringVar()
        self._search_var.trace_add("write", lambda *_: self._on_filter_change())
        tk.Entry(
            filt,
            textvariable=self._search_var,
            bg=ENTRY_BG,
            fg=FG,
            insertbackground=FG,
            relief="flat",
            width=28,
            font=("Segoe UI", 9),
        ).pack(side="left", padx=6)

        self._untagged_var = tk.BooleanVar()
        ttk.Checkbutton(
            filt,
            text="Solo senza tag",
            variable=self._untagged_var,
            command=self._on_filter_change,
        ).pack(side="left", padx=(16, 0))

        ttk.Button(filt, text="Azzera filtri", command=self._reset_filters).pack(
            side="right"
        )

        # Filtri per tag: più tag richiesti e/o più tag vietati
        tfilt = tk.Frame(self, bg=BG)
        tfilt.pack(fill="x", pady=(0, 8))

        self._inc_picker = TagPicker(
            tfilt, "Con i tag", lambda: self._on_picker_change(self._inc_picker), self
        )
        self._inc_picker.pack(side="left")

        self._match_var = tk.StringVar(value="tutti questi")
        match_cb = ttk.Combobox(
            tfilt,
            textvariable=self._match_var,
            values=["tutti questi", "almeno uno"],
            width=12,
            state="readonly",
        )
        match_cb.pack(side="left", padx=6)
        match_cb.bind("<<ComboboxSelected>>", lambda e: self._on_filter_change())

        self._exc_picker = TagPicker(
            tfilt, "Senza i tag", lambda: self._on_picker_change(self._exc_picker), self
        )
        self._exc_picker.pack(side="left", padx=(16, 0))

        # Corpo
        body = tk.Frame(self, bg=BG)
        body.pack(fill="both", expand=True)

        left = tk.Frame(body, bg=BG)
        left.pack(side="left", fill="both", expand=True, padx=(0, 12))

        self._listbox = tk.Listbox(
            left,
            bg=BG2,
            fg=FG,
            selectbackground=ACCENT,
            selectforeground=BG,
            selectmode="extended",
            relief="flat",
            borderwidth=0,
            font=("Segoe UI", 9),
        )
        sb = ttk.Scrollbar(left, orient="vertical", command=self._listbox.yview)
        self._listbox.configure(yscrollcommand=sb.set)
        self._listbox.pack(side="left", fill="both", expand=True)
        sb.pack(side="left", fill="y")
        self._listbox.bind("<<ListboxSelect>>", lambda e: self._on_select())

        right = tk.Frame(body, bg=BG, width=300)
        right.pack(side="left", fill="y")
        right.pack_propagate(False)

        self._preview_lbl = tk.Label(right, bg=BG2, width=280, height=160)
        self._preview_lbl.pack(pady=(0, 8))

        self._name_lbl = tk.Label(
            right, bg=BG, fg=FG2, font=("Segoe UI", 8), wraplength=280, justify="left"
        )
        self._name_lbl.pack(anchor="w")

        tk.Label(
            right,
            text="Tag assegnati",
            bg=BG,
            fg=ACCENT,
            font=("Segoe UI Semibold", 10),
        ).pack(anchor="w", pady=(10, 2))

        self._hint_lbl = tk.Label(
            right,
            bg=BG,
            fg=FG2,
            font=("Segoe UI Italic", 8),
            wraplength=280,
            justify="left",
        )
        self._hint_lbl.pack(anchor="w", pady=(0, 6))

        # Area tag scrollabile
        tag_area = tk.Frame(right, bg=BG)
        tag_area.pack(fill="both", expand=True)

        self._tag_canvas = tk.Canvas(
            tag_area, bg=BG, highlightthickness=0, borderwidth=0
        )
        tag_sb = ttk.Scrollbar(
            tag_area, orient="vertical", command=self._tag_canvas.yview
        )
        self._tag_inner = tk.Frame(self._tag_canvas, bg=BG)

        self._tag_inner.bind(
            "<Configure>",
            lambda e: self._tag_canvas.configure(
                scrollregion=self._tag_canvas.bbox("all")
            ),
        )
        self._tag_window = self._tag_canvas.create_window(
            (0, 0), window=self._tag_inner, anchor="nw"
        )
        self._tag_canvas.configure(yscrollcommand=tag_sb.set)

        # la scrollbar va impacchettata per prima, altrimenti il canvas la spinge fuori
        tag_sb.pack(side="right", fill="y")
        self._tag_canvas.pack(side="left", fill="both", expand=True)

        # il frame interno si adatta alla larghezza del canvas
        self._tag_canvas.bind(
            "<Configure>",
            lambda e: self._tag_canvas.itemconfigure(self._tag_window, width=e.width),
        )

        # rotellina del mouse
        def _on_wheel(event):
            self._tag_canvas.yview_scroll(int(-event.delta / 120), "units")

        self._tag_canvas.bind(
            "<Enter>", lambda e: self._tag_canvas.bind_all("<MouseWheel>", _on_wheel)
        )
        self._tag_canvas.bind(
            "<Leave>", lambda e: self._tag_canvas.unbind_all("<MouseWheel>")
        )

        self.refresh_tag_widgets()
        self._refresh_list()

    # ── Dati ─────────────────────────────────────────────────────────────────
    def _library(self) -> dict:
        return self.config_data.setdefault("image_library", {})

    def _tags(self) -> list:
        # return sorted(self.config_data.get("tags", []), key=str.lower)
        return self.config_data.get("tags", [])

    def refresh_tag_widgets(self):
        """Ricostruisce le checkbox dei tag (dopo modifiche al vocabolario)."""
        for w in self._tag_inner.winfo_children():
            w.destroy()
        self._tag_vars = {}

        tags = self._tags()
        if not tags:
            tk.Label(
                self._tag_inner,
                text="Nessun tag definito.\nCreali nel tab 'Tag'.",
                bg=BG,
                fg=FG2,
                font=("Segoe UI Italic", 9),
                justify="left",
            ).pack(anchor="w", pady=8)
        else:
            for t in tags:
                var = tk.BooleanVar()
                self._tag_vars[t] = var
                ttk.Checkbutton(
                    self._tag_inner,
                    text=t,
                    variable=var,
                    command=lambda tag=t: self._on_tag_toggle(tag),
                ).pack(anchor="w")

        self._inc_picker.set_tags(tags)
        self._exc_picker.set_tags(tags)

        self._on_select()

    # ── Lista ────────────────────────────────────────────────────────────────
    def _on_filter_change(self):
        self._pinned.clear()
        self._refresh_list()

    def _on_picker_change(self, picker: "TagPicker"):
        # un tag non può essere insieme richiesto e vietato: vince l'ultima scelta
        other = self._exc_picker if picker is self._inc_picker else self._inc_picker
        if other.selected & picker.selected:
            other.set_selected(other.selected - picker.selected)
        self._on_filter_change()

    def _reset_filters(self):
        self._search_var.set("")
        self._untagged_var.set(False)
        self._match_var.set("tutti questi")
        self._inc_picker.set_selected(set())
        self._exc_picker.set_selected(set())
        self._on_filter_change()

    def _refresh_list(self):
        self._listbox.delete(0, "end")
        library = self._library()
        search = self._search_var.get().strip().lower()
        only_untagged = self._untagged_var.get()
        required = self._inc_picker.selected
        forbidden = self._exc_picker.selected
        match_all = self._match_var.get() == "tutti questi"

        for image in sorted(library.keys(), key=str.lower):
            tags = library.get(image) or []
            if image not in self._pinned:
                if search and search not in image.lower():
                    continue
                if only_untagged and tags:
                    continue
                tagset = set(tags)
                if required:
                    ok = required <= tagset if match_all else required & tagset
                    if not ok:
                        continue
                if forbidden & tagset:
                    continue
            marker = f"  [{', '.join(tags)}]" if tags else "  [-]"
            self._listbox.insert("end", image + marker)

        total = len(library)
        untagged = sum(1 for t in library.values() if not t)
        self._count_lbl.config(
            text=f"{self._listbox.size()} mostrate / {total} in libreria / {untagged} senza tag"
        )

    def _selected_images(self) -> list[str]:
        out = []
        for idx in self._listbox.curselection():
            raw = self._listbox.get(idx)
            out.append(raw.split("  [")[0])
        return out

    # ── Selezione ────────────────────────────────────────────────────────────
    def _on_select(self):
        images = self._selected_images()

        if not images:
            self._preview_lbl.config(image="", text="")
            self._preview_photo = None
            self._name_lbl.config(text="")
            self._hint_lbl.config(text="Seleziona una o più immagini.")
            self._suspend_events = True
            for var in self._tag_vars.values():
                var.set(False)
            self._suspend_events = False
            return

        if len(images) == 1:
            self._hint_lbl.config(text="")
            self._name_lbl.config(text=images[0])
            self._show_preview(images[0])
        else:
            self._preview_lbl.config(image="", text=f"{len(images)} immagini")
            self._preview_photo = None
            self._name_lbl.config(text="")
            self._hint_lbl.config(
                text="Selezione multipla: spuntare o togliere un tag lo applica a tutte."
            )

        # Le checkbox riflettono i tag comuni a tutte le selezionate
        library = self._library()
        common = None
        for img in images:
            tags = set(library.get(img) or [])
            common = tags if common is None else (common & tags)
        common = common or set()

        self._suspend_events = True
        for tag, var in self._tag_vars.items():
            var.set(tag in common)
        self._suspend_events = False

    def _show_preview(self, image_key: str):
        path = resolve_image_path(self.config_data, image_key)
        if not HAS_PIL:
            self._preview_lbl.config(image="", text="(Pillow non installato)")
            return
        if not Path(path).is_file():
            self._preview_lbl.config(image="", text="File non trovato")
            self._preview_photo = None
            return
        try:
            img = Image.open(path)
            img.thumbnail((270, 155), Image.Resampling.LANCZOS)
            self._preview_photo = ImageTk.PhotoImage(img)
            self._preview_lbl.config(image=self._preview_photo, text="")
        except Exception:
            self._preview_lbl.config(image="", text="Anteprima non disponibile")
            self._preview_photo = None

    # ── Toggle tag ───────────────────────────────────────────────────────────
    def _on_tag_toggle(self, tag: str):
        if self._suspend_events:
            return
        images = self._selected_images()
        if not images:
            return

        add = self._tag_vars[tag].get()
        library = self._library()

        for img in images:
            tags = library.setdefault(img, [])
            if add and not tags:
                segna_ingresso(self.config_data, img)
            if add and tag not in tags:
                tags.append(tag)
            elif not add and tag in tags:
                tags.remove(tag)

        # Le immagini toccate restano in elenco (e selezionate) anche se ora
        # escono dal filtro, così si possono aggiungere più tag di fila
        self._pinned.update(images)

        # Ricostruisce la lista mantenendo selezione e posizione di scorrimento
        selected = set(images)
        top = self._listbox.yview()[0]
        active = self._listbox.index("active")

        self._suspend_events = True
        self._refresh_list()

        first_visible = None
        for i in range(self._listbox.size()):
            if self._listbox.get(i).split("  [")[0] in selected:
                self._listbox.selection_set(i)
                if first_visible is None:
                    first_visible = i

        self._listbox.yview_moveto(top)
        if first_visible is not None:
            self._listbox.activate(first_visible)
            self._listbox.see(first_visible)
        elif active < self._listbox.size():
            self._listbox.activate(active)
            self._listbox.see(active)

        self._suspend_events = False

    # ── Azioni libreria ──────────────────────────────────────────────────────
    def _scan_folder(self):
        base = current_base_path(self.config_data)
        if not base or not Path(base).is_dir():
            messagebox.showerror(
                "Cartella non valida",
                f"La cartella base non esiste:\n{base or '(non impostata)'}",
            )
            return

        library = self._library()
        added = 0
        for path in sorted(Path(base).rglob("*")):
            if path.suffix.lower() not in IMAGE_EXTS or not path.is_file():
                continue
            key = to_library_key(self.config_data, path)
            if key not in library:
                library[key] = []
                added += 1

        self._refresh_list()
        messagebox.showinfo(
            "Scansione completata",
            f"{added} nuove immagini aggiunte.\nTotale in libreria: {len(library)}",
        )

    def _add_files(self):
        paths = filedialog.askopenfilenames(
            title="Aggiungi immagini alla libreria",
            initialdir=current_base_path(self.config_data) or None,
            filetypes=[("Immagini", "*.jpg *.jpeg *.png *.bmp *.webp *.gif")],
        )
        if not paths:
            return
        library = self._library()
        added = 0
        for p in paths:
            key = to_library_key(self.config_data, p)
            if key not in library:
                library[key] = []
                added += 1
        self._refresh_list()
        messagebox.showinfo("Fatto", f"{added} immagini aggiunte.")

    def _clean_missing(self):
        library = self._library()
        missing = [
            img
            for img in library
            if not Path(resolve_image_path(self.config_data, img)).is_file()
        ]
        if not missing:
            messagebox.showinfo("Tutto a posto", "Tutte le immagini esistono.")
            return
        if not messagebox.askyesno(
            "Conferma", f"Rimuovere {len(missing)} immagini non più presenti su disco?"
        ):
            return
        for img in missing:
            library.pop(img, None)
            togli_ingresso(self.config_data, img)
        self._refresh_list()

    def _remove_selected(self):
        images = self._selected_images()
        if not images:
            return
        if not messagebox.askyesno(
            "Conferma", f"Togliere {len(images)} immagini dalla libreria?"
        ):
            return
        library = self._library()
        for img in images:
            library.pop(img, None)
            togli_ingresso(self.config_data, img)
        self._refresh_list()
        self._on_select()


# ═══════════════════════════════════════════════════════════════════════════════
#  Tab: regole casuali
# ═══════════════════════════════════════════════════════════════════════════════


class RandomRulesTab(tk.Frame):
    def __init__(self, parent, config_data: dict):
        super().__init__(parent, bg=BG)
        self.config_data = config_data
        self._editors: list[RuleEditor] = []
        self._build()

    def _build(self):
        tk.Label(
            self,
            text="Le regole vengono lette in quest'ordine: override del giorno, poi "
            "feriali/festivi.\nLa prima che copre l'ora attuale vince.",
            bg=BG,
            fg=FG2,
            font=("Segoe UI", 9),
            justify="left",
        ).pack(anchor="w", pady=(0, 8))

        nb = ttk.Notebook(self)
        nb.pack(fill="both", expand=True)

        for key, label in (("weekday", "Feriali"), ("weekend", "Festivi")):
            frame = ttk.Frame(nb)
            nb.add(frame, text=label)
            ed = RuleEditor(frame, self.config_data, ["random_rules", key])
            ed.pack(fill="both", expand=True, padx=10, pady=10)
            self._editors.append(ed)

        # Override per giorno
        ov = ttk.Frame(nb)
        nb.add(ov, text="Override giorno")

        top = tk.Frame(ov, bg=BG, pady=8)
        top.pack(fill="x", padx=10)
        tk.Label(top, text="Giorno:", bg=BG, fg=FG, font=("Segoe UI", 9)).pack(
            side="left"
        )
        self._day_var = tk.StringVar(value="monday")
        cb = ttk.Combobox(
            top,
            textvariable=self._day_var,
            values=[f"{v} ({WEEKDAYS_IT[v]})" for v in WEEKDAYS_ORDER],
            width=24,
            state="readonly",
        )
        cb.pack(side="left", padx=8)
        cb.bind("<<ComboboxSelected>>", lambda e: self._refresh_day())

        self._day_frame = tk.Frame(ov, bg=BG)
        self._day_frame.pack(fill="both", expand=True, padx=10, pady=(0, 10))
        self._refresh_day()

    def _refresh_day(self):
        day = self._day_var.get().split(" ")[0]
        for w in self._day_frame.winfo_children():
            w.destroy()
        self._day_editor = RuleEditor(
            self._day_frame, self.config_data, ["random_rules", "overrides", day]
        )
        self._day_editor.pack(fill="both", expand=True)

    def refresh_filters(self):
        """Chiamato quando cambia il vocabolario dei tag."""
        for ed in self._editors:
            ed.refresh_tree()
        if hasattr(self, "_day_editor"):
            self._day_editor.refresh_tree()


class RuleEditor(tk.Frame):
    """Lista di regole [{from, to, include, exclude, match, rotate_minutes}]."""

    def __init__(self, parent, config_data: dict, path: list[str]):
        super().__init__(parent, bg=BG)
        self.config_data = config_data
        self.path = path
        self._build()

    def _rules(self) -> list:
        d = self.config_data
        for k in self.path:
            d = d[k]
        return d

    def _build(self):
        cols = ("from", "to", "include", "exclude", "rotate")
        self._tree = ttk.Treeview(self, columns=cols, show="headings", height=10)
        self._tree.heading("from", text="Dalle")
        self._tree.heading("to", text="Alle")
        self._tree.heading("include", text="Con i tag")
        self._tree.heading("exclude", text="Senza i tag")
        self._tree.heading("rotate", text="Cambia ogni")
        self._tree.column("from", width=60, anchor="center")
        self._tree.column("to", width=60, anchor="center")
        self._tree.column("include", width=230)
        self._tree.column("exclude", width=180)
        self._tree.column("rotate", width=100, anchor="center")

        sb = ttk.Scrollbar(self, orient="vertical", command=self._tree.yview)
        self._tree.configure(yscrollcommand=sb.set)
        self._tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="left", fill="y")

        btns = tk.Frame(self, bg=BG, padx=8)
        btns.pack(side="left", fill="y")
        ttk.Button(btns, text="Aggiungi", command=self._add).pack(fill="x", pady=3)
        ttk.Button(btns, text="Modifica", command=self._edit).pack(fill="x", pady=3)
        ttk.Button(
            btns, text="Elimina", style="Danger.TButton", command=self._delete
        ).pack(fill="x", pady=3)
        ttk.Button(btns, text="Su", command=self._move_up).pack(fill="x", pady=3)
        ttk.Button(btns, text="Giù", command=self._move_down).pack(fill="x", pady=3)
        ttk.Button(btns, text="Verifica", command=self._check).pack(fill="x", pady=12)

        self._tree.bind("<Double-1>", lambda e: self._edit())
        self.refresh_tree()

    def refresh_tree(self):
        self._tree.delete(*self._tree.get_children())
        oggi = date.today()
        for r in self._rules():
            match = r.get("match", "all")
            inc = ", ".join(r.get("include", [])) or "(qualsiasi)"
            if match == "any" and r.get("include"):
                inc += "  [almeno uno]"
            lat, lon = coords_of(self.config_data)
            self._tree.insert(
                "",
                "end",
                values=(
                    sun.describe(r.get("from", ""), oggi, lat, lon),
                    sun.describe(r.get("to", ""), oggi, lat, lon)
                    + (
                        "  (oggi non c'è)"
                        if fascia_assente_oggi(
                            r.get("from", ""), r.get("to", ""), self.config_data
                        )
                        else ""
                    ),
                    inc,
                    ", ".join(r.get("exclude", [])) or "-",
                    f"{r.get('rotate_minutes', 60)} min",
                ),
            )

    def _selected_index(self) -> int | None:
        sel = self._tree.selection()
        return self._tree.index(sel[0]) if sel else None

    def _add(self):
        dlg = RuleDialog(self, self.config_data, title="Nuova regola")
        if dlg.result:
            self._rules().append(dlg.result)
            self.refresh_tree()

    def _edit(self):
        idx = self._selected_index()
        if idx is None:
            return
        rules = self._rules()
        dlg = RuleDialog(
            self, self.config_data, title="Modifica regola", initial=rules[idx]
        )
        if dlg.result:
            rules[idx] = dlg.result
            self.refresh_tree()

    def _delete(self):
        idx = self._selected_index()
        if idx is None:
            return
        if messagebox.askyesno("Conferma", "Eliminare la regola selezionata?"):
            self._rules().pop(idx)
            self.refresh_tree()

    def _move_up(self):
        idx = self._selected_index()
        if idx is None or idx == 0:
            return
        rules = self._rules()
        rules[idx - 1], rules[idx] = rules[idx], rules[idx - 1]
        self.refresh_tree()
        self._tree.selection_set(self._tree.get_children()[idx - 1])

    def _move_down(self):
        idx = self._selected_index()
        rules = self._rules()
        if idx is None or idx >= len(rules) - 1:
            return
        rules[idx + 1], rules[idx] = rules[idx], rules[idx + 1]
        self.refresh_tree()
        self._tree.selection_set(self._tree.get_children()[idx + 1])

    def _check(self):
        """Quante immagini pesca ogni regola? Serve a scoprire le regole vuote."""
        rules = self._rules()
        if not rules:
            messagebox.showinfo("Verifica", "Nessuna regola in questo elenco.")
            return

        library = self.config_data.get("image_library", {})
        motore = carica_motore()
        oggi = date.today()
        lines = []

        def conta(regola):
            """Immagini che soddisfano la regola, e quante mancano dal disco."""
            trovate = mancanti = 0
            for image, tags in library.items():
                if not match_rule(tags, regola):
                    continue
                if Path(resolve_image_path(self.config_data, image)).is_file():
                    trovate += 1
                else:
                    mancanti += 1
            return trovate, mancanti

        strati = self._strati_pertinenti(motore) if motore else []
        for r in rules:
            etichetta = descrivi_fascia(r, oggi, self.config_data)
            trovate, mancanti = conta(r)
            extra = f"  ({mancanti} non trovate su disco)" if mancanti else ""
            lines.append(f"{etichetta}: {trovate} immagini{extra}")

            # Ogni strato ammette tag diversi, quindi la stessa regola pesca da
            # pool diversi secondo il giorno. Il conteggio senza strato e'
            # quello che non si verifica mai nella realta'.
            for etichetta_strato, strato in strati:
                # La patch la fa il motore: rifarla qui significherebbe avere due
                # idee diverse di cosa vieta uno strato, e il conteggio della GUI
                # mentirebbe proprio dove serve.
                n, _ = conta(motore.patch_rule(r, strato, self.config_data))
                segnale = "   <-- poche" if n < 5 else ""
                lines.append(f"      in {etichetta_strato}: {n}{segnale}")

        self._mostra_verifica(lines)

    def _strati_pertinenti(self, motore) -> list[tuple[str, dict]]:
        """
        Gli strati in cui queste regole vengono davvero lette: le regole di base
        sotto ogni stagione, le fasce di un periodo solo nel suo strato.
        """
        if self.path[0] in ("seasons", "events"):
            periodo = self.config_data[self.path[0]][self.path[1]]
            return [
                (etichetta, s)
                for etichetta, s in strati_dell_anno(motore, self.config_data)
                if any(p is periodo for p in s["periodi"])
            ]
        return [
            (etichetta, s)
            for etichetta, s in strati_dell_anno(motore, self.config_data)
            if s["tipo"] == "stagione"
        ]

    def _mostra_verifica(self, lines: list[str]):
        """Con tante regole e periodi un messagebox esce dallo schermo: serve lo scroll."""
        dlg = tk.Toplevel(self)
        dlg.title("Verifica regole")
        dlg.configure(bg=BG)
        dlg.transient(self.winfo_toplevel())

        ttk.Button(dlg, text="Chiudi", command=dlg.destroy).pack(
            side="bottom", anchor="e", padx=8, pady=(0, 8)
        )

        box = tk.Text(
            dlg,
            bg=ENTRY_BG,
            fg=FG,
            insertbackground=FG,
            font=("Consolas", 9),
            wrap="none",
            borderwidth=0,
            width=max(40, min(110, max(len(l) for l in lines) + 2)),
            height=min(30, len(lines) + 1),
        )
        scroll = ttk.Scrollbar(dlg, orient="vertical", command=box.yview)
        box.configure(yscrollcommand=scroll.set)
        box.insert("1.0", "\n".join(lines))
        box.configure(state="disabled")

        scroll.pack(side="right", fill="y", pady=8)
        box.pack(side="left", fill="both", expand=True, padx=(8, 0), pady=8)
        dlg.bind("<Escape>", lambda e: dlg.destroy())
        dlg.focus_set()


def match_rule(image_tags, rule: dict) -> bool:
    """
    Stessa logica di app.image_matches_rule, comprese le stagioni vietate dal
    periodo: quelle non sono un divieto per tag ma per insieme, e l'immagine
    cade solo se ogni stagione che dichiara e' vietata. Lo stesso per i momenti
    della giornata nell'exclude.

    Chiede al motore, come anteprima e verifica anno: i conteggi dell'editor
    devono coincidere con quello che lo scheduler pesca davvero. La copia qui
    sotto, senza i momenti per insieme, resta solo per quando app.py non si
    carica.
    """
    motore = carica_motore()
    if motore is not None:
        return motore.image_matches_rule(image_tags, rule)

    tags = set(image_tags or [])

    vietate = set(rule.get("season_exclude") or ())
    if vietate:
        stagioni = tags & set(rule.get("seasonal") or vietate)
        if stagioni and stagioni <= vietate:
            return False
    for t in rule.get("exclude", []):
        if t in tags:
            return False
    if tags & set(rule.get("veto") or ()):
        return False
    include = rule.get("include", [])
    if not include:
        return True
    if rule.get("match", "all") == "any":
        return any(t in tags for t in include)
    return all(t in tags for t in include)


def valid_time(t: str) -> bool:
    """
    Orario valido: 'HH:MM' oppure un'ancora solare ('sunset', 'dawn-20m').
    Le ancore seguono il sole giorno per giorno, quindi una fascia scritta cosi'
    resta corretta da giugno a dicembre senza essere spostata a mano.
    """
    t = str(t).strip()
    if sun.is_solar(t) or sun.is_minmax(t):
        return True
    try:
        h, m = t.split(":")
        return 0 <= int(h) <= 23 and 0 <= int(m) <= 59
    except Exception:
        return False


def coords_of(config_data: dict) -> tuple[float, float]:
    return sun.coords(config_data)


def fascia_assente_oggi(frm, to, config_data: dict, giorno: date | None = None) -> bool:
    """True se la fascia usa min/max e quel giorno (default oggi) non esiste."""
    lat, lon = coords_of(config_data)
    giorno = giorno or date.today()
    start, end = sun.minutes(frm, giorno, lat, lon), sun.minutes(to, giorno, lat, lon)
    if start is None or end is None:
        return False
    return sun.fascia_assente(frm, to, start, end)


def descrivi_fascia(rule: dict, giorno: date, config_data: dict) -> str:
    """'sunset-40m (19:18)-dusk+30m (20:58)' per la lista delle regole."""
    lat, lon = coords_of(config_data)
    frm, to = rule.get("from", "?"), rule.get("to", "?")
    assente = fascia_assente_oggi(frm, to, config_data, giorno)
    return (
        f"{sun.describe(frm, giorno, lat, lon)}"
        f"-{sun.describe(to, giorno, lat, lon)}"
        + (" (quel giorno non c'è)" if assente else "")
    )


def strati_dell_anno(motore, config_data: dict) -> list[tuple[str, dict]]:
    """
    Gli strati distinti dell'anno in ordine di calendario, ognuno col percorso
    dalla stagione ('Inverno > Natale'): lo stesso evento sopra due stagioni
    diverse ammette tag diversi, ed e' giusto che compaia due volte.
    """
    visti, out = set(), []
    for d in range(366):
        g = date(2024, 1, 1) + timedelta(days=d)  # bisestile: c'e' anche il 29/2
        strati = motore.strati_del_giorno(config_data, g)
        for i, s in enumerate(strati):
            etichetta = " > ".join(x["nome"] for x in reversed(strati[i:]))
            if etichetta not in visti:
                visti.add(etichetta)
                out.append((etichetta, s))
    return out


_MOTORE = None


def carica_motore():
    """
    Il motore di app.py, importato su richiesta e riusato.

    L'anteprima e la verifica anno chiamano le funzioni vere dello scheduler
    invece di riprodurne la logica: due implementazioni della stessa risoluzione
    divergerebbero, e un'anteprima che non coincide con la realta' e' peggio che
    non averla.
    """
    global _MOTORE
    if _MOTORE is None:
        try:
            import app

            _MOTORE = app
        except Exception as e:
            messagebox.showerror(
                "Motore non disponibile",
                f"Non riesco a caricare app.py:\n{e}\n\n"
                "Anteprima e verifica anno non sono disponibili.",
            )
            return None
    return _MOTORE


ANCORE_IT = [
    ("", "— orario fisso —"),
    ("dawn", "dawn — crepuscolo del mattino"),
    ("sunrise", "sunrise — alba"),
    ("noon", "noon — mezzogiorno solare"),
    ("sunset", "sunset — tramonto"),
    ("dusk", "dusk — crepuscolo della sera"),
]


class RuleDialog(tk.Toplevel):
    def __init__(self, parent, config_data: dict, title="Regola", initial=None):
        super().__init__(parent)
        self.title(title)
        self.resizable(False, False)
        self.configure(bg=BG)
        self.config_data = config_data
        self.result: dict | None = None

        initial = initial or {}
        all_tags = config_data.get("tags", [])

        # Orari
        times = tk.Frame(self, bg=BG)
        times.grid(row=0, column=0, columnspan=2, sticky="w", padx=16, pady=(14, 4))

        tk.Label(times, text="Dalle", bg=BG, fg=FG, font=("Segoe UI", 9)).pack(
            side="left"
        )
        self._from = tk.StringVar(value=initial.get("from", "09:00"))
        tk.Entry(
            times,
            textvariable=self._from,
            bg=ENTRY_BG,
            fg=FG,
            insertbackground=FG,
            relief="flat",
            width=8,
            font=("Segoe UI", 9),
        ).pack(side="left", padx=6)

        tk.Label(times, text="alle", bg=BG, fg=FG, font=("Segoe UI", 9)).pack(
            side="left"
        )
        self._to = tk.StringVar(value=initial.get("to", "12:00"))
        tk.Entry(
            times,
            textvariable=self._to,
            bg=ENTRY_BG,
            fg=FG,
            insertbackground=FG,
            relief="flat",
            width=8,
            font=("Segoe UI", 9),
        ).pack(side="left", padx=6)

        tk.Label(times, text="cambia ogni", bg=BG, fg=FG, font=("Segoe UI", 9)).pack(
            side="left", padx=(16, 4)
        )
        self._rotate = tk.IntVar(value=int(initial.get("rotate_minutes", 60)))
        tk.Spinbox(
            times,
            from_=1,
            to=1440,
            textvariable=self._rotate,
            width=6,
            bg=ENTRY_BG,
            fg=FG,
            insertbackground=FG,
            buttonbackground=BG3,
            relief="flat",
            font=("Segoe UI", 9),
        ).pack(side="left")
        tk.Label(times, text="minuti", bg=BG, fg=FG2, font=("Segoe UI", 9)).pack(
            side="left", padx=4
        )

        # Liste tag
        tk.Label(
            self,
            text="Deve avere questi tag",
            bg=BG,
            fg=ACCENT,
            font=("Segoe UI Semibold", 9),
        ).grid(row=1, column=0, sticky="w", padx=16, pady=(12, 2))
        tk.Label(
            self,
            text="Non deve avere questi tag",
            bg=BG,
            fg=DANGER,
            font=("Segoe UI Semibold", 9),
        ).grid(row=1, column=1, sticky="w", padx=16, pady=(12, 2))

        self._inc_list = self._make_tag_list(all_tags, initial.get("include", []))
        self._inc_list.grid(row=2, column=0, padx=16, sticky="n")

        self._exc_list = self._make_tag_list(all_tags, initial.get("exclude", []))
        self._exc_list.grid(row=2, column=1, padx=16, sticky="n")

        tk.Label(
            self,
            text="Ctrl+click per selezionarne più di uno. L'esclusione qui è secca:\n"
            "basta il tag e l'immagine è fuori. Le stagioni si gestiscono in "
            "Stagioni ed eventi.",
            bg=BG,
            fg=FG2,
            font=("Segoe UI Italic", 8),
        ).grid(row=3, column=0, columnspan=2, sticky="w", padx=16, pady=(4, 0))

        # Modalità match
        self._match = tk.StringVar(value=initial.get("match", "all"))
        mf = tk.Frame(self, bg=BG)
        mf.grid(row=4, column=0, columnspan=2, sticky="w", padx=16, pady=8)
        ttk.Radiobutton(
            mf, text="Deve avere tutti i tag scelti", variable=self._match, value="all"
        ).pack(anchor="w")
        ttk.Radiobutton(
            mf, text="Ne basta almeno uno", variable=self._match, value="any"
        ).pack(anchor="w")

        # Aiuto sulle ancore solari, con l'orario che avrebbero oggi. Una fascia
        # scritta 'sunset-40m' non si controlla a occhio senza vedere che ora fa.
        lat, lon = coords_of(config_data)
        orari = sun.sun_times(date.today(), lat, lon)
        pezzi = [
            f"{nome} {orari[nome].strftime('%H:%M')}"
            for nome in ("dawn", "sunrise", "noon", "sunset", "dusk")
            if orari.get(nome)
        ]
        tk.Label(
            self,
            text="Negli orari puoi scrivere un'ancora solare invece dell'orologio:\n  "
            + "    ".join(pezzi)
            + "  (oggi)\ncon scostamento in minuti oppure ore: sunset-40m, dawn-20m, dusk+1h."
            + "\nmin(sunset+2m, 18:00) = il primo dei due, max(...) = l'ultimo. Una fascia"
            + "\ncon min/max non passa la mezzanotte: se finisce prima di iniziare, quel giorno non c'è.",
            bg=BG,
            fg=ACCENT2,
            font=("Segoe UI", 8),
            justify="left",
        ).grid(row=5, column=0, columnspan=2, sticky="w", padx=16, pady=(6, 2))

        self._risolti = tk.Label(self, bg=BG, fg=FG2, font=("Segoe UI", 8), anchor="w")
        self._risolti.grid(row=6, column=0, columnspan=2, sticky="w", padx=16)
        for var in (self._from, self._to):
            var.trace_add("write", lambda *_: self._aggiorna_risolti())
        self._aggiorna_risolti()

        self._preview_lbl = tk.Label(
            self, bg=BG, fg=SUCCESS, font=("Segoe UI", 9), anchor="w"
        )
        self._preview_lbl.grid(row=7, column=0, columnspan=2, sticky="w", padx=16)

        # Bottoni
        bf = tk.Frame(self, bg=BG, pady=10)
        bf.grid(row=8, column=0, columnspan=2)
        ttk.Button(bf, text="Quante immagini?", command=self._count).pack(
            side="left", padx=8
        )
        ttk.Button(bf, text="OK", style="Accent.TButton", command=self._ok).pack(
            side="left", padx=8
        )
        ttk.Button(bf, text="Annulla", command=self.destroy).pack(side="left")

        self.grab_set()
        self.wait_window()

    def _aggiorna_risolti(self):
        """Mostra a che ora cadono oggi gli estremi scritti, ancore comprese."""
        lat, lon = coords_of(self.config_data)
        oggi = date.today()
        pezzi = []
        for etichetta, var in (("dalle", self._from), ("alle", self._to)):
            valore = var.get().strip()
            if not valid_time(valore):
                pezzi.append(f"{etichetta} ?")
            elif sun.is_solar(valore) or sun.is_minmax(valore):
                pezzi.append(f"{etichetta} {sun.describe(valore, oggi, lat, lon)}")
            else:
                pezzi.append(f"{etichetta} {valore}")
        frm, to = self._from.get().strip(), self._to.get().strip()
        if (
            valid_time(frm)
            and valid_time(to)
            and fascia_assente_oggi(frm, to, self.config_data)
        ):
            pezzi.append("(oggi la fascia non c'è)")
        self._risolti.config(text="Oggi: " + "   ".join(pezzi))

    def _make_tag_list(self, all_tags, selected) -> tk.Listbox:
        lb = tk.Listbox(
            self,
            bg=BG2,
            fg=FG,
            selectbackground=ACCENT,
            selectforeground=BG,
            selectmode="multiple",
            width=26,
            height=9,
            relief="flat",
            borderwidth=0,
            exportselection=False,
            font=("Segoe UI", 9),
        )
        for i, t in enumerate(all_tags):
            lb.insert("end", t)
            if t in (selected or []):
                lb.selection_set(i)
        return lb

    def _collect(self, lb: tk.Listbox) -> list[str]:
        return [lb.get(i) for i in lb.curselection()]

    def _build_rule(self) -> dict:
        return {
            "from": self._from.get().strip(),
            "to": self._to.get().strip(),
            "include": self._collect(self._inc_list),
            "exclude": self._collect(self._exc_list),
            "match": self._match.get(),
            "rotate_minutes": int(self._rotate.get()),
        }

    def _count(self):
        rule = self._build_rule()
        library = self.config_data.get("image_library", {})
        n = sum(
            1
            for image, tags in library.items()
            if match_rule(tags, rule)
            and Path(resolve_image_path(self.config_data, image)).is_file()
        )
        self._preview_lbl.config(
            text=f"{n} immagini corrispondono a questa regola.",
            fg=SUCCESS if n else DANGER,
        )

    def _valid_time(self, t: str) -> bool:
        return valid_time(t)

    def _ok(self):
        rule = self._build_rule()
        if not self._valid_time(rule["from"]):
            messagebox.showerror("Errore", f"Orario 'Dalle' non valido: {rule['from']}")
            return
        if not self._valid_time(rule["to"]):
            messagebox.showerror("Errore", f"Orario 'Alle' non valido: {rule['to']}")
            return
        if not rule["include"] and not rule["exclude"]:
            if not messagebox.askyesno(
                "Nessun tag",
                "Questa regola non filtra nulla: pescherà da tutta la libreria.\nContinuare?",
            ):
                return
        self.result = rule
        self.destroy()


# ═══════════════════════════════════════════════════════════════════════════════
#  Tab: stagioni ed eventi
# ═══════════════════════════════════════════════════════════════════════════════


MESI_IT = [
    "gennaio",
    "febbraio",
    "marzo",
    "aprile",
    "maggio",
    "giugno",
    "luglio",
    "agosto",
    "settembre",
    "ottobre",
    "novembre",
    "dicembre",
]


def md_valido(s: str) -> bool:
    """'10-20' o 'pasqua-5' validi. Il 29 febbraio si accetta: l'anno non entra nel confronto."""
    return date_mobili.valida(s)


def md_ordinale(s: str, anno: int | None = None) -> int | None:
    """
    '10-20' -> 1020, per i confronti fra date senza anno. Le date relative a
    Pasqua si risolvono nell'anno dato, di default quello corrente.
    """
    return date_mobili.ordinale(str(s or "").strip(), anno or date.today().year)


def md_leggibile(s: str, anno: int | None = None) -> str:
    """'10-20' -> '20 ottobre'; 'pasqua-5' -> 'pasqua-5 (31 marzo)' nell'anno dato."""
    o = md_ordinale(s, anno)
    if o is None:
        return str(s)
    testo = f"{o % 100} {MESI_IT[o // 100 - 1]}"
    if date_mobili.e_mobile(s):
        return f"{str(s).strip()} ({testo})"
    return testo


def md_breve(s: str) -> str:
    """'10-20' -> '20 ott'. Una data relativa a Pasqua resta scritta com'e'."""
    if date_mobili.e_mobile(s):
        return str(s).strip()
    o = md_ordinale(s)
    if o is None:
        return str(s)
    return f"{o % 100} {MESI_IT[o // 100 - 1][:3]}"


def gm_leggibile(s) -> str:
    """'12-24' -> '24/12'. Una data relativa a Pasqua, o non valida, resta scritta com'e'."""
    o = md_ordinale(s)
    if o is None or date_mobili.e_mobile(s):
        return str(s or "?").strip()
    return f"{o % 100:02d}/{o // 100:02d}"


def gm_in_md(s: str) -> str | None:
    """'24/12' (o '24.12') -> '12-24'. None se non e' un giorno valido; Pasqua si accetta com'e'."""
    s = s.strip()
    if date_mobili.e_mobile(s):
        return s.lower()
    pezzi = s.replace(".", "/").split("/")
    if len(pezzi) != 2 or not all(p.strip().isdecimal() for p in pezzi):
        return None
    giorno, mese = (int(p) for p in pezzi)
    data = f"{mese:02d}-{giorno:02d}"
    return data if md_valido(data) else None


def md_copre(inizio: int, fine: int, giorno: date) -> bool:
    """Se l'intervallo (ordinali MMGG) contiene quel giorno. Gestisce il capodanno."""
    oggi = giorno.month * 100 + giorno.day
    if inizio <= fine:
        return inizio <= oggi <= fine
    return oggi >= inizio or oggi <= fine


def conta_fasce(period: dict) -> int:
    """Quante fasce proprie ha il periodo, override di giorno compresi."""
    quante = 0
    for valore in (period.get("random_rules") or {}).values():
        if isinstance(valore, list):
            quante += len(valore)
        elif isinstance(valore, dict):
            quante += sum(len(x or []) for x in valore.values())
    return quante


def etichetta_fasce(period: dict) -> str:
    """'2 fasce proprie' / '1 fascia propria' / 'nessuna fascia propria'."""
    n = conta_fasce(period)
    if not n:
        return "nessuna fascia propria"
    return "1 fascia propria" if n == 1 else f"{n} fasce proprie"


def giorno_anno(md: str) -> int | None:
    """
    '03-01' -> 60: indice del giorno su un anno bisestile, da 0 a 365. Le date
    relative a Pasqua cadono dove cadono quest'anno.
    """
    o = md_ordinale(md)
    if o is None:
        return None
    try:
        return date(2024, o // 100, o % 100).timetuple().tm_yday - 1
    except ValueError:
        return None


# Tinte chiare, leggibili sia sul tema scuro sia su quello chiaro. Le stagioni
# seguono l'ordine dell'elenco: inverno, primavera, estate, autunno.
COLORI_STAGIONI = ["#89b4fa", "#a6e3a1", "#f9e2af", "#fab387", "#94e2d5", "#b4befe"]
COLORI_EVENTI = ["#f38ba8", "#cba6f7", "#f5c2e7", "#eba0ac", "#74c7ec", "#f2cdcd"]

TIPI_PERIODO = {
    "seasons": ("Stagioni", "stagione", COLORI_STAGIONI),
    "events": ("Eventi", "evento", COLORI_EVENTI),
}


class GraficoAnno(tk.Canvas):
    """
    L'anno a colpo d'occhio: una riga per stagione e una per evento, coi mesi
    in colonna. Le sovrapposizioni si vedono incolonnate, e una riga cliccata
    seleziona il periodo nella sua tabella.
    """

    RIGA = 13
    TESTATA = 16
    SEPARATORE = 8
    MARGINE_SX = 112

    def __init__(self, parent, config_data: dict, on_click=None):
        super().__init__(parent, bg=BG2, highlightthickness=0, height=120)
        self.config_data = config_data
        self.on_click = on_click
        self.bind("<Configure>", lambda e: self.disegna())

    def disegna(self):
        self.delete("all")
        righe = [
            (chiave, i, p)
            for chiave in ("seasons", "events")
            for i, p in enumerate(self.config_data.get(chiave, []) or [])
        ]
        n_stagioni = len(self.config_data.get("seasons", []) or [])
        altezza = (
            self.TESTATA + len(righe) * self.RIGA + self.SEPARATORE + 6
            if righe
            else self.TESTATA + 24
        )
        if int(self.cget("height")) != altezza:
            self.configure(height=altezza)

        larghezza = self.winfo_width()
        if larghezza < self.MARGINE_SX + 100:
            return
        x0 = self.MARGINE_SX
        px = (larghezza - x0 - 10) / 366

        # L'anno in alto a sinistra: le date relative a Pasqua sono quelle sue
        self.create_text(
            6,
            8,
            anchor="w",
            text=str(date.today().year),
            fill=FG2,
            font=("Segoe UI", 8),
        )

        # Mesi
        for m in range(12):
            x = x0 + giorno_anno(f"{m + 1:02d}-01") * px
            self.create_line(x, 14, x, altezza, fill=BG3)
            self.create_text(
                x + 15 * px, 8, text=MESI_IT[m][:3], fill=FG2, font=("Segoe UI", 8)
            )

        if not righe:
            self.create_text(
                x0,
                self.TESTATA + 10,
                anchor="w",
                fill=FG2,
                font=("Segoe UI", 9),
                text="Nessuna stagione e nessun evento.",
            )
            return

        for r, (chiave, i, p) in enumerate(righe):
            y = self.TESTATA + r * self.RIGA
            if r >= n_stagioni:
                y += self.SEPARATORE
            colori = TIPI_PERIODO[chiave][2]
            colore = colori[i % len(colori)]
            etichetta = f"{chiave}:{i}"

            self.create_text(
                x0 - 6,
                y + self.RIGA / 2,
                anchor="e",
                text=p.get("name", "?"),
                fill=FG,
                font=("Segoe UI", 8),
                tags=(etichetta,),
            )

            a, b = giorno_anno(p.get("from", "")), giorno_anno(p.get("to", ""))
            if a is None or b is None:
                continue
            # Un periodo a cavallo del capodanno diventa due barre
            pezzi = [(a, b)] if a <= b else [(a, 365), (0, b)]
            for inizio, fine in pezzi:
                self.create_rectangle(
                    x0 + inizio * px,
                    y + 2,
                    x0 + (fine + 1) * px,
                    y + self.RIGA - 2,
                    fill=colore,
                    outline="",
                    tags=(etichetta,),
                )
            self.tag_bind(
                etichetta, "<Button-1>", lambda e, c=chiave, k=i: self._click(c, k)
            )

        if n_stagioni and len(righe) > n_stagioni:
            y = self.TESTATA + n_stagioni * self.RIGA + self.SEPARATORE / 2
            self.create_line(4, y, larghezza - 4, y, fill=BG3, dash=(2, 2))

        # Oggi
        oggi = date.today()
        x = x0 + giorno_anno(f"{oggi.month:02d}-{oggi.day:02d}") * px
        self.create_line(x, 14, x, altezza, fill=DANGER, width=2)

    def _click(self, chiave: str, indice: int):
        if self.on_click:
            self.on_click(chiave, indice)


class TabellaPeriodi(tk.Frame):
    """Elenco delle stagioni o degli eventi, coi pulsanti per modificarlo."""

    def __init__(self, parent, config_data: dict, chiave: str, on_change):
        super().__init__(parent, bg=BG)
        self.config_data = config_data
        self.chiave = chiave
        self.on_change = on_change
        titolo, self._singolare, _ = TIPI_PERIODO[chiave]

        tk.Label(
            self, text=titolo, bg=BG, fg=ACCENT, font=("Segoe UI Semibold", 10)
        ).pack(anchor="w", pady=(0, 4))

        self._tree = ttk.Treeview(
            self,
            columns=("nome", "dal", "al", "tag", "fasce"),
            show="headings",
            height=5,
        )
        for c, t, w in (
            ("nome", "Nome", 95),
            ("dal", "Dal", 70),
            ("al", "Al", 70),
            ("tag", "Tag", 150),
            ("fasce", "Fasce", 42),
        ):
            self._tree.heading(c, text=t)
            self._tree.column(c, width=w, anchor="w")
        self._tree.bind("<Double-1>", lambda e: self._edit())

        bar = tk.Frame(self, bg=BG, pady=6)
        bar.pack(side="bottom", fill="x")
        self._tree.pack(fill="both", expand=True)
        for testo, cmd in (
            ("Nuovo", self._add),
            ("Modifica", self._edit),
            ("Elimina", self._delete),
            ("▲", lambda: self._move(-1)),
            ("▼", lambda: self._move(1)),
            ("Fasce", self._edit_rules),
        ):
            ttk.Button(bar, text=testo, command=cmd, width=max(2, len(testo) + 1)).pack(
                side="left", padx=(0, 4)
            )

        self.refresh()

    def _periods(self) -> list:
        return self.config_data.setdefault(self.chiave, [])

    def refresh(self):
        for i in self._tree.get_children():
            self._tree.delete(i)
        for idx, p in enumerate(self._periods()):
            n_regole = conta_fasce(p)
            self._tree.insert(
                "",
                "end",
                iid=str(idx),
                values=(
                    p.get("name", "?"),
                    md_breve(p.get("from", "")),
                    md_breve(p.get("to", "")),
                    (", ".join(p.get("tags") or []) or "-")
                    + ("  no " + ", ".join(p["veto"]) if p.get("veto") else ""),
                    n_regole or "-",
                ),
            )

    def seleziona(self, indice: int):
        if str(indice) in self._tree.get_children():
            self._tree.selection_set(str(indice))
            self._tree.see(str(indice))

    def _selected(self) -> int | None:
        sel = self._tree.selection()
        return int(sel[0]) if sel else None

    def _changed(self, seleziona: int | None = None):
        self.refresh()
        if seleziona is not None:
            self.seleziona(seleziona)
        self.on_change()

    def _add(self):
        dlg = PeriodDialog(
            self, self.config_data, self.chiave, f"Nuovo {self._singolare}"
        )
        if dlg.result:
            self._periods().append(dlg.result)
            self._changed(len(self._periods()) - 1)

    def _edit(self):
        i = self._selected()
        if i is None:
            return
        dlg = PeriodDialog(
            self,
            self.config_data,
            self.chiave,
            f"Modifica {self._singolare}",
            initial=self._periods()[i],
            indice=i,
        )
        if dlg.result:
            self._periods()[i] = dlg.result
        # anche con Annulla: le fasce si scrivono subito e vanno ricontate
        self._changed(i)

    def _edit_rules(self):
        """Le fasce orarie proprie del periodo selezionato."""
        i = self._selected()
        if i is None:
            messagebox.showinfo(
                "Fasce",
                f"Seleziona prima una riga fra le {TIPI_PERIODO[self.chiave][0].lower()}.",
            )
            return
        PeriodRulesDialog(self, self.config_data, self.chiave, i)
        self._changed(i)

    def _delete(self):
        i = self._selected()
        if i is None:
            return
        nome = self._periods()[i].get("name", "?")
        if messagebox.askyesno("Conferma", f"Eliminare '{nome}'?"):
            del self._periods()[i]
            self._changed()

    def _move(self, delta: int):
        i = self._selected()
        if i is None:
            return
        j = i + delta
        periodi = self._periods()
        if not 0 <= j < len(periodi):
            return
        periodi[i], periodi[j] = periodi[j], periodi[i]
        self._changed(j)


class PeriodsTab(tk.Frame):
    """
    Stagioni ed eventi: il grafico dell'anno sopra, le due tabelle sotto.

    Le stagioni coprono l'anno, gli eventi ci si appoggiano sopra. Gli strati
    li compone il motore (app.strati_del_giorno): qui si editano soltanto.
    """

    def __init__(self, parent, config_data: dict, app):
        super().__init__(parent, bg=BG)
        self.config_data = config_data
        self.app = app
        self._build()

    def _build(self):
        intro = tk.Label(
            self,
            text="Le stagioni coprono l'anno e dove si sovrappongono valgono entrambe. "
            "Gli eventi si annidano sopra (sta sopra il piu' corto); nelle ore che le "
            "loro fasce non coprono si scende allo strato sotto.",
            bg=BG,
            fg=FG2,
            font=("Segoe UI", 9),
            justify="left",
            anchor="w",
        )
        intro.pack(fill="x", padx=12, pady=(10, 6))
        # Va a capo sulla larghezza vera della tab, qualunque sia lo scaling
        intro.bind("<Configure>", lambda e: intro.configure(wraplength=e.width - 4))

        self._grafico = GraficoAnno(
            self, self.config_data, on_click=self._click_grafico
        )
        self._grafico.pack(fill="x", padx=12)

        bar = tk.Frame(self, bg=BG)
        bar.pack(side="bottom", fill="x", padx=12, pady=(4, 8))
        self._btn_verifica = ttk.Button(
            bar, text="Verifica anno", style="Accent.TButton", command=self._check_year
        )
        self._btn_verifica.pack(side="right", anchor="n")
        self._status = tk.Label(
            bar,
            bg=BG,
            fg=FG2,
            font=("Segoe UI", 9),
            justify="left",
            anchor="w",
            wraplength=820,
        )
        self._status.pack(side="left", fill="x", expand=True)

        tabelle = tk.Frame(self, bg=BG)
        tabelle.pack(fill="both", expand=True, padx=12, pady=(10, 0))
        tabelle.columnconfigure(0, weight=1, uniform="t")
        tabelle.columnconfigure(1, weight=1, uniform="t")
        tabelle.rowconfigure(0, weight=1)
        self._tabelle = {}
        for col, chiave in enumerate(("seasons", "events")):
            t = TabellaPeriodi(tabelle, self.config_data, chiave, self._aggiornato)
            t.grid(row=0, column=col, sticky="nsew", padx=(0, 12) if col == 0 else 0)
            self._tabelle[chiave] = t

        self._aggiorna_copertura()

    def refresh(self):
        for t in self._tabelle.values():
            t.refresh()
        self._aggiornato()

    def _aggiornato(self):
        self._grafico.disegna()
        self._aggiorna_copertura()

    def _click_grafico(self, chiave: str, indice: int):
        self._tabelle[chiave].seleziona(indice)

    def _aggiorna_copertura(self):
        """
        Avvisa sui giorni dell'anno che nessuna stagione copre. Non e' cosmetico:
        un giorno scoperto non applica nessun filtro stagionale, e a luglio
        tornano le immagini invernali.
        """
        stagioni = self.config_data.get("seasons", []) or []
        if not stagioni:
            self._status.config(
                text="Nessuna stagione: le regole valgono uguali tutto l'anno.", fg=FG2
            )
            return

        intervalli = [
            (md_ordinale(p.get("from")), md_ordinale(p.get("to")), p.get("name", "?"))
            for p in stagioni
        ]
        scoperti, conteggi = [], {}
        for d in range(366):
            g = date(2024, 1, 1) + timedelta(days=d)
            nomi = [
                n
                for a, b, n in intervalli
                if a is not None and b is not None and md_copre(a, b, g)
            ]
            if not nomi:
                scoperti.append(g)
            else:
                chiave = "/".join(nomi)
                conteggi[chiave] = conteggi.get(chiave, 0) + 1

        riepilogo = "  ".join(f"{n} {c}gg" for n, c in conteggi.items())
        if not scoperti:
            self._status.config(text=f"Anno coperto.   {riepilogo}", fg=SUCCESS)
            return

        # Raggruppa i giorni scoperti in blocchi contigui, piu' leggibili di un elenco
        blocchi, inizio = [], scoperti[0]
        for corrente, successivo in zip(scoperti, scoperti[1:] + [None]):
            if successivo is None or (successivo - corrente).days > 1:
                a = md_leggibile(f"{inizio.month:02d}-{inizio.day:02d}")
                b = md_leggibile(f"{corrente.month:02d}-{corrente.day:02d}")
                blocchi.append(a if corrente == inizio else f"{a} - {b}")
                inizio = successivo
        self._status.config(
            text=f"{len(scoperti)} giorni senza stagione: {'; '.join(blocchi[:4])}"
            f"{' ...' if len(blocchi) > 4 else ''}\n{riepilogo}",
            fg=DANGER,
        )

    def _check_year(self):
        """
        Passa l'anno col motore vero e riporta le fasce con pochi candidati.
        E' la rete di sicurezza: un tag di troppo in un periodo puo' svuotare una
        fascia in una sola stagione, e sfogliando il config non si vede.

        Poi lancia verifica_immagini, che ricostruisce un anno intero di uscite
        per trovare le immagini che non escono mai. Ci mette qualche secondo,
        quindi gira in un thread e il rapporto arriva alla fine.
        """
        motore = carica_motore()
        if motore is None:
            return
        if "disabled" in self._btn_verifica.state():
            return  # verifica gia' in corso

        cfg = self.config_data
        righe, problemi = [], 0
        # Il 15 di ogni mese, piu' il primo giorno di ogni combinazione di
        # stagioni ed eventi: cosi' anche un evento di un giorno solo e ogni
        # transizione vengono controllati.
        anno = date.today().year
        campioni, viste_pile = {date(anno, m, 15) for m in range(1, 13)}, set()
        for d in range(365):
            g = date(anno, 1, 1) + timedelta(days=d)
            pila = motore.descrivi_giorno(cfg, g)
            if pila not in viste_pile:
                viste_pile.add(pila)
                campioni.add(g)
        campioni = sorted(campioni)

        self._status.config(text="Verifica in corso...", fg=FG2)
        self.update_idletasks()
        motore.invalida_cache_file()

        for g in campioni:
            nome = motore.descrivi_giorno(cfg, g)
            viste, peggiore, senza_regola = set(), None, []
            for h in range(24):
                t = datetime(g.year, g.month, g.day, h, 0)
                cand = motore.regole_candidate(cfg, t)
                if not cand:
                    senza_regola.append(h)
                    continue
                rule = cand[0][0]
                sig = motore._rule_signature(rule)
                if sig in viste:
                    continue
                viste.add(sig)
                n = len(motore.candidates_for_rule(cfg, rule))
                if peggiore is None or n < peggiore[0]:
                    peggiore = (n, descrivi_fascia(rule, g, cfg))

            if senza_regola:
                ore = ", ".join(f"{h:02d}:00" for h in senza_regola)
                righe.append(f"{g}  {nome}: nessuna regola alle {ore}")
                problemi += 1
            if peggiore and peggiore[0] < 5:
                righe.append(
                    f"{g}  {nome}: solo {peggiore[0]} immagini su {peggiore[1]}"
                )
                problemi += 1
            elif peggiore and not senza_regola:
                righe.append(f"{g}  {nome}: minimo {peggiore[0]} immagini, ok")

        try:
            import verifica_immagini
        except Exception as e:
            self._aggiorna_copertura()
            self._mostra_rapporto(
                righe, problemi, [f"verifica_immagini.py non disponibile: {e}"], None
            )
            return

        # Copia: il thread non deve vedere le modifiche fatte nell'editor mentre gira
        cfg_copia = motore.ensure_defaults(copy.deepcopy(cfg))
        stato = {
            "fase": "fasce",
            "fatto": 0,
            "totale": 1,
            "esito": None,
            "errore": None,
        }

        def progresso(fase, fatto, totale):
            stato.update(fase=fase, fatto=fatto, totale=totale)

        def lavora():
            try:
                stato["esito"] = verifica_immagini.rapporto(
                    cfg_copia, progresso=progresso
                )
            except Exception as e:
                stato["errore"] = e

        self._btn_verifica.state(["disabled"])
        threading.Thread(target=lavora, daemon=True).start()
        self._attendi_immagini(stato, righe, problemi)

    def _attendi_immagini(
        self, stato: dict, righe_fasce: list[str], problemi_fasce: int
    ):
        """
        Aggiorna la barra di stato finche' il thread lavora. Tkinter non va
        toccato da un altro thread: il thread scrive solo in `stato`, e qui lo
        si legge dal thread della GUI.
        """
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return  # tab ricreata (cambio tema) mentre la verifica girava

        if stato["esito"] is None and stato["errore"] is None:
            fase = (
                "fasce vincenti"
                if stato["fase"] == "fasce"
                else "uscite giorno per giorno"
            )
            self._status.config(
                text=f"Verifica immagini: {fase} {stato['fatto']}/{stato['totale']}...",
                fg=FG2,
            )
            self.after(200, self._attendi_immagini, stato, righe_fasce, problemi_fasce)
            return

        self._btn_verifica.state(["!disabled"])
        self._aggiorna_copertura()
        if stato["errore"] is not None:
            self._mostra_rapporto(
                righe_fasce, problemi_fasce, [f"Errore: {stato['errore']}"], None
            )
        else:
            righe_img, problemi_img = stato["esito"]
            self._mostra_rapporto(righe_fasce, problemi_fasce, righe_img, problemi_img)

    def _mostra_rapporto(
        self,
        righe_fasce: list[str],
        problemi_fasce: int,
        righe_img: list[str],
        problemi_img: int | None,
    ):
        """Il rapporto completo in una finestra: in un messagebox non ci sta."""
        dlg = tk.Toplevel(self)
        dlg.title("Chametiger - Verifica anno")
        dlg.configure(bg=BG)
        dlg.geometry("900x560")

        esito_img = (
            "non eseguita"
            if problemi_img is None
            else f"{problemi_img} problemi" if problemi_img else "tutte escono"
        )
        esito_fasce = (
            f"{problemi_fasce} segnalazioni"
            if problemi_fasce
            else "nessuna segnalazione"
        )
        tutto_ok = not problemi_fasce and problemi_img == 0
        tk.Label(
            dlg,
            text=f"Fasce: {esito_fasce}   -   Immagini: {esito_img}",
            bg=BG,
            fg=SUCCESS if tutto_ok else DANGER,
            font=("Segoe UI Semibold", 10),
            anchor="w",
        ).pack(fill="x", padx=10, pady=(8, 0))

        box = tk.Text(
            dlg,
            bg=ENTRY_BG,
            fg=FG,
            insertbackground=FG,
            font=("Consolas", 9),
            wrap="none",
            borderwidth=0,
        )
        scroll = ttk.Scrollbar(dlg, orient="vertical", command=box.yview)
        box.configure(yscrollcommand=scroll.set)

        testo = (
            "── Fasce (giorni campione) ──\n"
            + "\n".join(righe_fasce)
            + "\nUna fascia con poche immagini resta quasi fissa per tutta la stagione.\n\n"
            + "── Immagini (anno simulato da oggi) ──\n"
            + "\n".join(righe_img)
        )
        box.insert("1.0", testo)
        box.configure(state="disabled")

        scroll.pack(side="right", fill="y")
        box.pack(side="left", fill="both", expand=True, padx=(8, 0), pady=8)


class PeriodDialog(tk.Toplevel):
    """Editor di una stagione o di un evento."""

    def __init__(
        self,
        parent,
        config_data: dict,
        chiave: str,
        title="Periodo",
        initial=None,
        indice=None,
    ):
        super().__init__(parent)
        self.title(title)
        self.resizable(False, False)
        self.configure(bg=BG)
        self.config_data = config_data
        self.chiave = chiave
        self.result: dict | None = None
        self._initial = initial or {}
        # Le fasce si scrivono nel periodo appena le tocchi, mentre nome, date e
        # tag passano da `result` e si applicano solo con OK. Senza questa copia,
        # Annulla lascerebbe a meta' il lavoro: dati vecchi e fasce nuove.
        self.indice = indice
        self._fasce_prima = copy.deepcopy(self._initial.get("random_rules"))
        initial = self._initial
        all_tags = config_data.get("tags", [])
        evento = chiave == "events"

        top = tk.Frame(self, bg=BG)
        top.grid(row=0, column=0, columnspan=4, sticky="w", padx=16, pady=(14, 2))

        tk.Label(top, text="Nome", bg=BG, fg=FG, font=("Segoe UI", 9)).pack(side="left")
        # NON chiamarlo _name: tkinter usa Misc._name per il nome del widget e
        # sovrascriverlo rompe destroy().
        self._nome = tk.StringVar(value=initial.get("name", ""))
        tk.Entry(
            top,
            textvariable=self._nome,
            bg=ENTRY_BG,
            fg=FG,
            insertbackground=FG,
            relief="flat",
            width=18,
            font=("Segoe UI", 9),
        ).pack(side="left", padx=(6, 16))

        tk.Label(top, text="dal", bg=BG, fg=FG, font=("Segoe UI", 9)).pack(side="left")
        self._from = tk.StringVar(value=initial.get("from", "01-01"))
        tk.Entry(
            top,
            textvariable=self._from,
            bg=ENTRY_BG,
            fg=FG,
            insertbackground=FG,
            relief="flat",
            width=8,
            font=("Segoe UI", 9),
        ).pack(side="left", padx=6)

        tk.Label(top, text="al", bg=BG, fg=FG, font=("Segoe UI", 9)).pack(side="left")
        self._to = tk.StringVar(value=initial.get("to", "12-31"))
        tk.Entry(
            top,
            textvariable=self._to,
            bg=ENTRY_BG,
            fg=FG,
            insertbackground=FG,
            relief="flat",
            width=8,
            font=("Segoe UI", 9),
        ).pack(side="left", padx=6)

        self._date_lbl = tk.Label(self, bg=BG, fg=FG2, font=("Segoe UI", 9), anchor="w")
        self._date_lbl.grid(row=1, column=0, columnspan=4, sticky="w", padx=16)
        for var in (self._from, self._to):
            var.trace_add("write", lambda *_: self._aggiorna_date())

        tk.Label(
            self,
            text="Formato mese-giorno, senza anno: il periodo si ripete ogni anno.\n"
            "Se la data finale precede quella iniziale, il periodo scavalca il capodanno.\n"
            "Per le feste mobili: pasqua, pasqua-5, pasqua+2 (giorni prima o dopo Pasqua).",
            bg=BG,
            fg=FG2,
            font=("Segoe UI Italic", 8),
            justify="left",
        ).grid(row=2, column=0, columnspan=4, sticky="w", padx=16, pady=(2, 8))

        for col, (testo, colore) in enumerate(
            (
                ("Tag " + ("dell'evento" if evento else "della stagione"), SUCCESS),
                ("Vietati sempre", DANGER),
                ("Tag preferiti", ACCENT2),
                ("Tag obbligatori", ACCENT),
            )
        ):
            tk.Label(
                self, text=testo, bg=BG, fg=colore, font=("Segoe UI Semibold", 9)
            ).grid(row=3, column=col, sticky="w", padx=16, pady=(0, 2))

        self._tags = self._lista(all_tags, initial.get("tags", []))
        self._tags.grid(row=4, column=0, padx=16, sticky="n")
        self._veto = self._lista(all_tags, initial.get("veto", []))
        self._veto.grid(row=4, column=1, padx=16, sticky="n")
        self._pref = self._lista(all_tags, initial.get("prefer", []))
        self._pref.grid(row=4, column=2, padx=16, sticky="n")
        self._req = self._lista(all_tags, initial.get("require", []))
        self._req.grid(row=4, column=3, padx=16, sticky="n")

        pm = tk.Frame(self, bg=BG)
        pm.grid(row=5, column=0, columnspan=4, sticky="w", padx=16, pady=(8, 0))
        tk.Label(
            pm,
            text="Restringi ai preferiti solo se ne restano almeno",
            bg=BG,
            fg=FG,
            font=("Segoe UI", 9),
        ).pack(side="left")
        self._prefer_min = tk.IntVar(value=int(initial.get("prefer_min", 1) or 1))
        tk.Spinbox(
            pm,
            from_=1,
            to=200,
            textvariable=self._prefer_min,
            width=5,
            bg=ENTRY_BG,
            fg=FG,
            insertbackground=FG,
            buttonbackground=BG3,
            relief="flat",
            font=("Segoe UI", 9),
        ).pack(side="left", padx=6)
        tk.Label(pm, text="immagini", bg=BG, fg=FG2, font=("Segoe UI", 9)).pack(
            side="left"
        )

        if evento:
            spiegazione = (
                "I tag dell'evento valgono solo nei suoi giorni, e solo nelle sue fasce:\n"
                "nelle ore che le fasce non coprono si scende allo strato sotto, fino alla\n"
                "stagione, coi divieti di quello strato. Un evento senza fasce proprie\n"
                "quindi non cambia niente. Fra due eventi sovrapposti sta sopra il piu' corto.\n"
                "L'evento viene prima del meteo: con nuvole o pioggia nelle sue fasce entrano\n"
                "solo immagini coi suoi tag, prima quelle col tempo che fa e poi le altre.\n"
            )
        else:
            spiegazione = (
                "I tag della stagione valgono solo nei suoi giorni. Dove due stagioni si\n"
                "sovrappongono valgono i tag di entrambe: e' la transizione.\n"
                "Un'immagine cade solo se TUTTI i suoi tag di stagione sono fuori periodo:\n"
                "una taggata inverno+primavera esce in entrambe le stagioni.\n"
            )
        tk.Label(
            self,
            text=spiegazione
            + "I vietati sempre escludono ogni immagine che ne ha anche uno solo, qualunque\n"
            "altro tag porti: valgono nei giorni del periodo, nelle sue fasce e in tutte\n"
            "quelle degli strati sotto (non in un evento annidato sopra, che decide da se').\n"
            "I preferiti restringono il pool solo se ne resta abbastanza: con pochi\n"
            "tag preferiti la fascia diventerebbe quasi fissa.",
            bg=BG,
            fg=FG2,
            font=("Segoe UI Italic", 8),
            justify="left",
        ).grid(row=6, column=0, columnspan=4, sticky="w", padx=16, pady=(8, 0))

        fasce = tk.Frame(self, bg=BG)
        fasce.grid(row=7, column=0, columnspan=4, sticky="w", padx=16, pady=(10, 0))
        self._btn_fasce = ttk.Button(
            fasce, text="Fasce orarie proprie", command=self._fasce
        )
        self._btn_fasce.pack(side="left")
        self._lbl_fasce = tk.Label(fasce, bg=BG, fg=FG2, font=("Segoe UI", 9))
        self._lbl_fasce.pack(side="left", padx=10)
        if indice is None:
            self._btn_fasce.state(["disabled"])
        self._aggiorna_fasce()

        bf = tk.Frame(self, bg=BG, pady=12)
        bf.grid(row=8, column=0, columnspan=4)
        ttk.Button(bf, text="OK", style="Accent.TButton", command=self._ok).pack(
            side="left", padx=8
        )
        ttk.Button(bf, text="Annulla", command=self._annulla).pack(side="left")

        self._aggiorna_date()
        self.protocol("WM_DELETE_WINDOW", self._annulla)
        self.grab_set()
        self.wait_window()

    def _periodo(self) -> dict:
        return self.config_data[self.chiave][self.indice]

    def _aggiorna_fasce(self):
        """La riga accanto al pulsante: quante fasce proprie ha il periodo."""
        if self.indice is None:
            self._lbl_fasce.config(
                text="Non e' ancora nell'elenco: confermalo con OK, poi riaprilo per aggiungerle."
            )
            return
        self._lbl_fasce.config(text=etichetta_fasce(self._periodo()))

    def _fasce(self):
        """Le fasce orarie proprie, nello stesso editor delle regole di base."""
        if self.indice is None:
            return
        PeriodRulesDialog(self, self.config_data, self.chiave, self.indice)
        # Il dialogo figlio si prende il grab e non lo restituisce da solo:
        # senza questo, il dialogo del periodo resterebbe cliccabile ma non piu'
        # modale, e l'elenco sotto si potrebbe modificare alle sue spalle.
        self.grab_set()
        self.lift()
        self._aggiorna_fasce()

    def _annulla(self):
        """Rimette le fasce com'erano all'apertura, poi chiude senza salvare."""
        if self.indice is not None:
            periodo = self._periodo()
            if self._fasce_prima is None:
                periodo.pop("random_rules", None)
            else:
                periodo["random_rules"] = copy.deepcopy(self._fasce_prima)
        self.destroy()

    def _lista(self, all_tags, selected) -> tk.Listbox:
        lb = tk.Listbox(
            self,
            bg=BG2,
            fg=FG,
            selectbackground=ACCENT,
            selectforeground=BG,
            selectmode="multiple",
            width=20,
            height=10,
            relief="flat",
            borderwidth=0,
            exportselection=False,
            font=("Segoe UI", 9),
        )
        for i, t in enumerate(all_tags):
            lb.insert("end", t)
            if t in (selected or []):
                lb.selection_set(i)
        if lb.curselection():
            lb.see(lb.curselection()[0])
        return lb

    def _aggiorna_date(self):
        a, b = self._from.get().strip(), self._to.get().strip()
        if not (md_valido(a) and md_valido(b)):
            self._date_lbl.config(
                text="Date non valide (formato MM-GG, oppure pasqua-5).", fg=DANGER
            )
            return
        anno = date.today().year
        oa, ob = md_ordinale(a, anno), md_ordinale(b, anno)
        salto = " (scavalca il capodanno)" if oa > ob else ""
        giorni = sum(
            1
            for d in range(366)
            if md_copre(oa, ob, date(2024, 1, 1) + timedelta(days=d))
        )
        testo = f"Dal {md_leggibile(a, anno)} al {md_leggibile(b, anno)}{salto} - {giorni} giorni."
        if date_mobili.e_mobile(a) or date_mobili.e_mobile(b):
            # Pasqua si sposta: l'anno prossimo le stesse date cadono altrove

            def giorno(s, y):
                o = md_ordinale(s, y)
                return f"{o % 100} {MESI_IT[o // 100 - 1]}"

            testo = (
                f"Nel {anno} dal {giorno(a, anno)} al {giorno(b, anno)} ({giorni} giorni), "
                f"nel {anno + 1} dal {giorno(a, anno + 1)} al {giorno(b, anno + 1)}."
            )
        self._date_lbl.config(text=testo, fg=FG2)

    def _collect(self, lb) -> list[str]:
        return [lb.get(i) for i in lb.curselection()]

    def _ok(self):
        nome = self._nome.get().strip()
        if not nome:
            messagebox.showerror("Errore", "Dai un nome.", parent=self)
            return
        # Il nome entra nel log e nella firma delle regole: due periodi omonimi
        # si confonderebbero nell'anteprima e condividerebbero il memo.
        altri = [
            p.get("name")
            for chiave in ("seasons", "events")
            for i, p in enumerate(self.config_data.get(chiave, []) or [])
            if not (chiave == self.chiave and i == self.indice)
        ]
        if nome in altri:
            messagebox.showerror(
                "Errore",
                f"Esiste gia' una stagione o un evento chiamato '{nome}'.",
                parent=self,
            )
            return

        a, b = self._from.get().strip(), self._to.get().strip()
        for etichetta, valore in (("iniziale", a), ("finale", b)):
            if not md_valido(valore):
                messagebox.showerror(
                    "Errore",
                    f"Data {etichetta} non valida: '{valore}'.\n"
                    "Formato MM-GG (es. 10-20), oppure pasqua, pasqua-5, pasqua+2.",
                    parent=self,
                )
                return

        # Si parte dal periodo com'era: le chiavi che questo dialogo non conosce
        # (e le fasce, che si editano a parte) restano intatte.
        period = {
            k: v
            for k, v in self._initial.items()
            if k
            not in (
                "name",
                "from",
                "to",
                "tags",
                "veto",
                "prefer",
                "prefer_min",
                "require",
            )
        }
        period.update({"name": nome, "from": a, "to": b})
        tags = self._collect(self._tags)
        if tags:
            period["tags"] = tags
        veto = self._collect(self._veto)
        if veto:
            period["veto"] = veto
        preferiti = self._collect(self._pref)
        if preferiti:
            period["prefer"] = preferiti
            if int(self._prefer_min.get()) > 1:
                period["prefer_min"] = int(self._prefer_min.get())
        richiesti = self._collect(self._req)
        if richiesti:
            period["require"] = richiesti
        if self.indice is not None:
            # le fasce vivono nel config mentre le editi: vale quello che c'e' ora
            regole = self._periodo().get("random_rules")
            if regole:
                period["random_rules"] = regole
            else:
                period.pop("random_rules", None)

        self.result = period
        self.destroy()


class PeriodRulesDialog(tk.Toplevel):
    """
    Le fasce orarie proprie di una stagione o di un evento: stessa forma di
    `random_rules`, ma lette solo nei giorni del periodo, prima degli strati sotto
    e delle regole di base.

    Scrive dentro il periodo mentre lavori, come ogni altro editor scrive nella
    config in memoria: su disco ci va il pulsante "Salva configurazione". Le
    liste rimaste vuote si tolgono alla chiusura, cosi' un periodo senza fasce
    non si porta dietro un `random_rules` vuoto.
    """

    def __init__(self, parent, config_data: dict, chiave: str, indice: int):
        super().__init__(parent)
        self.config_data = config_data
        self.chiave = chiave
        self.indice = indice

        periodo = config_data[chiave][indice]
        nome = periodo.get("name", "?")
        tipo = TIPI_PERIODO[chiave][1]
        self.title(f"Chametiger - Fasce proprie: {nome}")
        self.configure(bg=BG)
        self.geometry("1020x580")
        self.minsize(900, 500)

        # Le liste devono esistere prima dei RuleEditor, che ci puntano dentro
        # per riferimento. Quelle rimaste vuote se ne vanno in _pota().
        regole = periodo.setdefault("random_rules", {})
        regole.setdefault("weekday", [])
        regole.setdefault("weekend", [])
        regole.setdefault("overrides", {})

        tk.Label(
            self,
            text=f"{nome} ({tipo})   dal {md_leggibile(periodo.get('from', ''))} "
            f"al {md_leggibile(periodo.get('to', ''))}",
            bg=BG,
            fg=ACCENT,
            font=("Segoe UI Semibold", 12),
            anchor="w",
        ).pack(fill="x", padx=14, pady=(12, 2))

        if chiave == "events":
            dove = "dell'evento"
            sotto = "allo strato sotto (l'evento che lo contiene o la stagione)"
        else:
            dove = "della stagione"
            sotto = "alle regole di base feriali/festivi"
        tk.Label(
            self,
            text=f"Valgono solo nei giorni {dove} e vengono lette prima degli strati "
            f"sotto.\nSe nessuna copre l'ora, si scende {sotto}.",
            bg=BG,
            fg=FG2,
            font=("Segoe UI", 9),
            anchor="w",
            justify="left",
        ).pack(fill="x", padx=14, pady=(0, 8))

        nb = ttk.Notebook(self)
        nb.pack(fill="both", expand=True, padx=14)

        for chiave_regole, etichetta in (
            ("weekday", "Feriali"),
            ("weekend", "Festivi"),
        ):
            frame = ttk.Frame(nb)
            nb.add(frame, text=etichetta)
            RuleEditor(
                frame, config_data, [chiave, indice, "random_rules", chiave_regole]
            ).pack(fill="both", expand=True, padx=10, pady=10)

        ov = ttk.Frame(nb)
        nb.add(ov, text="Override giorno")

        top = tk.Frame(ov, bg=BG, pady=8)
        top.pack(fill="x", padx=10)
        tk.Label(top, text="Giorno:", bg=BG, fg=FG, font=("Segoe UI", 9)).pack(
            side="left"
        )
        self._day_var = tk.StringVar(value="monday")
        cb = ttk.Combobox(
            top,
            textvariable=self._day_var,
            values=[f"{v} ({WEEKDAYS_IT[v]})" for v in WEEKDAYS_ORDER],
            width=24,
            state="readonly",
        )
        cb.pack(side="left", padx=8)
        cb.bind("<<ComboboxSelected>>", lambda e: self._refresh_day())
        tk.Label(
            top,
            text="Hanno la precedenza sulle fasce feriali e festive di questo periodo.",
            bg=BG,
            fg=FG2,
            font=("Segoe UI", 9),
        ).pack(side="left", padx=12)

        self._day_frame = tk.Frame(ov, bg=BG)
        self._day_frame.pack(fill="both", expand=True, padx=10, pady=(0, 10))
        self._refresh_day()

        bf = tk.Frame(self, bg=BG, pady=10)
        bf.pack(fill="x", padx=14)
        tk.Label(
            bf,
            text="Le modifiche finiscono su disco con Salva configurazione, "
            "in fondo alla finestra principale.",
            bg=BG,
            fg=FG2,
            font=("Segoe UI Italic", 8),
        ).pack(side="left")
        ttk.Button(
            bf, text="Chiudi", style="Accent.TButton", command=self._chiudi
        ).pack(side="right")

        self.protocol("WM_DELETE_WINDOW", self._chiudi)
        self.grab_set()
        self.wait_window()

    def _periodo(self) -> dict:
        return self.config_data[self.chiave][self.indice]

    def _refresh_day(self):
        giorno = self._day_var.get().split(" ")[0]
        self._periodo()["random_rules"]["overrides"].setdefault(giorno, [])
        for w in self._day_frame.winfo_children():
            w.destroy()
        RuleEditor(
            self._day_frame,
            self.config_data,
            [self.chiave, self.indice, "random_rules", "overrides", giorno],
        ).pack(fill="both", expand=True)

    def _chiudi(self):
        self._pota()
        self.destroy()

    def _pota(self):
        """
        Toglie le liste vuote create per poterle editare. Senza, ogni periodo
        aperto una volta si ritroverebbe un `random_rules` con tre contenitori
        vuoti, e la colonna "Fasce" direbbe comunque zero.
        """
        periodo = self._periodo()
        regole = periodo.get("random_rules") or {}

        overrides = regole.get("overrides") or {}
        for giorno in [g for g, elenco in overrides.items() if not elenco]:
            del overrides[giorno]
        if not overrides:
            regole.pop("overrides", None)

        for chiave in ("weekday", "weekend"):
            if chiave in regole and not regole[chiave]:
                del regole[chiave]

        if not regole:
            periodo.pop("random_rules", None)


# ═══════════════════════════════════════════════════════════════════════════════
#  Tab: anteprima di una giornata
# ═══════════════════════════════════════════════════════════════════════════════


class PreviewTab(tk.Frame):
    """
    La giornata risolta ora per ora: stagione ed eventi, regola vincente, orari solari
    reali, pool e immagine che uscirebbe.

    Usa il motore di app.py, non una sua imitazione: se l'anteprima e lo scheduler
    divergessero, l'anteprima non servirebbe a niente.
    """

    def __init__(self, parent, config_data: dict, app):
        super().__init__(parent, bg=BG)
        self.config_data = config_data
        self.app = app
        self._build()

    def _build(self):
        top = tk.Frame(self, bg=BG)
        top.pack(fill="x", padx=12, pady=(10, 6))

        tk.Label(top, text="Data:", bg=BG, fg=FG, font=("Segoe UI", 10)).pack(
            side="left"
        )
        oggi = date.today()
        self._data = tk.StringVar(value=oggi.isoformat())
        tk.Entry(
            top,
            textvariable=self._data,
            bg=ENTRY_BG,
            fg=FG,
            insertbackground=FG,
            relief="flat",
            width=12,
            font=("Segoe UI", 10),
        ).pack(side="left", padx=8)

        for testo, delta in (
            ("-1 g", -1),
            ("+1 g", 1),
            ("+1 sett", 7),
            ("+1 mese", 30),
        ):
            ttk.Button(
                top, text=testo, width=8, command=lambda d=delta: self._sposta(d)
            ).pack(side="left", padx=2)

        ttk.Button(
            top, text="Calcola", style="Accent.TButton", command=self._calcola
        ).pack(side="left", padx=(12, 0))

        self._intestazione = tk.Label(
            self,
            bg=BG,
            fg=ACCENT,
            font=("Segoe UI Semibold", 10),
            anchor="w",
            justify="left",
        )
        self._intestazione.pack(fill="x", padx=12, pady=(2, 6))

        self._tree = ttk.Treeview(
            self,
            columns=("ora", "origine", "fascia", "tag", "pool", "immagine"),
            show="headings",
            height=16,
        )
        for c, t, w in (
            ("ora", "Ora", 60),
            ("origine", "Regola vincente", 210),
            ("fascia", "Fascia (orario reale)", 250),
            ("tag", "Tag", 250),
            ("pool", "Pool", 55),
            ("immagine", "Immagine", 300),
        ):
            self._tree.heading(c, text=t)
            self._tree.column(c, width=w, anchor="w")
        self._tree.pack(fill="both", expand=True, padx=12)

        tk.Label(
            self,
            text="Nella colonna Tag:  a+b servono tutti   a/b ne basta uno   "
            "-tag escluso dalla regola   !tag vietato dal periodo   ~tag preferito.   La regola vincente dice "
            "anche da quale strato viene: evento, stagione o [stagione] per le regole di base.",
            bg=BG,
            fg=FG2,
            font=("Segoe UI Italic", 8),
            anchor="w",
        ).pack(fill="x", padx=12, pady=(6, 0))

        self._nota = tk.Label(
            self, bg=BG, fg=FG2, font=("Segoe UI", 9), anchor="w", justify="left"
        )
        self._nota.pack(fill="x", padx=12, pady=(2, 10))

        self._calcola()

    def _sposta(self, giorni: int):
        try:
            g = date.fromisoformat(self._data.get().strip()) + timedelta(days=giorni)
        except ValueError:
            g = date.today()
        self._data.set(g.isoformat())
        self._calcola()

    def _calcola(self):
        for i in self._tree.get_children():
            self._tree.delete(i)

        try:
            giorno = date.fromisoformat(self._data.get().strip())
        except ValueError:
            self._intestazione.config(
                text="Data non valida (formato AAAA-MM-GG).", fg=DANGER
            )
            return

        motore = carica_motore()
        if motore is None:
            return

        cfg = self.config_data
        lat, lon = coords_of(cfg)
        orari = sun.sun_times(giorno, lat, lon)
        pila = motore.descrivi_giorno(cfg, giorno)
        festa = motore.festivo_del_giorno(cfg, giorno)

        def hm(chiave):
            v = orari.get(chiave)
            return v.strftime("%H:%M") if v else "n.d."

        giorni_it = [
            "lunedi'",
            "martedi'",
            "mercoledi'",
            "giovedi'",
            "venerdi'",
            "sabato",
            "domenica",
        ]
        self._intestazione.config(
            text=f"{giorni_it[giorno.weekday()]} {giorno.strftime('%d/%m/%Y')}   "
            + (f"festivo: {festa}   " if festa else "")
            + f"{pila}   |   "
            f"dawn {hm('dawn')}  alba {hm('sunrise')}  mezzogiorno {hm('noon')}  "
            f"tramonto {hm('sunset')}  dusk {hm('dusk')}",
            fg=ACCENT,
        )

        self._nota.config(text="Calcolo in corso...", fg=FG2)
        self.update_idletasks()
        motore.invalida_cache_file()

        try:
            sequenza = motore.sequenza_giornaliera(cfg, giorno)
        except Exception as e:
            self._nota.config(text=f"Errore nel motore: {e}", fg=DANGER)
            return

        if not sequenza:
            self._nota.config(
                text="Nessuna regola copre questa giornata: lo sfondo resterebbe quello "
                "che c'e'.",
                fg=DANGER,
            )
            return

        for e in sequenza:
            rule = e["rule"]
            tag = []
            if rule.get("include"):
                tag.append(
                    ("+" if rule.get("match", "all") == "all" else "/").join(
                        rule["include"]
                    )
                )
            if rule.get("exclude"):
                tag.append("-" + ",-".join(rule["exclude"]))
            if rule.get("veto"):
                tag.append("!" + ",!".join(rule["veto"]))
            if rule.get("prefer"):
                tag.append("~" + ",~".join(rule["prefer"]))
            if rule.get("meteo") in ("pioggia", "temporale", "nuvoloso"):
                tag.append("@" + rule["meteo"])
            self._tree.insert(
                "",
                "end",
                values=(
                    f"{e['minuto'] // 60:02d}:{e['minuto'] % 60:02d}",
                    e["origine"],
                    descrivi_fascia(rule, giorno, cfg),
                    " ".join(tag),
                    e["pool"],
                    e["image"].replace("\\", "/").split("/")[-1],
                ),
            )

        distinte = len({e["image"] for e in sequenza})
        minimo = min(e["pool"] for e in sequenza)
        self._nota.config(
            text=f"{len(sequenza)} finestre, {distinte} immagini distinte "
            f"(nella stessa giornata non si ripetono). Pool piu' piccolo: {minimo} immagini."
            + (
                "   Attenzione: sotto le 5 immagini la fascia e' quasi fissa."
                if minimo < 5
                else ""
            ),
            fg=DANGER if minimo < 5 else FG2,
        )


# ═══════════════════════════════════════════════════════════════════════════════
if __name__ == "__main__":
    app = ChametigerEditor()
    app.mainloop()
