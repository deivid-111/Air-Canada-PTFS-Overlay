import json
import os
import queue
import ssl
import sys
import threading
import time
import tkinter as tk
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

APP_NAME = "Air Canada Overlay"
SERVER = os.environ.get("ACO_SERVER", "https://dashboard.aircanadaptfs.com").rstrip("/")
IS_WIN = sys.platform.startswith("win")

if IS_WIN:
    import ctypes
    import ctypes.wintypes
    user32 = ctypes.windll.user32
    user32.GetWindow.restype = ctypes.wintypes.HWND
    user32.GetWindow.argtypes = [ctypes.wintypes.HWND, ctypes.c_uint]
    user32.IsWindowVisible.argtypes = [ctypes.wintypes.HWND]
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass

BG = "#16181d"
CARD = "#1f2229"
TEXT = "#f2f2f2"
MUTED = "#9aa0aa"
DIM = "#5b606a"
RED = "#d22630"
RED_DARK = "#a51d26"
BTN = "#2c3038"
BTN_HOVER = "#3a3f49"
GREEN = "#3fb37f"
GOLD = "#e0b07a"
WHITE = "#f2f2f2"
NOTICE_STEPS = [30, 15, 10, 5]

TRACKS = [
    ("airport_ambience", "Airport"),
    ("boarding_music", "Boarding"),
    ("safety_video", "Safety"),
    ("engine", "Engine"),
    ("airplane_ambience", "Cabin"),
    ("deboarding_music", "Deboarding"),
]

hotkey_state = {"count": 0, "failed": False}


