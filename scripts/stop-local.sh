#!/usr/bin/env bash
set -euo pipefail

command -v docker >/dev/null 2>&1 || { printf '%s\n' 'Docker is required.' >&2; exit 1; }
docker info --format '{{.ServerVersion}}' >/dev/null

for name in swm-dashboard swm-collector-loop swm-collector swm-db; do
    if docker container inspect "$name" >/dev/null 2>&1; then
        if [[ "$(docker container inspect --format '{{.State.Running}}' "$name")" == true ]]; then
            docker stop "$name" >/dev/null
            printf 'Stopped %s.\n' "$name"
        fi
    fi
done

printf '%s\n' 'The swm-pgdata volume and forecast archive are preserved.'
