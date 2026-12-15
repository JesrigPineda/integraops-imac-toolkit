"""IntegraOps Setup desktop application."""

import datetime as dt
import json
import os
from pathlib import Path
import queue
import re
import secrets
import signal
import string
import subprocess
import sys
import tempfile
import threading
import tkinter as tk
import webbrowser
from tkinter import filedialog, messagebox, ttk
from tkinter import font as tkfont

sys.path.insert(0, str(Path(__file__).resolve().parent))
from thermal_report import rpm_target
from xfce_dialog import DesktopProfileDialog
from xfce_profile import state_directory
import cinnamon_profile
from office_shortcuts import AUDIO, VIDEO, create_shortcuts
import duckstation

BASE = Path("/usr/lib/integraops-setup")
PKEXEC = "/usr/bin/pkexec"
ENGINE = str(BASE / "engine")
try:
    from _version import VERSION
except ModuleNotFoundError:
    VERSION = "desarrollo"
FAN_PROFILE = Path("/etc/integraops-hdd-fan")
FAN_UNIT = "integraops-hdd-profile.service"
FAN_STARTUP_LINK = Path("/etc/systemd/system/multi-user.target.wants") / FAN_UNIT
WIFI_REBOOT_NOTICE = "Reinicio pendiente: vuelve a abrir IntegraOps para retomar la preparación del Wi-Fi."
STA_CONFLICTS = "Paquetes STA en conflicto: "
MODULES = {
    "drivers": ("Controladores", "Revisa si el equipo reconoce sus componentes y si aparecen avisos de controladores."),
    "connectivity": ("Wi-Fi y Bluetooth", "Comprueba si están disponibles, bloqueados o conectados."),
    "system": ("Actualizaciones y Wi-Fi", "Instala actualizaciones compatibles y, si hace falta, prepara el Wi-Fi Broadcom."),
    "phones": ("iPhone, iPad y Android", "Prepara la importación de fotos y el acceso a archivos por USB."),
    "printing": ("Impresoras y escáneres", "Instala herramientas para imprimir y escanear."),
    "media": ("Formatos y multimedia", "Prepara reproductores, fotos HEIC, archivos ZIP y memorias exFAT."),
    "office": ("LibreOffice", "Prepara Writer para documentos, Calc para hojas de cálculo e Impress para presentaciones."),
    "arcade": ("Arcade · MAME", "Abre juegos de máquinas recreativas. La ROM debe ser compatible con la versión de MAME instalada."),
    "optimize": ("Memoria y espacio", "Revisa la memoria y el espacio disponible y muestra sugerencias."),
    "validate": ("Dispositivos y aplicaciones", "Comprueba servicios de impresión, dispositivos USB y si quedaron instalaciones pendientes."),
    "remote": ("Soporte remoto", "Instala la herramienta para iniciar sesiones de ayuda temporales."),
}
WRITES = {"system", "phones", "printing", "media", "office", "arcade", "remote"}
DIAGNOSTIC = frozenset({"drivers", "connectivity", "optimize", "validate"})
PROFILES = {
    "Solo diagnóstico": DIAGNOSTIC,
    "Hogar": DIAGNOSTIC | {"system", "phones", "printing", "media", "office"},
    "Oficina": DIAGNOSTIC | {"system", "printing", "office"},
}
SECTIONS = {
    "Diagnosticar el equipo": ("Revisa disco, memoria y conexiones.", "Solo diagnóstico"),
    "Configurar dispositivos": ("Prepara Wi-Fi, móviles e impresoras.", "Dispositivos"),
    "Música y vídeos": ("Elige reproductores y prepara formatos.", "Multimedia"),
    "Juegos": ("DuckStation para PlayStation 1 y MAME para arcade.", "Juegos"),
    "Preparar para casa": ("Fotos, multimedia, impresión y documentos.", "Hogar"),
    "Preparar para oficina": ("LibreOffice, impresoras y escáneres.", "Oficina"),
}
SECTION_MODULES = {
    **PROFILES,
    "Dispositivos": {"drivers", "connectivity", "system", "phones", "printing"},
    "Multimedia": {"media"},
    "Juegos": {"arcade"},
    "Personalizado": set(),
}
ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
INK = "#18252e"
MUTED = "#4d606d"
PAPER = "#f3f6f8"
SURFACE = "#ffffff"
HEADER = SURFACE
LINE = "#d6e0e6"
TINT = "#e3f2ef"
TEAL = "#086a57"
ALERT = "#9b3220"
RESULT_LINES = {
    "hardware": ("Sistema:", "Escritorio:", "product_name:", "Model name:", "Discos en bus interno:",
                 "RAM:", "RAM (", "Vida útil de la RAM:", "Vida útil de CPU y placa:",
                 "El ventilador HDD está", "El controlador applesmc no expone",
                 "La etiqueta del ventilador HDD no se pudo identificar"),
    "drivers": ("Consulta Controladores adicionales",),
    "connectivity": ("Wi-Fi:", "Bluetooth:", "Panel de red:", "Detalle de conectividad:"),
    "apply": ("Índices de APT actualizados.", "APT completó las actualizaciones", "Controlador de red",
              "Wi-Fi ya dispone", "Sin recomendación automática", "Reinicio pendiente:", "APT completó la instalación",
              "Los paquetes seleccionados ya estaban instalados."),
    "preview": (STA_CONFLICTS, "Controlador de red:", "Sistema: al autorizar", "La selección solicita", "Ya instalados:",
                "Paquetes solicitados pendientes:", "Instalación prevista con dependencias:",
                "La simulación no requiere"),
    "shortcuts": ("Acceso listo:", "Acceso pendiente:"),
    "players": ("Instalado:",),
    "system": ("Actualizaciones que siguen disponibles:",),
    "optimize": ("Revisa espacio y RAM", "Si falta memoria"),
    "validate": ("dpkg no informa", "Dispositivos Apple visibles", "Montajes MTP visibles",
                 "Escáneres detectados:", "scheduler is ", "Pruebas manuales:"),
    "fan": ("Ventilador HDD:", "Ventilador HDD restaurado", "Modo automático confirmado"),
}
ISSUE_LINES = (
    "No se pudo ", "Utilidad no disponible:", "Prueba incompleta:", "E:", "Error:",
    "Protección IntegraOps:", "Cambios bloqueados", "APT bloqueado", "APT se detuvo", "Falta:",
    "Sin candidato", "Falló la actualización", "La simulación falló",
    "Esta versión de la distribución", "Hay otra operación", "Revisión de dpkg:",
    "Control HDD:", "Control manual detenido", "Porcentaje guardado. El control manual no",
    "El ventilador HDD ya está en modo manual", "El ventilador HDD volvió a modo manual",
    "El SMC devolvió un modo de ventilador desconocido", "El SMC no confirmó el modo automático",
    "Falta temperatura válida",
    "Aviso de desgaste:", "Aviso de reserva:", "HEIF omitido:",
    "La simulación requiere cambios en paquetes existentes.",
)

STEP_GUIDANCE = {
    "smart": "Confirma que los discos estén conectados y despiertos; vuelve a ejecutar el diagnóstico.",
    "hardware": "Revisa en el registro qué lectura de hardware faltó.",
    "drivers": "Comprueba qué dispositivo aparece sin controlador antes de instalar uno.",
    "connectivity": "Comprueba que Wi-Fi y Bluetooth estén activados y vuelve a probar la conexión.",
    "preview": "Comprueba la conexión a Internet y los avisos sobre paquetes sin candidato.",
    "apply": "Revisa el aviso de APT: puede faltar conexión, autorización o alguna dependencia.",
    "system": "Si quedan paquetes pendientes, revísalos en el Gestor de actualizaciones.",
    "phones": "Conecta el dispositivo desbloqueado por USB y acepta la solicitud de confianza.",
    "printing": "Comprueba que la impresora o el escáner estén conectados y encendidos.",
    "media": "Revisa qué formatos siguen pendientes; el conversor HEIF se instala por separado.",
    "shortcuts": "Comprueba que la carpeta de escritorio esté habilitada y que las aplicaciones estén instaladas.",
    "players": "Revisa en el plan si el reproductor está disponible en los repositorios.",
    "office": "Revisa si falta Writer, Calc o Impress y vuelve a ejecutar el perfil Oficina.",
    "arcade": "Consulta si MAME está disponible en los repositorios del equipo.",
    "remote": "Si faltan los componentes de acceso remoto, revisa la instalación del módulo.",
    "optimize": "Revisa el espacio disponible, la memoria y los avisos de esta sección.",
    "validate": "Comprueba con los dispositivos conectados las pruebas señaladas como pendientes.",
}

