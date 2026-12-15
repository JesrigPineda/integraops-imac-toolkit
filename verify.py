"""Verify the .deb layout, source parity, script syntax and safety fixtures."""

from configparser import ConfigParser
from hashlib import md5
from io import BytesIO
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
import xml.etree.ElementTree as ET

from build import EXECUTABLES, MAINTAINER_SCRIPTS, PAYLOAD, ROOT, VERSION_MODULE, file_bytes, package_version


BASE = PAYLOAD / "usr/lib/integraops-setup"


def members(package):
    assert package[:8] == b"!<arch>\n"
    offset = 8
    parts = {}
    while offset < len(package):
        header = package[offset:offset + 60]
        assert len(header) == 60 and header[-2:] == b"\x60\n"
        name = header[:16].decode().strip()
        size = int(header[48:58])
        offset += 60
        assert name not in parts and offset + size <= len(package)
        parts[name] = package[offset:offset + size]
        offset += size
        if size % 2:
            assert package[offset:offset + 1] == b"\n"
            offset += 1
    assert list(parts) == ["debian-binary", "control.tar.gz", "data.tar.gz"]
    assert parts["debian-binary"] == b"2.0\n"
    return parts


def verify_package(deb):
    parts = members(deb.read_bytes())
    with tarfile.open(fileobj=BytesIO(parts["control.tar.gz"])) as archive:
        assert {entry.name for entry in archive if entry.isfile()} == {
            "./control", "./md5sums", *("./" + name for name in MAINTAINER_SCRIPTS)}
        for name in MAINTAINER_SCRIPTS:
            member = archive.getmember("./" + name)
            assert member.mode == 0o755 and member.uid == member.gid == 0
            assert archive.extractfile(member).read() == file_bytes(PAYLOAD / "DEBIAN" / name)
        control = archive.extractfile("./control").read().decode()
        assert "Architecture: all\n" in control and "Installed-Size: " in control
        sums = dict(line.split()[::-1] for line in archive.extractfile("./md5sums").read().decode().splitlines())
    files = set()
    with tarfile.open(fileobj=BytesIO(parts["data.tar.gz"])) as archive:
        for entry in archive:
            assert entry.uid == entry.gid == 0
            assert entry.name == "." or entry.name.startswith("./usr")
            if entry.isdir():
                assert entry.mode == 0o755
                continue
            assert entry.isfile()
            name = entry.name.removeprefix("./")
            assert name not in files and ".." not in Path(name).parts
            files.add(name)
            assert entry.mode == (0o755 if name in EXECUTABLES else 0o644)
            data = archive.extractfile(entry).read()
            expected_data = (f"VERSION = {package_version(control)!r}\n".encode("utf-8")
                             if name == VERSION_MODULE else file_bytes(PAYLOAD / name))
            assert data == expected_data
            assert sums[name] == md5(data, usedforsecurity=False).hexdigest()
    assert files == sums.keys() and EXECUTABLES <= files
    expected = {path.relative_to(PAYLOAD).as_posix() for path in (PAYLOAD / "usr").rglob("*")
                if path.is_file() and "__pycache__" not in path.parts}
    assert files == expected | {VERSION_MODULE}

    config = ConfigParser(interpolation=None)
    config.read(PAYLOAD / "usr/share/applications/integraops-setup.desktop", encoding="utf-8")
    launch = config["Desktop Entry"]
    assert launch["Type"] == "Application" and launch["Terminal"] == "false"
    assert launch["Exec"].removeprefix("/") in EXECUTABLES
    policy = ET.parse(PAYLOAD / "usr/share/polkit-1/actions/com.integraops.setup.policy")
    helpers = set()
    for action in policy.findall("action"):
        path = action.findtext("annotate").removeprefix("/")
        assert path in EXECUTABLES
        assert action.findtext("defaults/allow_active") == "auth_admin"
        assert action.findtext("defaults/allow_any") == action.findtext("defaults/allow_inactive") == "no"
        helpers.add(Path(path).name)
    assert helpers == {"smart-admin", "setup-admin", "fan-admin"}
    unit = ConfigParser(interpolation=None)
    unit.read(PAYLOAD / "usr/lib/systemd/system/integraops-hdd-profile.service", encoding="utf-8")
    assert unit["Service"]["Type"] == "notify" and unit["Service"]["Restart"] == "no"
    assert unit["Service"]["ExecStopPost"].endswith("fan-control.py restore")
    assert unit["Service"]["WatchdogSec"] == "12s" and unit["Unit"]["Conflicts"] == "sleep.target"
    ET.parse(PAYLOAD / "usr/share/icons/hicolor/scalable/apps/integraops-setup.svg")
    print(f"DEB, sumas, ejecutables, lanzador e integración polkit: {len(files)} archivos comprobados.")


