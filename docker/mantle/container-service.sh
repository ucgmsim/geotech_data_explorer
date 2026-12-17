#!/usr/bin/env bash
# Invoked by nzgd_map.service as the existing nzgd_map account.
set -euo pipefail
service_release=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
source "$service_release/deployment.env"
service_base=${NZGD_MAP_BASE:-}
[[ -n "$service_base" ]] || { echo "NZGD_MAP_BASE is empty in $service_release/deployment.env." >&2; exit 1; }
service_name=nzgd_map.service
service_label=org.quakecore.nzgd-map.service
service_docker=(docker --host unix:///run/user/1010/docker.sock)

# The folder that data/current names now. A container keeps the folder it was
# given, even if the link is switched later; the next start takes the new one.
data_folder() {
    realpath -e -- "$service_base/data/current" 2>/dev/null && [[ -d "$service_base/data/current" ]]
}

wait_for_docker() {
    local deadline=$((SECONDS + 90))
    until timeout 5 "${service_docker[@]}" info --format '{{.ServerVersion}}' >/dev/null 2>&1; do
        (( SECONDS < deadline )) || { echo "Rootless Docker is not ready." >&2; return 1; }
        sleep 2
    done
}

owned_container() {
    local label
    if ! label=$("${service_docker[@]}" container inspect --format "{{index .Config.Labels \"$service_label\"}}" "$service_name" 2>/dev/null); then
        return 1
    fi
    [[ "$label" == "$service_name" ]] || {
        echo "Container name $service_name is occupied by a container without this service's label." >&2
        return 2
    }
}

cleanup_container() {
    local status=0
    owned_container || status=$?
    case "$status" in
        0) "${service_docker[@]}" container rm --force "$service_name" ;;
        1) return 0 ;;
        *) return "$status" ;;
    esac
}

# Succeed where the docker run that systemd started (MAINPID, given to
# ExecStartPost) has ended. Only "No such process" says so: a process of
# another account answers "not permitted", and is not taken for gone.
main_process_ended() {
    local answer
    [[ -n "${MAINPID:-}" ]] || return 1
    answer=$(LC_ALL=C; kill -0 "$MAINPID" 2>&1) && return 1
    [[ "$answer" == *"No such process"* ]]
}

case "${1:-}" in
    prepare)
        data_folder >/dev/null || { echo "The data folder that data/current names is missing." >&2; exit 1; }
        wait_for_docker
        [[ $("${service_docker[@]}" image inspect --format '{{.Id}}' "$NZGD_MAP_IMAGE_ID") == "$NZGD_MAP_IMAGE_ID" ]]
        cleanup_container
        ;;
    run)
        service_data=$(data_folder) || { echo "The data folder that data/current names is missing." >&2; exit 1; }
        exec "${service_docker[@]}" run --rm --pull never \
            --name "$service_name" --label "$service_label=$service_name" \
            --publish 7777:80 \
            --log-driver local --log-opt max-size=10m --log-opt max-file=3 \
            --env-file "$service_base/runtime/container.env" \
            --env GEOTECH_DATA_DIR=/data \
            --mount "type=bind,source=$service_data,target=/data,readonly" \
            --mount "type=bind,source=$service_base/data/$NZGD_MAP_STATIONS_NAME,target=/stations/geonet.ll,readonly" \
            --mount "type=bind,source=$service_release/config.py,target=/usr/local/var/geotech_data_explorer-instance/config.py,readonly" \
            "$NZGD_MAP_IMAGE_ID"
        ;;
    healthy)
        deadline=$((SECONDS + 120))
        while (( SECONDS < deadline )); do
            # Asked before the container is looked at, so that a healthy
            # answer that came in between is not lost.
            ended=no
            if main_process_ended; then ended=yes; fi
            state=$("${service_docker[@]}" container inspect --format '{{.State.Status}} {{.State.Health.Status}}' "$service_name" 2>/dev/null || true)
            case "$state" in
                'running healthy') echo "NZGD application and database checks passed."; exit 0 ;;
                'running unhealthy'|exited*|dead*) echo "NZGD container failed: $state" >&2; exit 1 ;;
            esac
            # The container runs with --rm: once the app has ended, it is gone.
            if [[ "$ended" == yes ]]; then
                echo "The app stopped while it was starting; its own lines above say why." >&2
                exit 1
            fi
            sleep 2
        done
        echo "NZGD container did not become healthy within 120 seconds." >&2
        exit 1
        ;;
    stop)
        status=0
        owned_container || status=$?
        case "$status" in
            0) "${service_docker[@]}" stop --time 30 "$service_name" ;;
            1) exit 0 ;;
            *) exit "$status" ;;
        esac
        ;;
    cleanup)
        cleanup_container
        ;;
    *) echo "Usage: $0 {prepare|run|healthy|stop|cleanup}" >&2; exit 2 ;;
esac
