"""Install verified WhiteSur appearance files for the desktop user."""

from hashlib import sha256
from io import BytesIO
import os
from pathlib import Path, PurePosixPath
from shutil import copyfileobj
import tarfile
from tempfile import TemporaryDirectory
from urllib.request import urlopen


SOURCE = ("https://raw.githubusercontent.com/vinceliuice/WhiteSur-gtk-theme/"
          "99247ecd219bdc1c7409baff062b4aafcf1102a7/release")
VARIANTS = {
    "WhiteSur-Light-solid": "50ca872c44d28acfa9d43aa337981520ccc19b807dfc6b5293c7d8d9fe0f3a93",
    "WhiteSur-Dark-solid": "80d0b4428a63e3d6b11932483c7d1fff74afa21a826a2f668a50fb31fc11c40b",
}
MAX_DOWNLOAD = 1024 * 1024
ICON_NAME = "WhiteSur"
ICON_REVISION = "73d8040da51a9ed74e47c7366e7e9ff437601a5c"
ICON_SOURCE = f"https://codeload.github.com/vinceliuice/WhiteSur-icon-theme/tar.gz/{ICON_REVISION}"
ICON_DIGEST = "96661649071d8a9664b40d42abea75286175234473106156e9a4b25f54e6cb0c"


def download_verified(url, digest, limit):
    with urlopen(url, timeout=20) as response:
        data = response.read(limit + 1)
    if len(data) > limit or sha256(data).hexdigest() != digest:
        raise ValueError("La descarga de WhiteSur no coincide con la versión verificada.")
    return data


def unpack_theme(data, directory, theme):
    with tarfile.open(fileobj=BytesIO(data), mode="r:xz") as archive:
        for entry in archive:
            parts = PurePosixPath(entry.name).parts
            if not parts or parts[0] != theme or ".." in parts:
                raise ValueError("El archivo de WhiteSur contiene rutas inesperadas.")
            if len(parts) < 2 or parts[1] not in {"gtk-2.0", "gtk-3.0", "gtk-4.0", "xfwm4", "index.theme"}:
                continue
            if entry.isdir():
                continue
            if not entry.isfile():
                raise ValueError("El archivo de WhiteSur contiene un tipo de archivo inesperado.")
            target = directory.joinpath(*parts[1:])
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.extractfile(entry) as source, target.open("xb") as output:
                copyfileobj(source, output)


def install(theme):
    if os.geteuid() == 0:
        raise ValueError("Instala WhiteSur con el usuario del escritorio.")
    if theme not in VARIANTS:
        raise ValueError("Selecciona una variante de WhiteSur.")
    themes = Path.home() / ".themes"
    target = themes / theme
    if ready(target):
        return
    if target.exists() or target.is_symlink():
        raise ValueError(f"Ya existe una carpeta de tema incompleta en {target}.")
    data = download_verified(f"{SOURCE}/{theme}.tar.xz", VARIANTS[theme], MAX_DOWNLOAD)
    themes.mkdir(exist_ok=True)
    with TemporaryDirectory(prefix=".integraops-", dir=themes) as directory:
        stage = Path(directory) / theme
        stage.mkdir()
        unpack_theme(data, stage, theme)
        if not ready(stage):
            raise ValueError("La descarga de WhiteSur no contiene un tema GTK y XFWM completo.")
        try:
            stage.rename(target)
        except OSError:
            if not ready(target):
                raise


def ready(directory):
    return ((directory / "gtk-3.0/gtk.css").is_file() and (directory / "xfwm4/themerc").is_file())


def unpack_icons(data, directory):
    aliases = {}
    root = f"WhiteSur-icon-theme-{ICON_REVISION}"
    with tarfile.open(fileobj=BytesIO(data), mode="r:gz") as archive:
        for entry in archive:
            parts = PurePosixPath(entry.name).parts
            if not parts or parts[0] != root or ".." in parts:
                raise ValueError("El archivo de iconos contiene rutas inesperadas.")
            if len(parts) == 2 and parts[1] in {"COPYING", "AUTHORS"}:
                relative = parts[1:]
            elif len(parts) >= 3 and parts[1] in {"src", "links"}:
                relative = parts[2:]
            else:
                continue
            target = directory.joinpath(*relative)
            if entry.isdir():
                continue
            if entry.issym():
                link = Path(entry.linkname)
                resolved = Path(os.path.normpath(target.parent / link))
                if link.is_absolute() or not resolved.is_relative_to(directory):
                    raise ValueError("El archivo de iconos contiene un enlace fuera del tema.")
                if parts[1] == "links" or target not in aliases:
                    aliases[target] = link
                continue
            if not entry.isfile():
                raise ValueError("El archivo de iconos contiene un tipo de archivo inesperado.")
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.extractfile(entry) as source, target.open("xb") as output:
                copyfileobj(source, output)

    # The upstream aliases take precedence over icons of the same name.
    for target, link in aliases.items():
        target.parent.mkdir(parents=True, exist_ok=True)
        target.unlink(missing_ok=True)
        target.symlink_to(link)

    # The theme index references these directories for scaled displays.
    for group in directory.iterdir():
        if group.is_dir():
            (directory / f"{group.name}@2x").symlink_to(group.name, target_is_directory=True)


def icon_theme_installed():
    data_home = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    data_dirs = (os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":")
    directories = [Path.home() / ".icons", data_home / "icons"]
    directories.extend(Path(path) / "icons" for path in data_dirs if Path(path).is_absolute())
    return any((directory / ICON_NAME / "index.theme").is_file() for directory in directories)


def install_icons():
    if os.geteuid() == 0:
        raise ValueError("Instala los iconos WhiteSur con el usuario del escritorio.")
    if icon_theme_installed():
        return
    icons = Path.home() / ".icons"
    target = icons / ICON_NAME
    if target.exists() or target.is_symlink():
        raise ValueError(f"Ya existe una carpeta de iconos incompleta en {target}.")
    data = download_verified(ICON_SOURCE, ICON_DIGEST, 12 * MAX_DOWNLOAD)
    icons.mkdir(exist_ok=True)
    with TemporaryDirectory(prefix=".integraops-", dir=icons) as directory:
        stage = Path(directory) / ICON_NAME
        stage.mkdir()
        unpack_icons(data, stage)
        if not (stage / "index.theme").is_file():
            raise ValueError("La descarga no contiene un tema de iconos WhiteSur completo.")
        try:
            stage.rename(target)
        except OSError:
            if not icon_theme_installed():
                raise
