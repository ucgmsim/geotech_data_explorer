#!/usr/bin/env bash
# Install a release of the NZGD map on Mantle, with the data it is to serve
# where they are given. Run it with sudo, from the folder the release was
# staged in (docker/mantle/README.md says how to make that folder):
#
#   sudo bash STAGING/install-public.sh --update [--data FOLDER]
#
# --update replaces the release that runs, which deployment.env names as the
# previous release. Without --update the service must not be running (a new
# machine, or a service that was stopped by hand).
# --data FOLDER brings a version of the databases: FOLDER holds curated.db,
# site_context.db and vs30_estimates.db. They are copied to data/<version>/
# (a version that is there already, with the same data, is used as it is) and
# served from the first start of this release. Without --data the release
# serves what data/current names.
#
# Everything is checked while the release that runs keeps serving. Only then
# is the service stopped and the new release started. If the new release does
# not come up, the unit and the data's links are put back as they were, and
# the previous release is started again. Once the new release serves, the
# app's auto-update command is made its own, and the units of automatic
# updates are installed where they differ (not where that command could not
# be made); the timer is left on or off.
#
# Its last line says what happened: "done:", "refused:" (the site was not
# touched) or "failed:" (the site was touched, and put back where it could
# be). docker/mantle/README.md says what to do about each.
set -euo pipefail
export LC_ALL=C  # so that [A-Za-z] means plain letters, in every locale
umask 022

