#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import os
import sys
import time
import shutil
import json
import ctypes
import threading
import subprocess
import urllib.error
import urllib.parse
import urllib.request
import winsound
from logging.handlers import RotatingFileHandler
import logging
from pathlib import Path
from tkinter import messagebox, simpledialog, filedialog
import psutil
import customtkinter as ctk
from PIL import Image, ImageDraw
import pystray


# 1. Obtener la ruta de los recursos (.ttf, .ico, etc.) en script o .exe
def get_resource_path(relative_path):
    if hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS) / relative_path
    return Path(__file__).resolve().parent / relative_path


# Cargar la fuente integrada
FONT_FILE = get_resource_path("PressStart2P-Regular.ttf")

if FONT_FILE.exists():
    try:
        ctk.FontManager.load_font(str(FONT_FILE))
        FONT_NAME = "Press Start 2P"
    except Exception:
        FONT_NAME = "Consolas"
else:
    FONT_NAME = "Consolas"

# Rutas de archivos de persistencia
BASE_DIR = Path.home()
SHORTCUTS_FILE = BASE_DIR / "discord_misiones_shortcuts.json"
CONFIG_FILE = BASE_DIR / "discord_misiones_config.json"
BACKUP_FILE = BASE_DIR / "discord_misiones_backup.json"
PROFILES_FILE = BASE_DIR / "discord_misiones_profiles.json"
SPAWNED_FILE = BASE_DIR / "discord_misiones_spawned.json"
WIKI_CACHE_FILE = BASE_DIR / "discord_misiones_wiki_cache.json"
LOG_FILE = BASE_DIR / "discord_misiones.log"

# Configuración GitHub Wiki
REPO_OWNER = "BMVanguard"
REPO_NAME = "discord-misiones-wiki"
BRANCH = "main"
DEFAULT_WIKI_URL = f"https://raw.githubusercontent.com/{REPO_OWNER}/{REPO_NAME}/{BRANCH}/games-wiki.json"
ISSUES_NEW_URL = f"https://github.com/{REPO_OWNER}/{REPO_NAME}/issues/new"

MIN_WIKI_MINUTES = 16
MAX_WIKI_MINUTES = 30

FALLBACK_WIKI_GAMES = [
    {"name": "Endfield", "exe": "endfield.exe", "folder": "win64", "minutes": 16},
    {"name": "Where Winds Meet", "exe": "wwm.exe", "folder": "win64", "minutes": 16},
    {"name": "Marvel Rivals", "exe": "rivals-win64-shipping.exe", "folder": "win64", "minutes": 16},
    {"name": "Roblox", "exe": "roblox.exe", "folder": "roblox", "minutes": 16},
    {"name": "Aniimo", "exe": "aniimo.exe", "folder": "win64", "minutes": 16},
    {"name": "Zenless Zone Zero", "exe": "zenlesszonezero.exe", "folder": "zenlesszonezero game", "minutes": 16},
    {"name": "Fortnite", "exe": "FortniteClient-Win64-Shipping.exe", "folder": "win64", "minutes": 16},
    {"name": "Genshin Impact", "exe": "GenshinImpact.exe", "folder": "Genshin Impact", "minutes": 16},
    {"name": "GODDESS OF VICTORY: NIKKE", "exe": "nikke.exe", "folder": "Win64", "minutes": 16},
    {"name": "Honkai: Star Rail", "exe": "StarRail.exe", "folder": "Games", "minutes": 16},
    {"name": "Torchlight: Infinite", "exe": "torchlight_infinite.exe", "folder": "Win64", "minutes": 16},
    {"name": "Skate", "exe": "skate.exe", "folder": "Skate", "minutes": 16},
    {"name": "REPO", "exe": "REPO.exe", "folder": "REPO", "minutes": 16},
    {"name": "VALORANT", "exe": "Valorant-Win64-Shipping.exe", "folder": "Win64", "minutes": 16},
]

# Logger rotativo
file_logger = logging.getLogger("DiscordMisionesV3")
file_logger.setLevel(logging.INFO)
if not file_logger.handlers:
    _handler = RotatingFileHandler(LOG_FILE, maxBytes=1_048_576, backupCount=3, encoding="utf-8")
    _handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
    file_logger.addHandler(_handler)


def clamp_wiki_minutes(value):
    try:
        num = int(value)
    except (TypeError, ValueError):
        return MIN_WIKI_MINUTES
    return max(MIN_WIKI_MINUTES, min(MAX_WIKI_MINUTES, num))


def normalize_wiki_entry(raw):
    if not isinstance(raw, dict):
        return None
    name = str(raw.get("name", "")).strip()
    exe = str(raw.get("exe", "")).strip()
    folder = str(raw.get("folder", "")).strip() or "Win64"
    if not name or not exe:
        return None
    if not exe.lower().endswith(".exe"):
        exe += ".exe"
    minutes = clamp_wiki_minutes(raw.get("minutes", MIN_WIKI_MINUTES))
    return {"name": name, "exe": exe, "folder": folder, "minutes": minutes}


class SingleInstanceMutex:
    """Evita que se abran dos instancias simultáneas en Windows."""

    def __init__(self, name="Global\\DiscordMisionesV3_Mutex"):
        self.name = name
        self.handle = None
        self.already_running = False

        if os.name == "nt":
            ERROR_ALREADY_EXISTS = 183
            kernel32 = ctypes.windll.kernel32
            self.handle = kernel32.CreateMutexW(None, False, self.name)
            if self.handle and ctypes.GetLastError() == ERROR_ALREADY_EXISTS:
                self.already_running = True

    def release(self):
        if os.name == "nt" and self.handle:
            try:
                ctypes.windll.kernel32.CloseHandle(self.handle)
            except Exception:
                pass
            self.handle = None


