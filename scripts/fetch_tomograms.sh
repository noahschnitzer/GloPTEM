#!/usr/bin/env bash
# Download the two priority IsoNet archives, retaining partial transfers for resumption.
set -euo pipefail
out=${1:-sessions/challenge16/archives}
mkdir -p "$out"
cd "$out"
fetch_volume() {
    local record=$1 magnification=$2 checksum=$3
    local name="20261103_VC001_TS_IsonetProcessed_NJ_G04_L15_${magnification}Mag.tar.zst"
    if [[ ! -f "$name" ]]; then
        curl --fail --location --continue-at - --retry 2 --output "$name.part" \
            "https://zenodo.org/records/$record/files/$name?download=1"
        echo "$checksum  $name.part" | md5sum --check -
        mv "$name.part" "$name"
    else
        echo "$checksum  $name" | md5sum --check -
    fi
}
fetch_volume 24981332 Medium b696e782e13c70820e9f3034c06b05a4
fetch_volume 24986409 High c5fc1b8aa7080fda7d91aebbb039de7a