install_stage=$(dirname -- "$(readlink -f -- "${BASH_SOURCE[0]}")")
install_unit=/etc/systemd/system/nzgd_map.service
# The units of automatic updates, the same in every release.
install_auto_service=/etc/systemd/system/nzgd_map-auto-update.service
install_auto_timer=/etc/systemd/system/nzgd_map-auto-update.timer
install_executable=(auto-update.sh container-service.sh install-public.sh rollback-public.sh update-data.sh)
# The image's archive is kept too: the image store is on another disk, and the
# archive is the way to make the image again.
install_readable=(config.py data-lib.sh deployment.env image.tar.gz nzgd_map-auto-update.service nzgd_map-auto-update.timer nzgd_map.service slack_post.py SHA256SUMS)
install_last=""          # the line the script ends with
install_phase=checking   # checking: the service is not touched; touched; done
install_interrupt=0      # 1 after Ctrl-C, a kill or a lost connection
install_update=0         # 1 with --update
install_data=""          # the FOLDER of --data, as it was given
install_had_unit=0       # 1 where a unit was installed before this run
install_was_enabled=0    # 1 where it was enabled before this run
install_switch=0         # 1 where this run is to point data/current at new data
install_switched=0       # 1 once this run has begun to switch data/current
install_before_current=""   # what data/current and data/previous named before
install_before_previous=""
data_docker=(sudo -u nzgd_map /usr/bin/docker --host unix:///run/user/1010/docker.sock)
data_reader=()  # root reads the source: never a command named in the environment
data_incoming=""
data_made=""

# End the script with LINE.
end_with() {
    install_last=$1
    exit 1
}

# End the script because of REASON, which is printed above the last line.
fail_because() {
    echo "$1" >&2
    exit 1
}

install_journal() {  # TEXT
    echo "The last lines of the journal of nzgd_map.service:" >&2
    printf '%s\n' "$1" >&2
}

# Succeed where the release that runs is the previous one that deployment.env
# names, and is healthy on its image; else say what is not so.
install_previous_runs() {
    local unit=$NZGD_MAP_PREVIOUS_BASE/releases/$NZGD_MAP_PREVIOUS_RELEASE_ID/nzgd_map.service
    local state
    if ! cmp -s -- "$install_unit" "$unit"; then
        echo "The unit that is installed is not $unit." >&2
        return 1
    fi
    if [[ -n $(systemctl show nzgd_map.service -p DropInPaths --value) ]]; then
        echo "Drop-in files change nzgd_map.service." >&2
        return 1
    fi
    if ! systemctl is-active --quiet nzgd_map.service; then
        echo "nzgd_map.service is not running." >&2
        return 1
    fi
    state=$("${data_docker[@]}" container inspect --format \
        '{{index .Config.Labels "org.quakecore.nzgd-map.service"}} {{.Image}} {{.State.Status}} {{.State.Health.Status}}' \
        nzgd_map.service) || return 1
    if [[ $state != "nzgd_map.service $NZGD_MAP_PREVIOUS_IMAGE_ID running healthy" ]]; then
        echo "Its container is: $state." >&2
        return 1
    fi
    if [[ $("${data_docker[@]}" image inspect --format '{{.Id}}' "$NZGD_MAP_PREVIOUS_IMAGE_ID" 2>/dev/null) \
        != "$NZGD_MAP_PREVIOUS_IMAGE_ID" ]]; then
        echo "The image of release $NZGD_MAP_PREVIOUS_RELEASE_ID, $NZGD_MAP_PREVIOUS_IMAGE_ID, is not in the Docker of nzgd_map." >&2
        return 1
    fi
}

# Name the data folder that this run made, where a failure keeps it. The same
# command is refused until the previous release serves again (with --update),
# or until the unit and the links that could not be put back are (without).
install_kept() {
    [[ -n $data_made ]] || return 0
    if (( install_update )); then
        echo "$data_made is kept: once release $NZGD_MAP_PREVIOUS_RELEASE_ID serves again, the same command, given again, uses it." >&2
    else
        echo "$data_made is kept: once nzgd_map.service and the links in data/ are as they were, the same command, given again, uses it." >&2
    fi
}

# 7. Put back what step 6 changed: the unit, and the data's links where this
# run switched them. Only then start the previous release, check that it
# serves again, and remove the version's folder that this run made.
install_put_back() {
    local back=1 up=0 journal=""
    # Stop first: with Restart=always, systemd starts the service again by
    # itself every 15 seconds, on whatever it finds.
    systemctl stop nzgd_map.service
    if (( ! install_was_enabled )) && [[ -e $install_unit ]]; then
        systemctl disable --quiet nzgd_map.service  # as it was before this run
    fi
    if (( install_had_unit )); then
        install -o root -g root -m 644 -- "$install_release/previous-nzgd_map.service" \
            "$install_unit" || back=0
    elif [[ -e $install_unit ]]; then
        rm -f -- "$install_unit" || back=0
    fi
    if (( install_switched )); then
        { data_set_link current "$install_before_current" \
            && data_set_link previous "$install_before_previous"; } || back=0
    fi
    systemctl daemon-reload || back=0
    # The journal of the failed start, before the previous release adds to it.
    (( install_interrupt )) || journal=$(journalctl -u nzgd_map.service -n 40 --no-pager 2>&1)
    [[ -z $journal ]] || install_journal "$journal"

    if (( ! install_update )); then
        # Nothing ran before this run, and nothing runs now.
        (( ! back )) || data_discard
        install_kept
        if (( install_interrupt )); then
            install_last="failed: interrupted; the service is stopped, as it was"
        else
            install_last="failed: release $NZGD_MAP_RELEASE_ID did not come up; the service is stopped, as it was"
        fi
        return
    fi
    # Where a file could not be put back, the previous release is not started:
    # it would start on what this run left.
    if (( back )); then
        echo "Starting release $NZGD_MAP_PREVIOUS_RELEASE_ID again; this can take some minutes." >&2
        data_image=$NZGD_MAP_PREVIOUS_IMAGE_ID
        { systemctl reset-failed nzgd_map.service; systemctl start nzgd_map.service; } \
            && data_previous_up "$NZGD_MAP_PREVIOUS_BASE" && up=1
    fi
    if (( up )); then
        data_discard
        if (( install_interrupt )); then
            install_last="failed: interrupted; release $NZGD_MAP_PREVIOUS_RELEASE_ID serves again"
        else
            install_last="failed: release $NZGD_MAP_RELEASE_ID did not come up; release $NZGD_MAP_PREVIOUS_RELEASE_ID serves again"
        fi
    else
        # The journal of the return, which failed too; where nothing was
        # started, the one above is all there is to see. Nothing is removed.
        if (( back )) || [[ -z $journal ]]; then
            install_journal "$(journalctl -u nzgd_map.service -n 40 --no-pager 2>&1)"
        fi
        install_kept
        if (( install_interrupt )); then
            install_last="failed: interrupted, and release $NZGD_MAP_PREVIOUS_RELEASE_ID did not come up: look at nzgd_map.service"
        else
            install_last="failed: release $NZGD_MAP_RELEASE_ID did not come up, and not release $NZGD_MAP_PREVIOUS_RELEASE_ID either: look at nzgd_map.service"
        fi
    fi
}

# Step 8: the app's auto-update command, its state folder, and the units that
# run it each hour. The site serves already, and nothing is put back any more:
# a step that fails says so in one line, and the install is done all the same.
# The units are checked once the link that the service runs is there, and
# installed only where they differ from those installed. The timer is neither
# switched on nor off: that is a person's choice (auto-update on, or off).
install_auto_update() {
    local target installed=0 whole=1
    install -d -o root -g root -m 755 -- "$NZGD_MAP_BASE/auto-update-state" \
        || echo "$NZGD_MAP_BASE/auto-update-state could not be made." >&2
    # Where the link could not be made, it names the previous release's
    # command, or none: the check of the units would pass on that, and the
    # hint would name it. The units are not whole then: none is installed,
    # and this line stands in the place of the one that says on or off.
    if ! data_link_command auto-update "$NZGD_MAP_RELEASE_ID"; then
        echo "$NZGD_MAP_BASE/auto-update could not be made a link to this release's auto-update.sh." >&2
        return 0
    fi
    if ! systemd-analyze verify "$install_release/nzgd_map-auto-update.service" \
        "$install_release/nzgd_map-auto-update.timer"; then
        echo "systemd-analyze refused the units of automatic updates; they were not installed." >&2
        return 0
    fi
    for target in "$install_auto_service" "$install_auto_timer"; do
        if cmp -s -- "$install_release/${target##*/}" "$target"; then
            continue
        fi
        if install -o root -g root -m 644 -- "$install_release/${target##*/}" "$target"; then
            installed=1
        else
            echo "$target could not be installed." >&2
            whole=0
        fi
    done
    if (( installed )) && ! systemctl daemon-reload; then
        echo "systemctl daemon-reload failed after the units of automatic updates were installed." >&2
        whole=0
    fi
    # Where the units are not in place, the line above says so instead.
    (( whole )) || return 0
    if systemctl is-enabled --quiet nzgd_map-auto-update.timer 2>/dev/null; then
        echo "Automatic updates are on."
    else
        echo "Automatic updates are off; to switch them on: sudo $NZGD_MAP_BASE/auto-update on"
    fi
}

# Runs whenever the script ends, however it ends.
install_end() {
    local status=$?
    # Finish what is begun: a second Ctrl-C, a lost connection or a closed
    # terminal must not cut the putting back short.
    trap '' INT TERM HUP PIPE
    set +e
    if (( status != 0 )); then
        case $install_phase in
            checking)
                [[ -z $data_incoming$data_made ]] || data_discard
                [[ -n $install_last ]] \
                    || install_last="refused: a step failed (see the lines above); the site was not touched" ;;
            touched)
                install_put_back ;;
        esac
    fi
    if [[ $install_last == done:* ]]; then
        printf '%s\n' "$install_last"
    else
        printf '%s\n' "$install_last" >&2
    fi
    exit "$status"
}

