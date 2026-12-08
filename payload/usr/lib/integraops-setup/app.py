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
from tkinter import filedialog, messagebox, ttk

sys.path.insert(0, str(Path(__file__).resolve().parent))
from thermal_report import rpm_target
from xfce_dialog import DesktopProfileDialog

BASE = Path("/usr/lib/integraops-setup")
PKEXEC = "/usr/bin/pkexec"
ENGINE = str(BASE / "engine")
VERSION = "1.7.2"
FAN_PROFILE = Path("/etc/integraops-hdd-fan")
FAN_UNIT = "integraops-hdd-profile.service"
FAN_STARTUP_LINK = Path("/etc/systemd/system/multi-user.target.wants") / FAN_UNIT
MODULES = {
    "drivers": ("Controladores y firmware", "Inventario PCI, USB y avisos de firmware."),
    "connectivity": ("Wi-Fi y Bluetooth", "Detecta adaptadores, bloqueos y estado de conexión."),
    "system": ("Sistema", "Actualiza índices de APT y lista actualizaciones."),
    "phones": ("iPhone, iPad y Android", "Acceso a fotos por USB y archivos por MTP."),
    "printing": ("Impresoras y escáneres", "CUPS, IPP y utilidades SANE."),
    "media": ("Formatos y multimedia", "VLC, HEIC, archivos comprimidos y exFAT."),
    "office": ("Ofimática", "LibreOffice Writer, Calc e Impress."),
    "games": ("Juegos ligeros", "Solitario y OpenTTD."),
    "optimize": ("Optimización", "Revisa RAM, espacio y swap. Sugiere ajustes."),
    "validate": ("Validación", "USB, Apple, MTP, impresión y estado de dpkg."),
    "remote": ("Herramienta de soporte remoto", "Instala x11vnc para sesiones temporales."),
}
WRITES = {"system", "phones", "printing", "media", "office", "games", "remote"}
DIAGNOSTIC = frozenset({"drivers", "connectivity", "optimize", "validate"})
PROFILES = {
    "Solo diagnóstico": DIAGNOSTIC,
    "Hogar": DIAGNOSTIC | {"system", "phones", "printing", "media"},
    "Oficina": DIAGNOSTIC | {"system", "printing", "office"},
}
ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
INK = "#173339"
MUTED = "#526b70"
PAPER = "#f0f5f4"
TEAL = "#086a57"
ALERT = "#9b3220"
RESULT_LINES = {
    "hardware": ("Sistema:", "product_name:", "Model name:", "Discos en bus interno:",
                 "El ventilador HDD está", "El controlador applesmc no expone",
                 "La etiqueta del ventilador HDD no se pudo identificar"),
    "drivers": ("Consulta Controladores adicionales",),
    "connectivity": ("Wi-Fi:", "Bluetooth:"),
    "apply": ("Índices de APT actualizados.", "APT completó la instalación",
              "Los paquetes seleccionados ya estaban instalados."),
    "preview": ("Índices APT:", "La selección solo solicita", "Ya instalados:",
                "Paquetes solicitados pendientes:", "Instalación prevista con dependencias:",
                "La simulación no requiere"),
    "system": ("La simulación de APT encontró", "Usa el gestor de actualizaciones"),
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
    "Aviso de desgaste:", "Aviso de reserva:",
    "La simulación requiere cambios en paquetes existentes.",
)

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