def verify_scripts(bash):
    for name in MAINTAINER_SCRIPTS:
        subprocess.run([bash, "--posix", "-n"], input=file_bytes(PAYLOAD / "DEBIAN" / name), check=True)
    paths = sorted(path for path in BASE.rglob("*") if path.is_file()
                   and "__pycache__" not in path.parts)
    for path in paths:
        if path.suffix == ".py":
            compile(file_bytes(path), str(path), "exec")
        else:
            subprocess.run([bash, "-n"], input=file_bytes(path), check=True)
    subprocess.run([bash, "-n"], input=file_bytes(PAYLOAD / "usr/bin/integraops-setup"), check=True)
    for line, expected in (
        ("vlc - < 1.0 /var/cache/apt/archives/vlc.deb", True),
        ("vlc - < 1.0 **CONFIGURE**", True),
        ("linux-firmware - < 1.0 /var/cache/apt/archives/linux-firmware.deb", False),
        ("libssl3 1.0 < 1.1 /var/cache/apt/archives/libssl3.deb", False),
        ("vlc 1.0 > - **REMOVE**", False),
        ("openssh-server - < 1.0 **CONFIGURE**", False),
        ("libfoo 1.0 = 1.0 **CONFIGURE**", False),
    ):
        # Source the shell logic in the test process without installing any package.
        guard = str(BASE.joinpath("apt-guard").relative_to(ROOT)).replace(os.sep, "/")
        code = subprocess.run([bash, "-p", guard], cwd=ROOT,
                              input=f"VERSION 2\nAPT::Architecture=amd64\n\n{line}\n".encode(),
                              capture_output=True).returncode
        assert (code == 0) == expected, (line, code)
    for line, expected in (
        ("broadcom-sta-dkms 1.0 > - **REMOVE**", True),
        ("broadcom-sta-common 1.0 > - **REMOVE**", False),
        ("broadcom-sta-dkms 1.0 < 2.0 **CONFIGURE**", False),
        ("network-manager 1.0 > - **REMOVE**", False),
    ):
        code = subprocess.run([bash, "-p", guard, "b43-repair", "broadcom-sta-dkms"], cwd=ROOT,
                              input=f"VERSION 2\n\n{line}\n".encode(), capture_output=True).returncode
        assert (code == 0) == expected, (line, code)
    print("Sintaxis Bash/Python y protección de APT: instalación normal y retirada autorizada de STA comprobadas.")

    smart = BASE / "smart-result.py"
    fixtures = [
        ({"smartctl": {"exit_status": 0}, "smart_status": {"passed": True}}, 0),
        ({"smartctl": {"exit_status": 8}, "smart_status": {"passed": False}}, 10),
        ({"smartctl": {"exit_status": 2}}, 11),
        ({"smartctl": {"exit_status": 0}, "smart_status": {"passed": True},
          "ata_smart_attributes": {"table": [{"id": 197, "raw": {"value": 2}}]}}, 10),
        ({"smartctl": {"exit_status": 0}, "smart_status": {"passed": True},
          "nvme_smart_health_information_log": {"critical_warning": 4}}, 10),
    ]
    for fixture, expected in fixtures:
        fixture["serial_number"] = "SENSITIVE-TEST-SERIAL"
        result = subprocess.run([sys.executable, str(smart), "/dev/test"],
                                input=json.dumps(fixture).encode(), capture_output=True)
        assert result.returncode == expected and b"SENSITIVE-TEST-SERIAL" not in result.stdout
    result = subprocess.run([sys.executable, str(smart), "/dev/test"], input=b"{", capture_output=True)
    assert result.returncode == 11
    print("Clasificación SMART: 6 respuestas simuladas comprobadas.")

    healthy = {"smartctl": {"exit_status": 0}, "smart_status": {"passed": True}}
    for fields, expected in (
        ({"power_on_time": {"hours": 18025}, "temperature": {"current": 39}},
         ("18025 h", "39 °C", "Desgaste estimado del SSD: no informado")),
        ({"nvme_smart_health_information_log": {
             "power_on_hours": 0, "temperature": 32, "percentage_used": 0, "power_cycles": 42,
             "available_spare": 8, "available_spare_threshold": 10}},
         ("0 h", "32 °C", "0 % consumido", "Ciclos de encendido: 42",
          "Vida útil estimada restante: 100 %", "Reserva NVMe: 8 %", "Aviso de reserva:")),
        ({"endurance_used": {"current_percent": 108}},
         ("Horas de uso: no informado", "Temperatura: no informada", "108 % consumido", "Aviso de desgaste:")),
        ({"power_on_time": {"hours": True}, "temperature": {"current": None},
          "endurance_used": {"current_percent": -1}},
         ("Horas de uso: no informado", "Temperatura: no informada", "Desgaste estimado del SSD: no informado")),
    ):
        result = subprocess.run([sys.executable, "-X", "utf8", str(smart), "/dev/test"],
                                input=json.dumps(healthy | fields).encode(), capture_output=True)
        assert result.returncode == 0, result.stderr
        assert all(fragment in result.stdout.decode("utf-8") for fragment in expected), result.stdout

    usage = runpy.run_path(str(smart))["describe_usage"]
    ata = {"device": {"protocol": "ATA"}}
    vendor = {"in_smartctl_database": True, "ata_smart_attributes": {"table": [
        {"id": 202, "name": "Percent_Lifetime_Remain", "value": 84, "raw": {"value": 16}},
    ]}}
    assert "16 % consumido" in usage(ata | vendor, "/dev/test")
    assert "84 % (atributo ATA normalizado" in usage(ata | vendor, "/dev/test")
    assert "Desgaste estimado del SSD: no informado" in usage(
        ata | vendor | {"in_smartctl_database": False}, "/dev/test")
    reported = {"ata_device_statistics": {"pages": [{"number": 7, "table": [
        {"offset": 8, "value": 84, "flags": {"valid": True}},
    ]}]}}
    assert "16 % (estadística ATA" in usage(ata | reported, "/dev/test")
    assert "las dos lecturas difieren" in usage(ata | reported | vendor, "/dev/test").lower()
    sample = {"power_on_time": {"hours": 1000}, "endurance_used": {"current_percent": 20}}
    assert "4 000 h más de uso" in usage(sample, "/dev/test", disk_kind="SSD")
    hdd = usage({"power_on_time": {"hours": 1000}}, "/dev/test", disk_kind="HDD")
    assert "Vida útil del HDD" in hdd and "Desgaste estimado del SSD" not in hdd
    conflict = usage(ata | reported | vendor | sample | {"endurance_used": {}}, "/dev/test")
    assert "no calculable porque los indicadores discrepan" in conflict and "h más de uso" not in conflict
    response = {"ata_device_statistics": {"pages": [{"number": 7, "table": [
        {"offset": 8, "value": 27, "flags": {"valid": True}}
    ]}]}}
    with patch("subprocess.run", return_value=subprocess.CompletedProcess(
            [], 0, json.dumps(response).encode())) as probe:
        assert "27 % consumido" in usage(ata, "/dev/test", read_ata_details=True)
        probe.assert_called_once()
        assert probe.call_args.args[0][-3:] == ["devstat,7", "--", "/dev/test"]
    with patch("subprocess.run", side_effect=subprocess.TimeoutExpired("smartctl", 8)):
        assert "Desgaste estimado del SSD: no informado" in usage(ata, "/dev/test", read_ata_details=True)
    print("Datos de uso SMART: HDD, NVMe, SATA, valores ausentes y consulta opcional comprobados.")


