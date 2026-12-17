# shellcheck shell=bash
# The steps that place, check and switch a version of the databases, shared by
# update-data.sh, install-public.sh and rollback-public.sh. Sourcing this file
# only defines functions. It has no guard of its own: its caller runs as root
# on Mantle.
#
# The caller sets, before it calls a function:
#   data_base    the app's folder: /mnt/new_data/web_apps/nzgd_map
#   data_image   the image of the release that runs (sha256:...)
#   data_docker  an array: the command that reaches the Docker of the nzgd_map
#                account, as in (sudo -u nzgd_map docker --host ...)
#
# The functions set, for the caller:
#   data_refusal   the line to end with when a function refuses ("refused: ...")
#   data_incoming  the temporary folder of a copy that is not finished
#   data_made      the version's folder that this run made. data_discard removes
#                  it; the caller clears this variable once that folder serves.
#
# A caller must:
#   - set LC_ALL=C, so that [A-Za-z] in the checks of names means plain letters;
#   - leave file descriptor 9 alone: data_lock holds the lock on it;
#   - hold data_lock before data_place, which removes what a killed run left.
#
# Each step is checked by hand ("|| return 1"): bash's "set -e" does not reach
# into a function that is called after "if", "&&" or "||".

# Hold the lock of the data (data/.lock) on file descriptor 9 until the script
# ends; fail at once if another script holds it.
data_lock() {
    exec 9>>"$data_base/data/.lock" && flock -n 9
}

# Succeed where FOLDER holds the three databases.
data_has_files() {  # FOLDER
    local name
    for name in curated.db site_context.db vs30_estimates.db; do
        [[ -f $1/$name ]] || return 1
    done
}

# Print the build id written in FOLDER/curated.db.
data_build_id() {  # FOLDER
    # -I: never import a module from the current folder; root runs this.
    python3 -I - "$1/curated.db" <<'PY'
import pathlib
import sqlite3
import sys

path = pathlib.Path(sys.argv[1])
try:
    # immutable: read the file as it is, and write nothing beside it.
    uri = path.resolve().as_uri() + "?mode=ro&immutable=1"
    connection = sqlite3.connect(uri, uri=True)
    rows = connection.execute("SELECT build_id FROM build_info").fetchall()
    connection.close()
except sqlite3.Error as error:
    sys.exit(f"The build id in {path} cannot be read: {error}")
if len(rows) != 1 or not isinstance(rows[0][0], str):
    sys.exit(f"{path} does not hold one build id.")
print(rows[0][0])
PY
}

# Print the name of FOLDER's version under data/: the folder's own name where
# it is a version of the bot (2027-01-09_gex-1.0.0); else "build-" and the
# build id without its colons (build-2026-12-11T105811Z-cc80f21). Fail where
# that name would hold anything but letters, digits and . _ + -
data_version_of() {  # FOLDER
    local name build
    name=$(basename -- "$1") || return 1
    if [[ ! $name =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}_gex-[A-Za-z0-9._+-]+$ ]]; then
        build=$(data_build_id "$1") || return 1
        name=build-${build//:/}
        [[ $name =~ ^[A-Za-z0-9._+-]{1,200}$ ]] || return 1
    fi
    printf '%s\n' "$name"
}

# SQLite's own check of database files, read-only. Silent where all are whole.
data_sqlite_check() {  # FILE...
    # -I: never import a module from the current folder; root runs this.
    python3 -I - "$@" <<'PY'
import pathlib
import sqlite3
import sys

for path in map(pathlib.Path, sys.argv[1:]):
    try:
        uri = path.resolve().as_uri() + "?mode=ro&immutable=1"
        connection = sqlite3.connect(uri, uri=True)
        rows = connection.execute("PRAGMA quick_check").fetchall()
        connection.close()
    except sqlite3.Error as error:
        sys.exit(f"SQLite cannot read the copy of {path.name}: {error}")
    if rows != [("ok",)]:
        found = " ".join(" ".join(str(row[0]).split()) for row in rows[:3])
        sys.exit(f"SQLite finds the copy of {path.name} damaged: {found}")
PY
}

