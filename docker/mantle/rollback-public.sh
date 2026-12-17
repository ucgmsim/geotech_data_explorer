#!/usr/bin/env bash
# Go back to the release that ran before this one. Run it with sudo on Mantle,
# from the folder of the release that runs now:
#
#   sudo bash /mnt/new_data/web_apps/nzgd_map/releases/RELEASE_ID/rollback-public.sh
#
# It stops the service, puts back the unit that was installed before this
# release (the installer kept it here as previous-nzgd_map.service), and
# starts the previous release. Before it touches anything, it checks with the
# previous release's image the data that release would serve.
#
# --with-data also swaps data/current and data/previous: the way back from a
# release that was installed together with data of another shape, where the
# previous release cannot read the new data, nor this release the old.
#
# Its last line says what happened: "done:", "refused:" (the site was not
# touched) or "failed:". docker/mantle/README.md says what to do about each.
set -euo pipefail
export LC_ALL=C  # so that [A-Za-z] means plain letters, in every locale
umask 022

rollback_release=$(dirname -- "$(readlink -f -- "${BASH_SOURCE[0]}")")
rollback_unit=/etc/systemd/system/nzgd_map.service
rollback_last=""  # the line the script ends with
data_docker=(sudo -u nzgd_map /usr/bin/docker --host unix:///run/user/1010/docker.sock)
data_incoming=""
data_made=""

# End the script with LINE.
end_with() {
    rollback_last=$1
    exit 1
}

# End the script because of REASON, which is printed above the last line.
fail_because() {
    echo "$1" >&2
    exit 1
}

# The previous release did not come up: say so, with the journal that says why.
rollback_failed() {
    echo "The last lines of the journal of nzgd_map.service:" >&2
    journalctl -u nzgd_map.service -n 40 --no-pager >&2
    end_with "failed: release $NZGD_MAP_PREVIOUS_RELEASE_ID did not come up: look at nzgd_map.service"
}

# Runs whenever the script ends, however it ends.
rollback_end() {
    local status=$?
    trap '' INT TERM HUP PIPE
    set +e
    if (( status != 0 )) && [[ -z $rollback_last ]]; then
        rollback_last="refused: a step failed (see the lines above); the site was not touched"
    fi
    if [[ $rollback_last == done:* ]]; then
        printf '%s\n' "$rollback_last"
    else
        printf '%s\n' "$rollback_last" >&2
    fi
    exit "$status"
}

# Ctrl-C, a kill, or a lost ssh connection while the rollback checks.
rollback_interrupted() {  # STATUS
    trap '' INT TERM HUP PIPE
    rollback_last="refused: interrupted; the site was not touched"
    exit "$1"
}

trap rollback_end EXIT
trap 'rollback_interrupted 130' INT
trap 'rollback_interrupted 143' TERM
trap 'rollback_interrupted 129' HUP
trap 'rollback_interrupted 141' PIPE

[[ $(id -u) == 0 && $(hostname -s) == mantle ]] || end_with "refused: run this with sudo on Mantle"
case "$#:${1:-}" in
    0:) rollback_with_data=0 ;;
    1:--with-data) rollback_with_data=1 ;;
    *) end_with "refused: give no option, or --with-data" ;;
esac

source "$rollback_release/deployment.env"
data_base=$NZGD_MAP_BASE
data_image=$NZGD_MAP_PREVIOUS_IMAGE_ID  # every check here is of the previous release
source "$rollback_release/data-lib.sh"
rollback_saved=$rollback_release/previous-nzgd_map.service
rollback_same_base=0
[[ $NZGD_MAP_PREVIOUS_BASE != "$NZGD_MAP_BASE" ]] || rollback_same_base=1

# The unit that is installed is this release's, or the previous release's,
# put back by an earlier rollback; never another's.
[[ -f $rollback_saved ]] \
    || fail_because "No unit was kept when release $NZGD_MAP_RELEASE_ID was installed: there is no release to go back to."
cmp -s -- "$rollback_unit" "$rollback_release/nzgd_map.service" \
    || cmp -s -- "$rollback_unit" "$rollback_saved" \
    || end_with "refused: the release that runs is not $NZGD_MAP_RELEASE_ID"