def parse_iso(value):
    try:
        return datetime.strptime(str(value)[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)
    except Exception:
        return None


def hhmm(value):
    d = parse_iso(value)
    return d.strftime("%H:%M") if d else ""


def ago(value):
    d = parse_iso(value)
    if not d:
        return ""
    mins = int((datetime.now(timezone.utc) - d).total_seconds() // 60)
    if mins < 1:
        return "just now"
    if mins < 60:
        return str(mins) + " min ago"
    return str(mins // 60) + " h ago"


def make_ssl_context():
    ctx = ssl.create_default_context()
    try:
        import certifi
        ctx.load_verify_locations(cafile=certifi.where())
    except Exception:
        pass
    return ctx


SSL_CONTEXT = make_ssl_context()


def config_path():
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    folder = os.path.join(base, "AirCanadaOverlay")
    os.makedirs(folder, exist_ok=True)
    return os.path.join(folder, "config.json")


def load_config():
    try:
        with open(config_path(), "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_config(cfg):
    try:
        with open(config_path(), "w", encoding="utf-8") as f:
            json.dump(cfg, f)
    except Exception:
        pass


class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


def api(key, method, path, body=None, timeout=15):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(SERVER + path, data=data, method=method)
    req.add_header("Authorization", "Bearer " + key)
    req.add_header("User-Agent", "AirCanadaOverlay/1.0")
    req.add_header("Accept", "application/json")
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=SSL_CONTEXT) as r:
            raw = r.read().decode("utf-8", "replace") or "{}"
    except urllib.error.HTTPError as e:
        if e.code in (502, 503, 504, 520, 521, 522, 523, 524, 530):
            message = "The dashboard is offline right now. Try again in a minute."
        else:
            message = "Something went wrong (" + str(e.code) + ")"
        try:
            detail = json.loads(e.read().decode("utf-8")).get("detail")
            if isinstance(detail, str) and detail:
                message = detail
        except Exception:
            pass
        raise ApiError(e.code, message)
    except urllib.error.URLError as e:
        reason = e.reason
        if isinstance(reason, ssl.SSLError):
            raise ApiError(0, "Secure connection failed: " + str(getattr(reason, "reason", "") or reason))
        raise ApiError(0, "Can't reach the dashboard: " + str(reason))
    except TimeoutError:
        raise ApiError(0, "The dashboard took too long to answer. Try again.")
    except Exception as e:
        raise ApiError(0, "Can't reach the dashboard: " + str(e))
    try:
        data = json.loads(raw)
    except Exception:
        raise ApiError(0, "The dashboard isn't updated for the overlay yet.")
    return data if isinstance(data, dict) else {}


def hotkey_loop():
    MOD_CONTROL = 0x0002
    MOD_SHIFT = 0x0004
    MOD_NOREPEAT = 0x4000
    WM_HOTKEY = 0x0312
    if not user32.RegisterHotKey(None, 1, MOD_CONTROL | MOD_SHIFT | MOD_NOREPEAT, 0x41):
        poll_hotkey()
        return
    msg = ctypes.wintypes.MSG()
    while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) != 0:
        if msg.message == WM_HOTKEY:
            hotkey_state["count"] += 1


def poll_hotkey():
    VK_CONTROL = 0x11
    VK_SHIFT = 0x10
    VK_A = 0x41
    held = False
    while True:
        down = (user32.GetAsyncKeyState(VK_CONTROL) & 0x8000 and user32.GetAsyncKeyState(VK_SHIFT) & 0x8000
                and user32.GetAsyncKeyState(VK_A) & 0x8000)
        if down and not held:
            hotkey_state["count"] += 1
        held = bool(down)
        time.sleep(0.03)


def already_running():
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.restype = ctypes.wintypes.HANDLE
    handle = kernel32.CreateMutexW(None, False, "Local\\AirCanadaOverlaySingleInstance")
    globals()["_instance_mutex"] = handle
    return ctypes.get_last_error() == 183


def show_running_window():
    h = user32.FindWindowW(None, APP_NAME)
    if h:
        user32.ShowWindow(h, 5)
        user32.SetWindowPos(h, -1, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)


class Overlay:
    def __init__(self):
        self.cfg = load_config()
        self.root = tk.Tk()
        self.root.title(APP_NAME)
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        self.root.configure(bg=BG)
        self.root.geometry("+%d+%d" % self.start_position())
        self.results = queue.Queue()
        self.visible = True
        self.seen_hotkeys = 0
        self.drag_x = 0
        self.drag_y = 0
        self.compact = bool(self.cfg.get("compact"))
        self.view = None
        self.outer = None
        self.flights = []
        self.flight = None
        self.status = None
        self.message = ""
        self.message_bad = False
        self.busy = False
        self.vol_level = 70
        self.vol_job = None
        self.vol_dragging = False
        self.hotkey_busy = False
        self.noactivate = None
        self.status_loading = False
        self.status_seq = 0
        self.status_fails = 0
        self.role = "host"
        self.event = None
        self.ev = None
        self.ev_frame = None
        self.ev_loading = False
        self.ev_seq = 0
        self.notice_min = {}
        self.confirm_open = None
        self.search_job = None
        self.search_seq = 0
        self.results_frame = None
        self.last_results = None
        if self.cfg.get("key"):
            self.show_loading()
            self.load_flights()
        else:
            self.show_key()
        self.root.after(50, self.poll)
        self.root.after(1500, self.keep_on_top)
        self.root.after(5000, self.refresh_status)
        self.root.after(10000, self.refresh_event)

    def start_position(self):
        try:
            x = int(self.cfg.get("x", 40))
            y = int(self.cfg.get("y", 120))
        except (TypeError, ValueError):
            x, y = 40, 120
        if IS_WIN:
            left = user32.GetSystemMetrics(76)
            top = user32.GetSystemMetrics(77)
            width = user32.GetSystemMetrics(78)
            height = user32.GetSystemMetrics(79)
        else:
            left, top = 0, 0
            width = self.root.winfo_screenwidth()
            height = self.root.winfo_screenheight()
        if width <= 0 or height <= 0:
            return x, y
        if x < left or x > left + width - 120 or y < top or y > top + height - 60:
            return left + 40, top + 120
        return x, y

    def run_bg(self, fn, done):
        def work():
            try:
                result = fn()
                self.results.put((done, result, None))
            except ApiError as e:
                self.results.put((done, None, e))
            except Exception as e:
                self.results.put((done, None, ApiError(0, "Something went wrong: " + str(e))))
        threading.Thread(target=work, daemon=True).start()

    def key(self):
        return self.cfg.get("key", "")

    def call(self, method, path, body=None, timeout=15):
        key = self.key()
        return lambda: api(key, method, path, body, timeout)

    def handle_auth(self, err):
        if err and err.status == 401:
            self.cfg.pop("key", None)
            save_config(self.cfg)
            self.show_key(err.message)
            return True
        return False

    def frame(self):
        if self.outer is not None:
            self.outer.destroy()
        small = self.compact and self.view == "main"
        pad = (8, 6) if small else (12, 10)
        self.outer = tk.Frame(self.root, bg=BG, padx=pad[0], pady=pad[1])
        self.outer.pack(fill="both", expand=True)
        return self.outer

    def header(self, parent, title, sub=None, links=()):
        small = self.compact and self.view == "main"
        head = tk.Frame(parent, bg=BG)
        head.pack(fill="x")
        t = tk.Label(head, text=title, fg=TEXT, bg=BG, font=("Segoe UI Semibold", 10 if small else 13))
        t.pack(side="left")
        drag = [head, t]
        if sub and not small:
            s = tk.Label(head, text=sub, fg=MUTED, bg=BG, font=("Segoe UI", 10))
            s.pack(side="left", padx=(8, 0), pady=(3, 0))
            drag.append(s)
        self.make_link(head, "X", self.quit).pack(side="right")
        for text, cmd in reversed(links):
            self.make_link(head, text, cmd).pack(side="right", padx=(0, 6))
        for w in drag:
            w.bind("<ButtonPress-1>", self.start_drag)
            w.bind("<B1-Motion>", self.do_drag)
            w.bind("<ButtonRelease-1>", self.end_drag)
            w.configure(cursor="fleur")
        return head

    def make_link(self, parent, text, command):
        l = tk.Label(parent, text=text, fg=MUTED, bg=BG, font=("Segoe UI Semibold", 9), cursor="hand2", padx=3)
        l.bind("<Button-1>", lambda e: command())
        l.bind("<Enter>", lambda e: l.configure(fg=RED))
        l.bind("<Leave>", lambda e: l.configure(fg=MUTED))
        return l

    def make_button(self, parent, text, command, color=BTN, hover=BTN_HOVER, small=False, enabled=True):
        b = tk.Label(parent, text=text, fg=TEXT if enabled else DIM, bg=color, font=("Segoe UI", 8 if small else 9),
                     padx=6 if small else 10, pady=2 if small else 5, cursor="hand2" if enabled else "arrow")
        b.base_color = color
        b.enabled = enabled
        if enabled:
            b.bind("<Button-1>", lambda e: command())
            b.bind("<Enter>", lambda e: b.configure(bg=hover if b.base_color == color else b.base_color))
            b.bind("<Leave>", lambda e: b.configure(bg=b.base_color))
        return b

    def message_label(self, parent, small=False):
        self.msg_label = tk.Label(parent, text="", fg=MUTED, bg=BG, font=("Segoe UI", 8 if small else 9),
                                  anchor="w", justify="left", wraplength=230 if small else 300)
        self.msg_label.pack(fill="x", pady=(6, 0))
        self.show_message()

    def show_message(self):
        if getattr(self, "msg_label", None) is None or not self.msg_label.winfo_exists():
            return
        self.msg_label.configure(text=self.message, fg=RED if self.message_bad else MUTED)
        if self.message:
            self.msg_label.pack(fill="x", pady=(6, 0))
        else:
            self.msg_label.pack_forget()

    def set_message(self, text, bad=False):
        self.message = text or ""
        self.message_bad = bad
        self.show_message()

    def show_loading(self):
        self.view = "loading"
        outer = self.frame()
        self.header(outer, "Air Canada")
        tk.Label(outer, text="Loading", fg=MUTED, bg=BG, font=("Segoe UI", 9), anchor="w").pack(fill="x", pady=(8, 0))
        self.after_build(False)

    def show_key(self, error=""):
        self.view = "key"
        outer = self.frame()
        self.header(outer, "Air Canada")
        tk.Label(outer, text="Paste your overlay key", fg=TEXT, bg=BG, font=("Segoe UI Semibold", 10), anchor="w").pack(fill="x", pady=(8, 0))
        tk.Label(outer, text="Make one in the dashboard under Settings.", fg=MUTED, bg=BG,
                 font=("Segoe UI", 9), anchor="w", justify="left", wraplength=300).pack(fill="x", pady=(2, 8))
        row = tk.Frame(outer, bg=BG)
        row.pack(fill="x")
        self.key_entry = tk.Entry(row, bg=CARD, fg=TEXT, insertbackground=TEXT, relief="flat", font=("Consolas", 10),
                                  width=30, highlightthickness=1, highlightbackground=BTN, highlightcolor=RED)
        self.key_entry.pack(side="left", fill="x", expand=True, ipady=4)
        self.key_entry.bind("<Return>", lambda e: self.save_key())
        self.make_button(row, "Paste", self.paste_key).pack(side="left", padx=(6, 0))
        bottom = tk.Frame(outer, bg=BG)
        bottom.pack(fill="x", pady=(8, 0))
        self.make_button(bottom, "Save", self.save_key, color=RED, hover=RED_DARK).pack(side="right")
        self.message = error
        self.message_bad = bool(error)
        self.message_label(outer)
        self.after_build(False)
        self.root.after(100, self.focus_key)

    def focus_key(self):
        try:
            self.root.focus_force()
            self.key_entry.focus_set()
        except Exception:
            pass

    def paste_key(self):
        try:
            text = self.root.clipboard_get().strip()
        except Exception:
            text = ""
        self.key_entry.delete(0, "end")
        self.key_entry.insert(0, text)

    def save_key(self):
        key = self.key_entry.get().strip()
        if not key:
            self.set_message("Paste your key first.", True)
            return
        self.cfg["key"] = key
        save_config(self.cfg)
        self.set_message("Checking your key")
        self.load_flights()

    def load_flights(self):
        self.run_bg(self.call("GET", "/api/overlay/me"), self.flights_loaded)

    def flights_loaded(self, data, err):
        if err:
            if self.handle_auth(err):
                return
            if self.view == "loading" or self.view == "key":
                self.show_retry(err.message)
            else:
                self.set_message(err.message, True)
            return
        self.username = data.get("username", "")
        self.role = data.get("role") or "host"
        self.event = data.get("event") or None
        self.flights = data.get("flights") or []
        if self.role == "crew":
            self.show_crew()
            return
        saved = self.cfg.get("code")
        pick = next((f for f in self.flights if f.get("code") == saved), None)
        if pick is None and len(self.flights) == 1:
            pick = self.flights[0]
        if pick:
            self.select_flight(pick)
        else:
            self.show_flights()

    def show_retry(self, error):
        self.view = "retry"
        outer = self.frame()
        self.header(outer, "Air Canada")
        self.message = error
        self.message_bad = True
        self.message_label(outer)
        bottom = tk.Frame(outer, bg=BG)
        bottom.pack(fill="x", pady=(8, 0))
        self.make_button(bottom, "Try again", self.retry, color=RED, hover=RED_DARK).pack(side="right")
        self.make_button(bottom, "Change key", self.change_key).pack(side="right", padx=(0, 6))
        self.after_build(True)

    def retry(self):
        self.show_loading()
        self.load_flights()

    def change_key(self):
        self.cfg.pop("key", None)
        save_config(self.cfg)
        self.show_key()

    def flight_title(self, f):
        return f.get("flight_number") or f.get("code", "")

    def flight_route(self, f):
        dep = f.get("dep_code") or ""
        arr = f.get("arr_code") or ""
        return dep + " to " + arr if dep and arr else ""

    def flight_when(self, f):
        raw = str(f.get("dep_date") or "")
        date = raw[0:2] + "/" + raw[2:4] if len(raw) == 8 and raw.isdigit() else raw
        return (date + " " + str(f.get("dep_time") or "")).strip()

    def show_flights(self):
        self.view = "flights"
        outer = self.frame()
        links = [("Back", lambda: self.show_main())] if self.flight else []
        self.header(outer, "Pick a flight", links=links)
        if not self.flights:
            tk.Label(outer, text="You have no upcoming flights.", fg=MUTED, bg=BG, font=("Segoe UI", 9), anchor="w").pack(fill="x", pady=(8, 0))
        else:
            box = tk.Frame(outer, bg=BG)
            box.pack(fill="x", pady=(8, 0))
            for f in self.flights[:12]:
                row = tk.Frame(box, bg=BTN, cursor="hand2", padx=10, pady=5)
                row.pack(fill="x", pady=2)
                a = tk.Label(row, text=self.flight_title(f), fg=TEXT, bg=BTN, font=("Segoe UI Semibold", 9), anchor="w", width=8)
                a.pack(side="left")
                b = tk.Label(row, text=self.flight_route(f), fg=TEXT, bg=BTN, font=("Segoe UI", 9), anchor="w")
                b.pack(side="left", padx=(6, 0))
                c = tk.Label(row, text=self.flight_when(f), fg=MUTED, bg=BTN, font=("Segoe UI", 8), anchor="e")
                c.pack(side="right", padx=(10, 0))
                parts = [row, a, b, c]
                for w in parts:
                    w.bind("<Button-1>", lambda e, fl=f: self.select_flight(fl))
                    w.bind("<Enter>", lambda e, ps=parts: [p.configure(bg=BTN_HOVER) for p in ps])
                    w.bind("<Leave>", lambda e, ps=parts: [p.configure(bg=BTN) for p in ps])
        bottom = tk.Frame(outer, bg=BG)
        bottom.pack(fill="x", pady=(8, 0))
        self.make_link(bottom, "Refresh", self.load_flights).pack(side="left")
        self.make_link(bottom, "Change key", self.change_key).pack(side="right")
        self.message = ""
        self.message_label(outer)
        self.after_build(True)

    def select_flight(self, f):
        self.flight = f
        self.cfg["code"] = f.get("code")
        save_config(self.cfg)
        self.status = None
        self.ev = None
        self.message = ""
        self.show_main()
        self.refresh_status(once=True)
        self.refresh_event(once=True)

    def show_main(self):
        if not self.flight:
            self.show_flights()
            return
        self.view = "main"
        small = self.compact
        outer = self.frame()
        self.header(outer, self.flight_title(self.flight), self.flight_route(self.flight),
                    links=[("Flights", self.show_flights), ("Bigger" if small else "Smaller", self.toggle_size)])
        if not small:
            self.channel_label = tk.Label(outer, text="", fg=MUTED, bg=BG, font=("Segoe UI", 9), anchor="w")
            self.channel_label.pack(fill="x", pady=(4, 4))
        grid = tk.Frame(outer, bg=BG)
        grid.pack(fill="x", pady=(4, 0) if small else 0)
        self.track_buttons = {}
        available = {}
        if self.status:
            available = {t.get("id"): t.get("available") for t in self.status.get("tracks", [])}
        for i, (tid, label) in enumerate(TRACKS):
            ok = available.get(tid, True)
            b = self.make_button(grid, label, lambda t=tid: self.play(t), small=small, enabled=ok)
            b.grid(row=i // 3, column=i % 3, sticky="ew", padx=1 if small else 2, pady=1 if small else 2)
            self.track_buttons[tid] = b
        for c in range(3):
            grid.columnconfigure(c, weight=1, uniform="t")
        self.vol_value = None
        if not small:
            vol = tk.Frame(outer, bg=BG)
            vol.pack(fill="x", pady=(8, 0))
            tk.Label(vol, text="Volume", fg=MUTED, bg=BG, font=("Segoe UI", 9)).pack(side="left")
            self.vol_value = tk.Label(vol, text=str(self.vol_level), fg=TEXT, bg=BG, font=("Segoe UI Semibold", 9), width=3)
            self.vol_value.pack(side="right")
            self.volume = tk.Scale(vol, from_=0, to=100, orient="horizontal", showvalue=False, bg=BG, fg=TEXT,
                                   troughcolor=BTN, activebackground=RED, highlightthickness=0, bd=0,
                                   sliderrelief="flat", sliderlength=14, width=10, length=170)
            self.volume.set(self.vol_level)
            self.volume.configure(command=self.set_volume)
            self.volume.bind("<ButtonPress-1>", lambda e: setattr(self, "vol_dragging", True))
            self.volume.bind("<ButtonRelease-1>", lambda e: setattr(self, "vol_dragging", False))
            self.volume.pack(side="right", padx=6)
        bottom = tk.Frame(outer, bg=BG)
        bottom.pack(fill="x", pady=(4, 0) if small else (8, 0))
        self.now_playing = tk.Label(bottom, text="", fg=MUTED, bg=BG, font=("Segoe UI", 8 if small else 9), anchor="w")
        self.now_playing.pack(side="left")
        self.make_button(bottom, "Stop", self.stop, color=RED, hover=RED_DARK, small=small).pack(side="right")
        if not small:
            self.make_button(bottom, "Leave", self.leave).pack(side="right", padx=(0, 4))
        self.message_label(outer, small)
        self.ev_frame = None
        if not small and self.flight.get("event") and self.event:
            self.ev_frame = tk.Frame(outer, bg=BG)
            self.ev_frame.pack(fill="x")
            self.draw_event()
        if not small:
            hint = "Hotkey busy, close with X" if self.hotkey_busy else "Ctrl+Shift+A to hide or show"
            tk.Label(outer, text=hint, fg=RED if self.hotkey_busy else MUTED, bg=BG, font=("Segoe UI", 8), anchor="w").pack(fill="x", pady=(8, 0))
        self.show_status()
        self.after_build(True)

    def show_status(self):
        if self.view != "main":
            return
        st = self.status or {}
        mine = bool(st.get("this_flight"))
        playing = st.get("track") if mine else None
        for tid, b in self.track_buttons.items():
            if not b.enabled:
                continue
            b.base_color = RED if tid == playing else BTN
            b.configure(bg=b.base_color)
        if st.get("playing") and mine:
            self.now_playing.configure(text="Playing " + dict(TRACKS).get(st.get("track"), st.get("track_label") or ""), fg=TEXT)
        elif st.get("playing"):
            self.now_playing.configure(text="Busy with " + str(st.get("flight") or "another flight"), fg=MUTED)
        else:
            self.now_playing.configure(text="Nothing playing", fg=MUTED)
        if getattr(self, "channel_label", None) is not None and self.channel_label.winfo_exists():
            if st.get("connected") and st.get("channel"):
                self.channel_label.configure(text="In " + st.get("channel"), fg=GREEN)
            else:
                self.channel_label.configure(text="Join a voice channel, then pick a track", fg=MUTED)
        if not self.vol_dragging and self.vol_job is None and "volume" in st:
            try:
                self.vol_level = int(st.get("volume"))
            except (TypeError, ValueError):
                pass
            if self.vol_value is not None and self.vol_value.winfo_exists():
                self.volume.configure(command="")
                self.volume.set(self.vol_level)
                self.vol_value.configure(text=str(self.vol_level))
                self.volume.configure(command=self.set_volume)

    def status_done(self, seq):
        def done(data, err):
            self.status_loading = False
            if seq != self.status_seq:
                return
            if err:
                self.status_fails += 1
            else:
                self.status_fails = 0
            self.status_loaded(data, err)
        return done

    def status_loaded(self, data, err):
        if err:
            if self.handle_auth(err):
                return
            if err.status == 404:
                self.flight = None
                self.cfg.pop("code", None)
                save_config(self.cfg)
                self.load_flights()
            return
        old = {t.get("id"): t.get("available") for t in (self.status or {}).get("tracks", [])}
        self.status = data
        new = {t.get("id"): t.get("available") for t in data.get("tracks", [])}
        if self.view == "main" and old != new:
            self.show_main()
        else:
            self.show_status()

    def refresh_status(self, once=False):
        if self.flight and self.visible and self.view == "main" and not self.busy and not self.status_loading:
            self.status_loading = True
            code = self.flight.get("code", "")
            self.run_bg(self.call("GET", "/api/overlay/audio?code=" + urllib.parse.quote(code), timeout=10),
                        self.status_done(self.status_seq))
        if not once:
            self.root.after(20000 if self.status_fails >= 3 else 5000, self.refresh_status)

    def action(self, name, body, working):
        if self.busy or not self.flight:
            return
        self.busy = True
        self.status_seq += 1
        body = dict(body)
        body["code"] = self.flight.get("code", "")
        if working:
            self.set_message(working)
        self.run_bg(self.call("POST", "/api/overlay/audio/" + name, body, timeout=40), self.action_done)

    def action_done(self, data, err):
        self.busy = False
        self.status_seq += 1
        if err:
            if self.handle_auth(err):
                return
            self.set_message(err.message, True)
            return
        self.set_message("")
        self.status_loaded(data, None)

    def play(self, tid):
        self.action("play", {"track": tid, "volume": self.vol_level}, "Starting")

    def stop(self):
        self.action("stop", {}, "")

    def leave(self):
        self.action("leave", {}, "")

    def set_volume(self, v):
        self.vol_level = int(float(v))
        if self.vol_value is not None:
            self.vol_value.configure(text=str(self.vol_level))
        if self.vol_job is not None:
            self.root.after_cancel(self.vol_job)
        self.vol_job = self.root.after(350, self.send_volume)

    def send_volume(self):
        self.vol_job = None
        if not self.flight:
            return
        body = {"code": self.flight.get("code", ""), "volume": self.vol_level}
        self.status_seq += 1
        self.run_bg(self.call("POST", "/api/overlay/audio/volume", body), self.volume_done)

    def volume_done(self, data, err):
        if err:
            if self.handle_auth(err):
                return
            if err.status != 409:
                self.set_message(err.message, True)

    def dep(self):
        ids = [d.get("id") for d in (self.event or {}).get("deps", [])]
        saved = self.cfg.get("dep")
        if saved in ids:
            return saved
        return (self.event or {}).get("default_dep") or (ids[0] if ids else "")

    def set_dep(self, dep):
        if dep == self.dep():
            return
        self.cfg["dep"] = dep
        save_config(self.cfg)
        self.ev = None
        self.confirm_open = None
        if self.view == "crew":
            self.show_crew()
            self.run_search()
        else:
            self.draw_event()
            self.refresh_event(once=True)

    def section(self, parent, text):
        tk.Label(parent, text=text.upper(), fg=MUTED, bg=BG, font=("Segoe UI Semibold", 8), anchor="w").pack(fill="x", pady=(12, 4))

    def dep_switch(self, parent):
        self.section(parent, "Departure")
        row = tk.Frame(parent, bg=BG)
        row.pack(fill="x")
        cur = self.dep()
        deps = (self.event or {}).get("deps", [])
        for i, d in enumerate(deps):
            on = d.get("id") == cur
            b = self.make_button(row, d.get("departs", ""), lambda x=d.get("id"): self.set_dep(x), color=WHITE if on else BTN,
                                 hover=WHITE if on else BTN_HOVER)
            if on:
                b.configure(fg=BG, font=("Segoe UI Semibold", 9))
            b.grid(row=0, column=i, sticky="ew", padx=(0 if i == 0 else 2, 0))
            row.columnconfigure(i, weight=1, uniform="d")

    def draw_event(self):
        f = self.ev_frame
        if f is None or not f.winfo_exists():
            return
        for w in f.winfo_children():
            w.destroy()
        self.dep_switch(f)
        self.section(f, "Boarding groups")
        ev = self.ev
        if ev is None:
            tk.Label(f, text="Loading", fg=MUTED, bg=BG, font=("Segoe UI", 9), anchor="w").pack(fill="x")
            self.after_build(True)
            return
        manage = bool(ev.get("can_manage"))
        latest = None
        for g in ev.get("groups", []):
            n = g.get("n")
            row = tk.Frame(f, bg=CARD, padx=8, pady=5)
            row.pack(fill="x", pady=2)
            tk.Label(row, text="Group " + str(n), fg=TEXT, bg=CARD, font=("Segoe UI Semibold", 9)).pack(side="left")
            if g.get("open"):
                tk.Label(row, text="Open", fg=GREEN, bg=CARD, font=("Segoe UI Semibold", 9)).pack(side="right")
                if latest is None or str(g.get("opened_at") or "") > str(latest.get("opened_at") or ""):
                    latest = g
            elif manage:
                confirming = self.confirm_open == (self.dep(), n)
                ob = self.make_button(row, "Sure?" if confirming else "Open", lambda x=n: self.open_group(x), color=RED, hover=RED_DARK)
                ob.pack(side="right")
                self.make_button(row, "Ping", lambda x=n: self.ping_group(x)).pack(side="right", padx=(0, 3))
                mins = self.notice_min.get(n, 10)
                self.make_button(row, str(mins) + " min", lambda x=n: self.cycle_notice(x)).pack(side="right", padx=(0, 3))
            else:
                tk.Label(row, text="Closed", fg=MUTED, bg=CARD, font=("Segoe UI", 9)).pack(side="right")
        if latest:
            who = latest.get("opened_by") or ""
            text = "Group " + str(latest.get("n")) + " opened " + ago(latest.get("opened_at")) + (" by " + who if who else "") + "."
            tk.Label(f, text=text, fg=MUTED, bg=BG, font=("Segoe UI", 8), anchor="w").pack(fill="x", pady=(4, 0))
        self.section(f, "Pressed join server")
        joins = ev.get("joins") or []
        if not joins:
            tk.Label(f, text="Nobody yet.", fg=MUTED, bg=BG, font=("Segoe UI", 9), anchor="w").pack(fill="x")
        for j in joins[-8:]:
            row = tk.Frame(f, bg=CARD, padx=8, pady=3)
            row.pack(fill="x", pady=1)
            tk.Label(row, text=j.get("roblox") or j.get("name") or "", fg=TEXT, bg=CARD, font=("Segoe UI", 9)).pack(side="left")
            count = int(j.get("count") or 1)
            if count > 1:
                tk.Label(row, text=str(count) + " times, last " + hhmm(j.get("last")), fg=RED, bg=CARD, font=("Segoe UI Semibold", 8)).pack(side="right")
            else:
                tk.Label(row, text="Group " + str(j.get("group") or 3) + ", " + hhmm(j.get("first")), fg=MUTED, bg=CARD, font=("Segoe UI", 8)).pack(side="right")
        self.after_build(True)

    def refresh_event(self, once=False):
        want = (self.visible and self.view == "main" and self.ev_frame is not None and not self.ev_loading
                and self.flight and self.flight.get("event"))
        if want:
            self.ev_loading = True
            seq = self.ev_seq
            path = "/api/overlay/event?joins=1&dep=" + urllib.parse.quote(self.dep())
            self.run_bg(self.call("GET", path, timeout=10), lambda d, e, s=seq: self.event_loaded(d, e, s))
        if not once:
            self.root.after(10000, self.refresh_event)

    def event_loaded(self, data, err, seq):
        self.ev_loading = False
        if seq != self.ev_seq:
            return
        if err:
            if self.handle_auth(err):
                return
            return
        if data.get("dep") != self.dep():
            return
        self.ev = data
        if self.view == "main":
            self.draw_event()

    def cycle_notice(self, n):
        cur = self.notice_min.get(n, 10)
        i = NOTICE_STEPS.index(cur) if cur in NOTICE_STEPS else 0
        self.notice_min[n] = NOTICE_STEPS[(i + 1) % len(NOTICE_STEPS)]
        self.draw_event()

    def ping_group(self, n):
        if self.busy:
            return
        self.busy = True
        body = {"dep": self.dep(), "minutes": self.notice_min.get(n, 10)}
        self.set_message("Sending ping")
        self.run_bg(self.call("POST", "/api/overlay/event/groups/" + str(n) + "/notice", body, timeout=20), self.ping_done)

    def ping_done(self, data, err):
        self.busy = False
        if err:
            if self.handle_auth(err):
                return
            self.set_message(err.message, True)
            return
        self.set_message(data.get("message") or "Ping sent.")

    def open_group(self, n):
        key = (self.dep(), n)
        if self.confirm_open != key:
            self.confirm_open = key
            self.draw_event()
            self.root.after(4000, lambda: self.clear_confirm(key))
            return
        if self.busy:
            return
        self.confirm_open = None
        self.busy = True
        self.ev_seq += 1
        self.set_message("Opening group " + str(n))
        self.run_bg(self.call("POST", "/api/overlay/event/groups/" + str(n), {"dep": self.dep(), "open": True}, timeout=20), self.group_done)

    def clear_confirm(self, key):
        if self.confirm_open == key:
            self.confirm_open = None
            if self.view == "main":
                self.draw_event()

    def group_done(self, data, err):
        self.busy = False
        if err:
            if self.handle_auth(err):
                return
            self.set_message(err.message, True)
            return
        if self.ev is not None and data.get("dep") == self.dep():
            self.ev["groups"] = data.get("groups") or self.ev.get("groups")
        warning = data.get("warning") or ""
        self.set_message(warning, True) if warning else self.set_message("")
        self.draw_event()
        self.refresh_event(once=True)

    def show_crew(self):
        self.view = "crew"
        ev = self.event or {}
        outer = self.frame()
        self.header(outer, ev.get("number") or "Air Canada", (ev.get("from", "") + " to " + ev.get("to", "")) if ev.get("from") else None)
        if not ev.get("deps"):
            tk.Label(outer, text="There is no event flight right now.", fg=MUTED, bg=BG, font=("Segoe UI", 9), anchor="w").pack(fill="x", pady=(8, 0))
            self.after_build(False)
            return
        self.dep_switch(outer)
        self.section(outer, "Check a passenger")
        self.search_entry = tk.Entry(outer, bg=CARD, fg=TEXT, insertbackground=TEXT, relief="flat", font=("Consolas", 10),
                                     width=34, highlightthickness=1, highlightbackground=BTN, highlightcolor=RED)
        self.search_entry.pack(fill="x", ipady=5)
        self.search_entry.insert(0, getattr(self, "query", ""))
        self.search_entry.bind("<KeyRelease>", self.search_typed)
        self.results_frame = tk.Frame(outer, bg=BG)
        self.results_frame.pack(fill="x")
        self.message = ""
        self.message_label(outer)
        bottom = tk.Frame(outer, bg=BG)
        bottom.pack(fill="x", pady=(8, 0))
        hint = "Hotkey busy, close with X" if self.hotkey_busy else "Ctrl+Shift+A to hide or show"
        tk.Label(bottom, text=hint, fg=RED if self.hotkey_busy else MUTED, bg=BG, font=("Segoe UI", 8)).pack(side="left")
        self.make_link(bottom, "Change key", self.change_key).pack(side="right")
        self.draw_results()
        self.after_build(False)
        self.root.after(100, self.focus_search)

    def focus_search(self):
        try:
            self.root.focus_force()
            self.search_entry.focus_set()
            self.search_entry.icursor("end")
        except Exception:
            pass

    def search_typed(self, event=None):
        self.query = self.search_entry.get().strip()
        if self.search_job is not None:
            self.root.after_cancel(self.search_job)
        self.search_job = self.root.after(300, self.run_search)

    def run_search(self):
        self.search_job = None
        q = getattr(self, "query", "")
        self.search_seq += 1
        if len(q) < 2:
            self.last_results = None
            self.draw_results()
            return
        seq = self.search_seq
        path = "/api/overlay/event/search?q=" + urllib.parse.quote(q) + "&dep=" + urllib.parse.quote(self.dep())
        self.run_bg(self.call("GET", path, timeout=10), lambda d, e, s=seq: self.search_done(d, e, s))

    def search_done(self, data, err, seq):
        if seq != self.search_seq:
            return
        if err:
            if self.handle_auth(err):
                return
            self.set_message(err.message, True)
            return
        self.set_message("")
        self.last_results = data.get("results") or []
        self.draw_results()

    def result_card(self, parent, color, title, tag, lines):
        card = tk.Frame(parent, bg=color)
        card.pack(fill="x", pady=(6, 0))
        body = tk.Frame(card, bg=CARD, padx=10, pady=6)
        body.pack(fill="x", padx=(3, 0))
        top = tk.Frame(body, bg=CARD)
        top.pack(fill="x")
        tk.Label(top, text=title, fg=TEXT, bg=CARD, font=("Segoe UI Semibold", 10)).pack(side="left")
        if tag:
            tk.Label(top, text=tag, fg=MUTED, bg=BTN, font=("Segoe UI", 7), padx=4).pack(side="left", padx=(6, 0))
        for line in lines:
            tk.Label(body, text=line, fg=MUTED, bg=CARD, font=("Segoe UI", 9), anchor="w", justify="left").pack(fill="x")
        return body

    def draw_results(self):
        f = self.results_frame
        if f is None or not f.winfo_exists():
            return
        for w in f.winfo_children():
            w.destroy()
        res = self.last_results
        if res is None:
            self.after_build(False)
            return
        if not res:
            self.result_card(f, RED, "Not booked", None, ["No booking for this Roblox or Discord name."])
        for r in res:
            joined = bool(r.get("joined"))
            sig = r.get("cabin") == "signature"
            color = GREEN if joined else (GOLD if sig else BTN)
            if r.get("matched") == "discord":
                title, tag, other = r.get("discord_name"), "Discord", "Roblox: " + str(r.get("roblox") or "")
            else:
                title, tag, other = r.get("roblox"), "Roblox", "Discord: " + str(r.get("discord_name") or "")
            cabin = r.get("cabin_name") or ""
            if r.get("seat"):
                cabin += ", seat " + r.get("seat")
            cabin += ", Group " + str(r.get("group") or "")
            lines = [other, cabin]
            if r.get("other_dep"):
                lines.append("Booked on the " + str(r.get("departs") or "") + " departure")
            if joined:
                lines.append("Joined" + (", marked by " + r.get("joined_by") if r.get("joined_by") else ""))
            else:
                lines.append("Ref " + str(r.get("ref") or ""))
            body = self.result_card(f, color, title, tag, lines)
            btns = tk.Frame(body, bg=CARD)
            btns.pack(fill="x", pady=(4, 0))
            if joined:
                self.make_link(btns, "Undo", lambda ref=r.get("ref"): self.mark(ref, False)).pack(side="left")
            else:
                self.make_button(btns, "Mark joined", lambda ref=r.get("ref"): self.mark(ref, True), color=RED, hover=RED_DARK).pack(side="left")
        self.after_build(False)

    def mark(self, ref, joined):
        if self.busy:
            return
        self.busy = True
        self.run_bg(self.call("POST", "/api/overlay/event/checkin/" + urllib.parse.quote(str(ref)), {"joined": joined}, timeout=15), self.mark_done)

    def mark_done(self, data, err):
        self.busy = False
        if err:
            if self.handle_auth(err):
                return
            self.set_message(err.message, True)
            return
        self.run_search()

    def toggle_size(self):
        self.compact = not self.compact
        self.cfg["compact"] = self.compact
        save_config(self.cfg)
        self.show_main()

    def start_drag(self, event):
        self.drag_x = event.x_root - self.root.winfo_x()
        self.drag_y = event.y_root - self.root.winfo_y()

    def do_drag(self, event):
        x = event.x_root - self.drag_x
        y = event.y_root - self.drag_y
        if x == self.root.winfo_x() and y == self.root.winfo_y():
            return
        self.root.geometry("+%d+%d" % (x, y))

    def end_drag(self, event):
        self.cfg["x"] = self.root.winfo_x()
        self.cfg["y"] = self.root.winfo_y()
        save_config(self.cfg)

    def hwnd(self):
        return user32.GetParent(self.root.winfo_id()) or self.root.winfo_id()

    def after_build(self, noactivate):
        self.root.update_idletasks()
        self.apply_window_style(noactivate)

    def apply_window_style(self, noactivate=None):
        if noactivate is None:
            noactivate = bool(self.noactivate)
        self.noactivate = noactivate
        if not IS_WIN:
            self.root.lift()
            return
        GWL_EXSTYLE = -20
        WS_EX_TOPMOST = 0x00000008
        WS_EX_TOOLWINDOW = 0x00000080
        WS_EX_NOACTIVATE = 0x08000000
        h = self.hwnd()
        style = user32.GetWindowLongW(h, GWL_EXSTYLE) | WS_EX_TOPMOST | WS_EX_TOOLWINDOW
        if noactivate:
            style |= WS_EX_NOACTIVATE
        else:
            style &= ~WS_EX_NOACTIVATE
        user32.SetWindowLongW(h, GWL_EXSTYLE, style)
        self.force_top()

    def covered(self):
        h = self.hwnd()
        above = user32.GetWindow(h, 3)
        steps = 0
        while above and steps < 64:
            if user32.IsWindowVisible(above):
                return True
            above = user32.GetWindow(above, 3)
            steps += 1
        return False

    def force_top(self):
        if IS_WIN:
            HWND_TOPMOST = -1
            flags = 0x0001 | 0x0002 | 0x0010
            user32.SetWindowPos(self.hwnd(), HWND_TOPMOST, 0, 0, 0, 0, flags)
        else:
            self.root.lift()

    def keep_on_top(self):
        if self.visible:
            try:
                if not IS_WIN or self.covered():
                    self.force_top()
            except Exception:
                pass
        self.root.after(1500, self.keep_on_top)

    def toggle(self):
        if self.visible:
            self.root.withdraw()
            self.visible = False
        else:
            self.root.deiconify()
            self.root.update_idletasks()
            self.apply_window_style()
            self.visible = True
            self.refresh_status(once=True)
            self.refresh_event(once=True)

    def poll(self):
        if hotkey_state["failed"]:
            hotkey_state["failed"] = False
            self.hotkey_busy = True
            if self.view == "main" and not self.compact:
                self.show_main()
            elif self.view == "crew":
                self.show_crew()
        if hotkey_state["count"] != self.seen_hotkeys:
            self.seen_hotkeys = hotkey_state["count"]
            self.toggle()
        while True:
            try:
                done, result, err = self.results.get_nowait()
            except queue.Empty:
                break
            try:
                done(result, err)
            except Exception:
                pass
        self.root.after(50, self.poll)

    def quit(self):
        try:
            self.cfg["x"] = self.root.winfo_x()
            self.cfg["y"] = self.root.winfo_y()
            save_config(self.cfg)
        except Exception:
            pass
        self.root.destroy()

    def run(self):
        self.root.mainloop()


if __name__ == "__main__":
    if IS_WIN:
        if already_running():
            show_running_window()
            sys.exit(0)
        threading.Thread(target=hotkey_loop, daemon=True).start()
    Overlay().run()