# Ctrl-C, a kill, or a lost ssh connection: end as any failure does.
install_interrupted() {  # STATUS
    trap '' INT TERM HUP PIPE  # a second one must not stop install_end
    install_interrupt=1
    [[ $install_phase != checking ]] || install_last="refused: interrupted; the site was not touched"
    exit "$1"
}

trap install_end EXIT
trap 'install_interrupted 130' INT
trap 'install_interrupted 143' TERM
trap 'install_interrupted 129' HUP
trap 'install_interrupted 141' PIPE

# ------------------------------------------------------------------------
# 1. Who runs this, with what, and the release's own files.
[[ $(id -u) == 0 && $(hostname -s) == mantle ]] || end_with "refused: run this with sudo on Mantle"
install_usage="refused: give --update to replace the running release, and --data FOLDER to bring data with it"
while (( $# )); do
    case $1 in
        --update)
            (( ! install_update )) || end_with "$install_usage"
            install_update=1
            shift ;;
        --data)
            [[ -z $install_data && -n ${2:-} && ${2:-} != -* ]] || end_with "$install_usage"
            install_data=$2
            shift 2 ;;
        *)
            end_with "$install_usage" ;;
    esac
done

echo "Checking the staged files against SHA256SUMS."
(cd -- "$install_stage" && sha256sum --check --strict SHA256SUMS)
# Root runs these files: each must be one that SHA256SUMS vouches for.
declare -A install_listed=()
while IFS= read -r install_line || [[ -n $install_line ]]; do
    if [[ $install_line =~ ^[0-9a-f]{64}\ [\ *](\./)?([^/]+)$ ]]; then
        install_listed[${BASH_REMATCH[2]}]=1
    fi
