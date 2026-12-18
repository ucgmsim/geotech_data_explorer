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
# --with-data also points data/current back at the data that the site served
# when this release was installed (the installer named it in previous-data
# here), and data/previous at what data/current names now: the way back from
# a release that was installed together with data of another shape, where the
# previous release cannot read the new data, nor this release the old.
#
# Once the previous release serves, automatic updates go with it: where it
# has an auto-update.sh on this base, the app's auto-update command is its
# own; where it has none, the timer is switched off, and its units and the
# command are removed (the state of automatic updates and the secret stay),
# and it says so in one line. No message goes to Slack: the rollback calls
# no auto-update, so that it never depends on it, nor on Slack.
#
# Given again, it does not touch the site where the previous release serves
# already, on the data asked for. It only makes the app's commands those of
# that release again, and switches automatic updates off where that release
# has none and they are still there; its line says which of the two it did.
#
# Its last line says what happened: "done:", "refused:" (the site was not
# touched) or "failed:". docker/mantle/README.md says what to do about each.
set -euo pipefail
export LC_ALL=C  # so that [A-Za-z] means plain letters, in every locale
umask 022

rollback_release=$(dirname -- "$(readlink -f -- "${BASH_SOURCE[0]}")")
rollback_unit=/etc/systemd/system/nzgd_map.service
# The units of automatic updates, which the installer of a release puts there.
rollback_auto_service=/etc/systemd/system/nzgd_map-auto-update.service
rollback_auto_timer=/etc/systemd/system/nzgd_map-auto-update.timer
rollback_last=""  # the line the script ends with
rollback_auto_off=0  # 1 where automatic updates were switched off here
data_docker=(sudo -u nzgd_map /usr/bin/docker --host unix:///run/user/1010/docker.sock)
data_reader=()  # root reads the source: never a command named in the environment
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

# Once the previous release serves: its auto-update command, where it has
# one on this base (the units are the same in every release, and stay as they
# are, the timer on or off). Where it has none, nothing may run an
# auto-update that it does not know: the timer is switched off first, then
# its units are removed and systemd reloads them, and the command goes last.
# Each step that fails says so in one line; the rollback is done all the same.
# Where it switched the timer off, or removed a unit or the command, it sets
# rollback_auto_off; where every step of that worked, it says so in one line.
rollback_auto_update() {
    local unit removed=0 whole=1 command=$NZGD_MAP_BASE/auto-update
    if [[ -n $rollback_update_data \
        && -f $NZGD_MAP_BASE/releases/$rollback_update_data/auto-update.sh ]]; then
        data_link_command auto-update "$rollback_update_data" \
            || echo "$command could not be changed." >&2
        return 0
    fi
    if [[ -e $rollback_auto_timer ]]; then
        rollback_auto_off=1
        if ! systemctl disable --now nzgd_map-auto-update.timer; then
            echo "nzgd_map-auto-update.timer could not be switched off." >&2
            whole=0
        fi
    fi
    for unit in "$rollback_auto_timer" "$rollback_auto_service"; do
        [[ -e $unit || -L $unit ]] || continue
        rollback_auto_off=1
        if rm -f -- "$unit"; then
            removed=1
        else
            echo "$unit could not be removed." >&2
            whole=0
        fi
    done
    if (( removed )) && ! systemctl daemon-reload; then
        echo "systemctl daemon-reload failed after the units of automatic updates were removed." >&2
        whole=0
    fi
    if [[ -e $command || -L $command ]]; then
        rollback_auto_off=1
        if ! data_link_command auto-update ""; then
            echo "$command could not be changed." >&2
            whole=0
        fi
    fi
    if (( rollback_auto_off && whole )); then
        echo "Automatic updates are off now, and their units are removed: release $NZGD_MAP_PREVIOUS_RELEASE_ID has none."
    fi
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
rollback_update_data=""  # whose update-data the app's command is afterwards
if [[ $NZGD_MAP_PREVIOUS_BASE == "$NZGD_MAP_BASE" ]]; then
    rollback_same_base=1
    rollback_update_data=$NZGD_MAP_PREVIOUS_RELEASE_ID
fi
rollback_earlier=""      # with --with-data, the data to go back to
rollback_now=""          # what data/current names now (on this base)
rollback_now_version=""

# The unit that is installed is this release's, or the previous release's,
# put back by an earlier rollback; never another's.
[[ -f $rollback_saved ]] \
    || fail_because "No unit was kept when release $NZGD_MAP_RELEASE_ID was installed: there is no release to go back to."
if cmp -s -- "$rollback_unit" "$rollback_release/nzgd_map.service"; then
    rollback_runs=this
elif cmp -s -- "$rollback_unit" "$rollback_saved"; then
    rollback_runs=previous
else
    end_with "refused: the release that runs is not $NZGD_MAP_RELEASE_ID"
fi
[[ -z $(systemctl show nzgd_map.service -p DropInPaths --value) ]] \
    || fail_because "Drop-in files change nzgd_map.service: look at them first."
[[ $("${data_docker[@]}" image inspect --format '{{.Id}}' "$NZGD_MAP_PREVIOUS_IMAGE_ID" 2>/dev/null) \
    == "$NZGD_MAP_PREVIOUS_IMAGE_ID" ]] \
    || fail_because "The image of release $NZGD_MAP_PREVIOUS_RELEASE_ID, $NZGD_MAP_PREVIOUS_IMAGE_ID, is not in the Docker of nzgd_map."
# curl asks the site for its build once the previous release has started.
command -v curl >/dev/null || fail_because "curl is not on this machine."
if (( rollback_with_data && ! rollback_same_base )); then
    end_with "refused: release $NZGD_MAP_PREVIOUS_RELEASE_ID does not read data/current; leave out --with-data"
fi

data_lock || end_with "refused: another update of the data is running"
# With --with-data: the data that served before this release was installed.
if (( rollback_with_data )); then
    rollback_earlier=$(data_previous_data "$rollback_release") \
        || end_with "refused: there is no earlier data to go back to"
    if [[ ! -d $NZGD_MAP_BASE/data/$rollback_earlier || -L $NZGD_MAP_BASE/data/$rollback_earlier ]]; then
        echo "data/$rollback_earlier, the data that release $NZGD_MAP_PREVIOUS_RELEASE_ID served, is not here any more." >&2
        end_with "refused: there is no earlier data to go back to"
    fi
fi
# The version that the previous release is to serve, on this base: what
# data/current names, or with --with-data the earlier data.
rollback_version=""
if (( rollback_same_base )); then
    [[ -L $NZGD_MAP_BASE/data/current && -d $NZGD_MAP_BASE/data/current ]] \
        || fail_because "data/current does not name a data folder."
    rollback_now=$(readlink -- "$NZGD_MAP_BASE/data/current")
    rollback_now_version=$(basename -- "$(realpath -e -- "$NZGD_MAP_BASE/data/current")")
    rollback_version=$rollback_now_version
    (( ! rollback_with_data )) || rollback_version=$rollback_earlier
fi

# Given again: where the previous release's unit is installed, and it serves
# what is asked already, nothing is touched.
if [[ $rollback_runs == previous && ( $rollback_with_data == 0 || $rollback_version == "$rollback_now_version" ) ]] \
    && data_previous_up "$NZGD_MAP_PREVIOUS_BASE" 0 2>/dev/null; then
    data_link_update "$rollback_update_data" \
        || echo "$NZGD_MAP_BASE/update-data could not be changed." >&2
    rollback_auto_update
    if (( rollback_auto_off )); then
        echo "Release $NZGD_MAP_PREVIOUS_RELEASE_ID serves already; only automatic updates were switched off."
    else
        echo "Release $NZGD_MAP_PREVIOUS_RELEASE_ID serves already; nothing was changed."
    fi
    rollback_last="done: release $NZGD_MAP_PREVIOUS_RELEASE_ID serves again"
    exit 0
fi

# The previous release on this base must read the data it would serve, as
# update-data --back checks: else the site would go down to find out. An
# older release on another base reads no data/current, and has no such check.
if (( rollback_same_base )); then
    if ! data_check "$rollback_version"; then
        if (( ! rollback_with_data )) \
            && [[ $data_refusal != "refused: the app's check of $rollback_version could not be run" ]]; then
            echo "If release $NZGD_MAP_RELEASE_ID was installed together with its data, give --with-data." >&2
        fi
        end_with "$data_refusal"
    fi
fi

# What is said before the stop. The previous release may serve already, but
# other data than --with-data asks for: then the stop takes the site down too.
if [[ $rollback_runs == this ]]; then
    rollback_stopping="Stopping release $NZGD_MAP_RELEASE_ID; the site is down until release $NZGD_MAP_PREVIOUS_RELEASE_ID is up."
elif (( rollback_with_data )) && [[ $rollback_version != "$rollback_now_version" ]] \
    && data_previous_up "$NZGD_MAP_PREVIOUS_BASE" 0 2>/dev/null; then
    rollback_stopping="Stopping release $NZGD_MAP_PREVIOUS_RELEASE_ID, which serves $rollback_now_version; the site is down until it is up on $rollback_version."
else
    rollback_stopping="The unit of release $NZGD_MAP_PREVIOUS_RELEASE_ID is installed, but it does not serve: it is started again."
fi

# From here on signals are ignored: the rest is short, and half a rollback is
# worse than none. Each step is checked by hand.
trap '' INT TERM HUP PIPE
set +e
echo "$rollback_stopping"
systemctl stop nzgd_map.service
if (( rollback_with_data )) && [[ $rollback_earlier != "$rollback_now_version" ]]; then
    { data_set_link previous "$rollback_now" && data_set_link current "$rollback_earlier"; } \
        || rollback_failed
fi
{ install -o root -g root -m 644 -- "$rollback_saved" "$rollback_unit" \
    && systemctl daemon-reload; } || rollback_failed
systemctl reset-failed nzgd_map.service
echo "Starting release $NZGD_MAP_PREVIOUS_RELEASE_ID; this can take some minutes."
systemctl start nzgd_map.service || rollback_failed
data_previous_up "$NZGD_MAP_PREVIOUS_BASE" || rollback_failed

# The app's update-data command is the previous release's again, where that
# release is on this base and has one; else there is none.
data_link_update "$rollback_update_data" \
    || echo "$NZGD_MAP_BASE/update-data could not be changed." >&2
rollback_auto_update
echo "Images, data folders, and the session key have been retained."
rollback_last="done: release $NZGD_MAP_PREVIOUS_RELEASE_ID serves again"
exit 0
