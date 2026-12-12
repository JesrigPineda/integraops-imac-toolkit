module_packages() {
    case $1 in
        formats) printf '%s\n' ffmpeg libheif-examples p7zip-full unzip poppler-utils exfatprogs ;;
        celluloid|vlc|rhythmbox|audacious) printf '%s\n' "$1" ;;
        system|network) ;;
        phones) printf '%s\n' libimobiledevice-utils usbmuxd ifuse gvfs-backends gvfs-fuse rsync ;;
        printing) printf '%s\n' cups cups-client cups-ipp-utils simple-scan sane-utils sane-airscan ;;
        media) printf '%s\n' vlc ffmpeg libheif-examples p7zip-full unzip poppler-utils exfatprogs ;;
        office) printf '%s\n' libreoffice-writer libreoffice-calc libreoffice-impress libreoffice-l10n-es ;;
        games) printf '%s\n' aisleriot openttd ;;
        remote) printf '%s\n' x11vnc ;;
        *) return 64 ;;
    esac
}

readonly -a apt_install_rules=(--no-remove --no-install-recommends --no-upgrade)
readonly -a apt_options=(
    -o Dpkg::Use-Pty=0
    -o DPkg::Lock::Timeout=25
    -o Acquire::Retries=1
    -o Acquire::http::Timeout=25
    -o Acquire::https::Timeout=25
    -o APT::Get::AllowUnauthenticated=false
)
readonly heif_package=libheif-examples
readonly -a system_rules=(--no-remove -o Dpkg::Options::=--force-confdef -o Dpkg::Options::=--force-confold)

network_driver() {
    command -v ubuntu-drivers >/dev/null || return 1
    local candidates
    candidates=$(LC_ALL=C timeout --kill-after=3s 45s ubuntu-drivers devices) || return 1
    awk '$1 == "driver" && $2 == ":" &&
         ($3 == "bcmwl-kernel-source" || $3 == "broadcom-sta-dkms") && $NF == "recommended" {
             print $3; exit
         }' <<< "$candidates"
}