HELP = """iPhone o iPad
Conecta un cable de datos, desbloquea el dispositivo y pulsa Confiar.
En Archivos abre el dispositivo y copia una muestra de DCIM.
Si falla, prueba un puerto directo y el ajuste Conservar originales.

Android
Desbloquea el teléfono y selecciona Transferencia de archivos (MTP)
en la notificación USB. Abre el dispositivo desde Archivos.

Impresión y escaneo
Agrega la impresora en Configuración e imprime una página de prueba.
Abre Escáner de documentos y prueba una página.

Sistema
Abre Actualizador de software (Ubuntu) o Gestor de actualizaciones
(Mint) para revisar cambios pendientes. Comprueba Wi-Fi y sonido.

Abre Herramientas para acceder a la apariencia del escritorio, el ventilador HDD y el soporte remoto."""


def important_output(key, line):
    text = line.strip()
    if not text:
        return None
    if (text.startswith(ISSUE_LINES)
            or (key in {"system", "apply", "preview"} and text.startswith("W:"))
            or (key in {"smart", "apply"} and any(phrase in text for phrase in (
                "ALERTA SMART", "SMART incompleto", "consulta SMART agotada", "consulta SMART interrumpida")))):
        return text, "alert"
    if key == "smart" and ("SMART sin alertas" in text or text.startswith(
            ("Horas de uso:", "Modelo del disco:", "Tipo de disco:", "Vida útil estimada restante:",
             "Tiempo estimado del SSD:", "Vida útil del HDD:",
             "Ciclos de encendido:", "Reserva NVMe:", "Historial SMART:"))):
        return text, ""
    if key == "hardware" and re.match(r"fan[0-9]+ \((?:HDD|hard drive|hard disk)\b", text, re.I):
        return "Ventilador HDD:" + text.partition(":")[2], ""
    if key == "fan" and text.startswith("Ventilador HDD: perfil aplicado"):
        return text.partition(" Sensores supervisados:")[0], ""
    if text.startswith(RESULT_LINES.get(key, ())):
        if text.startswith("product_name:"):
            text = "Modelo:" + text.partition(":")[2]
        elif text.startswith("Model name:"):
            text = "Procesador: " + text.partition(":")[2].strip()
        elif text.startswith("scheduler is "):
            text = ("Servicio de impresión activo." if text == "scheduler is running"
                    else "Servicio de impresión detenido.")
        attention = key == "connectivity" and any(phrase in text for phrase in ("bloqueados", "no detectó", "no está disponible", "falta el applet"))
        return text, "alert" if attention else ""
    return None