def verify_thermal_report():
    thermal = runpy.run_path(str(BASE / "thermal_report.py"))
    report = thermal["report"]
    disks = [
        {"name": "sda", "type": "disk", "tran": "sata", "rota": False, "rm": False},
        {"name": "sdb", "type": "disk", "tran": "usb", "rota": False, "rm": False},
        {"name": "sdc", "type": "disk", "tran": "sata", "rota": True, "rm": False},
    ]
    with TemporaryDirectory() as directory:
        sysfs = Path(directory)
        assert "no expone" in "\n".join(report(sysfs, disks))
        assert "error" in thermal["fan_snapshot"](sysfs)
        dmi = sysfs / "class/dmi/id"
        dmi.mkdir(parents=True)
        (dmi / "product_name").write_text("iMac12,1", encoding="ascii")
        (dmi / "sys_vendor").write_text("Apple Inc.", encoding="ascii")
        smc = sysfs / "devices/platform/applesmc.768"
        smc.mkdir(parents=True)
        files = {
            "name": "applesmc", "fan1_label": "CPU", "fan1_input": "1500",
            "fan2_label": "HDD", "fan2_input": "6100", "fan2_min": "1200",
            "fan2_max": "6300", "fan2_manual": "0", "fan2_output": "6300",
            "temp1_label": "TH0P", "temp1_input": "36500",
        }
        for name, content in files.items():
            (smc / name).write_text(content, encoding="ascii")

        result = "\n".join(report(sysfs, disks))
        assert "sda (SSD, sata)" in result and "sdc (HDD, sata)" in result and "sdb" not in result
        assert "fan2 (HDD): 6100 RPM / mínimo indicado 1200 RPM / máximo indicado 6300 RPM" in result
        assert "TH0P 36.5 °C" in result and "cerca de su máximo en automático" in result
        assert all((smc / name).read_text(encoding="ascii") == value for name, value in files.items())

        (smc / "fan2_manual").write_text("1", encoding="ascii")
        (smc / "fan2_output").write_text("2220", encoding="ascii")
        assert thermal["fan_snapshot"](sysfs) == {
            "input": 6100, "min": 1200, "max": 6300, "manual": 1, "output": 2220}
        result = "\n".join(report(sysfs, disks))
        assert "cerca de su máximo en automático" not in result and "objetivo aplicado 2220 RPM" in result
        (smc / "fan2_label").write_text("", encoding="ascii")
        assert "de forma inequívoca" in "\n".join(report(sysfs, []))
        assert "error" in thermal["fan_snapshot"](sysfs)
    print("Refrigeración iMac: SSD interno/USB, HDD, RPM y sensores simulados comprobados.")


