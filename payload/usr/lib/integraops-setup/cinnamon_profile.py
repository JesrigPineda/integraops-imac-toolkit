"""Apply and restore Cinnamon appearance settings in the desktop session."""

from ast import literal_eval
import json
import os
import subprocess

from xfce_profile import command, installed_theme_paths, locked_backup, result, save_backup, state_directory


INTERFACE = "org.cinnamon.desktop.interface"
SHELL = "org.cinnamon.theme"
WINDOWS = "org.cinnamon.desktop.wm.preferences"
BACKUP = "cinnamon.json"
SETTINGS = ((INTERFACE, "gtk-theme"), (INTERFACE, "icon-theme"),
            (SHELL, "name"), (WINDOWS, "button-layout"))


def active():
    desktops = os.environ.get("XDG_CURRENT_DESKTOP", "").lower().split(":")
    return ("x-cinnamon" in desktops or "cinnamon" in desktops
            or os.environ.get("DESKTOP_SESSION", "").lower() in {"cinnamon", "cinnamon2d"})


def get(schema, key):
    return literal_eval(command("gsettings", "get", schema, key))


def set_value(schema, key, value):
    command("gsettings", "set", schema, key, json.dumps(value, ensure_ascii=False))
    if get(schema, key) != value:
        raise RuntimeError(f"Cinnamon no guardó el ajuste {key}.")


def evaluate():
    blockers = []
    capabilities = {}
    if not active() or os.geteuid() == 0:
        blockers.append("Abre IntegraOps con el usuario de una sesión Cinnamon.")
    else:
        try:
            for schema, key in SETTINGS:
                get(schema, key)
            capabilities["themes"] = sorted(installed_theme_paths(), key=str.casefold)
        except (OSError, subprocess.SubprocessError, SyntaxError, ValueError):
            blockers.append("No se pudieron leer los ajustes de Cinnamon.")
    return result("NO_GO" if blockers else "GO", capabilities, {}, blockers, [],
                  [] if blockers else ["Elige el tema de Cinnamon y los iconos que quieras aplicar."])


def backup_exists():
    return (state_directory() / BACKUP).is_file()


def apply(report, theme, icon_theme="", left_buttons=False):
    if not active() or os.geteuid() == 0 or report["verdict"] != "GO":
        raise ValueError("La evaluación de Cinnamon bloqueó los cambios.")
    changes = []
    if theme:
        path = installed_theme_paths().get(theme)
        if path is None:
            raise ValueError("El tema seleccionado ya no está instalado.")
        changes.append((INTERFACE, "gtk-theme", theme))
        if (path / "cinnamon/cinnamon.css").is_file():
            changes.append((SHELL, "name", theme))
    if icon_theme:
        changes.append((INTERFACE, "icon-theme", icon_theme))
    if left_buttons:
        changes.append((WINDOWS, "button-layout", "close,minimize,maximize:"))
    if not changes:
        return

    with locked_backup(BACKUP) as path:
        saved = json.loads(path.read_text()) if path.is_file() else []
        originals = {(schema, key): (schema, key, value) for schema, key, value in saved}
        updates = []
        for schema, key, value in changes:
            before = get(schema, key)
            if before != value:
                updates.append((schema, key, before, value))
                originals.setdefault((schema, key), (schema, key, before))
        save_backup(path, list(originals.values()))
        attempted = []
        try:
            for schema, key, before, value in updates:
                attempted.append((schema, key, before))
                set_value(schema, key, value)
        except (OSError, RuntimeError, subprocess.SubprocessError, ValueError):
            for item in reversed(attempted):
                set_value(*item)
            save_backup(path, saved)
            raise


def restore():
    if not active() or os.geteuid() == 0 or not backup_exists():
        raise RuntimeError("Abre IntegraOps en la sesión Cinnamon con ajustes respaldados.")
    with locked_backup(BACKUP) as path:
        entries = json.loads(path.read_text())
        while entries:
            set_value(*entries[-1])
            entries.pop()
            save_backup(path, entries)
