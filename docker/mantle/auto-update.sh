#!/usr/bin/env bash
# Put each new finished version of the data bot on the public site, and stop
# for a person when anything is not as expected. The timer
# nzgd_map-auto-update.timer runs it as root each hour, through the app's link:
#
#   sudo /mnt/new_data/web_apps/nzgd_map/auto-update run
#
# A run asks the bot for its last version (with the rights of the bot's group
# only), and where that version is new, gives its folder to this release's
# update-data.sh. What the runs did is kept in auto-update-state/, beside data/:
#   seen            the last version of the bot that was dealt with
#   trying          the version that a run puts on, while it does
#   STOPPED         the note for a person: until it is gone, runs do nothing
#   could-not-work  how many hours in a row a run could not do its work, and why
#   untold          the messages for the team that are not sent yet
# These files hold fixed words, names of versions and times only, never a line
# that a script or the app printed: a line of the app's check can quote what a
# database holds. Those lines are in the journal of nzgd_map-auto-update.service.
#
# Its last line says what happened: "done:" (also where there was nothing to
# do), "refused:" (nothing was changed) or "failed:" (automatic updates are
# stopped, and wait for a person). docker/mantle/README.md says what to do.
set -euo pipefail
export LC_ALL=C  # so that [A-Za-z] means plain letters, in every locale
umask 022

auto_release=$(dirname -- "$(readlink -f -- "${BASH_SOURCE[0]}")")
auto_unit=/etc/systemd/system/nzgd_map.service
# How long the site may take to come back on its earlier data by itself after
# update-data failed: systemd starts it again 15 seconds after each failure.
auto_wait_back=240
auto_usage="refused: give run, status, on, off, resume or slack-address"
auto_link="<https://github.com/ucgmsim/geotech_data_explorer/blob/main/docker/mantle/README.md#9-automatic-updates|What to do>"
auto_website=Website   # the first word of every message for the team
auto_time_form='^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$'
auto_last=""           # the line the run ends with
auto_looked=0          # 1 once the run got past step 3: it did its work this hour
auto_state=""          # the state folder, once the settings are read
auto_served=""         # the version that the site serves (a usable name, or empty)
auto_before=""         # the folder that the site serves, before an update
auto_bot=""            # what the bot said: unreadable, form, none or version
auto_name=""           # the name of the bot's last version, as the bot gives it
auto_workspace=""      # the bot's workspace of that version, as the bot gives it
auto_folder=""         # that version's folder, once it is checked
data_reader=()         # root reads no source here; never from the environment

# ------------------------------------------------------------------ ending

# End the run with LINE, and with STATUS (1 unless given). A run that got past
# step 3 did its work this hour: the count of hours without work begins again.
auto_end() {  # LINE [STATUS]
    auto_last=$1
    if (( auto_looked )); then
        rm -f -- "$auto_state/could-not-work"
    fi
    exit "${2:-1}"
}

# Runs whenever the run ends, however it ends. The last line goes to standard
# output where it is "done:", else to standard error, as update-data does.
auto_exit() {
    local status=$?
    set +e
    [[ -n $auto_last ]] || auto_last="failed: a step failed (see the lines above)"
    if [[ $auto_last == done:* ]]; then
        printf '%s\n' "$auto_last"
    else
        printf '%s\n' "$auto_last" >&2
    fi
    exit "$status"
}

# A kill, Ctrl-C or a lost connection. Nothing is changed here: a version that
# update-data was putting on stays in trying, so that the next run stops and a
# person looks (whether update-data finished is not known).
auto_interrupted() {  # STATUS
    trap '' INT TERM HUP
    auto_looked=0
    auto_end "failed: interrupted" "$1"
}

trap auto_exit EXIT
trap 'auto_interrupted 130' INT
trap 'auto_interrupted 143' TERM
trap 'auto_interrupted 129' HUP

# ------------------------------------------------------------------ guards

