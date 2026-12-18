#!/usr/bin/env bash
# Put each new finished version of the data bot on the public site, and stop
# for a person when anything is not as expected. The timer
# nzgd_map-auto-update.timer runs it as root each hour, through the app's link:
#
#   sudo /mnt/new_data/web_apps/nzgd_map/auto-update run
#
# A person gives, by hand, through the same link:
#   status                  what is, in a few lines; it changes nothing
#   on, off                 switch the timer on (after a test message that
#                           Slack took) or off
#   resume [--skip]         go on after a stop; with --skip, leave out the
#                           version that stopped it
#   run --rehearse-failure  a run that makes update-data fail on purpose, to
#                           see the stop and its message (the site goes to the
#                           new data and back)
#   slack-address           set the address of the team's Slack channel
#   slack-mention ID [ID ...]  set the people (Slack member ids) whom the
#                           messages that need a person name; the list is
#                           replaced as a whole. --none in place of the ids:
#                           name nobody
#
# A run asks the bot for its last version (with the rights of the bot's group
# only), and where that version is new, gives its folder to this release's
# update-data.sh. What the runs did is kept in auto-update-state/, beside data/:
#   seen            the last version of the bot that was dealt with
#   trying          the version that a run puts on, while it does
#   STOPPED         the note for a person: until it is gone, runs do nothing
#   could-not-work  how many hours in a row a run could not do its work, and why
#   untold          the messages for the team that are not sent yet (at most 20)
#   last-run        when the last run ended, and whether done, refused or failed
# These files hold fixed words, names of versions and times only (untold also
# the Slack member ids that its messages name, of the form ^[UW][A-Z0-9]{5,20}$),
# never a line that a script or the app printed: a line of the app's check can
# quote what a database holds. Those lines are in the journal of
# nzgd_map-auto-update.service.
#
# Its last line says what happened: "done:" (also where there was nothing to
# do), "refused:" (nothing was changed) or "failed:". Where "failed:" says that
# automatic updates are stopped, they wait for a person. Two other "failed:"
# lines (an interruption, or a step that failed unforeseen) stop nothing by
# themselves: they are the last line only where the run had begun to put a
# version on (trying was written), and the next run then stops as cut short.
# Before that the same two end "refused:", with "nothing was changed", and
# count as an hour in which the run could not do its work.
# docker/mantle/README.md says what to do.
#
# Before you change this script:
# - A function that ends the run (auto_end, auto_stop, auto_nothing_this_hour)
#   never returns. The dispatch at the end depends on it: where a command's
#   function comes back, the script ends there as a step that failed.
# - Signals may be ignored only where the run ends at once (auto_exit, a stop,
#   the end of a done update), never before update-data.sh starts. A child of
#   a bash that ignores TERM cannot trap it, and update-data.sh would then not
#   put the site back on a stop of the service.
# - set -e does not reach into a function that is called after if, && or ||.
#   There, each step is checked by hand.
# - Every child that runs another account's code (the bot's gex, and
#   slack_post.py) is started through setpriv, and without the descriptor of
#   the lock (8>&-).
# - The tests replace some texts of this script: the paths of nzgd_map.service
#   and of the timer under /etc/systemd/system, the path of docker, the wait
#   for the site to come back (auto_wait_back), the time limits of gex and of
#   the reader of its answer, and the last line of status. tests/test_pages.py counts the
#   messages, commands, last lines, lines of status and reasons of this script,
#   and holds the guide to them. A change here is followed there.
# - The two units of automatic updates are the same in every release. A
#   rollback does not put older units back.
set -euo pipefail
export LC_ALL=C  # so that [A-Za-z] means plain letters, in every locale
umask 022

auto_release=$(dirname -- "$(readlink -f -- "${BASH_SOURCE[0]}")")
auto_unit=/etc/systemd/system/nzgd_map.service
auto_timer_unit=/etc/systemd/system/nzgd_map-auto-update.timer
auto_timer=nzgd_map-auto-update.timer
# How long the site may take to come back on its earlier data by itself after
# update-data failed: systemd starts it again 15 seconds after each failure.
auto_wait_back=240
auto_usage="refused: give run, status, on, off, resume, slack-address or slack-mention"
auto_link="<https://github.com/ucgmsim/geotech_data_explorer/blob/main/docker/mantle/README.md#9-automatic-updates|What to do>"
auto_website=Website   # the first words of every message for the team
auto_rehearse=0        # 1 for "run --rehearse-failure"
auto_changed=0         # 1 once something was changed that "refused:" would deny:
                       # a run: trying written (or a stop begun); on, off, resume:
                       # the timer's switch or a state file
auto_rehearsed=0       # 1 where update-data ended with its rehearsed failure
auto_signalled=0       # 1 once a signal ended the run
auto_first=""          # the first line that status said
auto_command=""        # the command of the person: run, status, on, ...
auto_option=""         # its option, where it has one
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
auto_named_why=""      # why it did not pass the checks, in fixed words
auto_locked=0          # 1 once this run holds the lock of the state folder
auto_temp=""           # a file being written that must not stay if the run ends
auto_address_word=""   # set, not set or not usable: the state of the address
auto_why=""            # why the last posting did not take place, in fixed words
auto_hours=0           # hours in a row without work, from could-not-work
auto_hours_since=""    # since when
auto_hours_reason=""   # and why
auto_run_at=""         # from last-run: when the last run ended
auto_run_ended=""      # and the first word of its last line
auto_reason_form="^[A-Za-z0-9 .,()'_-]{1,120}\$"
auto_said_form='^[A-Za-z0-9 .,()_-]{1,120}$'  # no address: no : and no /
auto_address_form='^https://hooks\.slack\.com/services/[A-Za-z0-9/]+$'
auto_member_form='^[UW][A-Z0-9]{5,20}$'  # a Slack member id: no <, > or space
auto_people=""         # none, usable or not usable: the file of the people to name
auto_people_ids=()     # where it is usable, their ids, in the file's order
data_base=""           # the app's base folder, once the settings are read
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

