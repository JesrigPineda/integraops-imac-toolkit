"""Desktop profile controls for the IntegraOps application."""

from queue import Empty, Queue
import subprocess
from threading import Thread
import tkinter as tk
from tkinter import messagebox, ttk

import xfce_profile
import whitesur


WHITESUR_OPTIONS = {
    "WhiteSur-Light-solid": "WhiteSur claro (descargar)",
    "WhiteSur-Dark-solid": "WhiteSur oscuro (descargar)",
}


class DesktopProfileDialog(tk.Toplevel):
    def __init__(self, parent):
        super().__init__(parent)
        self.title("Escritorio XFCE")
        self.transient(parent)
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.working = False
        self.report = None
        self.keep_theme = "Conservar el tema actual"
        self.theme_downloads = {}
        self.icons_installed = whitesur.icon_theme_installed()

        pane = ttk.Frame(self, padding=20)
        pane.pack(fill="both", expand=True)
        pane.columnconfigure(1, weight=1)
        self.details = tk.StringVar(self)
        ttk.Label(pane, textvariable=self.details, wraplength=480, justify="left").grid(
            row=0, columnspan=2, sticky="w", pady=(0, 12))
        ttk.Label(pane, text="Panel").grid(row=1, column=0, sticky="w", padx=(0, 12))
        self.panel = ttk.Combobox(pane, state="disabled", width=26)
        self.panel.grid(row=1, column=1, sticky="ew")
        ttk.Label(pane, text="Tema").grid(row=2, column=0, sticky="w")
        self.theme = ttk.Combobox(pane, state="disabled", width=26)
        self.theme.grid(row=2, column=1, sticky="ew", pady=6)
        self.theme.bind("<<ComboboxSelected>>", self.select_theme)
        ttk.Label(pane, text="Tamaño de iconos").grid(row=3, column=0, sticky="w", padx=(0, 12))
        self.icon_size = ttk.Combobox(pane, state="disabled", width=26)
        self.icon_size.grid(row=3, column=1, sticky="ew", pady=(0, 6))
        self.reorder = tk.BooleanVar(self, False)
        self.left_buttons = tk.BooleanVar(self, False)
        self.matching_icons = tk.BooleanVar(self, False)
        self.options = [
            ttk.Checkbutton(pane, text="Ordenar los applets existentes", variable=self.reorder),
            ttk.Checkbutton(pane, text="Botones de ventana a la izquierda", variable=self.left_buttons),
        ]
        for row, option in enumerate(self.options, 4):
            option.grid(row=row, columnspan=2, sticky="w")
        self.icons_option = ttk.Checkbutton(pane, text="Iconos WhiteSur", variable=self.matching_icons,
                                           command=self.update_apply_label)
        self.icons_option.grid(row=6, columnspan=2, sticky="w")

        actions = ttk.Frame(pane)
        actions.grid(row=7, columnspan=2, sticky="ew", pady=(14, 0))
        self.refresh_button = ttk.Button(actions, text="Volver a evaluar", command=self.refresh)
        self.refresh_button.pack(side="left")
        self.restore_button = ttk.Button(actions, text="Restaurar ajustes", command=self.restore)
        self.restore_button.pack(side="right")
        self.apply_button = ttk.Button(actions, text="Aplicar perfil", style="Primary.TButton",
                                       command=self.apply)
        self.apply_button.pack(side="right", padx=6)
        self.refresh()

    def update_controls(self):
        allowed = (not self.working and self.report is not None
                   and self.report["verdict"] in {"GO", "GO_DEGRADED"})
        self.panel.configure(state="readonly" if allowed else "disabled")
        self.theme.configure(state="readonly" if allowed else "disabled")
        self.icon_size.configure(state="readonly" if allowed else "disabled")
        for control in (*self.options, self.apply_button):
            control.state(["!disabled" if allowed else "disabled"])
        self.icons_option.state(["!disabled" if allowed and self.uses_whitesur() else "disabled"])
        self.refresh_button.state(["disabled" if self.working else "!disabled"])
        can_restore = not self.working and xfce_profile.backup_exists()
        self.restore_button.state(["!disabled" if can_restore else "disabled"])

    def run(self, operation, completed, status):
        result = Queue()
        self.working = True
        self.details.set(status)
        self.update_controls()

        def work():
            try:
                result.put((operation(), None))
            except (OSError, RuntimeError, subprocess.SubprocessError, ValueError) as error:
                message = getattr(error, "stderr", "") or str(error)
                result.put((None, message.strip()))

        Thread(target=work, daemon=True).start()
        self.after(60, self.poll, result, completed)

    def poll(self, result, completed):
        try:
            value, error = result.get_nowait()
        except Empty:
            self.after(60, self.poll, result, completed)
            return
        self.working = False
        if error:
            self.details.set(error)
        else:
            completed(value)
        self.update_controls()

    def refresh(self):
        self.report = None
        self.run(xfce_profile.evaluate, self.show_report, "Evaluando la sesión XFCE…")

    def show_report(self, report):
        self.report = report
        profile = report["profile"]
        capabilities = report["capabilities"]
        self.panel.configure(values=capabilities.get("panels", []))
        self.panel.set("")
        if capabilities.get("panels"):
            self.panel.current(0)
        self.show_themes(capabilities.get("themes", []))
        self.icon_size.set("")
        self.icon_size.configure(values=())
        lines = []
        if profile:
            sizes = xfce_profile.available_icon_sizes(profile)
            self.icon_size.configure(values=(f"Recomendado ({profile['icon_size']} px)",
                                             *(f"{size} px" for size in sizes)))
            self.icon_size.current(0)
            compositor = "activo" if profile["compositing"] else "desactivado"
            lines.append(f"Perfil {profile['tier']} · panel de {profile['size']} px · compositor {compositor}")
        lines.extend((*report["blockers"], *report["warnings"], *report["notes"]))
        self.details.set("\n".join(lines))

    def show_themes(self, installed, selected=""):
        derived = {whitesur.contrast_theme_name(theme) for theme in WHITESUR_OPTIONS}
        values = [self.keep_theme, *(name for name in installed if name not in derived)]
        self.theme_downloads = {}
        for theme, label in WHITESUR_OPTIONS.items():
            if theme not in installed:
                self.theme_downloads[len(values)] = theme
                values.append(label)
        self.theme.configure(values=values)
        self.theme.current(values.index(selected) if selected in values else 0)
        self.update_apply_label()

    def uses_whitesur(self):
        return self.theme.current() in self.theme_downloads or self.theme.get() in WHITESUR_OPTIONS

    def select_theme(self, _event=None):
        selected = self.uses_whitesur()
        if selected:
            self.left_buttons.set(True)
        self.matching_icons.set(selected)
        self.update_controls()
        self.update_apply_label()

    def update_apply_label(self):
        download = (self.theme.current() in self.theme_downloads
                    or (self.uses_whitesur() and self.matching_icons.get() and not self.icons_installed))
        self.apply_button.configure(text="Instalar y aplicar" if download else "Aplicar perfil")

    def apply(self):
        report = self.report
        download = self.theme_downloads.get(self.theme.current())
        icons = self.uses_whitesur() and self.matching_icons.get()
        download_icons = icons and not self.icons_installed
        warnings = list(report["warnings"])
        if download:
            warnings.append("Se descargará el tema WhiteSur para tu usuario.")
        if download_icons:
            warnings.append("Se descargarán los iconos WhiteSur (aprox. 8 MB).")
        if warnings and not messagebox.askokcancel(
                "Confirmar perfil XFCE", "\n".join(warnings), parent=self):
            return
        theme = download or (self.theme.get() if self.theme.current() > 0 else "")
        panel = int(self.panel.get())
        size = int(self.icon_size.get().split()[0]) if self.icon_size.current() > 0 else None
        reorder, left_buttons = self.reorder.get(), self.left_buttons.get()

        def apply_profile():
            if download:
                whitesur.install(download)
            applied_theme = theme
            if theme in WHITESUR_OPTIONS:
                source = xfce_profile.installed_theme_paths().get(theme)
                if source is None:
                    raise ValueError("El tema WhiteSur seleccionado ya no está instalado.")
                applied_theme = whitesur.prepare_contrast_theme(theme, source)
            icon_theme = whitesur.matching_icons(theme) if icons else ""
            xfce_profile.apply(report, panel, applied_theme, reorder, left_buttons,
                               icon_theme=icon_theme, icon_size=size)
            return sorted(xfce_profile.installed_themes(), key=str.casefold) if download else None

        def applied(installed):
            if icons:
                self.icons_installed = True
            if installed is not None:
                self.show_themes(installed, theme)
            self.update_apply_label()
            self.details.set("Perfil aplicado. Puedes restaurar los ajustes anteriores.")

        self.run(apply_profile, applied,
                 "Instalando WhiteSur…" if download or download_icons else "Aplicando el perfil…")

    def restore(self):
        if messagebox.askokcancel("Restaurar escritorio XFCE",
                                  "Se restaurarán los ajustes respaldados por IntegraOps.", parent=self):
            self.run(xfce_profile.restore,
                     lambda _: self.details.set("Se restauraron los ajustes anteriores."),
                     "Restaurando los ajustes…")

    def close(self):
        if not self.working:
            self.destroy()