# The release's settings. The four of the bot come from deployment.env alone
# (root's file): a release made before them has none, and a variable of the
# same name in the environment must then not stand in for one. Their form is
# checked too: the group goes to setpriv, and the paths to realpath and gex.
auto_settings() {
    local path
    unset NZGD_MAP_BOT_FOLDER NZGD_MAP_BOT_GEX NZGD_MAP_BOT_TOML NZGD_MAP_BOT_GROUP
    source "$auto_release/deployment.env"
    for path in "${NZGD_MAP_BOT_FOLDER:-}" "${NZGD_MAP_BOT_GEX:-}" "${NZGD_MAP_BOT_TOML:-}"; do
        [[ $path =~ ^/[A-Za-z0-9._/+-]+$ ]] \
            || auto_end "refused: this release has no settings for the bot"
    done
    [[ ${NZGD_MAP_BOT_GROUP:-} =~ ^[a-z_][a-z0-9_-]{0,31}$ ]] \
        || auto_end "refused: this release has no settings for the bot"
}

# ------------------------------------------------------------- state files

# Succeed where NAME may be written in a state file or told to the team: the
# name of a version of the bot, or of data named for its build.
auto_is_name() {  # NAME
    data_is_bot_version "$1" || [[ $1 =~ ^build-[A-Za-z0-9._+-]+$ ]]
}

# Print NAME where it may be told; else words that stand in its place.
auto_shown() {  # NAME
    if auto_is_name "$1"; then
        printf '%s\n' "$1"
    else
        echo "(a version without a usable name)"
    fi
}

# The time now, in UTC: the one form of time in the state files.
auto_now() {
    date -u +%Y-%m-%dT%H:%M:%SZ
}

# Write the state file NAME, one LINE each. It is written under a temporary
# name in the same folder and renamed over NAME, so that a kill leaves the old
# file or the new one, never half of one. Readable by all, as the folder.
auto_write() {  # NAME LINE...
    local new
    new=$(mktemp -- "$auto_state/.$1.XXXXXXXX") || return 1
    if printf '%s\n' "${@:2}" >"$new" && chmod 644 -- "$new" \
        && mv -T -- "$new" "$auto_state/$1"; then
        return 0
    fi
    rm -f -- "$new"
    return 1
}

# Print the version that the state file NAME (seen or trying) names, where it
# names one of a usable form; else nothing.
auto_read_version() {  # NAME
    local line=""
    [[ -f $auto_state/$1 ]] || return 0
    IFS= read -r line <"$auto_state/$1" || true
    if auto_is_name "$line"; then
        printf '%s\n' "$line"
    fi
}

# Print when the run stopped, from the note STOPPED.
auto_stopped_at() {
    local line
    while IFS= read -r line; do
        if [[ $line == at=* && ${line#at=} =~ $auto_time_form ]]; then
            printf '%s\n' "${line#at=}"
            return 0
        fi
    done <"$auto_state/STOPPED"
    echo "a time that is not known"
}

# Set auto_before to the folder that data/current names (the data to go back
# to; empty where there is none), and auto_served to its name where that name
# is usable (else empty).
auto_current() {
    local name
    auto_served=""
    auto_before=$(realpath -e -- "$data_base/data/current" 2>/dev/null) || auto_before=""
    [[ -n $auto_before ]] || return 0
    name=$(basename -- "$auto_before")
    if auto_is_name "$name"; then
        auto_served=$name
    fi
}

# ----------------------------------------------------------------- telling

# The message to the team about KIND, in one line. All messages are here. None
# holds anything that the bot or a script gave but the name of a version, and
# that only where it has the form of one.
auto_message() {  # KIND [NEW] [OLD]
    local new old stopped="Automatic updates are stopped until a person has looked."
    new=$(auto_shown "${2:-}")
    old=$(auto_shown "${3:-}")
    case $1 in
        done) echo "$auto_website: now shows the data of $new (before: $old)." ;;
        refused) echo "$auto_website: could not take $new. Nothing was changed: it still shows $old. $stopped $auto_link" ;;
        put_back) echo "$auto_website: did not come up on $new and was put back on $old. $stopped $auto_link" ;;
        down) echo "$auto_website: MAY BE DOWN. It did not come up on $new, and not on $old either. A person is needed now. $auto_link" ;;
        cut) echo "$auto_website: an update to $new was cut short (a restart of the machine, or a kill). $stopped $auto_link" ;;
        named) echo "$auto_website: the bot names a version that cannot be used. Nothing was changed. $stopped $auto_link" ;;
    esac
}