# What a "failed:" line adds where a command of a person (not a run) had begun
# to change something: a run's own next run stops as cut short, and these do not.
auto_look_at_state() {
    case $auto_command in
        on | off | resume) echo "; look at the state with: sudo $data_base/auto-update status" ;;
    esac
}

# Runs whenever the run ends, however it ends. The last line goes to standard
# output where it is "done:", else to standard error, as update-data does.
auto_exit() {
    local status=$? erred=0 ended
    # A signal now must not cut the posting, or the last line, short.
    trap '' INT TERM HUP
    set +e
    [[ -z $auto_temp ]] || rm -f -- "$auto_temp"
    # An error: a step failed (no last line was said yet), or a signal came.
    # A refusal that the run decided on (a rehearsal of what the site serves)
    # is none.
    if [[ -z $auto_last ]] || (( auto_signalled )); then
        erred=1
    fi
    if [[ -z $auto_last ]]; then
        if (( auto_changed )); then
            auto_last="failed: a step failed (see the lines above)$(auto_look_at_state)"
        else
            auto_last="refused: a step failed (see the lines above); nothing was changed"
        fi
    fi
    if (( auto_locked )) && [[ $auto_command == run ]]; then
        # A run that ended with an error before it changed anything could not
        # do its work this hour: one hour more, as for the other reasons, and
        # told after 24 by the posting below. (A stop sets auto_changed before
        # it writes STOPPED.) The count is left, never removed, here.
        if (( status != 0 && erred && ! auto_changed )); then
            auto_count_hour "the run ended with an error"
        fi
        # So that status can show that the hourly run is alive.
        ended=${auto_last%%:*}
        [[ $ended == done || $ended == refused ]] || ended=failed
        auto_write last-run "at=$(auto_now)" "ended=$ended"
    fi
    # The messages that wait, once more, now that the files of this run are
    # written. A posting that does not work changes neither the last line nor
    # the status of the run.
    if (( auto_locked )); then
        auto_post_all || true
    fi
    if [[ $auto_last == done:* ]]; then
        printf '%s\n' "$auto_last"
    else
        printf '%s\n' "$auto_last" >&2
    fi
    exit "$status"
}

