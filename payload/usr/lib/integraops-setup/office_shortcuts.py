"""Create application launchers in the user's XDG desktop."""

from hashlib import sha256
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import NamedTemporaryFile

import cinnamon_profile


VIDEO = {"Celluloid · sencillo": "celluloid", "VLC · más controles": "vlc",
         "Sin instalar reproductor de vídeo": ""}
AUDIO = {"Rhythmbox · biblioteca musical": "rhythmbox", "Audacious · canciones y carpetas": "audacious",
         "Sin instalar reproductor de música": ""}
OFFICE = (("writer", "Documentos"), ("calc", "Hojas de cálculo"), ("impress", "Presentaciones"))
APPLICATION_DIR = Path("/usr/share/applications")
OWNER = "X-IntegraOps-Managed=true"
BROWSER_EXEC = "/usr/bin/python3 -I /usr/lib/integraops-setup/office_shortcuts.py browser"


def query(arguments):
    try:
        return subprocess.check_output(arguments, text=True, timeout=3, stderr=subprocess.DEVNULL).strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def desktop_directory():
    path = Path(query(["xdg-user-dir", "DESKTOP"]))
    if not path.is_absolute() or path.resolve() == Path.home().resolve():
        raise ValueError("La sesión no tiene una carpeta de escritorio configurada.")
    return path


def browser_command():
    desktop_id = query(["xdg-settings", "get", "default-web-browser"])
    if not desktop_id:
        desktop_id = query(["xdg-mime", "query", "default", "x-scheme-handler/https"])
    if re.fullmatch(r"[\w.-]+\.desktop", desktop_id) and shutil.which("gtk-launch"):
        return ["gtk-launch", desktop_id]
    if command := shutil.which("x-www-browser"):
        return [command]
    return None


def write_shortcut(target, label, command, icon, *, cinnamon):
    content = (f"[Desktop Entry]\nType=Application\nName={label}\nExec={command}\n"
               f"Icon={icon}\nTerminal=false\n{OWNER}\n")
    exists = target.exists() or target.is_symlink()
    if exists and (target.is_symlink() or not target.is_file()
                   or OWNER.encode() not in target.read_bytes().splitlines()):
        raise ValueError("ya existe un archivo del usuario con ese nombre")
    if not exists or target.read_text(encoding="utf-8", errors="replace") != content:
        with NamedTemporaryFile(dir=target.parent, prefix=".integraops-", delete=False) as pending:
            temporary = Path(pending.name)
            try:
                pending.write(content.encode("utf-8"))
                pending.flush()
                os.fchmod(pending.fileno(), 0o755)
                if exists:
                    temporary.replace(target)
                else:
                    os.link(temporary, target)
            finally:
                temporary.unlink(missing_ok=True)
    attribute, value = (("metadata::trusted", "true") if cinnamon else
                        ("metadata::xfce-exe-checksum", sha256(content.encode()).hexdigest()))
    try:
        subprocess.run(["gio", "set", "-t", "string", str(target), attribute, value],
                       capture_output=True, check=True, timeout=2)
    except (OSError, subprocess.SubprocessError):
        return f"Acceso listo: {label}. Si el escritorio lo solicita, permite iniciarlo."
    return f"Acceso listo: {label}."


def create_shortcuts(*, cinnamon, video="", audio=""):
    if os.geteuid() == 0:
        raise ValueError("Abre IntegraOps con tu usuario de escritorio.")
    desktop = desktop_directory()
    desktop.mkdir(exist_ok=True)
    outcomes = []
    pending = False
    launchers = []
    if browser_command():
        launchers.append(("", "", "Internet", BROWSER_EXEC, "web-browser"))
    else:
        outcomes.append("Acceso pendiente: Internet. Selecciona un navegador predeterminado.")
        pending = True

    for choice, alternatives, label, key in (
        (video, ("celluloid", "vlc"), "Vídeos", "videos"),
        (audio, ("rhythmbox", "audacious"), "Música", "musica"),
    ):
        if choice and choice not in alternatives:
            raise ValueError("Reproductor no reconocido.")
        player = choice or next((app for app in alternatives if shutil.which(app)), "")
        if player and shutil.which(player):
            launchers.append(("Multimedia", key, label, player, player))
        elif choice:
            outcomes.append(f"Acceso pendiente: {label}. Falta instalar {choice}.")
            pending = True

    for key, label in OFFICE:
        if shutil.which("libreoffice") and (APPLICATION_DIR / f"libreoffice-{key}.desktop").is_file():
            launchers.append(("Oficina", key, label, f"libreoffice --{key} %U", f"libreoffice-{key}"))

    for folder, key, label, command, icon in launchers:
        directory = desktop / folder
        try:
            if folder and directory.is_symlink():
                raise ValueError("la carpeta del escritorio es un enlace")
            directory.mkdir(exist_ok=True)
            outcome = write_shortcut(directory / f"{label}.desktop", label, command, icon,
                                     cinnamon=cinnamon)
        except (OSError, ValueError) as error:
            outcomes.append(f"No se pudo crear el acceso {label}: {error}.")
            pending = True
        else:
            outcomes.append(outcome)
            if folder == "Oficina":
                # Retire only exact launchers generated by the old version.
                previous = desktop / f"integraops-libreoffice-{key}.desktop"
                old = (f"[Desktop Entry]\nType=Application\nName={label} ({key.capitalize()})\n"
                       f"Exec=/usr/bin/libreoffice --{key} %U\nIcon=libreoffice-{key}\nTerminal=false\n")
                try:
                    if not previous.is_symlink() and previous.is_file() and previous.read_bytes() == old.encode():
                        previous.unlink()
                except OSError:
                    outcomes.append(f"No se pudo retirar el acceso anterior de {label}.")
                    pending = True
    return outcomes, pending


if __name__ == "__main__":
    if sys.argv[1:] == ["browser"]:
        if command := browser_command():
            raise SystemExit(subprocess.call(command))
        raise SystemExit("Selecciona un navegador web predeterminado.")
    if len(sys.argv) != 3:
        raise SystemExit(64)
    try:
        messages, pending = create_shortcuts(cinnamon=cinnamon_profile.active(), video=sys.argv[1], audio=sys.argv[2])
    except (OSError, ValueError) as error:
        print(f"No se pudo preparar el escritorio: {error}")
        raise SystemExit(20)
    print("\n".join(messages))
    raise SystemExit(20 if pending else 0)
