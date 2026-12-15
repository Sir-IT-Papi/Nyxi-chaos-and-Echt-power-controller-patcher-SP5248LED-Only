"""Desktop app (Tkinter + Sun Valley theme when available)."""
import datetime
import json
import os
import queue
import sys
import tempfile
import threading
import time
import tkinter as tk
from tkinter import colorchooser, filedialog, messagebox, ttk

from . import __version__, devices, features as F, fw, ringfx, runner

try:
    import sv_ttk
except ImportError:            # still works with the built-in theme
    sv_ttk = None

IS_LINUX = sys.platform.startswith("linux")
MODE_LABELS = {"xbox": "Xbox (XInput)", "switch": "Switch (Pro Controller)", "generic": "Generic (DInput)"}
PS4_LABEL = "PS4 (DualShock 4)"      # shown for the generic mode when PS4 mode is ticked
MODE_BY_NUMBER = {1: "Generic", 2: "Xbox", 6: "Switch"}
FX_LABELS = {"static": "Static", "cycle": "Colour cycle", "puke": "Rainbow puke", "rainbow": "Rainbow",
             "rainbow_spin": "Rainbow spin", "breathe": "Breathe", "strobe": "Strobe", "spin": "Spin",
             "twinkle": "Twinkle", "fire": "Fire", "heartbeat": "Heartbeat", "comet": "Comet",
             "confetti": "Confetti"}
FX_HINTS = {
    "static": "Each LED shows colour 1.",
    "cycle": "Each LED steps through its own colours (set how many below), all LEDs in step. Example: "
             "LEDs 1-2 purple then blue, LEDs 3-4 red then green.",
    "puke": "Every LED starts at its own colour and wanders through the whole spectrum at its own speed "
            "and direction, changing its mind now and then. Ignores the colours.",
    "rainbow": "The whole ring goes through the spectrum together. Ignores the colours.",
    "rainbow_spin": "A rainbow turning round the ring. Ignores the colours.",
    "breathe": "Each LED's colour 1 fades in and out.",
    "strobe": "Short flashes of colour 1.",
    "spin": "The four colour-1s move round the ring, one LED per step.",
    "twinkle": "Colour 1 with white sparkles popping up at random.",
    "fire": "Colour 1 flickering like a candle; warm colours (red, orange) look best.",
    "heartbeat": "Two beats, then a pause, in colour 1.",
    "comet": "A bright head with a fading tail runs round the ring, in each LED's colour 1.",
    "confetti": "Every step each LED gets a new random colour. Ignores the colours.",
}
FX_KEYS = {v: k for k, v in FX_LABELS.items()}
SPEED_LABELS = {"very_slow": "very slow", "slow": "slow", "medium": "medium", "fast": "fast", "very_fast": "very fast"}
SPEED_KEYS = {v: k for k, v in SPEED_LABELS.items()}
FX_USES = {"cycle": "all", "puke": "none", "rainbow": "none", "rainbow_spin": "none", "confetti": "none"}
BLINK_LABELS = {"pulse": "Soft pulse (1 s)", "slow_pulse": "Soft pulse (2 s)", "fast": "Fast blink",
                "slow": "Slow blink", "solid": "Solid"}
BLINK_KEYS = {v: k for k, v in BLINK_LABELS.items()}
PROFILE_LABELS = {"xbox": "Xbox", "switch": "Switch", "generic": "Generic"}
NOT_USED = "Not used"
ACCENT = "#57c8ff"



RATE_LABELS = {200: "200 Hz (default)", 100: "100 Hz (busy Bluetooth links)"}
LIGHTBAR_LABELS = {"follow": "follows ring brightness", "full": "full brightness", "half": "half brightness",
                   "quarter": "quarter brightness", "off": "off (keep ring colours)"}
IDLE_LABELS = {"stock": "after 5 minutes (stock)", "10": "after 10 minutes", "15": "after 15 minutes",
               "30": "after 30 minutes", "60": "after 1 hour", "never": "never"}

class Swatch(tk.Frame):
    """Clickable colour square."""

    def __init__(self, parent, get, set_, size=30, on_change=None):
        super().__init__(parent, width=size, height=size, bd=0, highlightthickness=2,
                         highlightbackground="#555", cursor="hand2")
        self.get, self.set_, self.on_change = get, set_, on_change
        self.bind("<Button-1>", self.pick)
        self.refresh()

    def refresh(self):
        self.config(bg="#" + self.get())

    def pick(self, _e=None):
        res = colorchooser.askcolor(color="#" + self.get(), parent=self)
        if res and res[1]:
            self.set_(res[1].lstrip("#").lower())
            self.refresh()
            if self.on_change:
                self.on_change()


class RingPreview(tk.Canvas):
    """Four LED dots in a row, recoloured by show(12 RGB values)."""

    def __init__(self, parent, size=12, gap=None):
        gap = gap if gap is not None else size // 2
        bg = ttk.Style().lookup("TFrame", "background") or "#1c1c1c"
        super().__init__(parent, width=4 * size + 5 * gap, height=size + 2 * gap, highlightthickness=0, bd=0,
                         background=bg)
        self.dots = [self.create_oval(gap + i * (size + gap), gap, gap + i * (size + gap) + size, gap + size,
                                      fill="#000000", outline="#555") for i in range(4)]

    def show(self, fr):
        for i, d in enumerate(self.dots):
            self.itemconfig(d, fill="#%02x%02x%02x" % tuple(fr[3 * i:3 * i + 3]))


class PresetEditor(tk.Toplevel):
    """Everything about one custom preset: colours per LED, effect, speed, smooth fading, preview."""

    def __new__(cls, app, k):
        if k in app.editors:                        # one window per preset
            app.editors[k].lift()
            return app.editors[k]
        return super().__new__(cls)

    def __init__(self, app, k):
        if k in app.editors:
            return
        super().__init__(app.root)
        self.app, self.k = app, k
        app.editors[k] = self
        self.title(f"Preset {k + 1}")
        self.protocol("WM_DELETE_WINDOW", self.close)
        body = ttk.Frame(self, padding=16)
        body.pack(fill="both", expand=True)
        top = ttk.Frame(body)
        top.pack(fill="x")
        ttk.Label(top, text="Effect").grid(row=0, column=0, sticky="w")
        self.fx_var = tk.StringVar()
        cb = ttk.Combobox(top, textvariable=self.fx_var, values=list(FX_LABELS.values()), state="readonly", width=20)
        cb.grid(row=0, column=1, sticky="w", padx=8, pady=3)
        cb.bind("<<ComboboxSelected>>", lambda e: self._set("effect", FX_KEYS[self.fx_var.get()]))
        ttk.Label(top, text="Speed").grid(row=1, column=0, sticky="w")
        self.speed_var = tk.StringVar()
        cb = ttk.Combobox(top, textvariable=self.speed_var, values=list(SPEED_LABELS.values()), state="readonly",
                          width=12)
        cb.grid(row=1, column=1, sticky="w", padx=8, pady=3)
        cb.bind("<<ComboboxSelected>>", lambda e: self._set("speed", SPEED_KEYS[self.speed_var.get()]))
        self.smooth_var = tk.BooleanVar()
        self.smooth_cb = ttk.Checkbutton(top, text="Smooth (fade between steps)", variable=self.smooth_var,
                                         command=lambda: self._set("smooth", self.smooth_var.get()))
        self.smooth_cb.grid(row=2, column=1, sticky="w", padx=8, pady=3)
        ttk.Label(top, text="Colours per LED").grid(row=3, column=0, sticky="w")
        self.count_var = tk.StringVar()
        self.count_sb = ttk.Spinbox(top, from_=1, to=4, width=4, textvariable=self.count_var, state="readonly",
                                    command=lambda: self._set("count", int(self.count_var.get())))
        self.count_sb.grid(row=3, column=1, sticky="w", padx=8, pady=3)
        self.hint = ttk.Label(body, style="Hint.TLabel", wraplength=520, justify="left")
        self.hint.pack(anchor="w", pady=(8, 8))

        grid = ttk.Frame(body)
        grid.pack(anchor="w")
        self.col_heads = []
        for c in range(4):
            h = ttk.Label(grid, text=f"Colour {c + 1}", style="Sub.TLabel")
            h.grid(row=0, column=1 + c, padx=6)
            self.col_heads.append(h)
        self.cells = []
        for l in range(4):
            ttk.Label(grid, text=f"LED {l + 1}").grid(row=1 + l, column=0, sticky="w", padx=(0, 8), pady=3)
            row = []
            for c in range(4):
                if c == 0:
                    get = lambda l=l: self.app.cfg["preset_leds"]["leds"][self.k][l]
                    put = lambda v, l=l: self._colour(l, 0, v)
                else:
                    get = lambda l=l, c=c: self.app.cfg["preset_leds"]["extra"][self.k][l][c - 1]
                    put = lambda v, l=l, c=c: self._colour(l, c, v)
                sw = Swatch(grid, get, put, size=30)
                sw.grid(row=1 + l, column=1 + c, padx=6, pady=3)
                row.append(sw)
            self.cells.append(row)
        btns = ttk.Frame(body)
        btns.pack(anchor="w", pady=(10, 0))
        ttk.Button(btns, text="All LEDs like LED 1", command=self._all_like_1).pack(side="left")
        ttk.Button(btns, text="Halves: LED 2 like 1, LED 4 like 3", command=self._halves).pack(side="left", padx=8)
        ttk.Button(btns, text="Colour 1 from preset colour", command=self._from_palette).pack(side="left")
        pv = ttk.Frame(body)
        pv.pack(anchor="w", pady=(14, 0))
        ttk.Label(pv, text="Preview").pack(side="left", padx=(0, 12))
        self.preview = RingPreview(pv, size=34, gap=14)
        self.preview.pack(side="left")
        ttk.Button(body, text="Close", command=self.close).pack(anchor="e", pady=(14, 0))
        app._recolor(self)
        self.refresh()

    def _set(self, key, value):
        """Change one setting of this preset (key "enabled" just ticks it after a colour change)."""
        pl = self.app.cfg["preset_leds"]
        pl[key][self.k] = value
        pl["enabled"][self.k] = True
        self.app.pl_vars[self.k].set(True)
        self.app.fx_sims[self.k] = ringfx.FxState()     # start the preview afresh
        self.app._pl_changed()

    def _colour(self, l, c, v):
        pl = self.app.cfg["preset_leds"]
        if c == 0:
            pl["leds"][self.k][l] = v
        else:
            pl["extra"][self.k][l][c - 1] = v
        self._set("enabled", True)

    def _all_like_1(self):
        pl = self.app.cfg["preset_leds"]
        for l in range(1, 4):
            pl["leds"][self.k][l] = pl["leds"][self.k][0]
            pl["extra"][self.k][l] = list(pl["extra"][self.k][0])
        self._set("enabled", True)

    def _halves(self):
        pl = self.app.cfg["preset_leds"]
        for src, dst in ((0, 1), (2, 3)):
            pl["leds"][self.k][dst] = pl["leds"][self.k][src]
            pl["extra"][self.k][dst] = list(pl["extra"][self.k][src])
        self._set("enabled", True)

    def _from_palette(self):
        self.app.cfg["preset_leds"]["leds"][self.k] = [self.app.cfg["palette"][self.k]] * 4
        self._set("enabled", True)

    def refresh(self):
        pl = self.app.cfg["preset_leds"]
        fx = pl["effect"][self.k]
        self.fx_var.set(FX_LABELS[fx])
        self.speed_var.set(SPEED_LABELS[pl["speed"][self.k]])
        self.smooth_var.set(pl["smooth"][self.k])
        self.count_var.set(str(pl["count"][self.k]))
        self.smooth_cb.config(state="normal" if fx in F.FX_SMOOTH else "disabled")
        self.count_sb.config(state="readonly" if fx == "cycle" else "disabled")
        uses = FX_USES.get(fx, "first")
        shown = pl["count"][self.k] if uses == "all" else 0 if uses == "none" else 1
        self.hint.config(text=FX_HINTS[fx] + (" Speed and colours do not apply." if fx == "static" else ""))
        for c in range(4):
            for l in range(4):
                (self.cells[l][c].grid if c < max(shown, 1) else self.cells[l][c].grid_remove)()
                self.cells[l][c].refresh()
            (self.col_heads[c].grid if c < max(shown, 1) else self.col_heads[c].grid_remove)()

    def close(self):
        self.app.editors.pop(self.k, None)
        self.destroy()


