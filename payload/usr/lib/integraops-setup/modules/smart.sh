smart_disks() {
    local mode=${1:-} devices device kind rotation removable size rc status=0 found=0 data
    local -a args
    if ! devices=$(timeout 12s lsblk --nodeps --noheadings --paths --raw --bytes --output NAME,TYPE,ROTA,RM,SIZE); then
        printf '%s\n' 'SMART incompleto: no se pudo enumerar los discos.'
        return 11
    fi
    while read -r device kind rotation removable size; do
        [[ $kind == disk && $device =~ ^/dev/[a-zA-Z0-9/_-]+$ && -b $device ]] || continue
        if [[ $removable == 1 && $size == 0 ]]; then
            printf '%s\n' "$device: lector extraíble sin medio. Se omite SMART."
            continue
        fi
        found=1
        rc=0
        data=$(timeout --kill-after=3s 22s smartctl -j -H -A -n standby "$device" 2>/dev/null) || rc=$?
        if (( rc == 124 || rc == 137 )); then
            printf '%s\n' "$device: consulta SMART agotada o interrumpida."
            rc=11
        else
            rc=0
            args=("$device" --history)
            if [[ $rotation == 0 ]]; then
                args+=(--ssd)
                if [[ $mode == report ]]; then args+=(--ata-details); fi
            elif [[ $rotation == 1 ]]; then
                args+=(--hdd)
            fi
            /usr/bin/python3 -I "$BASE/smart-result.py" "${args[@]}" <<< "$data" || rc=$?
        fi
        case $rc in
            0) ;;
            10) status=10 ;;
            *) if (( status == 0 )); then status=11; fi ;;
        esac
    done <<< "$devices"
    if (( found == 0 )); then
        printf '%s\n' 'SMART incompleto: no se identificaron discos consultables.'
        return 11
    fi
    return "$status"
}