# Remove the copy that is not finished, and the version's folder that this run
# made, unless a link names that folder: data that serves, or served, stays.
data_discard() {
    local made link
    if [[ -n ${data_incoming:-} ]]; then
        rm -rf -- "$data_incoming" || return 1
        data_incoming=""
    fi
    if [[ -n ${data_made:-} && -e $data_made ]]; then
        made=$(realpath -e -- "$data_made") || return 1
        for link in current previous; do
            if [[ $(realpath -e -- "$data_base/data/$link" 2>/dev/null) == "$made" ]]; then
                echo "$data_made is kept: data/$link names it." >&2
                data_made=""
                return 1
            fi
        done
        rm -rf -- "$data_made" || return 1
    fi
    data_made=""
}

# Copy the three databases of FOLDER to data/VERSION. The copy is made under
# data/.incoming.<random>, made root's and readable by all (the container
# reads it under another id), and checked: against SHA256SUMS.txt where that
# file is beside the databases, else by SQLite. Only then is it renamed to
# data/VERSION, so that a folder of that name is always whole.
data_place() {  # FOLDER VERSION
    local source=$1 version=$2 data_dir=$data_base/data name line actual
    local -A expected=()
    data_refusal="refused: $source does not hold curated.db, site_context.db and vs30_estimates.db"
    data_has_files "$source" || return 1
    data_refusal="refused: a data folder named $version is already here"
    [[ ! -e $data_dir/$version && ! -L $data_dir/$version ]] || return 1

    # Read the sums first: a file without one is refused before 4 GB are copied.
    # sha256sum writes "SUM  NAME", or "SUM *NAME"; other lines are left alone.
    if [[ -f $source/SHA256SUMS.txt ]]; then
        while IFS= read -r line || [[ -n $line ]]; do
            line=${line%$'\r'}
            if [[ $line =~ ^([0-9a-fA-F]{64})\ [\ *](\./)?(curated|site_context|vs30_estimates)\.db$ ]]; then
                expected[${BASH_REMATCH[3]}.db]=${BASH_REMATCH[1],,}
            fi
        done <"$source/SHA256SUMS.txt"
        for name in curated.db site_context.db vs30_estimates.db; do
            data_refusal="refused: $name does not match SHA256SUMS.txt"
            [[ -n ${expected[$name]:-} ]] || return 1
        done
    fi

    data_refusal="refused: the copy of $source is not whole"
    # What a run that was killed left behind. The lock keeps other runs out.
    for line in "$data_dir"/.incoming.*; do
        if [[ -e $line || -L $line ]]; then
            rm -rf -- "$line" || return 1
        fi
    done
    data_incoming=$(mktemp -d -- "$data_dir/.incoming.XXXXXXXX") || return 1
    echo "Copying the three databases from $source to data/$version; this can take some minutes."
    for name in curated.db site_context.db vs30_estimates.db; do
        cp -- "$source/$name" "$data_incoming/$name" || { data_discard; return 1; }
    done
    chown -- root:root "$data_incoming" "$data_incoming"/{curated,site_context,vs30_estimates}.db \
        && chmod 755 -- "$data_incoming" \
        && chmod 644 -- "$data_incoming"/{curated,site_context,vs30_estimates}.db \
        || { data_discard; return 1; }

    if (( ${#expected[@]} )); then
        echo "Checking the copies against SHA256SUMS.txt; this can take some minutes."
        for name in curated.db site_context.db vs30_estimates.db; do
            actual=$(sha256sum -- "$data_incoming/$name") || { data_discard; return 1; }
            if [[ ${actual%% *} != "${expected[$name]}" ]]; then
                data_refusal="refused: $name does not match SHA256SUMS.txt"
                data_discard
                return 1
            fi
        done
    else
        echo "There is no SHA256SUMS.txt beside them, so SQLite checks each copy; this can take some minutes."
        data_sqlite_check "$data_incoming"/{curated,site_context,vs30_estimates}.db \
            || { data_discard; return 1; }
    fi

    # The name was free above, and the lock keeps other runs from taking it.
    # data_made is set first, so that an interruption just after the rename
    # still removes the folder; if the rename fails, the folder is not ours.
    data_made=$data_dir/$version
    if ! mv -T -- "$data_incoming" "$data_made"; then
        data_made=""
        data_discard
        return 1
    fi
    data_incoming=""
    data_refusal=""
}

# Run the app's own check of data/VERSION (the databases, the map and a page
# of each kind) in a container of the release's image: no network, an account
# without rights, the folder read-only. Its "ok:" line is printed; where it
# refuses, its words are kept in data_refusal.
data_check() {  # VERSION
    local said status=0 last
    data_refusal=""
    echo "Checking data/$1 with the app's own code; this can take a minute."
    said=$("${data_docker[@]}" run --rm --pull never --network none --user 65534:33 \
        --mount "type=bind,source=$data_base/data/$1,target=/data,readonly" \
        --entrypoint python "$data_image" \
        -m geotech_data_explorer.check_data /data --render 2>&1) || status=$?
    last=${said##*$'\n'}
    if (( status == 0 )) && [[ $last == ok:* ]]; then
        printf '%s\n' "$said"
        return 0
    fi
    if (( status == 1 )) && [[ $last == 'refused: '* ]]; then
        [[ $said == "$last" ]] || printf '%s\n' "${said%$'\n'*}" >&2
        data_refusal=$last
    else
        # No line of the app: Docker could not run the check. Its words say why.
        [[ -z $said ]] || printf '%s\n' "$said" >&2
        data_refusal="refused: the app's check of $1 could not be run"
    fi
    return 1
}

# Point data/NAME at TARGET; with no TARGET, remove the link. The new link is
# made under another name and renamed over the old one, so that data/NAME is
# never missing, not even for a moment.
data_set_link() {  # NAME [TARGET]
    local link=$data_base/data/$1 new=$data_base/data/.$1.new
    if [[ -n ${2:-} ]]; then
        ln -sfn -- "$2" "$new" && mv -T -- "$new" "$link"
    elif [[ -L $link ]]; then
        rm -f -- "$link"
    fi
}

# Make data/VERSION what the site serves, and what it served data/previous.
data_switch() {  # VERSION
    local served
    if [[ -L $data_base/data/current ]]; then
        served=$(readlink -- "$data_base/data/current") || return 1
        data_set_link previous "$served" || return 1
    fi
    data_set_link current "$1"
}

# Print the build id that the site's health address answers with.
data_serving_build() {
    local answer
    answer=$(curl --fail --silent --show-error --max-time 10 http://127.0.0.1:7777/nzgd/health) \
        || return 1
    # -I: never import a module from the current folder; root runs this.
    python3 -I -c '
import json
import sys

try:
    print(json.loads(sys.argv[1])["build_id"])
except (ValueError, KeyError, TypeError):
    sys.exit("The health address did not answer with a build id.")
' "$answer"
}

# Wait until the service is active and its container runs data_image and is
# healthy: up to 240 seconds, while systemd starts it. An older release, on
# another base, has no more than this to show that it is up.
data_healthy() {
    local state deadline=$((SECONDS + 240))
    while :; do
        state=""
        if systemctl is-active --quiet nzgd_map.service; then
            state=$("${data_docker[@]}" container inspect \
                --format '{{.Image}} {{.State.Status}} {{.State.Health.Status}}' \
                nzgd_map.service 2>/dev/null) || state=""
        fi
        case $state in
            "$data_image running healthy") return 0 ;;
            *' running healthy')
                echo "The container runs another image: ${state%% *}." >&2
                return 1 ;;
            *' running unhealthy' | *' exited '* | *' dead '*)
                echo "The container is ${state#* }." >&2
                return 1 ;;
        esac
        # Not up yet: systemd may still be starting it.
        if (( SECONDS >= deadline )); then
            echo "The site was not healthy within 240 seconds." >&2
            return 1
        fi
        sleep 2
    done
}

# Wait until the site serves FOLDER, then print its build id. That is: the
# service is active; its container runs the release's image and is healthy;
# the container's /data is FOLDER (two folders can hold one build); and the
# health address answers with FOLDER's build id (not another container's).
data_serves() {  # FOLDER
    local folder build mount served
    folder=$(realpath -e -- "$1") || return 1
    build=$(data_build_id "$folder") || return 1
    data_healthy || return 1
    mount=$("${data_docker[@]}" container inspect \
        --format '{{range .Mounts}}{{if eq .Destination "/data"}}{{.Source}}{{end}}{{end}}' \
        nzgd_map.service) || return 1
    if [[ $mount != "$folder" ]]; then
        echo "The container reads $mount, not $folder." >&2
        return 1
    fi
    served=$(data_serving_build) || return 1
    if [[ $served != "$build" ]]; then
        echo "The site answers with build $served, not $build." >&2
        return 1
    fi
    printf '%s\n' "$build"
}