class App:
    def __init__(self, root):
        self.root = root
        root.title("NYXI Chaos Tool")
        root.geometry("1080x930")
        root.minsize(940, 800)
        self.cfg = F.default_config("chaos")
        self.source = self.code = self.built = None
        self.busy = False
        self.q = queue.Queue()
        self.dark = True
        self._styles()
        self._build_ui()
        self._recolor()
        self._load_cfg_into_ui()
        self._lock_mods()
        self.show_page("start")
        root.after(100, self._drain)
        self.log(f"Started {datetime.datetime.now():%Y-%m-%d %H:%M}, version {__version__}.")
        root.after(300, self._offer_newest)

    def _offer_newest(self):
        newest = self.newest_firmware()
        last = self._app_state().get("last_source")
        if last and os.path.exists(last) and (not newest or os.path.getmtime(last) > os.path.getmtime(newest)):
            newest = last
        if not newest:
            return
        when = datetime.datetime.fromtimestamp(os.path.getmtime(newest)).strftime("%Y-%m-%d %H:%M")
        kind = {"backup": "backup", "package": "firmware build", "updater": "updater"}.get(
            self.firmware_kind(newest), "file")
        if messagebox.askyesno("Open firmware", f"Open your latest {kind}?\n\n{os.path.basename(newest)}\n"
                               f"({when}, in {os.path.dirname(newest)})"):
            self.work("Opening firmware source", lambda: self.load_source(newest))

    # ------------------------------------------------------------ remembered state
    @staticmethod
    def _state_path():
        base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
        if sys.platform == "win32":
            base = os.environ.get("APPDATA", base)
        return os.path.join(base, "nyxi-tool", "app.json")

    def _app_state(self):
        try:
            with open(self._state_path()) as fh:
                return json.load(fh)
        except (OSError, ValueError):
            return {}

    def _remember(self, **kv):
        st = self._app_state()
        st.update(kv)
        try:
            os.makedirs(os.path.dirname(self._state_path()), exist_ok=True)
            with open(self._state_path(), "w") as fh:
                json.dump(st, fh, indent=1)
        except OSError:
            pass

    @staticmethod
    def app_dir():
        """The folder the app lives in; builds and backups are kept there."""
        if os.environ.get("APPIMAGE"):
            d = os.path.dirname(os.environ["APPIMAGE"])
        elif getattr(sys, "frozen", False):
            d = os.path.dirname(sys.executable)
        else:
            d = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        if not os.access(d, os.W_OK):
            d = os.path.join(os.path.expanduser("~"), "NYXI Chaos Tool")
            os.makedirs(d, exist_ok=True)
        return d

    @staticmethod
    def firmware_kind(path):
        """'backup', 'package' or 'updater' for files this app can open, else None (cheap check)."""
        try:
            size = os.path.getsize(path)
            with open(path, "rb") as fh:
                head = fh.read(4)
                if size == fw.FLASH_SIZE and head != b"FOT\x00":
                    return "backup"
                if head == b"FOT\x00":
                    return "package"
                if head[:2] == b"MZ" and size < 8 * 1024 * 1024:
                    fh.seek(0)
                    return "updater" if b"FOT\x00" in fh.read() else None
        except OSError:
            pass
        return None

    def newest_firmware(self):
        d = self.app_dir()
        found = []
        for n in os.listdir(d):
            path = os.path.join(d, n)
            if n.lower().endswith((".bin", ".exe")) and os.path.isfile(path) and \
                    os.path.abspath(path) != os.path.abspath(sys.executable) and self.firmware_kind(path):
                found.append((os.path.getmtime(path), path))
        return max(found)[1] if found else None

    MODS = ("modes", "features", "lights", "build")

    def _lock_mods(self):
        for k in self.MODS:
            self.nav[k].config(state="normal" if self.source else "disabled")

    # ------------------------------------------------------------ look
    def _styles(self):
        if sv_ttk:
            sv_ttk.set_theme("dark" if self.dark else "light")
        else:
            ttk.Style().theme_use("clam")
        self._custom_styles()
        self.root.after(150, self._custom_styles)       # the theme finishes loading after idle

    def _custom_styles(self):
        s = ttk.Style()
        dim = "#9aa4ad" if self.dark else "#5b6570"
        s.configure("Title.TLabel", font=("TkDefaultFont", 18, "bold"))
        for name in ("Sub.TLabel", "Hint.TLabel"):
            s.configure(name, foreground=dim)
            s.map(name, foreground=[("!disabled", dim)])
        s.configure("Brand.TLabel", font=("TkDefaultFont", 14, "bold"))
        s.configure("Section.TLabel", font=("TkDefaultFont", 8, "bold"))
        s.configure("Nav.TButton", anchor="w", padding=(14, 9))
        s.configure("NavOn.TButton", anchor="w", padding=(14, 9))
        s.configure("Accent.TButton", anchor="w")
        s.configure("Good.TLabel", foreground="#6fd46f")
        s.configure("Bad.TLabel", foreground="#ff7b72")

    def _recolor(self, w=None):
        """sv-ttk ignores label colours set through styles, so set them on each label."""
        colors = {"Sub.TLabel": "#9aa4ad" if self.dark else "#5b6570",
                  "Section.TLabel": "#57c8ff" if self.dark else "#0a6fb8",
                  "Hint.TLabel": "#9aa4ad" if self.dark else "#5b6570",
                  "Bad.TLabel": "#ff7b72" if self.dark else "#c62828",
                  "Good.TLabel": "#6fd46f" if self.dark else "#2e7d32"}
        w = w or self.root
        for child in w.winfo_children():
            if isinstance(child, ttk.Label):
                c = colors.get(str(child.cget("style")))
                if c:
                    child.configure(foreground=c)
            self._recolor(child)

    def toggle_theme(self):
        if sv_ttk:
            self.dark = not self.dark
            self._styles()
            self._recolor()
            bg, fg = ("#1c1c1c", "#d8dee4") if self.dark else ("#fafafa", "#1f2328")
            self.logbox.config(bg=bg, fg=fg)
            pbg = ttk.Style().lookup("TFrame", "background") or bg
            for pv in self.pl_prev + [ed.preview for ed in self.editors.values()]:
                pv.config(background=pbg)

    # ------------------------------------------------------------ layout
    def _build_ui(self):
        r = self.root
        outer = ttk.Frame(r)
        outer.pack(fill="both", expand=True)

        side = ttk.Frame(outer, padding=(12, 16))
        side.pack(side="left", fill="y")
        ttk.Label(side, text="NYXI Chaos Tool", style="Brand.TLabel").pack(anchor="w")
        ttk.Label(side, text=f"version {__version__}", style="Sub.TLabel").pack(anchor="w", pady=(0, 4))
        self.nav = {}
        for section, items in (("START", (("start", "Get started"),)),
                               ("FIRMWARE MODS", (("modes", "Modes and names"), ("features", "New features / fixes"),
                                                  ("lights", "Lights"), ("build", "Build and flash"))),
                               ("RECOVERY", (("recovery", "Backup and recovery"),))):
            ttk.Label(side, text=section, style="Section.TLabel").pack(anchor="w", pady=(12, 4))
            for key, label in items:
                b = ttk.Button(side, text=label, style="Nav.TButton", command=lambda k=key: self.show_page(k))
                b.pack(fill="x", pady=2)
                self.nav[key] = b
        ttk.Separator(side).pack(fill="x", pady=14)
        ttk.Label(side, text="Firmware source", style="Sub.TLabel").pack(anchor="w")
        self.src_var = tk.StringVar(value="none opened")
        ttk.Label(side, textvariable=self.src_var, wraplength=190).pack(anchor="w", pady=(2, 6))
        ttk.Button(side, text="Open firmware…", command=self.open_source).pack(fill="x")
        ttk.Label(side, text="Controller", style="Sub.TLabel").pack(anchor="w", pady=(14, 0))
        self.target_var = tk.StringVar(value="chaos")
        ttk.Radiobutton(side, text="NYXI Chaos", value="chaos", variable=self.target_var,
                        command=self.on_target).pack(anchor="w")
        ttk.Radiobutton(side, text="ECHTPower Pro", value="ech", variable=self.target_var,
                        command=self.on_target).pack(anchor="w")
        vf = ttk.Frame(side)
        vf.pack(anchor="w", pady=(10, 0))
        ttk.Label(vf, text="Version").pack(side="left")
        self.ver_var = tk.StringVar()
        ttk.Entry(vf, textvariable=self.ver_var, width=6).pack(side="left", padx=6)
        bottom = ttk.Frame(side)
        bottom.pack(side="bottom", fill="x")
        ttk.Label(bottom, text="Plugged in now", style="Sub.TLabel").pack(anchor="w", pady=(14, 0))
        self.dev_text = tk.StringVar(value="…")
        ttk.Label(bottom, textvariable=self.dev_text, wraplength=190).pack(anchor="w", pady=(0, 10))
        ttk.Button(bottom, text="Load settings…", command=self.load_settings).pack(fill="x", pady=2)
        ttk.Button(bottom, text="Save settings…", command=self.save_settings).pack(fill="x", pady=2)
        if sv_ttk:
            ttk.Button(bottom, text="Light / dark", command=self.toggle_theme).pack(fill="x", pady=2)

        main = ttk.Frame(outer)
        main.pack(side="left", fill="both", expand=True)
        self.pages_holder = ttk.Frame(main, padding=(18, 14))
        self.pages_holder.pack(fill="both", expand=True)
        self.pages = {}
        for key, builder in (("start", self._page_start), ("modes", self._page_modes),
                             ("features", self._page_features), ("lights", self._page_lights),
                             ("build", self._page_build), ("recovery", self._page_recovery)):
            f = ttk.Frame(self.pages_holder)
            builder(f)
            self.pages[key] = f

        # fold-away log
        logbar = ttk.Frame(main, padding=(18, 0, 18, 6))
        logbar.pack(fill="x")
        self.log_shown = True
        self.log_btn = ttk.Button(logbar, text="Hide log", command=self.toggle_log)
        self.log_btn.pack(side="left")
        self.status_var = tk.StringVar(value="Ready")
        ttk.Label(logbar, textvariable=self.status_var, style="Sub.TLabel").pack(side="left", padx=10)
        ttk.Button(logbar, text="Save log…", command=self.save_log).pack(side="right")
        ttk.Button(logbar, text="Clear", command=self.clear_log).pack(side="right", padx=6)
        self.logframe = ttk.Frame(main, padding=(18, 0, 18, 14))
        self.logframe.pack(fill="both")
        self.logbox = tk.Text(self.logframe, height=9, wrap="word", state="disabled", relief="flat", bd=0,
                              font=("TkFixedFont", 9), bg="#1c1c1c", fg="#d8dee4", insertbackground="#fff",
                              padx=8, pady=6)
        sb = ttk.Scrollbar(self.logframe, orient="vertical", command=self.logbox.yview)
        self.logbox.config(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.logbox.pack(side="left", fill="both", expand=True)

    def page_header(self, f, title, sub):
        ttk.Label(f, text=title, style="Title.TLabel").pack(anchor="w")
        ttk.Label(f, text=sub, style="Sub.TLabel", wraplength=760, justify="left").pack(anchor="w", pady=(2, 12))

    def scroll_area(self, parent):
        """A vertically scrolling frame filling the rest of a page (for pages taller than the window)."""
        outer = ttk.Frame(parent)
        outer.pack(fill="both", expand=True)
        bg = ttk.Style().lookup("TFrame", "background") or None
        canvas = tk.Canvas(outer, highlightthickness=0, borderwidth=0, **({"background": bg} if bg else {}))
        bar = ttk.Scrollbar(outer, orient="vertical", command=canvas.yview)
        inner = ttk.Frame(canvas)
        win = canvas.create_window((0, 0), window=inner, anchor="nw")
        canvas.configure(yscrollcommand=bar.set)
        inner.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure(win, width=e.width))
        canvas.pack(side="left", fill="both", expand=True)
        bar.pack(side="right", fill="y")

        def wheel(e):
            if canvas.yview() != (0.0, 1.0):
                canvas.yview_scroll(-1 if (e.num == 4 or e.delta > 0) else 1, "units")
        for seq in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            outer.bind_all(seq, lambda e: wheel(e) if str(e.widget).startswith(str(outer)) else None, add="+")
        return inner

    def card(self, parent, title, **pack):
        c = ttk.LabelFrame(parent, text=title, padding=(14, 10))
        c.pack(fill="x", pady=(0, 12), **pack)
        return c

    def show_page(self, key):
        if key in self.MODS and not self.source:
            key = "start"
        for k, f in self.pages.items():
            f.pack_forget()
            self.nav[k].config(style="Nav.TButton")
        self.pages[key].pack(fill="both", expand=True)
        self.page_now = key
        if sv_ttk:
            self.nav[key].config(style="Accent.TButton")

    def toggle_log(self):
        if self.log_shown:
            self.logframe.pack_forget()
            self.log_btn.config(text="Show log")
        else:
            self.logframe.pack(fill="both")
            self.log_btn.config(text="Hide log")
        self.log_shown = not self.log_shown

    # ------------------------------------------------------------ pages
    def _page_start(self, f):
        self.page_header(f, "Get started", "First a backup of your controller's own firmware, then your settings "
                         "are built into that firmware. No download needed.")
        st = "normal" if IS_LINUX else "disabled"
        self.step_vars = [tk.StringVar() for _ in range(3)]
        c = self.card(f, "Step 1: recovery mode")
        ttk.Label(c, wraplength=740, justify="left", text=(
            "Turn the controller off, hold L3 and plug it in (update mode), then press the button. The "
            "controller restarts in recovery mode by itself.")).pack(anchor="w")
        row = ttk.Frame(c)
        row.pack(anchor="w", pady=(10, 0))
        self.start_enter_btn = ttk.Button(row, text="Start recovery mode", command=self.rec_enter, state=st)
        self.start_enter_btn.pack(side="left")
        ttk.Label(row, textvariable=self.step_vars[0], style="Sub.TLabel").pack(side="left", padx=12)

        c = self.card(f, "Step 2: back up")
        ttk.Label(c, wraplength=740, justify="left", text=(
            "Saves a full backup of the controller (keep it somewhere safe), makes the controller start "
            "normally again, and opens the backup here.")).pack(anchor="w")
        row = ttk.Frame(c)
        row.pack(anchor="w", pady=(10, 0))
        self.start_dump_btn = ttk.Button(row, text="Back up and restart firmware…", command=self.rec_backup,
                                         state=st)
        self.start_dump_btn.pack(side="left")
        ttk.Label(row, textvariable=self.step_vars[1], style="Sub.TLabel").pack(side="left", padx=12)

        c = self.card(f, "Step 3: your settings, then build and flash")
        ttk.Label(c, wraplength=740, justify="left", text=(
            "The settings already in your firmware are filled in. Change what you like on the Firmware mods "
            "pages, then Build and flash with the controller in update mode.")).pack(anchor="w")
        row = ttk.Frame(c)
        row.pack(anchor="w", pady=(10, 0))
        self.start_go_btn = ttk.Button(row, text="Go to settings", command=lambda: self.show_page("modes"),
                                       state="disabled")
        self.start_go_btn.pack(side="left")
        ttk.Label(row, textvariable=self.step_vars[2], style="Sub.TLabel").pack(side="left", padx=12)

        c = self.card(f, "Already have a backup?")
        row = ttk.Frame(c)
        row.pack(anchor="w")
        ttk.Button(row, text="Open backup or firmware…", command=self.open_source).pack(side="left")
        ttk.Label(c, style="Hint.TLabel", wraplength=740, justify="left", text=(
            "A full backup (.bin, 1 MB) made by this app, or the official ECHTPower updater (.exe).")
                  ).pack(anchor="w", pady=(8, 0))
        if not IS_LINUX:
            ttk.Label(c, text="Steps 1 and 2 are Linux-only for now; on Windows open a backup or the updater.",
                      style="Bad.TLabel").pack(anchor="w", pady=(8, 0))
        self._steps()

    def _steps(self):
        state, _ = devices.mode()
        have = self.source is not None
        self.step_vars[0].set("" if have else ("ready: controller in update mode" if state == devices.UPDATE
                                               else "waiting for the controller in update mode"))
        self.step_vars[1].set("" if have else ("ready: controller in recovery mode" if state == devices.RECOVERY
                                               else "after step 1"))
        self.step_vars[2].set(f"firmware loaded: {self.src_var.get().splitlines()[0]}" if have else "after step 2")
        if IS_LINUX:
            self.start_enter_btn.config(state="normal" if state == devices.UPDATE else "disabled")
            self.start_dump_btn.config(state="normal" if state == devices.RECOVERY else "disabled")
        self.start_go_btn.config(state="normal" if have else "disabled")

    def _page_modes(self, f):
        self.page_header(f, "Modes and names", "Which mode the controller picks when pairing starts, and the "
                         "names it shows. These are written into the firmware when you build.")
        po = self.card(f, "Mode when pairing starts (hold the sync button plus a button)")
        self.ds4_var = tk.BooleanVar()
        ttk.Checkbutton(po, text="PS4 controller in place of Generic (DInput)", variable=self.ds4_var,
                        command=self._ps4_toggled).grid(row=0, column=0, columnspan=4, sticky="w")
        ttk.Label(po, style="Hint.TLabel", wraplength=720, justify="left", text=(
            "Every button set to Generic then starts the controller as a DualShock 4 \"Wireless Controller\": "
            "PlayStation icons, gyro, rumble, battery, and games can colour the ring like a light bar. For PCs, "
            "Steam and Android; PlayStation consoles will not accept it. Pair again after flashing.")
                  ).grid(row=1, column=0, columnspan=4, sticky="w", padx=(26, 0), pady=(0, 10))
        ttk.Label(po, text="Sync alone (3 s)").grid(row=2, column=0, sticky="w", pady=3)
        self.none_var = tk.StringVar()
        self.mode_combos = []
        cb = ttk.Combobox(po, textvariable=self.none_var, state="readonly", width=24)
        cb.grid(row=2, column=1, sticky="w", padx=(10, 30))
        self.mode_combos.append((cb, False))
        self.btn_vars = {}
        for i, (key, label, _b, _m, tested) in enumerate(F.BUTTONS):
            r, c = 3 + i % 6, (i // 6) * 2
            ttk.Label(po, text=f"Sync + {label}" + ("" if tested else "  *")).grid(row=r, column=c, sticky="w",
                                                                                  pady=3)
            v = tk.StringVar()
            cb = ttk.Combobox(po, textvariable=v, state="readonly", width=24)
            cb.grid(row=r, column=c + 1, sticky="w", padx=(10, 30))
            self.mode_combos.append((cb, True))
            self.btn_vars[key] = v
        ttk.Label(po, style="Hint.TLabel", wraplength=720, justify="left", text=(
            "Several buttons can share a mode; if more than one is held, the first in the list wins. "
            "* not yet tried on a controller. L3 is left out: holding it while plugging in opens update mode. "
            "Sync alone: hold it 3 seconds.")
                  ).grid(row=9, column=0, columnspan=4, sticky="w", pady=(8, 0))
        self._mode_values()
        self.mswitch_var = tk.BooleanVar()
        ttk.Checkbutton(po, text="Switch modes without pairing again", variable=self.mswitch_var).grid(
            row=10, column=0, columnspan=4, sticky="w", pady=(12, 0))
        ttk.Label(po, style="Hint.TLabel", wraplength=720, justify="left", text=(
            "Each mode remembers its own paired devices (the mode in use up to 4, the others their last one), "
            "so changing mode no longer forgets them. Sync + Capture + a mode button switches to that mode and "
            "reconnects to its last device; sync + a mode button still pairs. Pair each mode once first.")
                  ).grid(row=11, column=0, columnspan=4, sticky="w", padx=(26, 0))

        nm = self.card(f, "Bluetooth names")
        self.names_var = tk.BooleanVar()
        ttk.Checkbutton(nm, text="Use custom names (Switch mode stays \"Pro Controller\")",
                        variable=self.names_var).grid(row=0, column=0, columnspan=3, sticky="w")
        self.xname_var, self.gname_var = tk.StringVar(), tk.StringVar()
        ttk.Label(nm, text="Xbox mode").grid(row=1, column=0, sticky="w", pady=4)
        ttk.Entry(nm, textvariable=self.xname_var, width=30).grid(row=1, column=1, sticky="w", padx=8)
        ttk.Label(nm, text="Generic mode").grid(row=2, column=0, sticky="w", pady=4)
        self.gname_entry = ttk.Entry(nm, textvariable=self.gname_var, width=30)
        self.gname_entry.grid(row=2, column=1, sticky="w", padx=8)
        self.gname_note = ttk.Label(nm, text="", style="Hint.TLabel")
        self.gname_note.grid(row=2, column=2, sticky="w")

    def _mode_labels(self):
        lab = dict(MODE_LABELS)
        if self.ds4_var.get():
            lab["generic"] = PS4_LABEL
        return lab

    def _mode_values(self):
        lab = list(self._mode_labels().values())
        for cb, with_none in self.mode_combos:
            cb.config(values=([NOT_USED] if with_none else []) + lab)

    def _mode_key(self, label):
        for k, v in MODE_LABELS.items():
            if label in (v, PS4_LABEL if k == "generic" else v):
                return k
        return None

    def _ps4_toggled(self):
        """Relabel Generic as PS4 (or back) everywhere, keeping each button's choice."""
        keys = [self._mode_key(cb.get()) for cb, _ in self.mode_combos]
        self._mode_values()
        lab = self._mode_labels()
        for (cb, _), k in zip(self.mode_combos, keys):
            cb.set(lab[k] if k else NOT_USED)
        ps4 = self.ds4_var.get()
        self.gname_entry.config(state="disabled" if ps4 else "normal")
        self.gname_note.config(text="PS4 mode always uses \"Wireless Controller\"" if ps4 else "")

    def _page_features(self, f):
        self.page_header(f, "New features / fixes", "Extras that are not part of the stock firmware. Tick "
                         "what you want; building again without an option removes it.")
        area = self.scroll_area(f)

        c = self.card(area, "Features")
        self.lowbat_var, self.motion_var = tk.BooleanVar(), tk.BooleanVar()
        self.meter_var, self.charger_var, self.turbo_rec_var = tk.BooleanVar(), tk.BooleanVar(), tk.BooleanVar()
        self._option(c, self.lowbat_var, "Low-battery warning",
                     "Below about 10 % (3.50 V) the ring pulses red for 1.5 s every 10 s, in every mode; it "
                     "stops while charging. Your ring colours come straight back after each pulse.")
        self._option(c, self.meter_var, "Battery level on the player lights while connected (not in Switch mode)",
                     "Shows how full the battery is on the four player lights.")
        lv = ttk.Frame(c)
        lv.pack(anchor="w", padx=(26, 0), pady=(0, 6))
        ttk.Label(lv, text="Lights shown from battery reading:", style="Hint.TLabel").grid(
            row=0, column=0, columnspan=6, sticky="w")
        self.level_vars = [tk.StringVar() for _ in range(3)]
        for i, (lab, v) in enumerate(zip(("4", "3", "2"), self.level_vars)):
            ttk.Label(lv, text=lab).grid(row=1, column=2 * i, padx=(0 if i == 0 else 10, 4))
            ttk.Spinbox(lv, from_=1, to=255, textvariable=v, width=4).grid(row=1, column=2 * i + 1)
        self._option(c, self.charger_var, "NYXI's original charger setting",
                     "Recommended for the Chaos battery (not for the ECHTPower).")
        self._option(c, self.turbo_rec_var, "Turbo recovery mode",
                     "Hold Turbo while plugging in to reach recovery mode, for backups and repairs.")
        self._option(c, self.motion_var, "Smoother motion controls",
                     "Runs the motion sensor at 208 Hz instead of 52 Hz, matching how often the firmware reads "
                     "it. Test: gyro aiming in a Switch game.")
        self.lightbar_var, self.rate_var, self.idle_var = tk.StringVar(), tk.StringVar(), tk.StringVar()
        self._choice(c, "PS4 light bar from games", self.lightbar_var, LIGHTBAR_LABELS,
                     "How the ring shows the colour a game sets in PS4 mode.")
        self._choice(c, "PS4 report rate", self.rate_var, RATE_LABELS,
                     "If PS4 mode lags, or the light bar and Steam's gyro calibration misbehave on one PC's "
                     "Bluetooth but not another's, try 100 Hz: half the radio traffic.")
        self._choice(c, "Idle power-off while connected", self.idle_var, IDLE_LABELS,
                     "Overrides the time set in KeyLinker.")

        x = self.card(area, "Fixes")
        self.xrumble_var, self.turbo_off_var = tk.BooleanVar(), tk.BooleanVar()
        self._option(x, self.xrumble_var, "Fix Xbox-mode rumble on Linux",
                     "The stock firmware only starts the motors when the trigger-motor bits are set, so rumble "
                     "from the Linux driver (and some games) never arrived. Steam was not affected. Safe to "
                     "leave on.")
        self._option(x, self.turbo_off_var, "Turn off rapid-fire",
                     "Turbo + a button no longer sets rapid-fire, and saved rapid-fire buttons are cleared. "
                     "Turbo recovery and Turbo + L3/R3 light controls still work.")
        ttk.Label(x, style="Hint.TLabel", wraplength=700, justify="left", text=(
            "Always fixed in every build: Switch mode uses Nintendo's button positions (A right, B bottom) and "
            "full-range stick calibration, like a real Pro Controller.")).pack(anchor="w", pady=(8, 0))

    def _option(self, parent, var, title, hint):
        ttk.Checkbutton(parent, text=title, variable=var).pack(anchor="w", pady=(6, 0))
        ttk.Label(parent, text=hint, style="Hint.TLabel", wraplength=700, justify="left").pack(
            anchor="w", padx=(26, 0), pady=(0, 4))

    def _choice(self, parent, title, var, labels, hint):
        row = ttk.Frame(parent)
        row.pack(anchor="w", pady=(10, 0))
        ttk.Label(row, text=title).pack(side="left")
        ttk.Combobox(row, textvariable=var, state="readonly", width=28, values=list(labels.values())).pack(
            side="left", padx=10)
        ttk.Label(parent, text=hint, style="Hint.TLabel", wraplength=700, justify="left").pack(
            anchor="w", pady=(2, 4))

    def _page_lights(self, f):
        self.page_header(f, "Lights", "The ring's preset colours and effects (Turbo + L3 or R3 steps through the "
                         "presets) and the colours each mode shows while pairing. Written into the firmware when "
                         "you build.")
        area = self.scroll_area(f)
        pf = self.card(area, "Preset colours")
        grid = ttk.Frame(pf)
        grid.pack(anchor="w")
        self.pal_swatches = []
        for i in range(8):
            ttk.Label(grid, text=str(i + 1), style="Sub.TLabel").grid(row=0, column=i, pady=(0, 4))
            s = Swatch(grid, lambda i=i: self.cfg["palette"][i], lambda v, i=i: self.cfg["palette"].__setitem__(i, v),
                       size=38)
            s.grid(row=1, column=i, padx=5)
            self.pal_swatches.append(s)
        ttk.Button(grid, text="Stock colours", command=self.reset_palette).grid(row=1, column=8, padx=(18, 0))
        ttk.Label(pf, style="Hint.TLabel", wraplength=740, justify="left", text=(
            "One colour per preset. A custom preset below replaces it with its own LEDs and effect. The mixed "
            "preset (9th press) shows presets 3, 6, 4 and 1 on LEDs 1 to 4; breathing goes through all 8 (custom "
            "ones breathe with their own LEDs and effect); the colour wave keeps its own colours.")
                  ).pack(anchor="w", pady=(10, 0))

        cp = self.card(area, "Custom presets: own colour per LED, plus effects")
        g = ttk.Frame(cp)
        g.pack(anchor="w")
        for col, text in enumerate(("", "Custom", "LED 1", "LED 2", "LED 3", "LED 4", "Effect", "", "Preview")):
            ttk.Label(g, text=text, style="Sub.TLabel").grid(row=0, column=col, padx=5, pady=(0, 4))
        self.pl_vars, self.pl_swatches, self.pl_fx_vars, self.pl_prev = [], [], [], []
        for k in range(8):
            r = k + 1
            ttk.Label(g, text=f"Preset {k + 1}").grid(row=r, column=0, sticky="w", padx=(0, 6), pady=3)
            v = tk.BooleanVar()
            ttk.Checkbutton(g, variable=v, command=self._pl_changed).grid(row=r, column=1)
            self.pl_vars.append(v)
            row = []
            for led in range(4):
                sw = Swatch(g, lambda k=k, l=led: self.cfg["preset_leds"]["leds"][k][l],
                            lambda val, k=k, l=led: self._set_pl(k, l, val), size=26)
                sw.grid(row=r, column=2 + led, padx=4)
                row.append(sw)
            self.pl_swatches.append(row)
            fv = tk.StringVar()
            cbx = ttk.Combobox(g, textvariable=fv, values=list(FX_LABELS.values()), state="readonly", width=16)
            cbx.grid(row=r, column=6, padx=(10, 4))
            cbx.bind("<<ComboboxSelected>>", lambda e, k=k: self._pl_effect(k))
            self.pl_fx_vars.append(fv)
            ttk.Button(g, text="Edit…", width=6, command=lambda k=k: PresetEditor(self, k)).grid(row=r, column=7)
            self.pl_prev.append(RingPreview(g, size=12))
            self.pl_prev[-1].grid(row=r, column=8, padx=(10, 0))
        ttk.Label(cp, style="Hint.TLabel", wraplength=740, justify="left", text=(
            "Edit… sets more colours per LED, the speed and smooth fading, with a large preview. Changing a "
            "colour or effect ticks the preset. The previews run the same maths as the firmware.")
                  ).pack(anchor="w", pady=(10, 0))

        rf = self.card(area, "Profile colours while pairing or reconnecting")
        top = ttk.Frame(rf)
        top.pack(fill="x")
        self.rp_var = tk.BooleanVar()
        ttk.Checkbutton(top, text="Enabled", variable=self.rp_var).pack(side="left")
        ttk.Label(top, text="LED colour order").pack(side="left", padx=(30, 6))
        self.order_var = tk.StringVar()
        ttk.Combobox(top, textvariable=self.order_var, values=["rgb", "grb"], state="readonly", width=5).pack(
            side="left")
        ttk.Label(top, text="(switch to grb if red shows as green)", style="Hint.TLabel").pack(side="left", padx=6)
        gg = ttk.Frame(rf)
        gg.pack(anchor="w", pady=(10, 4))
        self.rp_swatches = {}
        for r, prof in enumerate(("xbox", "switch", "generic")):
            ttk.Label(gg, text=PROFILE_LABELS[prof], width=9).grid(row=r, column=0, sticky="w", pady=4)
            sw = []
            for led in range(4):
                s = Swatch(gg, lambda p=prof, l=led: self.cfg["ring_profiles"][p][l],
                           lambda v, p=prof, l=led: self.cfg["ring_profiles"][p].__setitem__(l, v))
                s.grid(row=r, column=1 + led, padx=4)
                sw.append(s)
            ttk.Button(gg, text="All like LED 1", command=lambda p=prof: self.same_color(p)).grid(
                row=r, column=5, padx=(14, 0))
            self.rp_swatches[prof] = sw
        opt = ttk.Frame(rf)
        opt.pack(fill="x", pady=(6, 0))
        self.pblink_var, self.rblink_var = tk.StringVar(), tk.StringVar()
        ttk.Label(opt, text="Pairing").pack(side="left")
        ttk.Combobox(opt, textvariable=self.pblink_var, values=list(BLINK_LABELS.values()), state="readonly",
                     width=15).pack(side="left", padx=(6, 18))
        ttk.Label(opt, text="Reconnecting").pack(side="left")
        ttk.Combobox(opt, textvariable=self.rblink_var, values=list(BLINK_LABELS.values()), state="readonly",
                     width=15).pack(side="left", padx=(6, 18))
        self.conn_var, self.usb_var = tk.BooleanVar(), tk.BooleanVar()
        ttk.Checkbutton(opt, text="Also while connected", variable=self.conn_var).pack(side="left", padx=6)
        ttk.Checkbutton(opt, text="Also on USB", variable=self.usb_var).pack(side="left", padx=6)
        self.fx_sims = [ringfx.FxState() for _ in range(8)]
        self.fx_t0 = time.monotonic()
        self.fx_last = [0] * 8
        self.editors = {}
        self.root.after(60, self._animate)

    # ------------------------------------------------------------ custom presets
    def _set_pl(self, k, led, val):
        self.cfg["preset_leds"]["leds"][k][led] = val
        self.pl_vars[k].set(True)
        self._pl_changed()

    def _pl_effect(self, k):
        self.cfg["preset_leds"]["effect"][k] = FX_KEYS[self.pl_fx_vars[k].get()]
        self.pl_vars[k].set(True)
        self._pl_changed()

    def _pl_changed(self):
        pl = self.cfg["preset_leds"]
        pl["enabled"] = [v.get() for v in self.pl_vars]
        for k in range(8):
            self.pl_fx_vars[k].set(FX_LABELS[pl["effect"][k]])
            for sw in self.pl_swatches[k]:
                sw.refresh()
        for ed in list(self.editors.values()):
            ed.refresh()

    def preset_frame(self, k, now_ms):
        """What preset k shows at now_ms (RGB, 12 values), stepping the model in 5 ms ticks."""
        pl = self.cfg["preset_leds"]
        if not pl["enabled"][k]:
            c = self.cfg["palette"][k]
            return list(bytes.fromhex(c)) * 4
        p = ringfx.Preset.from_config(pl, k)
        last = self.fx_last[k]
        if now_ms - last > 1000 or now_ms < last:       # paused or changed: catch up quickly
            last = now_ms - 5
        fr = None
        for t in range(last + 5, now_ms + 1, 5):
            fr = ringfx.frame(self.fx_sims[k], p, t, [0, 1, 2])
        self.fx_last[k] = now_ms - (now_ms - last) % 5
        if fr is None:
            fr = [b for c in pl["leds"][k] for b in bytes.fromhex(c)]
        return fr

    def _animate(self):
        try:
            now = int((time.monotonic() - self.fx_t0) * 1000) // 5 * 5
            if getattr(self, "page_now", None) == "lights" or self.editors:
                for k in range(8):
                    fr = self.preset_frame(k, now)
                    if self.page_now == "lights":
                        self.pl_prev[k].show(fr)
                    if k in self.editors:
                        self.editors[k].preview.show(fr)
        finally:
            self.root.after(40, self._animate)

    def _page_build(self, f):
        self.page_header(f, "Build and flash", "Builds firmware from your backup (or the official updater) with "
                         "the options you chose, checks it, and flashes it. Built from the updater .exe, the saved "
                         ".exe also works as a normal updater on Windows.")
        b1 = self.card(f, "1. Build")
        row = ttk.Frame(b1)
        row.pack(anchor="w")
        self.build_btn = ttk.Button(row, text="Build firmware", style="Accent.TButton" if sv_ttk else "TButton",
                                    command=self.build)
        self.build_btn.pack(side="left")
        self.save_btn = ttk.Button(row, text="Save updater .exe…", command=self.save_built, state="disabled")
        self.save_btn.pack(side="left", padx=8)
        self.build_state = tk.StringVar(value="Not built yet")
        ttk.Label(b1, textvariable=self.build_state, style="Sub.TLabel").pack(anchor="w", pady=(8, 0))

        b2 = self.card(f, "2. Flash")
        ttk.Label(b2, justify="left", text=(
            "Update mode: turn the controller off, unplug it, hold L3 and plug it in.\n"
            "Keep it plugged in. A \"No such device\" line at the very end is normal: the controller restarts.")
                  ).pack(anchor="w")
        row = ttk.Frame(b2)
        row.pack(anchor="w", pady=(10, 0))
        if IS_LINUX:
            self.flash_btn = ttk.Button(row, text="Flash built firmware", command=self.flash, state="disabled")
            self.flash_btn.pack(side="left")
            ttk.Button(row, text="Read controller info", command=self.read_info).pack(side="left", padx=8)
            self.confirm_btn = ttk.Button(row, text="Confirm installed version", command=self.confirm,
                                          state="disabled")
            self.confirm_btn.pack(side="left")
            ttk.Label(b2, style="Hint.TLabel", text="Asks for your password: the kernel only lets administrators "
                      "send the updater's commands.").pack(anchor="w", pady=(8, 0))
        else:
            self.flash_btn = ttk.Button(row, text="Open the built updater", command=self.open_built,
                                        state="disabled")
            self.flash_btn.pack(side="left")
            self.confirm_btn = None

    def _page_recovery(self, f):
        self.page_header(f, "Recovery and backup", "Back up your controller's own firmware, with no download: the "
                         "backup is taken in the chip's built-in recovery mode, which cannot be erased. A backup "
                         "of your own firmware is also what you can build modified firmware from.")
        st = "normal" if IS_LINUX else "disabled"
        c = self.card(f, "1. Start recovery mode (controller in update mode)")
        ttk.Label(c, wraplength=740, justify="left", text=(
            "Turn the controller off, hold L3 and plug it in (update mode). The app sends a small generated "
            "update. The controller replaces its 4 KB startup area with a recovery routine and restarts in "
            "recovery mode by itself. The firmware and your settings are not touched.")).pack(anchor="w")
        row = ttk.Frame(c)
        row.pack(anchor="w", pady=(10, 0))
        self.rec_enter_btn = ttk.Button(row, text="Start recovery mode", command=self.rec_enter, state=st)
        self.rec_enter_btn.pack(side="left")

        c = self.card(f, "2. Back up, then start the firmware again (controller in recovery mode)")
        ttk.Label(c, wraplength=740, justify="left", text=(
            "Reads the whole flash twice and saves it only if both reads match. Then writes a new startup area "
            "built from your own firmware, so the controller starts as before. The new startup area also lets "
            "you reach recovery mode any time: hold Turbo while plugging in.")).pack(anchor="w")
        row = ttk.Frame(c)
        row.pack(anchor="w", pady=(10, 0))
        self.rec_dump_btn = ttk.Button(row, text="Back up and restart firmware…", command=self.rec_backup,
                                       state=st)
        self.rec_dump_btn.pack(side="left")

        c = self.card(f, "Other recovery tools (recovery mode)")
        row = ttk.Frame(c)
        row.pack(anchor="w")
        self.check_btn = ttk.Button(row, text="Check a backup file…", command=self.check_backup_file)
        self.rec_other = [ttk.Button(row, text="Check connection", command=self.rec_info, state=st),
                          ttk.Button(row, text="Back up only…", command=self.rec_dump_only, state=st),
                          ttk.Button(row, text="Restore a full backup…", command=self.rec_restore, state=st)]
        for i, b in enumerate(self.rec_other + [self.check_btn]):
            b.pack(side="left", padx=(0 if i == 0 else 8, 0))
        ttk.Label(c, style="Hint.TLabel", wraplength=740, justify="left", text=(
            "Restore writes a whole backup back, including the startup area it was taken with. Use a backup "
            "from step 2 after the controller was restarted, or take a new one with \"Back up only\".")
                  ).pack(anchor="w", pady=(8, 0))
        if not IS_LINUX:
            ttk.Label(c, text="Recovery tools are Linux-only for now.", style="Bad.TLabel").pack(anchor="w",
                                                                                              pady=(8, 0))
        self.root.after(500, self._dev_tick)

    def _dev_tick(self):
        """Refresh what is plugged in and enable only the recovery buttons that fit."""
        state, text = devices.mode()
        self.dev_text.set(text)
        if IS_LINUX:
            self.rec_enter_btn.config(state="normal" if state == devices.UPDATE else "disabled")
            rec = "normal" if state == devices.RECOVERY else "disabled"
            self.rec_dump_btn.config(state=rec)
            for b in self.rec_other:
                b.config(state=rec)
        self._steps()
        self.root.after(2000, self._dev_tick)

    # ------------------------------------------------------------ config <-> UI
    def _load_cfg_into_ui(self):
        c = F.normalize(self.cfg)
        self.target_var.set(c["target"])
        self.ver_var.set(c["version"])
        self.ds4_var.set(c.get("ds4", False))
        self._mode_values()
        lab = self._mode_labels()
        self.none_var.set(lab[c["power_on"]["none"]])
        for k, v in self.btn_vars.items():
            m = c["power_on"]["buttons"].get(k)
            v.set(lab[m] if m else NOT_USED)
        self.meter_var.set(c["battery_meter"])
        for v, x in zip(self.level_vars, c.get("battery_levels", F.METER_LEVELS_STOCK)):
            v.set(str(x))
        self.turbo_rec_var.set(c.get("turbo_recovery", False))
        self.charger_var.set(c["charger_nyxi"])
        self.turbo_off_var.set(c.get("turbo_off", False))
        self.motion_var.set(c.get("motion_fast", False))
        self.lowbat_var.set(c.get("low_battery", False))
        self.mswitch_var.set(c.get("mode_switch", False))
        self.rate_var.set(RATE_LABELS.get(c.get("ps4_rate", 200), RATE_LABELS[200]))
        self.xrumble_var.set(c.get("xbox_rumble_fix", True))
        self.lightbar_var.set(LIGHTBAR_LABELS.get(c.get("ps4_lightbar", "follow"), LIGHTBAR_LABELS["follow"]))
        self.idle_var.set(IDLE_LABELS.get(str(c.get("idle_off", "stock")), IDLE_LABELS["stock"]))
        self.names_var.set(c["names"]["enabled"])
        self.xname_var.set(c["names"]["xbox"])
        self.gname_var.set(c["names"]["generic"])
        self.order_var.set(c["color_order"])
        for s in self.pal_swatches:
            s.refresh()
        for k in range(8):
            self.pl_vars[k].set(c["preset_leds"]["enabled"][k])
        self._pl_changed()
        rp = c["ring_profiles"]
        self.rp_var.set(rp["enabled"])
        for sw in self.rp_swatches.values():
            for s in sw:
                s.refresh()
        self.pblink_var.set(BLINK_LABELS[rp["pairing_blink"]])
        self.rblink_var.set(BLINK_LABELS[rp["reconnect_blink"]])
        self.conn_var.set(rp["while_connected"])
        self.usb_var.set(rp["on_usb"])
        self._ps4_toggled()

    def _read_ui(self):
        c = self.cfg
        c["target"] = self.target_var.get()
        c["version"] = self.ver_var.get().strip()
        c["power_on"] = {"none": self._mode_key(self.none_var.get()),
                         "buttons": {k: self._mode_key(v.get()) for k, v in self.btn_vars.items()
                                     if v.get() != NOT_USED}}
        c["battery_meter"] = self.meter_var.get()
        try:
            c["battery_levels"] = [int(v.get()) for v in self.level_vars]
        except ValueError:
            raise F.FirmwareError("battery light thresholds must be whole numbers")
        c["preset_leds"]["enabled"] = [v.get() for v in self.pl_vars]
        c["turbo_recovery"] = self.turbo_rec_var.get()
        c["charger_nyxi"] = self.charger_var.get()
        c["turbo_off"] = self.turbo_off_var.get()
        c["motion_fast"] = self.motion_var.get()
        c["ds4"] = self.ds4_var.get()
        c["low_battery"] = self.lowbat_var.get()
        c["mode_switch"] = self.mswitch_var.get()
        c["ps4_rate"] = next((k for k, v in RATE_LABELS.items() if v == self.rate_var.get()), 200)
        c["xbox_rumble_fix"] = self.xrumble_var.get()
        c["ps4_lightbar"] = next((k for k, v in LIGHTBAR_LABELS.items() if v == self.lightbar_var.get()), "follow")
        c["idle_off"] = next((k for k, v in IDLE_LABELS.items() if v == self.idle_var.get()), "stock")
        c["names"].update(enabled=self.names_var.get(), xbox=self.xname_var.get(), generic=self.gname_var.get())
        c["color_order"] = self.order_var.get()
        c["ring_profiles"].update(enabled=self.rp_var.get(), pairing_blink=BLINK_KEYS[self.pblink_var.get()],
                                  reconnect_blink=BLINK_KEYS[self.rblink_var.get()],
                                  while_connected=self.conn_var.get(), on_usb=self.usb_var.get())
        return c

    def on_target(self):
        if self.target_var.get() == "ech":
            if self.charger_var.get():
                self.log("ECHTPower selected: NYXI charger setting switched off (it is meant for the Chaos battery).")
            self.charger_var.set(False)
        else:
            self.charger_var.set(True)

    def same_color(self, prof):
        leds = self.cfg["ring_profiles"][prof]
        leds[1:] = [leds[0]] * 3
        for s in self.rp_swatches[prof]:
            s.refresh()

    def reset_palette(self):
        self.cfg["palette"][:] = list(F.PALETTE_STOCK)
        for s in self.pal_swatches:
            s.refresh()

    def save_settings(self):
        path = filedialog.asksaveasfilename(defaultextension=".json", filetypes=[("Settings", "*.json")])
        if path:
            try:
                cfg = self._read_ui()
                with open(path, "w", encoding="utf-8") as fh:
                    json.dump(cfg, fh, indent=2)
            except (OSError, fw.FirmwareError) as e:
                messagebox.showerror("Settings", f"Could not save the settings:\n{e}")
                return
            self.log(f"Settings saved to {path}")

    def load_settings(self):
        path = filedialog.askopenfilename(filetypes=[("Settings", "*.json")])
        if path:
            try:
                self.cfg = F.load_config(path)
            except (ValueError, OSError, fw.FirmwareError) as e:
                messagebox.showerror("Settings", str(e))
                return
            self._load_cfg_into_ui()
            self.log(f"Settings loaded from {path}")

    # ------------------------------------------------------------ log and threads
    def log(self, text):
        self.q.put(text)

    def ui(self, fn):
        self.q.put(("call", fn))

    def _drain(self):
        items = []
        while True:
            try:
                items.append(self.q.get_nowait())
            except queue.Empty:
                break
        if items:
            self.logbox.config(state="normal")
            for it in items:
                if isinstance(it, tuple):
                    it[1]()
                else:
                    self.logbox.insert("end", it + "\n")
            self.logbox.see("end")
            self.logbox.config(state="disabled")
        self.root.after(100, self._drain)

    def save_log(self):
        path = filedialog.asksaveasfilename(defaultextension=".txt", filetypes=[("Text", "*.txt")])
        if path:
            try:
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write(self.logbox.get("1.0", "end"))
            except OSError as e:
                messagebox.showerror("Save log", f"Could not save the log:\n{e}")

    def clear_log(self):
        self.logbox.config(state="normal")
        self.logbox.delete("1.0", "end")
        self.logbox.config(state="disabled")

    def work(self, title, fn):
        if self.busy:
            messagebox.showinfo("Busy", "Wait for the current task to finish.")
            return
        self.busy = True
        self.status_var.set(title + "…")
        self.log(f"\n== {title}")

        def go():
            try:
                fn()
            except (fw.FirmwareError, RuntimeError, OSError, TimeoutError) as e:
                self.log(f"[FAIL] {e}")
            except Exception as e:                       # keep the app alive, show it in the log
                self.log(f"[ERROR] {e!r}")
            finally:
                self.busy = False
                self.ui(lambda: self.status_var.set("Ready"))
        threading.Thread(target=go, daemon=True).start()

    # ------------------------------------------------------------ firmware actions
    def open_source(self):
        path = filedialog.askopenfilename(title="Your backup (.bin), or the official updater (.exe)",
                                          initialdir=self.app_dir(),
                                          filetypes=[("Backup or updater", "*.bin *.exe"), ("All files", "*")])
        if path:
            self.work("Opening firmware source", lambda: self.load_source(path))

    def load_source(self, path):
        """Use a full backup of the controller, an updater .exe or a package .bin as the firmware to build from."""
        with open(path, "rb") as fh:
            raw = fh.read()
        name = os.path.basename(path)
        if len(raw) == fw.FLASH_SIZE and b"FOT\x00" not in raw[:0x1000]:
            self.log(f"Checking backup {name}")
            findings, plan = fw.check_backup(raw)
            for ok, msg in findings:
                self.log(f"   [{' OK ' if ok else 'FAIL'}] {msg}")
            if plan is None:
                self.log("[FAIL] this backup can't be used. A backup can't be repaired from itself: what is "
                         "missing exists only on the controller. Take a new one on the Backup and recovery page.")
                self.ui(lambda: self.src_var.set("backup not usable"))
                return
            pkg, slot = fw.package_from_backup(raw)
            kind = "backup"
        else:
            pkg, kind = fw.load(raw), "updater"
        code = fw.code_of(pkg)
        self.log(f"Opened {name}: {fw.MODELS.get(pkg.model_id, pkg.model_id.hex())}, version {fw.vstr(pkg.version)}")
        found, notes = F.read_settings(code, self.cfg.get("color_order", "rgb"))
        try:
            stock, undone = F.to_stock(code)
        except fw.FirmwareError as e:
            self.log(f"[FAIL] {e}")
            self.ui(lambda: self.src_var.set("firmware not supported"))
            return
        build = fw.identify(stock)
        if undone:
            self.log(f"[ OK ] firmware built by this tool; its changes were undone, giving {build}")
        else:
            self.log(f"[ OK ] recognised {build}, unmodified")
        self.source, self.code, self.built, self.built_path = pkg, stock, None, None
        if undone or kind == "backup":
            from . import startup
            _, _, _, boot = fw.regions(pkg.data)
            found["turbo_recovery"] = (startup.make_slot(bytes(0x3C0))[0x400:]
                                       == bytes(pkg.data[boot + 0x400:boot + 0x1000]))
            found["target"] = "chaos" if pkg.model_id == fw.MODEL_CHAOS else "ech"
            found["version"] = fw.vstr(pkg.version)
            self.cfg.update(F.normalize(found))
            self.log("[ OK ] settings read from this firmware: " + ", ".join(notes)
                     + (", Turbo recovery" if found["turbo_recovery"] else "")
                     + f"; version {found['version']}")
            self.ui(self._load_cfg_into_ui)
        label = f"{name}\n{build}" + (" (from your backup)" if kind == "backup" else "")
        self._remember(last_source=os.path.abspath(path))
        self.ui(lambda: (self.src_var.set(label),
                         self.save_btn.config(state="disabled"), self.flash_btn.config(state="disabled"),
                         self.build_state.set("Ready to build"), self._lock_mods(), self._steps()))

    def build(self):
        if not self.source:
            messagebox.showinfo("Build", "Open your backup (or the official updater) first: left panel, "
                                "\"Open firmware…\". The Backup and recovery page makes a backup.")
            return
        try:
            cfg = json.loads(json.dumps(self._read_ui()))
        except fw.FirmwareError as e:
            messagebox.showerror("Build", str(e))
            return

        def go():
            code, version, model, changes = F.apply(self.code, cfg, self.log)
            for addr, n, what in changes:
                self.log(f"   change {addr:#010x} ({n:3d} bytes): {what}")
            pkg = fw.rebuild(self.source, code, model, version, own_startup=cfg.get("turbo_recovery", False),
                             stamp=int(time.time()))
            _, _, _, boot = fw.regions(pkg.data)
            from . import startup
            if startup.make_slot(bytes(0x3C0))[0x400:] == bytes(pkg.data[boot + 0x400:boot + 0x1000]):
                self.log("   startup slot: this project's startup routine (hold Turbo while plugging in = "
                         "recovery mode)")
            bad = 0
            for ok, msg in fw.verify(pkg):
                self.log(f"   [{' OK ' if ok else 'FAIL'}] {msg}")
                bad += not ok
            if fw.code_of(pkg) != code:
                bad += 1
                self.log("   [FAIL] rebuilt package does not decode back to the patched code")
            if bad:
                self.log("[FAIL] build failed its checks")
                self.ui(lambda: self.build_state.set("Build failed its checks"))
                return
            self.built = pkg
            msg = f"Built {fw.MODELS[model]} version {fw.vstr(version)}: {len(changes)} changes, every check passed"
            self.log("[ OK ] " + msg)
            ext = ".exe" if pkg.is_exe else ".bin"
            path = os.path.join(self.app_dir(), f"{self._built_name()}_{datetime.datetime.now():%Y-%m-%d_%H%M%S}{ext}")
            try:
                with open(path, "wb") as fh:
                    fh.write(self._built_bytes())
                self.built_path = path
                self.source = pkg                    # the new build is now the firmware you edit from
                self._remember(last_source=path)
                self.log(f"[ OK ] saved {path}; it is now the loaded firmware")
                self.ui(lambda: self.src_var.set(f"{os.path.basename(path)}\nyour build"))
            except OSError as e:
                self.built_path = None
                self.log(f"[WARN] could not save the build next to the app ({e}); use Save…")
            self.ui(lambda: (self.build_state.set(msg), self.save_btn.config(state="normal"),
                             self.flash_btn.config(state="normal"),
                             self.confirm_btn and self.confirm_btn.config(state="normal")))
        self.work("Building firmware", go)

    def _built_name(self):
        t = "Chaos" if self.built.model_id == fw.MODEL_CHAOS else "ECHTPower"
        return f"SP5248LED_{t}_custom_v{fw.vstr(self.built.version).replace('.', '')}"

    def _built_bytes(self):
        return self.built.container if self.built.is_exe else bytes(self.built.data)

    def save_built(self):
        if not self.built:
            return
        ext = ".exe" if self.built.is_exe else ".bin"
        path = filedialog.asksaveasfilename(defaultextension=ext, initialfile=self._built_name() + ext)
        if path:
            try:
                with open(path, "wb") as fh:
                    fh.write(self._built_bytes())
            except OSError as e:
                messagebox.showerror("Save", f"Could not save the firmware:\n{e}")
                return
            self.log(f"Saved {path}")

    def _temp_built(self):
        if getattr(self, "built_path", None) and os.path.exists(self.built_path):
            return self.built_path
        ext = ".exe" if self.built.is_exe else ".bin"
        fd, path = tempfile.mkstemp(prefix=self._built_name() + "_", suffix=ext)   # private, never a shared name
        with os.fdopen(fd, "wb") as fh:
            fh.write(self._built_bytes())
        self.built_path = path
        return path

    def _finish(self, code, what):
        self.log(f"[ OK ] {what} finished" if code == 0 else f"[FAIL] {what} ended with code {code}")

    def flash(self):
        if not self.built or not messagebox.askokcancel(
                "Flash", "Is the controller in update mode (held L3 while plugging in)?\n\n"
                         "Flashing takes about a minute. Keep it plugged in."):
            return
        path = self._temp_built()
        self.work("Flashing", lambda: self._finish(
            runner.run("updater", ["flash", path, "--yes", "--same-version", "--wait", "30"], self.log), "Flashing"))

    def confirm(self):
        if not self.built:
            return
        messagebox.showinfo("Confirm", "Unplug the controller, make sure it is off, then hold L3 and plug it in.")
        path = self._temp_built()
        self.work("Confirming installed version", lambda: self._finish(
            runner.run("updater", ["confirm", path, "--wait", "60"], self.log), "Version check"))

    def read_info(self):
        self.work("Reading controller info", lambda: self._finish(
            runner.run("updater", ["info", "--wait", "60"], self.log), "Reading"))

    def open_built(self):
        if self.built:
            p = self._temp_built()
            self.log(f"Opening {p}")
            runner.open_file(p)

    def rec_enter(self):
        if not messagebox.askyesno("Start recovery mode", "Send the recovery update to the controller in update "
                                   "mode?\n\nIt replaces the 4 KB startup area with a recovery routine; the "
                                   "controller then restarts in recovery mode. Step 2 makes it start normally "
                                   "again."):
            return
        self.work("Recovery: starting recovery mode", lambda: self._finish(
            runner.run("recmode", ["enter", "--complete", "--yes"], self.log), "Start recovery mode"))

    def _ask_backup_path(self):
        path = filedialog.asksaveasfilename(defaultextension=".bin", initialdir=self.app_dir(),
                                            initialfile=f"controller_backup_{datetime.datetime.now():%Y-%m-%d_%H%M}.bin")
        return path                             # an existing file is replaced only once the new copy is complete

    @staticmethod
    def _dump_args(path):
        return ["dump", path, "--keep"] + (["--replace"] if os.path.exists(path) else [])

    def rec_backup(self):
        path = self._ask_backup_path()
        if not path:
            return

        def go():
            code = runner.run("recmode", self._dump_args(path) + ["--rebuild"], self.log)
            self._finish(code, "Backup and restart")
            if code == 0 and os.path.exists(path):
                self.log("Using this backup as the firmware to build from.")
                self.load_source(path)
                self.log("Next: unplug, turn the controller on, set your options, then Build and flash.")
                if self.source:
                    self.ui(lambda: self.show_page("modes"))
        self.work("Recovery: backing up and restarting the firmware", go)

    def check_backup_file(self):
        path = filedialog.askopenfilename(title="Backup to check", filetypes=[("Backup", "*.bin")])
        if not path:
            return

        def go():
            with open(path, "rb") as fh:
                raw = fh.read()
            findings, plan = fw.check_backup(raw)
            self.log(f"Checking {os.path.basename(path)}")
            for ok, msg in findings:
                self.log(f"   [{' OK ' if ok else 'FAIL'}] {msg}")
            self.log("[ OK ] backup is usable" if plan is not None else
                     "[FAIL] backup is not usable; take a new one from the controller")
        self.work("Checking backup", go)

    def rec_dump_only(self):
        path = self._ask_backup_path()
        if path:
            self.work("Recovery: backing up", lambda: self._finish(
                runner.run("recmode", self._dump_args(path), self.log), "Backup"))

    def rec_info(self):
        self.work("Recovery: checking connection", lambda: self._finish(
            runner.run("recovery", ["info"], self.log), "Recovery check"))

    def rec_restore(self):
        path = filedialog.askopenfilename(filetypes=[("Backup", "*.bin")])
        if path and messagebox.askyesno("Restore", f"Rewrite the controller's flash from\n{path}?\n\n"
                                        "Only the parts that differ are rewritten, then checked."):
            self.work("Recovery: restoring backup", lambda: self._finish(
                runner.run("recovery", ["restore", path], self.log, stdin_text="restore\n"), "Restore"))


def main():
    root = tk.Tk(className="nyxi-tool")
    try:
        root.iconphoto(True, tk.PhotoImage(file=os.path.join(os.path.dirname(__file__), "icon.png")))
    except tk.TclError:
        pass
    App(root)
    root.mainloop()
