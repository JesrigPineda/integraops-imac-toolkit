#!/bin/bash -p
set -eu
export PATH=/usr/sbin:/usr/bin:/sbin:/bin LC_ALL=C.UTF-8
readonly BASE=/usr/lib/integraops-setup
[[ $EUID == 0 && $# -gt 0 ]] || exit 64
cd /
source "$BASE/modules/smart.sh"
source "$BASE/modules/packages.sh"
case $1 in
    smart) [[ $# == 1 ]] || exit 64; smart_disks report ;;
    apply) shift; apply_modules "$@" ;;
    *) exit 64 ;;
esac
