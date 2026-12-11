"""Report wireless device status without scanning, connecting or sharing identifiers."""

import os
from pathlib import Path
import re
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cinnamon_profile
from thermal_report import read_value


def command_output(arguments):
    try:
        result = subprocess.run(arguments, capture_output=True, encoding="utf-8",
                                errors="replace", env={**os.environ, "LC_ALL": "C"},
                                timeout=4, check=True)
        return result.stdout
    except (OSError, subprocess.SubprocessError):
        return None


def radio_states(sysfs, kind):
    states = []
    for radio in sorted((sysfs / "class/rfkill").glob("rfkill*")):
        if read_value(radio / "type") != kind:
            continue
        hard, soft = read_value(radio / "hard"), read_value(radio / "soft")
        if hard == "1":
            states.append("físico")
        elif soft == "1":
            states.append("software")
        elif hard == soft == "0":
            states.append("libre")
        else:
            states.append("desconocido")
    return states


def all_blocked(states):
    return bool(states) and all(state in {"físico", "software"} for state in states)


def report(sysfs, nmcli, bluetooth, *, cinnamon=False, applets=None):
    wifi_radios = radio_states(sysfs, "wlan")
    wifi_states = [line.partition(":")[2] for line in (nmcli or "").splitlines()
                   if line.startswith("wifi:")]
    wifi_present = wifi_states or wifi_radios or any(
        (device / "wireless").exists() or (device / "phy80211").exists()
        for device in (sysfs / "class/net").glob("*"))
    if "connected" in wifi_states or any(state.startswith("connected (") for state in wifi_states):
        yield "Wi-Fi: conectado a una red."
    elif all_blocked(wifi_radios):
        yield f"Wi-Fi: todos los adaptadores registrados están bloqueados ({', '.join(sorted(set(wifi_radios)))})."
    elif wifi_present and "disconnected" in wifi_states:
        yield "Wi-Fi: adaptador detectado, sin conexión."
    elif "unavailable" in wifi_states:
        yield "Wi-Fi: NetworkManager detecta el adaptador, pero todavía no está disponible."
    elif wifi_present:
        yield "Wi-Fi: adaptador detectado. No se pudo confirmar una conexión."
    elif nmcli is not None:
        yield "Wi-Fi: Linux no detectó un adaptador operativo. Revisa los controladores y el firmware."
    else:
        yield "Wi-Fi: no se pudo identificar una interfaz. Revisa el estado de NetworkManager."

    if cinnamon:
        if applets is None:
            yield "Panel de red: no se pudo consultar la configuración de Cinnamon."
        elif re.search(r"""(?:^|:)network@cinnamon[.]org(?=[:'"])""", applets):
            yield "Panel de red: el applet de Cinnamon está configurado. Su visibilidad se comprueba en el escritorio."
        else:
            yield "Panel de red: falta el applet de red de Cinnamon. Puedes agregarlo desde Applets."
    elif wifi_states:
        yield "Panel de red: NetworkManager reconoce la interfaz. Comprueba el icono en tu escritorio."

    bt_radios = radio_states(sysfs, "bluetooth")
    power = re.search(r"^\s*Powered: (yes|no)\s*$", bluetooth or "", re.MULTILINE)
    present = bool(bt_radios) or any((sysfs / "class/bluetooth").glob("hci[0-9]*")) or power is not None
    if all_blocked(bt_radios):
        yield f"Bluetooth: todos los adaptadores registrados están bloqueados ({', '.join(sorted(set(bt_radios)))})."
    elif power:
        word = "encendido" if power[1] == "yes" else "apagado"
        yield f"Bluetooth: adaptador predeterminado {word}."
    elif present:
        yield "Bluetooth: adaptador detectado. No se pudo confirmar el estado de encendido."
    else:
        yield "Bluetooth: Linux no detectó un adaptador."
    if nmcli is None:
        yield "Detalle de conectividad: NetworkManager no respondió o nmcli no está disponible."
    if bluetooth is None:
        yield "Detalle de conectividad: BlueZ no respondió o bluetoothctl no está disponible."


if __name__ == "__main__":
    nmcli = command_output(["/usr/bin/nmcli", "-t", "-f", "TYPE,STATE", "device", "status"])
    bluetooth = command_output(["/usr/bin/bluetoothctl", "show"])
    cinnamon = cinnamon_profile.active()
    applets = command_output(["/usr/bin/gsettings", "get", "org.cinnamon", "enabled-applets"]) if cinnamon else None
    for line in report(Path("/sys"), nmcli, bluetooth, cinnamon=cinnamon, applets=applets):
        print(line)