def verify_fan_profile():
    fan = runpy.run_path(str(BASE / "fan-control.py"))
    assert fan["rpm_target"](0, 1200, 6300) == 1200
    assert fan["rpm_target"](50, 1200, 6300) == 3750
    assert fan["rpm_target"](100, 1200, 6300) == 6300
    for percent in (-1, 101):
        try:
            fan["rpm_target"](percent, 1200, 6300)
        except RuntimeError:
            pass
        else:
            raise AssertionError("The fan accepted an out-of-range percentage.")

    with TemporaryDirectory() as directory:
        root = Path(directory)
        smc = root / "devices/platform/applesmc.768"
        smc.mkdir(parents=True)
        dmi = root / "class/dmi/id"
        dmi.mkdir(parents=True)
        (dmi / "product_name").write_text("iMac11,2", encoding="ascii")
        (dmi / "sys_vendor").write_text("Apple Inc.", encoding="ascii")
        for name, value in {
            "name": "applesmc", "fan1_label": "CPU", "fan1_input": "1500", "fan1_manual": "0",
            "fan2_label": "HDD", "fan2_input": "3200", "fan2_min": "1200",
            "fan2_max": "6300", "fan2_manual": "0", "fan2_output": "6100",
            "temp1_label": "TC0P", "temp1_input": "48000",
            "temp2_label": "TH0P", "temp2_input": "36000",
        }.items():
            (smc / name).write_text(value, encoding="ascii")
        state = root / "active"
        profile = root / "saved"
        profile.write_text("0\n", encoding="ascii")
        assert fan["saved_percent"](profile) == 0
        profile.write_text("100\n", encoding="ascii")
        assert fan["saved_percent"](profile) == 100
        manual = smc / "fan2_manual"
        temperature = smc / "temp2_input"
        disks = [{"name": "sda", "type": "disk", "tran": "sata", "rota": False, "rm": False}]
        controls = fan["run_profile"].__globals__
        state.write_text(str((smc / "fan2").resolve()), encoding="ascii")
        unexpected_write = Mock(side_effect=AssertionError("Cleanup rewrote an already automatic fan."))
        with patch.dict(controls, write_number=unexpected_write):
            fan["restore"](root, state)
        assert not state.exists()

        def during_trial():
            assert state.exists() and manual.read_text(encoding="ascii").strip() == "1"
            assert (smc / "fan2_output").read_text(encoding="ascii").strip() == "1200"
            assert (smc / "fan1_manual").read_text(encoding="ascii") == "0"

        notifications = []
        with patch.dict(controls, list_disks=lambda: disks, notify=notifications.append):
            def stop(_):
                during_trial()
                raise SystemExit(0)

            with patch("time.sleep", side_effect=stop):
                try:
                    fan["run_profile"](0, root, state)
                except SystemExit as error:
                    assert error.code == 0
            assert manual.read_text(encoding="ascii").strip() == "0" and not state.exists()
            assert any(message.startswith("READY=1") for message in notifications)
            assert "WATCHDOG=1" in notifications

            def lose_sensor(_):
                during_trial()
                temperature.unlink()

            with patch("time.sleep", side_effect=lose_sensor):
                try:
                    fan["run_profile"](0, root, state)
                except RuntimeError as error:
                    assert "TH0P" in str(error)
                else:
                    raise AssertionError("The fan continued after losing a thermal sensor.")
            assert manual.read_text(encoding="ascii").strip() == "0" and not state.exists()

            try:
                fan["run_profile"](0, root, state)
            except RuntimeError:
                assert manual.read_text(encoding="ascii").strip() == "0" and not state.exists()
            else:
                raise AssertionError("The fan trial started without a drive temperature.")
        other_fan = smc / "fan1_manual"
        other_fan.write_text("1", encoding="ascii")
        manual.write_text("1", encoding="ascii")
        with patch.dict(controls, list_disks=lambda: disks):
            try:
                fan["run_profile"](0, root, state)
            except RuntimeError as error:
                assert "Volver a automático" in str(error)
            else:
                raise AssertionError("The profile took over an existing manual mode.")
        assert not state.exists() and manual.read_text(encoding="ascii") == "1"

        with patch("time.sleep"):
            fan["return_to_automatic"](root, state)
        assert manual.read_text(encoding="ascii").strip() == "0"
        assert other_fan.read_text(encoding="ascii") == "1"

        with patch("time.sleep", side_effect=lambda _: manual.write_text("1", encoding="ascii")):
            try:
                fan["return_to_automatic"](root, state)
            except RuntimeError as error:
                assert "volvió a modo manual" in str(error)
            else:
                raise AssertionError("The fan mode check missed a competing manual setting.")

        manual.unlink()
        with patch("time.sleep"):
            try:
                fan["return_to_automatic"](root, state)
            except RuntimeError as error:
                assert "No se pudo leer el modo del ventilador HDD" in str(error)
            else:
                raise AssertionError("A missing fan mode was reported as automatic.")
        assert not manual.exists()
    print("Perfil HDD: 0–100 %, lectura guardada, latido, restauración y pérdida de sensor comprobados.")
    print("Recuperación HDD: modo manual previo, reactivación externa y modo ilegible comprobados.")


