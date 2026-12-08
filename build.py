"""Build a reproducible Debian package and source ZIP using Python's standard library."""

from gzip import compress
from hashlib import md5, sha256
from io import BytesIO
from pathlib import Path
import re
import tarfile
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo


ROOT = Path(__file__).resolve().parent
PAYLOAD = ROOT / "payload"
EXECUTABLES = {
    "usr/bin/integraops-setup",
    "usr/lib/integraops-setup/apt-guard",
    "usr/lib/integraops-setup/engine",
    "usr/lib/integraops-setup/fan-admin",
    "usr/lib/integraops-setup/setup-admin",
    "usr/lib/integraops-setup/smart-admin",
}
VERSION_MODULE = "usr/lib/integraops-setup/_version.py"
MAINTAINER_SCRIPTS = ("preinst", "postinst", "prerm", "postrm")


def file_bytes(path):
    return path.read_bytes().replace(b"\r\n", b"\n")


def package_version(control):
    return re.search(r"^Version: ([-.\w]+)$", control, re.MULTILINE).group(1)


def tar_gz(files, directories=()):
    raw = BytesIO()
    with tarfile.open(fileobj=raw, mode="w", format=tarfile.USTAR_FORMAT) as archive:
        for name in (".", *("./" + folder for folder in sorted(directories))):
            info = tarfile.TarInfo(name)
            info.uid = info.gid = 0
            info.mode = 0o755
            info.type = tarfile.DIRTYPE
            archive.addfile(info)
        for name, (data, mode) in sorted(files.items()):
            info = tarfile.TarInfo("./" + name)
            info.uid = info.gid = 0
            info.mode = mode
            info.size = len(data)
            archive.addfile(info, BytesIO(data))
    packed = bytearray(compress(raw.getvalue(), mtime=0))
    packed[9] = 255  # Use the same gzip OS identifier on all build hosts.
    return bytes(packed)


def ar_entry(name, content):
    header = f"{name:<16}{0:<12}{0:<6}{0:<6}{'100644':<8}{len(content):<10}\x60\n"
    return header.encode("ascii") + content + (b"\n" if len(content) % 2 else b"")


def main():
    paths = sorted(p for p in (PAYLOAD / "usr").rglob("*") if p.is_file()
                   and "__pycache__" not in p.parts)
    files = {
        p.relative_to(PAYLOAD).as_posix(): (file_bytes(p), 0o644) for p in paths
    }
    for name in EXECUTABLES:
        data, _ = files[name]
        files[name] = (data, 0o755)
    directories = {parent.as_posix() for path in paths
                   for parent in path.relative_to(PAYLOAD).parents if parent != Path(".")}
    control = file_bytes(PAYLOAD / "DEBIAN/control").decode("utf-8")
    size = sum((len(data) + 1023) // 1024 for data, _ in files.values())
    control = control.replace("Description: ", f"Installed-Size: {size}\nDescription: ", 1)
    version = package_version(control)
    files[VERSION_MODULE] = (f"VERSION = {version!r}\n".encode("utf-8"), 0o644)
    sums = "".join(f"{md5(data, usedforsecurity=False).hexdigest()}  {name}\n"
                   for name, (data, _) in sorted(files.items()))
    controls = {"control": (control.encode("utf-8"), 0o644), "md5sums": (sums.encode(), 0o644)}
    controls.update({name: (file_bytes(PAYLOAD / "DEBIAN" / name), 0o755)
                     for name in MAINTAINER_SCRIPTS})
    package = b"!<arch>\n" + b"".join(
        (ar_entry("debian-binary", b"2.0\n"), ar_entry("control.tar.gz", tar_gz(controls)),
         ar_entry("data.tar.gz", tar_gz(files, directories)))
    )

    destination = ROOT / "dist"
    destination.mkdir(exist_ok=True)
    deb = destination / f"integraops-setup_{version}_all.deb"
    deb.write_bytes(package)
    source = destination / f"integraops-setup_{version}_fuente.zip"
    sources = [ROOT / name for name in (".gitignore", "LICENSE", "README.md", "build.py", "verify.py")]
    sources.extend([PAYLOAD / "DEBIAN" / name for name in ("control", *MAINTAINER_SCRIPTS)])
    sources.extend(paths)
    with ZipFile(source, "w", compression=ZIP_DEFLATED) as archive:
        for path in sources:
            relative = path.relative_to(ROOT).as_posix()
            info = ZipInfo("IntegraOps-Setup/" + relative)
            info.create_system = 3
            executable = relative.removeprefix("payload/") in EXECUTABLES or (
                path.parent == PAYLOAD / "DEBIAN" and path.name in MAINTAINER_SCRIPTS)
            info.external_attr = (0o100755 if executable else 0o100644) << 16
            archive.writestr(info, file_bytes(path), compress_type=ZIP_DEFLATED)
    for artifact in (deb, source):
        print(f"{sha256(artifact.read_bytes()).hexdigest()}  {artifact.name}")


if __name__ == "__main__":
    main()