done <"$install_stage/SHA256SUMS"
for install_name in "${install_executable[@]}" "${install_readable[@]}"; do
    [[ $install_name == SHA256SUMS || -n ${install_listed[$install_name]:-} ]] \
        || fail_because "SHA256SUMS has no line for $install_name."
done

source "$install_stage/deployment.env"
[[ ${NZGD_MAP_RELEASE_ID:-} =~ ^[0-9]{8}$ && ${NZGD_MAP_PREVIOUS_RELEASE_ID:-} =~ ^[0-9]{8}$ \
    && ${NZGD_MAP_IMAGE_ID:-} =~ ^sha256:[0-9a-f]{64}$ \
    && ${NZGD_MAP_PREVIOUS_IMAGE_ID:-} =~ ^sha256:[0-9a-f]{64}$ \
    && $NZGD_MAP_RELEASE_ID != "$NZGD_MAP_PREVIOUS_RELEASE_ID" \
    && $NZGD_MAP_IMAGE_ID != "$NZGD_MAP_PREVIOUS_IMAGE_ID" \
    && ${NZGD_MAP_BASE:-} =~ ^/[A-Za-z0-9._/+-]+$ \
    && ${NZGD_MAP_PREVIOUS_BASE:-} =~ ^/[A-Za-z0-9._/+-]+$ \
    && ${NZGD_MAP_STATIONS_NAME:-} =~ ^[A-Za-z0-9._+-]+$ \
    && ${NZGD_MAP_BOT_FOLDER:-} =~ ^/[A-Za-z0-9._/+-]+$ \
    && ${NZGD_MAP_BOT_GEX:-} =~ ^/[A-Za-z0-9._/+-]+$ \
    && ${NZGD_MAP_BOT_TOML:-} =~ ^/[A-Za-z0-9._/+-]+$ \
    && ${NZGD_MAP_BOT_GROUP:-} =~ ^[a-z_][a-z0-9_-]{0,31}$ ]] \
    || fail_because "deployment.env does not hold the settings of a release that make-release-files.sh writes."
# A wrong deployment.env must not write to the old drive, or anywhere else.
[[ $NZGD_MAP_BASE == /mnt/new_data/web_apps/nzgd_map ]] \
    || fail_because "deployment.env gives NZGD_MAP_BASE=$NZGD_MAP_BASE; this installer installs only in /mnt/new_data/web_apps/nzgd_map."
data_base=$NZGD_MAP_BASE
data_image=$NZGD_MAP_IMAGE_ID
source "$install_stage/data-lib.sh"
install_release=$NZGD_MAP_BASE/releases/$NZGD_MAP_RELEASE_ID
install_stations=$NZGD_MAP_BASE/data/$NZGD_MAP_STATIONS_NAME
install_secret=$NZGD_MAP_BASE/runtime/container.env
# What a file is written as until it is whole; then it is renamed.
install_secret_new=$NZGD_MAP_BASE/runtime/.container.env.new
install_stations_new=$NZGD_MAP_BASE/data/.$NZGD_MAP_STATIONS_NAME.new

# ------------------------------------------------------------------------
# 2. Every check that changes nothing.
# curl asks the site for its build once the new release has started.
command -v curl >/dev/null || fail_because "curl is not on this machine."
[[ $(id -u nzgd_map) == 1010 && $(id -g nzgd_map) == 1011 ]] \
    || fail_because "The account nzgd_map is not uid 1010 and gid 1011, as the unit expects."
mountpoint -q /mnt/new_data || fail_because "/mnt/new_data is not mounted."
"${data_docker[@]}" info --format 'Rootless Docker data: {{.DockerRootDir}}' \
    || fail_because "The Docker of the account nzgd_map does not answer."

