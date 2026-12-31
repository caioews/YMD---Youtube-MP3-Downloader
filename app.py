"""YouTube -> MP3  —  aplicativo local (Tkinter + yt-dlp + ffmpeg).

Uso: python app.py   (ou clique em "Iniciar YouTube MP3.bat")
"""
import os
import re
import sys
import queue
import time
import shutil
import threading
import subprocess
import traceback
from pathlib import Path
from urllib.parse import urlparse, parse_qs

import tkinter as tk
from tkinter import ttk, filedialog, messagebox

ROOT = Path(__file__).resolve().parent
VENDOR = ROOT / "vendor"
FFMPEG_DIR = ROOT / "tools" / "ffmpeg"
if str(VENDOR) not in sys.path:
    sys.path.insert(0, str(VENDOR))

import yt_dlp
from yt_dlp.utils import DownloadCancelled

APP_NAME = "YouTube → MP3"

# --------------------------------------------------------------------------- #
# Paleta / tema
# --------------------------------------------------------------------------- #
BG = "#15171a"
CARD = "#1e2126"
CARD_BORDER = "#2c3038"
INPUT_BG = "#14161a"
TEXT = "#e9ebee"
MUTED = "#98a0aa"
ACCENT = "#e5484d"
ACCENT_ACTIVE = "#c7383d"
SECONDARY = "#30353d"
SECONDARY_ACTIVE = "#3d434d"
SUCCESS = "#4cc38a"
ERROR = "#ff6b6b"

QUALITIES = ["320 kbps (melhor)", "256 kbps", "192 kbps", "128 kbps"]
COOKIE_OPTIONS = [
    ("Nenhum (padrão)", None),
    ("Microsoft Edge", "edge"),
    ("Google Chrome", "chrome"),
    ("Firefox", "firefox"),
    ("Brave", "brave"),
    ("Opera", "opera"),
]

ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def strip_ansi(s):
    return ANSI_RE.sub("", str(s))


def fmt_bytes(n):
    if not n:
        return "0 B"
    n = float(n)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            if unit in ("B", "KB"):
                return f"{n:.0f} {unit}"
            return f"{n:.1f} {unit}"
        n /= 1024.0
    return f"{n:.1f} TB"


def fmt_eta(sec):
    try:
        sec = int(sec)
    except (TypeError, ValueError):
        return ""
    if sec < 0:
        return ""
    if sec >= 3600:
        return f"{sec // 3600}h{(sec % 3600) // 60:02d}m"
    return f"{sec // 60}:{sec % 60:02d}"


def is_single_video_url(url):
    """True para links de um único vídeo (watch, youtu.be, Shorts, live, embed)."""
    try:
        p = urlparse(url.strip())
        host = (p.netloc or "").lower().split(":")[0]
        if host.startswith("www."):
            host = host[4:]
        if host not in ("youtube.com", "music.youtube.com", "m.youtube.com", "youtu.be"):
            return False
        path = p.path.rstrip("/")
        if host == "youtu.be":
            return bool(path.strip("/"))
        if path == "/watch":
            return bool(parse_qs(p.query).get("v"))
        if path.startswith("/shorts/") or path.startswith("/live/"):
            return len(path.strip("/").split("/")) >= 2
        if path.startswith("/embed/") or path.startswith("/v/"):
            return len(path.strip("/").split("/")) >= 2
        return False
    except ValueError:
        return False


def find_node():
    """Localiza o Node.js (usado pelo yt-dlp para resolver desafios do YouTube)."""
    exe = shutil.which("node")
    if exe:
        return exe
    candidates = [
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "nodejs" / "node.exe",
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "nodejs" / "node.exe",
        Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "nodejs" / "node.exe",
    ]
    for c in candidates:
        try:
            if c.is_file():
                return str(c)
        except OSError:
            pass
    return None


def build_ydl_opts(dest, quality="320", playlist=False, embed=True, cookies=None,
                   progress_hooks=None, postprocessor_hooks=None, logger=None):
    """Monta as opções do yt-dlp para extrair MP3 com a qualidade pedida."""
    opts = {
        "format": "bestaudio/best",
        "outtmpl": os.path.join(str(dest), "%(title)s.%(ext)s"),
        "windowsfilenames": True,
        "trim_file_name": 120,
        "noplaylist": not playlist,
        "overwrites": False,
        "nopostoverwrites": True,
        "quiet": True,
        "no_warnings": False,
        "noprogress": True,
        "color": "no_color",
        "socket_timeout": 30,
        "retries": 10,
        "fragment_retries": 10,
        "consoletitle": False,
        "ffmpeg_location": str(FFMPEG_DIR),
        "postprocessors": [
            {"key": "FFmpegExtractAudio", "preferredcodec": "mp3",
             "preferredquality": str(quality)},
        ],
        "progress_hooks": progress_hooks or [],
        "postprocessor_hooks": postprocessor_hooks or [],
        "cachedir": str(ROOT / "_cache"),
        "remote_components": {"ejs:github"},
    }
    node = find_node()
    if node:
        opts["js_runtimes"] = {"node": {"path": node}}
    if embed:
        opts["writethumbnail"] = True
        opts["postprocessors"].append({"key": "FFmpegMetadata", "add_metadata": True})
        opts["postprocessors"].append({"key": "EmbedThumbnail"})
    if cookies:
        opts["cookiesfrombrowser"] = (cookies,)
    if logger is not None:
        opts["logger"] = logger
    return opts


