"""Interpret only the fields needed for the disk health report."""

import json
import subprocess
import sys

ATA_LIFE_LEFT = {"Percent_Lifetime_Remain", "Percent_Life_Remaining", "Remaining_Lifetime_Perc",
                 "SSD_Life_Left", "SSD_Life_Left_Perc"}


def classify(data):
    exit_status = data.get("smartctl", {}).get("exit_status")
    passed = data.get("smart_status", {}).get("passed")
    metrics = {}
    ata_metrics = {5: "reasignados", 197: "pendientes", 198: "no corregibles"}
    for attribute in data.get("ata_smart_attributes", {}).get("table", []):
        name = ata_metrics.get(attribute.get("id"))
        value = attribute.get("raw", {}).get("value")
        if name and isinstance(value, int):
            metrics[name] = value
    nvme = data.get("nvme_smart_health_information_log", {})
    for key, label in (("critical_warning", "aviso NVMe"), ("media_errors", "errores NVMe")):
        if isinstance(nvme.get(key), int):
            metrics[label] = nvme[key]
    if (passed is False or any(value > 0 for value in metrics.values())
            or (isinstance(exit_status, int) and exit_status & 0b00111000)):
        result = 10, "ALERTA SMART. Prioriza el respaldo y revisa el disco."
    elif passed is True and exit_status == 0:
        result = 0, "SMART sin alertas en los datos consultados."
    else:
        result = 11, "SMART incompleto (reposo, acceso o dispositivo no compatible)."
    details = ", ".join(f"{name}: {value}" for name, value in metrics.items())
    return result[0], result[1] + (f" {details}." if details else "")


def integer(*values, minimum=0):
    return next((value for value in values if type(value) is int and value >= minimum), None)


def classify_history(exit_status):
    if type(exit_status) is int and 0 <= exit_status <= 255:
        if exit_status & 128:
            return 10, "ALERTA SMART: el historial registra una autoprueba fallida."
        if exit_status & 64:
            return 11, "Historial SMART: el disco registra errores. Revisa el respaldo y el estado del disco."
        if exit_status == 0:
            return 0, "Historial SMART: los registros consultados no indican errores ni autopruebas fallidas."
    return 0, "Historial SMART: consulta no disponible o incompleta para este dispositivo."


def read_history(device):
    try:
        result = subprocess.run(
            ["/usr/sbin/smartctl", "-j", "-n", "standby", "-l", "error", "-l", "selftest", "--", device],
            capture_output=True, timeout=10,
        )
        data = json.loads(result.stdout)
        status = data.get("smartctl", {}).get("exit_status")
        if status == 0:
            has_error_log = any(key in data for key in (
                "ata_smart_error_log", "nvme_error_information_log", "scsi_error_counter_log"))
            has_self_test_log = any(key in data for key in (
                "ata_smart_self_test_log", "nvme_self_test_log", "scsi_self_test_log"))
            if not (has_error_log and has_self_test_log):
                status = None
    except (OSError, ValueError, AttributeError, subprocess.SubprocessError):
        status = None
    return classify_history(status)


def ata_endurance(data):
    for page in data.get("ata_device_statistics", {}).get("pages", []):
        if page.get("number") != 7:
            continue
        for entry in page.get("table", []):
            if entry.get("offset") == 8 and entry.get("flags", {}).get("valid") is True:
                return integer(entry.get("value"))
    return None


def read_ata_endurance(device):
    # Read the standardized SSD statistics page separately from the health check.
    try:
        result = subprocess.run(
            ["/usr/sbin/smartctl", "-j", "-n", "standby", "-l", "devstat,7", "--", device],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=8, check=True,
        )
        return ata_endurance(json.loads(result.stdout))
    except (OSError, subprocess.SubprocessError, ValueError, TypeError, AttributeError):
        return None


def ata_life_left(data):
    if data.get("in_smartctl_database") is not True:
        return None
    values = {attribute["value"] for attribute in data.get("ata_smart_attributes", {}).get("table", [])
              if attribute.get("name") in ATA_LIFE_LEFT
              and type(attribute.get("value")) is int and 0 <= attribute["value"] <= 100}
    return next(iter(values)) if len(values) == 1 else None


def endurance_indicator(data, device, read_ata_details):
    nvme = integer(data.get("nvme_smart_health_information_log", {}).get("percentage_used"))
    if nvme is not None:
        return nvme, "NVMe Percentage Used", None
    generic = integer(data.get("endurance_used", {}).get("current_percent"))
    if generic is not None:
        return generic, "porcentaje de resistencia utilizado que informa el dispositivo", None
    wear = ata_endurance(data)
    if wear is None and read_ata_details and data.get("device", {}).get("protocol") == "ATA":
        wear = read_ata_endurance(device)
    remaining = ata_life_left(data)
    if wear is not None:
        return wear, "estadística ATA de resistencia utilizada", remaining
    if remaining is not None:
        return 100 - remaining, "atributo ATA normalizado de vida restante", None
    return None, "", None


