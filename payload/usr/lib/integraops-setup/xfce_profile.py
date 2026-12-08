"""Evaluate and apply the XFCE desktop profile in the current user session."""

import argparse
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import NamedTemporaryFile


PANEL = "xfce4-panel"
LEVELS = (("mínimo", 28, 16), ("ligero", 36, 22), ("completo", 40, 24))
ICON_SIZES = (16, 22, 24, 32)
# Reorder only known applets. Leave every other plugin in its original slot.
APPLET_ORDER = {
    "whiskermenu": 0, "applicationsmenu": 0, "launcher": 1, "tasklist": 2,
    "separator": 3, "power-manager-plugin": 4, "pulseaudio": 5, "systray": 6,
    "statusnotifier": 6, "xapp-status-plugin": 7, "notification-plugin": 8, "clock": 9,
}


def command(*args):
    return subprocess.run(args, capture_output=True, text=True, timeout=5, check=True,
                          env={**os.environ, "LC_ALL": "C"}).stdout.rstrip("\n")


def query(channel, key):
    return command("xfconf-query", "-c", channel, "-p", key)


def array(value):
    lines = value.splitlines()
    if len(lines) >= 3 and lines[0].startswith("Value is an array with "):
        return [int(line) for line in lines[2:]]
    raise ValueError("XFCE devolvió una lista de paneles o applets no válida.")


def snapshot(channel, key):
    keys = command("xfconf-query", "-c", channel, "-l").splitlines()
    return query(channel, key) if key in keys else None


def installed_theme_paths():
    data = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    roots = [data / "themes", Path.home() / ".themes"]
    roots.extend(Path(path) / "themes" for path in
                 (os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":")
                 if Path(path).is_absolute())
    themes = {}
    for root in roots:
        if root.is_dir():
            for theme in root.iterdir():
                if (theme / "gtk-3.0/gtk.css").is_file():
                    themes.setdefault(theme.name, theme)
    return themes


def installed_themes():
    return {name: (path / "xfwm4/themerc").is_file()
            for name, path in installed_theme_paths().items()}


def evaluate():
    blockers, warnings, notes = [], [], []
    capabilities, profile = {}, {}
    if os.geteuid() == 0:
        blockers.append("Abre IntegraOps con el usuario del escritorio.")
    if ("xfce" not in os.environ.get("XDG_CURRENT_DESKTOP", "").lower().split(":")
            and os.environ.get("DESKTOP_SESSION", "").lower() not in {"xfce", "xfce4", "xubuntu"}):
        blockers.append("Se requiere una sesión XFCE.")
    if (os.environ.get("XDG_SESSION_TYPE") not in (None, "", "x11")
            or not os.environ.get("DISPLAY")):
        blockers.append("Se requiere una sesión gráfica X11.")
    if not all(shutil.which(name) for name in ("xfconf-query", PANEL)):
        blockers.append("Faltan las herramientas del panel XFCE.")
    if not blockers:
        try:
            return check_resources(capabilities, profile, blockers, warnings, notes)
        except (OSError, subprocess.SubprocessError, ValueError) as error:
            blockers.append(f"No se pudo evaluar XFCE. {error}")
            return result("ERROR", capabilities, {}, blockers, warnings, notes)
    return result("NO_GO", capabilities, profile, blockers, warnings, notes)


def result(verdict, capabilities, profile, blockers, warnings, notes):
    return dict(verdict=verdict, tier=profile.get("tier"), capabilities=capabilities,
                profile=profile, blockers=blockers, warnings=warnings, notes=notes)