class YdlLogger:
    """Recebe as mensagens do yt-dlp e joga no painel de detalhes."""

    def __init__(self, emit):
        self.emit = emit

    def debug(self, msg):
        msg = strip_ansi(msg)
        if msg.startswith("[debug]"):
            return
        if msg.strip():
            self.emit(("log", msg.rstrip()[:500]))

    def info(self, msg):
        pass

    def warning(self, msg):
        self.emit(("log", "[aviso] " + strip_ansi(msg).rstrip()[:500]))

    def error(self, msg):
        self.emit(("log", "[erro] " + strip_ansi(msg).rstrip()[:500]))


# --------------------------------------------------------------------------- #
# Aplicativo
# --------------------------------------------------------------------------- #
class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(APP_NAME)
        # tamanho/posição iniciais cabendo na área útil (descontando barra de tarefas)
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        w = min(1020, max(760, sw - 40))
        h = min(800, max(620, sh - 132))
        x = max(0, (sw - w) // 2)
        y = max(8, (sh - 86 - (h + 46)) // 2)
        self.geometry(f"{w}x{h}+{x}+{y}")
        self.minsize(min(900, sw - 20), min(640, sh - 120))
        self.configure(bg=BG)

        self._jobs = []
        self._next_id = 1
        self._events = queue.Queue()
        self._worker = None
        self._cancel = threading.Event()
        self._lock = threading.RLock()
        self._closing = False
        self._updating = False
        self._log_visible = False
        self._placeholder_on = False
        self._placeholder = "Cole aqui os links dos vídeos (um por linha)…"

        self._dest_default = str(ROOT / "MP3")
        os.makedirs(self._dest_default, exist_ok=True)

        self._style()
        self._build()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(80, self._poll)
        self._refresh_buttons()

    # ------------------------------------------------------------------ tema
    def _style(self):
        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        self.option_add("*Font", ("Segoe UI", 10))
        self.option_add("*TCombobox*Listbox.background", INPUT_BG)
        self.option_add("*TCombobox*Listbox.foreground", TEXT)
        self.option_add("*TCombobox*Listbox.selectBackground", ACCENT)
        self.option_add("*TCombobox*Listbox.selectForeground", "#ffffff")

        style.configure(
            "Dark.TCombobox", fieldbackground=INPUT_BG, background=SECONDARY,
            foreground=TEXT, arrowcolor=TEXT, bordercolor=CARD_BORDER,
            lightcolor=INPUT_BG, darkcolor=INPUT_BG, padding=6, relief="flat",
            insertcolor=TEXT, selectbackground=INPUT_BG, selectforeground=TEXT,
        )
        style.map(
            "Dark.TCombobox",
            fieldbackground=[("readonly", INPUT_BG), ("disabled", CARD)],
            foreground=[("readonly", TEXT), ("disabled", MUTED)],
            selectbackground=[("readonly", INPUT_BG)],
            selectforeground=[("readonly", TEXT)],
            arrowcolor=[("disabled", MUTED)],
            background=[("active", SECONDARY_ACTIVE), ("pressed", SECONDARY_ACTIVE)],
        )
        style.configure(
            "Dark.TEntry", fieldbackground=INPUT_BG, foreground=TEXT,
            insertcolor=TEXT, bordercolor=CARD_BORDER, lightcolor=INPUT_BG,
            darkcolor=INPUT_BG, padding=6,
        )
        style.map(
            "Dark.TEntry",
            bordercolor=[("focus", ACCENT)],
            lightcolor=[("focus", ACCENT)],
            darkcolor=[("focus", ACCENT)],
        )
        style.configure(
            "Dark.Treeview", background=INPUT_BG, fieldbackground=INPUT_BG,
            foreground=TEXT, rowheight=34, borderwidth=0, font=("Segoe UI", 10),
        )
        style.configure(
            "Dark.Treeview.Heading", background="#252931", foreground=MUTED,
            relief="flat", borderwidth=0, font=("Segoe UI", 9, "bold"),
            padding=(8, 8),
        )
        style.map("Dark.Treeview.Heading", background=[("active", "#2e333c")])
        style.map(
            "Dark.Treeview",
            background=[("selected", "#3a2a2e")],
            foreground=[("selected", "#ffffff")],
        )
        style.configure(
            "Dark.Horizontal.TProgressbar", troughcolor="#2a2e36",
            background=ACCENT, bordercolor="#2a2e36", lightcolor=ACCENT,
            darkcolor=ACCENT, thickness=8,
        )
        style.configure(
            "Dark.Vertical.TScrollbar", background="#3a404a", troughcolor=CARD,
            bordercolor=CARD, arrowcolor=MUTED, lightcolor="#3a404a",
            darkcolor="#3a404a", gripcount=0,
        )
        style.map("Dark.Vertical.TScrollbar", background=[("active", "#4a515c")])

    # ---------------------------------------------------------------- helpers
    def _card(self, parent):
        return tk.Frame(parent, bg=CARD, highlightbackground=CARD_BORDER,
                        highlightthickness=1, bd=0)

    def _btn(self, parent, text, command, kind="secondary"):
        palette = {
            "accent": (ACCENT, "#ffffff", ACCENT_ACTIVE, "#f0b9bb"),
            "secondary": (SECONDARY, TEXT, SECONDARY_ACTIVE, "#7d848d"),
            "ghost": (CARD, MUTED, "#2a2e35", "#5c636c"),
        }
        bgc, fgc, active_bg, disabled_fg = palette[kind]
        font = ("Segoe UI Semibold", 9) if kind == "accent" else ("Segoe UI", 9)
        return tk.Button(
            parent, text=text, command=command, font=font, bg=bgc, fg=fgc,
            activebackground=active_bg, activeforeground=fgc,
            disabledforeground=disabled_fg, relief="flat", bd=0,
            highlightthickness=0, padx=12, pady=6, cursor="hand2", takefocus=0,
        )

    def _check(self, parent, text, var):
        return tk.Checkbutton(
            parent, text=text, variable=var, bg=CARD, fg=TEXT,
            activebackground=CARD, activeforeground=TEXT, selectcolor=INPUT_BG,
            font=("Segoe UI", 9), highlightthickness=0, bd=0,
            cursor="hand2", takefocus=0,
        )

    # ------------------------------------------------------------------- UI
    def _build(self):
        root = tk.Frame(self, bg=BG)
        root.pack(fill="both", expand=True, padx=22, pady=16)
        root.grid_columnconfigure(0, weight=1)
        root.grid_rowconfigure(3, weight=1)

        # ---------------- cabeçalho
        head = tk.Frame(root, bg=BG)
        head.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        head.grid_columnconfigure(0, weight=1)
        t = tk.Frame(head, bg=BG)
        t.grid(row=0, column=0, sticky="w")
        tk.Label(t, text="YouTube", font=("Segoe UI Semibold", 20), fg=ACCENT, bg=BG).pack(side="left")
        tk.Label(t, text="  →  ", font=("Segoe UI Semibold", 20), fg=MUTED, bg=BG).pack(side="left")
        tk.Label(t, text="MP3", font=("Segoe UI Semibold", 20), fg=TEXT, bg=BG).pack(side="left")
        tk.Label(head, text="Baixe o áudio de vídeos do YouTube e converta para MP3 com capa e tags.",
                 font=("Segoe UI", 10), fg=MUTED, bg=BG).grid(row=1, column=0, sticky="w", pady=(2, 0))
        right = tk.Frame(head, bg=BG)
        right.grid(row=0, column=1, rowspan=2, sticky="e")
        tk.Label(right, text=f"yt-dlp {yt_dlp.version.__version__}  •  ffmpeg local",
                 font=("Segoe UI", 8), fg=MUTED, bg=BG).pack(anchor="e")
        self.btn_update = tk.Button(
            right, text="Atualizar yt-dlp", command=self._update_ytdlp,
            font=("Segoe UI", 8, "underline"), fg=MUTED, bg=BG,
            activeforeground=TEXT, activebackground=BG, bd=0,
            highlightthickness=0, cursor="hand2", relief="flat", takefocus=0,
        )
        self.btn_update.pack(anchor="e", pady=(2, 0))

        # ---------------- links
        links = self._card(root)
        links.grid(row=1, column=0, sticky="ew", pady=(0, 12))
        links.grid_columnconfigure(0, weight=1)
        tk.Label(links, text="LINKS DO YOUTUBE", font=("Segoe UI", 9, "bold"),
                 fg=MUTED, bg=CARD).grid(row=0, column=0, sticky="w", padx=16, pady=(11, 6))
        body = tk.Frame(links, bg=CARD)
        body.grid(row=1, column=0, sticky="ew", padx=16)
        body.grid_columnconfigure(0, weight=1)
        self.links_text = tk.Text(
            body, height=3, bg=INPUT_BG, fg=TEXT, insertbackground=TEXT,
            selectbackground="#5b2a30", selectforeground="#ffffff",
            relief="flat", highlightthickness=1, highlightbackground=CARD_BORDER,
            font=("Segoe UI", 10), padx=10, pady=8, wrap="none", undo=True,
        )
        self.links_text.grid(row=0, column=0, sticky="ew")
        self.links_text.insert("1.0", self._placeholder)
        self.links_text.configure(fg=MUTED)
        self._placeholder_on = True
        self.links_text.bind("<FocusIn>", self._links_focus_in)
        self.links_text.bind("<FocusOut>", self._links_focus_out)
        self.links_text.bind("<Control-Return>", self._ctrl_enter)
        btns = tk.Frame(body, bg=CARD)
        btns.grid(row=0, column=1, sticky="ns", padx=(10, 0))
        self._btn(btns, "Adicionar à fila", self.add_links, kind="accent").pack(fill="x")
        self._btn(btns, "Colar", self._paste_links, kind="secondary").pack(fill="x", pady=(8, 0))
        tk.Label(links, text="Um link por linha  •  vídeos, Shorts, YouTube Music e playlists  •  Ctrl+Enter adiciona",
                 font=("Segoe UI", 8), fg=MUTED, bg=CARD).grid(
            row=2, column=0, sticky="w", padx=16, pady=(6, 11))

        # ---------------- opções
        opts = self._card(root)
        opts.grid(row=2, column=0, sticky="ew", pady=(0, 12))

        row0 = tk.Frame(opts, bg=CARD)
        row0.pack(fill="x", padx=16, pady=(13, 8))
        tk.Label(row0, text="Pasta de destino", font=("Segoe UI", 9), fg=MUTED,
                 bg=CARD, width=17, anchor="w").pack(side="left")
        self.dest_var = tk.StringVar(value=self._dest_default)
        self.dest_entry = ttk.Entry(row0, textvariable=self.dest_var, style="Dark.TEntry",
                                    font=("Segoe UI", 10))
        self.dest_entry.pack(side="left", fill="x", expand=True, padx=(8, 8))
        self._btn(row0, "Escolher…", self._choose_dir, kind="secondary").pack(side="left")

        row1 = tk.Frame(opts, bg=CARD)
        row1.pack(fill="x", padx=16, pady=(0, 8))
        tk.Label(row1, text="Qualidade do MP3", font=("Segoe UI", 9), fg=MUTED,
                 bg=CARD, width=17, anchor="w").pack(side="left")
        self.quality_var = tk.StringVar(value=QUALITIES[0])
        self.quality_cb = ttk.Combobox(row1, textvariable=self.quality_var, values=QUALITIES,
                                       state="readonly", style="Dark.TCombobox", width=17,
                                       font=("Segoe UI", 10))
        self.quality_cb.pack(side="left", padx=(8, 18))
        self.playlist_var = tk.BooleanVar(value=False)
        self.embed_var = tk.BooleanVar(value=True)
        self._check(row1, "Baixar playlist completa", self.playlist_var).pack(side="left")
        self._check(row1, "Inserir capa e tags", self.embed_var).pack(side="left", padx=(18, 0))

        row2 = tk.Frame(opts, bg=CARD)
        row2.pack(fill="x", padx=16, pady=(0, 13))
        tk.Label(row2, text="Cookies do navegador", font=("Segoe UI", 9), fg=MUTED,
                 bg=CARD, width=17, anchor="w").pack(side="left")
        self.cookies_var = tk.StringVar(value=COOKIE_OPTIONS[0][0])
        self.cookies_cb = ttk.Combobox(row2, textvariable=self.cookies_var,
                                       values=[c[0] for c in COOKIE_OPTIONS], state="readonly",
                                       style="Dark.TCombobox", width=17, font=("Segoe UI", 10))
        self.cookies_cb.pack(side="left", padx=(8, 12))
        tk.Label(row2, text="Use só se o YouTube pedir login ou verificação de robô.",
                 font=("Segoe UI", 8), fg=MUTED, bg=CARD).pack(side="left")

        # ---------------- fila
        q = self._card(root)
        q.grid(row=3, column=0, sticky="nsew")
        q.grid_columnconfigure(0, weight=1)
        q.grid_rowconfigure(1, weight=1)

        tb = tk.Frame(q, bg=CARD)
        tb.grid(row=0, column=0, sticky="ew", padx=16, pady=(11, 8))
        tk.Label(tb, text="Fila de downloads", font=("Segoe UI Semibold", 11),
                 fg=TEXT, bg=CARD).pack(side="left")
        self.count_lbl = tk.Label(tb, text="0 itens", font=("Segoe UI", 9), fg=MUTED, bg=CARD)
        self.count_lbl.pack(side="left", padx=(8, 0))
        self.btn_start = self._btn(tb, "Iniciar downloads", self.start_downloads, kind="accent")
        self.btn_start.pack(side="right")
        self.btn_cancel = self._btn(tb, "Cancelar", self.cancel_downloads, kind="secondary")
        self.btn_cancel.pack(side="right", padx=(0, 8))
        self.btn_open = self._btn(tb, "Abrir pasta", self.open_folder, kind="secondary")
        self.btn_open.pack(side="right", padx=(0, 8))
        self.btn_clear = self._btn(tb, "Limpar concluídos", self.clear_done, kind="ghost")
        self.btn_clear.pack(side="right", padx=(0, 8))
        self.btn_remove = self._btn(tb, "Remover", self.remove_selected, kind="ghost")
        self.btn_remove.pack(side="right", padx=(0, 8))

        wrap = tk.Frame(q, bg=CARD)
        wrap.grid(row=1, column=0, sticky="nsew", padx=16)
        wrap.grid_columnconfigure(0, weight=1)
        wrap.grid_rowconfigure(0, weight=1)
        cols = ("num", "title", "pct", "status")
        self.tree = ttk.Treeview(wrap, columns=cols, show="headings",
                                 style="Dark.Treeview", selectmode="browse", height=5)
        for col, label in (("num", "#"), ("title", "MÚSICA / VÍDEO"),
                           ("pct", "PROGRESSO"), ("status", "STATUS")):
            self.tree.heading(col, text=label, anchor="w" if col in ("title", "status") else "center")
        self.tree.column("num", width=46, minwidth=40, anchor="center", stretch=False)
        self.tree.column("title", width=440, minwidth=160, anchor="w", stretch=True)
        self.tree.column("pct", width=100, minwidth=84, anchor="center", stretch=False)
        self.tree.column("status", width=170, minwidth=130, anchor="w", stretch=False)
        self.tree.grid(row=0, column=0, sticky="nsew")
        sb = ttk.Scrollbar(wrap, orient="vertical", command=self.tree.yview,
                           style="Dark.Vertical.TScrollbar")
        sb.grid(row=0, column=1, sticky="ns")
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.tag_configure("pending", foreground="#c7ccd4")
        self.tree.tag_configure("active", foreground="#ffffff")
        self.tree.tag_configure("done", foreground=SUCCESS)
        self.tree.tag_configure("error", foreground=ERROR)
        self.tree.tag_configure("cancelled", foreground=MUTED)
        self.tree.bind("<<TreeviewSelect>>", self._on_select)
        self.tree.bind("<Delete>", lambda _e: self.remove_selected())

        foot = tk.Frame(q, bg=CARD)
        foot.grid(row=2, column=0, sticky="ew", padx=16, pady=(10, 12))
        foot.grid_columnconfigure(1, weight=1)
        self.overall = ttk.Progressbar(foot, style="Dark.Horizontal.TProgressbar",
                                       mode="determinate", maximum=100, value=0, length=170)
        self.overall.grid(row=0, column=0, sticky="w", padx=(0, 12))
        self.status_var = tk.StringVar(value="Cole os links acima e clique em “Adicionar à fila”.")
        tk.Label(foot, textvariable=self.status_var, font=("Segoe UI", 9), fg=MUTED,
                 bg=CARD, anchor="w").grid(row=0, column=1, sticky="ew")

        # ---------------- log (recolhido por padrão)
        logf = tk.Frame(root, bg=BG)
        logf.grid(row=4, column=0, sticky="ew", pady=(10, 0))
        logf.grid_columnconfigure(0, weight=1)
        self.log_toggle = tk.Label(logf, text="▸  Detalhes técnicos", font=("Segoe UI", 8),
                                   fg=MUTED, bg=BG, cursor="hand2")
        self.log_toggle.grid(row=0, column=0, sticky="w", pady=(0, 4))
        self.log_toggle.bind("<Button-1>", self._toggle_log)
        self.log_wrap = tk.Frame(logf, bg=CARD_BORDER, highlightbackground=CARD_BORDER,
                                 highlightthickness=1)
        self.log_wrap.grid(row=1, column=0, sticky="ew")
        self.log_wrap.grid_columnconfigure(0, weight=1)
        self.log_text = tk.Text(self.log_wrap, height=4, bg="#121418", fg="#aeb6c0",
                                insertbackground=TEXT, relief="flat", font=("Consolas", 9),
                                wrap="word", state="disabled", padx=8, pady=6,
                                highlightthickness=0)
        self.log_text.grid(row=0, column=0, sticky="ew")
        logsb = ttk.Scrollbar(self.log_wrap, orient="vertical", command=self.log_text.yview,
                              style="Dark.Vertical.TScrollbar")
        logsb.grid(row=0, column=1, sticky="ns")
        self.log_text.configure(yscrollcommand=logsb.set)
        self.log_wrap.grid_remove()

    # ---------------------------------------------------------- links / texto
    def _ctrl_enter(self, _event):
        self.add_links()
        return "break"

    def _links_focus_in(self, _event):
        if self._placeholder_on:
            self.links_text.delete("1.0", "end")
            self.links_text.configure(fg=TEXT)
            self._placeholder_on = False
        self.links_text.configure(highlightbackground=ACCENT)

    def _links_focus_out(self, _event):
        self.links_text.configure(highlightbackground=CARD_BORDER)
        if not self.links_text.get("1.0", "end-1c").strip():
            self.links_text.delete("1.0", "end")
            self.links_text.insert("1.0", self._placeholder)
            self.links_text.configure(fg=MUTED)
            self._placeholder_on = True

    def _links_value(self):
        if self._placeholder_on:
            return ""
        return self.links_text.get("1.0", "end-1c")

    def _paste_links(self):
        try:
            clip = self.clipboard_get()
        except tk.TclError:
            clip = ""
        clip = (clip or "").strip()
        if not clip:
            self._set_status("A área de transferência está vazia.")
            return
        if self._placeholder_on:
            self.links_text.delete("1.0", "end")
            self.links_text.configure(fg=TEXT)
            self._placeholder_on = False
        current = self.links_text.get("1.0", "end-1c")
        if current and not current.endswith("\n"):
            self.links_text.insert("end", "\n")
        self.links_text.insert("end", clip + "\n")
        self._set_status("Conteúdo colado. Clique em “Adicionar à fila”.")

    def add_links(self, *_):
        raw = self._links_value()
        if not raw.strip():
            self._set_status("Cole um ou mais links do YouTube primeiro.")
            return
        urls = []
        for ln in re.split(r"[\r\n]+", raw):
            ln = ln.strip().strip('"').strip("'")
            if not ln:
                continue
            if not re.match(r"^https?://", ln, re.I):
                if re.match(r"^(www\.|m\.|music\.)?(youtube\.com|youtu\.be)/", ln, re.I):
                    ln = "https://" + ln
                else:
                    self._set_status(f"Link ignorado (não parece ser do YouTube): {ln[:70]}")
                    continue
            if not re.search(r"(youtube\.com|youtu\.be)/", ln, re.I):
                self._set_status(f"Link ignorado (não parece ser do YouTube): {ln[:70]}")
                continue
            urls.append(ln)
        if not urls:
            return

        added = 0
        with self._lock:
            existing = {j["url"].strip() for j in self._jobs if j["status"] in ("pending", "active")}
            for u in urls:
                if u in existing:
                    continue
                existing.add(u)
                jid = self._next_id
                self._next_id += 1
                job = {"id": jid, "url": u, "title": u, "status": "pending",
                       "pct": 0.0, "msg": "Na fila", "error": ""}
                self._jobs.append(job)
                self.tree.insert("", "end", iid=str(jid),
                                 values=(len(self._jobs), u, "0%", "Na fila"), tags=("pending",))
                added += 1

        # limpa a caixa de links (o placeholder volta quando o foco sair)
        self.links_text.delete("1.0", "end")
        self.links_text.configure(fg=TEXT)
        self._placeholder_on = False
        self._renumber()
        self._refresh_overall()
        self._refresh_buttons()
        if added:
            self._set_status(f"{added} link(s) adicionado(s) à fila.")
        else:
            self._set_status("Esses links já estão na fila.")

    # ---------------------------------------------------------------- pasta
    def _choose_dir(self):
        initial = self.dest_var.get().strip() or self._dest_default
        if not os.path.isdir(initial):
            initial = str(ROOT)
        chosen = filedialog.askdirectory(parent=self, initialdir=initial,
                                         title="Escolher pasta de destino")
        if chosen:
            self.dest_var.set(os.path.normpath(chosen))

    def open_folder(self):
        dest = os.path.abspath(os.path.expandvars(os.path.expanduser(
            self.dest_var.get().strip().strip('"') or self._dest_default)))
        try:
            os.makedirs(dest, exist_ok=True)
            os.startfile(dest)
        except OSError as e:
            self._set_status(f"Não consegui abrir a pasta: {e}")

    # ---------------------------------------------------------------- fila UI
    def _find(self, jid):
        for j in self._jobs:
            if j["id"] == jid:
                return j
        return None

    def _renumber(self):
        with self._lock:
            for i, j in enumerate(self._jobs, 1):
                if self.tree.exists(str(j["id"])):
                    self.tree.set(str(j["id"]), "num", str(i))
            n = len(self._jobs)
        self.count_lbl.config(text="1 item" if n == 1 else f"{n} itens")

    def remove_selected(self):
        sel = self.tree.selection()
        if not sel:
            self._set_status("Selecione um item da fila para remover.")
            return
        jid = int(sel[0])
        with self._lock:
            job = self._find(jid)
            if job is None:
                return
            if job["status"] == "active":
                self._set_status("Não é possível remover um item em andamento.")
                return
            self._jobs.remove(job)
            if self.tree.exists(str(jid)):
                self.tree.delete(str(jid))
        self._renumber()
        self._refresh_overall()
        self._refresh_buttons()
        self._set_status("Item removido da fila.")

    def clear_done(self):
        with self._lock:
            remove = [j for j in self._jobs if j["status"] in ("done", "error", "cancelled")]
            if not remove:
                self._set_status("Não há itens concluídos, com erro ou cancelados para limpar.")
                return
            for j in remove:
                self._jobs.remove(j)
                if self.tree.exists(str(j["id"])):
                    self.tree.delete(str(j["id"]))
        self._renumber()
        self._refresh_overall()
        self._refresh_buttons()
        self._set_status(f"{len(remove)} item(ns) removido(s) da fila.")

    def _on_select(self, _event=None):
        sel = self.tree.selection()
        if not sel:
            return
        job = self._find(int(sel[0]))
        if job is None:
            return
        if job["status"] == "error":
            self._show_log(True)
            self._set_status(f"Erro: {job['error'][:400]}")
        elif job["status"] == "done":
            self._set_status(f"Concluído: {job['title']}")
        elif job["status"] == "active":
            self._set_status(job["msg"] or job["title"])
        else:
            self._set_status(job["title"])

    def _refresh_buttons(self):
        running = self._worker is not None and self._worker.is_alive()
        self.btn_start.config(state="disabled" if running else "normal")
        self.btn_cancel.config(state="normal" if running else "disabled")
        has_any = bool(self._jobs)
        has_finished = any(j["status"] in ("done", "error", "cancelled") for j in self._jobs)
        self.btn_remove.config(state="normal" if has_any else "disabled")
        self.btn_clear.config(state="normal" if has_finished else "disabled")

    def _refresh_overall(self):
        if not self._jobs:
            self.overall["value"] = 0
            return
        total = 0.0
        for j in self._jobs:
            if j["status"] == "done":
                total += 100.0
            else:
                total += float(j.get("pct") or 0.0)
        self.overall["value"] = max(0.0, min(100.0, total / len(self._jobs)))

    def _set_status(self, text):
        self.status_var.set(text)

    # ------------------------------------------------------------------ log
    def _toggle_log(self, _event=None):
        self._show_log(not self._log_visible)

    def _show_log(self, visible):
        self._log_visible = bool(visible)
        if self._log_visible:
            self.log_wrap.grid()
            self.log_toggle.config(text="▾  Detalhes técnicos")
        else:
            self.log_wrap.grid_remove()
            self.log_toggle.config(text="▸  Detalhes técnicos")

    def _log(self, msg):
        text = strip_ansi(msg)
        self.log_text.configure(state="normal")
        self.log_text.insert("end", text + "\n")
        try:
            lines = int(self.log_text.index("end-1c").split(".")[0])
            if lines > 500:
                self.log_text.delete("1.0", f"{lines - 400}.0")
        except tk.TclError:
            pass
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    # ------------------------------------------------------------- downloads
    def start_downloads(self):
        if self._worker is not None and self._worker.is_alive():
            return
        with self._lock:
            pending = [j for j in self._jobs if j["status"] == "pending"]
        if not pending:
            self._set_status("Não há nada pendente na fila. Adicione um link primeiro.")
            return
        dest = self.dest_var.get().strip().strip('"')
        if not dest:
            self._set_status("Escolha uma pasta de destino.")
            return
        dest = os.path.abspath(os.path.expandvars(os.path.expanduser(dest)))
        try:
            os.makedirs(dest, exist_ok=True)
        except OSError as e:
            self._set_status(f"Não consegui criar a pasta de destino: {e}")
            return
        self.dest_var.set(dest)
        if not (FFMPEG_DIR / "ffmpeg.exe").exists() and not shutil.which("ffmpeg"):
            self._set_status("ffmpeg não encontrado em tools\\ffmpeg. Reinstale o aplicativo.")
            return

        settings = {
            "dest": dest,
            "quality": self.quality_var.get().split()[0],
            "playlist": bool(self.playlist_var.get()),
            "embed": bool(self.embed_var.get()),
            "cookies": dict(COOKIE_OPTIONS).get(self.cookies_var.get()),
        }
        self._cancel.clear()
        self._worker = threading.Thread(target=self._run_worker, args=(settings,), daemon=True)
        self._worker.start()
        self._refresh_buttons()
        self._set_status("Iniciando downloads…")
        self._log(f"— Início {time.strftime('%H:%M:%S')} — {len(pending)} item(ns) — {dest}")

    def cancel_downloads(self):
        if self._worker is not None and self._worker.is_alive():
            self._cancel.set()
            self.btn_cancel.config(state="disabled")
            self._set_status("Cancelando… aguarde o item atual terminar.")

    def _emit(self, ev):
        self._events.put(ev)

    def _run_worker(self, settings):
        try:
            while not self._cancel.is_set():
                with self._lock:
                    job = next((j for j in self._jobs if j["status"] == "pending"), None)
                    if job is None:
                        break
                    job["status"] = "active"
                    job["msg"] = "Obtendo informações…"
                    job["pct"] = 0.0
                    jid, url = job["id"], job["url"]
                self._emit(("state", jid, "active", "Obtendo informações…"))
                try:
                    if not settings["playlist"] and not is_single_video_url(url):
                        raise RuntimeError(
                            "Este link parece ser de uma playlist ou canal. "
                            "Marque “Baixar playlist completa” e clique em Iniciar downloads novamente."
                        )
                    self._download_one(jid, url, settings)
                    if self._cancel.is_set():
                        raise DownloadCancelled("Cancelado pelo usuário")
                    self._emit(("state", jid, "done", "Concluído"))
                except DownloadCancelled:
                    self._emit(("state", jid, "cancelled", "Cancelado"))
                    self._emit(("log", "Download cancelado pelo usuário."))
                except Exception as e:  # noqa: BLE001 - erro do yt-dlp/ffmpeg vai para a UI
                    msg = strip_ansi(str(e)).strip() or e.__class__.__name__
                    self._emit(("state", jid, "error", msg))
                    self._emit(("log", f"[erro] {msg}"))
        except Exception as e:  # noqa: BLE001 - nunca deixar a thread morrer em silêncio
            self._emit(("log", "[erro inesperado] " + strip_ansi(str(e))))
            self._emit(("log", traceback.format_exc()))
        finally:
            if self._cancel.is_set():
                with self._lock:
                    for j in self._jobs:
                        if j["status"] == "pending":
                            j["status"] = "cancelled"
                            self._emit(("state", j["id"], "cancelled", "Cancelado"))
            self._emit(("finished",))

    def _download_one(self, jid, url, settings):
        emit = self._emit
        last = {"t": 0.0, "title": None, "status": None}

        def on_progress(d):
            if self._cancel.is_set():
                raise DownloadCancelled("Cancelado pelo usuário")
            status = d.get("status")
            if status not in ("downloading", "finished"):
                return
            info = d.get("info_dict") or {}
            title = info.get("title") or info.get("id") or url
            if title != last["title"]:
                last["title"] = title
                emit(("title", jid, str(title)))
            downloaded = d.get("downloaded_bytes") or 0
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            idx = info.get("playlist_index")
            count = info.get("playlist_count") or info.get("n_entries")
            frac = (downloaded / total) if total else None
            pct = None
            if frac is not None:
                frac = min(max(frac, 0.0), 1.0)
                if idx and count and count > 1:
                    pct = ((idx - 1) + frac) / count * 100.0
                else:
                    pct = frac * 100.0
            if status == "finished":
                label = "Convertendo para MP3…"
            else:
                label = "Baixando…"
            speed = d.get("speed") or 0
            eta = d.get("eta")
            detail = ""
            if idx and count:
                detail += f"[{idx}/{count}]  "
            if total:
                detail += f"{fmt_bytes(downloaded)} / {fmt_bytes(total)}"
            else:
                detail += fmt_bytes(downloaded)
            if speed:
                detail += f"  •  {fmt_bytes(speed)}/s"
            if eta:
                detail += f"  •  restam {fmt_eta(eta)}"
            if status == "finished":
                detail += "  •  finalizando o áudio"
            detail = f"{title}  —  {detail}"
            now = time.monotonic()
            if label == last["status"] and (now - last["t"]) < 0.12:
                return
            last["t"] = now
            last["status"] = label
            emit(("progress", jid, pct, label, detail))

        def pp_label(name):
            if "ExtractAudio" in name:
                return "Convertendo para MP3…"
            if "Metadata" in name:
                return "Inserindo tags…"
            if "Thumbnail" in name:
                return "Inserindo capa…"
            if "MoveFiles" in name:
                return None
            return "Processando…"

        def on_postprocess(d):
            if d.get("status") not in ("started", "processing"):
                return
            name = str(d.get("postprocessor") or d.get("postprocessor_name") or "")
            label = pp_label(name)
            if label and label != last["status"]:
                last["status"] = label
                emit(("progress", jid, None, label, label))

        opts = build_ydl_opts(
            settings["dest"], quality=settings["quality"], playlist=settings["playlist"],
            embed=settings["embed"], cookies=settings["cookies"],
            progress_hooks=[on_progress], postprocessor_hooks=[on_postprocess],
            logger=YdlLogger(emit),
        )
        with yt_dlp.YoutubeDL(opts) as ydl:
            ydl.download([url])

    # ---------------------------------------------------------------- eventos
    def _poll(self):
        try:
            while True:
                self._handle(self._events.get_nowait())
        except queue.Empty:
            pass
        if not self._closing:
            self.after(80, self._poll)

    def _handle(self, ev):
        kind = ev[0]
        if kind == "log":
            self._log(ev[1])
            return
        if kind == "finished":
            self._on_worker_finished()
            return
        if kind == "update_done":
            self._on_update_done(ev[1], ev[2])
            return

        jid = ev[1]
        job = self._find(jid)
        if job is None:
            return
        iid = str(jid)
        if kind == "title":
            job["title"] = ev[2]
            if self.tree.exists(iid):
                self.tree.set(iid, "title", ev[2])
        elif kind == "progress":
            _, _jid, pct, status, detail = ev
            job["status"] = "active"
            job["msg"] = detail
            if pct is not None:
                job["pct"] = pct
                if self.tree.exists(iid):
                    self.tree.set(iid, "pct", f"{pct:.0f}%")
            if self.tree.exists(iid):
                self.tree.set(iid, "status", status)
                self.tree.item(iid, tags=("active",))
            self._set_status(detail)
            self._refresh_overall()
        elif kind == "state":
            _, _jid, state, text = ev
            job["status"] = state
            if state == "done":
                job["pct"] = 100.0
                job["msg"] = "Concluído"
                label, pct_txt, tag = "Concluído", "100%", "done"
            elif state == "active":
                job["msg"] = text
                label, pct_txt, tag = text, None, "active"
            elif state == "error":
                job["error"] = text
                job["msg"] = text
                label, pct_txt, tag = "Erro", None, "error"
            else:  # cancelled
                job["msg"] = text
                label, pct_txt, tag = text, "—", "cancelled"
            if self.tree.exists(iid):
                self.tree.set(iid, "status", label)
                if pct_txt is not None:
                    self.tree.set(iid, "pct", pct_txt)
                self.tree.item(iid, tags=(tag,))
            if state == "error":
                self._set_status(f"Erro: {text[:400]}")
            elif state == "active":
                self._set_status(text)
            self._refresh_overall()
            self._refresh_buttons()

    def _on_worker_finished(self):
        self._worker = None
        done = sum(1 for j in self._jobs if j["status"] == "done")
        errs = sum(1 for j in self._jobs if j["status"] == "error")
        canc = sum(1 for j in self._jobs if j["status"] == "cancelled")
        parts = [f"{done} concluído(s)"]
        if errs:
            parts.append(f"{errs} com erro")
        if canc:
            parts.append(f"{canc} cancelado(s)")
        summary = ", ".join(parts)
        if errs:
            self._set_status(f"Pronto: {summary}. Selecione um item com erro para ver o motivo.")
        elif canc:
            self._set_status(f"Pronto: {summary}.")
        else:
            self._set_status(f"Pronto: {summary}. Os MP3 estão em: {self.dest_var.get()}")
        self._refresh_overall()
        self._refresh_buttons()
        self._log(f"— Fim {time.strftime('%H:%M:%S')} — {summary}")

    # --------------------------------------------------------------- update
    def _update_ytdlp(self):
        if self._updating:
            return
        self._updating = True
        self.btn_update.config(text="Atualizando…", state="disabled")
        self._show_log(True)
        self._log("Atualizando yt-dlp com pip (isso pode levar alguns segundos)…")
        self._set_status("Atualizando yt-dlp…")
        threading.Thread(target=self._do_update, daemon=True).start()

    def _do_update(self):
        tmp = ROOT / "_tmp"
        try:
            tmp.mkdir(exist_ok=True)
        except OSError:
            pass
        env = os.environ.copy()
        env.update(TMP=str(tmp), TEMP=str(tmp), TMPDIR=str(tmp))
        cmd = [sys.executable, "-m", "pip", "install", "--upgrade", "--no-cache-dir",
               "--target", str(VENDOR), "yt-dlp"]
        try:
            p = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=300,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            out = strip_ansi(((p.stdout or "") + "\n" + (p.stderr or ""))).strip()
            self._emit(("update_done", p.returncode == 0, out[-1200:]))
        except Exception as e:  # noqa: BLE001
            self._emit(("update_done", False, str(e)))

    def _on_update_done(self, ok, out):
        self._updating = False
        try:
            self.btn_update.config(text="Atualizar yt-dlp", state="normal")
        except tk.TclError:
            return
        if out:
            self._log(out)
        if ok:
            self._set_status("yt-dlp atualizado. Feche e abra o aplicativo para usar a nova versão.")
            messagebox.showinfo("yt-dlp", "yt-dlp atualizado com sucesso!\n\n"
                                          "Feche e abra o aplicativo para usar a nova versão.",
                                parent=self)
        else:
            self._set_status("Não consegui atualizar o yt-dlp. Veja os Detalhes técnicos.")
            messagebox.showwarning("yt-dlp", "Não consegui atualizar o yt-dlp agora.\n\n"
                                             "Verifique sua conexão e tente novamente.", parent=self)

    # --------------------------------------------------------------- fechar
    def _on_close(self):
        if self._worker is not None and self._worker.is_alive():
            if not messagebox.askyesno(APP_NAME, "Há downloads em andamento. Sair mesmo assim?",
                                       parent=self):
                return
            self._cancel.set()
        self._closing = True
        self.destroy()


def main():
    try:
        app = App()
        app.mainloop()
    except Exception:  # noqa: BLE001
        try:
            (ROOT / "erro.log").write_text(traceback.format_exc(), encoding="utf-8")
        except OSError:
            pass
        raise


if __name__ == "__main__":
    main()