class SetupApp:
    def __init__(self, root):
        self.root = root
        self.events = queue.Queue()
        self.busy = False
        self.remaining = []
        self.done = 0
        self.total = 0
        self.selected = []
        self.resume_network = False
        self.sta_conflicts = ""
        self.network_pending = state_directory() / "wifi-reboot"
        try:
            self.boot_id = Path("/proc/sys/kernel/random/boot_id").read_text(encoding="ascii").strip()
        except OSError:
            self.boot_id = ""
        try:
            self.pending_boot_id = self.network_pending.read_text(encoding="ascii").strip()
        except (OSError, UnicodeError):
            self.pending_boot_id = ""
        self.smart = None
        self.results = []
        self.preview_output = []
        self.preview_code = None
        self.pending_review = None
        self.has_output = False
        self.remote_process = None
        self.remote_directory = None
        self.remote_dialog = None
        self.remote_code = ""
        self.fan_dialog = None
        self.fan_jobs = set()
        self.desktop_dialog = None
        self.cinnamon = cinnamon_profile.active()
        self.remote_state = tk.StringVar(root, "Sesión remota detenida")
        self.section = "Solo diagnóstico"
        self.duckstation_downloading = False
        self.options = {}
        self.checks = []

        root.title("IntegraOps Setup")
        scale = max(1, root.winfo_fpixels("1i") / 96)
        width = min(round(960 * scale), root.winfo_screenwidth() - 36)
        height = min(round(660 * scale), root.winfo_screenheight() - 64)
        root.geometry(f"{width}x{height}")
        root.minsize(min(round(740 * scale), width), min(round(530 * scale), height))
        root.configure(bg=PAPER)
        root.protocol("WM_DELETE_WINDOW", self.close)

        style = ttk.Style(root)
        style.theme_use("clam")
        font = tkfont.nametofont("TkDefaultFont")
        family = font.actual("family")
        style.configure("TFrame", background=PAPER)
        style.configure("TLabel", background=PAPER, foreground=INK)
        style.configure("Muted.TLabel", foreground=MUTED)
        style.configure("TCheckbutton", background=PAPER, foreground=INK, padding=(0, 2))
        style.configure("Surface.TFrame", background=SURFACE)
        style.configure("Surface.TLabel", background=SURFACE, foreground=INK)
        style.configure("SurfaceMuted.TLabel", background=SURFACE, foreground=MUTED)
        style.configure("SurfaceHeading.TLabel", background=SURFACE, foreground=INK,
                        font=(family, 11, "bold"))
        style.configure("Surface.TCheckbutton", background=SURFACE)
        style.map("Surface.TCheckbutton", background=[("active", PAPER)])
        style.configure("Header.TMenubutton", background=PAPER, foreground=INK,
                        arrowcolor=MUTED, bordercolor=LINE, lightcolor=PAPER,
                        darkcolor=PAPER, padding=(12, 7))
        style.map("Header.TMenubutton", background=[("active", TINT), ("pressed", LINE)])
        style.configure("TCombobox", padding=5)
        style.map("TCombobox", fieldbackground=[("readonly", SURFACE)])
        style.configure("Review.TFrame", background=TINT)
        style.configure("Review.TLabel", background=TINT, foreground=INK,
                        font=(family, 10, "bold"))
        style.configure("Review.TCheckbutton", background=TINT)
        style.configure("TButton", padding=(12, 8), background=SURFACE, foreground=INK,
                        bordercolor=LINE, lightcolor=SURFACE, darkcolor=SURFACE)
        style.map("TButton", background=[("pressed", LINE), ("active", PAPER)])
        style.configure("Primary.TButton", background=TEAL, foreground="white", padding=(16, 9),
                        bordercolor=TEAL, lightcolor=TEAL, darkcolor=TEAL, font=(family, 10, "bold"))
        style.map("Primary.TButton", background=[("disabled", "#637b76"), ("active", "#075444")])
        style.configure("TMenubutton", background=SURFACE, foreground=INK, bordercolor=LINE)
        style.configure("TNotebook", background=PAPER, bordercolor=LINE, tabmargins=(0, 0, 0, 4))
        style.configure("TNotebook.Tab", padding=(14, 8), foreground=MUTED, background=PAPER,
                        bordercolor=PAPER, lightcolor=PAPER, darkcolor=PAPER)
        style.map("TNotebook.Tab", background=[("selected", TINT), ("active", SURFACE)],
                  foreground=[("selected", INK)], expand=[("selected", (0, 0, 0, 0))])
        style.configure("Horizontal.TProgressbar", background=TEAL, troughcolor=LINE, thickness=5)

        header = tk.Frame(root, bg=HEADER, padx=24, pady=16)
        header.pack(fill="x")
        tools_button = ttk.Menubutton(header, text="Herramientas", style="Header.TMenubutton")
        tools_button.pack(side="right")
        self.tools_menu = tk.Menu(tools_button, tearoff=False)
        self.tools_menu.add_command(label="Escritorio Cinnamon" if self.cinnamon else "Escritorio XFCE",
                                    command=self.show_desktop)
        self.tools_menu.add_command(label="Ventilador HDD", command=self.show_fan)
        self.tools_menu.add_command(label="Soporte remoto", command=self.show_remote)
        self.tools_menu.add_command(label="Accesos del escritorio", command=self.desktop_shortcuts)
        self.tools_menu.add_separator()
        self.tools_menu.add_command(label="Guía rápida", command=self.help)
        tools_button.configure(menu=self.tools_menu)
        tk.Label(header, text="IntegraOps Setup", bg=HEADER, fg=INK, padx=0,
                 font=(family, 21, "bold")).pack(anchor="w")
        tk.Label(header, text="Preparación y diagnóstico del equipo", padx=0,
                 bg=HEADER, fg=MUTED).pack(anchor="w", pady=(2, 0))
        tk.Frame(root, bg=LINE, height=1).pack(fill="x")

        self.home = ttk.Frame(root, padding=(24, 16))
        self.home.columnconfigure((0, 1), weight=1, uniform="sections")
        ttk.Label(self.home, text="¿Qué quieres hacer?", font=(family, 18, "bold")).grid(
            row=0, columnspan=2, sticky="w", pady=(0, 10))
        style.configure("Section.TButton", anchor="w", justify="left", padding=(15, 12))
        for index, (title, (description, section)) in enumerate(SECTIONS.items()):
            row, column = divmod(index, 2)
            ttk.Button(self.home, text=f"{title}\n{description}", style="Section.TButton",
                       command=lambda name=section: self.open_section(name)).grid(
                           row=row + 1, column=column, sticky="nsew", padx=(0, 8), pady=(0, 8))
        ttk.Button(self.home, text="Elegir opciones manualmente",
                   command=lambda: self.open_section("Personalizado")).grid(row=4, column=0, sticky="w")
        self.home_resume = ttk.Button(self.home, text="Retomar Wi-Fi", command=self.resume_from_home)
        self.home_notice = ttk.Label(self.home, text="Reinicia el equipo para retomar la preparación del Wi-Fi.",
                                     style="Muted.TLabel")

        self.workspace = ttk.Frame(root)
        body = ttk.Frame(self.workspace, padding=(20, 16, 20, 12))
        body.pack(fill="both", expand=True)
        body.rowconfigure(0, weight=1)
        body.columnconfigure(1, weight=1)
        sidebar = tk.Frame(body, bg=SURFACE, padx=16, pady=15,
                           highlightthickness=1, highlightbackground=LINE)
        sidebar.grid(row=0, column=0, sticky="nsew", padx=(0, 14))
        sidebar.columnconfigure(0, weight=1)
        sidebar.rowconfigure(5, weight=1)
        self.home_button = ttk.Button(sidebar, text="← Inicio", command=self.show_home)
        self.home_button.grid(row=0, sticky="w", pady=(0, 9))
        self.section_title = ttk.Label(sidebar, text="Solo diagnóstico", style="SurfaceHeading.TLabel")
        self.section_title.grid(row=1, sticky="w")
        sidebar_width = 245
        self.player_options = ttk.Frame(sidebar, style="Surface.TFrame")
        self.player_options.grid(row=2, sticky="ew", pady=(6, 0))
        self.player_options.columnconfigure(0, weight=1)
        self.video_player = tk.StringVar(root, next(iter(VIDEO)))
        self.audio_player = tk.StringVar(root, next(iter(AUDIO)))
        self.player_pickers = []
        for row, (label, value, choices) in enumerate((("Vídeo", self.video_player, VIDEO),
                                                       ("Música", self.audio_player, AUDIO))):
            ttk.Label(self.player_options, text=label, style="SurfaceMuted.TLabel").grid(
                row=row * 2, column=0, sticky="w")
            player_picker = ttk.Combobox(self.player_options, textvariable=value, values=tuple(choices),
                                         state="readonly", width=23)
            player_picker.grid(row=row * 2 + 1, column=0, sticky="ew", pady=(1, 5))
            player_picker.bind("<<ComboboxSelected>>", self.selection_changed)
            self.player_pickers.append(player_picker)
        self.game_options = ttk.Frame(sidebar, style="Surface.TFrame")
        self.game_options.grid(row=3, sticky="ew", pady=(6, 0))
        self.module_toggle = ttk.Button(sidebar, text="Personalizar módulos", command=self.toggle_modules)
        self.module_toggle.grid(row=4, sticky="ew", pady=(6, 8))
        self.module_panel = ttk.Frame(sidebar, style="Surface.TFrame", width=sidebar_width)
        self.module_panel.columnconfigure(0, weight=1)
        self.module_panel.rowconfigure(0, weight=1)
        self.module_panel.grid(row=5, columnspan=2, sticky="nsew")
        self.module_panel.grid_remove()
        selection = tk.Canvas(self.module_panel, width=sidebar_width, height=1, highlightthickness=0, bg=SURFACE)
        selection.grid(row=0, column=0, sticky="nsew")
        picker = ttk.Frame(selection, style="Surface.TFrame")
        pane = selection.create_window((0, 0), anchor="nw", window=picker)
        selection.bind("<Configure>", lambda event: selection.itemconfigure(pane, width=event.width))
        picker.bind("<Configure>", lambda event: selection.configure(scrollregion=selection.bbox("all")))
        picker_bar = ttk.Scrollbar(self.module_panel, command=selection.yview)
        picker_bar.grid(row=0, column=1, sticky="ns")
        selection.configure(yscrollcommand=picker_bar.set)
        picker.configure(padding=(0, 0, 6, 0))
        for title, keys in (("Comprobaciones", DIAGNOSTIC), ("Cambios de paquetes", WRITES)):
            ttk.Label(picker, text=title, style="SurfaceHeading.TLabel").pack(anchor="w", pady=(6, 4))
            for key, (name, detail) in MODULES.items():
                if key not in keys:
                    continue
                selected = tk.BooleanVar(root, key in DIAGNOSTIC)
                self.options[key] = selected
                check = ttk.Checkbutton(picker, text=name, variable=selected, command=self.selection_changed,
                                        style="Surface.TCheckbutton")
                check.pack(anchor="w")
                self.checks.append(check)
                check.bind("<FocusIn>", lambda event: self.show_selection(selection, picker, event.widget))
                ttk.Label(picker, text=detail, style="SurfaceMuted.TLabel",
                          wraplength=sidebar_width - 36).pack(anchor="w", padx=(22, 0), pady=(0, 6))
        self.duckstation_button = ttk.Button(self.game_options, command=self.use_duckstation)
        self.duckstation_button.pack(fill="x", pady=(0, 5))
        self.arcade_check = ttk.Checkbutton(self.game_options, text="Incluir MAME", variable=self.options["arcade"],
                                           command=self.selection_changed, style="Surface.TCheckbutton")
        self.arcade_check.pack(anchor="w")
        self.checks.append(self.arcade_check)
        ttk.Button(self.game_options, text="Abrir catálogo de MAME",
                   command=lambda: webbrowser.open("https://www.mamedev.org/roms/")).pack(fill="x", pady=(5, 0))
        self.refresh_duckstation_button()
        self.prepare_shortcuts = tk.BooleanVar(root, False)
        self.shortcuts_check = ttk.Checkbutton(
            sidebar, text="Crear accesos en el escritorio", variable=self.prepare_shortcuts,
            command=self.selection_changed, style="Surface.TCheckbutton",
        )
        self.shortcuts_check.grid(row=6, sticky="w", pady=(5, 0))
        for widget in (selection, picker, *picker.winfo_children()):
            widget.bind("<Button-4>", lambda event: selection.yview_scroll(-2, "units"))
            widget.bind("<Button-5>", lambda event: selection.yview_scroll(2, "units"))
            widget.bind("<MouseWheel>", lambda event: selection.yview_scroll(-event.delta // 60, "units"))

        self.output_tabs = ttk.Notebook(body)
        self.output_tabs.grid(row=0, column=1, sticky="nsew")
        plan_pane = ttk.Frame(self.output_tabs)
        self.output_tabs.add(plan_pane, text="Qué incluye")
        self.review_actions = ttk.Frame(plan_pane, padding=(14, 10), style="Review.TFrame")
        ttk.Label(self.review_actions, text="Revisa los cambios antes de autorizarlos",
                  style="Review.TLabel").pack(anchor="w")
        self.incomplete_ok = tk.BooleanVar(root, False)
        self.incomplete_check = ttk.Checkbutton(
            self.review_actions, text="Permitir la instalación con la revisión del disco incompleta", variable=self.incomplete_ok,
            command=lambda: self.approve_button.state(["!disabled" if self.incomplete_ok.get() else "disabled"]),
            style="Review.TCheckbutton",
        )
        self.repair_sta = tk.BooleanVar(root, False)
        self.repair_check = ttk.Checkbutton(
            self.review_actions, text="Retirar los paquetes Broadcom STA indicados en el plan",
            variable=self.repair_sta, style="Review.TCheckbutton",
        )
        self.plan = self.output_view(plan_pane, "TkDefaultFont")
        self.summary = self.output_tab("Resultados", "TkDefaultFont")
        for widget in (self.plan, self.summary):
            widget.tag_configure("heading", font=(family, 11, "bold"), spacing1=6, spacing3=4)
            widget.tag_configure("alert", foreground=ALERT, spacing1=3, spacing3=3)
            widget.tag_configure("muted", foreground=MUTED)
        self.log = self.output_tab("Registro técnico", "TkFixedFont")
        self.output_tabs.enable_traversal()
        self.write_output(self.summary, [
            ("Todavía no hay un informe\n", "heading"),
            ("Inicia la revisión para ver el estado del equipo y los avisos de cada módulo.", "muted"),
        ])
        tk.Frame(self.workspace, bg=LINE, height=1).pack(fill="x")
        footer = ttk.Frame(self.workspace, padding=(20, 10, 20, 13), style="Surface.TFrame")
        footer.pack(fill="x")
        footer.columnconfigure(0, weight=1)
        self.status = tk.StringVar(root, "Listo para iniciar")
        status_line = ttk.Label(footer, textvariable=self.status, style="SurfaceMuted.TLabel")
        status_line.grid(row=0, sticky="w", pady=(0, 5))
        footer.bind("<Configure>", lambda event: status_line.configure(wraplength=max(1, event.width - 40)))
        self.progress = ttk.Progressbar(footer, mode="determinate")
        self.progress.grid(row=1, sticky="ew", pady=(0, 9))
        self.progress.grid_remove()
        controls = ttk.Frame(footer, style="Surface.TFrame")
        controls.grid(row=2, sticky="ew")
        self.start_button = ttk.Button(controls, text="Iniciar diagnóstico",
                                       style="Primary.TButton", command=self.start)
        self.start_button.pack(side="right")
        self.diagnose_button = ttk.Button(controls, text="Solo diagnóstico",
                                         command=lambda: self.start(diagnostics_only=True))
        self.resume_button = ttk.Button(controls, text="Retomar Wi-Fi",
                                        command=lambda: self.start(resume_network=True))
        self.approve_button = ttk.Button(controls, text="Autorizar cambios",
                                         style="Primary.TButton", command=lambda: self.review_changes(True))
        self.skip_button = ttk.Button(controls, text="Continuar sin aplicar",
                                      command=lambda: self.review_changes(False))
        self.save_button = ttk.Menubutton(controls, text="Exportar informe")
        self.save_menu = tk.Menu(self.save_button, tearoff=False)
        self.save_menu.add_command(label="Guardar resultados", state="disabled", command=lambda: self.save("resultados"))
        self.save_menu.add_command(label="Guardar registro técnico", command=lambda: self.save("registro-tecnico"))
        self.save_button.configure(menu=self.save_menu)
        self.save_button.pack(side="left")
        self.render_plan()
        self.show_home()
        self.update_resume_button()
        if self.pending_boot_id and self.pending_boot_id == self.boot_id:
            self.status.set("Reinicia el equipo para retomar la preparación del Wi-Fi")
        self.root.after(70, self.receive_events)

    def output_tab(self, title, font):
        pane = ttk.Frame(self.output_tabs)
        self.output_tabs.add(pane, text=title)
        return self.output_view(pane, font)

    @staticmethod
    def output_view(pane, font):
        content = ttk.Frame(pane)
        content.pack(side="top", fill="both", expand=True)
        scrollbar = ttk.Scrollbar(content)
        scrollbar.pack(side="right", fill="y")
        widget = tk.Text(content, wrap="word", state="disabled", bg=SURFACE, fg=INK,
                         relief="flat", padx=16, pady=13, spacing1=2, width=30, height=8,
                         selectbackground="#c6e6de", selectforeground=INK,
                         font=font, yscrollcommand=scrollbar.set)
        widget.pack(side="left", fill="both", expand=True)
        scrollbar.configure(command=widget.yview)
        return widget

    def chosen_modules(self):
        return [key for key in MODULES if self.options[key].get()]

    def refresh_duckstation_button(self):
        if self.duckstation_downloading:
            self.duckstation_button.configure(text="Descargando DuckStation…")
        elif duckstation.installed_path().is_file():
            self.duckstation_button.configure(text="Abrir DuckStation")
        else:
            self.duckstation_button.configure(text="Descargar DuckStation")
        self.duckstation_button.state(["disabled" if self.busy or self.duckstation_downloading else "!disabled"])

    def use_duckstation(self):
        if self.busy or self.duckstation_downloading:
            return
        path = duckstation.installed_path()
        if path.is_file():
            try:
                subprocess.Popen([str(path), "--appimage-extract-and-run"])
            except OSError as error:
                messagebox.showerror("DuckStation", str(error), parent=self.root)
            return
        self.duckstation_downloading = True
        self.refresh_duckstation_button()
        threading.Thread(target=self.download_duckstation, daemon=True).start()

    def download_duckstation(self):
        try:
            duckstation.install()
        except (OSError, ValueError, KeyError) as error:
            self.events.put(("duckstation", f"No se pudo descargar DuckStation. {error}"))
        else:
            self.events.put(("duckstation", ""))

    def show_home(self):
        if not self.busy:
            self.workspace.pack_forget()
            self.home.pack(fill="both", expand=True)

    def open_section(self, section):
        if self.busy:
            return
        title = next((title for title, (_, name) in SECTIONS.items() if name == section), section)
        self.section = section
        self.section_title.configure(text=title)
        for key, option in self.options.items():
            option.set(key in SECTION_MODULES[section])
        self.prepare_shortcuts.set(section in {"Hogar", "Oficina", "Multimedia"})
        if bool(self.module_panel.winfo_manager()) != (section == "Personalizado"):
            self.toggle_modules()
        self.home.pack_forget()
        self.workspace.pack(fill="both", expand=True)
        self.render_plan()
        self.output_tabs.select(0)
        self.start_button.focus_set()

    def resume_from_home(self):
        self.open_section("Dispositivos")
        self.start(resume_network=True)

    def toggle_modules(self):
        if self.module_panel.winfo_manager():
            self.module_panel.grid_remove()
            self.module_toggle.configure(text="Personalizar módulos")
        else:
            self.module_panel.grid()
            self.module_toggle.configure(text="Ocultar módulos")

    def selection_changed(self):
        self.render_plan()
        self.output_tabs.select(0)

    def render_plan(self):
        selected = self.chosen_modules()
        requested = [key for key in selected if key in WRITES]
        if "media" in selected:
            self.player_options.grid()
        else:
            self.player_options.grid_remove()
        if self.section == "Juegos":
            self.game_options.grid()
        else:
            self.game_options.grid_remove()
        for picker in self.player_pickers:
            picker.state(["!disabled" if "media" in selected and not self.busy else "disabled"])
        entries = [
            (f"{self.section_title.cget('text')}\n", "heading"),
        ]
        if self.section == "Juegos":
            entries.extend((
                ("\nPlayStation 1\n", "heading"),
                ("Descarga DuckStation con su botón. Al abrirlo, añade la carpeta de tus juegos e importa tu BIOS de PlayStation.\n", ""),
                ("\nArcade\n", "heading"),
                ("Selecciona MAME y pulsa Instalar MAME. En el catálogo oficial puedes elegir juegos autorizados "
                 "para descargar. Conserva cada ROM en su ZIP y usa una versión compatible con MAME.\n", ""),
            ))
        if requested:
            entries.append(("\nQué prepara si autorizas\n", "heading"))
            for key in requested:
                title, detail = MODULES[key]
                entries.append((f"• {title}. {detail}\n", ""))
                if key == "media":
                    video, audio = self.video_player.get(), self.audio_player.get()
                    entries.append((f"   Vídeo  {video}\n   Música  {audio}\n", "muted"))
            entries.append(("Antes de instalar, podrás revisar los cambios y decidir si los autorizas.\n", "muted"))
        entries.extend((
            ("\nQué revisa\n", "heading"),
            ("• Estado del disco y datos del equipo. La lectura del disco puede pedir permiso.\n", ""),
        ))
        if "system" in selected and "connectivity" not in selected:
            selected = [*selected, "connectivity"]
        for key in selected:
            if key in DIAGNOSTIC:
                title, detail = MODULES[key]
                entries.append((f"• {title}. {detail}\n", ""))
        if self.prepare_shortcuts.get():
            entries.append(("\nQué deja en el escritorio\n", "heading"))
            entries.append(("• Internet abre el navegador. Dentro de Multimedia y Oficina verás accesos a las aplicaciones instaladas.\n", ""))
        elif not requested:
            entries.append(("\nSe genera un informe. Este plan no instala aplicaciones ni cambia el escritorio.\n", "muted"))
        self.plan.configure(state="normal")
        self.plan.delete("1.0", "end")
        self.plan.configure(state="disabled")
        self.write_output(self.plan, entries)
        self.plan.see("1.0")
        has_changes = requested or self.prepare_shortcuts.get()
        action = "Iniciar preparación" if has_changes else "Iniciar diagnóstico"
        if self.section == "Juegos" and requested == ["arcade"] and not self.prepare_shortcuts.get():
            action = "Instalar MAME"
        self.start_button.configure(text=action)
        if has_changes:
            self.diagnose_button.pack(side="right", padx=(0, 8))
        else:
            self.diagnose_button.pack_forget()

    @staticmethod
    def show_selection(canvas, picker, widget):
        height = picker.winfo_height()
        top = canvas.canvasy(0)
        bottom = top + canvas.winfo_height()
        first = widget.winfo_y()
        last = first + widget.winfo_height()
        if height > 1 and first < top:
            canvas.yview_moveto(first / height)
        elif height > 1 and last > bottom:
            canvas.yview_moveto((last - canvas.winfo_height() + 4) / height)

    @staticmethod
    def write_output(widget, entries, index="end"):
        if entries:
            follow = index == "end" and widget.yview()[1] >= 0.999
            widget.configure(state="normal")
            for text, tag in entries if index == "end" else reversed(entries):
                widget.insert(index, text, (tag,) if tag else ())
            if follow:
                widget.see("end")
            widget.configure(state="disabled")

    def append(self, text, result=None, tag=""):
        self.write_output(self.log, [(text, "")])
        if result:
            self.write_output(self.summary, [(result, tag)])

    def reset_output(self):
        for widget in (self.summary, self.log):
            widget.configure(state="normal")
            widget.delete("1.0", "end")
            widget.configure(state="disabled")
        self.has_output = True
        self.save_menu.entryconfigure("Guardar resultados", state="normal")

    def start(self, *, diagnostics_only=False, resume_network=False):
        if self.busy or self.fan_jobs:
            return
        self.busy = True
        self.resume_network = resume_network
        self.selected = ["drivers", "connectivity"] if resume_network else self.chosen_modules()
        self.sta_conflicts = ""
        shortcuts = self.prepare_shortcuts.get() and not (diagnostics_only or resume_network)
        self.players = (VIDEO[self.video_player.get()], AUDIO[self.audio_player.get()]) if "media" in self.selected else ("", "")
        if diagnostics_only:
            self.selected = [key for key in self.selected if key in DIAGNOSTIC]
        self.smart = None
        self.results = []
        self.preview_output = []
        self.preview_code = None
        self.done = 0
        self.render_plan()
        self.reset_output()
        self.output_tabs.select(1)
        time = dt.datetime.now().astimezone().isoformat(timespec="seconds")
        requested = self.requested_changes()
        choices = ", ".join(MODULES[key][0] for key in self.selected) or "SMART y hardware"
        if resume_network:
            choices += ", preparación de Wi-Fi"
        mode = "Preparación con revisión de APT" if requested else ("Preparación del escritorio" if shortcuts else "Solo diagnóstico")
        self.append(f"IntegraOps Setup {VERSION}\nInicio: {time}\nModo: {mode}\nMódulos: {choices}\n",
                    f"IntegraOps Setup {VERSION}\nInicio: {time}\n", "muted")
        self.start_button.configure(text="Revisión en curso")
        self.home_button.state(["disabled"])
        self.update_action_state()
        self.save_button.state(["!disabled"])
        for checkbox in self.checks:
            checkbox.state(["disabled"])
        self.remaining = [
            ("smart", "Discos SMART", [PKEXEC, "--disable-internal-agent", str(BASE / "smart-admin")]),
            ("hardware", "Inventario de hardware", [ENGINE, "hardware"]),
        ]
        if "drivers" in self.selected:
            self.remaining.append(("drivers", MODULES["drivers"][0], [ENGINE, "drivers"]))
        if "system" in self.selected or resume_network:
            self.remaining.append(("connectivity", "Conectividad antes de los cambios", [ENGINE, "connectivity"]))
        if requested:
            self.remaining.extend((
                ("preview", "Revisión de aplicaciones y actualizaciones", [ENGINE, "plan", *requested]),
                ("apply", "Instalación y actualizaciones", None),
            ))
        if "connectivity" in self.selected or "system" in self.selected:
            label = "Verificación final de conectividad" if "system" in self.selected or resume_network else MODULES["connectivity"][0]
            self.remaining.append(("connectivity", label, [ENGINE, "connectivity"]))
        order = ("system", "phones", "printing", "media", "office", "arcade", "remote",
                 "optimize", "validate")
        for key in order:
            if key in self.selected:
                target = "formats" if key == "media" else key
                self.remaining.append((key, MODULES[key][0], [ENGINE, target]))
                if key == "media":
                    self.remaining.extend(("players", f"Reproductor {player}", [ENGINE, player])
                                          for player in self.players if player)
        if shortcuts:
            self.remaining.append(("shortcuts", "Accesos del escritorio",
                                   [sys.executable, "-I", str(BASE / "office_shortcuts.py"), *self.players]))
        self.total = len(self.remaining)
        self.progress.configure(maximum=self.total, value=0)
        self.progress.grid()
        self.next_step()

    def requested_changes(self):
        if self.resume_network:
            return ["network"]
        requested = ["formats" if key == "media" else key for key in self.selected if key in WRITES]
        if "media" in self.selected:
            requested.extend(player for player in self.players if player)
        return requested

    def next_step(self):
        if not self.remaining:
            self.finish()
            return
        key, label, command = self.remaining.pop(0)
        self.status.set(f"Paso {self.done + 1} de {self.total} · {label}")
        self.append(f"\n--- {label} ---\n", f"\n{label}\n", "heading")
        if key == "apply":
            self.offer_review(label)
            return
        threading.Thread(target=self.run_command, args=(key, label, command), daemon=True).start()

    def offer_review(self, label):
        if self.smart not in (0, 11):
            message = "Cambios omitidos. Se requiere una lectura SMART autorizada sin alertas.\n"
            self.append(message, message, "alert")
            self.complete_step("apply", label, None)
            return
        if "system" not in self.selected and ("La simulación no requiere instalar paquetes nuevos.\n", "") in self.preview_output:
            message = "Los paquetes seleccionados ya están instalados.\n"
            self.append(message, message)
            self.complete_step("apply", label, 0)
            return

        self.pending_review = label
        content = [("\nRevisa qué se instalará\n", "heading"), *self.preview_output]
        if self.preview_code != 0:
            content.append(("La lista de instalación quedó incompleta. Consulta el registro técnico para ver el motivo.\n", "alert"))
        if not self.preview_output:
            content.append(("El sistema no pudo mostrar qué aplicaciones se instalarían.\n", "alert"))
        self.repair_sta.set(False)
        self.repair_check.pack_forget()
        if self.sta_conflicts:
            self.repair_check.pack(anchor="w", pady=(6, 0))
            content.append(("Para sustituir Broadcom STA por b43, mantén una conexión por cable o USB. "
                            "Autoriza la retirada solo si estás de acuerdo con los paquetes indicados.\n", "muted"))
        self.incomplete_ok.set(False)
        if self.smart == 11:
            content.append(("La comprobación del disco quedó incompleta. Lee el aviso antes de decidir si continúas.\n", "alert"))
            self.approve_button.state(["disabled"])
            self.incomplete_check.pack(anchor="w", pady=(6, 0))
        else:
            self.incomplete_check.pack_forget()
            self.approve_button.state(["!disabled"])
        content.append(("La lista puede cambiar al buscar actualizaciones. "
                        "Setup vuelve a comprobar el disco y revisa el plan antes de instalar.\n", "muted"))
        review_start = self.plan.index("end-1c")
        self.write_output(self.plan, content)
        self.review_actions.pack(side="top", fill="x", before=self.plan.master)
        self.output_tabs.select(0)
        self.plan.yview(review_start)
        self.start_button.pack_forget()
        self.diagnose_button.pack_forget()
        self.approve_button.pack(side="right")
        self.skip_button.pack(side="right", padx=(0, 8))
        self.status.set("Decide si quieres autorizar los cambios o continuar con el diagnóstico")
        self.skip_button.focus_set()

    def review_changes(self, approved):
        label = self.pending_review
        if label is None or (approved and self.smart == 11 and not self.incomplete_ok.get()):
            return
        self.pending_review = None
        self.review_actions.pack_forget()
        self.approve_button.pack_forget()
        self.skip_button.pack_forget()
        self.start_button.pack(side="right")
        self.output_tabs.select(1)
        if not approved:
            remaining = [step for step in self.remaining if step[0] != "shortcuts"]
            self.total -= len(self.remaining) - len(remaining)
            self.remaining = remaining
            self.progress.configure(maximum=self.total)
            message = "Se eligió continuar con las comprobaciones de solo lectura.\n"
            self.append(message, message)
            self.complete_step("apply", label, None)
            return
        requested = self.requested_changes()
        if self.repair_sta.get() and self.sta_conflicts:
            requested.insert(0, f"repair-b43={self.sta_conflicts}")
        approval = "verified" if self.smart == 0 else "allow-incomplete"
        command = [PKEXEC, "--disable-internal-agent", str(BASE / "setup-admin"), approval, *requested]
        self.status.set("Solicitando autorización de administrador…")
        threading.Thread(target=self.run_command, args=("apply", label, command), daemon=True).start()

    def run_command(self, key, label, command):
        code = 1
        try:
            with subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                                  errors="replace", bufsize=1) as process:
                for line in process.stdout:
                    self.events.put(("line", key, ANSI.sub("", line)))
                code = process.wait()
        except OSError as error:
            self.events.put(("line", key, f"No se pudo ejecutar la utilidad: {error}\n"))
        finally:
            self.events.put(("done", key, label, code))

    def receive_events(self):
        lines = []
        results = []
        for _ in range(200):
            try:
                event = self.events.get_nowait()
            except queue.Empty:
                break
            if event[0] == "line":
                _, key, line = event
                lines.append(line)
                if key == "preview" and line.startswith(STA_CONFLICTS):
                    packages = line.removeprefix(STA_CONFLICTS).strip().split(",")
                    allowed = {"bcmwl-kernel-source", "broadcom-sta-dkms", "broadcom-sta-common"}
                    if set(packages) <= allowed:
                        self.sta_conflicts = ",".join(packages)
                if key == "apply" and line.strip() == WIFI_REBOOT_NOTICE:
                    self.save_network_pending()
                if important := important_output(key, line):
                    text, tag = important
                    entry = (text + "\n", tag)
                    results.append(entry)
                    if key == "preview":
                        self.preview_output.append(entry)
            else:
                if lines:
                    self.append("".join(lines))
                    lines.clear()
                    self.write_output(self.summary, results)
                    results.clear()
                if event[0] == "done":
                    self.complete_step(*event[1:])
                elif event[0] == "duckstation":
                    self.duckstation_downloading = False
                    self.refresh_duckstation_button()
                    if event[1]:
                        messagebox.showerror("DuckStation", event[1], parent=self.root)
                elif event[0] == "remote-ready" and event[1] is self.remote_process:
                    self.remote_state.set("Sesión lista · puerto local 5900")
                elif event[0] == "remote-done" and event[1] is self.remote_process:
                    self.end_remote(event[2])
                elif event[0] == "fan-line":
                    self.append(event[1])
                    if important := important_output("fan", event[1]):
                        text, tag = important
                        self.fan_last_notice = text
                        self.fan_status.set(text)
                        self.write_output(self.summary, [(text + "\n", tag)])
                elif event[0] == "fan-done":
                    self.fan_finished(event[1], event[2])
                elif event[0] == "fan-mode" and event[1] is self.fan_dialog:
                    self.fan_mode.set(event[2])
                    self.show_fan_readings(event[3])
                    self.root.after(2500, self.refresh_fan_mode, event[1])
        if lines:
            self.append("".join(lines))
            self.write_output(self.summary, results)
        self.root.after(70, self.receive_events)

    def complete_step(self, key, label, code):
        if key == "smart":
            self.smart = code
        if key == "preview":
            self.preview_code = code
        if (key == "apply" and code == 0 and self.pending_boot_id
                and self.pending_boot_id != self.boot_id and self.requested_changes()
                and (self.resume_network or "system" in self.selected)):
            try:
                self.network_pending.unlink(missing_ok=True)
                self.pending_boot_id = ""
            except OSError as error:
                message = f"No se pudo borrar el aviso de Wi-Fi pendiente: {error}\n"
                self.append(message, message, "alert")
        if code is None:
            result = "Omitido"
        elif code == 0:
            result = "Completado"
        elif code == 10:
            result = "Alerta SMART"
        elif code in (11, 20):
            result = "Revisión pendiente"
        elif code in (126, 127) and key in {"smart", "apply"}:
            result = "Autorización cancelada o no disponible"
        else:
            result = f"Interrumpido o con error ({code})"
        self.results.append((label, result))
        message = f"Resultado: {result}.\n"
        if code == 10 and key == "smart":
            message += "Prioriza el respaldo de los archivos y revisa el disco antes de aplicar cambios.\n"
        elif code in (126, 127) and key in {"smart", "apply"}:
            message += "Si deseas reintentar, acepta la solicitud de autorización del sistema.\n"
        elif code not in (None, 0) and key in STEP_GUIDANCE:
            message += f"Qué revisar: {STEP_GUIDANCE[key]}\n"
        self.append(message, message, "" if code == 0 else "alert")
        self.done += 1
        self.progress.configure(value=self.done)
        self.root.after(0, self.next_step)

    def finish(self):
        self.busy = False
        self.progress.grid_remove()
        self.append("\n--- Resumen ---\n")
        for label, result in self.results:
            self.append(f"• {label}: {result}\n")
        completed = sum(result == "Completado" for _, result in self.results)
        skipped = sum(result == "Omitido" for _, result in self.results)
        attention = len(self.results) - completed - skipped
        counts = [f"{completed} de {len(self.results)} pasos completados"]
        if skipped:
            counts.append(f"{skipped} sin aplicar")
        if attention:
            counts.append(f"{attention} para revisar")
        message = "Revisión finalizada con avisos" if attention else "Revisión finalizada"
        self.status.set(message + " · Informe disponible")
        self.write_output(self.summary, [(f"{message}\n", "heading"),
                                         (" · ".join(counts) + "\n", "muted")], index="1.0")
        if self.output_tabs.index("current") != 2:
            self.output_tabs.select(1)
            self.summary.see("1.0")
        self.render_plan()
        self.update_action_state()
        self.home_button.state(["!disabled"])
        for checkbox in self.checks:
            checkbox.state(["!disabled"])

    def save_network_pending(self):
        self.pending_boot_id = self.boot_id
        try:
            if not self.boot_id:
                raise OSError("identificador de arranque no disponible")
            self.network_pending.parent.mkdir(parents=True, exist_ok=True)
            self.network_pending.write_text(self.boot_id + "\n", encoding="ascii")
        except OSError as error:
            message = f"No se pudo guardar el aviso de Wi-Fi pendiente: {error}\n"
            self.events.put(("line", "apply", message))

    def update_resume_button(self):
        self.home_notice.grid_remove()
        self.home_resume.grid_remove()
        if self.pending_boot_id and self.pending_boot_id == self.boot_id:
            self.home_notice.grid(row=5, columnspan=2, sticky="w", pady=(8, 0))
        if self.pending_boot_id and self.boot_id and self.pending_boot_id != self.boot_id:
            state = ["disabled" if self.busy or self.fan_jobs else "!disabled"]
            self.resume_button.state(state)
            self.home_resume.state(state)
            self.home_resume.grid(row=4, column=1, sticky="w")
            if not self.resume_button.winfo_manager():
                self.resume_button.pack(side="left", padx=(8, 0))
        else:
            self.resume_button.pack_forget()

    def update_action_state(self):
        self.refresh_duckstation_button()
        blocked = self.busy or bool(self.fan_jobs)
        self.start_button.state(["disabled" if blocked else "!disabled"])
        self.diagnose_button.state(["disabled" if blocked else "!disabled"])
        self.shortcuts_check.state(["disabled" if blocked else "!disabled"])
        self.tools_menu.entryconfigure("Accesos del escritorio", state="disabled" if blocked else "normal")
        self.update_resume_button()
        self.tools_menu.entryconfigure("Soporte remoto", state="disabled" if blocked else "normal")
        self.tools_menu.entryconfigure("Ventilador HDD", state="disabled" if self.busy else "normal")

    def save(self, kind):
        widget = self.summary if kind == "resultados" else self.log
        title = "Guardar resultados" if kind == "resultados" else "Guardar registro técnico"
        path = filedialog.asksaveasfilename(parent=self.root, title=title,
                                          defaultextension=".txt",
                                          initialfile=f"IntegraOps-{kind}-{dt.date.today():%Y-%m-%d}.txt",
                                          filetypes=[("Archivo de texto", "*.txt")])
        if not path:
            return
        try:
            text = widget.get("1.0", "end-1c")
            if self.busy or self.fan_jobs:
                text += "\n[El reporte se exportó antes de finalizar la ejecución.]\n"
            if kind == "registro-tecnico":
                text = self.technical_report(text, self.summary.get("1.0", "end-1c") if self.has_output else "")
            Path(path).write_text(text, encoding="utf-8")
        except OSError as error:
            messagebox.showerror("No se guardó el reporte", str(error), parent=self.root)

    @staticmethod
    def technical_report(log, summary=""):
        desktop = " ".join(os.environ.get("XDG_CURRENT_DESKTOP", "").split()) or "No detectado"
        session = " ".join(os.environ.get("XDG_SESSION_TYPE", "").split()) or "No detectada"
        overview = f"--- Resultados y próximos pasos ---\n{summary.strip()}\n\n" if summary.strip() else ""
        return (
            f"IntegraOps Setup {VERSION}\n"
            f"Escritorio: {desktop}\nSesión: {session}\n\n"
            "--- Observaciones para compartir (opcional) ---\n"
            "Componente o aplicación (menú, panel, Nemo, ventanas, ventilador, SMART, APT):\n"
            "Tema y escala de pantalla (si aplica):\n"
            "Pasos para reproducir:\n"
            "Qué esperabas ver o que ocurriera:\n"
            "Qué ocurrió y si se repite:\n\n"
            "--- Seguimiento y aprendizaje ---\n"
            "Qué se probó y con qué resultado:\n"
            "Qué resolvió el caso o qué falta confirmar:\n\n"
            f"{overview}"
            "--- Registro de la sesión ---\n"
            f"{log.strip() or 'Todavía no hay operaciones registradas en esta sesión.'}\n"
        )

    def desktop_shortcuts(self):
        title = "Accesos del escritorio"
        try:
            outcomes, _ = create_shortcuts(cinnamon=self.cinnamon)
        except (OSError, ValueError) as error:
            messagebox.showerror(title, str(error), parent=self.root)
            return
        messagebox.showinfo(title, "\n".join(outcomes), parent=self.root)

    def help(self):
        messagebox.showinfo("Guía rápida de verificación", HELP, parent=self.root)

    def show_desktop(self):
        if self.desktop_dialog is not None and self.desktop_dialog.winfo_exists():
            self.desktop_dialog.lift()
        else:
            self.desktop_dialog = DesktopProfileDialog(
                self.root, cinnamon=self.cinnamon, on_result=self.report_desktop_result)

    def report_desktop_result(self, desktop, message, failed):
        if not self.has_output:
            self.reset_output()
        line = f"\nEscritorio {desktop}: {message}\n"
        self.append(line, line, "alert" if failed else "")

    def show_fan(self):
        if self.fan_dialog is not None:
            self.fan_dialog.lift()
            return
        dialog = tk.Toplevel(self.root)
        self.fan_dialog = dialog
        dialog.title("Perfil del ventilador HDD")
        dialog.transient(self.root)
        dialog.protocol("WM_DELETE_WINDOW", self.close_fan)
        pane = ttk.Frame(dialog, padding=20)
        pane.pack(fill="both", expand=True)
        ttk.Label(pane, text="Ventilador HDD", font=("TkDefaultFont", 14, "bold")).pack(anchor="w")
        self.fan_mode = tk.StringVar(dialog, "Consultando el estado…")
        ttk.Label(pane, textvariable=self.fan_mode, wraplength=440, justify="left").pack(
            anchor="w", pady=(6, 8))
        self.fan_limits = None
        self.fan_readings = tk.StringVar(dialog, "Consultando las RPM…")
        ttk.Label(pane, textvariable=self.fan_readings, wraplength=440, justify="left").pack(
            anchor="w", pady=(0, 8))
        ttk.Label(pane, wraplength=440, justify="left",
                  text="0 % equivale al mínimo de RPM del ventilador y 100 % al máximo. "
                       "El perfil queda activo aunque cierres IntegraOps.").pack(anchor="w")
        speed = ttk.Frame(pane)
        speed.pack(fill="x", pady=(4, 12))
        caption = ttk.Frame(speed)
        caption.pack(fill="x")
        ttk.Label(caption, text="Velocidad objetivo").pack(side="left")
        try:
            saved = FAN_PROFILE.read_text(encoding="ascii").strip()
        except (OSError, UnicodeError):
            saved = ""
        percent = int(saved) if re.fullmatch(r"(?:[0-9]|[1-9][0-9]|100)", saved) else 50
        self.fan_percent = tk.IntVar(dialog, percent)
        self.fan_readout = tk.StringVar(dialog, f"{self.fan_percent.get()} %")
        ttk.Label(caption, textvariable=self.fan_readout, font=("TkDefaultFont", 16, "bold")).pack(side="right")
        self.fan_slider = tk.Scale(
            speed, from_=0, to=100, resolution=1, tickinterval=20, orient="horizontal",
            variable=self.fan_percent, command=self.preview_fan_speed,
            showvalue=False, length=380, sliderlength=26, width=17, takefocus=True,
            background=PAPER, foreground=INK, troughcolor="#d5e4e0", activebackground="#a1d5c8",
            highlightbackground=PAPER, highlightcolor=TEAL, highlightthickness=2,
        )
        self.fan_slider.pack(fill="x", pady=(2, 0))
        self.fan_autostart = tk.BooleanVar(dialog, FAN_STARTUP_LINK.is_symlink())
        self.fan_boot_check = ttk.Checkbutton(pane, text="Aplicar al iniciar Linux", variable=self.fan_autostart)
        self.fan_boot_check.pack(anchor="w", pady=(0, 8))
        self.fan_status = tk.StringVar(dialog, "")
        ttk.Label(pane, textvariable=self.fan_status, wraplength=440, justify="left").pack(
            anchor="w", pady=(0, 10))
        actions = ttk.Frame(pane)
        actions.pack(anchor="w")
        self.fan_apply = ttk.Button(actions, text="Guardar y aplicar", command=self.start_fan)
        self.fan_apply.pack(side="left")
        self.fan_restore = ttk.Button(actions, text="Volver a automático",
                                      command=lambda: self.request_fan("stop"))
        self.fan_restore.pack(side="left", padx=8)
        self.refresh_fan_mode(dialog)

    def refresh_fan_mode(self, dialog):
        if dialog is self.fan_dialog:
            threading.Thread(target=self.read_fan_mode, args=(dialog,), daemon=True).start()

    def preview_fan_speed(self, value):
        percent = round(float(value))
        caption = f"{percent} %"
        if self.fan_limits:
            caption += f" · {rpm_target(percent, *self.fan_limits)} RPM"
        self.fan_readout.set(caption)

    def show_fan_readings(self, data):
        self.fan_limits = None
        minimum, maximum = data.get("min"), data.get("max")
        if type(minimum) is int and type(maximum) is int and 0 < minimum < maximum <= 16000:
            self.fan_limits = minimum, maximum
        self.preview_fan_speed(self.fan_percent.get())
        if error := data.get("error"):
            self.fan_readings.set(error)
            return
        speed, applied = data.get("input"), data.get("output")
        mode = {0: "Automático", 1: "Manual"}.get(data.get("manual"), "Modo no disponible")
        values = [mode, f"Actual {speed} RPM" if type(speed) is int and speed >= 0 else "RPM no disponibles"]
        if data.get("manual") == 1 and type(applied) is int and applied > 0:
            values.append(f"Aplicado {applied} RPM")
        if self.fan_limits:
            values.append(f"Rango {minimum}–{maximum} RPM")
        self.fan_readings.set(" · ".join(values))

    def read_fan_mode(self, dialog):
        try:
            response = subprocess.run(
                ["/usr/bin/systemctl", "show", "--property=ActiveState",
                 "--property=StatusText", FAN_UNIT],
                capture_output=True, encoding="utf-8", errors="replace", timeout=3, check=True)
            fields = dict(line.split("=", 1) for line in response.stdout.splitlines() if "=" in line)
            mode = fields.get("ActiveState")
            if mode == "active":
                message = fields.get("StatusText") or "Perfil manual activo"
            elif mode == "failed":
                message = fields.get("StatusText") or "Perfil detenido. Revisa el diagnóstico térmico."
            elif mode in {"activating", "deactivating"}:
                message = "Cambiando el modo del ventilador…"
            else:
                message = "Perfil manual de IntegraOps inactivo"
        except (OSError, subprocess.SubprocessError):
            message = "Estado del perfil no disponible"
        try:
            response = subprocess.run(
                ["/usr/bin/python3", "-I", str(BASE / "thermal_report.py"), "--fan-json"],
                capture_output=True, encoding="utf-8", errors="replace", timeout=3, check=True)
            data = json.loads(response.stdout)
        except (OSError, ValueError, subprocess.SubprocessError):
            data = {"error": "Lecturas del ventilador no disponibles."}
        self.events.put(("fan-mode", dialog, message, data))

    def start_fan(self):
        if self.busy or self.fan_jobs or self.remote_process is not None:
            return
        percent = self.fan_percent.get()
        mode = "autostart" if self.fan_autostart.get() else "session"
        if messagebox.askyesno("Aplicar el perfil del ventilador",
                               "¿El SSD SATA reemplazó al HDD en su bahía original? "
                               f"Se guardará un objetivo de {percent} % con supervisión térmica.",
                               default="no", parent=self.fan_dialog):
            self.request_fan("save", str(percent), mode)

    def request_fan(self, action, *arguments):
        if self.busy or action in self.fan_jobs:
            return
        if not self.has_output:
            self.reset_output()
            header = f"IntegraOps Setup {VERSION}\n"
            self.append(header, header, "muted")
        label = "Aplicar perfil del ventilador HDD" if action == "save" else "Volver a automático"
        self.append(f"\n--- {label} ---\n", f"\n{label}\n", "heading")
        self.fan_jobs.add(action)
        self.fan_last_notice = ""
        self.fan_slider.configure(state="disabled")
        self.fan_boot_check.state(["disabled"])
        self.fan_apply.state(["disabled"])
        self.fan_restore.state(["disabled"])
        self.update_action_state()
        self.save_button.state(["!disabled"])
        self.fan_status.set("Solicitando autorización de administrador…")
        command = [PKEXEC, "--disable-internal-agent", str(BASE / "fan-admin"), action, *arguments]
        threading.Thread(target=self.run_fan_command, args=(action, command), daemon=True).start()

    def run_fan_command(self, action, command):
        code = 1
        try:
            with subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                                  errors="replace") as process:
                for line in process.stdout:
                    self.events.put(("fan-line", ANSI.sub("", line)))
                code = process.wait()
        except OSError as error:
            self.events.put(("fan-line", f"No se pudo ejecutar el control del ventilador: {error}\n"))
        finally:
            self.events.put(("fan-done", action, code))

    def fan_finished(self, action, code):
        self.fan_jobs.discard(action)
        if code == 0:
            message = "El ventilador volvió a modo automático."
            if action == "save":
                message = self.fan_last_notice or "Perfil guardado y aplicado."
        elif code in (126, 127):
            message = "Autorización cancelada o no disponible."
        else:
            reason = self.fan_last_notice or "Consulta el registro técnico para ver el motivo."
            message = f"No se pudo completar el cambio. {reason}"
        self.fan_status.set(message)
        self.append(f"Resultado: {message}\n", message + "\n", "" if code == 0 else "alert")
        if not self.fan_jobs:
            self.fan_slider.configure(state="normal")
            self.fan_boot_check.state(["!disabled"])
            self.fan_autostart.set(FAN_STARTUP_LINK.is_symlink())
            self.fan_apply.state(["!disabled"])
            self.fan_restore.state(["!disabled"])
            self.update_action_state()
        elif action == "stop":
            self.fan_restore.state(["!disabled"])

    def close_fan(self):
        if self.fan_jobs:
            self.fan_dialog.lift()
            return
        self.fan_dialog.destroy()
        self.fan_dialog = None

    def show_remote(self):
        if self.remote_dialog is not None:
            self.remote_dialog.lift()
            return
        dialog = tk.Toplevel(self.root)
        self.remote_dialog = dialog
        dialog.title("Soporte remoto temporal")
        dialog.transient(self.root)
        dialog.configure(bg=PAPER)
        dialog.protocol("WM_DELETE_WINDOW", self.close_remote)
        pane = ttk.Frame(dialog, padding=20)
        pane.pack(fill="both", expand=True)
        ttk.Label(pane, text="Soporte remoto temporal", font=("TkDefaultFont", 14, "bold")).pack(anchor="w")
        ttk.Label(pane, wraplength=475, justify="left",
                  text="Comparte el escritorio X11 durante una conexión de hasta 15 minutos. "
                       "El colaborador necesita un túnel SSH existente y autorizado. "
                       "Puede ver y manejar tu escritorio.").pack(anchor="w", pady=(8, 12))
        ttk.Label(pane, textvariable=self.remote_state).pack(anchor="w")
        self.remote_password = ttk.Label(pane, text="")
        self.remote_password.pack(anchor="w", pady=(4, 12))
        self.remote_start_button = ttk.Button(pane, text="Autorizar sesión", command=self.start_remote)
        self.remote_start_button.pack(side="left")
        ttk.Button(pane, text="Detener y cerrar", command=self.close_remote).pack(side="left", padx=8)

    def start_remote(self):
        if self.remote_process is not None:
            return
        dialog = self.remote_dialog
        if (os.environ.get("XDG_SESSION_TYPE") not in (None, "x11")
                or os.environ.get("WAYLAND_DISPLAY")
                or not re.fullmatch(r":\d+(\.\d+)?", os.environ.get("DISPLAY", ""))):
            messagebox.showwarning("Se requiere X11", "Abre una sesión de escritorio Xorg local.", parent=dialog)
            return
        if not os.access("/usr/bin/x11vnc", os.X_OK):
            messagebox.showinfo("Falta x11vnc", "Selecciona la herramienta de soporte remoto "
                                "en los módulos y ejecuta la instalación.", parent=dialog)
            return
        if not messagebox.askyesno("Permitir control del escritorio",
                                   "¿Tienes autorización para compartir esta sesión con el colaborador "
                                   "a través de un túnel SSH ya autorizado?",
                                   parent=dialog, default="no"):
            return
        self.remote_code = "".join(secrets.choice(string.ascii_letters + string.digits) for _ in range(8))
        try:
            self.remote_directory = tempfile.TemporaryDirectory(
                prefix="integraops-vnc-", dir=os.environ.get("XDG_RUNTIME_DIR") or None)
            password = Path(self.remote_directory.name) / "password"
            with os.fdopen(os.open(password, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w",
                           encoding="ascii") as secret_file:
                secret_file.write(self.remote_code + "\n")
            command = ["/usr/bin/timeout", "--kill-after=3s", "15m", "/usr/bin/x11vnc",
                       "-norc", "-localhost", "-listen", "127.0.0.1", "-no6", "-rfbport", "5900",
                       "-once", "-nevershared", "-dontdisconnect", "-noipv6",
                       "-novncconnect", "-noremote", "-passwdfile",
                       f"rm:{password}"]
            env = {key: value for key, value in os.environ.items()
                   if key in {"DISPLAY", "XAUTHORITY", "HOME", "LANG", "XDG_RUNTIME_DIR"}}
            env["PATH"] = "/usr/bin:/bin"
            self.remote_process = subprocess.Popen(
                command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                encoding="utf-8", errors="replace", start_new_session=True, env=env)
        except OSError as error:
            self.end_remote(1)
            messagebox.showerror("No se pudo iniciar el soporte remoto", str(error), parent=dialog)
            return
        self.remote_state.set("Iniciando sesión local…")
        self.remote_password.configure(text=f"Clave temporal: {self.remote_code}")
        self.remote_start_button.state(["disabled"])
        threading.Thread(target=self.monitor_remote, args=(self.remote_process,), daemon=True).start()

    def monitor_remote(self, process):
        with process.stdout:
            for line in process.stdout:
                if line.strip() == "PORT=5900":
                    self.events.put(("remote-ready", process))
        self.events.put(("remote-done", process, process.wait()))

    def end_remote(self, code):
        self.remote_process = None
        self.remote_code = ""
        if self.remote_directory is not None:
            self.remote_directory.cleanup()
            self.remote_directory = None
        self.remote_state.set("Sesión remota detenida" if code in (0, 124, None)
                              else "Sesión interrumpida. Revisa Xorg y el puerto 5900.")
        if self.remote_dialog is not None:
            self.remote_password.configure(text="")
            self.remote_start_button.state(["!disabled"])

    def close_remote(self):
        process = self.remote_process
        if process is not None and process.poll() is None:
            try:
                os.killpg(process.pid, signal.SIGTERM)
                process.wait(timeout=0.5)
            except ProcessLookupError:
                pass
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
        self.end_remote(None)
        if self.remote_dialog is not None:
            self.remote_dialog.destroy()
            self.remote_dialog = None

    def close(self):
        if (self.desktop_dialog is not None and self.desktop_dialog.winfo_exists()
                and self.desktop_dialog.working):
            self.desktop_dialog.lift()
            return
        if self.fan_jobs:
            self.fan_dialog.lift()
            return
        if self.duckstation_downloading or (self.busy and self.pending_review is None):
            messagebox.showinfo("Ejecución en curso", "Espera a que termine la operación antes de cerrar.",
                                parent=self.root)
            return
        if self.remote_dialog is not None:
            self.close_remote()
        self.root.destroy()


def main():
    root = tk.Tk(className="IntegraopsSetup")
    if os.geteuid() == 0:
        root.withdraw()
        messagebox.showerror("Abre IntegraOps como usuario", "Inicia la aplicación desde tu escritorio.",
                             parent=root)
        root.destroy()
        return
    SetupApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