def verify_fan_sensors():
    fan = runpy.run_path(str(BASE / "fan-control.py"))
    select = fan["temperature_limits"]
    check = fan["check_temperatures"]
    with TemporaryDirectory() as directory:
        root = Path(directory)
        smc = root / "devices/platform/applesmc.768"
        coretemp = root / "class/hwmon/hwmon0"
        dmi = root / "class/dmi/id"
        block = root / "class/block/sda"
        for folder in (smc, coretemp, dmi, block):
            folder.mkdir(parents=True)
        for path, value in {
            dmi / "product_name": "iMac11,2", dmi / "sys_vendor": "Apple Inc.",
            coretemp / "name": "coretemp", coretemp / "temp1_label": "Core 0",
            coretemp / "temp1_input": "46000", smc / "temp1_label": "Tm0p",
            smc / "temp1_input": "48000", smc / "temp2_label": "TH0p",
            smc / "temp2_input": "8000", block / "diskseq": "1",
        }.items():
            path.write_text(value, encoding="ascii")
        disk = {"name": "sda"}
        reads = []

        def smart(device):
            reads.append(device)
            return 34000

        with patch.dict(select.__globals__, ssd_temperature=smart):
            fallback = select(root, smc, disk)
            assert [name for name, _, _ in fallback] == [
                "CPU Intel (Core 0)", "Placa iMac (Tm0p)", "SSD SMART (/dev/sda)"]
            check(fallback)
            assert reads == ["/dev/sda"]
            (block / "diskseq").write_text("2", encoding="ascii")
            try:
                check(fallback)
            except RuntimeError as error:
                assert "SSD SMART" in str(error)
            else:
                raise AssertionError("A replacement drive inherited the original thermal reading.")

            (smc / "temp2_input").write_text("37000", encoding="ascii")
            normal = select(root, smc, disk)
            assert [name for name, _, _ in normal] == ["CPU Intel (Core 0)", "Bahía HDD (TH0p)"]
            check(normal)
            assert len(reads) == 1

            # A 2011 iMac can report an implausible 9 °C from both original bay keys.
            (dmi / "product_name").write_text("iMac12,1", encoding="ascii")
            (smc / "temp1_label").write_text("Tm0P", encoding="ascii")
            (smc / "temp2_label").write_text("TH0O", encoding="ascii")
            (smc / "temp2_input").write_text("9000", encoding="ascii")
            (smc / "temp3_label").write_text("TH1O", encoding="ascii")
            (smc / "temp3_input").write_text("9000", encoding="ascii")
            for model in ("iMac12,1", "iMac12,2"):
                (dmi / "product_name").write_text(model, encoding="ascii")
                fallback_2011 = select(root, smc, disk)
                assert [name for name, _, _ in fallback_2011] == [
                    "CPU Intel (Core 0)", "Placa iMac (Tm0P)", "SSD SMART (/dev/sda)"]
                check(fallback_2011)
            assert reads == ["/dev/sda"] * 3

        (smc / "temp2_input").write_text("8000", encoding="ascii")
        for unavailable, expected in ((smc / "temp1_input", "placa iMac"),
                                      (coretemp / "temp1_input", "CPU")):
            value = unavailable.read_text(encoding="ascii")
            unavailable.unlink()
            try:
                select(root, smc, disk)
            except RuntimeError as error:
                assert expected in str(error)
            else:
                raise AssertionError("Missing thermal source was accepted.")
            unavailable.write_text(value, encoding="ascii")
    print("Sensores HDD: coretemp, bahía, alternativa SMART más placa (iMac11,2, iMac12,1 e iMac12,2) y pérdida de lecturas comprobados.")