class QueueItem:
    def __init__(self, exe_name, duration_minutes=15, folder_name="Win64", status="Pendiente", remaining_seconds=None):
        self.exe_name = exe_name
        self.duration = int(duration_minutes) * 60
        self.folder_name = folder_name.strip() if folder_name.strip() else "Win64"
        self.status = status
        self.remaining_seconds = remaining_seconds

    @property
    def folder_path(self):
        return Path.home() / "Desktop" / self.folder_name

    def to_dict(self):
        return {
            "exe_name": self.exe_name,
            "duration": self.duration,
            "folder_name": self.folder_name,
            "status": self.status,
            "remaining_seconds": self.remaining_seconds,
        }

    @classmethod
    def from_dict(cls, data):
        duration_sec = int(data.get("duration", 900))
        mins = max(1, duration_sec // 60)
        item = cls(
            exe_name=data.get("exe_name", "Game.exe"),
            duration_minutes=mins,
            folder_name=data.get("folder_name", "Win64"),
            status=data.get("status", "Pendiente"),
            remaining_seconds=data.get("remaining_seconds"),
        )
        item.duration = duration_sec
        return item


class GitHubRequestDialog(ctk.CTkToplevel):
    def __init__(self, parent):
        super().__init__(parent)
        self.parent = parent
        self.title("🌐 Pedir juego en GitHub")
        self.geometry("460x360")
        self.resizable(False, False)
        self.attributes("-alpha", 0.95)

        icon_file = get_resource_path("icono.ico")
        if icon_file.exists():
            self.after(10, lambda: self.iconbitmap(str(icon_file)))

        self.transient(parent)
        self.grab_set()

        card = ctk.CTkFrame(self, corner_radius=12, border_width=1, border_color="#00E676")
        card.pack(fill="both", expand=True, padx=14, pady=14)
        card.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(
            card, text="📨 Solicitar juego (game-request)",
            font=ctk.CTkFont(family=FONT_NAME, size=10, weight="bold"), text_color="#00E676",
        ).grid(row=0, column=0, columnspan=2, padx=14, pady=(14, 10), sticky="w")

        self.name_var = ctk.StringVar()
        self.exe_var = ctk.StringVar()
        self.folder_var = ctk.StringVar(value="Win64")
        self.mins_var = ctk.StringVar(value="16")

        fields = [
            ("Juego:", self.name_var, "Ej: Wuthering Waves"),
            ("Ejecutable:", self.exe_var, "Ej: Client-Win64-Shipping.exe"),
            ("Carpeta:", self.folder_var, "Ej: Win64"),
            ("Minutos:", self.mins_var, "16 - 30"),
        ]
        for idx, (lbl, var, ph) in enumerate(fields, start=1):
            ctk.CTkLabel(card, text=lbl, font=parent.f_sub).grid(row=idx, column=0, padx=(14, 8), pady=6, sticky="w")
            ctk.CTkEntry(card, textvariable=var, placeholder_text=ph, height=32, font=parent.f_sub).grid(
                row=idx, column=1, padx=(0, 14), pady=6, sticky="ew"
            )

        btns = ctk.CTkFrame(card, fg_color="transparent")
        btns.grid(row=5, column=0, columnspan=2, padx=14, pady=(14, 12), sticky="ew")
        ctk.CTkButton(
            btns, text="Abrir Issue", height=36, fg_color="#00E676", hover_color="#00C853",
            text_color="#000000", font=parent.f_btn, command=self._submit,
        ).pack(side="left", expand=True, fill="x", padx=(0, 6))
        ctk.CTkButton(
            btns, text="Cancelar", height=36, fg_color="#2D2D2D", hover_color="#444444",
            font=parent.f_sub, command=self.destroy,
        ).pack(side="left", padx=(6, 0))

    def _submit(self):
        name = self.name_var.get().strip()
        exe = self.exe_var.get().strip()
        folder = self.folder_var.get().strip() or "Win64"
        minutes = clamp_wiki_minutes(self.mins_var.get().strip())
        if not name:
            messagebox.showwarning("Falta dato", "Escribe el nombre del juego.", parent=self)
            return
        if exe and not exe.lower().endswith(".exe"):
            exe += ".exe"

        body = (
            f"### Solicitud de juego\n"
            f"- **name:** {name}\n"
            f"- **exe:** {exe}\n"
            f"- **folder:** {folder}\n"
            f"- **minutes:** {minutes}\n"
        )
        query = urllib.parse.urlencode(
            {"title": f"[Game Request] {name}", "labels": "game-request", "body": body}
        )
        url = f"{ISSUES_NEW_URL}?{query}"
        if os.name == "nt":
            try:
                os.startfile(url)
            except Exception:
                pass
        self.parent.clipboard_clear()
        self.parent.clipboard_append(url)
        self.parent.log(f"📨 Issue preparado para {name} (URL copiada)")
        self.destroy()


class GitHubWikiWindow(ctk.CTkToplevel):
    def __init__(self, parent):
        super().__init__(parent)
        self.parent = parent
        self.title("🌐 Catálogo GitHub Wiki")
        self.geometry("760x480")
        self.attributes("-alpha", 0.95)

        icon_file = get_resource_path("icono.ico")
        if icon_file.exists():
            self.after(10, lambda: self.iconbitmap(str(icon_file)))

        self.transient(parent)

        card = ctk.CTkFrame(self, corner_radius=12, border_width=1, border_color="#333333")
        card.pack(fill="both", expand=True, padx=12, pady=12)

        top = ctk.CTkFrame(card, fg_color="transparent")
        top.pack(fill="x", padx=12, pady=(12, 6))
        ctk.CTkLabel(
            top, text="🌐 Wiki GitHub LIVE (BMVanguard/discord-misiones-wiki)",
            font=ctk.CTkFont(family=FONT_NAME, size=10, weight="bold"), text_color="#00E676",
        ).pack(side="left")
        self.status_lbl = ctk.CTkLabel(top, text=f"{len(parent.wiki_games)} juegos", font=parent.f_sub, text_color="#888888")
        self.status_lbl.pack(side="right")

        bar = ctk.CTkFrame(card, fg_color="transparent")
        bar.pack(fill="x", padx=12, pady=(0, 8))
        ctk.CTkEntry(
            bar, textvariable=parent.wiki_search_var,
            placeholder_text="Buscar zzz, wwm, nikke, starrail, repo, valorant...", height=34, font=parent.f_sub,
        ).pack(side="left", fill="x", expand=True, padx=(0, 6))
        ctk.CTkButton(
            bar, text="🔄 Refrescar", height=34, width=115, fg_color="#00E676", hover_color="#00C853",
            text_color="#000000", font=parent.f_btn, command=self._refresh,
        ).pack(side="left", padx=(0, 6))
        ctk.CTkButton(
            bar, text="📨 Pedir", height=34, width=90, fg_color="#2D2D2D", hover_color="#00E676",
            font=parent.f_sub, command=lambda: GitHubRequestDialog(self.parent),
        ).pack(side="left")

        self.scroll = ctk.CTkScrollableFrame(
            card, corner_radius=8, scrollbar_button_color="#2D2D2D", scrollbar_button_hover_color="#00E676",
        )
        self.scroll.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        self.parent.wiki_list_scroll = self.scroll
        self.parent.wiki_status_label = self.status_lbl
        self.parent.render_wiki_list()

    def _refresh(self):
        self.status_lbl.configure(text="Probando GitHub LIVE...")
        self.parent.refresh_wiki_async(force_bust=True)


class WikiCacheWindow(ctk.CTkToplevel):
    def __init__(self, parent):
        super().__init__(parent)
        self.parent = parent
        self.title("📂 Caché Local de Wiki")
        self.geometry("680x420")
        self.attributes("-alpha", 0.95)

        icon_file = get_resource_path("icono.ico")
        if icon_file.exists():
            self.after(10, lambda: self.iconbitmap(str(icon_file)))

        self.transient(parent)

        card = ctk.CTkFrame(self, corner_radius=12, border_width=1, border_color="#333333")
        card.pack(fill="both", expand=True, padx=12, pady=12)

        ctk.CTkLabel(
            card, text="📂 Caché Local (discord_misiones_wiki_cache.json)",
            font=ctk.CTkFont(family=FONT_NAME, size=10, weight="bold"), text_color="#00E676",
        ).pack(anchor="w", padx=12, pady=(12, 6))

        self.meta_box = ctk.CTkTextbox(card, height=150, font=parent.f_sub)
        self.meta_box.pack(fill="x", padx=12, pady=(0, 8))

        btns = ctk.CTkFrame(card, fg_color="transparent")
        btns.pack(fill="x", padx=12, pady=(0, 8))
        ctk.CTkButton(
            btns, text="📥 Usar caché ahora", height=34, fg_color="#00E676", hover_color="#00C853",
            text_color="#000000", font=parent.f_btn, command=self._use_cache,
        ).pack(side="left", padx=(0, 6))
        ctk.CTkButton(
            btns, text="🔄 Sobrescribir desde 🌐", height=34, fg_color="#2D2D2D", hover_color="#00E676",
            font=parent.f_sub, command=self._sync_from_wiki,
        ).pack(side="left", padx=(0, 6))
        ctk.CTkButton(
            btns, text="🧹 Borrar caché", height=34, fg_color="#7F1D1D", hover_color="#991B1B",
            font=parent.f_sub, command=self._delete_cache,
        ).pack(side="right")

        self._reload_meta()

    def _reload_meta(self):
        self.meta_box.configure(state="normal")
        self.meta_box.delete("1.0", "end")
        if not WIKI_CACHE_FILE.exists():
            self.meta_box.insert("end", "Estado: NO EXISTE\nSi falla 🌐, la app caerá al respaldo interno.")
        else:
            try:
                raw = json.loads(WIKI_CACHE_FILE.read_text(encoding="utf-8-sig"))
                games = raw.get("games", [])
                info = (
                    f"Estado: EXISTE\n"
                    f"Archivo: {WIKI_CACHE_FILE}\n"
                    f"Fuente: {raw.get('source', 'desconocida')}\n"
                    f"URL: {raw.get('source_url', '')}\n"
                    f"Descargado: {raw.get('fetched_at', 'sin fecha')}\n"
                    f"Juegos en caché: {len(games)}"
                )
                self.meta_box.insert("end", info)
            except Exception as e:
                self.meta_box.insert("end", f"Estado: CORRUPTA ({e})")
        self.meta_box.configure(state="disabled")

    def _use_cache(self):
        cached = self.parent.load_cached_wiki()
        if not cached:
            messagebox.showwarning("Sin caché", "No hay caché válida para cargar.", parent=self)
            return
        self.parent.wiki_games = cached
        self.parent.render_wiki_list()
        if self.parent.wiki_status_label and self.parent.wiki_status_label.winfo_exists():
            self.parent.wiki_status_label.configure(text=f"CACHÉ LOCAL ({len(cached)})")
        self.parent.log(f"📂 Usando caché local manualmente ({len(cached)} juegos)")
        self._reload_meta()

    def _sync_from_wiki(self):
        self.parent.refresh_wiki_async(force_bust=True)
        self.after(1400, self._reload_meta)

    def _delete_cache(self):
        if WIKI_CACHE_FILE.exists():
            WIKI_CACHE_FILE.unlink()
            self.parent.log("🧹 Caché local eliminada")
        self._reload_meta()


class ConfigDashboard(ctk.CTkToplevel):
    def __init__(self, parent):
        super().__init__(parent)
        self.parent = parent
        self.title("⚙️ Configuración")
        self.geometry("490x485")
        self.resizable(False, False)

        self.attributes("-alpha", 0.92)

        ICON_FILE = get_resource_path("icono.ico")
        if ICON_FILE.exists():
            self.after(10, lambda: self.iconbitmap(str(ICON_FILE)))

        self.transient(parent)
        self.grab_set()

        self.theme_var = ctk.StringVar(value=parent.config_data.get("theme", "Dark"))
        self.font_size_var = ctk.StringVar(value=f"{parent.base_font_size}pt")
        self.sound_enabled_var = ctk.BooleanVar(value=parent.config_data.get("sound_enabled", True))
        self.default_folder_var = ctk.StringVar(value=parent.config_data.get("default_folder", "Win64"))
        self.wiki_url_var = ctk.StringVar(value=parent.config_data.get("wiki_url", DEFAULT_WIKI_URL))
        self.clean_only_spawned_var = ctk.BooleanVar(value=parent.config_data.get("clean_only_spawned", True))
        self.silent_tray_var = ctk.BooleanVar(value=parent.config_data.get("silent_tray_popups", True))

        self.build_ui()

    def build_ui(self):
        main_frame = ctk.CTkFrame(self, corner_radius=12, border_width=1, border_color="#333333")
        main_frame.pack(fill="both", expand=True, padx=15, pady=15)

        ctk.CTkLabel(
            main_frame,
            text="⚙️ Ajustes del Sistema",
            font=ctk.CTkFont(family=FONT_NAME, size=11, weight="bold"),
            text_color=("#121212", "#00E676"),
        ).pack(anchor="w", padx=15, pady=(15, 10))

        cfg_grid = ctk.CTkFrame(main_frame, fg_color="transparent")
        cfg_grid.pack(fill="x", padx=15, pady=5)
        cfg_grid.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(cfg_grid, text="Tema visual:", font=self.parent.f_sub).grid(row=0, column=0, sticky="w", pady=6)
        ctk.CTkOptionMenu(
            cfg_grid,
            values=["Dark", "Light", "System"],
            variable=self.theme_var,
            font=self.parent.f_sub,
            dropdown_font=self.parent.f_sub,
            width=180,
            height=30,
        ).grid(row=0, column=1, sticky="e", padx=(10, 0))

        ctk.CTkLabel(cfg_grid, text="Tamaño fuente:", font=self.parent.f_sub).grid(row=1, column=0, sticky="w", pady=6)
        ctk.CTkOptionMenu(
            cfg_grid,
            values=["7pt", "8pt", "9pt", "10pt", "11pt", "12pt"],
            variable=self.font_size_var,
            font=self.parent.f_sub,
            dropdown_font=self.parent.f_sub,
            width=180,
            height=30,
        ).grid(row=1, column=1, sticky="e", padx=(10, 0))

        ctk.CTkLabel(cfg_grid, text="Carpeta default:", font=self.parent.f_sub).grid(row=2, column=0, sticky="w", pady=6)
        ctk.CTkEntry(
            cfg_grid,
            textvariable=self.default_folder_var,
            width=180,
            height=30,
            justify="center",
            font=self.parent.f_input,
        ).grid(row=2, column=1, sticky="e", padx=(10, 0))

        ctk.CTkLabel(cfg_grid, text="URL Wiki GitHub:", font=self.parent.f_sub).grid(row=3, column=0, sticky="w", pady=6)
        ctk.CTkEntry(
            cfg_grid,
            textvariable=self.wiki_url_var,
            width=240,
            height=30,
            font=self.parent.f_sub,
        ).grid(row=3, column=1, sticky="e", padx=(10, 0))

        ctk.CTkCheckBox(
            cfg_grid,
            text="Alertas sonoras",
            variable=self.sound_enabled_var,
            font=self.parent.f_sub,
        ).grid(row=4, column=0, columnspan=2, sticky="w", pady=(10, 4))

        ctk.CTkCheckBox(
            cfg_grid,
            text="Borrar solo .exe creados por la app",
            variable=self.clean_only_spawned_var,
            font=self.parent.f_sub,
        ).grid(row=5, column=0, columnspan=2, sticky="w", pady=4)

        ctk.CTkCheckBox(
            cfg_grid,
            text="Sin popups bloqueantes en tray",
            variable=self.silent_tray_var,
            font=self.parent.f_sub,
        ).grid(row=6, column=0, columnspan=2, sticky="w", pady=4)

        btn_save = ctk.CTkButton(
            main_frame,
            text="💾 Guardar y Reiniciar App",
            height=38,
            fg_color="#00E676",
            hover_color="#00C853",
            text_color="#000000",
            font=self.parent.f_btn,
            corner_radius=8,
            command=self.save_and_restart,
        )
        btn_save.pack(fill="x", padx=15, pady=(16, 10))

    def save_and_restart(self):
        wiki_url = self.wiki_url_var.get().strip() or DEFAULT_WIKI_URL
        data = {
            "theme": self.theme_var.get(),
            "font_size": int(self.font_size_var.get().replace("pt", "")),
            "sound_enabled": self.sound_enabled_var.get(),
            "default_folder": self.default_folder_var.get().strip() or "Win64",
            "wiki_url": wiki_url,
            "clean_only_spawned": self.clean_only_spawned_var.get(),
            "silent_tray_popups": self.silent_tray_var.get(),
        }
        try:
            with open(CONFIG_FILE, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=4)
        except Exception as e:
            messagebox.showerror("Error", f"No se pudo guardar la configuración: {e}")
            return

        try:
            self.parent.save_backup()
        except Exception:
            pass

        if getattr(self.parent, "tray_icon", None):
            try:
                self.parent.tray_icon.stop()
            except Exception:
                pass

        if getattr(self.parent, "mutex", None):
            self.parent.mutex.release()

        self.grab_release()
        self.destroy()

        if getattr(sys, "frozen", False):
            subprocess.Popen([sys.executable] + sys.argv[1:])
        else:
            subprocess.Popen([sys.executable, sys.argv[0]] + sys.argv[1:])

        self.parent.destroy()
        sys.exit(0)


class DiscordMisionesV3(ctk.CTk):
    def __init__(self, mutex=None):
        super().__init__()
        self.mutex = mutex

        self.title("Discord Misiones V4")
        self.geometry("990x980")
        self.attributes("-alpha", 0.90)

        ICON_FILE = get_resource_path("icono.ico")
        if ICON_FILE.exists():
            self.iconbitmap(str(ICON_FILE))

        self.config_data = self.load_config()
        ctk.set_appearance_mode(self.config_data.get("theme", "Dark"))
        ctk.set_default_color_theme("green")

        self.base_font_size = self.config_data.get("font_size", 9)
        self.update_font_objects(self.base_font_size)

        # Estado de cola y ejecución
        self.queue = []
        self.current_index = -1
        self.running = False
        self.paused = False
        self.current_process = None
        self.current_remaining_seconds = None
        self.custom_shortcuts = self.load_shortcuts()
        self.profiles = self.load_profiles()
        self.spawned_exes = self.load_spawned_exes()
        self.selected_profile_var = ctk.StringVar(value="")

        # Estado del visor GitHub Wiki y Caché separada
        self.wiki_games = self.load_cached_wiki() or [
            normalize_wiki_entry(g) for g in FALLBACK_WIKI_GAMES if normalize_wiki_entry(g)
        ]
        self.wiki_search_var = ctk.StringVar()
        self.wiki_search_var.trace_add("write", lambda *_: self.render_wiki_list())
        self.wiki_loading = False
        self.wiki_list_scroll = None
        self.wiki_status_label = None

        self._backup_lock = threading.Lock()
        self._is_quitting = False
        self.tray_icon = None

        self.exe_input_var = ctk.StringVar()
        self.time_input_var = ctk.StringVar(value="15")
        self.folder_input_var = ctk.StringVar(value=self.config_data.get("default_folder", "Win64"))

        self.main_scroll = ctk.CTkScrollableFrame(
            self,
            scrollbar_button_color="#2D2D2D",
            scrollbar_button_hover_color="#00E676",
            corner_radius=0,
        )
        self.build_ui()

        self.protocol("WM_DELETE_WINDOW", self.hide_to_tray)
        self.setup_tray()
        self.show_splash()

    def update_font_objects(self, size):
        self.f_title = ctk.CTkFont(family=FONT_NAME, size=size + 4, weight="bold")
        self.f_sub = ctk.CTkFont(family=FONT_NAME, size=size)
        self.f_btn = ctk.CTkFont(family=FONT_NAME, size=size, weight="bold")
        self.f_input = ctk.CTkFont(family=FONT_NAME, size=size + 1)

    def load_config(self):
        defaults = {
            "theme": "Dark",
            "font_size": 9,
            "sound_enabled": True,
            "default_folder": "Win64",
            "wiki_url": DEFAULT_WIKI_URL,
            "clean_only_spawned": True,
            "silent_tray_popups": True,
        }
        if CONFIG_FILE.exists():
            try:
                with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                    defaults.update(json.load(f))
            except Exception:
                pass
        return defaults

    # --- GitHub Wiki Catalog & Cache separada ---
    def _build_cache_bust_url(self, url: str) -> str:
        sep = "&" if "?" in url else "?"
        return f"{url}{sep}_ts={int(time.time())}"

    def load_cached_wiki(self):
        if not WIKI_CACHE_FILE.exists():
            return []
        try:
            data = json.loads(WIKI_CACHE_FILE.read_text(encoding="utf-8-sig"))
            raw_games = data.get("games", []) if isinstance(data, dict) else []
            parsed = [normalize_wiki_entry(g) for g in raw_games]
            return [g for g in parsed if g]
        except Exception:
            return []

    def open_wiki_window(self):
        if hasattr(self, "wiki_window") and self.wiki_window.winfo_exists():
            self.wiki_window.deiconify()
            self.wiki_window.lift()
            self.wiki_window.focus_force()
            self.render_wiki_list()
            return
        self.wiki_window = GitHubWikiWindow(self)
        self.refresh_wiki_async(force_bust=True)

    def open_cache_window(self):
        if hasattr(self, "cache_window") and self.cache_window.winfo_exists():
            self.cache_window.deiconify()
            self.cache_window.lift()
            self.cache_window.focus_force()
            return
        self.cache_window = WikiCacheWindow(self)

    def refresh_wiki_async(self, force_bust: bool = True):
        if self.wiki_loading:
            return
        self.wiki_loading = True
        base_url = (self.config_data.get("wiki_url") or DEFAULT_WIKI_URL).strip()
        target_url = self._build_cache_bust_url(base_url) if force_bust else base_url

        if self.wiki_status_label and self.wiki_status_label.winfo_exists():
            self.wiki_status_label.configure(text="Probando GitHub LIVE...")

        def worker():
            try:
                req = urllib.request.Request(
                    target_url,
                    headers={
                        "User-Agent": "Discord-Misiones-V4/1.2",
                        "Cache-Control": "no-cache, no-store, max-age=0",
                        "Pragma": "no-cache",
                    },
                )
                with urllib.request.urlopen(req, timeout=12) as resp:
                    raw_bytes = resp.read()
                payload = json.loads(raw_bytes.decode("utf-8-sig"))
                raw_games = payload.get("games", []) if isinstance(payload, dict) else []
                games = [normalize_wiki_entry(g) for g in raw_games]
                games = [g for g in games if g]
                if not games:
                    raise ValueError("Catálogo remoto vacío")

                try:
                    tmp_cache = WIKI_CACHE_FILE.with_suffix(".json.tmp")
                    tmp_cache.write_text(
                        json.dumps(
                            {
                                "source": "github_live",
                                "source_url": base_url,
                                "fetched_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                                "games": games,
                            },
                            indent=2,
                            ensure_ascii=False,
                        ),
                        encoding="utf-8",
                    )
                    os.replace(tmp_cache, WIKI_CACHE_FILE)
                except Exception:
                    pass

                self.after(0, lambda g=games: self._on_wiki_live_ok(g))
            except Exception as e:
                cached = self.load_cached_wiki()
                if cached:
                    self.after(0, lambda g=cached, err=str(e): self._on_wiki_cache_fallback(g, err))
                else:
                    fallback = [normalize_wiki_entry(g) for g in FALLBACK_WIKI_GAMES if normalize_wiki_entry(g)]
                    self.after(0, lambda g=fallback, err=str(e): self._on_wiki_builtin_fallback(g, err))

        threading.Thread(target=worker, daemon=True).start()

    def _on_wiki_live_ok(self, games):
        self.wiki_loading = False
        self.wiki_games = games
        self.render_wiki_list()
        if self.wiki_status_label and self.wiki_status_label.winfo_exists():
            self.wiki_status_label.configure(text=f"GITHUB LIVE ({len(games)})")
        self.log(f"🌐 Wiki LIVE OK ({len(games)} juegos)")

    def _on_wiki_cache_fallback(self, games, err):
        self.wiki_loading = False
        self.wiki_games = games
        self.render_wiki_list()
        if self.wiki_status_label and self.wiki_status_label.winfo_exists():
            self.wiki_status_label.configure(text=f"CACHÉ LOCAL ({len(games)})")
        self.log(f"⚠️ GitHub falló ({err}); usando CACHÉ LOCAL")

    def _on_wiki_builtin_fallback(self, games, err):
        self.wiki_loading = False
        self.wiki_games = games
        self.render_wiki_list()
        if self.wiki_status_label and self.wiki_status_label.winfo_exists():
            self.wiki_status_label.configure(text=f"RESPALDO ({len(games)})")
        self.log(f"❌ GitHub y caché fallaron ({err}); usando RESPALDO interno")

    def render_wiki_list(self):
        if not self.wiki_list_scroll or not self.wiki_list_scroll.winfo_exists():
            return
        for widget in self.wiki_list_scroll.winfo_children():
            widget.destroy()

        query = self.wiki_search_var.get().strip().lower()
        matches = [
            g
            for g in self.wiki_games
            if not query
            or query in g["name"].lower()
            or query in g["exe"].lower()
            or query in g["folder"].lower()
        ]

        if not matches:
            ctk.CTkLabel(
                self.wiki_list_scroll,
                text="Sin coincidencias en la wiki.",
                font=self.f_sub,
                text_color=("#555555", "#888888"),
            ).pack(pady=8)
            return

        for game in matches:
            row = ctk.CTkFrame(self.wiki_list_scroll, corner_radius=6)
            row.pack(fill="x", pady=2, padx=2)

            info = f"{game['name']}  |  {game['exe']}  |  {game['folder']}  |  {game['minutes']}m"
            ctk.CTkLabel(row, text=info, font=self.f_sub).pack(side="left", padx=8, pady=4)

            ctk.CTkButton(
                row,
                text="➕ Cola",
                width=82,
                height=26,
                fg_color="#00E676",
                hover_color="#00C853",
                text_color="#000000",
                font=self.f_btn,
                command=lambda g=game: self.add_wiki_game_to_queue(g),
            ).pack(side="right", padx=4, pady=3)

            ctk.CTkButton(
                row,
                text="📝 Form",
                width=64,
                height=26,
                fg_color="#2D2D2D",
                hover_color="#00E676",
                font=self.f_sub,
                command=lambda g=game: self.fill_manual_from_wiki(g),
            ).pack(side="right", padx=2, pady=3)

    def add_wiki_game_to_queue(self, game):
        mins = clamp_wiki_minutes(game.get("minutes", MIN_WIKI_MINUTES))
        self.queue.append(QueueItem(game["exe"], mins, game["folder"]))
        self.render_queue_list()
        self.save_backup()
        self.log(f"🌐 Agregado desde Wiki: {game['name']} ({game['exe']}, {mins}m)")

    def fill_manual_from_wiki(self, game):
        self.exe_input_var.set(game["exe"])
        self.folder_input_var.set(game["folder"])
        self.time_input_var.set(str(clamp_wiki_minutes(game.get("minutes", MIN_WIKI_MINUTES))))
        self.log(f"📝 Cargado en manual: {game['name']}")

    # --- Spawned tracking (limpieza segura) ---
    def load_spawned_exes(self):
        if SPAWNED_FILE.exists():
            try:
                with open(SPAWNED_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    if isinstance(data, list):
                        return data
            except Exception:
                pass
        return []

    def save_spawned_exes(self):
        try:
            with open(SPAWNED_FILE, "w", encoding="utf-8") as f:
                json.dump(list(dict.fromkeys(self.spawned_exes))[-200:], f, indent=2)
        except Exception:
            pass

    # --- Perfiles de cola ---
    def load_profiles(self):
        if PROFILES_FILE.exists():
            try:
                with open(PROFILES_FILE, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                pass
        return {}

    def save_profiles(self):
        try:
            with open(PROFILES_FILE, "w", encoding="utf-8") as f:
                json.dump(self.profiles, f, indent=4)
        except Exception as e:
            self.log(f"❌ Error guardando perfiles: {e}")

    def save_current_profile(self):
        if not self.queue:
            messagebox.showwarning("Atención", "La cola está vacía para guardar un perfil.")
            return
        name = simpledialog.askstring("Guardar perfil", "Nombre del perfil de cola:", parent=self)
        if not name or not name.strip():
            return
        name = name.strip()
        self.profiles[name] = [
            {"exe_name": it.exe_name, "duration_minutes": max(1, it.duration // 60), "folder_name": it.folder_name}
            for it in self.queue
        ]
        self.save_profiles()
        self.refresh_profile_menu(select_name=name)
        self.log(f"📁 Perfil guardado: {name}")

    def load_selected_profile(self):
        name = self.selected_profile_var.get()
        if not name or name not in self.profiles:
            return
        if self.running:
            messagebox.showwarning("Atención", "Detén la cola antes de cargar un perfil.")
            return
        self.queue = [
            QueueItem(d["exe_name"], d.get("duration_minutes", 15), d.get("folder_name", "Win64"))
            for d in self.profiles[name]
        ]
        self.current_index = -1
        self.current_remaining_seconds = None
        self.render_queue_list()
        self.save_backup()
        self.log(f"📂 Perfil cargado: {name} ({len(self.queue)} juegos)")

    def delete_selected_profile(self):
        name = self.selected_profile_var.get()
        if not name or name not in self.profiles:
            return
        if messagebox.askyesno("Eliminar perfil", f"¿Eliminar el perfil '{name}'?"):
            del self.profiles[name]
            self.save_profiles()
            self.refresh_profile_menu()
            self.log(f"🗑️ Perfil eliminado: {name}")

    def refresh_profile_menu(self, select_name=None):
        names = list(self.profiles.keys())
        if not hasattr(self, "profile_menu"):
            return
        if names:
            self.profile_menu.configure(values=names, state="normal")
            target = select_name if select_name in names else names[0]
            self.selected_profile_var.set(target)
        else:
            self.profile_menu.configure(values=["Sin perfiles"], state="disabled")
            self.selected_profile_var.set("")

    # --- System Tray ---
    def _load_tray_image(self):
        icon_file = get_resource_path("icono.ico")
        if icon_file.exists():
            try:
                return Image.open(icon_file)
            except Exception:
                pass
        img = Image.new("RGBA", (64, 64), (18, 18, 18, 255))
        draw = ImageDraw.Draw(img)
        draw.ellipse((10, 10, 54, 54), fill=(0, 230, 118, 255))
        return img

    def setup_tray(self):
        menu = pystray.Menu(
            pystray.MenuItem("Abrir Discord Misiones V4", self._tray_restore, default=True),
            pystray.MenuItem(self._tray_status_text, None, enabled=False),
            pystray.MenuItem(self._tray_pause_label, self._tray_toggle_pause),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Salir", self._tray_quit),
        )
        self.tray_icon = pystray.Icon(
            "DiscordMisionesV3",
            self._load_tray_image(),
            "Discord Misiones V4",
            menu,
        )
        threading.Thread(target=self.tray_icon.run, daemon=True).start()

    def _tray_status_text(self, item=None):
        if self.running and 0 <= self.current_index < len(self.queue):
            exe = self.queue[self.current_index].exe_name
            state = "PAUSADO" if self.paused else "Activo"
            rem = self.current_remaining_seconds
            if rem is not None:
                m, s = divmod(max(0, int(rem)), 60)
                return f"{state}: {exe} ({m:02d}:{s:02d})"
            return f"{state}: {exe}"
        return "Cola: Inactiva"

    def _tray_pause_label(self, item=None):
        return "Reanudar cola" if self.paused else "Pausar cola"

    def _tray_toggle_pause(self, icon=None, item=None):
        self.after(0, self.toggle_pause)

    def hide_to_tray(self):
        if self._is_quitting:
            return
        self.save_backup()
        self.withdraw()
        self.log("📥 Minimizado a la bandeja del sistema (2do plano)")
        self._notify_tray("Sigue corriendo en segundo plano. Clic derecho para cerrar.")

    def _notify_tray(self, msg):
        if self.tray_icon:
            try:
                self.tray_icon.notify(msg, "Discord Misiones V4")
            except Exception:
                pass

    def _tray_restore(self, icon=None, item=None):
        self.after(0, self.restore_from_tray)

    def restore_from_tray(self):
        self.deiconify()
        self.lift()
        self.focus_force()

    def _tray_quit(self, icon=None, item=None):
        self.after(0, self.quit_app)

    def quit_app(self):
        self._is_quitting = True
        self.running = False
        self.paused = False
        self.save_backup()
        if self.current_process:
            try:
                self.current_process.terminate()
            except Exception:
                pass
        if self.tray_icon:
            try:
                self.tray_icon.stop()
            except Exception:
                pass
        if self.mutex:
            self.mutex.release()
        self.destroy()
        sys.exit(0)

    # --- Backup / Recuperación ---
    def save_backup(self):
        with self._backup_lock:
            try:
                if not self.queue:
                    if BACKUP_FILE.exists():
                        BACKUP_FILE.unlink()
                    self.after(0, self.refresh_backup_button)
                    return

                items_payload = []
                for i, item in enumerate(self.queue):
                    rem = item.remaining_seconds
                    if self.running and i == self.current_index and self.current_remaining_seconds is not None:
                        rem = max(0, int(self.current_remaining_seconds))
                    d = item.to_dict()
                    d["remaining_seconds"] = rem
                    items_payload.append(d)

                payload = {
                    "saved_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                    "running": self.running,
                    "paused": self.paused,
                    "current_index": self.current_index,
                    "current_remaining_seconds": self.current_remaining_seconds,
                    "queue": items_payload,
                }

                tmp_file = BACKUP_FILE.with_suffix(".json.tmp")
                with open(tmp_file, "w", encoding="utf-8") as f:
                    json.dump(payload, f, indent=4)
                os.replace(tmp_file, BACKUP_FILE)
                self.after(0, self.refresh_backup_button)
            except Exception as e:
                self.log(f"⚠️ Error guardando backup: {e}")

    def load_backup_data(self):
        if not BACKUP_FILE.exists():
            return None
        try:
            with open(BACKUP_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            if not isinstance(data, dict) or not data.get("queue"):
                return None
            return data
        except Exception:
            return None

    def clear_backup_file(self):
        with self._backup_lock:
            try:
                if BACKUP_FILE.exists():
                    BACKUP_FILE.unlink()
            except Exception:
                pass
        self.refresh_backup_button()

    def refresh_backup_button(self):
        if not hasattr(self, "restore_backup_btn"):
            return
        data = self.load_backup_data()
        if data:
            q = data["queue"]
            idx = data.get("current_index", -1)
            rem_txt = ""
            if 0 <= idx < len(q):
                rem = q[idx].get("remaining_seconds")
                if rem is not None:
                    m, s = divmod(max(0, int(rem)), 60)
                    rem_txt = f" | {q[idx].get('exe_name')} {m:02d}:{s:02d}"
            self.restore_backup_btn.configure(state="normal", text=f"♻️ Backup ({len(q)}{rem_txt})")
        else:
            self.restore_backup_btn.configure(state="disabled", text="♻️ Sin backup")

    def restore_backup(self):
        if self.running:
            messagebox.showwarning("Atención", "Detén la cola actual antes de restaurar un backup.")
            return
        data = self.load_backup_data()
        if not data:
            self.refresh_backup_button()
            return

        restored = []
        for raw in data["queue"]:
            item = QueueItem.from_dict(raw)
            if item.status == "Ejecutando":
                item.status = "Pendiente"
            restored.append(item)

        self.queue = restored
        self.current_index = -1
        self.current_remaining_seconds = None
        self.render_queue_list()

        next_rem = next(
            (it.remaining_seconds for it in self.queue if it.remaining_seconds is not None and it.status != "Completado"),
            None,
        )
        msg = f"Se recuperaron {len(self.queue)} juegos (guardado: {data.get('saved_at', '?')})."
        if next_rem is not None:
            m, s = divmod(max(0, int(next_rem)), 60)
            self.time_label.configure(text=f"Backup listo: faltan {m:02d}:{s:02d}")
            msg += f"\nTiempo exacto restante: {m:02d}:{s:02d}."
        self.log(f"♻️ {msg.replace(chr(10), ' ')}")
        messagebox.showinfo("Backup recuperado", msg)

    # --- Splash & UI ---
    def show_splash(self):
        self.splash_frame = ctk.CTkFrame(self, corner_radius=0)
        self.splash_frame.pack(fill="both", expand=True)

        center_card = ctk.CTkFrame(self.splash_frame, width=480, height=230, corner_radius=12, border_width=1, border_color="#333333")
        center_card.place(relx=0.5, rely=0.5, anchor="center")

        ctk.CTkLabel(center_card, text="Discord Misiones V4", font=self.f_title, text_color="#00E676").pack(pady=(35, 10))
        self.splash_status = ctk.CTkLabel(center_card, text="Cargando componentes...", font=self.f_sub, text_color=("#444444", "#888888"))
        self.splash_status.pack(pady=5)

        self.splash_progress = ctk.CTkProgressBar(center_card, progress_color="#00E676", height=10, corner_radius=5, width=320)
        self.splash_progress.pack(pady=15)
        self.splash_progress.set(0)

        threading.Thread(target=self.animate_splash, daemon=True).start()

    def animate_splash(self):
        for i in range(1, 101):
            time.sleep(0.01)
            self.after(0, self.splash_progress.set, i / 100)
            if i == 35:
                self.after(0, self.splash_status.configure, {"text": "Cargando perfiles y atajos..."})
            elif i == 75:
                self.after(0, self.splash_status.configure, {"text": "Verificando backup y wiki..."})
        self.after(0, self.finish_splash)

    def finish_splash(self):
        self.splash_frame.pack_forget()
        self.splash_frame.destroy()
        self.main_scroll.pack(fill="both", expand=True, padx=10, pady=10)
        self.refresh_backup_button()
        self.refresh_profile_menu()
        self.refresh_wiki_async(force_bust=True)
        self.log("🚀 Discord Misiones V4 iniciado")
        if self.load_backup_data():
            self.log("💾 Backup previo detectado. Pulsa 'Backup' para retomarlo.")

    def load_shortcuts(self):
        if SHORTCUTS_FILE.exists():
            try:
                with open(SHORTCUTS_FILE, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                return {}
        return {}

    def save_shortcuts(self):
        try:
            with open(SHORTCUTS_FILE, "w", encoding="utf-8") as f:
                json.dump(self.custom_shortcuts, f, indent=4)
        except Exception as e:
            self.log(f"❌ Error al guardar atajos: {e}")

    def open_config(self):
        ConfigDashboard(self)

    def build_ui(self):
        header = ctk.CTkFrame(self.main_scroll, fg_color="transparent")
        header.pack(fill="x", pady=(0, 10))

        ctk.CTkLabel(header, text="Discord Misiones V4", font=self.f_title, text_color=("#1A1A1A", "#E0E0E0")).pack(side="left", padx=(0, 5))
        ctk.CTkLabel(header, text="●", font=ctk.CTkFont(size=16), text_color="#00E676").pack(side="left", padx=5)
        ctk.CTkLabel(header, text="Ejecuta tus juegos en secuencia", font=self.f_sub, text_color=("#555555", "#888888")).pack(side="left", padx=10)

        ctk.CTkButton(
            header, text="⚙️", width=36, height=36, fg_color="transparent",
            hover_color=("#E0E0E0", "#222222"), font=ctk.CTkFont(size=16), command=self.open_config
        ).pack(side="right", padx=2)

        ctk.CTkButton(
            header, text="🌐", width=36, height=36, fg_color="transparent",
            hover_color=("#E0E0E0", "#222222"), font=ctk.CTkFont(size=16), command=self.open_wiki_window
        ).pack(side="right", padx=2)

        ctk.CTkButton(
            header, text="📂", width=36, height=36, fg_color="transparent",
            hover_color=("#E0E0E0", "#222222"), font=ctk.CTkFont(size=16), command=self.open_cache_window
        ).pack(side="right", padx=2)

        # 1. Agregar Juego (manual intacto)
        add_frame = ctk.CTkFrame(self.main_scroll, corner_radius=12, border_width=1, border_color="#333333")
        add_frame.pack(fill="x", pady=6, ipady=5)

        ctk.CTkLabel(add_frame, text="➕ Agregar juego a la cola", font=ctk.CTkFont(family=FONT_NAME, size=10, weight="bold"), text_color=("#00A859", "#00E676")).pack(anchor="w", padx=15, pady=(10, 5))

        input_grid = ctk.CTkFrame(add_frame, fg_color="transparent")
        input_grid.pack(fill="x", padx=15, pady=5)

        ctk.CTkLabel(input_grid, text="Nombre .exe:", font=self.f_sub).grid(row=0, column=0, sticky="w", pady=6)
        ctk.CTkEntry(input_grid, textvariable=self.exe_input_var, width=240, height=34, placeholder_text="Ej: Endfield.exe", justify="center", corner_radius=8, font=self.f_input).grid(row=0, column=1, sticky="w", padx=10)

        ctk.CTkLabel(input_grid, text="Duración (min):", font=self.f_sub).grid(row=1, column=0, sticky="w", pady=6)
        time_box = ctk.CTkFrame(input_grid, fg_color="transparent")
        time_box.grid(row=1, column=1, sticky="w", padx=10)

        ctk.CTkEntry(time_box, textvariable=self.time_input_var, width=70, height=34, justify="center", corner_radius=8, font=self.f_input).pack(side="left", padx=(0, 5))

        for label_text, real_mins in [("5m", 6), ("10m", 11), ("15m", 16), ("30m", 31), ("60m", 61)]:
            ctk.CTkButton(
                time_box, text=label_text, width=42, height=34, fg_color="#00E676", text_color="#000000",
                hover_color="#00C853", corner_radius=6, font=self.f_btn,
                command=lambda m=real_mins: self.time_input_var.set(str(m)),
            ).pack(side="left", padx=2)

        ctk.CTkLabel(input_grid, text="Carpeta:", font=self.f_sub).grid(row=2, column=0, sticky="w", pady=6)
        ctk.CTkEntry(input_grid, textvariable=self.folder_input_var, width=240, height=34, justify="center", corner_radius=8, font=self.f_input).grid(row=2, column=1, sticky="w", padx=10)

        btn_add_box = ctk.CTkFrame(add_frame, fg_color="transparent")
        btn_add_box.pack(anchor="w", padx=15, pady=(10, 10))

        ctk.CTkButton(btn_add_box, text="➕ Agregar a la cola", height=36, fg_color="#00E676", hover_color="#00C853", text_color="#000000", font=self.f_btn, corner_radius=8, command=self.add_to_queue).pack(side="left", padx=(0, 10))
        ctk.CTkButton(btn_add_box, text="⭐ Guardar atajo", height=36, fg_color="#00E676", hover_color="#00C853", text_color="#000000", font=self.f_btn, corner_radius=8, command=self.add_custom_shortcut).pack(side="left")

        # 2. Mis Atajos
        shortcuts_frame = ctk.CTkFrame(self.main_scroll, corner_radius=12, border_width=1, border_color="#333333")
        shortcuts_frame.pack(fill="x", pady=6)
        ctk.CTkLabel(shortcuts_frame, text="⭐ Mis atajos", font=ctk.CTkFont(family=FONT_NAME, size=10, weight="bold"), text_color=("#00A859", "#00E676")).pack(anchor="w", padx=15, pady=(10, 5))

        self.shortcuts_container = ctk.CTkScrollableFrame(shortcuts_frame, fg_color="transparent", height=45, orientation="horizontal", scrollbar_button_color="#2D2D2D", scrollbar_button_hover_color="#00E676")
        self.shortcuts_container.pack(fill="x", padx=10, pady=(0, 10))
        self.render_shortcuts()

        # 3. Cola y Perfiles
        queue_frame = ctk.CTkFrame(self.main_scroll, corner_radius=12, border_width=1, border_color="#333333")
        queue_frame.pack(fill="x", pady=6)
        ctk.CTkLabel(queue_frame, text="📋 Cola de juegos y perfiles", font=ctk.CTkFont(family=FONT_NAME, size=10, weight="bold"), text_color=("#00A859", "#00E676")).pack(anchor="w", padx=15, pady=(10, 5))

        profile_row = ctk.CTkFrame(queue_frame, fg_color="transparent")
        profile_row.pack(fill="x", padx=15, pady=(0, 4))
        ctk.CTkLabel(profile_row, text="Perfil:", font=self.f_sub).pack(side="left", padx=(0, 6))
        self.profile_menu = ctk.CTkOptionMenu(profile_row, values=["Sin perfiles"], variable=self.selected_profile_var, font=self.f_sub, dropdown_font=self.f_sub, width=190, state="disabled")
        self.profile_menu.pack(side="left", padx=3)
        ctk.CTkButton(profile_row, text="📂 Cargar", height=30, fg_color="#00E676", hover_color="#00C853", text_color="#000000", font=self.f_btn, command=self.load_selected_profile).pack(side="left", padx=3)
        ctk.CTkButton(profile_row, text="💾 Guardar perfil", height=30, fg_color="#00E676", hover_color="#00C853", text_color="#000000", font=self.f_btn, command=self.save_current_profile).pack(side="left", padx=3)
        ctk.CTkButton(profile_row, text="🗑️ Perfil", height=30, fg_color="#00E676", hover_color="#00C853", text_color="#000000", font=self.f_btn, command=self.delete_selected_profile).pack(side="left", padx=3)

        self.queue_scroll = ctk.CTkScrollableFrame(queue_frame, height=190, corner_radius=8, scrollbar_button_color="#2D2D2D", scrollbar_button_hover_color="#00E676")
        self.queue_scroll.pack(fill="x", padx=15, pady=5)

        q_btns = ctk.CTkFrame(queue_frame, fg_color="transparent")
        q_btns.pack(fill="x", padx=15, pady=(5, 10))

        self.start_btn = ctk.CTkButton(q_btns, text="▶️ Iniciar cola", height=36, fg_color="#00E676", hover_color="#00C853", text_color="#000000", font=self.f_btn, corner_radius=8, command=self.start_queue)
        self.start_btn.pack(side="left", padx=(0, 5))
        ctk.CTkButton(q_btns, text="🗑️ Eliminar último", height=36, fg_color="#00E676", hover_color="#00C853", text_color="#000000", font=self.f_btn, corner_radius=8, command=self.remove_selected).pack(side="left", padx=3)
        ctk.CTkButton(q_btns, text="🧹 Limpiar", height=36, fg_color="#00E676", hover_color="#00C853", text_color="#000000", font=self.f_btn, corner_radius=8, command=self.clear_queue).pack(side="left", padx=3)

        self.restore_backup_btn = ctk.CTkButton(q_btns, text="♻️ Sin backup", height=36, fg_color="#00E676", hover_color="#00C853", text_color="#000000", font=self.f_btn, corner_radius=8, state="disabled", command=self.restore_backup)
        self.restore_backup_btn.pack(side="right", padx=(5, 0))

        # 4. Control de Ejecución
        control_frame = ctk.CTkFrame(self.main_scroll, corner_radius=12, border_width=1, border_color="#333333")
        control_frame.pack(fill="x", pady=6)
        ctk.CTkLabel(control_frame, text="▶️ Control de ejecución", font=ctk.CTkFont(family=FONT_NAME, size=10, weight="bold"), text_color=("#00A859", "#00E676")).pack(anchor="w", padx=15, pady=(10, 5))

        self.current_games_scroll = ctk.CTkScrollableFrame(control_frame, height=85, corner_radius=8, scrollbar_button_color="#2D2D2D", scrollbar_button_hover_color="#00E676")
        self.current_games_scroll.pack(fill="x", padx=15, pady=5)

        self.current_game_label = ctk.CTkLabel(self.current_games_scroll, text="Juego actual: Ninguno", font=ctk.CTkFont(family=FONT_NAME, size=9, weight="bold"))
        self.current_game_label.pack(anchor="w", padx=5, pady=2)
        self.current_folder_label = ctk.CTkLabel(self.current_games_scroll, text="Carpeta: --", font=self.f_sub, text_color=("#555555", "#888888"))
        self.current_folder_label.pack(anchor="w", padx=5, pady=2)
        self.next_game_label = ctk.CTkLabel(self.current_games_scroll, text="Siguiente: --", font=self.f_sub, text_color=("#555555", "#888888"))
        self.next_game_label.pack(anchor="w", padx=5, pady=2)

        self.progress = ctk.CTkProgressBar(control_frame, progress_color="#00E676", height=12, corner_radius=6)
        self.progress.pack(fill="x", padx=15, pady=8)
        self.progress.set(0)

        self.time_label = ctk.CTkLabel(control_frame, text="Esperando...", font=ctk.CTkFont(family=FONT_NAME, size=9, weight="bold"), text_color=("#00A859", "#00E676"))
        self.time_label.pack(pady=2)

        ctrl_btn_frame = ctk.CTkFrame(control_frame, fg_color="transparent")
        ctrl_btn_frame.pack(pady=(5, 10))

        self.pause_btn = ctk.CTkButton(ctrl_btn_frame, text="⏸️ Pausar", height=36, fg_color="#00E676", hover_color="#00C853", text_color="#000000", font=self.f_btn, corner_radius=8, state="disabled", command=self.toggle_pause)
        self.pause_btn.pack(side="left", padx=5)
        ctk.CTkButton(ctrl_btn_frame, text="⏹️ Detener todo", height=36, fg_color="#00E676", hover_color="#00C853", text_color="#000000", font=self.f_btn, corner_radius=8, command=self.stop_queue).pack(side="left", padx=5)

        # 5. Log de Eventos
        log_frame = ctk.CTkFrame(self.main_scroll, corner_radius=12, border_width=1, border_color="#333333")
        log_frame.pack(fill="x", pady=6)

        log_header = ctk.CTkFrame(log_frame, fg_color="transparent")
        log_header.pack(fill="x", padx=15, pady=(10, 5))
        ctk.CTkLabel(log_header, text="📝 Log de eventos", font=ctk.CTkFont(family=FONT_NAME, size=10, weight="bold"), text_color=("#00A859", "#00E676")).pack(side="left")
        ctk.CTkButton(log_header, text="📤 Exportar log", height=26, fg_color="#00E676", hover_color="#00C853", text_color="#000000", font=self.f_sub, command=self.export_log).pack(side="right", padx=2)
        ctk.CTkButton(log_header, text="📋 Copiar", height=26, fg_color="#00E676", hover_color="#00C853", text_color="#000000", font=self.f_sub, command=self.copy_log).pack(side="right", padx=2)

        self.log_text = ctk.CTkTextbox(log_frame, height=110, text_color=("#007934", "#00E676"), corner_radius=8, scrollbar_button_color="#2D2D2D", scrollbar_button_hover_color="#00E676", font=self.f_sub)
        self.log_text.pack(fill="x", padx=15, pady=(0, 10))
        self.log_text.configure(state="disabled")

    def render_shortcuts(self):
        for widget in self.shortcuts_container.winfo_children():
            widget.destroy()
        if not self.custom_shortcuts:
            ctk.CTkLabel(self.shortcuts_container, text="No hay atajos guardados.", font=self.f_sub, text_color=("#555555", "#888888")).pack(anchor="w", pady=5)
            return
        for name, data in self.custom_shortcuts.items():
            btn_box = ctk.CTkFrame(self.shortcuts_container, corner_radius=6)
            btn_box.pack(side="left", padx=4, pady=2)
            ctk.CTkButton(btn_box, text=f"🎮 {name}", fg_color="transparent", hover_color=("#D0D0D0", "#333333"), font=self.f_sub, command=lambda d=data: self.use_shortcut(d)).pack(side="left", padx=(2, 0))
            ctk.CTkButton(btn_box, text="✕", width=20, fg_color="transparent", hover_color=("#C0C0C0", "#444444"), font=self.f_sub, command=lambda n=name: self.delete_shortcut(n)).pack(side="left", padx=2)

    def render_queue_list(self):
        for widget in self.queue_scroll.winfo_children():
            widget.destroy()
        if not self.queue:
            ctk.CTkLabel(self.queue_scroll, text="La cola está vacía.", font=self.f_sub, text_color=("#555555", "#888888")).pack(pady=10)
            return

        for i, item in enumerate(self.queue):
            mins = item.duration // 60
            rem_txt = ""
            if item.remaining_seconds is not None and item.status != "Completado":
                rm, rs = divmod(max(0, int(item.remaining_seconds)), 60)
                rem_txt = f" | Falta: {rm:02d}:{rs:02d}"
            row = ctk.CTkFrame(self.queue_scroll, corner_radius=6)
            row.pack(fill="x", pady=2, padx=2)

            txt = f"#{i+1} | {item.exe_name} | {item.folder_name} | {mins}m{rem_txt} | {item.status}"
            ctk.CTkLabel(row, text=txt, font=self.f_sub).pack(side="left", padx=10, pady=4)

            if not self.running:
                ctk.CTkButton(row, text="⬇️", width=30, height=24, fg_color="#2D2D2D", hover_color="#00E676", font=self.f_sub, command=lambda idx=i: self.move_item(idx, 1)).pack(side="right", padx=2)
                ctk.CTkButton(row, text="⬆️", width=30, height=24, fg_color="#2D2D2D", hover_color="#00E676", font=self.f_sub, command=lambda idx=i: self.move_item(idx, -1)).pack(side="right", padx=2)

    def move_item(self, index, delta):
        target = index + delta
        if 0 <= target < len(self.queue):
            self.queue[index], self.queue[target] = self.queue[target], self.queue[index]
            self.render_queue_list()
            self.save_backup()

    def add_custom_shortcut(self):
        exe = self.exe_input_var.get().strip()
        time_str = self.time_input_var.get().strip()
        folder = self.folder_input_var.get().strip()
        if not exe or not time_str.isdigit() or int(time_str) <= 0:
            messagebox.showwarning("Atención", "Revisa el .exe y la duración.")
            return
        if not exe.lower().endswith(".exe"):
            exe += ".exe"
        folder = folder or self.config_data.get("default_folder", "Win64")
        name = simpledialog.askstring("Nuevo atajo", "Nombre para este atajo:", parent=self)
        if name and name.strip():
            self.custom_shortcuts[name.strip()] = {"exe": exe, "time": time_str, "folder": folder}
            self.save_shortcuts()
            self.render_shortcuts()
            self.log(f"⭐ Atajo creado: {name.strip()} ({exe})")

    def use_shortcut(self, data):
        self.exe_input_var.set(data["exe"])
        self.time_input_var.set(data["time"])
        self.folder_input_var.set(data["folder"])
        self.add_to_queue()

    def delete_shortcut(self, name):
        if messagebox.askyesno("Eliminar atajo", f"¿Eliminar '{name}'?") and name in self.custom_shortcuts:
            del self.custom_shortcuts[name]
            self.save_shortcuts()
            self.render_shortcuts()

    def log(self, message):
        file_logger.info(message)
        try:
            self.log_text.configure(state="normal")
            self.log_text.insert("end", f"[{time.strftime('%H:%M:%S')}] {message}\n")
            self.log_text.see("end")
            self.log_text.configure(state="disabled")
        except Exception:
            pass

    def copy_log(self):
        content = self.log_text.get("1.0", "end").strip()
        self.clipboard_clear()
        self.clipboard_append(content)
        self.log("📋 Log copiado al portapapeles")

    def export_log(self):
        dest = filedialog.asksaveasfilename(defaultextension=".log", initialfile="discord_misiones_export.log", filetypes=[("Log files", "*.log"), ("Text", "*.txt")])
        if dest:
            shutil.copy2(LOG_FILE if LOG_FILE.exists() else BASE_DIR, dest) if LOG_FILE.exists() else Path(dest).write_text(self.log_text.get("1.0", "end"), encoding="utf-8")
            self.log(f"📤 Log exportado a {dest}")

    def add_to_queue(self):
        exe = self.exe_input_var.get().strip()
        time_str = self.time_input_var.get().strip()
        folder = self.folder_input_var.get().strip()
        if not exe or not time_str.isdigit() or int(time_str) <= 0:
            messagebox.showwarning("Atención", "Ingresa un .exe y duración válida.")
            return
        if not exe.lower().endswith(".exe"):
            exe += ".exe"
        folder = folder or self.config_data.get("default_folder", "Win64")

        self.queue.append(QueueItem(exe, int(time_str), folder))
        self.render_queue_list()
        self.save_backup()
        self.log(f"➕ Agregado: {exe} ({time_str} min)")
        self.exe_input_var.set("")
        self.folder_input_var.set(self.config_data.get("default_folder", "Win64"))

    def remove_selected(self):
        if self.queue:
            removed = self.queue.pop()
            self.log(f"🗑️ Eliminado: {removed.exe_name}")
            self.render_queue_list()
            self.save_backup()

    def clear_queue(self):
        if not self.queue:
            return
        if messagebox.askyesno("Confirmar", "¿Eliminar todos los juegos de la cola?"):
            self.queue.clear()
            self.render_queue_list()
            self.clear_backup_file()
            self.log("🧹 Cola limpiada")

    def find_wordpad(self):
        for p in [r"C:\Program Files\Windows NT\Accessories\wordpad.exe", r"C:\Windows\System32\write.exe", r"C:\Windows\notepad.exe"]:
            if os.path.exists(p):
                return p
        return None

    def create_game_exe(self, item):
        target_folder = item.folder_path
        target_folder.mkdir(parents=True, exist_ok=True)
        only_spawned = self.config_data.get("clean_only_spawned", True)

        for old_exe in target_folder.glob("*.exe"):
            old_str = str(old_exe)
            if only_spawned and old_str not in self.spawned_exes:
                continue
            try:
                for proc in psutil.process_iter(["pid", "exe"]):
                    if old_str.lower() in str(proc.info.get("exe", "")).lower():
                        proc.terminate()
                old_exe.unlink()
            except Exception:
                pass

        wordpad = self.find_wordpad()
        if not wordpad:
            self.log("❌ WordPad/Write/Notepad no encontrado")
            return None

        destino = target_folder / item.exe_name
        try:
            shutil.copy2(wordpad, destino)
            self.spawned_exes.append(str(destino))
            self.save_spawned_exes()
            return str(destino)
        except Exception as e:
            self.log(f"❌ Error creando {item.exe_name}: {e}")
            return None

    def start_queue(self):
        if self.running or not self.queue:
            return
        self.running = True
        self.paused = False
        self.start_btn.configure(state="disabled")
        self.pause_btn.configure(state="normal", text="⏸️ Pausar")
        self.render_queue_list()
        self.save_backup()
        self.log("🚀 Iniciando cola de juegos")
        threading.Thread(target=self.process_queue, daemon=True).start()

    def toggle_pause(self):
        if not self.running:
            return
        self.paused = not self.paused
        if self.paused:
            self.pause_btn.configure(text="▶️ Reanudar")
            self.time_label.configure(text="⏸️ Cola pausada")
            self.save_backup()
            self.log("⏸️ Cola pausada (tiempo conservado)")
        else:
            self.pause_btn.configure(text="⏸️ Pausar")
            self.log("▶️ Cola reanudada")

    def process_queue(self):
        for i, item in enumerate(self.queue):
            if not self.running:
                break
            if item.status == "Completado":
                continue

            self.current_index = i
            item.status = "Ejecutando"
            remaining = float(item.remaining_seconds if item.remaining_seconds is not None else item.duration)
            remaining = max(1.0, remaining)
            self.current_remaining_seconds = remaining

            self.after(0, self.render_queue_list)
            self.after(0, self.update_current_game, item)
            self.save_backup()

            exe_path = self.create_game_exe(item)
            if not exe_path:
                item.status = "Error"
                self.save_backup()
                continue

            try:
                self.log(f"▶️ Iniciando: {item.exe_name}")
                self.current_process = subprocess.Popen([exe_path], cwd=str(item.folder_path))

                last_tick = time.time()
                last_backup = last_tick

                while self.running and remaining > 0:
                    now = time.time()
                    dt = now - last_tick
                    last_tick = now

                    if not self.paused:
                        remaining = max(0.0, remaining - dt)
                        item.remaining_seconds = int(remaining)
                        self.current_remaining_seconds = remaining

                    progress_val = min(1.0, max(0.0, (item.duration - remaining) / max(1, item.duration)))
                    m, s = divmod(int(remaining), 60)
                    txt = f"{'PAUSADO ' if self.paused else ''}{m:02d}:{s:02d}"
                    self.after(0, self.update_progress, progress_val, txt)

                    if now - last_backup >= 3.0:
                        self.save_backup()
                        last_backup = now

                    time.sleep(0.4)

                if self.current_process:
                    self.current_process.terminate()
                    self.current_process = None

                if self.running and remaining <= 0:
                    item.status = "Completado"
                    item.remaining_seconds = 0
                    self.current_remaining_seconds = None
                    self.save_backup()
                    self.log(f"✅ Completado: {item.exe_name}")
                else:
                    self.save_backup()

            except Exception as e:
                self.log(f"❌ Error con {item.exe_name}: {e}")
                item.status = "Error"
                self.save_backup()

        self.running = False
        self.paused = False
        self.current_remaining_seconds = None
        self.after(0, self.queue_finished)

    def update_current_game(self, item):
        self.current_game_label.configure(text=f"Juego actual: {item.exe_name}")
        self.current_folder_label.configure(text=f"Carpeta: Desktop/{item.folder_name}")
        if self.current_index + 1 < len(self.queue):
            self.next_game_label.configure(text=f"Siguiente: {self.queue[self.current_index + 1].exe_name}")
        else:
            self.next_game_label.configure(text="Siguiente: --")

    def update_progress(self, progress_val, time_str):
        self.progress.set(progress_val)
        self.time_label.configure(text=f"Tiempo restante: {time_str}")

    def stop_queue(self):
        if not self.running:
            return
        if messagebox.askyesno("Confirmar", "¿Detener la ejecución?"):
            self.running = False
            self.paused = False
            if self.current_process:
                try:
                    self.current_process.terminate()
                except Exception:
                    pass
            self.save_backup()
            self.log("⏹️ Proceso detenido (backup guardado)")
            self.start_btn.configure(state="normal")
            self.pause_btn.configure(state="disabled", text="⏸️ Pausar")
            self.render_queue_list()

    def queue_finished(self):
        all_done = bool(self.queue) and all(it.status == "Completado" for it in self.queue)
        self.current_game_label.configure(text="Juego actual: Ninguno")
        self.current_folder_label.configure(text="Carpeta: --")
        self.progress.set(0)
        self.time_label.configure(text="Proceso finalizado")
        self.start_btn.configure(state="normal")
        self.pause_btn.configure(state="disabled", text="⏸️ Pausar")
        self.render_queue_list()

        if all_done:
            self.clear_backup_file()

        if self.config_data.get("sound_enabled", True):
            try:
                winsound.MessageBeep(winsound.MB_ICONASTERISK)
            except Exception:
                pass

        is_hidden = not self.winfo_viewable() or self.state() == "withdrawn"
        if is_hidden and self.config_data.get("silent_tray_popups", True):
            self._notify_tray("¡La cola ha finalizado!")
        else:
            messagebox.showinfo("¡Éxito!", "¡El proceso ha finalizado!")


if __name__ == "__main__":
    mutex = SingleInstanceMutex()
    if mutex.already_running:
        try:
            ctypes.windll.user32.MessageBoxW(0, "Discord Misiones V3 ya está ejecutándose.", "Discord Misiones V3", 0x40)
        except Exception:
            pass
        sys.exit(0)

    app = DiscordMisionesV3(mutex=mutex)
    app.mainloop()