def check_resources(capabilities, profile, blockers, warnings, notes):
    try:
        release = command("dpkg-query", "-W", "-f=${Version}", PANEL)
    except (OSError, subprocess.SubprocessError):
        release = command(PANEL, "--version")
    version = re.search(r"\b(\d+)\.(\d+)(?:\.\d+)?\b", release)
    if version is None:
        raise ValueError("No se pudo identificar la versión del panel.")
    panel_version = tuple(map(int, version.groups()))
    meminfo = Path("/proc/meminfo").read_text()
    memory = re.search(r"^MemTotal:\s+(\d+)\s+kB", meminfo, re.M)
    if memory is None:
        raise ValueError("No se pudo leer la memoria del sistema.")
    ram_mb = int(memory[1]) // 1024
    capabilities.update(ram_mb=ram_mb, panel_version=version[0], native_tray=panel_version >= (4, 16))
    if panel_version < (4, 12):
        blockers.append("Se requiere XFCE Panel 4.12 o posterior.")
    if ram_mb < 1024:
        blockers.append("Se requiere al menos 1 GiB de RAM.")
    if blockers:
        return result("NO_GO", capabilities, profile, blockers, warnings, notes)

    level = 2 if ram_mb >= 4096 else 1 if ram_mb >= 2048 else 0
    renderer = ""
    if shutil.which("glxinfo"):
        try:
            renderer = command("glxinfo", "-B").partition("OpenGL renderer string:")[2].split("\n")[0].strip()
        except (OSError, subprocess.SubprocessError):
            pass
    software = bool(re.search(r"llvmpipe|softpipe|swrast|software rasterizer", renderer, re.I))
    if software:
        level = max(0, level - 1)
        warnings.append("Se detectó renderizado por software. El compositor quedará desactivado.")
    elif not renderer:
        warnings.append("No se pudo verificar la aceleración gráfica. El compositor quedará desactivado.")
    capabilities.update(renderer=renderer, software_rendering=software if renderer else None)
    tier, size, icon_size = LEVELS[level]
    profile.update(tier=tier, size=size, icon_size=icon_size,
                   compositing=level == 2 and bool(renderer) and not software)
    panels = array(query(PANEL, "/panels"))
    capabilities["panels"] = panels
    capabilities["themes"] = sorted(installed_themes(), key=str.casefold)
    capabilities["backlight"] = sorted(path.name for path in Path("/sys/class/backlight").glob("*"))
    capabilities["network_manager"] = bool(shutil.which("nmcli"))
    if not capabilities["backlight"]:
        notes.append("Linux no expone un control de brillo interno.")
    if not capabilities["network_manager"]:
        notes.append("NetworkManager no está disponible.")
    if level != 2:
        warnings.append(f"Se aplicará el perfil {tier} según los recursos disponibles.")
    return result("GO_DEGRADED" if warnings else "GO", capabilities, profile, blockers, warnings, notes)


def state_directory():
    return Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "integraops-setup"


def backup_exists():
    return (state_directory() / "xfce.json").is_file()


@contextmanager
def locked_backup(filename="xfce.json"):
    directory = state_directory()
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (directory / "xfce.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise RuntimeError("Ya hay una operación de escritorio en curso.") from error
        yield directory / filename


def save_backup(path, entries):
    if not entries:
        path.unlink(missing_ok=True)
        return
    with NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as temporary:
        tmp = Path(temporary.name)
        try:
            json.dump(entries, temporary)
            temporary.flush()
            os.fsync(temporary.fileno())
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)


def write_property(channel, key, kind, value):
    options = ("xfconf-query", "-c", channel, "-p", key)
    previous = snapshot(channel, key)
    # Previous backups stored the modern system tray's size as unsigned.
    if channel == PANEL and re.fullmatch(r"/plugins/plugin-\d+/icon-size", key) and kind == "uint":
        kind = "int"
    if value is None:
        if previous is not None:
            command(*options, "-r")
    elif kind == "array":
        args = tuple(arg for item in value for arg in ("-t", "int", "-s", str(item)))
        create = ("-n",) if previous is None else ()
        command(*options, "-a", *create, *args)
    else:
        if previous is None or kind == "int":
            command(*options, "-n", "-t", kind, "-s", value)
        else:
            command(*options, "-s", value)


def read_property(channel, key, kind):
    value = snapshot(channel, key)
    return array(value) if kind == "array" and value is not None else value


def available_icon_sizes(profile):
    return tuple(size for size in ICON_SIZES if size <= profile["size"] - 6)