# A kill, Ctrl-C or a lost connection. Nothing is changed here: a version that
# update-data was putting on stays in trying, so that the next run stops and a
# person looks (whether update-data finished is not known). Before trying was
# written nothing was changed, and the line says so.
auto_interrupted() {  # STATUS
    trap '' INT TERM HUP
    auto_signalled=1
    auto_looked=0
    if (( auto_changed )); then
        auto_end "failed: interrupted$(auto_look_at_state)" "$1"
    fi
    auto_end "refused: interrupted; nothing was changed" "$1"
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
auto_environment() {
    unset NZGD_MAP_BOT_FOLDER NZGD_MAP_BOT_GEX NZGD_MAP_BOT_TOML NZGD_MAP_BOT_GROUP
    source "$auto_release/deployment.env"
}

# Succeed where the settings of the bot are all there, in their forms.
auto_settings_usable() {
    local path
    for path in "${NZGD_MAP_BOT_FOLDER:-}" "${NZGD_MAP_BOT_GEX:-}" "${NZGD_MAP_BOT_TOML:-}"; do
        [[ $path =~ ^/[A-Za-z0-9._/+-]+$ ]] || return 1
    done
    [[ ${NZGD_MAP_BOT_GROUP:-} =~ ^[a-z_][a-z0-9_-]{0,31}$ ]]
}

auto_settings() {
    auto_settings_usable || auto_end "refused: this release has no settings for the bot"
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

# Print the name of the version that data/previous names, where that name is
# usable; else nothing.
auto_previous() {
    local folder name
    folder=$(realpath -e -- "$data_base/data/previous" 2>/dev/null) || return 0
    name=$(basename -- "$folder") || return 0
    if auto_is_name "$name"; then
        printf '%s\n' "$name"
    fi
    return 0
}

# ----------------------------------------------------------------- telling

# The people to name in the messages that need a person: the Slack member ids
# of root's file secret/slack_mention, one on each line. Spaces, tabs and a
# carriage return at either end of a line are taken off; an empty line, or one
# that begins with #, is skipped. Sets auto_people to:
#   none        there is no such file: nobody is named;
#   usable      a plain file, root's, 600, of at most 2000 bytes of text, whose
#               other lines are ids, 1 to 10 of them once the same id twice
#               counts once: auto_people_ids holds them, in the file's order;
#   not usable  anything else of that name: nobody is named, and the messages
#               say so.
# It never fails and never ends the run: a stop is written and told through
# it, whatever this file is. So each step is checked by hand, and nothing in
# the file is ever an error. It reads the file only, and prints nothing.
auto_named() {
    local file=$data_base/secret/slack_mention text="" line ids=() known
    local blank=$' \t\r' text_form=$'^[\t\n\r -~]*$'
    auto_people=none
    auto_people_ids=()
    [[ -e $file || -L $file ]] || return 0
    auto_people="not usable"
    [[ -f $file && ! -L $file ]] || return 0
    [[ $(stat -c '%u %g %a %F' -- "$file" 2>/dev/null) == "0 0 600 regular file" ]] \
        || return 0
    # read stops at the first NUL, or after 2001 bytes, and succeeds then. It
    # fails where it came to the end of the file first (or could not open it,
    # and then has nothing): only that is read on.
    if { IFS= read -r -d '' -n 2001 text <"$file"; } 2>/dev/null; then
        return 0
    fi
    # Text only: printable ASCII, tabs and line ends.
    [[ $text =~ $text_form ]] || return 0
    while [[ -n $text ]]; do
        line=${text%%$'\n'*}
        if [[ $line == "$text" ]]; then
            text=""
        else
            text=${text#*$'\n'}
        fi
        line=${line#"${line%%[!$blank]*}"}
        line=${line%"${line##*[!$blank]}"}
        [[ -n $line && $line != '#'* ]] || continue
        [[ $line =~ $auto_member_form ]] || return 0
        for known in "${ids[@]}"; do
            [[ $known != "$line" ]] || continue 2
        done
        ids+=("$line")
        (( ${#ids[@]} <= 10 )) || return 0
    done
    (( ${#ids[@]} > 0 )) || return 0
    auto_people_ids=("${ids[@]}")
    auto_people=usable
}

# Print the mentions of the people ID..., as Slack takes them: <@ID>, one space
# between. An id of another form is left out (none is, where it was checked).
auto_mentions() {  # ID...
    local id IFS=' ' shown=()
    for id in "$@"; do
        if [[ $id =~ $auto_member_form ]]; then
            shown+=("<@$id>")
        fi
    done
    printf '%s\n' "${shown[*]}"
}

# The message to the team about KIND, in one line. All messages are here (the
# test messages of on and of slack-mention, and the notice of off too). None
# holds anything that the bot or a script gave but the name of a version, and
# that only where it has the form of one, and the member ids of the people,
# only where they have the form of one. A message that ends with the link (it
# needs a person) ends after it with the people to name ($people_named).
auto_message() {  # KIND [NEW] [OLD], or mention_test ID...
    local new="" old="" people="" people_named=""
    local stopped="Automatic updates are stopped until a person has looked."
    if [[ $1 == mention_test ]]; then
        # The people just given to slack-mention, not those of the file.
        people=$(auto_mentions "${@:2}")
    else
        new=$(auto_shown "${2:-}")
        old=$(auto_shown "${3:-}")
        auto_named
        case $auto_people in
            usable) people_named=" ($(auto_mentions "${auto_people_ids[@]}"))" ;;
            "not usable") people_named=" (The file slack_mention cannot be used, so this message names no one.)" ;;
        esac
    fi
    # Only the failure that update-data was asked to make is a rehearsal's.
    local auto_website=$auto_website
    if [[ $1 == put_back ]] && (( auto_rehearsed )); then
        auto_website="Website (a rehearsal)"
    fi
    case $1 in
        done) echo "$auto_website: now shows the data of $new (before: $old)." ;;
        refused) echo "$auto_website: could not take $new. Nothing was changed: it still shows $old. $stopped $auto_link$people_named" ;;
        put_back) echo "$auto_website: did not come up on $new and was put back on $old. $stopped $auto_link$people_named" ;;
        down) echo "$auto_website: MAY BE DOWN. It did not come up on $new, and not on $old either. A person is needed now. $auto_link$people_named" ;;
        cut) echo "$auto_website: an update to $new was cut short (a restart of the machine, or a kill). $stopped $auto_link$people_named" ;;
        named) echo "$auto_website: the bot names a version that cannot be used. Nothing was changed. $stopped $auto_link$people_named" ;;
        reminder) echo "$auto_website: automatic updates are still stopped, since ${2:-}. $auto_link$people_named" ;;
        switched_on) echo "$auto_website: test message. Automatic data updates are being switched on." ;;
        switched_off) echo "$auto_website: automatic data updates were switched off by a person." ;;
        no_work) echo "$auto_website: the updater could not do its work for 24 hours in a row (${2:-}). It keeps trying. $auto_link$people_named" ;;
        mention_test) echo "$auto_website: test message. These people are named when automatic updates need a person: $people" ;;
    esac
}

