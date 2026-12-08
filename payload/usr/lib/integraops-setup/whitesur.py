"""Install verified WhiteSur appearance files for the desktop user."""

from hashlib import sha256
from io import BytesIO
import os
from pathlib import Path, PurePosixPath
import re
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
LIGHT_ICON_NAME = "WhiteSur-light-IntegraOps"
STATUS_SIZES = (16, 22, 24, 32)
ICON_REVISION = "73d8040da51a9ed74e47c7366e7e9ff437601a5c"
ICON_SOURCE = f"https://codeload.github.com/vinceliuice/WhiteSur-icon-theme/tar.gz/{ICON_REVISION}"
ICON_DIGEST = "96661649071d8a9664b40d42abea75286175234473106156e9a4b25f54e6cb0c"
BUTTON_CONTRAST = """
button.suggested-action:not(:disabled),
button.destructive-action:not(:disabled) {
  color: #ffffff;
  background-image: none;
}
button.suggested-action:not(:disabled) { background-color: #175ba5; }
button.suggested-action:hover:not(:disabled) { background-color: #14508f; }
button.suggested-action:active:not(:disabled),
button.suggested-action:checked:not(:disabled) { background-color: #123f73; }
button.destructive-action:not(:disabled) { background-color: #a62838; }
button.destructive-action:hover:not(:disabled) { background-color: #942131; }
button.destructive-action:active:not(:disabled),
button.destructive-action:checked:not(:disabled) { background-color: #781b28; }
"""
DARK_BUTTON_TEXT = """
button:not(:disabled):not(.suggested-action):not(.destructive-action):not(:hover):not(:active):not(:checked) {
  color: #f8f8f8;
}
"""


def download_verified(url, digest, limit):
    with urlopen(url, timeout=20) as response:
        data = response.read(limit + 1)
    if len(data) > limit or sha256(data).hexdigest() != digest:
        raise ValueError("La descarga de WhiteSur no coincide con la versión verificada.")
    return data


def unpack_theme(data, directory, theme, sections):
    with tarfile.open(fileobj=BytesIO(data), mode="r:xz") as archive:
        for entry in archive:
            parts = PurePosixPath(entry.name).parts
            if not parts or parts[0] != theme or ".." in parts:
                raise ValueError("El archivo de WhiteSur contiene rutas inesperadas.")
            if len(parts) < 2 or parts[1] not in sections:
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
        unpack_theme(data, stage, theme, {"gtk-2.0", "gtk-3.0", "gtk-4.0", "xfwm4", "index.theme", "cinnamon"})
        if not ready(stage):
            raise ValueError("La descarga de WhiteSur no contiene un tema GTK y XFWM completo.")
        try:
            stage.rename(target)
        except OSError:
            if not ready(target):
                raise


def ready(directory):
    return ((directory / "gtk-3.0/gtk.css").is_file() and (directory / "xfwm4/themerc").is_file())


CINNAMON_LIGHT_MENU = """
.appmenu-background, .appmenu-context-menu {
  background-color: #fafafa;
  color: #242424;
  border: 1px solid #d0d5d9;
  border-radius: 8px;
}
.appmenu-sidebar { background-color: #edf0f3; color: #242424; }
.appmenu-background .appmenu-sidebar-user-box .user-widget-label {
  color: #242424;
  text-shadow: none;
  padding: 4px 0;
}
.appmenu-background .appmenu-application-button,
.appmenu-background .appmenu-application-button-selected,
.appmenu-background .appmenu-category-button,
.appmenu-background .appmenu-category-button-selected,
.appmenu-background .appmenu-category-button-greyed,
.appmenu-background .appmenu-sidebar-button,
.appmenu-background .appmenu-sidebar-button-selected {
  spacing: 8px;
  padding: 5px 8px;
}
.appmenu-background .appmenu-application-button,
.appmenu-background .appmenu-category-button,
.appmenu-background .appmenu-system-button { color: #242424; }
.appmenu-background .appmenu-application-button-selected,
.appmenu-background .appmenu-category-button-selected,
.appmenu-background .appmenu-sidebar-button-selected,
.appmenu-background .appmenu-application-button:hover,
.appmenu-background .appmenu-category-button:hover,
.appmenu-background .appmenu-sidebar-button:hover,
.appmenu-background .appmenu-system-button:hover {
  background-color: #dbeafe;
  color: #173758;
  border-radius: 6px;
}
.appmenu-background .appmenu-category-button-greyed { color: #5a626b; }
.appmenu-background #appmenu-search-entry {
  background-color: #ffffff;
  color: #242424;
  border: 1px solid #909aa4;
  border-radius: 6px;
  padding: 6px 8px;
  caret-color: #242424;
  selection-background-color: #175ba5;
  selected-color: #ffffff;
}
.appmenu-background #appmenu-search-entry:focus { border-color: #175ba5; }
.appmenu-background .appmenu-search-entry-icon { color: #46515b; }
"""


def contrast_theme_name(theme, *, cinnamon=False):
    suffix = "-Cinnamon-2" if cinnamon and theme == "WhiteSur-Light-solid" else ""
    return f"{theme}-IntegraOps{suffix}"