# Tell the team about KIND: the message waits in untold, after any that wait
# already, until it is sent.
auto_tell() {  # KIND [NEW] [OLD]
    local waiting=() line
    if [[ -f $auto_state/untold ]]; then
        mapfile -t waiting <"$auto_state/untold"
    fi
    line=$(auto_message "$@")
    auto_write untold "${waiting[@]}" "$line"
}

# ---------------------------------------------------------------- stopping

# The words of each kind of stop, for the last line of the run.
auto_stop_words() {  # KIND
    case $1 in
        refused) echo "the version was refused, and nothing was changed" ;;
        put_back) echo "the site did not come up on the version and was put back" ;;
        down) echo "the site did not come up on the version, and not on the data before either" ;;
        cut) echo "an update was cut short" ;;
        named) echo "the bot names a version that cannot be used" ;;
    esac
}

# Stop: from now on runs do nothing until a person has looked. The note says
# when, what happened (KIND), which version, what the site served before,
# where the detail is and how to go on; trying goes, as the note says all it
# said. Then the team is told.
auto_stop() {  # KIND [VERSION]
    local kind=$1 version=${2:-} at
    at=$(auto_now)
    auto_write STOPPED "at=$at" "kind=$kind" "version=$version" "before=$auto_served" \
        "detail=journalctl -u nzgd_map-auto-update.service" \
        "go_on=sudo $data_base/auto-update resume"
    rm -f -- "$auto_state/trying"
    auto_tell "$kind" "$version" "$auto_served"
    auto_end "failed: automatic updates are stopped: $(auto_stop_words "$kind")"
}