# The release that runs.
if (( install_update )); then
    install_runs_not="refused: the release that runs is not $NZGD_MAP_PREVIOUS_RELEASE_ID, or it is not healthy; look at deployment.env and at nzgd_map.service"
    if cmp -s -- "$install_unit" "$install_stage/nzgd_map.service"; then
        echo "Release $NZGD_MAP_RELEASE_ID is installed already." >&2
        end_with "$install_runs_not"
    fi
    install_previous_runs || end_with "$install_runs_not"
    install_had_unit=1
else
    if systemctl is-active --quiet nzgd_map.service; then
        end_with "refused: the site is running; give --update"
    fi
    [[ -z $(ss -H -ltn 'sport = :7777') ]] \
        || fail_because "Port 7777 is in use, though nzgd_map.service is not running."
    if "${data_docker[@]}" container inspect nzgd_map.service >/dev/null 2>&1; then
        fail_because "A container named nzgd_map.service is there: look at it before installing."
    fi
    if [[ -e $install_unit || -L $install_unit ]]; then
        install_had_unit=1
    fi
fi
# Some versions of systemd print a line here where no unit is installed.
if systemctl is-enabled --quiet nzgd_map.service 2>/dev/null; then
    install_was_enabled=1
fi

# The data: the folder given (the folder of a version under data/ is used as
# it is), or what data/current names, which is read once the lock is held.
if [[ -n $install_data ]]; then
    install_source=$(realpath -e -- "$install_data" 2>/dev/null) && [[ -d $install_source ]] \
        || end_with "refused: $install_data does not hold curated.db, site_context.db and vs30_estimates.db"
    data_name "$install_source" || end_with "$data_refusal"
    install_version=$data_version
elif [[ ! -L $NZGD_MAP_BASE/data/current || ! -d $NZGD_MAP_BASE/data/current ]]; then
    end_with "refused: there is no data on this base yet: give --data FOLDER"
fi

# The station file, and the session key, where this base has none yet. The
# previous base has the station file in data/ if it is of this kind, at its
# top if it is the old drive's.
install_stations_from=""
if [[ ! -f $install_stations ]]; then
    for install_path in "$NZGD_MAP_PREVIOUS_BASE/data/$NZGD_MAP_STATIONS_NAME" \
        "$NZGD_MAP_PREVIOUS_BASE/$NZGD_MAP_STATIONS_NAME"; do
        if [[ -f $install_path ]]; then
            install_stations_from=$install_path
            break
        fi
    done
    [[ -n $install_stations_from ]] \
        || end_with "refused: the station file $NZGD_MAP_STATIONS_NAME is missing: put it in $NZGD_MAP_BASE/data/"
fi
install_secret_from=""
if [[ ! -e $install_secret && ! -L $install_secret \
    && -f $NZGD_MAP_PREVIOUS_BASE/runtime/container.env ]]; then
    # Copied, so that the sessions of the site's visitors go on.
    install_secret_from=$NZGD_MAP_PREVIOUS_BASE/runtime/container.env
fi

# The image, and room for it in the account's home, where Docker keeps it.
install_load=0
"${data_docker[@]}" image inspect "$NZGD_MAP_IMAGE_ID" >/dev/null 2>&1 || install_load=1
# -I: never import a module from the current folder; root runs this.
python3 -I - /home/nzgd_map "$install_load" <<'PY'
import shutil
import sys

free = shutil.disk_usage(sys.argv[1]).free
print(f"Free space under {sys.argv[1]}, where Docker keeps the images: {free:,} bytes")
if sys.argv[2] == "1" and free < 3 * 1024**3:
    sys.exit("That is less than 3 GiB: make room before the image is loaded.")
PY

# ------------------------------------------------------------------------
# 3. The folders of the base, then the lock that update-data takes too.
install -d -o root -g root -m 755 -- "$NZGD_MAP_BASE" "$NZGD_MAP_BASE/data" \
    "$NZGD_MAP_BASE/releases" "$install_release"
install -d -o root -g nzgd_map -m 750 -- "$NZGD_MAP_BASE/runtime"
data_lock || end_with "refused: another update of the data is running"
# What data/current names, read under the lock: update-data may have changed
# it while this script waited.
install_current=""
if [[ -L $NZGD_MAP_BASE/data/current && -d $NZGD_MAP_BASE/data/current ]]; then
    install_current=$(basename -- "$(realpath -e -- "$NZGD_MAP_BASE/data/current")")
