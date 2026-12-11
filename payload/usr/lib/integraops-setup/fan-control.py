"""Supervise the saved HDD fan profile and restore automatic control on exit."""

import os
from pathlib import Path
import re
import signal
import socket
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fan_temperatures import check_temperatures, temperature_limits
from thermal_report import apple_model, fan_file, find_smc, hdd_fans, list_disks, read_number, read_value, rpm_target


SYSFS = Path("/sys")
STATE = Path("/run/integraops-hdd-fan/active")
PROFILE = Path("/etc/integraops-hdd-fan")
PERCENT = re.compile(r"(?:[0-9]|[1-9][0-9]|100)")


def hdd_fan(sysfs):
    if not apple_model(sysfs):
        raise RuntimeError("El control manual requiere una iMac Intel reconocida.")
    smc = find_smc(sysfs)
    if smc is None:
        raise RuntimeError("applesmc no expone los ventiladores.")
    targets = hdd_fans(smc)
    if len(targets) != 1:
        raise RuntimeError("No se identificó un único ventilador HDD.")
    return targets[0]


def require_ssd(disks):
    internal = [d for d in disks if d.get("type") == "disk"
                and d.get("tran") not in {"usb", "ieee1394"} and d.get("rm") not in (1, True)]
    if (len(internal) != 1 or internal[0].get("tran") not in {"sata", "ata"}
            or internal[0].get("rota") not in (0, False)):
        raise RuntimeError("Se requiere un solo disco interno identificado como SSD SATA.")
    return internal[0]


def write_number(path, number):
    path.write_text(f"{number}\n", encoding="ascii")


def read_fan_mode(path):
    try:
        value = path.read_text(encoding="ascii").strip()
    except (OSError, UnicodeError) as error:
        reason = getattr(error, "strerror", None) or str(error)
        raise RuntimeError(f"No se pudo leer el modo del ventilador HDD ({path.name}): {reason}.") from error
    if value not in {"0", "1"}:
        raise RuntimeError(f"El SMC devolvió un modo de ventilador desconocido ({path.name}).")
    return int(value)


def require_automatic(path):
    if read_fan_mode(path) == 1:
        raise RuntimeError("El ventilador HDD ya está en modo manual. Pulsa Volver a automático "
                           "y después aplica el perfil guardado.")


def restore(sysfs=SYSFS, state=STATE):
    if not state.exists():
        return
    original = read_value(state)
    fan = hdd_fan(sysfs)
    if str(fan) != original:
        raise RuntimeError("La identidad del ventilador cambió. Revisa la refrigeración antes de continuar.")
    manual = fan_file(fan, "manual")
    if read_fan_mode(manual) == 1:
        write_number(manual, 0)
        if read_fan_mode(manual) != 0:
            raise RuntimeError("No se pudo confirmar el retorno al modo automático.")
    state.unlink(missing_ok=True)
    print("Ventilador HDD restaurado a automático.", flush=True)


def return_to_automatic(sysfs=SYSFS, state=STATE):
    restore(sysfs, state)
    manual = fan_file(hdd_fan(sysfs), "manual")
    if read_fan_mode(manual) == 1:
        write_number(manual, 0)
        if read_fan_mode(manual) != 0:
            raise RuntimeError("El SMC no confirmó el modo automático del ventilador HDD.")
    time.sleep(2)
    if read_fan_mode(manual) != 0:
        raise RuntimeError("El ventilador HDD volvió a modo manual. Revisa si otra aplicación "
                           "o servicio controla el ventilador antes de volver a intentarlo.")
    print("Modo automático confirmado en el ventilador HDD.", flush=True)


def notify(message):
    address = os.environ.get("NOTIFY_SOCKET")
    if not address:
        raise RuntimeError("El perfil requiere la supervisión de systemd.")
    if address.startswith("@"):
        address = "\0" + address[1:]
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as channel:
        channel.settimeout(1)
        channel.sendto(message.encode("utf-8"), address)


def saved_percent(profile=PROFILE):
    value = read_value(profile)
    if not PERCENT.fullmatch(value):
        raise RuntimeError("Selecciona y guarda un porcentaje del 0 al 100.")
    return int(value)


def run_profile(percent, sysfs=SYSFS, state=STATE):
    if state.exists():
        raise RuntimeError("Hay una restauración pendiente. Usa Volver a automático.")
    fan = hdd_fan(sysfs)
    disk = require_ssd(list_disks())
    manual, output = fan_file(fan, "manual"), fan_file(fan, "output")
    require_automatic(manual)
    speed = fan_file(fan, "input")
    if (read_number(speed) or 0) <= 0:
        raise RuntimeError("No se pudo comprobar la velocidad actual del ventilador HDD.")
    target = rpm_target(percent, read_number(fan_file(fan, "min")) or 0,
                        read_number(fan_file(fan, "max")) or 0)
    temperatures = temperature_limits(sysfs, fan.parent, disk)
    readings = check_temperatures(temperatures)
    labels = ", ".join(label for label, _, _ in temperatures)
    require_automatic(manual)
    notify("STATUS=Validación térmica completada. Aplicando el perfil HDD.")
    staged = state.with_suffix(".new")
    staged.write_text(str(fan) + "\n", encoding="ascii")
    staged.replace(state)
    try:
        write_number(output, target)
        write_number(manual, 1)
        write_number(output, target)
        if read_number(manual) != 1 or read_number(output) != target:
            raise RuntimeError("El SMC no confirmó el objetivo de RPM.")
        snapshot = ", ".join(f"{label}: {value / 1000:g} °C" for label, value in readings.items())
        status = (f"Ventilador HDD: perfil aplicado al {percent} %, objetivo confirmado de {target} RPM. "
                  f"Temperaturas al aplicar: {snapshot}. Sensores supervisados: {labels}.")
        notify(f"READY=1\nSTATUS={status}")
        print(status, flush=True)
        started = time.monotonic()
        while True:
            check_temperatures(temperatures)
            if read_number(manual) != 1 or read_number(output) != target:
                raise RuntimeError("Cambió el estado del ventilador mientras el perfil estaba activo.")
            if time.monotonic() - started >= 5 and (read_number(speed) or 0) < target * 0.75:
                raise RuntimeError("El ventilador HDD no alcanzó la velocidad esperada.")
            notify("WATCHDOG=1")
            time.sleep(1)
    finally:
        restore(sysfs, state)


def main(args):
    import fcntl

    if os.geteuid() != 0:
        return 64
    try:
        with open("/run/integraops-hdd-fan.lock", "a", encoding="ascii") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if args == ["restore"]:
                restore()
            elif args == ["set-automatic"]:
                return_to_automatic()
            elif args == ["run"]:
                def stop_profile(_signum, _frame):
                    raise SystemExit(0)

                signal.signal(signal.SIGTERM, stop_profile)
                run_profile(saved_percent())
            else:
                return 64
    except (OSError, RuntimeError) as error:
        print(f"Control HDD: {error}", file=sys.stderr)
        if args == ["run"]:
            try:
                notify(f"STATUS={error}")
            except (OSError, RuntimeError):
                pass
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