Consulta el README para transferencias largas y soporte remoto."""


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
            ("Horas de uso:", "Ciclos de encendido:", "Reserva NVMe:"))):
        return text, ""
    if key == "hardware" and re.match(r"fan[0-9]+ \((?:HDD|hard drive|hard disk)\b", text, re.I):
        return "Ventilador HDD:" + text.partition(":")[2], ""
    if text.startswith(RESULT_LINES.get(key, ())):
        if text.startswith("product_name:"):
            text = "Modelo:" + text.partition(":")[2]
        elif text.startswith("Model name:"):
            text = "Procesador: " + text.partition(":")[2].strip()
        elif text.startswith("scheduler is "):
            text = ("Servicio de impresión activo." if text == "scheduler is running"
                    else "Servicio de impresión detenido.")
        attention = key == "connectivity" and ("bloqueados" in text or "no detectó" in text)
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
        self.smart = None
        self.results = []
        self.preview_output = []
        self.pending_review = None
        self.has_output = False
        self.remote_process = None
        self.remote_directory = None
        self.remote_dialog = None
        self.remote_code = ""
        self.fan_dialog = None
        self.fan_jobs = set()
        self.desktop_dialog = None
        self.remote_state = tk.StringVar(root, "Sesión remota detenida")
        self.options = {}
        self.checks = []

        root.title("IntegraOps Setup")
        root.geometry("940x650")
        root.minsize(760, 580)
        root.configure(bg=PAPER)
        root.protocol("WM_DELETE_WINDOW", self.close)

        style = ttk.Style(root)
        style.theme_use("clam")
        style.configure("TFrame", background=PAPER)
        style.configure("TLabel", background=PAPER, foreground=INK)
        style.configure("Section.TLabel", font=("TkDefaultFont", 11, "bold"))
        style.configure("Muted.TLabel", foreground=MUTED)
        style.configure("TCheckbutton", background=PAPER, foreground=INK, padding=(0, 2))
        style.configure("Primary.TButton", background=TEAL, foreground="white", padding=(14, 7))
        style.map("Primary.TButton", background=[("disabled", "#637b76"), ("active", "#075444")])
        style.configure("TButton", padding=(10, 6))
        style.configure("TNotebook", background=PAPER)
        style.configure("TNotebook.Tab", padding=(12, 7))
        style.configure("Horizontal.TProgressbar", background=TEAL, troughcolor="#d5e4e0")

        header = tk.Frame(root, bg="#12343b", padx=22, pady=16)
        header.pack(fill="x")
        tk.Label(header, text="IntegraOps Setup", bg="#12343b", fg="white",
                 font=("TkDefaultFont", 21, "bold")).pack(anchor="w")
        tk.Label(header, text="Preparación y diagnóstico del equipo",
                 bg="#12343b", fg="#bfddd8").pack(anchor="w")

        body = ttk.Frame(root, padding=(18, 13, 18, 8))
        body.pack(fill="both", expand=True)
        body.rowconfigure(1, weight=1)
        body.columnconfigure(1, weight=1)
        config = ttk.Frame(body)
        config.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        ttk.Label(config, text="Perfil de preparación", style="Section.TLabel").pack(anchor="w")
        self.profile = tk.StringVar(root, "Solo diagnóstico")
        self.profile_picker = ttk.Combobox(config, textvariable=self.profile, state="readonly",
                                           values=(*PROFILES, "Personalizado"), width=25)
        self.profile_picker.pack(anchor="w", pady=(4, 0))
        self.profile_picker.bind("<<ComboboxSelected>>", self.apply_profile)
        selection = tk.Canvas(body, width=290, highlightthickness=0, bg=PAPER)
        selection.grid(row=1, column=0, sticky="nsew")
        picker = ttk.Frame(selection)
        pane = selection.create_window((0, 0), anchor="nw", window=picker)
        selection.bind("<Configure>", lambda event: selection.itemconfigure(pane, width=event.width))
        picker.bind("<Configure>", lambda event: selection.configure(scrollregion=selection.bbox("all")))
        picker_bar = ttk.Scrollbar(body, command=selection.yview)
        picker_bar.grid(row=1, column=0, sticky="nse")
        selection.configure(yscrollcommand=picker_bar.set)
        picker.configure(padding=(0, 0, 15, 0))
        for title, keys in (("Diagnóstico", DIAGNOSTIC), ("Software y sistema", WRITES)):
            ttk.Label(picker, text=title, style="Section.TLabel").pack(anchor="w", pady=(6, 4))
            for key, (name, detail) in MODULES.items():
                if key not in keys:
                    continue
                selected = tk.BooleanVar(root, key in DIAGNOSTIC)
                self.options[key] = selected
                check = ttk.Checkbutton(picker, text=name, variable=selected, command=self.selection_changed)
                check.pack(anchor="w")
                self.checks.append(check)
                check.bind("<FocusIn>", lambda event: self.show_selection(selection, picker, event.widget))
                ttk.Label(picker, text=detail, style="Muted.TLabel",
                          wraplength=260).pack(anchor="w", padx=(22, 0), pady=(0, 3))
        for widget in (selection, picker, *picker.winfo_children()):
            widget.bind("<Button-4>", lambda event: selection.yview_scroll(-2, "units"))
            widget.bind("<Button-5>", lambda event: selection.yview_scroll(2, "units"))
            widget.bind("<MouseWheel>", lambda event: selection.yview_scroll(-event.delta // 60, "units"))

        self.output_tabs = ttk.Notebook(body)
        self.output_tabs.grid(row=0, column=1, rowspan=2, sticky="nsew", padx=(18, 0))
        plan_pane = ttk.Frame(self.output_tabs)
        self.output_tabs.add(plan_pane, text="Plan")
        self.review_actions = ttk.Frame(plan_pane, padding=(10, 8))
        self.incomplete_ok = tk.BooleanVar(root, False)
        self.incomplete_check = ttk.Checkbutton(
            self.review_actions, text="Acepto continuar con SMART incompleto", variable=self.incomplete_ok,
            command=lambda: self.approve_button.state(["!disabled" if self.incomplete_ok.get() else "disabled"]),
        )
        self.review_buttons = ttk.Frame(self.review_actions)
        self.review_buttons.pack(fill="x")
        self.approve_button = ttk.Button(self.review_buttons, text="Autorizar cambios",
                                         style="Primary.TButton", command=lambda: self.review_changes(True))
        self.approve_button.pack(side="right")
        self.skip_button = ttk.Button(self.review_buttons, text="Continuar sin instalar",
                                      command=lambda: self.review_changes(False))
        self.skip_button.pack(side="right", padx=(0, 8))
        self.plan = self.output_view(plan_pane, "TkDefaultFont")
        self.summary = self.output_tab("Resultados", "TkDefaultFont")
        for widget in (self.plan, self.summary):
            widget.tag_configure("heading", font=("TkDefaultFont", 11, "bold"), spacing1=6, spacing3=4)
            widget.tag_configure("alert", foreground=ALERT, spacing1=3, spacing3=3)
            widget.tag_configure("muted", foreground=MUTED)
        self.log = self.output_tab("Registro técnico", "TkFixedFont")
        self.output_tabs.enable_traversal()
        self.write_output(self.summary, [("Ejecuta la selección para ver los resultados del equipo.", "muted")])
        self.status = tk.StringVar(root, "Listo para revisar el equipo")
        ttk.Label(body, textvariable=self.status, wraplength=700).grid(
            row=2, column=0, columnspan=2, sticky="w", pady=(9, 4))
        self.progress = ttk.Progressbar(body, mode="determinate")
        self.progress.grid(row=3, column=0, columnspan=2, sticky="ew")

        controls = ttk.Frame(root, padding=(18, 5, 18, 13))
        controls.pack(fill="x")
        self.start_button = ttk.Button(controls, text="Iniciar diagnóstico",
                                       style="Primary.TButton", command=self.start)
        self.start_button.pack(side="left")
        self.save_button = ttk.Menubutton(controls, text="Guardar…", state="disabled")
        save_menu = tk.Menu(self.save_button, tearoff=False)
        save_menu.add_command(label="Guardar resultados", command=lambda: self.save("resultados"))
        save_menu.add_command(label="Guardar registro técnico", command=lambda: self.save("registro-tecnico"))
        self.save_button.configure(menu=save_menu)
        self.save_button.pack(side="left", padx=6)
        ttk.Button(controls, text="Guía rápida", command=self.help).pack(side="left")
        ttk.Button(controls, text="Escritorio XFCE", command=self.show_desktop).pack(side="left", padx=6)
        self.remote_button = ttk.Button(controls, text="Soporte remoto", command=self.show_remote)
        self.remote_button.pack(side="right")
        self.fan_button = ttk.Button(controls, text="Ventilador HDD", command=self.show_fan)
        self.fan_button.pack(side="right", padx=6)
        self.render_plan()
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
        widget = tk.Text(content, wrap="word", state="disabled", bg="white", fg=INK,
                         relief="flat", padx=14, pady=10, width=30, height=8,
                         font=font, yscrollcommand=scrollbar.set)
        widget.pack(side="left", fill="both", expand=True)
        scrollbar.configure(command=widget.yview)
        return widget

    def chosen_modules(self):
        return [key for key in MODULES if self.options[key].get()]

    def apply_profile(self, _event=None):
        if selection := PROFILES.get(self.profile.get()):
            for key, option in self.options.items():
                option.set(key in selection)
        self.render_plan()

    def selection_changed(self):
        selected = set(self.chosen_modules())
        name = next((name for name, modules in PROFILES.items() if modules == selected), "Personalizado")
        self.profile.set(name)
        self.render_plan()

    def render_plan(self):
        selected = self.chosen_modules()
        requested = [key for key in selected if key in WRITES]
        entries = [
            ("Diagnóstico del equipo\n", "heading"),
            ("Se revisan los discos con SMART y se identifica el hardware. SMART puede pedir autorización.\n", ""),
        ]
        entries.extend((f"• {MODULES[key][0]}\n", "") for key in selected if key in DIAGNOSTIC)
        entries.append(("\nCambios de paquetes\n", "heading"))
        if requested:
            entries.extend((f"• {MODULES[key][0]}\n", "") for key in requested)
            entries.append(("Después del diagnóstico podrás revisar la simulación antes de autorizar.\n", "muted"))
        else:
            entries.append(("Solo se harán comprobaciones de lectura.\n", "muted"))
        self.plan.configure(state="normal")
        self.plan.delete("1.0", "end")
        self.plan.configure(state="disabled")
        self.write_output(self.plan, entries)
        self.plan.see("1.0")
        self.start_button.configure(text="Revisar y preparar" if requested else "Iniciar diagnóstico")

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
            widget.configure(state="normal")
            for text, tag in entries:
                widget.insert(index, text, (tag,) if tag else ())
            widget.see(index)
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

    def start(self):
        self.busy = True
        self.selected = self.chosen_modules()
        self.smart = None
        self.results = []
        self.preview_output = []
        self.done = 0
        self.render_plan()
        self.reset_output()
        self.output_tabs.select(1)
        time = dt.datetime.now().astimezone().isoformat(timespec="seconds")
        choices = ", ".join(MODULES[key][0] for key in self.selected) or "SMART y hardware"
        self.append(f"IntegraOps Setup {VERSION}\nInicio: {time}\nMódulos: {choices}\n",
                    f"IntegraOps Setup {VERSION}\nInicio: {time}\n", "muted")
        self.start_button.state(["disabled"])
        self.profile_picker.state(["disabled"])
        self.remote_button.state(["disabled"])
        self.fan_button.state(["disabled"])
        self.save_button.state(["!disabled"])
        for checkbox in self.checks:
            checkbox.state(["disabled"])
        self.remaining = [
            ("smart", "Discos SMART", [PKEXEC, "--disable-internal-agent", str(BASE / "smart-admin")]),
            ("hardware", "Inventario de hardware", [ENGINE, "hardware"]),
        ]
        if "drivers" in self.selected:
            self.remaining.append(("drivers", MODULES["drivers"][0], [ENGINE, "drivers"]))
        if "connectivity" in self.selected:
            self.remaining.append(("connectivity", MODULES["connectivity"][0], [ENGINE, "connectivity"]))
        requested = [key for key in self.selected if key in WRITES]
        if requested:
            self.remaining.extend((
                ("preview", "Vista previa de APT", [ENGINE, "plan", *requested]),
                ("apply", "Cambios de paquetes", None),
            ))
        order = ("system", "phones", "printing", "media", "office", "games", "remote",
                 "optimize", "validate")
        for key in order:
            if key in self.selected:
                self.remaining.append((key, MODULES[key][0], [ENGINE, key]))
        self.total = len(self.remaining)
        self.progress.configure(maximum=self.total, value=0)
        self.next_step()

    def next_step(self):
        if not self.remaining:
            self.finish()
            return
        key, label, command = self.remaining.pop(0)
        self.status.set(f"{self.done + 1} de {self.total} · {label}")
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
        content = [("\nVista previa de APT\n", "heading"), *self.preview_output]
        if not self.preview_output:
            content.append(("No se pudo obtener el detalle de APT. El registro técnico contiene el resultado.\n", "alert"))
        self.incomplete_ok.set(False)
        if self.smart == 11:
            content.append(("SMART está incompleto. Autoriza solo si aceptas continuar con ese resultado.\n", "alert"))
            self.approve_button.state(["disabled"])
            self.incomplete_check.pack(anchor="w", before=self.review_buttons, pady=(0, 6))
        else:
            self.incomplete_check.pack_forget()
            self.approve_button.state(["!disabled"])
        content.append(("El plan usa los índices actuales. Si se actualizan, la lista puede variar. "
                        "IntegraOps volverá a comprobar SMART y simulará la instalación antes de aplicarla.\n", "muted"))
        self.write_output(self.plan, content)
        self.review_actions.pack(side="bottom", fill="x", before=self.plan.master)
        self.output_tabs.select(0)
        self.status.set("Revisa el plan de APT y decide si quieres autorizarlo")
        self.skip_button.focus_set()

    def review_changes(self, approved):
        label = self.pending_review
        if label is None or (approved and self.smart == 11 and not self.incomplete_ok.get()):
            return
        self.pending_review = None
        self.review_actions.pack_forget()
        self.output_tabs.select(1)
        if not approved:
            message = "Se eligió continuar con las comprobaciones de solo lectura.\n"
            self.append(message, message)
            self.complete_step("apply", label, None)
            return
        requested = [key for key in self.selected if key in WRITES]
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
                elif event[0] == "remote-ready" and event[1] is self.remote_process:
                    self.remote_state.set("Sesión lista · puerto local 5900")
                elif event[0] == "remote-done" and event[1] is self.remote_process:
                    self.end_remote(event[2])
                elif event[0] == "fan-line":
                    self.fan_status.set(event[1].strip())
                    self.append(event[1])
                    if important := important_output("fan", event[1]):
                        text, tag = important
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
        self.append(message, message, "" if code == 0 else "alert")
        self.done += 1
        self.progress.configure(value=self.done)
        self.root.after(0, self.next_step)

    def finish(self):
        self.busy = False
        self.append("\n--- Resumen ---\n")
        for label, result in self.results:
            self.append(f"• {label}: {result}\n")
        completed = sum(result == "Completado" for _, result in self.results)
        if completed == len(self.results):
            self.status.set("Ejecución completada · reporte disponible")
            verdict = f"{completed} etapas completadas\n"
        else:
            self.status.set("Ejecución finalizada · revisa los resultados")
            verdict = f"{completed} de {len(self.results)} etapas completadas · revisa los avisos\n"
        self.write_output(self.summary, [(verdict, "heading")], index="1.0")
        self.start_button.state(["!disabled"])
        self.profile_picker.state(["!disabled"])
        self.remote_button.state(["!disabled"])
        self.fan_button.state(["!disabled"])
        for checkbox in self.checks:
            checkbox.state(["!disabled"])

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
            Path(path).write_text(text, encoding="utf-8")
        except OSError as error:
            messagebox.showerror("No se guardó el reporte", str(error), parent=self.root)

    def help(self):
        messagebox.showinfo("Guía rápida de verificación", HELP, parent=self.root)

    def show_desktop(self):
        if self.desktop_dialog is not None and self.desktop_dialog.winfo_exists():
            self.desktop_dialog.lift()
        else:
            self.desktop_dialog = DesktopProfileDialog(self.root)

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
        self.fan_slider.configure(state="disabled")
        self.fan_boot_check.state(["disabled"])
        self.fan_apply.state(["disabled"])
        self.fan_restore.state(["disabled"])
        self.start_button.state(["disabled"])
        self.remote_button.state(["disabled"])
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
            message = "Perfil guardado y aplicado." if action == "save" else "Control manual desactivado."
        elif code in (126, 127):
            message = "Autorización cancelada o no disponible."
        else:
            message = "Operación detenida. Consulta el registro técnico para ver el motivo."
        self.fan_status.set(message)
        self.append(f"Resultado: {message}\n", message + "\n", "" if code == 0 else "alert")
        if not self.fan_jobs:
            self.fan_slider.configure(state="normal")
            self.fan_boot_check.state(["!disabled"])
            self.fan_autostart.set(FAN_STARTUP_LINK.is_symlink())
            self.fan_apply.state(["!disabled"])
            self.fan_restore.state(["!disabled"])
            self.start_button.state(["!disabled"])
            self.remote_button.state(["!disabled"])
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
        if self.busy and self.pending_review is None:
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