fi
if [[ -z $install_data ]]; then
    [[ -n $install_current ]] || end_with "refused: there is no data on this base yet: give --data FOLDER"
    install_version=$install_current
elif [[ $install_version == "$install_current" ]]; then
    echo "data/current names $install_version already: it is used as it is, and no link is switched."
else
    install_switch=1
fi

# ------------------------------------------------------------------------
# 4. The release's files, the unit that runs now, the secret, the station file.
echo "Installing the files of release $NZGD_MAP_RELEASE_ID, the image's archive among them, in $install_release."
install -o root -g root -m 755 -t "$install_release" -- "${install_executable[@]/#/$install_stage/}"
install -o root -g root -m 644 -t "$install_release" -- "${install_readable[@]/#/$install_stage/}"
# The rollback puts this unit back. A second run of this release compares it
# with the unit that is installed, and does not write over it.
if (( install_had_unit )); then
    if [[ -e $install_release/previous-nzgd_map.service ]]; then
        cmp -s -- "$install_release/previous-nzgd_map.service" "$install_unit" \
            || fail_because "$install_release/previous-nzgd_map.service is not the unit that is installed now."
    else
        install -o root -g root -m 644 -- "$install_unit" "$install_release/.previous-nzgd_map.service.new"
        mv -T -- "$install_release/.previous-nzgd_map.service.new" "$install_release/previous-nzgd_map.service"
    fi
fi

# The secret is written under another name and renamed when whole. Its value
# is never printed, nor given to a command.
if [[ ! -e $install_secret && ! -L $install_secret ]]; then
    rm -f -- "$install_secret_new"
    if [[ -n $install_secret_from ]]; then
        echo "Copying the session key from $install_secret_from; its value is not printed."
        install -o root -g nzgd_map -m 640 -- "$install_secret_from" "$install_secret_new"
    else
        echo "Making a new session key; its value is not printed."
        python3 -I - "$install_secret_new" <<'PY'
import os
import secrets
import sys

