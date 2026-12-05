import asyncio
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import queue
import sys
import tempfile
import threading
import time
import tkinter as tk
from tkinter import messagebox, ttk
import urllib.request

try:
    import pystray
    from PIL import Image, ImageDraw
    HAS_TRAY = True
except Exception:
    HAS_TRAY = False

try:
    import pyttsx3
    HAS_PYTTSX3 = True
except Exception:
    HAS_PYTTSX3 = False

APP_DIR = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).parent
CONFIG_FILE = APP_DIR / "omnipost_client.json"

THEMES = {
    "dark": {"label": " Nocny", "bg": "#0b1120", "card": "#111827", "sub": "#0f172a", "fg": "#f8fafc", "muted": "#94a3b8", "accent": "#38bdf8", "btn": "#0284c7"},
    "light": {"label": " Dzienny", "bg": "#f1f5f9", "card": "#ffffff", "sub": "#f8fafc", "fg": "#0f172a", "muted": "#475569", "accent": "#0369a1", "btn": "#0284c7"},
    "hawaii": {"label": " Hawajski", "bg": "#fef7ed", "card": "#ffffff", "sub": "#f0fdfa", "fg": "#132a33", "muted": "#3d5a66", "accent": "#0e7490", "btn": "#e11d48"},
    "africa": {"label": " Afrykański", "bg": "#f7efe2", "card": "#fffaf2", "sub": "#f5e6d3", "fg": "#29180c", "muted": "#5e412c", "accent": "#b45309", "btn": "#c2410c"},
    "hc": {"label": " Wysoki Kontrast", "bg": "#000000", "card": "#0a0a0a", "sub": "#141414", "fg": "#ffffff", "muted": "#fde047", "accent": "#fde047", "btn": "#d97706"},
}


def load_config() -> dict:
    if CONFIG_FILE.exists():
        try:
            return json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"server_url": "http://localhost:8000", "poll_seconds": 10, "voice_enabled": True, "theme": "dark", "desk_name": "Stanowisko 1"}


def save_config(cfg: dict):
    try:
        CONFIG_FILE.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


class VoiceSpeaker:
    def __init__(self):
        self._q = queue.Queue()
        self.tts_cfg = {"enabled": True, "engine": "offline", "voice": "pl-PL-ZofiaNeural", "rate": 1.0, "volume": 90}
        self.local_enabled = True
        threading.Thread(target=self._worker, daemon=True).start()

    def update_settings(self, server_tts: dict):
        if isinstance(server_tts, dict):
            self.tts_cfg.update(server_tts)

    def speak(self, text: str):
        if text and self.local_enabled and self.tts_cfg.get("enabled", True):
            self._q.put(text)

    def _play_mp3_windows(self, path: str, volume_pct: int):
        import ctypes
        winmm = ctypes.windll.winmm
        alias = f"omnipost_{int(time.time() * 1000)}"
        winmm.mciSendStringW(f'open "{path}" type mpegvideo alias {alias}', None, 0, None)
        winmm.mciSendStringW(f"setaudio {alias} volume to {max(0, min(1000, int(volume_pct * 10)))}", None, 0, None)
        winmm.mciSendStringW(f"play {alias} wait", None, 0, None)
        winmm.mciSendStringW(f"close {alias}", None, 0, None)

    def _worker(self):
        while True:
            text = self._q.get()
            try:
                engine = self.tts_cfg.get("engine", "offline")
                voice = self.tts_cfg.get("voice", "pl-PL-ZofiaNeural")
                rate = float(self.tts_cfg.get("rate", 1.0))
                volume = int(self.tts_cfg.get("volume", 90))
                played = False
                if engine == "edge_tts":
                    try:
                        import edge_tts
                        tmp_mp3 = os.path.join(tempfile.gettempdir(), f"omnipost_tts_{os.getpid()}.mp3")
                        asyncio.run(edge_tts.Communicate(text, voice, rate=f"{int(round((rate - 1.0) * 100)):+d}%").save(tmp_mp3))
                        self._play_mp3_windows(tmp_mp3, volume)
                        played = True
                    except Exception:
                        played = False
                if not played and HAS_PYTTSX3:
                    eng = pyttsx3.init()
                    eng.setProperty("rate", int(175 * rate))
                    eng.setProperty("volume", max(0.0, min(1.0, volume / 100.0)))
                    eng.say(text)
                    eng.runAndWait()
            except Exception:
                pass


class OmniPostStaffApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.cfg = load_config()
        self.root.title("OmniPost AI  Asystent Pracownika Biura")
        self.root.geometry("980x700")

        self.speaker = VoiceSpeaker()
        self.speaker.local_enabled = bool(self.cfg.get("voice_enabled", True))
        self.recipients, self.zones, self.dispatches = [], [], []
        self.known_states = {}
        self.known_inbound_ids = set()
        self.first_sync_done = False
        self.tray_icon = None

        self._build_ui()
        self.apply_theme(self.cfg.get("theme", "dark"))
        self.root.protocol("WM_DELETE_WINDOW", self.hide_to_tray)

        if HAS_TRAY:
            threading.Thread(target=self._run_tray, daemon=True).start()
        threading.Thread(target=self._poll_loop, daemon=True).start()

    def _api_call(self, path: str, payload: dict = None) -> dict:
        base = self.cfg.get("server_url", "http://localhost:8000").rstrip("/")
        url = f"{base}/omnipost-portal/office{path}"
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        req = urllib.request.Request(url, data=data, headers=headers, method="POST" if data is not None else "GET")
        with urllib.request.urlopen(req, timeout=10) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def _build_ui(self):
        self.style = ttk.Style()
        self.style.theme_use("clam")

        self.top_bar = tk.Frame(self.root, pady=8, padx=14)
        self.top_bar.pack(fill="x")
        self.title_lbl = tk.Label(self.top_bar, text=" OmniPost & SmartShelf AI  Obsługa Biura", font=("Segoe UI", 13, "bold"))
        self.title_lbl.pack(side="left")

        right_ctrl = tk.Frame(self.top_bar)
        right_ctrl.pack(side="right")
        self.right_ctrl = right_ctrl
        tk.Label(right_ctrl, text="Motyw:", font=("Segoe UI", 9)).pack(side="left", padx=(0, 4))
        self.theme_var = tk.StringVar(value=THEMES.get(self.cfg.get("theme", "dark"), THEMES["dark"])["label"])
        self.theme_cb = ttk.Combobox(right_ctrl, textvariable=self.theme_var, state="readonly", width=18, values=[v["label"] for v in THEMES.values()])
        self.theme_cb.pack(side="left", padx=4)
        self.theme_cb.bind("<<ComboboxSelected>>", self._on_theme_change)

        self.nb = ttk.Notebook(self.root)
        self.nb.pack(fill="both", expand=True, padx=12, pady=(0, 6))

        self.tab_desk = ttk.Frame(self.nb)
        self.tab_conn = ttk.Frame(self.nb)
        self.nb.add(self.tab_desk, text=" Stanowisko i Kontrola Dokumentów")
        self.nb.add(self.tab_conn, text=" Ustawienia łączności i dźwięku")

        # PASEK ŚWIATEŁ
        lights = tk.Frame(self.tab_desk, pady=6)
        lights.pack(fill="x", padx=8)
        self.lights_frame = lights
        self.cnt_yellow = tk.StringVar(value=" Wysłano / Czeka na skan: 0")
        self.cnt_green = tk.StringVar(value=" Potwierdzone przez kamerę: 0")
        self.cnt_purple = tk.StringVar(value=" Odpowiedź adresata: 0")
        self.cnt_blue = tk.StringVar(value=" Odebrane: 0")
        for var, fg in [(self.cnt_yellow, "#facc15"), (self.cnt_green, "#22c55e"), (self.cnt_purple, "#c084fc"), (self.cnt_blue, "#38bdf8")]:
            tk.Label(lights, textvariable=var, font=("Segoe UI", 10, "bold"), fg=fg, bg="#111827", padx=12, pady=6).pack(side="left", expand=True, fill="x", padx=4)

        # FORMULARZ
        form = ttk.LabelFrame(self.tab_desk, text=" Zarejestruj dokument wkładany na półkę", padding=10)
        form.pack(fill="x", padx=8, pady=6)

        ttk.Label(form, text="Adresat:").grid(row=0, column=0, sticky="w", padx=4)
        self.rec_var = tk.StringVar()
        self.rec_combo = ttk.Combobox(form, textvariable=self.rec_var, state="readonly", width=28)
        self.rec_combo.grid(row=1, column=0, sticky="ew", padx=4)
        self.rec_combo.bind("<<ComboboxSelected>>", self._on_recipient_selected)

        ttk.Label(form, text="Przegródka:").grid(row=0, column=1, sticky="w", padx=4)
        self.zone_var = tk.StringVar()
        self.zone_combo = ttk.Combobox(form, textvariable=self.zone_var, state="readonly", width=26)
        self.zone_combo.grid(row=1, column=1, sticky="ew", padx=4)

        ttk.Label(form, text="Tytuł dokumentu:").grid(row=0, column=2, columnspan=2, sticky="w", padx=4)
        self.title_var = tk.StringVar()
        ttk.Entry(form, textvariable=self.title_var).grid(row=1, column=2, columnspan=2, sticky="ew", padx=4)

        ttk.Label(form, text="Opis / sygnatura dokumentu:").grid(row=2, column=0, columnspan=2, sticky="w", padx=4, pady=(6, 0))
        self.notes_var = tk.StringVar()
        ttk.Entry(form, textvariable=self.notes_var).grid(row=3, column=0, columnspan=2, sticky="ew", padx=4)

        ttk.Label(form, text="Termin odbioru (RRRR-MM-DD GG:MM):").grid(row=2, column=2, sticky="w", padx=4, pady=(6, 0))
        due_box = ttk.Frame(form)
        due_box.grid(row=3, column=2, sticky="ew", padx=4)
        self.due_var = tk.StringVar()
        ttk.Entry(due_box, textvariable=self.due_var, width=17).pack(side="left", fill="x", expand=True)
        ttk.Button(due_box, text="+1h", width=4, command=lambda: self._set_due_hours(1)).pack(side="left", padx=2)
        ttk.Button(due_box, text="+3h", width=4, command=lambda: self._set_due_hours(3)).pack(side="left", padx=2)
        ttk.Button(due_box, text="Jutro", width=5, command=self._set_due_tomorrow).pack(side="left")

        tk.Button(form, text=" Zarejestruj i powiadom", bg="#16a34a", fg="#fff", font=("Segoe UI", 10, "bold"), relief="flat", padx=12, pady=6, command=self.submit_dispatch).grid(row=3, column=3, sticky="ew", padx=4)
        for c in range(4):
            form.columnconfigure(c, weight=1)

        list_box = ttk.LabelFrame(self.tab_desk, text=" Kontrola dokumentów i odpowiedzi zwrotne", padding=8)
        list_box.pack(fill="both", expand=True, padx=8, pady=6)

        act_bar = ttk.Frame(list_box)
        act_bar.pack(fill="x", pady=(0, 6))
        ttk.Button(act_bar, text=" Pobierz odpowiedzi (IMAP/TG)", command=self.sync_inbound_now).pack(side="left", padx=3)
        ttk.Button(act_bar, text=" Ponów powiadomienie", command=self.renotify_selected).pack(side="left", padx=3)
        ttk.Button(act_bar, text=" Oznacz jako odebrany", command=self.mark_selected_picked_up).pack(side="right", padx=3)

        cols = ("light", "case", "recipient", "title", "due", "last_reply")
        self.tree = ttk.Treeview(list_box, columns=cols, show="headings", height=11)
        for col, txt, w in [("light", "Sygnalizacja", 170), ("case", "Sprawa", 105), ("recipient", "Adresat", 145), ("title", "Dokument & Opis", 230), ("due", "Termin", 115), ("last_reply", "Log kamery / Odpowiedź", 240)]:
            self.tree.heading(col, text=txt)
            self.tree.column(col, width=w)
        self.tree.pack(fill="both", expand=True)

        conn = ttk.LabelFrame(self.tab_conn, text=" Konfiguracja połączenia z serwerem OmniPost", padding=16)
        conn.pack(fill="x", padx=16, pady=16)

        ttk.Label(conn, text="Adres URL serwera OmniPost (np. http://localhost:8000 lub http://192.168.1.50:8000):").grid(row=0, column=0, sticky="w", pady=4)
        self.server_var = tk.StringVar(value=self.cfg.get("server_url", "http://localhost:8000"))
        ttk.Entry(conn, textvariable=self.server_var, width=48).grid(row=1, column=0, sticky="ew", pady=(0, 10))

        ttk.Label(conn, text="Nazwa stanowiska / biura:").grid(row=2, column=0, sticky="w", pady=4)
        self.desk_var = tk.StringVar(value=self.cfg.get("desk_name", "Stanowisko 1"))
        ttk.Entry(conn, textvariable=self.desk_var, width=48).grid(row=3, column=0, sticky="ew", pady=(0, 10))

        ttk.Label(conn, text="Interwał automatycznego odświeżania (sekundy):").grid(row=4, column=0, sticky="w", pady=4)
        self.poll_var = tk.StringVar(value=str(self.cfg.get("poll_seconds", 10)))
        ttk.Entry(conn, textvariable=self.poll_var, width=16).grid(row=5, column=0, sticky="w", pady=(0, 10))

        self.voice_var = tk.BooleanVar(value=bool(self.cfg.get("voice_enabled", True)))
        ttk.Checkbutton(conn, text=" Włącz powiadomienia głosowe AI na tym komputerze", variable=self.voice_var).grid(row=6, column=0, sticky="w", pady=6)

        btn_row = ttk.Frame(conn)
        btn_row.grid(row=7, column=0, sticky="w", pady=12)
        tk.Button(btn_row, text=" Zapisz ustawienia łączności", bg="#16a34a", fg="#fff", font=("Segoe UI", 10, "bold"), relief="flat", padx=14, pady=6, command=self.save_conn_settings).pack(side="left", padx=(0, 8))
        tk.Button(btn_row, text=" Testuj połączenie", bg="#0284c7", fg="#fff", font=("Segoe UI", 10, "bold"), relief="flat", padx=14, pady=6, command=self.test_connection).pack(side="left")
        conn.columnconfigure(0, weight=1)

        self.status_var = tk.StringVar(value="Gotowy. Łączenie z serwerem...")
        self.status_lbl = tk.Label(self.root, textvariable=self.status_var, anchor="w", padx=14, pady=5)
        self.status_lbl.pack(fill="x")

    def apply_theme(self, key: str):
        t = THEMES.get(key, THEMES["dark"])
        self.cfg["theme"] = key
        save_config(self.cfg)
        self.root.configure(bg=t["bg"])
        self.top_bar.configure(bg=t["card"])
        self.right_ctrl.configure(bg=t["card"])
        self.title_lbl.configure(bg=t["card"], fg=t["accent"])
        self.lights_frame.configure(bg=t["bg"])
        self.status_lbl.configure(bg=t["bg"], fg=t["muted"])
        self.style.configure("TFrame", background=t["bg"])
        self.style.configure("TLabelframe", background=t["card"], foreground=t["accent"])
        self.style.configure("TLabelframe.Label", background=t["card"], foreground=t["accent"], font=("Segoe UI", 10, "bold"))
        self.style.configure("TLabel", background=t["card"], foreground=t["fg"])
        self.style.configure("Treeview", background=t["sub"], foreground=t["fg"], fieldbackground=t["sub"], rowheight=26)
        self.style.configure("Treeview.Heading", background=t["card"], foreground=t["accent"], font=("Segoe UI", 9, "bold"))

    def _on_theme_change(self, _e=None):
        chosen = self.theme_var.get()
        for k, v in THEMES.items():
            if v["label"] == chosen:
                self.apply_theme(k)
                break

    def _set_due_hours(self, h: int):
        self.due_var.set((datetime.now() + timedelta(hours=h)).strftime("%Y-%m-%d %H:%M"))

    def _set_due_tomorrow(self):
        self.due_var.set(((datetime.now() + timedelta(days=1)).replace(hour=10, minute=0)).strftime("%Y-%m-%d %H:%M"))

    def _on_recipient_selected(self, _e=None):
        idx = self.rec_combo.current()
        if 0 <= idx < len(self.recipients):
            rid = self.recipients[idx]["id"]
            for i, z in enumerate(self.zones):
                if z.get("recipient_id") == rid:
                    self.zone_combo.current(i)
                    return

    def save_conn_settings(self):
        self.cfg["server_url"] = self.server_var.get().strip() or "http://localhost:8000"
        self.cfg["desk_name"] = self.desk_var.get().strip() or "Stanowisko 1"
        try:
            self.cfg["poll_seconds"] = max(5, int(self.poll_var.get()))
        except Exception:
            self.cfg["poll_seconds"] = 10
        self.cfg["voice_enabled"] = bool(self.voice_var.get())
        self.speaker.local_enabled = self.cfg["voice_enabled"]
        save_config(self.cfg)
        messagebox.showinfo("Zapisano", "Ustawienia łączności zostały zapisane.")
        threading.Thread(target=self.refresh_state, daemon=True).start()

    def test_connection(self):
        self.cfg["server_url"] = self.server_var.get().strip() or "http://localhost:8000"
        try:
            res = self._api_call("/api/staff/state/")
            if res.get("ok"):
                messagebox.showinfo("Połączenie OK", f"Połączono pomyślnie!\nAdresatów w bazie: {len(res.get('recipients', []))}\nAktywnych spraw: {len(res.get('dispatches', []))}")
        except Exception as exc:
            messagebox.showerror("Błąd połączenia", f"Nie udało się połączyć z serwerem:\n{exc}")

    def _light_label(self, status: str) -> str:
        if status == "confirmed_on_shelf":
            return " Kamera potwierdziła"
        if status == "picked_up":
            return " Odebrane"
        if status == "replied":
            return " Odpowiedź adresata"
        return " Wysłano / Czeka na skan"

    def refresh_state(self):
        try:
            data = self._api_call("/api/staff/state/")
            self.speaker.update_settings(data.get("tts", {}))
            self.recipients, self.zones, self.dispatches = data.get("recipients", []), data.get("zones", []), data.get("dispatches", [])
            for d in self.dispatches:
                did, st = d["id"], d["status"]
                if self.first_sync_done and did in self.known_states and self.known_states[did] != st:
                    if st == "confirmed_on_shelf":
                        self.speaker.speak(f"Zielone światło. Kamera potwierdziła dokument {d['title']} dla {d['recipient_name']}.")
                    elif st == "picked_up":
                        self.speaker.speak(f"Niebieskie światło. Dokument {d['title']} został odebrany.")
                    elif st == "replied":
                        self.speaker.speak(f"Nowa odpowiedź od {d['recipient_name']} w sprawie {d['title']}.")
                        self.root.after(0, self.show_from_tray)
                self.known_states[did] = st
            self.first_sync_done = True
            self.root.after(0, self._render_state)
        except Exception as exc:
            self.root.after(0, lambda: self.status_var.set(f"Błąd połączenia: {exc}"))

    def _render_state(self):
        cur_r = self.rec_combo.current()
        self.rec_combo["values"] = [f"{r['name']} ({r['preferred_channel']})" for r in self.recipients]
        if 0 <= cur_r < len(self.recipients):
            self.rec_combo.current(cur_r)
        elif self.recipients:
            self.rec_combo.current(0)

        cur_z = self.zone_combo.current()
        self.zone_combo["values"] = [z["label"] for z in self.zones]
        if 0 <= cur_z < len(self.zones):
            self.zone_combo.current(cur_z)

        y = g = p = b = 0
        for item in self.tree.get_children():
            self.tree.delete(item)
        for d in self.dispatches:
            st = d["status"]
            if st == "confirmed_on_shelf": g += 1
            elif st == "picked_up": b += 1
            elif st == "replied": p += 1
            else: y += 1
            msgs = d.get("messages", [])
            last_txt = f"[{msgs[-1]['channel'].upper()}] {msgs[-1]['body']}" if msgs else ""
            title_desc = f"{d['title']}  {d['notes']}" if d.get("notes") else d["title"]
            self.tree.insert("", "end", iid=str(d["id"]), values=(self._light_label(st), d["case_tag"], d["recipient_name"], title_desc, d["due_at"] or "", last_txt))

        self.cnt_yellow.set(f" Wysłano / Czeka na skan: {y}")
        self.cnt_green.set(f" Potwierdzone przez kamerę: {g}")
        self.cnt_purple.set(f" Odpowiedź adresata: {p}")
        self.cnt_blue.set(f" Odebrane: {b}")
        self.status_var.set(f"Połączono ({self.cfg.get('desk_name', 'Biuro')}  {datetime.now().strftime('%H:%M:%S')})  Spraw: {len(self.dispatches)}")

    def submit_dispatch(self):
        r_idx = self.rec_combo.current()
        title = self.title_var.get().strip()
        if not (0 <= r_idx < len(self.recipients)) or not title:
            messagebox.showwarning("Brak danych", "Wybierz adresata i wpisz tytuł dokumentu.")
            return
        z_idx = self.zone_combo.current()
        payload = {"recipient_id": self.recipients[r_idx]["id"], "zone_id": self.zones[z_idx]["id"] if 0 <= z_idx < len(self.zones) else None, "title": title, "notes": self.notes_var.get().strip(), "due_at": self.due_var.get().strip().replace(" ", "T"), "notify_now": True}

        def _work():
            try:
                res = self._api_call("/api/staff/dispatch/", payload)
                if res.get("ok"):
                    self.title_var.set("")
                    self.notes_var.set("")
                    self.speaker.speak(f"Zarejestrowano dokument {title}. Oczekiwanie na skan kamery.")
                    self.refresh_state()
            except Exception as exc:
                self.root.after(0, lambda: messagebox.showerror("Błąd sieci", str(exc)))

        threading.Thread(target=_work, daemon=True).start()

    def _selected_id(self):
        sel = self.tree.selection()
        return int(sel[0]) if sel else None

    def mark_selected_picked_up(self):
        did = self._selected_id()
        if did:
            threading.Thread(target=lambda: (self._api_call(f"/api/staff/dispatch/{did}/action/", {"action": "mark_picked_up"}), self.refresh_state()), daemon=True).start()

    def renotify_selected(self):
        did = self._selected_id()
        if did:
            threading.Thread(target=lambda: (self._api_call(f"/api/staff/dispatch/{did}/action/", {"action": "notify"}), self.refresh_state()), daemon=True).start()

    def sync_inbound_now(self):
        threading.Thread(target=lambda: (self._api_call("/api/staff/sync/", {}), self.refresh_state()), daemon=True).start()

    def _poll_loop(self):
        while True:
            self.refresh_state()
            time.sleep(max(5, int(self.cfg.get("poll_seconds", 10))))

    def _create_tray_image(self):
        img = Image.new("RGB", (64, 64), color="#0284c7")
        draw = ImageDraw.Draw(img)
        draw.rectangle([10, 16, 54, 48], fill="#f8fafc")
        draw.polygon([(10, 16), (32, 34), (54, 16)], fill="#38bdf8")
        return img

    def _run_tray(self):
        menu = pystray.Menu(
            pystray.MenuItem("Otwórz panel OmniPost", lambda: self.root.after(0, self.show_from_tray), default=True),
            pystray.MenuItem("Pobierz odpowiedzi teraz", lambda: self.sync_inbound_now()),
            pystray.MenuItem("Zakończ", lambda: self.root.after(0, self.quit_app)),
        )
        self.tray_icon = pystray.Icon("OmniPostStaff", self._create_tray_image(), "OmniPost AI  Obsługa Biura", menu)
        self.tray_icon.run()

    def hide_to_tray(self):
        self.root.withdraw() if HAS_TRAY else self.quit_app()

    def show_from_tray(self):
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()

    def quit_app(self):
        if self.tray_icon:
            try:
                self.tray_icon.stop()
            except Exception:
                pass
        self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    app = OmniPostStaffApp(root)
    root.mainloop()
