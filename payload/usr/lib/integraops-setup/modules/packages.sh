module_packages() {
    case $1 in
        system) ;;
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
    local device vendor class
    for device in /sys/bus/pci/devices/*; do
        [[ -r $device/vendor && -r $device/class ]] || continue
        read -r vendor < "$device/vendor" || continue
        read -r class < "$device/class" || continue
        if [[ $vendor == 0x14e4 && $class == 0x0280* ]]; then return 0; fi
    done
    return 1
}

apply_system_updates() {
    local driver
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
    if [[ -e /run/reboot-required ]]; then
        printf '%s\n' 'Reinicio pendiente: el sistema solicita reiniciar para completar las actualizaciones.'
    fi

    if ! has_broadcom_wifi; then return 0; fi
    local link
    for link in /sys/class/net/*; do
        if [[ -d $link/wireless || -e $link/phy80211 ]]; then
            printf '%s\n' 'Wi-Fi ya dispone de una interfaz; se conserva su controlador actual.'
            return 0
        fi
    done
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
        printf 'Controlador de red ya instalado: %s\n' "$driver"
        return 0
    fi
    printf 'Controlador de red recomendado por la distribución: %s\n' "$driver"
    if ! apt-get -y "${apt_options[@]}" "${system_rules[@]}" --no-install-recommends install -- "$driver" ||
        ! is_installed "$driver"; then
        printf 'No se pudo instalar el controlador recomendado: %s.\n' "$driver"
        return 21
    fi
    printf 'Controlador de red instalado: %s. Es posible que necesite reiniciar para que Linux lo cargue.\n' "$driver"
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
    (( $# >= 1 && $# <= 7 )) || return 64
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
    local targets module package state snapshot heif_pending=0 blocked=0
    local -A states=()
    local -a requested=() installed=() unavailable=() pending=()
    targets=$(requested_packages "$@") || return "$?"

    if ! supported_os; then
        printf '%s\n' 'Esta versión de la distribución admite diagnóstico local, pero no cambios de paquetes.'
        return 20
    fi
    for module in "$@"; do
        if [[ $module == system ]]; then
            printf '%s\n' 'Sistema: al autorizar se aplicarán actualizaciones disponibles y el controlador de red recomendado si es compatible.'
            break
        fi
    done
    if [[ -z $targets ]]; then
        printf '%s\n' 'La selección solicita actualizar el sistema y buscar controladores compatibles.'
        return 0
    fi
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
    local refresh=0 missing=0 heif_pending=0 heif_result=0 system_result=0
    local -a targets=()
    [[ $approval == verified || $approval == allow-incomplete ]] || return 64
    shift
    requested=$(requested_packages "$@") || return "$?"
    if [[ -n $requested ]]; then mapfile -t targets <<< "$requested"; fi
    for module in "$@"; do
        if [[ $module == system ]]; then refresh=1; fi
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
            printf '%s\n' 'Falló la actualización de índices. Se detuvo esta operación.'
            return 21
        fi
        printf '%s\n' 'Índices de APT actualizados.'
        apply_system_updates || system_result=$?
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
