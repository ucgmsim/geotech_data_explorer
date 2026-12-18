#!/usr/bin/env bash
# Replace the databases that the public site serves, or go back to the ones
# it served before. Run it with sudo on Mantle, through the app's link:
#
#   sudo /mnt/new_data/web_apps/nzgd_map/update-data [--read-group GROUP] [--rehearse-failure] FOLDER
#   sudo /mnt/new_data/web_apps/nzgd_map/update-data --back
#
# FOLDER holds curated.db, site_context.db and vs30_estimates.db. The script
# copies them to data/<version>/ (a version that is there already, with the
# same data, is used as it is), checks it with the app's own code, points
# data/current at it and restarts the site. If the site does not come up on
# the new data, it points data/current back and restarts again.
# --rehearse-failure does everything for real up to the check that the site
# serves the new version, and then acts as if that check had failed: it shows
# that the way back works.
# --read-group GROUP is for a FOLDER that another account owns, such as the
# bot's: every file of it is read with the rights of GROUP only (as the user
# nobody), never by root, so that a link put there cannot make root read
# another file. FOLDER must then be named as a version of the bot, and hold
# SHA256SUMS.txt.
#
# Its last line says what happened: "done:", "refused:" (nothing was
# changed) or "failed:" (something was changed, and was put back). Status 75
# means "not now": nothing was changed, and nothing is wrong with the version.
# docker/mantle/README.md says what to do about each.
set -euo pipefail
export LC_ALL=C  # so that [A-Za-z] means plain letters, in every locale
umask 022

update_release=$(dirname -- "$(readlink -f -- "${BASH_SOURCE[0]}")")
update_unit=/etc/systemd/system/nzgd_map.service
update_last=""         # the line the script ends with
update_phase=checking  # checking: nothing has changed; switched; done
update_interrupt=0     # 1 after Ctrl-C, a kill or a lost connection
update_rehearse=0      # 1 with --rehearse-failure
update_rehearsing=0    # 1 only from the point where the rehearsed failure begins
update_group=""        # the GROUP of --read-group
data_reader=()         # set below with --read-group; never from the environment
data_incoming=""
data_made=""

# End the script with LINE, and with STATUS (1 unless given).
end_with() {
    update_last=$1
    exit "${2:-1}"
}

update_journal() {
    echo "The last lines of the journal of nzgd_map.service:" >&2
    journalctl -u nzgd_map.service -n 40 --no-pager >&2
}

# Point the links back to what they were, restart, and check that the site
# serves the earlier data again. Only then remove the version's folder.
# The links go back first, before anything is printed: systemd may restart
# the service by itself at any moment, and it must find the earlier data.
update_put_back() {
    local links=0
    data_set_link current "$update_before_current" \
        && data_set_link previous "$update_before_previous" \
        && links=1
    # In a rehearsal the site came up: there is no journal to read.
    (( update_interrupt || update_rehearsing )) || update_journal
    echo "Putting the site back on $update_before; this can take some minutes." >&2
    if (( links )) \
        && { systemctl reset-failed nzgd_map.service; systemctl restart nzgd_map.service; } \
        && data_serves "$update_before_folder" >/dev/null; then
        data_discard
        if (( update_interrupt )); then
            update_last="failed: interrupted; the site serves $update_before again"
        elif (( update_rehearsing )); then
            update_last="failed: a rehearsal: the site was taken to $update_version and put back; it serves $update_before again"
        else
            update_last="failed: the site did not come up on $update_version; it serves $update_before again"
        fi
    else
        update_journal  # now of the return, which failed too
        if (( update_interrupt )); then
            update_last="failed: interrupted, and the site did not come up on $update_before: look at nzgd_map.service"
        else
            update_last="failed: the site did not come up on $update_version, and not on $update_before either: look at nzgd_map.service"
        fi
    fi
}

# Runs whenever the script ends, however it ends.
update_end() {
    local status=$?
    # Finish what is begun: a second Ctrl-C, a lost connection or a closed
    # terminal must not cut the putting back short.
    trap '' INT TERM HUP PIPE
    set +e
    if (( status != 0 )); then
        case $update_phase in
            checking)
                [[ -z $data_incoming$data_made ]] || data_discard
                [[ -n $update_last ]] \
                    || update_last="refused: a step failed (see the lines above); nothing was changed" ;;
            switched)
                update_put_back ;;
        esac
    fi
    if [[ $update_last == done:* ]]; then
        printf '%s\n' "$update_last"
    else
        printf '%s\n' "$update_last" >&2
    fi
    exit "$status"
}

# Ctrl-C, a kill, or a lost ssh connection: end as any failure does.
update_interrupted() {  # STATUS
    trap '' INT TERM HUP PIPE  # a second one must not stop update_end
    update_interrupt=1
    [[ $update_phase != checking ]] || update_last="refused: interrupted; nothing was changed"
    exit "$1"
}