def verify_connectivity():
    report = runpy.run_path(str(BASE / "connectivity.py"))["report"]
    with TemporaryDirectory() as directory:
        root = Path(directory)
        wifi = root / "class/rfkill/rfkill0"
        wifi.mkdir(parents=True)
        (wifi / "type").write_text("wlan", encoding="ascii")
        (wifi / "soft").write_text("1", encoding="ascii")
        (wifi / "hard").write_text("0", encoding="ascii")
        bluetooth = "Controller 01:23:45:67:89:AB iMac\n    Powered: yes\n"
        result = "\n".join(report(root, "wifi:unavailable\n", bluetooth))
        assert "bloqueados (software)" in result and "predeterminado encendido" in result
        assert "01:23:45:67:89:AB" not in result
        (wifi / "soft").write_text("0", encoding="ascii")
        online = "\n".join(report(root, "wifi:connected\nethernet:connected\n", None))
        assert "Wi-Fi: conectado a una red." in online and "Bluetooth: Linux no detectó" in online
        applets = "['panel1:right:2:network@cinnamon.org:5']"
        configured = "\n".join(report(root, "wifi:disconnected\n", None, cinnamon=True, applets=applets))
        missing = "\n".join(report(root, "wifi:connected\n", None, cinnamon=True, applets="@as []"))
        assert "sin conexión" in configured and "applet de Cinnamon está configurado" in configured
        assert "conectado a una red" in missing and "falta el applet" in missing
    print("Conectividad: Wi-Fi conectado o bloqueado, y Bluetooth sin exportar direcciones comprobados.")


