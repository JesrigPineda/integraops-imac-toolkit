probe() {
    local tool=$1
    shift
    if ! command -v "$tool" >/dev/null; then
        printf 'Utilidad no disponible: %s\n' "$tool"
        return 20
    fi
    if ! timeout --kill-after=3s 15s "$tool" "$@"; then
        printf 'Prueba incompleta: %s.\n' "$tool"
        return 20
    fi
}

hardware() {
    local key status=0
    if [[ -r /etc/os-release ]]; then
        awk -F= '$1 == "PRETTY_NAME" {print "Sistema: " substr($0, 13)}' /etc/os-release
    fi
    local desktop
    case ":${XDG_CURRENT_DESKTOP,,}:" in
        *:x-cinnamon:*|*:cinnamon:*) desktop=Cinnamon ;;
        *:xfce:*) desktop=XFCE ;;
        *:gnome:*|*:ubuntu:*) desktop=GNOME ;;
        *) desktop=otro ;;
    esac
    printf 'Escritorio: %s · %s.\n' "$desktop" "$(uname -m)"
    uname --kernel-release --machine
    for key in sys_vendor product_name bios_version; do
        if [[ -r /sys/class/dmi/id/$key ]]; then
            printf '%s: %s\n' "$key" "$(cat "/sys/class/dmi/id/$key")"
        fi
    done
    local cpu
    if cpu=$(LC_ALL=C timeout 8s lscpu); then
        awk '/^Model name:|^CPU\(s\):/ {print}' <<< "$cpu"
    else
        printf '%s\n' 'No se pudo leer el modelo de CPU.'
        status=20
    fi
    probe free -h || status=20
    probe lsblk -e 7 -o NAME,TYPE,SIZE,ROTA,TRAN,MODEL || status=20
    probe /usr/bin/python3 -I -u "$BASE/thermal_report.py" || status=20
    return "$status"
}

drivers() {
    local status=0
    probe lspci -nnk || status=20
    probe lsusb || status=20
    if command -v ubuntu-drivers >/dev/null; then
        probe ubuntu-drivers devices || status=20
    else
        printf '%s\n' 'Consulta Controladores adicionales o Administrador de controladores para ver candidatos.'
    fi
    if command -v journalctl >/dev/null; then
        printf '%s\n' 'Mensajes de firmware accesibles en el arranque actual:'
        timeout 8s journalctl -k -b --no-pager -q -g 'firmware.*(fail|error|missing)' -n 12 ||
            printf '%s\n' 'Sin coincidencias accesibles. Revisa el diario del kernel si falla un dispositivo.'
    fi
    return "$status"
}

optimize() {
    local status=0
    probe df -hP / /home /var/cache/apt || status=20
    probe free -h || status=20
    probe swapon --show=TYPE,SIZE,USED --noheadings || status=20
    printf '%s\n' 'Revisa espacio y RAM con las aplicaciones habituales abiertas.' \
        'Si falta memoria, reduce apps de inicio desde el escritorio.'
    return "$status"
}

pending_updates() {
    local output count
    if ! output=$(LC_ALL=C timeout 30s apt-get -s upgrade 2>&1); then
        printf '%s\n' "$output"
        return 20
    fi
    count=$(awk '/^Inst / {n++} END {print n+0}' <<< "$output")
    printf 'La simulación de APT encontró %s actualizaciones aplicables.\n' "$count"
    awk '/^Inst / {print $2}' <<< "$output"
    printf '%s\n' 'Usa el gestor de actualizaciones de la distribución para revisar y aplicar cambios.'
}

validate() {
    local status=0 report count
    if ! report=$(LC_ALL=C timeout 12s dpkg --audit 2>&1) || [[ -n $report ]]; then
        printf 'Revisión de dpkg: %s\n' "$report"
        status=20
    else
        printf '%s\n' 'dpkg no informa configuraciones pendientes.'
    fi
    probe lsusb || status=20
    if command -v idevice_id >/dev/null; then
        if report=$(timeout 10s idevice_id -l 2>/dev/null); then
            count=$(awk 'NF {n++} END {print n+0}' <<< "$report")
            printf 'Dispositivos Apple visibles por USB: %s\n' "$count"
        else
            printf '%s\n' 'No se pudo confirmar la comunicación con iPhone o iPad.'
            status=20
        fi
    fi
    if command -v gio >/dev/null && report=$(timeout 10s gio mount -l 2>/dev/null); then
        count=$(awk '/^Mount .*mtp:\/\// {n++} END {print n+0}' <<< "$report")
        printf 'Montajes MTP visibles para esta sesión: %s\n' "$count"
    fi
    if command -v lpstat >/dev/null; then
        probe lpstat -r || status=20
    fi
    if command -v scanimage >/dev/null; then
        if report=$(timeout --kill-after=3s 15s scanimage -f x 2>/dev/null); then
            printf 'Escáneres detectados: %s\n' "${#report}"
        else
            printf '%s\n' 'No se pudo completar la detección de escáneres.'
            status=20
        fi
    fi
    printf '%s\n' 'Pruebas manuales: Wi-Fi, audio, vídeo, copia de fotos, impresión y escaneo.'
    return "$status"
}