def remaining_time(hours, wear):
    if wear >= 100:
        return "Tiempo estimado del SSD: el indicador ya alcanzó el límite de desgaste."
    if not hours or not wear:
        return "Tiempo estimado del SSD: faltan horas de uso o un desgaste medible para calcularlo."
    estimate = hours * (100 - wear) // wear
    if estimate == 0:
        return "Tiempo estimado del SSD: los datos son demasiado bajos para una proyección útil."
    rounded = round(estimate, -max(0, len(str(estimate)) - 1))
    duration = f"{rounded:,}".replace(",", " ")
    return (f"Tiempo estimado del SSD: unas {duration} h más de uso al mismo ritmo de desgaste. "
            "Es una proyección hasta el límite de desgaste. El disco podría fallar antes.")


def describe_usage(data, device, read_ata_details=False, disk_kind=""):
    nvme = data.get("nvme_smart_health_information_log", {})
    hours = integer(data.get("power_on_time", {}).get("hours"), nvme.get("power_on_hours"))
    temperature = integer(data.get("temperature", {}).get("current"),
                          nvme.get("temperature"), minimum=-273)
    wear, source, alternate_remaining = endurance_indicator(data, device, read_ata_details)
    if not disk_kind and (wear is not None or data.get("rotation_rate") == 0 or nvme):
        disk_kind = "SSD"
    if not disk_kind and integer(data.get("rotation_rate"), minimum=1) is not None:
        disk_kind = "HDD"
    if disk_kind == "HDD":
        wear = None

    usage = f"{hours} h" if hours is not None else "no informado"
    degrees = f"{temperature} °C" if temperature is not None else "no informada"
    endurance = f"{wear} % consumido" if wear is not None else "no informado"
    line = f"Horas de uso: {usage} · Temperatura: {degrees}"
    if disk_kind != "HDD":
        line += f" · Desgaste estimado del SSD: {endurance}"
    lines = [line + "."]
    if disk_kind:
        lines.append(f"Tipo de disco: {disk_kind}.")
    model = data.get("model_name")
    if isinstance(model, str) and model.strip():
        lines.append(f"Modelo del disco: {' '.join(model.split())}.")
    if wear is not None:
        remaining = max(0, 100 - wear)
        if alternate_remaining is not None and abs(alternate_remaining - remaining) > 1:
            lines.append(
                f"Aviso de desgaste: la estadística ATA equivale a {remaining} % restante, "
                f"pero el atributo del fabricante indica {alternate_remaining} %. Las dos lecturas difieren."
            )
            lines.append("Tiempo estimado del SSD: no calculable porque los indicadores discrepan.")
        else:
            lines.append(f"Vida útil estimada restante: {remaining} % ({source}).")
            lines.append(remaining_time(hours, wear))
    elif disk_kind == "SSD":
        lines.append("Tiempo estimado del SSD: el disco no informó un indicador de desgaste utilizable.")
    elif disk_kind == "HDD":
        lines.append("Vida útil del HDD: SMART puede detectar fallos, pero las horas y los ciclos no indican cuánto durará.")
    cycles = integer(data.get("power_cycle_count"), nvme.get("power_cycles"))
    if cycles is not None:
        lines.append(f"Ciclos de encendido: {cycles}.")
    spare = integer(nvme.get("available_spare"))
    threshold = integer(nvme.get("available_spare_threshold"))
    if spare is not None and spare <= 100:
        reserve = f"Reserva NVMe: {spare} %"
        if threshold is not None and threshold <= 100:
            reserve += f" · umbral del dispositivo {threshold} %"
            if spare < threshold:
                lines.append("Aviso de reserva: la capacidad de reserva NVMe está por debajo de su umbral.")
        lines.append(reserve + ".")
    if wear is not None and wear >= 100:
        lines.append("Aviso de desgaste: el SSD alcanzó o superó su resistencia estimada. Revisa el respaldo.")
    return "\n  ".join(lines)


if __name__ == "__main__":
    device = sys.argv[1]
    try:
        data = json.load(sys.stdin)
        status, message = classify(data)
    except (ValueError, TypeError, AttributeError):
        print(f"{device}: SMART incompleto (sin respuesta interpretable).")
        sys.exit(11)
    print(f"{device}: {message}")
    read_ata_details = status == 0 and "--ata-details" in sys.argv[2:]
    try:
        disk_kind = "SSD" if "--ssd" in sys.argv[2:] else "HDD" if "--hdd" in sys.argv[2:] else ""
        print("  " + describe_usage(data, device, read_ata_details, disk_kind))
    except (TypeError, AttributeError):
        print("  Datos de uso no interpretables.")
    if status == 0 and "--history" in sys.argv[2:]:
        status, history = read_history(device)
        print(f"  {history}")
    sys.exit(status)