has_broadcom_wifi() {
    local device vendor class id
    local devices_dir=${2:-/sys/bus/pci/devices}
    for device in "$devices_dir"/*; do
        [[ -r $device/vendor && -r $device/class ]] || continue
        read -r vendor < "$device/vendor" || continue
        read -r class < "$device/class" || continue
        [[ $vendor == 0x14e4 && $class == 0x0280* ]] || continue
        if [[ ${1:-} != b43 ]]; then return 0; fi
        [[ -r $device/device ]] && read -r id < "$device/device" || continue
        if [[ $id == 0x4328 || $id == 0x432b ]]; then return 0; fi
    done
    return 1
}

readonly -a sta_packages=(bcmwl-kernel-source broadcom-sta-dkms broadcom-sta-common)

sta_conflicts() {
    local package status
    for package in "${sta_packages[@]}"; do
        status=$(dpkg-query -W -f='${db:Status-Status}' -- "$package" 2>/dev/null) || continue
        if [[ $status == installed || $status == config-files ]]; then
            printf '%s\n' "$package"
        fi
    done
}

wifi_interface_exists() {
    local link
    for link in /sys/class/net/*; do
        [[ -d $link/wireless || -e $link/phy80211 ]] && return 0
    done
    return 1
}

purge_sta_conflicts() {
    local simulation hook="$BASE/apt-guard"
    if ! simulation=$(LC_ALL=C timeout --kill-after=3s 60s apt-get -s purge -- "$@" 2>&1); then
        printf '%s\n' "$simulation" 'No se pudo simular la eliminación del controlador en conflicto.'
        return 20
    fi
    if ! awk -v approved="$*" '
        BEGIN { n=split(approved, packages, " "); for (i=1; i<=n; i++) allowed[packages[i]]=1 }
        /^(Inst|Conf) / { failed=1 }
        /^(Remv|Purg) / && !($2 in allowed) { failed=1 }
        END { exit failed }
    ' <<< "$simulation"; then
        printf '%s\n' 'No se pudo retirar STA: APT propuso otros cambios de paquetes.'
        return 20
    fi
    if ! apt-get -y "${apt_options[@]}" -o APT::Get::AutomaticRemove=false \
        -o "DPkg::Pre-Install-Pkgs::=$hook b43-repair $*" \
        -o "DPkg::Tools::options::$hook::Version=2" purge -- "$@"; then
        printf '%s\n' 'No se pudo retirar STA. Revisa el registro de APT.'
        return 20
    fi
    printf 'Controlador de red: se retiraron los paquetes STA autorizados (%s).\n' "$*"
}

apply_b43_firmware() {
    local approved=$1 conflicts config
    local -a packages=()
    printf '%s\n' 'Controlador de red: este chip Broadcom usa b43 y su firmware.'
    conflicts=$(sta_conflicts | paste -sd , -)
    if [[ -n $conflicts && $approved != "$conflicts" ]]; then
        printf 'No se pudo preparar b43: falta autorización para retirar los paquetes STA en conflicto (%s).\n' "$conflicts"
        return 20
    fi
    if ! modinfo -F filename b43 >/dev/null 2>&1; then
        printf '%s\n' 'No se pudo preparar b43: el kernel activo no ofrece el módulo.'
        return 20
    fi
    if ! apt-get -y "${apt_options[@]}" "${system_rules[@]}" --no-install-recommends install -- firmware-b43-installer ||
        ! is_installed firmware-b43-installer; then
        printf '%s\n' 'No se pudo instalar el firmware b43. Comprueba la conexión por cable y que el paquete esté disponible en los repositorios.'
        return 20
    fi
    if [[ ! -s /lib/firmware/b43/ucode5.fw ]]; then
        printf '%s\n' 'No se pudo confirmar la descarga de los archivos de firmware b43.'
        return 20
    fi
    if [[ -n $conflicts ]]; then
        if wifi_interface_exists; then
            printf '%s\n' 'No se pudo retirar STA: apareció una interfaz Wi-Fi durante la preparación.'
            return 20
        fi
        IFS=, read -r -a packages <<< "$conflicts"
        purge_sta_conflicts "${packages[@]}" || return 20
    fi
    if ! config=$(modprobe --showconfig) || awk '
        ($1 == "blacklist" || $1 == "install") && $2 ~ /^(b43|ssb)$/ { found=1 }
        END { exit !found }
    ' <<< "$config"; then
        printf '%s\n' 'No se pudo preparar b43: revisa las reglas que bloquean b43 o ssb en modprobe.d.'
        return 20
    fi
    if [[ -d /sys/module/wl ]]; then
        printf '%s\n' 'Reinicio pendiente: vuelve a abrir IntegraOps para retomar la preparación del Wi-Fi.'
        return 20
    fi
    if ! modprobe b43; then
        printf '%s\n' 'No se pudo cargar b43. Revisa el registro o reinicia para comprobar el Wi-Fi.'
        return 20
    fi
    timeout 6s udevadm settle --timeout=5 || true
    if ! wifi_interface_exists; then
        printf '%s\n' 'No se pudo detectar una interfaz Wi-Fi tras cargar b43. Revisa si el kernel informa un error de firmware.'
        return 20
    fi
    printf '%s\n' 'Controlador de red: firmware b43 instalado e interfaz Wi-Fi detectada.'
}

reboot_required() { [[ -e /run/reboot-required ]]; }

apply_system_updates() {
    printf '%s\n' 'Comprobando las actualizaciones disponibles antes de aplicarlas.'
    if ! LC_ALL=C timeout --kill-after=3s 90s apt-get -s "${system_rules[@]}" upgrade --with-new-pkgs; then
        printf '%s\n' 'La revisión previa de actualizaciones falló.'
        return 21
    fi
    if ! apt-get -y "${apt_options[@]}" "${system_rules[@]}" upgrade --with-new-pkgs; then
        printf '%s\n' 'APT se detuvo al aplicar las actualizaciones.'
        return 21
    fi
    printf '%s\n' 'APT completó las actualizaciones compatibles.'
    if reboot_required; then
        printf '%s\n' 'Reinicio pendiente: el sistema solicita reiniciar para completar las actualizaciones.'
    fi

}

apply_network_driver() {
    local driver approved=$1
    if ! has_broadcom_wifi; then return 0; fi
    if reboot_required; then
        printf '%s\n' 'Reinicio pendiente: vuelve a abrir IntegraOps para retomar la preparación del Wi-Fi.'
        return 20
    fi
    if wifi_interface_exists; then
        printf '%s\n' 'Wi-Fi ya dispone de una interfaz; se conserva su controlador actual.'
        return 0
    fi
    if has_broadcom_wifi b43; then
        apply_b43_firmware "$approved"
        return "$?"
    fi
    if ! command -v ubuntu-drivers >/dev/null; then
        install_new_packages ubuntu-drivers-common || return 20
    fi
    if ! driver=$(network_driver); then
        printf '%s\n' 'No se pudo consultar la recomendación automática de controladores de red.'
        return 20
    fi
    if [[ -z $driver ]]; then
        printf '%s\n' 'Sin recomendación automática para los controladores de red compatibles.'
        return 0
    fi
    if is_installed "$driver"; then
        printf 'No se pudo detectar una interfaz Wi-Fi con el controlador instalado (%s). Revisa el diagnóstico de conectividad.\n' "$driver"
        return 20
    fi
    printf 'Controlador de red recomendado por la distribución: %s\n' "$driver"
    if ! apt-get -y "${apt_options[@]}" "${system_rules[@]}" --no-install-recommends install -- "$driver" ||
        ! is_installed "$driver"; then
        printf 'No se pudo instalar el controlador recomendado: %s.\n' "$driver"
        return 21
    fi
    printf 'Controlador de red instalado: %s.\n' "$driver"
    printf '%s\n' 'Reinicio pendiente: vuelve a abrir IntegraOps para retomar la preparación del Wi-Fi.'
    return 20
}

safe_simulation() {
    local simulation
    if ! simulation=$(LC_ALL=C timeout --kill-after=2s 30s apt-get -s "${apt_install_rules[@]}" \
            install -- "$@" 2>&1); then
        printf '%s\n' "$simulation" 'La simulación falló. Revisa las dependencias y fuentes.'
        return 20
    fi
    printf '%s\n' "$simulation"
    if awk '
        $1 == "Remv" || $1 == "Purg" || ($1 == "Inst" && $3 ~ /^\[/) { blocked=1 }
        $1 == "Inst" { installing[$2]=1 }
        $1 == "Conf" && !installing[$2] { blocked=1 }
        END { exit !blocked }
    ' <<< "$simulation"; then
        printf '%s\n' 'La simulación requiere cambios en paquetes existentes. La protección de IntegraOps los bloqueará.'
        return 20
    fi
}

preview_install() {
    local simulation new_packages
    if ! simulation=$(safe_simulation "$@"); then
        printf '%s\n' "$simulation"
        return 20
    fi
    printf '%s\n' "$simulation"
    new_packages=$(awk '/^Inst / {print $2}' <<< "$simulation" | paste -sd ' ' -)
    if [[ -n $new_packages ]]; then
        printf 'Instalación prevista con dependencias: %s\n' "$new_packages"
    fi
}

install_new_packages() {
    local hook="$BASE/apt-guard"
    printf '%s\n' 'Simulando la instalación con APT.'
    safe_simulation "$@" || return 20
    printf '%s\n' 'Descargando e instalando. La protección de APT revisará la transacción antes de dpkg.'
    if ! apt-get -y "${apt_options[@]}" "${apt_install_rules[@]}" \
        -o "DPkg::Pre-Install-Pkgs::=$hook" \
        -o "DPkg::Tools::options::$hook::Version=2" \
        -o Dpkg::Options::=--force-confdef -o Dpkg::Options::=--force-confold \
        install -- "$@"; then
        printf '%s\n' 'APT se detuvo. Consulta el registro y el estado de los paquetes.'
        return 21
    fi
    printf 'APT completó la instalación de los paquetes solicitados (%s).\n' "$#"
}

requested_packages() {
    local module packages package
    local -A seen=()
    (( $# >= 1 && $# <= 9 )) || return 64
    for module in "$@"; do
        packages=$(module_packages "$module") || return 64
        for package in $packages; do
            if [[ ! ${seen[$package]+x} ]]; then
                seen[$package]=1
                printf '%s\n' "$package"
            fi
        done
    done
}

preview_modules() {
    local targets module package state snapshot conflicts heif_pending=0 blocked=0
    local -A states=()
    local -a requested=() installed=() unavailable=() pending=()
    targets=$(requested_packages "$@") || return "$?"

    if ! supported_os; then
        printf '%s\n' 'Esta versión de la distribución admite diagnóstico local, pero no cambios de paquetes.'
        return 20
    fi
    for module in "$@"; do
        case $module in
            system) printf '%s\n' 'Sistema: al autorizar se aplicarán actualizaciones y se revisará el Wi-Fi Broadcom.' ;;
            network) printf '%s\n' 'Controlador de red: se retomará la preparación de Wi-Fi.' ;;
            *) continue ;;
        esac
        if has_broadcom_wifi b43 && ! wifi_interface_exists; then
            conflicts=$(sta_conflicts | paste -sd , -)
            if [[ -n $conflicts ]]; then printf 'Paquetes STA en conflicto: %s\n' "$conflicts"; fi
        fi
        break
    done
    if [[ -z $targets ]]; then return 0; fi
    mapfile -t requested <<< "$targets"
    if ! snapshot=$(LC_ALL=C timeout 15s apt-cache policy "${requested[@]}"); then
        printf '%s\n' 'No se pudo consultar la caché de APT para preparar el plan.'
        return 20
    fi
    while read -r package state; do
        [[ -n $package && -n $state ]] && states[$package]=$state
    done < <(awk '
        /^[^[:space:]]+:[[:space:]]*$/ { name=$1; sub(/:$/, "", name); installed="" }
        $1 == "Installed:" { installed=$2 }
        $1 == "Candidate:" && name != "" {
            if (installed != "" && installed != "(none)") print name, "installed"
            else if ($2 != "(none)") print name, "candidate"
        }
    ' <<< "$snapshot")

    for package in "${requested[@]}"; do
        case ${states[$package]:-} in
            installed) installed+=("$package") ;;
            candidate)
                if [[ $package == "$heif_package" ]]; then heif_pending=1; else pending+=("$package"); fi ;;
            *) unavailable+=("$package") ;;
        esac
    done
    if (( ${#installed[@]} > 0 )); then printf 'Ya instalados: %s\n' "${installed[*]}"; fi
    if (( ${#unavailable[@]} > 0 )); then printf 'Sin candidato en la caché actual: %s\n' "${unavailable[*]}"; fi
    if (( ${#pending[@]} > 0 )); then
        printf 'Paquetes solicitados pendientes: %s\n' "${pending[*]}"
        preview_install "${pending[@]}" || blocked=1
    elif (( ${#unavailable[@]} == 0 && heif_pending == 0 )); then
        printf '%s\n' 'La simulación no requiere instalar paquetes nuevos.'
    fi
    if (( heif_pending )); then
        printf 'Conversión HEIF (transacción independiente): %s\n' "$heif_package"
        if ! preview_install "$heif_package"; then
            printf '%s\n' 'HEIF omitido: la protección impide instalar la conversión con los índices actuales.'
            blocked=1
        fi
    fi
    if (( ${#unavailable[@]} > 0 || blocked )); then return 20; fi
    return 0
}

is_installed() {
    local status
    status=$(dpkg-query -W -f='${db:Status-Status}' "$1" 2>/dev/null) && [[ $status == installed ]]
}

package_status() {
    local packages package result=0
    packages=$(module_packages "$1") || return "$?"
    for package in $packages; do
        if is_installed "$package"; then
            printf 'Instalado: %s\n' "$package"
        else
            printf 'Falta: %s\n' "$package"
            result=20
        fi
    done
    return "$result"
}

supported_os() {
    local os version
    [[ -r /etc/os-release ]] || return 1
    os=$(awk -F= '$1 == "ID" {gsub(/"/,"",$2); print $2}' /etc/os-release)
    version=$(awk -F= '$1 == "VERSION_ID" {gsub(/"/,"",$2); print $2}' /etc/os-release)
    case "$os:$version" in
        ubuntu:22.04|ubuntu:24.04|ubuntu:26.04|linuxmint:21|linuxmint:21.*|linuxmint:22|linuxmint:22.*) return 0 ;;
        *) return 1 ;;
    esac
}

apply_modules() {
    local approval=${1:-} module requested package candidate audit smart=0
    local refresh=0 network=0 repair="" missing=0 heif_pending=0 heif_result=0 system_result=0
    local -a targets=()
    [[ $approval == verified || $approval == allow-incomplete ]] || return 64
    shift
    if [[ ${1:-} == repair-b43=* ]]; then
        repair=${1#repair-b43=}
        shift
    fi
    requested=$(requested_packages "$@") || return "$?"
    if [[ -n $requested ]]; then mapfile -t targets <<< "$requested"; fi
    for module in "$@"; do
        case $module in
            system) refresh=1; network=1 ;;
            network) network=1 ;;
        esac
    done

    if ! supported_os; then
        printf '%s\n' 'Esta versión de la distribución admite diagnóstico local, pero no cambios de paquetes.'
        return 21
    fi
    umask 022
    exec 9>/run/integraops-setup.lock
    if ! flock -n 9; then
        printf '%s\n' 'Hay otra operación de IntegraOps en curso.'
        return 21
    fi
    printf '%s\n' 'Verificando SMART antes de modificar el sistema.'
    smart_disks || smart=$?
    if (( smart != 0 )) && ! { (( smart == 11 )) && [[ $approval == allow-incomplete ]]; }; then
        printf '%s\n' 'Cambios bloqueados por el resultado SMART.'
        return 21
    fi
    if ! audit=$(timeout 15s dpkg --audit 2>&1) || [[ -n $audit ]]; then
        printf '%s\n' 'APT bloqueado por un estado pendiente de dpkg.' "$audit"
        return 21
    fi

    if (( refresh == 1 )); then
        printf '%s\n' 'Actualizando índices APT de las fuentes configuradas.'
        if ! apt-get "${apt_options[@]}" -o APT::Update::Error-Mode=any update; then
            printf '%s\n' 'Falló la actualización de índices. Comprueba el acceso a Internet y los repositorios. Si falta Wi-Fi, conecta Ethernet o comparte Internet por USB.'
            return 21
        fi
        printf '%s\n' 'Índices de APT actualizados.'
        apply_system_updates || system_result=$?
        if (( system_result == 21 )); then return 21; fi
    fi
    if (( network )); then
        apply_network_driver "$repair" || system_result=$?
        if (( system_result == 21 )); then return 21; fi
    fi
    local -a pending=()
    for package in "${targets[@]}"; do
        if is_installed "$package"; then
            printf 'Ya instalado: %s\n' "$package"
            continue
        fi
        candidate=$(LC_ALL=C apt-cache policy "$package" | awk '$1 == "Candidate:" {print $2; exit}')
        if [[ -z $candidate || $candidate == '(none)' ]]; then
            printf 'Sin candidato en las fuentes configuradas: %s\n' "$package"
            missing=1
        elif [[ $package == "$heif_package" ]]; then
            heif_pending=1
        else
            pending+=("$package")
        fi
    done
    if (( ${#pending[@]} > 0 )); then
        install_new_packages "${pending[@]}" || return 21
    elif (( ${#targets[@]} > 0 && missing == 0 && heif_pending == 0 )); then
        printf '%s\n' 'Los paquetes seleccionados ya estaban instalados.'
    fi
    if (( heif_pending )); then
        install_new_packages "$heif_package" || heif_result=$?
        if (( heif_result != 0 )); then
            printf '%s\n' 'HEIF omitido: no se pudo completar la conversión de imágenes. Los demás paquetes se procesaron por separado.'
            return "$heif_result"
        fi
    fi
    if (( missing == 1 )); then return 20; fi
    return "$system_result"
}