[[ -z $(systemctl show nzgd_map.service -p DropInPaths --value) ]] \
    || fail_because "Drop-in files change nzgd_map.service: look at them first."
[[ $("${data_docker[@]}" image inspect --format '{{.Id}}' "$NZGD_MAP_PREVIOUS_IMAGE_ID") \
    == "$NZGD_MAP_PREVIOUS_IMAGE_ID" ]] \
    || fail_because "The image of release $NZGD_MAP_PREVIOUS_RELEASE_ID is not in the Docker of nzgd_map."
if (( rollback_with_data && ! rollback_same_base )); then
    end_with "refused: release $NZGD_MAP_PREVIOUS_RELEASE_ID does not read data/current; leave out --with-data"
fi

data_lock || end_with "refused: another update of the data is running"
if (( rollback_with_data )); then
    [[ -L $NZGD_MAP_BASE/data/previous && -d $NZGD_MAP_BASE/data/previous ]] \
        || end_with "refused: there is no earlier data to go back to"
fi
# The previous release on this base must read the data it would serve, as
# update-data --back checks: else the site would go down to find out. An
# older release on another base reads no data/current, and has no such check.
if (( rollback_same_base )); then
    [[ -L $NZGD_MAP_BASE/data/current && -d $NZGD_MAP_BASE/data/current ]] \
        || fail_because "data/current does not name a data folder."
    rollback_now=$(readlink -- "$NZGD_MAP_BASE/data/current")
    rollback_then=$(readlink -- "$NZGD_MAP_BASE/data/previous") || rollback_then=""
    rollback_serves=current
    (( ! rollback_with_data )) || rollback_serves=previous
    rollback_version=$(basename -- "$(realpath -e -- "$NZGD_MAP_BASE/data/$rollback_serves")")
    if ! data_check "$rollback_version"; then
        if (( ! rollback_with_data )) \
            && [[ $data_refusal != "refused: the app's check of $rollback_version could not be run" ]]; then
            echo "If release $NZGD_MAP_RELEASE_ID was installed together with its data, give --with-data." >&2
        fi
        end_with "$data_refusal"
    fi
fi

# From here on signals are ignored: the rest is short, and half a rollback is
# worse than none. Each step is checked by hand.
trap '' INT TERM HUP PIPE
set +e
echo "Stopping release $NZGD_MAP_RELEASE_ID; the site is down until release $NZGD_MAP_PREVIOUS_RELEASE_ID is up."
systemctl stop nzgd_map.service
if (( rollback_with_data )); then
    { data_set_link current "$rollback_then" && data_set_link previous "$rollback_now"; } \
        || rollback_failed
fi
{ install -o root -g root -m 644 -- "$rollback_saved" "$rollback_unit" \
    && systemctl daemon-reload; } || rollback_failed
systemctl reset-failed nzgd_map.service
echo "Starting release $NZGD_MAP_PREVIOUS_RELEASE_ID; this can take some minutes."
systemctl start nzgd_map.service || rollback_failed
if (( rollback_same_base )); then
    data_serves "$NZGD_MAP_BASE/data/current" >/dev/null || rollback_failed
else
    # An older release on another base has no health address: its container,
    # healthy on its image, is all it shows.
    data_healthy || rollback_failed
fi

# The app's update-data command is the previous release's again, where that
# release is on this base and has one.
if (( rollback_same_base )) \
    && [[ -f $NZGD_MAP_BASE/releases/$NZGD_MAP_PREVIOUS_RELEASE_ID/update-data.sh ]]; then
    ln -sfn -- "releases/$NZGD_MAP_PREVIOUS_RELEASE_ID/update-data.sh" "$NZGD_MAP_BASE/.update-data.new" \
        && mv -T -- "$NZGD_MAP_BASE/.update-data.new" "$NZGD_MAP_BASE/update-data"
else
    rm -f -- "$NZGD_MAP_BASE/update-data"
fi || echo "$NZGD_MAP_BASE/update-data could not be changed." >&2
echo "Images, data folders, and the session key have been retained."
rollback_last="done: release $NZGD_MAP_PREVIOUS_RELEASE_ID serves again"
exit 0