# Nothing this hour, for REASON (fixed words): a state that passes, or that a
# person mends, and no cause to stop. The next run tries again. The hours in a
# row are counted, since the first of them, in could-not-work.
auto_nothing_this_hour() {  # REASON
    local line count=0 since=""
    if [[ -f $auto_state/could-not-work ]]; then
        while IFS= read -r line; do
            if [[ $line =~ ^count=([0-9]{1,9})$ ]]; then
                count=$((10#${BASH_REMATCH[1]}))
            elif [[ $line == since=* && ${line#since=} =~ $auto_time_form ]]; then
                since=${line#since=}
            fi
        done <"$auto_state/could-not-work"
    fi
    if (( count == 0 )) || [[ -z $since ]]; then
        count=0
        since=$(auto_now)
    fi
    auto_write could-not-work "count=$((count + 1))" "since=$since" "reason=$1"
    auto_looked=0
    auto_end "done: nothing this hour: $1" 0
}

# -------------------------------------------------------------- the steps

# Step 0. One run at a time: the state folder's own lock, held on file
# descriptor 8 (data-lib.sh holds the data's on 9) until the run ends. The
# folder is made where the installer has not made it.
auto_lock() {
    [[ -d $auto_state ]] || install -d -o root -g root -m 755 -- "$auto_state"
    exec 8>>"$auto_state/.lock"
    flock -n 8 || auto_end "done: another run works" 0
}

# Step 1. A version in trying: a run was cut short (a kill, or a restart of the
# machine) while update-data put it on. What the site serves now, and what is
# left half done, is not known: a person looks.
auto_check_trying() {
    local version
    [[ -e $auto_state/trying ]] || return 0
    auto_current
    version=$(auto_read_version trying)
    auto_stop cut "$version"
}

# Step 2. Stopped: nothing is done until a person has looked.
auto_check_stopped() {
    [[ -e $auto_state/STOPPED ]] || return 0
    auto_end "done: stopped since $(auto_stopped_at); nothing was done" 0
}

# Succeed where no other command holds the data's lock now (update-data, an
# install or a rollback). The lock is let go at once, as flock ends and its
# descriptor closes: update-data takes it for itself.
auto_data_free() {
    flock -n 7 7>>"$data_base/data/.lock"
}

# Ask the bot for its last finished version. gex is the bot's code: it runs
# with the rights of the bot's group alone (as the user nobody), never as root,
# in /, without this run's lock, for two minutes at most. Root only parses its
# answer, with python3 -I: at most 1 MiB of it, and nothing of it comes out but
# what it is, and the version's name and workspace, each a string of one line
# (else empty). Sets auto_bot: unreadable, form (a format this release does not
# know), none (no version yet) or version; and auto_name, auto_workspace.
auto_ask_bot() {
    local said lines=()
    auto_bot=unreadable
    said=$(
        (cd / && exec setpriv --reuid nobody --regid "$NZGD_MAP_BOT_GROUP" --clear-groups -- \
            timeout 120 "$NZGD_MAP_BOT_GEX" bot status "$NZGD_MAP_BOT_TOML" --json) \
            </dev/null 8>&- \
            | python3 -I -c '
import json
import sys

LIMIT = 1024 * 1024
said = sys.stdin.buffer.read(LIMIT + 1)


def answer(*lines):
    sys.stdout.buffer.write(b"".join(line.encode() + b"\n" for line in lines))
    sys.exit(0)


def usable(value):
    # As bash takes it: one line, without NUL, in UTF-8.
    if not isinstance(value, str) or "\n" in value or "\0" in value:
        return False
    try:
        value.encode()
    except UnicodeEncodeError:
        return False
    return True


try:
    status = json.loads(said.decode()) if len(said) <= LIMIT else None
except (ValueError, RecursionError):
    status = None
if not isinstance(status, dict):
    answer("unreadable")
if type(status.get("format")) is not int or status["format"] != 1:
    answer("form")
if "last_version" not in status:
    answer("unreadable")
last = status["last_version"]
if last is None:
    answer("none")
if not isinstance(last, dict):
    answer("unreadable")
name, workspace = last.get("name"), last.get("workspace")
answer("version", name if usable(name) else "", workspace if usable(workspace) else "")
'
    ) || return 0  # gex failed, or its answer could not be read
    mapfile -t lines <<<"$said"
    case ${lines[0]:-} in
        form | none) auto_bot=${lines[0]} ;;
        version)
            auto_bot=version
            auto_name=${lines[1]:-}
            auto_workspace=${lines[2]:-} ;;
    esac
}

# Step 3. Whether the run can do its work this hour. None of these is a cause
# to stop: it passes, or a person mends it, and the next run tries again.
auto_look() {
    cmp -s -- "$auto_unit" "$auto_release/nzgd_map.service" \
        || auto_nothing_this_hour "this release is not the one that runs"
    auto_data_free || auto_nothing_this_hour "another command held the data"
    data_serves "$data_base/data/current" 20 >/dev/null \
        || auto_nothing_this_hour "the site is not healthy"
    auto_current
    [[ -n $auto_before ]] || auto_nothing_this_hour "the site is not healthy"
    auto_ask_bot
    case $auto_bot in
        unreadable) auto_nothing_this_hour "the bot's status could not be read" ;;
        form) auto_nothing_this_hour "the bot's status has a form this release does not know" ;;
    esac
    auto_looked=1
}

# Step 5. What the bot names must be a version of the bot, in a folder inside
# the bot's own, under that version's name. Root only resolves the path (it
# opens nothing there); update-data reads the folder with the group's rights.
# Anything else does not pass by itself: the run stops.
auto_check_named() {
    local folder bot
    if ! data_is_bot_version "$auto_name"; then
        echo "The bot's last version has no name of the form of a version." >&2
        auto_stop named
    fi
    if [[ $auto_workspace != /* ]]; then
        echo "The bot's workspace of $auto_name is not an absolute path." >&2
        auto_stop named "$auto_name"
    fi
    if ! folder=$(realpath -e -- "$auto_workspace/upload/$auto_name" 2>/dev/null) \
        || ! bot=$(realpath -e -- "$NZGD_MAP_BOT_FOLDER" 2>/dev/null) \
        || [[ $folder != "$bot"/* || $(basename -- "$folder") != "$auto_name" ]]; then
        echo "The folder of $auto_name is not there, or not in the bot's folder under its own name." >&2
        auto_stop named "$auto_name"
    fi
    auto_folder=$folder
}

# Steps 4 to 6. Whether the bot's last version is one to put on. A version
# is acted on once (seen): after a person went back by hand, or put other data
# on, the site is left alone until the bot's next version.
auto_decide() {
    local seen
    [[ $auto_bot == version ]] || auto_end "done: the bot has no version yet" 0
    seen=$(auto_read_version seen)
    if [[ -n $seen && $auto_name == "$seen" ]]; then
        auto_end "done: nothing new; the bot's last version is $auto_name" 0
    fi
    auto_check_named
    if [[ $auto_name == "$auto_served" ]]; then
        auto_write seen "$auto_name"
        auto_end "done: the site serves $auto_name already" 0
    fi
    # Only the dates at the start of two names of the bot are compared: data
    # named for its build is always replaced, and so is a version of the day.
    if data_is_bot_version "$auto_served" && [[ ${auto_name:0:10} < ${auto_served:0:10} ]]; then
        auto_write seen "$auto_name"
        auto_end "done: $auto_name is older than $auto_served; left alone" 0
    fi
}

# Steps 7 and 8. trying names the version while update-data works, so that a
# run that is cut short is seen by the next. update-data's lines go on to the
# journal as they come; of them only the last is kept, in this run alone, to
# tell what happened: it is never written to a file, nor told.
auto_put_on() {
    local line last="" status=0
    auto_write trying "$auto_name"
    echo "Putting $auto_name on the site with update-data."
    while IFS= read -r line || [[ -n $line ]]; do
        printf '%s\n' "$line"
        last=$line
    done < <("$auto_release/update-data.sh" --read-group "$NZGD_MAP_BOT_GROUP" "$auto_folder" \
        </dev/null 2>&1)
    wait "$!" || status=$?

    if (( status == 0 )) && [[ $last == done:* ]]; then
        auto_write seen "$auto_name"
        rm -f -- "$auto_state/trying"
        auto_tell done "$auto_name" "$auto_served"
        auto_end "done: the site serves $auto_name; before it served $(auto_shown "$auto_served")" 0
    fi
    if (( status == 75 )); then  # "not now": nothing was changed
        rm -f -- "$auto_state/trying"
        auto_nothing_this_hour "another command held the data"
    fi
    # update-data leaves or puts the site on the data before; where the site
    # does not serve it, systemd may still bring it up: that is waited for.
    if [[ $last == refused:* ]] && data_serves "$auto_before" 20 >/dev/null; then
        auto_stop refused "$auto_name"
    fi
    if data_serves "$auto_before" "$auto_wait_back" >/dev/null; then
        auto_stop put_back "$auto_name"
    fi
    auto_stop down "$auto_name"
}

# ---------------------------------------------------------------- the run

[[ $(id -u) == 0 && $(hostname -s) == mantle ]] || auto_end "refused: run this with sudo on Mantle"
[[ $# == 1 && $1 == run ]] || auto_end "$auto_usage"

auto_settings
data_base=$NZGD_MAP_BASE
data_image=$NZGD_MAP_IMAGE_ID
data_docker=(sudo -u nzgd_map /usr/bin/docker --host unix:///run/user/1010/docker.sock)
source "$auto_release/data-lib.sh"
auto_state=$data_base/auto-update-state

auto_lock
auto_check_trying
auto_check_stopped
auto_look
auto_decide
auto_put_on