def prepare_contrast_theme(theme, source, *, cinnamon=False):
    if os.geteuid() == 0:
        raise ValueError("Prepara el tema WhiteSur con el usuario del escritorio.")
    name = contrast_theme_name(theme, cinnamon=cinnamon)
    themes = Path.home() / ".themes"
    target = themes / name
    if (target / "gtk-3.0/gtk.css").is_file():
        return name
    if target.exists() or target.is_symlink():
        raise ValueError(f"Ya existe una carpeta de tema incompleta en {target}.")

    themes.mkdir(exist_ok=True)
    source = source.resolve()
    rules = BUTTON_CONTRAST
    if theme == "WhiteSur-Dark-solid":
        rules += DARK_BUTTON_TEXT
    with TemporaryDirectory(prefix=".integraops-", dir=themes) as directory:
        stage = Path(directory) / name
        gtk = stage / "gtk-3.0"
        gtk.mkdir(parents=True)
        for item in (source / "gtk-3.0").iterdir():
            if item.name in {"gtk.css", "gtk-dark.css"}:
                (gtk / item.name).write_text(f'@import url("{item.as_uri()}");\n{rules}', encoding="utf-8")
            else:
                (gtk / item.name).symlink_to(item, target_is_directory=item.is_dir())
        for family in ("gtk-2.0", "gtk-4.0", "xfwm4"):
            if (source / family).is_dir():
                (stage / family).symlink_to(source / family, target_is_directory=True)
        try:
            stage.rename(target)
        except OSError:
            if not (target / "gtk-3.0/gtk.css").is_file():
                raise
    return name


def ensure_cinnamon(theme, source, contrast):
    themes = Path.home() / ".themes"
    target = themes / contrast / "cinnamon"
    if (target / "cinnamon.css").is_file():
        return
    if target.exists() or target.is_symlink():
        raise ValueError("La carpeta de apariencia Cinnamon está incompleta.")
    source = source.resolve() / "cinnamon"
    if theme != "WhiteSur-Light-solid" and (source / "cinnamon.css").is_file():
        try:
            target.symlink_to(source, target_is_directory=True)
        except FileExistsError:
            if not (target / "cinnamon.css").is_file():
                raise
        return
    with TemporaryDirectory(prefix=".integraops-", dir=themes) as directory:
        stage = Path(directory)
        shell = stage / "cinnamon"
        if (source / "cinnamon.css").is_file():
            shell.mkdir()
            for item in source.iterdir():
                if item.name != "cinnamon.css":
                    (shell / item.name).symlink_to(item, target_is_directory=item.is_dir())
            (shell / "cinnamon.css").write_bytes((source / "cinnamon.css").read_bytes())
        else:
            data = download_verified(f"{SOURCE}/{theme}.tar.xz", VARIANTS[theme], MAX_DOWNLOAD)
            unpack_theme(data, stage, theme, {"cinnamon"})
        css = shell / "cinnamon.css"
        if not css.is_file():
            raise ValueError("La descarga no contiene la apariencia de Cinnamon.")
        if theme == "WhiteSur-Light-solid":
            with css.open("a", encoding="utf-8") as output:
                output.write(CINNAMON_LIGHT_MENU)
        try:
            shell.rename(target)
        except OSError:
            if not (target / "cinnamon.css").is_file():
                raise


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


def icon_theme_directory():
    data_home = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    data_dirs = (os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":")
    directories = [Path.home() / ".icons", data_home / "icons"]
    directories.extend(Path(path) / "icons" for path in data_dirs if Path(path).is_absolute())
    return next((directory / ICON_NAME for directory in directories
                 if (directory / ICON_NAME / "index.theme").is_file()), None)


def icon_theme_installed():
    return icon_theme_directory() is not None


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


def matching_icons(theme):
    install_icons()
    if theme != "WhiteSur-Light-solid":
        return ICON_NAME

    source = icon_theme_directory().resolve()
    icons = Path.home() / ".icons"
    target = icons / LIGHT_ICON_NAME
    if (target / "index.theme").is_file():
        return LIGHT_ICON_NAME
    if target.exists() or target.is_symlink():
        raise ValueError(f"Ya existe una carpeta de iconos incompleta en {target}.")

    icons.mkdir(exist_ok=True)
    with TemporaryDirectory(prefix=".integraops-", dir=icons) as directory:
        stage = Path(directory) / LIGHT_ICON_NAME
        stage.mkdir()
        write_light_icons(source, stage)
        try:
            stage.rename(target)
        except OSError:
            if not (target / "index.theme").is_file():
                raise
    return LIGHT_ICON_NAME


def write_light_icons(source, stage):
    normal = ",".join(f"status/{size}" for size in STATUS_SIZES)
    scaled = ",".join(f"status@2x/{size}" for size in STATUS_SIZES)
    index = ["[Icon Theme]", "Name=WhiteSur claro (IntegraOps)", "Inherits=WhiteSur",
             f"Directories={normal}", f"ScaledDirectories={scaled}"]
    neutral = re.compile(rb"#f2f2f2\b", re.IGNORECASE)
    for size in STATUS_SIZES:
        status = stage / "status" / str(size)
        status.mkdir(parents=True)
        for icon in (source / "status" / str(size)).glob("*.svg"):
            if not icon.is_file() or not icon.resolve().is_relative_to(source):
                continue
            adjusted, replacements = neutral.subn(b"#363636", icon.read_bytes())
            if replacements:
                (status / icon.name).write_bytes(adjusted)
        for folder, scale in (("status", 1), ("status@2x", 2)):
            index.extend(("", f"[{folder}/{size}]", "Context=Status", "Type=Fixed",
                          f"Size={size}", f"Scale={scale}"))
    (stage / "status@2x").symlink_to("status", target_is_directory=True)
    for name in ("COPYING", "AUTHORS"):
        if (source / name).is_file():
            (stage / name).write_bytes((source / name).read_bytes())
    (stage / "index.theme").write_text("\n".join(index) + "\n", encoding="utf-8")