trap update_end EXIT
trap 'update_interrupted 130' INT
trap 'update_interrupted 143' TERM
trap 'update_interrupted 129' HUP
trap 'update_interrupted 141' PIPE

[[ $(id -u) == 0 && $(hostname -s) == mantle ]] || end_with "refused: run this with sudo on Mantle"
update_back=0
update_usage="refused: give the folder that holds the three databases, or --back"
# Options come in any order, before the folder; each only once.
while [[ ${1:-} == --back || ${1:-} == --rehearse-failure || ${1:-} == --read-group ]]; do
    case $1 in
        --back) (( ! update_back )) || end_with "$update_usage"; update_back=1 ;;
        --read-group)
            # The form of a group's name on Linux: setpriv cannot take it for an option.
            [[ -z $update_group && ${2:-} =~ ^[a-z_][a-z0-9_-]{0,31}$ ]] \
                || end_with "$update_usage"
            update_group=$2
            shift ;;
        *) (( ! update_rehearse )) || end_with "$update_usage"; update_rehearse=1 ;;
    esac
    shift
done
if (( update_back )); then
    (( ! update_rehearse && $# == 0 )) && [[ -z $update_group ]] || end_with "$update_usage"
else
    [[ $# == 1 && -n $1 && $1 != -* ]] || end_with "$update_usage"
fi

source "$update_release/deployment.env"
data_base=$NZGD_MAP_BASE
data_image=$NZGD_MAP_IMAGE_ID
data_docker=(sudo -u nzgd_map /usr/bin/docker --host unix:///run/user/1010/docker.sock)
source "$update_release/data-lib.sh"
if [[ -n $update_group ]]; then
    data_reader=(setpriv --reuid nobody --regid "$update_group" --clear-groups --)
fi

# curl asks the site for its build once it has restarted.
command -v curl >/dev/null || { echo "curl is not on this machine." >&2; exit 1; }
# After a rollback an older release's shortcut would check the data with an
# image that no longer serves it.
cmp -s -- "$update_unit" "$update_release/nzgd_map.service" \
    || end_with "refused: release $NZGD_MAP_RELEASE_ID is not the one that runs; use the update-data of the release that does" 75
# What the site serves now, to go back to if the new data does not come up.
[[ -L $data_base/data/current && -d $data_base/data/current ]] \
    || end_with "refused: data/current does not name a data folder, so there would be nothing to go back to"
data_lock || end_with "refused: another update of the data is running" 75
update_before_folder=$(realpath -e -- "$data_base/data/current")
update_before=$(basename -- "$update_before_folder")

if (( update_back )); then
    [[ -L $data_base/data/previous && -d $data_base/data/previous ]] \
        || end_with "refused: there is no earlier data to go back to"
    update_version=$(basename -- "$(realpath -e -- "$data_base/data/previous")")
    [[ -d $data_base/data/$update_version ]] \
        || end_with "refused: there is no earlier data to go back to"
else
    # The folder may be given with a slash at its end, relative, or as a link.
    update_source=$(realpath -e -- "$1" 2>/dev/null) && [[ -d $update_source ]] \
        || end_with "refused: $1 does not hold curated.db, site_context.db and vs30_estimates.db"
    data_name "$update_source" || end_with "$data_refusal"
    update_version=$data_version
    [[ $update_version != "$update_before" ]] \
        || end_with "refused: the site serves $update_version already" 75
    # A version that is here already is used as it is, where it holds the same data.
    data_place "$update_source" "$update_version" || end_with "$data_refusal"
fi
# With --back too: this release may not read the earlier data.
data_check "$update_version" || end_with "$data_refusal"

# The switch. From here on, any failure puts both links back as they are now.
update_before_current=$(readlink -- "$data_base/data/current")
update_before_previous=$(readlink -- "$data_base/data/previous") || update_before_previous=""
update_phase=switched
data_switch "$update_version"
echo "Restarting the site on $update_version; this can take some minutes."
systemctl restart nzgd_map.service
update_build=$(data_serves "$data_base/data/$update_version")

if (( update_rehearse )); then
    echo "Rehearsal: the site came up on $update_version; now acting as if it had not."
    update_rehearsing=1
    exit 1  # update_put_back takes it from here
fi

# It serves the new data: from here on nothing is put back, or removed.
trap '' INT TERM HUP PIPE
update_phase=done
data_made=""
if (( update_back )); then
    update_last="done: the site serves $update_version again (build $update_build)"
else
    update_last="done: the site serves $update_version (build $update_build); before it served $update_before"
fi
data_list_unused "$update_release"
exit 0
