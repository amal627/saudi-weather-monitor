#!/usr/bin/env bash
set -euo pipefail

instance="${SWM_INSTANCE:-swm}"
[[ "$instance" =~ ^[a-z][a-z0-9-]{0,30}$ ]] \
    || { printf '%s\n' 'SWM_INSTANCE must be a lowercase Docker name starting with a letter.' >&2; exit 1; }

command -v docker >/dev/null 2>&1 || { printf '%s\n' 'Docker is required.' >&2; exit 1; }
docker info --format '{{.ServerVersion}}' >/dev/null

for name in "$instance-dashboard" "$instance-collector-loop" "$instance-collector" "$instance-db"; do
    if docker container inspect "$name" >/dev/null 2>&1; then
        if [[ "$(docker container inspect --format '{{.State.Running}}' "$name")" == true ]]; then
            docker stop "$name" >/dev/null
            printf 'Stopped %s.\n' "$name"
        fi
    fi
done

printf 'The %s-pgdata volume and forecast archive are preserved.\n' "$instance"