def verify_package_preview(bash):
    fixture = r"""
set -eu
source "$1"
scenario=$2
shift 2
supported_os() { return 0; }
has_broadcom_wifi() { [[ $scenario == sta ]]; }
wifi_interface_exists() { return 1; }
sta_conflicts() { printf '%s\n' broadcom-sta-dkms broadcom-sta-common; }
timeout() {
    if [[ $1 == --kill-after=* ]]; then shift; fi
    shift
    "$@"
}
apt-cache() {
    [[ $1 == policy ]] || return 99
    shift
    for pkg in "$@"; do
        case "$scenario:$pkg" in
            installed:*|*:libreoffice-calc) installed=1 ;;
            *) installed='(none)' ;;
        esac
        candidate=1
        if [[ $scenario == missing && $pkg == libreoffice-l10n-es ]]; then candidate='(none)'; fi
        printf '%s:\n  Installed: %s\n  Candidate: %s\n' "$pkg" "$installed" "$candidate"
    done
}
apt-get() {
    [[ $1 == -s && $2 == --no-remove && $3 == --no-install-recommends && $4 == --no-upgrade &&
       $5 == install && $6 == -- ]] || return 99
    [[ $* != *libreoffice-calc* ]] || return 98
    case $scenario in
        installed) return 97 ;;
        heif)
            if [[ $7 == libheif-examples ]]; then
                printf '%s\n' 'Inst libheif-examples (2 stable [amd64])' 'Conf heif-gdk-pixbuf (2 stable [amd64])'
            else
                [[ $* != *libheif-examples* ]] || return 96
                printf '%s\n' 'Inst vlc (2 stable [amd64])' 'Conf vlc (2 stable [amd64])'
            fi ;;
        upgrade) printf '%s\n' 'Inst old-dep [1] (2 stable [amd64])' ;;
        *) printf '%s\n' 'Inst dependency (1 stable [amd64])' 'Inst libreoffice-writer (1 stable [amd64])' ;;
    esac
}
preview_modules "$@"
"""
    relative = str((BASE / "modules/packages.sh").relative_to(ROOT)).replace(os.sep, "/")
    scenarios = (
        ("ok", ["office"], 0, ("Ya instalados: libreoffice-calc", "Instalación prevista con dependencias: dependency")),
        ("missing", ["office"], 20, ("Sin candidato en la caché actual: libreoffice-l10n-es",)),
        ("upgrade", ["office"], 20, ("La simulación requiere cambios en paquetes existentes",)),
        ("heif", ["media"], 20, ("Instalación prevista con dependencias: vlc", "HEIF omitido:")),
        ("installed", ["office"], 0, ("La simulación no requiere instalar paquetes nuevos.",)),
        ("installed", ["system"], 0, ("Sistema: al autorizar se aplicarán actualizaciones",)),
        ("sta", ["network"], 0, ("Controlador de red: se retomará", "Paquetes STA en conflicto: broadcom-sta-dkms,broadcom-sta-common")),
        ("installed", ["formats", "vlc", "audacious"], 0, ("Ya instalados:", "audacious")),
        ("installed", ["arcade"], 0, ("Ya instalados: mame",)),
        ("ok", ["unknown"], 64, ()),
    )
    for scenario, modules, code, expected in scenarios:
        completed = subprocess.run([bash, "-s", "--", relative, scenario, *modules],
                                   input=fixture.encode(), capture_output=True, cwd=ROOT)
        assert completed.returncode == code, (scenario, completed.stderr, completed.stdout)
        output = completed.stdout.decode("utf-8")
        assert all(line in output for line in expected), (scenario, output)
    print("Vista previa APT: paquetes instalados, dependencias, faltantes, bloqueos y selección inválida comprobados.")