# Tell the team about KIND: the message waits in untold, after any that wait
# already, until it is sent. Of those that wait, the last 20 are kept.
auto_tell() {  # KIND [NEW] [OLD]
    local waiting=() line
    if [[ -f $auto_state/untold ]]; then
        mapfile -t waiting <"$auto_state/untold"
    fi
    line=$(auto_message "$@")
    waiting+=("$line")
    if (( ${#waiting[@]} > 20 )); then
        waiting=("${waiting[@]: -20}")
    fi
    auto_write untold "${waiting[@]}"
}

# Signals are ignored while a stop, or the end of an update, is written and
# told: a signal between the note and its message would leave a stop that
# nobody hears of. The run ends at once after, so they are not heeded again.
# Only where the run ends at once: an ignored signal is inherited by update-data
# and by every command after it, and cannot be trapped again there. The end of
# the run (auto_exit) ignores them too, for the same reason.
auto_ignore_signals() {
    trap '' INT TERM HUP
}

# ----------------------------------------------------------------- posting

# Succeed where the file of the Slack address is there, root's, 600 and a plain
# file. Else fail (2), and say why: auto_address_word is "not set" or "not
# usable" (for status), auto_why the words for the team's eyes.
auto_address_check() {
    local file=$data_base/secret/slack_webhook
    auto_address_word="not set"
    auto_why="no address is set"
    [[ -e $file || -L $file ]] || return 2
    auto_address_word="not usable"
    auto_why="the Slack address file is not one that can be used"
    [[ -f $file && ! -L $file ]] || return 2
    [[ $(stat -c '%u %g %a %F' -- "$file") == "0 0 600 regular file" ]] || return 2
    auto_address_word=set
}

# Post LINE to Slack. Succeed only where Slack took it. The address is the one
# line of root's file secret/slack_webhook; it is read by bash itself and
# written into the pipe by bash itself, so that it is on no command line and in
# no environment, and it goes to slack_post.py (run with no rights) on its
# standard input. Of what slack_post.py says, only its one line of fixed words
# is kept, in auto_why. Nothing here is traced or printed.
auto_post() {  # LINE
    local file=$data_base/secret/slack_webhook address="" said="" status=0
    auto_address_check || return 2
    auto_why="the Slack address file is not one that can be used"
    IFS= read -r address <"$file" || [[ -n $address ]] || return 2
    said=$({ printf '%s\n' "$address"; printf '%s\n' "$1"; } \
        | setpriv --reuid nobody --regid nogroup --clear-groups -- \
            python3 -I "$auto_release/slack_post.py" 2>&1 >/dev/null 8>&-) || status=$?
    address=""
    if (( status == 0 )); then
        return 0
    fi
    # One line of the words of slack_post.py (a class name or a status), kept
    # only where it has the form of such words.
    said=${said%%$'\n'*}
    if [[ $said =~ $auto_said_form ]]; then
        auto_why=$said
    else
        auto_why="Slack did not take the message."
    fi
    return 1
}

# Post the messages of untold in their order. One that Slack took is taken off;
# the first that it did not take ends the posting and stays, with all after it.
# Never fails.
auto_post_all() {
    local waiting=() sent=0 total
    [[ -s $auto_state/untold ]] || return 0
    mapfile -t waiting <"$auto_state/untold" || return 0
    total=${#waiting[@]}
    while (( sent < total )); do
        auto_post "${waiting[sent]}" || break
        sent=$((sent + 1))
        # At once, so that a kill after a line that Slack took does not post
        # it again (the rename of auto_write is one step).
        if (( sent == total )); then
            rm -f -- "$auto_state/untold"
        else
            auto_write untold "${waiting[@]:sent}" || true
        fi
    done
    if (( sent < total )); then
        echo "A message waits for Slack: $auto_why"
    fi
    return 0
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
# where the detail is and how to go on. Then the team is told, and only then
# does trying go (the note says all it said): a run that is cut short between
# the note and the message leaves trying, and the next run stops as cut short
# and tells the team, a week before a reminder would.
auto_stop() {  # KIND [VERSION]
    local kind=$1 version=${2:-} at rehearsal=()
    auto_changed=1  # a failure from here on is not "nothing was changed"
    auto_ignore_signals
    at=$(auto_now)
    if [[ $kind == put_back ]] && (( auto_rehearsed )); then
        rehearsal=("rehearsal=yes")
    fi
    auto_write STOPPED "at=$at" "kind=$kind" "version=$version" "before=$auto_served" \
        "detail=journalctl -u nzgd_map-auto-update.service" \
        "go_on=sudo $data_base/auto-update resume" "${rehearsal[@]}" "reminded=$(date +%s)"
    auto_tell "$kind" "$version" "$auto_served"
    rm -f -- "$auto_state/trying"
    auto_end "failed: automatic updates are stopped: $(auto_stop_words "$kind")"
}

# Set auto_hours (0 where none), auto_hours_since and auto_hours_reason (empty
# where they are not usable) from could-not-work.
auto_read_hours() {
    local line
    auto_hours=0
    auto_hours_since=""
    auto_hours_reason=""
    [[ -f $auto_state/could-not-work ]] || return 0
    while IFS= read -r line || [[ -n $line ]]; do
        if [[ $line =~ ^count=([0-9]{1,9})$ ]]; then
            auto_hours=$((10#${BASH_REMATCH[1]}))
        elif [[ $line == since=* && ${line#since=} =~ $auto_time_form ]]; then
            auto_hours_since=${line#since=}
        elif [[ $line == reason=* && ${line#reason=} =~ $auto_reason_form ]]; then
            auto_hours_reason=${line#reason=}
        fi
    done <"$auto_state/could-not-work"
}

# One more hour in a row in which a run could not do its work, for REASON
# (fixed words): counted, since the first of them, in could-not-work.
auto_count_hour() {  # REASON
    local count since
    auto_read_hours
    if (( auto_hours == 0 )) || [[ -z $auto_hours_since ]]; then
        count=0
        since=$(auto_now)
    else
        count=$auto_hours
        since=$auto_hours_since
    fi
    count=$((count + 1))
    auto_write could-not-work "count=$count" "since=$since" "reason=$1"
    # A day in a row, and then each week more, is told once.
    if (( count == 24 || (count > 24 && (count - 24) % 168 == 0) )); then
        auto_tell no_work "$1"
    fi
}

# Nothing this hour, for REASON (fixed words): a state that passes, or that a
# person mends, and no cause to stop. The next run tries again.
auto_nothing_this_hour() {  # REASON
    auto_count_hour "$1"
    auto_looked=0
    auto_end "done: nothing this hour: $1" 0
}

# -------------------------------------------------------------- the steps

# Remove what a run that was killed between mktemp and mv of auto_write left:
# a hidden file of the form that auto_write makes, for one of the state files
# (never .lock). Only where the lock is held: no other writer is at work.
auto_remove_leftovers() {
    local path
    for path in "$auto_state"/.*.????????; do
        [[ -f $path && ! -L $path ]] || continue
        [[ ${path##*/} =~ ^\.(seen|trying|STOPPED|could-not-work|untold|last-run)\.[A-Za-z0-9]{8}$ ]] \
            || continue
        rm -f -- "$path"
    done
}

# Step 0. One run at a time: the state folder's own lock, held on file
# descriptor 8 (data-lib.sh holds the data's on 9) until the run ends. The
# folder is made where the installer has not made it. Where the lock is held,
# the run ends with LINE and STATUS (a run: "done: another run works", 0).
auto_lock() {  # [LINE [STATUS]]
    [[ -d $auto_state ]] || install -d -o root -g root -m 755 -- "$auto_state"
    exec 8>>"$auto_state/.lock"
    flock -n 8 || auto_end "${1:-done: another run works}" "${2:-0}"
    auto_locked=1
    auto_remove_leftovers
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

# Where the stop is a week old since the last reminder (or the stop), tell the
# team once more, and note the time. The message is told first: a kill between
# the two says it twice, not never.
auto_remind() {
    local lines=() kept=() line now reminded="" at
    mapfile -t lines <"$auto_state/STOPPED"
    for line in "${lines[@]}"; do
        if [[ $line =~ ^reminded=([0-9]{1,12})$ ]]; then
            reminded=$((10#${BASH_REMATCH[1]}))
        else
            kept+=("$line")
        fi
    done
    now=$(date +%s)
    if [[ -n $reminded ]] && (( now - reminded < 604800 )); then
        return 0
    fi
    auto_ignore_signals
    if [[ -n $reminded ]]; then
        at=$(auto_stopped_at)
        auto_tell reminder "${at:0:10}"
    fi
    auto_write STOPPED "${kept[@]}" "reminded=$now"
}

# Step 2. Stopped: nothing is done until a person has looked.
auto_check_stopped() {
    [[ -e $auto_state/STOPPED ]] || return 0
    auto_remind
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
# in /, without this run's lock, for two minutes at most (and is killed 10
# seconds later where it does not hear that), and with an environment of its
# own (--reset-env), not root's. What it writes on its error output is dropped:
# the bot's account chooses those lines, and they would go to root's journal or
# terminal. Root only parses its answer, with python3 -I: at most 1 MiB of it,
# and nothing of it comes out but what it is, and the version's name and
# workspace, each a string of one line (else empty). The parsing has a time
# limit of its own: gex may leave a child that holds its output open, and the
# reader would wait for that for good. With quiet, the reader's own error
# output is dropped too (status prints its lines only). Sets auto_bot:
# unreadable, form (a format this release does not know), none (no version
# yet) or version; and auto_name and auto_workspace.
auto_ask_bot() {  # [quiet]
    local said lines=()
    auto_bot=unreadable
    said=$(
        [[ ${1:-} != quiet ]] || exec 2>/dev/null
        (cd / && exec setpriv --reuid nobody --regid "$NZGD_MAP_BOT_GROUP" --clear-groups --reset-env -- \
            timeout -k 10 120 "$NZGD_MAP_BOT_GEX" bot status "$NZGD_MAP_BOT_TOML" --json) \
            </dev/null 2>/dev/null 8>&- \
            | timeout 130 python3 -I -c '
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

# The checks of step 5, for a run and for status alike. What the bot names
# must be a version of the bot, in a folder inside the bot's own, under that
# version's name; the workspace that the bot names, and the folder that its
# path leads to, must be absolute paths of letters, digits and . _ / + - only
# (a newline in one would make a line of update-data's that the run takes for
# its last). Root only resolves the path (it opens nothing there). Succeed, and
# set auto_folder to that folder; else fail, and set auto_named_why to what is
# wrong, in fixed words and the version's name where it has the form of one.
auto_named_folder() {
    local folder bot plain='^/[A-Za-z0-9._/+-]+$'
    auto_folder=""
    if ! data_is_bot_version "$auto_name"; then
        auto_named_why="The bot's last version has no name of the form of a version."
        return 1
    fi
    if ! [[ $auto_workspace =~ $plain ]]; then
        auto_named_why="The bot's workspace of $auto_name is not an absolute path of letters, digits and . _ / + - only."
        return 1
    fi
    if ! folder=$(realpath -e -- "$auto_workspace/upload/$auto_name" 2>/dev/null) \
        || ! bot=$(realpath -e -- "$NZGD_MAP_BOT_FOLDER" 2>/dev/null) \
        || ! [[ $folder =~ $plain ]] \
        || [[ $folder != "$bot"/* || $(basename -- "$folder") != "$auto_name" ]]; then
        auto_named_why="The folder of $auto_name is not there, not in the bot's folder under its own name, or its path has other characters than letters, digits and . _ / + -."
        return 1
    fi
    auto_folder=$folder
}

# Step 5. What does not pass the checks above does not pass by itself: the run
# stops. update-data reads the folder with the group's rights.
auto_check_named() {
    auto_named_folder && return 0
    echo "$auto_named_why" >&2
    if data_is_bot_version "$auto_name"; then
        auto_stop named "$auto_name"
    fi
    auto_stop named
}

# Steps 4 to 6. Whether the bot's last version is one to put on. A version
# is acted on once (seen): after a person went back by hand, or put other data
# on, the site is left alone until the bot's next version.
auto_decide() {
    local seen
    [[ $auto_bot == version ]] || auto_end "done: the bot has no version yet" 0
    # A rehearsal may take a version that was dealt with: seen is not asked.
    if (( ! auto_rehearse )); then
        seen=$(auto_read_version seen)
        if [[ -n $seen && $auto_name == "$seen" ]]; then
            auto_end "done: nothing new; the bot's last version is $auto_name" 0
        fi
    fi
    auto_check_named
    if [[ $auto_name == "$auto_served" ]]; then
        if (( auto_rehearse )); then
            auto_end "refused: the site serves $auto_name already; go back first (update-data --back), then rehearse"
        fi
        auto_write seen "$auto_name"
        auto_end "done: the site serves $auto_name already" 0
    fi
    # Only the dates at the start of two names of the bot are compared: data
    # named for its build is always replaced, and so is a version of the day.
    # A rehearsal goes to the version all the same, and never writes seen.
    if (( ! auto_rehearse )) && data_is_bot_version "$auto_served" \
        && [[ ${auto_name:0:10} < ${auto_served:0:10} ]]; then
        auto_write seen "$auto_name"
        auto_end "done: $auto_name is older than $auto_served; left alone" 0
    fi
}

# Steps 7 and 8. trying names the version while update-data works, so that a
# run that is cut short is seen by the next. update-data's lines go on to the
# journal as they come; of them only the last is kept, in this run alone, to
# tell what happened: it is never written to a file, nor told.
auto_put_on() {
    local line last="" status=0 rehearsal=()
    if (( auto_rehearse )); then
        rehearsal=(--rehearse-failure)
    fi
    auto_changed=1
    # Where trying cannot be written, nothing was changed.
    auto_write trying "$auto_name" || { auto_changed=0; return 1; }
    echo "Putting $auto_name on the site with update-data."
    while IFS= read -r line || [[ -n $line ]]; do
        printf '%s\n' "$line"
        last=$line
    done < <("$auto_release/update-data.sh" --read-group "$NZGD_MAP_BOT_GROUP" \
        "${rehearsal[@]}" "$auto_folder" </dev/null 2>&1)
    wait "$!" || status=$?

    if (( status == 0 )) && [[ $last == done:* ]]; then
        auto_ignore_signals
        auto_write seen "$auto_name"
        rm -f -- "$auto_state/trying"
        auto_tell done "$auto_name" "$auto_served"
        auto_end "done: the site serves $auto_name; before it served $(auto_shown "$auto_served")" 0
    fi
    if (( status == 75 )); then  # "not now": nothing was changed
        rm -f -- "$auto_state/trying"
        auto_nothing_this_hour "another command held the data"
    fi
    if (( auto_rehearse )) && [[ $last == "failed: a rehearsal:"* ]]; then
        auto_rehearsed=1
    fi
    # update-data took its own "before" only once it held the data's lock,
    # which can be later than step 3: what data/current names now is the data
    # that it left the site on, or put it back on.
    auto_current
    # Where that is the new version, update-data was killed after the switch,
    # or could not put the links back, whatever its last line says. Where the
    # site is up on it, what was left half done is not known, as after a kill.
    # Where it is not, the site may be down; the data before is then what
    # data/previous names (the switch made it so), and is not served either.
    if [[ $auto_served == "$auto_name" ]]; then
        if data_serves "$auto_before" 20 >/dev/null; then
            auto_stop cut "$auto_name"
        fi
        auto_served=$(auto_previous)
        auto_stop down "$auto_name"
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

# ------------------------------------------------------------ slack-address

# Set the Slack address: one line, read without being shown (from the terminal
# where standard input is one, else from standard input). It is checked, and
# written to secret/slack_webhook under a temporary name that is renamed (the
# folder root's, 700; the file root's, 600). It is in no output, no argument of
# a command and no variable that is exported. After a refusal nothing is changed.
auto_slack_address() {
    local address="" folder=$data_base/secret
    if [[ -t 0 ]]; then
        printf 'The Slack address (it is not shown): ' >&2
    fi
    IFS= read -rs address || true
    if [[ -t 0 ]]; then
        echo >&2
    fi
    if ! [[ $address =~ $auto_address_form ]]; then
        auto_end "refused: that is not the address of a Slack incoming webhook; nothing was changed"
    fi
    unset BASH_REMATCH
    install -d -o root -g root -m 700 -- "$folder"
    auto_temp=$(mktemp -- "$folder/.slack_webhook.XXXXXXXX")
    printf '%s\n' "$address" >"$auto_temp"
    address=""
    chmod 600 -- "$auto_temp"
    chown -- root:root "$auto_temp"
    mv -T -- "$auto_temp" "$folder/slack_webhook"
    auto_temp=""
    auto_end "done: the Slack address is set; its value is not printed" 0
}

# ------------------------------------------------------------ slack-mention

# Set the people whom the messages that need a person name: their Slack member
# ids (no secret: they are arguments), in place of those named before. Where
# the Slack address is usable, a test message that names them is posted first,
# at once (never through untold); where Slack does not take it, nothing is
# changed. The file is written as that of the address is: under a temporary
# name that is renamed (the folder root's, 700; the file root's, 600). With
# --none (auto_option), nobody is named. What was typed is never printed back:
# an argument of another form is refused in fixed words. A folder in the place
# of the file is refused first: neither the renaming nor rm would replace it,
# and the test message would be posted for nothing.
auto_slack_mention() {  # ID... (or --none)
    local folder=$data_base/secret id ids=() known count status=0
    if [[ -d $folder/slack_mention && ! -L $folder/slack_mention ]]; then
        auto_end "refused: secret/slack_mention is a folder; remove it by hand; nothing was changed"
    fi
    if [[ $auto_option == --none ]]; then
        rm -f -- "$folder/slack_mention"
        auto_end "done: nobody is named in the messages now" 0
    fi
    for id in "$@"; do
        [[ $id != -* ]] || auto_end "$auto_usage"
    done
    for id in "$@"; do
        [[ $id =~ $auto_member_form ]] \
            || auto_end "refused: a Slack member id begins with U or W, and has capital letters and digits only; nothing was changed"
    done
    # The same id twice counts once; the first place is kept.
    for id in "$@"; do
        for known in "${ids[@]}"; do
            [[ $known != "$id" ]] || continue 2
        done
        ids+=("$id")
    done
    count=${#ids[@]}
    (( count <= 10 )) || auto_end "refused: at most 10 people can be named; nothing was changed"
    auto_post "$(auto_message mention_test "${ids[@]}")" || status=$?
    if (( status == 1 )); then
        echo "Slack said: $auto_why"
        auto_end "refused: Slack did not take the test message; nothing was changed"
    fi
    install -d -o root -g root -m 700 -- "$folder"
    auto_temp=$(mktemp -- "$folder/.slack_mention.XXXXXXXX")
    printf '%s\n' "${ids[@]}" >"$auto_temp"
    chmod 600 -- "$auto_temp"
    chown -- root:root "$auto_temp"
    mv -T -- "$auto_temp" "$folder/slack_mention"
    auto_temp=""
    if (( status == 0 )); then
        auto_end "done: the people to name are set ($count); a test message that names them is in Slack" 0
    fi
    auto_end "done: the people to name are set ($count); no test message was sent, for there is no usable Slack address" 0
}

# --------------------------------------------------------- the commands

# The first line of the note STOPPED that begins NAME=, without that start.
auto_note_field() {  # NAME
    local line
    while IFS= read -r line || [[ -n $line ]]; do
        if [[ $line == "$1="* ]]; then
            printf '%s\n' "${line#*=}"
            return 0
        fi
    done <"$auto_state/STOPPED"
}

# Set auto_run_at and auto_run_ended from last-run: when the last run ended,
# and the first word of its last line. Words stand in the place of a value of
# another form. Fail where there is no such file.
auto_read_last_run() {
    local line
    auto_run_at="a time that is not known"
    auto_run_ended="in a way that is not known"
    [[ -f $auto_state/last-run ]] || return 1
    while IFS= read -r line || [[ -n $line ]]; do
        if [[ $line == at=* && ${line#at=} =~ $auto_time_form ]]; then
            auto_run_at=${line#at=}
        elif [[ $line =~ ^ended=(done|refused|failed)$ ]]; then
            auto_run_ended=${BASH_REMATCH[1]}
        fi
    done <"$auto_state/last-run"
}

# Say LINE, and keep the first line that was said: status ends with it.
auto_say() {  # LINE
    [[ -n $auto_first ]] || auto_first=$1
    printf '%s\n' "$1"
}

# status: what is, in a few lines. It changes nothing: it takes no lock, writes
# no file (not the state folder, where that is not there), posts nothing, and
# asks the bot as a run does but counts no hour. Where a thing cannot be read
# it says so. What it prints of a file is checked for its form first.
auto_status() {
    local words version go_on waiting=() served bot rehearsal=""
    if [[ ! -e $auto_timer_unit ]]; then
        auto_say "Automatic updates: not installed"
    elif systemctl is-enabled --quiet "$auto_timer" 2>/dev/null; then
        auto_say "Automatic updates: on"
    else
        auto_say "Automatic updates: off"
    fi
    # Whether the hourly run is alive: the timer may be on, and no run end.
    # Every run that held the lock is noted, one given by hand too.
    if auto_read_last_run; then
        auto_say "Last run: $auto_run_at, ended $auto_run_ended"
    else
        auto_say "Last run: none yet"
    fi

    if [[ -e $auto_state/STOPPED ]]; then
        words=$(auto_stop_words "$(auto_note_field kind)")
        [[ -n $words ]] || words="a kind of stop that is not known"
        version=$(auto_note_field version)
        if auto_is_name "$version"; then
            version="version $version"
        else
            version="no version named"
        fi
        go_on=$(auto_note_field go_on)
        [[ $go_on =~ ^sudo\ /[A-Za-z0-9._/+-]+\ resume$ ]] \
            || go_on="sudo $data_base/auto-update resume"
        [[ $(auto_note_field rehearsal) != yes ]] || rehearsal=" (a rehearsal)"
        auto_say "Stopped: since $(auto_stopped_at), $words, $version$rehearsal; to go on: $go_on"
    else
        auto_say "Stopped: no"
    fi

    auto_current
    if [[ -z $auto_before ]]; then
        served="nothing (data/current is not there)"
    else
        served=$(auto_shown "$(basename -- "$auto_before")")
    fi
    auto_say "The site serves: $served"

    bot="could not be read"
    if auto_settings_usable; then
        auto_ask_bot quiet
        case $auto_bot in
            none) bot="none yet" ;;
            version) bot=$(auto_shown "$auto_name") ;;
        esac
    fi
    auto_say "The bot's last version: $bot"
    # The folder that a run would give update-data, checked as a run checks it.
    if [[ $auto_bot == version ]]; then
        if auto_named_folder; then
            auto_say "The folder of that version: $auto_folder"
        else
            auto_say "The folder of that version: cannot be used"
        fi
    fi

    version=$(auto_read_version seen)
    auto_say "Dealt with: ${version:-none}"

    auto_address_check || true
    auto_say "Slack address: ${auto_address_word}"

    # The ids only where the file is usable: nothing else of it is printed.
    auto_named
    case $auto_people in
        usable) auto_say "Named in Slack: ${auto_people_ids[*]}" ;;
        none) auto_say "Named in Slack: nobody" ;;
        *) auto_say "Named in Slack: not usable" ;;
    esac

    if [[ -s $auto_state/untold ]]; then
        mapfile -t waiting <"$auto_state/untold"
    fi
    auto_say "Messages waiting for Slack: ${#waiting[@]}"

    auto_read_hours
    if (( auto_hours > 0 )); then
        auto_say "Hours in a row without work: $auto_hours (${auto_hours_reason:-a reason that is not known})"
    fi
    auto_end "done: $auto_first" 0
}

# Succeed where the timer's unit is installed.
auto_timer_installed() {
    [[ -e $auto_timer_unit ]]
}

# on: switch the timer on, but only after a test message that Slack took: a
# stop that nobody hears of is what the team must not have. The message is
# posted at once (never through untold, which a later run would send again).
auto_on() {
    local status=0
    auto_timer_installed \
        || auto_end "refused: the timer is not installed; install a release that has it"
    auto_post "$(auto_message switched_on)" || status=$?
    if (( status == 2 )); then
        auto_end "refused: set the Slack address first: sudo $data_base/auto-update slack-address"
    elif (( status != 0 )); then
        echo "Slack said: $auto_why"
        auto_end "refused: Slack did not take the test message; automatic updates stay off"
    fi
    auto_changed=1
    systemctl enable --now "$auto_timer"
    auto_end "done: automatic updates are on; the next look is within the hour" 0
}

# off: switch the timer off, and tell the team once. The message is kept
# nowhere where Slack does not take it: a run that is off has no later to send.
auto_off() {
    auto_timer_installed \
        || auto_end "refused: the timer is not installed; there is nothing to switch off"
    auto_changed=1
    systemctl disable --now "$auto_timer"
    if ! auto_post "$(auto_message switched_off)"; then
        echo "The team was not told: $auto_why"
    fi
    auto_end "done: automatic updates are off" 0
}

# resume [--skip]: go on after a stop, once a person has looked. It takes the
# lock of the runs, so that it never changes the files under a run. The order
# is such that a kill leaves a state that the person mends by giving the
# command again: seen first (with --skip), then trying, and STOPPED last.
auto_resume() {
    local version
    auto_lock "refused: a run works now; give the command again when it has ended" 1
    [[ -e $auto_state/STOPPED ]] || auto_end "refused: automatic updates are not stopped"
    version=$(auto_note_field version)
    auto_is_name "$version" || version=""
    if [[ $auto_option == --skip && -z $version ]]; then
        auto_end "refused: the note names no version to skip"
    fi
    auto_changed=1
    if [[ $auto_option == --skip ]]; then
        auto_write seen "$version"
    fi
    rm -f -- "$auto_state/trying"
    rm -f -- "$auto_state/STOPPED"
    if [[ $auto_option == --skip ]]; then
        auto_end "done: automatic updates go on; $version is left out, and the next version is awaited" 0
    elif [[ -n $version && $(auto_read_version seen) == "$version" ]]; then
        auto_end "done: automatic updates go on; $version was dealt with before, and the next version is awaited" 0
    elif [[ -n $version ]]; then
        auto_end "done: automatic updates go on; $version is tried again at the next look" 0
    fi
    auto_end "done: automatic updates go on; the bot's last version is looked at again at the next look" 0
}

# ---------------------------------------------------------------- the run

# A run: steps 0 to 8, in order. Each run ends in one of them.
auto_run() {
    auto_lock
    auto_post_all || true
    auto_check_trying
    auto_check_stopped
    auto_look
    auto_decide
    auto_put_on
}

[[ $(id -u) == 0 && $(hostname -s) == mantle ]] || auto_end "refused: run this with sudo on Mantle"
auto_command=${1:-}
case "$#:$auto_command:${2:-}" in
    1:run: | 1:status: | 1:on: | 1:off: | 1:resume: | 1:slack-address:) ;;
    2:run:--rehearse-failure)
        auto_rehearse=1 ;;
    2:resume:--skip) auto_option=--skip ;;
    2:slack-mention:--none) auto_option=--none ;;
    # ID [ID ...]: at least one; auto_slack_mention checks each. Each * takes
    # colons too ("run :slack-mention:" matches), so the command is checked.
    *:slack-mention:*)
        [[ $auto_command == slack-mention ]] && (( $# > 1 )) || auto_end "$auto_usage" ;;
    *) auto_end "$auto_usage" ;;
esac

auto_environment
data_base=$NZGD_MAP_BASE
# These two need no settings of the bot, and take no lock.
case $auto_command in
    slack-address) auto_slack_address ;;
    slack-mention) auto_slack_mention "${@:2}" ;;
esac
# status says what it can where the settings of the bot are not there.
[[ $auto_command == status ]] || auto_settings
data_image=$NZGD_MAP_IMAGE_ID
data_docker=(sudo -u nzgd_map /usr/bin/docker --host unix:///run/user/1010/docker.sock)
source "$auto_release/data-lib.sh"
auto_state=$data_base/auto-update-state

case $auto_command in
    status) auto_status ;;
    on) auto_on ;;
    off) auto_off ;;
    resume) auto_resume ;;
    run) auto_run ;;
esac
# Each command ends the script in its own function (auto_end, or a stop). One
# that came back here is a fault of this script: it ends as a step that
# failed, never as another command.
echo "auto-update.sh: the command $auto_command came back without its last line." >&2
exit 70
