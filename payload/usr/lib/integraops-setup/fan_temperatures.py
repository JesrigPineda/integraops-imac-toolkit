"""Select and monitor thermal sources for the iMac HDD fan controller."""

from functools import partial
import json
import re
import subprocess
import time

from thermal_report import apple_model, read_number, read_value


# Documented board readings for the iMac models that support the SSD fallback.
BOARD_SENSORS = {
    "iMac10,1": {"TN0H"},
    "iMac11,2": {"Tm0p", "Tm0P"},
    "iMac11,3": {"Tm0p", "Tm0P"},
    "iMac12,1": {"Tm0p", "Tm0P"},
    "iMac12,2": {"Tm0p", "Tm0P"},
}


def sysfs_sensors(directory, pattern, description, limit):
    sensors = []
    for label_path in sorted(directory.glob("temp[0-9]*_label")):
        label = read_value(label_path)
        path = label_path.with_name(label_path.name.replace("_label", "_input"))
        if pattern.fullmatch(label) and (read_number(path) or 0) >= 10000:
            sensors.append((f"{description} ({label})", partial(read_number, path), limit))
    return sensors


def ssd_temperature(device):
    try:
        result = subprocess.run(
            ["/usr/sbin/smartctl", "-j", "-H", "-A", "-n", "standby", "--", device],
            capture_output=True, timeout=4, check=True,
        )
        temperature = json.loads(result.stdout).get("temperature", {}).get("current")
    except (OSError, ValueError, AttributeError, subprocess.SubprocessError):
        return None
    return temperature * 1000 if type(temperature) is int else None


def cached_ssd_temperature(sysfs, device, name):
    block = sysfs / "class/block" / name
    identity = block.resolve()
    generation = read_value(block / "diskseq")
    next_sample = 0.0
    reading = None

    def read():
        nonlocal next_sample, reading
        now = time.monotonic()
        if block.resolve() != identity or read_value(block / "diskseq") != generation:
            return None
        if now >= next_sample:
            reading = ssd_temperature(device)
            next_sample = now + 5
        return reading

    return read


def temperature_limits(sysfs, directory, disk):
    cpu = sysfs_sensors(directory, re.compile(r"TC[0-9][A-Za-z0-9]"), "CPU SMC", 75000)
    for hwmon in sorted((sysfs / "class/hwmon").glob("hwmon*")):
        if read_value(hwmon / "name") == "coretemp":
            cpu.extend(sysfs_sensors(hwmon, re.compile(r"(?:Core|Package id) [0-9]+"), "CPU Intel", 75000))
    bay = sysfs_sensors(directory, re.compile(r"TH[0-9][A-Za-z0-9]"), "Bahía HDD", 50000)

    if not cpu:
        raise RuntimeError("Falta temperatura válida de CPU. Ni applesmc ni coretemp informan una lectura utilizable.")
    if bay:
        return cpu + bay

    model = apple_model(sysfs)
    keys = BOARD_SENSORS.get(model)
    if not keys:
        raise RuntimeError(f"Falta temperatura válida de la bahía HDD. El modelo {model} requiere "
                           "revisar el sensor original de la bahía.")
    board = sysfs_sensors(directory, re.compile("|".join(sorted(keys))), "Placa iMac", 70000)
    if not board:
        raise RuntimeError("Falta temperatura válida de la bahía HDD y de la placa iMac. "
                           "Revisa el sensor de la bahía.")
    name = disk.get("name")
    if not isinstance(name, str) or not re.fullmatch(r"sd[a-z]+", name):
        raise RuntimeError("Falta temperatura válida de la bahía HDD y no se identificó un SSD SATA para SMART.")
    device = f"/dev/{name}"
    ssd = cached_ssd_temperature(sysfs, device, name)
    if (ssd() or 0) < 10000:
        raise RuntimeError(f"Falta temperatura válida de la bahía HDD. SMART no dio una lectura del SSD {device}.")
    return cpu + board + [(f"SSD SMART ({device})", ssd, 50000)]


def check_temperatures(sources):
    readings = {}
    for label, read, limit in sources:
        value = read()
        if value is None or value < 10000 or value >= limit:
            detail = "sin lectura válida" if value is None or value < 10000 else f"{value / 1000:g} °C"
            raise RuntimeError(f"Control manual detenido por temperatura de {label} ({detail}).")
        group = label.split(" (", 1)[0]
        if group.startswith("CPU"):
            group = "CPU máxima"
        readings[group] = max(readings.get(group, 0), value)
    return readings
