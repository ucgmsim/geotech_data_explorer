#!/usr/bin/env bash
# Write the two files of a new release (deployment.env and nzgd_map.service)
# from the template, so that nobody has to edit a path by hand.
#
# Usage: bash docker/mantle/make-release-files.sh RELEASE_ID IMAGE_ID \
#            PREVIOUS_RELEASE_ID PREVIOUS_IMAGE_ID [PREVIOUS_BASE]
#
# It runs on a workstation, from any folder, and needs no sudo. If it refuses,
# it writes nothing.
set -euo pipefail
export LC_ALL=C  # so that [A-Za-z] below means plain letters, in every locale

mantle=$(dirname -- "$(readlink -f -- "${BASH_SOURCE[0]}")")
default_base=/mnt/new_data/web_apps/nzgd_map

refuse() {
    echo "refused: $*" >&2
    exit 1
}

(( $# == 4 || $# == 5 )) || refuse "give RELEASE_ID IMAGE_ID PREVIOUS_RELEASE_ID PREVIOUS_IMAGE_ID and, if the previous release is not under the same base, PREVIOUS_BASE."
release_id=$1
image_id=$2
previous_release_id=$3
previous_image_id=$4
previous_base=${5:-$default_base}

for id in "$release_id" "$previous_release_id"; do
    [[ "$id" =~ ^[0-9]{8}$ ]] || refuse "a release id is eight digits, and '$id' is not."
done
for id in "$image_id" "$previous_image_id"; do
    [[ "$id" =~ ^sha256:[0-9a-f]{64}$ ]] || refuse "an image id is sha256: and 64 hex digits, and '$id' is not."
done
[[ "$release_id" != "$previous_release_id" ]] || refuse "the release and the previous release have the same id."
[[ "$image_id" != "$previous_image_id" ]] || refuse "the release and the previous release have the same image."
[[ "$previous_base" =~ ^/[A-Za-z0-9._/+-]+$ ]] || refuse "the previous base must be an absolute path of letters, digits and . _ / + - only."

target=$mantle/releases/$release_id
[[ ! -e "$target" ]] || refuse "docker/mantle/releases/$release_id is already there."

mkdir -p -- "$mantle/releases"
work=$(mktemp -d -- "$mantle/releases/.make-$release_id.XXXXXX")
trap 'rm -rf -- "$work"' EXIT

fill() {
    local text
    text=$(< "$mantle/release-template/$1")
    text=${text//@RELEASE_ID@/"$release_id"}
    text=${text//@IMAGE_ID@/"$image_id"}
    text=${text//@PREVIOUS_RELEASE_ID@/"$previous_release_id"}
    text=${text//@PREVIOUS_IMAGE_ID@/"$previous_image_id"}
    text=${text//@PREVIOUS_BASE@/"$previous_base"}
    # An @ alone is fine (the unit names user@1010.service); a place to fill in
    # is capitals and underscores between two of them.
    ! [[ "$text" =~ @[A-Z_]+@ ]] || refuse "a place to fill in is left in $1."
    printf '%s\n' "$text" > "$work/$1"
}
fill deployment.env
fill nzgd_map.service

# mktemp makes the folder private (700); the files are to be copied to the
# server and read there by others.
chmod 755 -- "$work"
chmod 644 -- "$work/deployment.env" "$work/nzgd_map.service"
mv -- "$work" "$target"
trap - EXIT
echo "done: wrote docker/mantle/releases/$release_id; read both files, then commit them"