def verify_network_repair(bash):
    fixture = r"""
set -eu
source "$1"
scenario=$2
BASE=/usr/lib/integraops-setup
has_broadcom_wifi() { return 0; }
wifi_interface_exists() { [[ $scenario == working ]]; }
reboot_required() { [[ $scenario == reboot ]]; }
sta_conflicts() { printf '%s\n' broadcom-sta-dkms; }
modinfo() { printf '%s\n' 'Se consultó el módulo'; return 99; }
timeout() { shift 2; "$@"; }
apt-get() {
    if [[ $1 == -s ]]; then
        printf '%s\n' 'Purg broadcom-sta-dkms [1]'
        if [[ $scenario == extra ]]; then printf '%s\n' 'Purg network-manager [1]'; fi
    else
        [[ $* == *'apt-guard b43-repair broadcom-sta-dkms'* ]] || return 99
        printf '%s\n' 'Se llamó a APT con protección'
    fi
}
case $scenario in
    extra|purge) purge_sta_conflicts broadcom-sta-dkms ;;
    approved) apply_network_driver broadcom-sta-dkms ;;
    *) apply_network_driver "" ;;
esac
"""
    packages = BASE / "modules/packages.sh"
    for scenario, code, expected in (
        ("reboot", 20, "retomar la preparación del Wi-Fi"),
        ("working", 0, "se conserva su controlador actual"),
        ("conflict", 20, "falta autorización"),
        ("approved", 20, "el kernel activo no ofrece el módulo"),
        ("extra", 20, "APT propuso otros cambios"),
        ("purge", 0, "Se llamó a APT con protección"),
    ):
        result = subprocess.run([bash, "-s", "--", str(packages), scenario],
                                input=fixture, capture_output=True, text=True)
        assert result.returncode == code and expected in result.stdout, (scenario, result)
        if scenario != "purge":
            assert "Se llamó a APT con protección" not in result.stdout, result
    print("Wi-Fi Broadcom: aplazamiento, interfaz existente, autorización y alcance de la purga comprobados.")


def verify_desktop_shortcuts():
    module = runpy.run_path(str(BASE / "office_shortcuts.py"))
    create = module["create_shortcuts"]
    with TemporaryDirectory() as directory:
        root = Path(directory)
        desktop = root / "Escritorio"
        applications = root / "applications"
        desktop.mkdir()
        applications.mkdir()
        (applications / "libreoffice-writer.desktop").touch()
        old = desktop / "integraops-libreoffice-writer.desktop"
        old.write_text("[Desktop Entry]\nType=Application\nName=Documentos (Writer)\n"
                       "Exec=/usr/bin/libreoffice --writer %U\nIcon=libreoffice-writer\nTerminal=false\n")
        installed = {"celluloid", "vlc", "rhythmbox", "libreoffice"}
        with patch.dict(create.__globals__, {"desktop_directory": lambda: desktop,
                                             "APPLICATION_DIR": applications,
                                             "browser_command": lambda: ["gtk-launch", "firefox.desktop"]}), \
                patch.object(os, "geteuid", return_value=1000), \
                patch("shutil.which", side_effect=lambda name: name if name in installed else None), \
                patch("subprocess.run") as trust:
            messages, pending = create(cinnamon=True, video="celluloid", audio="rhythmbox")
            assert not pending and len(messages) == 4
            assert "metadata::trusted" in trust.call_args.args[0]
            assert not old.exists()
            assert (desktop / "Internet.desktop").is_file()
            assert (desktop / "Oficina/Documentos.desktop").is_file()
            videos = desktop / "Multimedia/Vídeos.desktop"
            music = desktop / "Multimedia/Música.desktop"
            assert "Exec=celluloid" in videos.read_text()
            assert os.access(videos, os.X_OK)
            assert "Exec=rhythmbox" in music.read_text()
            music.write_text("archivo personal")
            count = len(list(desktop.rglob("*.desktop")))
            messages, pending = create(cinnamon=False, video="vlc", audio="rhythmbox")
            assert pending and any("archivo del usuario" in line for line in messages)
            assert "metadata::xfce-exe-checksum" in trust.call_args.args[0]
            assert "Exec=vlc" in videos.read_text()
            assert music.read_text() == "archivo personal"
            assert len(list(desktop.rglob("*.desktop"))) == count
    print("Accesos de escritorio: grupos, selección, actualización y archivos personales comprobados.")


if __name__ == "__main__":
    version = package_version(file_bytes(PAYLOAD / "DEBIAN/control").decode("utf-8"))
    deb = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "dist" / f"integraops-setup_{version}_all.deb"
    bash = sys.argv[2] if len(sys.argv) > 2 else "bash"
    verify_package(deb)
    verify_scripts(bash)
    verify_thermal_report()
    verify_fan_profile()
    verify_fan_sensors()
    verify_connectivity()
    verify_package_preview(bash)
    verify_network_repair(bash)
    verify_desktop_shortcuts()
