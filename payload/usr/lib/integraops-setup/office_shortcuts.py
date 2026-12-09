"""Create desktop shortcuts for installed LibreOffice applications."""

from hashlib import sha256
import os
from pathlib import Path
import subprocess
from tempfile import NamedTemporaryFile


APPLICATIONS = (("writer", "Documentos (Writer)"), ("calc", "Hojas de cálculo (Calc)"),
                ("impress", "Presentaciones (Impress)"))
LIBREOFFICE = Path("/usr/bin/libreoffice")
APPLICATION_DIR = Path("/usr/share/applications")


def desktop_directory():
    try:
        path = Path(subprocess.check_output(["xdg-user-dir", "DESKTOP"], text=True, timeout=3).rstrip("\n"))
    except (FileNotFoundError, subprocess.SubprocessError) as error:
        raise ValueError("No se pudo consultar la carpeta de escritorio.") from error
    if not path.is_absolute() or path.resolve() == Path.home().resolve():
        raise ValueError("La sesión no tiene una carpeta de escritorio configurada.")
    return path


def create_shortcuts(*, cinnamon):
    if os.geteuid() == 0:
        raise ValueError("Abre IntegraOps con tu usuario de escritorio.")
    installed = [(key, label) for key, label in APPLICATIONS
                 if (APPLICATION_DIR / f"libreoffice-{key}.desktop").is_file()
                 and os.access(LIBREOFFICE, os.X_OK)]
    if not installed:
        return ["Primero instala LibreOffice con el perfil Oficina."]

    desktop = desktop_directory()
    desktop.mkdir(exist_ok=True)
    outcomes = []
    for key, label in installed:
        target = desktop / f"integraops-libreoffice-{key}.desktop"
        content = (f"[Desktop Entry]\nType=Application\nName={label}\n"
                   f"Exec={LIBREOFFICE} --{key} %U\nIcon=libreoffice-{key}\nTerminal=false\n")
        try:
            with NamedTemporaryFile(dir=desktop, prefix=".integraops-", delete=True) as pending:
                pending.write(content.encode("utf-8"))
                pending.flush()
                os.fchmod(pending.fileno(), 0o755)
                os.link(pending.name, target)
        except FileExistsError:
            outcomes.append(f"{label}: ya existe.")
            continue
        except OSError as error:
            outcomes.append(f"{label}: no se pudo crear ({error.strerror}).")
            continue
        attribute, value = (("metadata::trusted", "true") if cinnamon else
                            ("metadata::xfce-exe-checksum", sha256(content.encode("utf-8")).hexdigest()))
        try:
            subprocess.run(["gio", "set", "-t", "string", str(target), attribute, value],
                           capture_output=True, check=True, timeout=2)
        except (OSError, subprocess.SubprocessError):
            outcomes.append(f"{label}: creado. Si el escritorio lo solicita, permite iniciarlo.")
        else:
            outcomes.append(f"{label}: creado.")
    missing = [label for key, label in APPLICATIONS if (key, label) not in installed]
    if missing:
        outcomes.append("Aplicaciones pendientes de instalar: " + ", ".join(missing) + ".")
    return outcomes