def desktop_changes(report, panel, theme, reorder, left_buttons, icon_theme="", icon_size=None):
    profile = report["profile"]
    if panel not in report["capabilities"]["panels"]:
        raise ValueError("El panel seleccionado ya no está disponible.")
    if icon_size is None:
        icon_size = profile["icon_size"]
    elif icon_size not in available_icon_sizes(profile):
        raise ValueError("El tamaño de iconos seleccionado no cabe en el panel.")
    prefix = f"/panels/panel-{panel}"
    changes = [
        (PANEL, f"{prefix}/size", "uint", str(profile["size"])),
        (PANEL, f"{prefix}/icon-size", "uint", str(icon_size)),
        ("xfwm4", "/general/use_compositing", "bool", str(profile["compositing"]).lower()),
    ]
    plugin_ids = snapshot(PANEL, f"{prefix}/plugin-ids")
    ids = array(plugin_ids) if plugin_ids is not None else []
    plugins = {number: snapshot(PANEL, f"/plugins/plugin-{number}") for number in ids}
    for number, name in plugins.items():
        if name == "systray":
            plugin = f"/plugins/plugin-{number}"
            if report["capabilities"].get("native_tray", True):
                changes.append((PANEL, f"{plugin}/icon-size", "int", str(icon_size)))
                if icon_theme:
                    changes.append((PANEL, f"{plugin}/symbolic-icons", "bool", "true"))
            else:
                changes.append((PANEL, f"{plugin}/size-max", "uint", str(icon_size)))
    if reorder and ids:
        known = iter(sorted((number for number in ids if plugins[number] in APPLET_ORDER),
                            key=lambda number: APPLET_ORDER[plugins[number]]))
        order = [next(known) if plugins[number] in APPLET_ORDER else number for number in ids]
        changes.append((PANEL, f"{prefix}/plugin-ids", "array", order))
    if left_buttons:
        changes.extend([
            ("xfwm4", "/general/button_layout", "string", "CHM|"),
            ("xsettings", "/Gtk/DecorationLayout", "string", "close,minimize,maximize:"),
        ])
    if icon_theme:
        changes.append(("xsettings", "/Net/IconThemeName", "string", icon_theme))
    if theme:
        themes = installed_themes()
        if theme not in themes:
            raise ValueError("El tema seleccionado ya no está instalado.")
        changes.append(("xsettings", "/Net/ThemeName", "string", theme))
        if themes[theme]:
            changes.append(("xfwm4", "/general/theme", "string", theme))
    return changes


def apply(report, panel, theme="", reorder=False, left_buttons=False, *, icon_theme="", icon_size=None):
    if os.geteuid() == 0 or report["verdict"] not in {"GO", "GO_DEGRADED"}:
        raise ValueError("La evaluación de XFCE bloqueó los cambios.")
    with locked_backup() as path:
        previous = json.loads(path.read_text()) if path.is_file() else []
        originals = {(item[0], item[1]): item for item in previous}
        transaction, updates = [], []
        changes = desktop_changes(report, panel, theme, reorder, left_buttons, icon_theme, icon_size)
        for channel, key, kind, value in changes:
            before = read_property(channel, key, kind)
            if before != value:
                updates.append((channel, key, kind, value))
                transaction.append((channel, key, kind, before))
                originals.setdefault((channel, key), transaction[-1])
            elif kind == "int":
                # Correct legacy unsigned tray sizes even when the number already matches.
                updates.append((channel, key, kind, value))
        save_backup(path, list(originals.values()))
        try:
            for item in updates:
                write_property(*item)
        except (OSError, subprocess.SubprocessError, ValueError):
            for item in reversed(transaction):
                write_property(*item)
            save_backup(path, previous)
            raise


def restore():
    if os.geteuid() == 0 or not backup_exists():
        raise RuntimeError("No hay un respaldo disponible para este usuario.")
    if not (shutil.which("xfconf-query") and os.environ.get("DISPLAY")):
        raise RuntimeError("Abre IntegraOps desde la sesión gráfica de XFCE.")
    with locked_backup() as path:
        entries = json.loads(path.read_text())
        while entries:
            write_property(*entries[-1])
            entries.pop()
            save_backup(path, entries)


def main():
    parser = argparse.ArgumentParser(description="Evaluar los requisitos del perfil XFCE.")
    parser.add_argument("--json", action="store_true", help="devuelve el informe como JSON")
    args = parser.parse_args()
    report = evaluate()
    if args.json:
        print(json.dumps(report, ensure_ascii=False))
    else:
        print(report["verdict"])
        for key in ("blockers", "warnings", "notes"):
            for line in report[key]:
                print(line)
    return {"GO": 0, "GO_DEGRADED": 10, "NO_GO": 20, "ERROR": 30}[report["verdict"]]


if __name__ == "__main__":
    raise SystemExit(main())
