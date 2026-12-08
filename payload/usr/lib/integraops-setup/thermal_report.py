"""Read fan and temperature information exposed by the Apple SMC on Intel iMacs."""

import json
from pathlib import Path
import re
import subprocess
import sys


def read_value(path):
    try:
        return path.read_text(encoding="ascii").strip()
    except (OSError, UnicodeError):
        return ""


def read_number(path):
    try:
        return int(read_value(path))
    except ValueError:
        return None


def find_smc(sysfs):
    paths = sorted((sysfs / "bus/platform/drivers/applesmc").glob("applesmc.*"))
    paths += sorted((sysfs / "devices/platform").glob("applesmc.*"))
    for hwmon in sorted((sysfs / "class/hwmon").glob("hwmon*")):
        if read_value(hwmon / "name") == "applesmc":
            paths.extend((hwmon, hwmon / "device"))
    return next((path for path in paths if (path / "name").is_file()
                 and read_value(path / "name") == "applesmc"
                 and any(path.glob("fan[0-9]*_input"))), None)


def is_hdd_label(label):
    return bool(re.search(r"\b(?:HDD|hard drive|hard disk)\b", label, re.IGNORECASE))


def hdd_fans(smc):
    return [label.with_name(label.name.removesuffix("_label")).resolve()
            for label in sorted(smc.glob("fan[0-9]*_label"))
            if re.fullmatch(r"fan[0-9]+_label", label.name) and is_hdd_label(read_value(label))]


def fan_file(fan, field):
    return fan.with_name(f"{fan.name}_{field}")


def rpm_target(percent, minimum, maximum):
    if not 0 <= percent <= 100 or not 0 < minimum < maximum <= 16000:
        raise RuntimeError("Porcentaje o límites de RPM inválidos.")
    return minimum + ((maximum - minimum) * percent + 99) // 100


def fan_snapshot(sysfs):
    model = apple_model(sysfs)
    if not model:
        return {"error": "Las lecturas del ventilador HDD requieren una iMac Intel."}
    smc = find_smc(sysfs)
    if smc is None:
        return {"error": "applesmc no expone el ventilador de esta iMac."}
    fans = hdd_fans(smc)
    if len(fans) != 1:
        return {"error": "No se identificó un único ventilador HDD."}
    return {key: read_number(fan_file(fans[0], key))
            for key in ("input", "min", "max", "manual", "output")}


def list_disks():
    try:
        result = subprocess.run(
            ["/usr/bin/lsblk", "--json", "--nodeps", "--output", "NAME,TYPE,TRAN,ROTA,RM"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=5, check=True,
        )
        return json.loads(result.stdout)["blockdevices"]
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        return []


def report(sysfs, disks):
    internal = []
    for disk in disks:
        if (disk.get("type") == "disk" and disk.get("tran") in {"sata", "ata", "nvme", "sas"}
                and disk.get("rm") in (False, 0) and disk.get("rota") in (False, True, 0, 1)):
            kind = "HDD" if disk["rota"] else "SSD"
            internal.append(f"{disk['name']} ({kind}, {disk['tran']})")
    yield "Discos en bus interno: " + (", ".join(internal) or "sin confirmación")
    yield "La detección por bus no identifica la bahía donde se instaló cada disco."

    smc = find_smc(sysfs)
    if smc is None:
        yield "El controlador applesmc no expone lecturas de los ventiladores."
        return

    hdd_count = 0
    hdd_fast = False
    for input_path in sorted(smc.glob("fan[0-9]*_input")):
        name = input_path.stem.removesuffix("_input")
        label = read_value(smc / f"{name}_label")
        label = label if re.fullmatch(r"[A-Za-z0-9 ._/-]+", label) else ""
        speed = read_number(input_path)
        minimum = read_number(smc / f"{name}_min")
        maximum = read_number(smc / f"{name}_max")
        manual = read_number(smc / f"{name}_manual")
        values = f"{speed} RPM" if speed is not None and speed >= 0 else "lectura no disponible"
        if minimum is not None and minimum > 0:
            values += f" / mínimo indicado {minimum} RPM"
        if maximum is not None and maximum > 0:
            values += f" / máximo indicado {maximum} RPM"
        if manual == 1:
            target = read_number(smc / f"{name}_output")
            if target is not None and target > 0:
                values += f" / objetivo aplicado {target} RPM"
        mode = {0: "automático", 1: "manual"}.get(manual, "modo no informado")
        yield f"{name} ({label or 'sin etiqueta'}): {values} · {mode}."
        if is_hdd_label(label):
            hdd_count += 1
            hdd_fast = (manual == 0 and speed is not None and maximum is not None
                        and maximum > 0 and 100 * speed >= 95 * maximum)

    temperatures = []
    for label_path in sorted(smc.glob("temp[0-9]*_label")):
        label = read_value(label_path)
        if not re.fullmatch(r"T[A-Za-z0-9 ]{1,3}", label):
            continue
        name = label_path.stem.removesuffix("_label")
        value = read_number(smc / f"{name}_input")
        if value is not None:
            temperatures.append(f"{label} {value / 1000:g} °C")
    yield "Sensores SMC: " + (", ".join(temperatures) or "sin lecturas disponibles")
    if hdd_count != 1:
        yield "La etiqueta del ventilador HDD no se pudo identificar de forma inequívoca."
    elif hdd_fast:
        yield "El ventilador HDD está cerca de su máximo en automático. Si el ruido empezó al sustituir el disco, revisa el sensor térmico de esa bahía."


def apple_model(sysfs):
    model = read_value(sysfs / "class/dmi/id/product_name")
    vendor = read_value(sysfs / "class/dmi/id/sys_vendor")
    if vendor in {"Apple Inc.", "Apple Computer, Inc."} and re.fullmatch(r"iMac(?:Pro)?[0-9]+,[0-9]+", model):
        return model
    return ""


def main():
    sysfs = Path("/sys")
    if sys.argv[1:] == ["--fan-json"]:
        print(json.dumps(fan_snapshot(sysfs)))
        return
    model = apple_model(sysfs)
    if not model:
        return
    print(f"--- Refrigeración iMac ({model}) ---")
    for line in report(sysfs, list_disks()):
        print(line)


if __name__ == "__main__":
    main()
