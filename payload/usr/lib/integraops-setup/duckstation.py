"""Install the upstream DuckStation AppImage for the current user."""

import hashlib
import json
import os
from pathlib import Path
import platform
from tempfile import NamedTemporaryFile
from urllib.request import Request, urlopen

DOWNLOADS = "https://api.github.com/repos/stenzek/duckstation/releases/tags/latest"
MAX_SIZE = 256 * 1024 * 1024


def installed_path():
    data = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    return data / "integraops-setup" / "DuckStation.AppImage"


def asset_name(machine, cpu_flags):
    if machine in {"x86_64", "amd64"}:
        suffix = "" if "sse4_1" in cpu_flags else "-SSE2"
        return f"DuckStation-x64{suffix}.AppImage"
    if machine == "aarch64":
        return "DuckStation-arm64.AppImage"
    raise ValueError("DuckStation no está disponible desde Setup para esta arquitectura.")


def install():
    if os.geteuid() == 0:
        raise ValueError("Abre Setup con tu cuenta de escritorio.")
    cpu = Path("/proc/cpuinfo").read_text(encoding="ascii", errors="replace")
    name = asset_name(platform.machine(), cpu.split())
    request = Request(DOWNLOADS, headers={"Accept": "application/vnd.github+json"})
    with urlopen(request, timeout=20) as response:
        assets = json.load(response)["assets"]
    asset = next((item for item in assets if item["name"] == name), None)
    if asset is None:
        raise ValueError("La publicación oficial no incluye la versión necesaria.")
    url = f"https://github.com/stenzek/duckstation/releases/download/latest/{name}"
    size, checksum = asset.get("size"), asset.get("digest") or ""
    if (asset.get("browser_download_url") != url or not isinstance(size, int)
            or not 0 < size <= MAX_SIZE or not checksum.startswith("sha256:")):
        raise ValueError("GitHub no publicó datos verificables para esta descarga.")

    destination = installed_path()
    destination.parent.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    received = 0
    with NamedTemporaryFile(dir=destination.parent, delete=False) as pending:
        temporary = Path(pending.name)
        try:
            with urlopen(url, timeout=30) as response:
                while chunk := response.read(1024 * 1024):
                    received += len(chunk)
                    if received > size:
                        raise ValueError("El archivo descargado tiene un tamaño inesperado.")
                    digest.update(chunk)
                    pending.write(chunk)
            if received != size or f"sha256:{digest.hexdigest()}" != checksum:
                raise ValueError("El archivo descargado no coincide con la publicación oficial. Vuelve a intentarlo.")
            pending.flush()
            os.fchmod(pending.fileno(), 0o755)
            temporary.replace(destination)
        finally:
            temporary.unlink(missing_ok=True)
    return destination