descriptor = os.open(sys.argv[1], os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
with os.fdopen(descriptor, "w") as stream:
    stream.write("SECRET_KEY=" + secrets.token_hex(32) + "\n")
PY
        chown -- root:nzgd_map "$install_secret_new"
        chmod 640 -- "$install_secret_new"
    fi
    mv -T -- "$install_secret_new" "$install_secret"
fi
[[ $(stat -c '%u %g %a %F' -- "$install_secret") == "0 1011 640 regular file" ]] \
    || fail_because "$install_secret is not a file of root and the group nzgd_map, of mode 640."
python3 -I - "$install_secret" <<'PY'
import sys
from pathlib import Path

lines = Path(sys.argv[1]).read_text().splitlines()
values = dict(line.split("=", 1) for line in lines if "=" in line)
if len(values.get("SECRET_KEY", "")) < 32:
    sys.exit(f"{sys.argv[1]} holds no session key of 32 characters or more.")
print("The session key is in place; its value is not printed.")
PY

if [[ -n $install_stations_from ]]; then
    echo "Copying the station file from $install_stations_from."
    install -o root -g root -m 644 -- "$install_stations_from" "$install_stations_new"
    mv -T -- "$install_stations_new" "$install_stations"
fi

# ------------------------------------------------------------------------
# 5. The image; the data; their checks with the NEW image; the unit's check.
if (( install_load )); then
    echo "Loading the image of release $NZGD_MAP_RELEASE_ID into the Docker of the account nzgd_map; this can take some minutes."
    "${data_docker[@]}" image load <"$install_stage/image.tar.gz"
fi
[[ $("${data_docker[@]}" image inspect --format '{{.Id}}' "$NZGD_MAP_IMAGE_ID") == "$NZGD_MAP_IMAGE_ID" ]] \
    || fail_because "The image $NZGD_MAP_IMAGE_ID is not in the Docker of nzgd_map: image.tar.gz holds another."

if (( install_switch )); then
    # A version that is here already is used as it is, where it holds the same data.
    data_place "$install_source" "$install_version" || end_with "$data_refusal"
fi
if ! data_check "$install_version"; then
    if (( ! install_switch )) \
        && [[ $data_refusal != "refused: the app's check of $install_version could not be run" ]]; then
        echo "Release $NZGD_MAP_RELEASE_ID cannot read the data that data/current names: give it data that it reads with --data FOLDER." >&2
    fi
    end_with "$data_refusal"
fi

# A short process without network checks the settings as the app's user, on
# the mounts that the service will have: the secret, the data, the stations.
echo "Checking the settings of release $NZGD_MAP_RELEASE_ID with its image."
"${data_docker[@]}" run --rm --pull never --network none --user 65534:33 \
    --env-file "$install_secret" \
    --env GEOTECH_DATA_DIR=/data \
    --mount "type=bind,source=$NZGD_MAP_BASE/data/$install_version,target=/data,readonly" \
    --mount "type=bind,source=$install_stations,target=/stations/geonet.ll,readonly" \
    --mount "type=bind,source=$install_release/config.py,target=/usr/local/var/geotech_data_explorer-instance/config.py,readonly" \
    --entrypoint python "$NZGD_MAP_IMAGE_ID" -c '
from geotech_data_explorer import create_app
from geotech_data_explorer.views import load_geonet_stations
app = create_app()
assert app.config["SESSION_COOKIE_SECURE"] is True
# The station loader checks the session before falling back to the default file.
with app.test_request_context():
    stations = load_geonet_stations()
    assert not stations.empty
    print(f"Production settings readable; {len(stations)} GeoNet stations loaded.")
'
systemd-analyze verify "$install_release/nzgd_map.service"

# ------------------------------------------------------------------------
# 6. From here the service is touched. Any failure puts back the unit and the
# links as they are now, and starts the previous release again (step 7).
# First, what data/current names now: rollback-public.sh --with-data goes back
# to it (previous-data in the release's folder; none where nothing was served).
if [[ -n $install_current ]]; then
    printf '%s\n' "$install_current" >"$install_release/.previous-data.new"
    mv -T -- "$install_release/.previous-data.new" "$install_release/previous-data"
else
    rm -f -- "$install_release/previous-data"
fi
install_before_current=$(readlink -- "$NZGD_MAP_BASE/data/current") || install_before_current=""
install_before_previous=$(readlink -- "$NZGD_MAP_BASE/data/previous") || install_before_previous=""
install_phase=touched
if (( install_update )); then
    echo "Stopping release $NZGD_MAP_PREVIOUS_RELEASE_ID; the site is down until release $NZGD_MAP_RELEASE_ID is up."
    systemctl stop nzgd_map.service
fi
if (( install_switch )); then
    install_switched=1
    data_switch "$install_version"
fi
install -o root -g root -m 644 -- "$install_release/nzgd_map.service" "$install_unit"
systemctl daemon-reload
systemctl enable nzgd_map.service
systemctl reset-failed nzgd_map.service
echo "Starting release $NZGD_MAP_RELEASE_ID; this can take some minutes."
systemctl start nzgd_map.service
install_build=$(data_serves "$NZGD_MAP_BASE/data/current")

# ------------------------------------------------------------------------
# 7. The putting back, on any failure in step 6, is install_put_back above:
# the EXIT trap runs it.

# ------------------------------------------------------------------------
# 8. It serves: from here on nothing is put back, or removed.
trap '' INT TERM HUP PIPE
set +e
install_phase=done
data_made=""
install_last="done: release $NZGD_MAP_RELEASE_ID serves $install_version (build $install_build)"

# The app's update-data command is now this release's.
data_link_update "$NZGD_MAP_RELEASE_ID" \
    || echo "$NZGD_MAP_BASE/update-data could not be made a link to this release's update-data.sh." >&2
install_auto_update

install_unused=()
for install_image in $("${data_docker[@]}" image ls --no-trunc --format '{{.ID}}'); do
    [[ $install_image != "$NZGD_MAP_IMAGE_ID" && $install_image != "$NZGD_MAP_PREVIOUS_IMAGE_ID" ]] \
        || continue
    [[ " ${install_unused[*]} " == *" $install_image "* ]] || install_unused+=("$install_image")
done
if (( ${#install_unused[@]} )); then
    echo "These images are no longer used and may be removed by hand:"
    printf '%s\n' "${install_unused[@]}"
fi

data_list_unused "$install_release"
exit 0
