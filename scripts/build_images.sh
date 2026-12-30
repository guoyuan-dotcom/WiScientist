#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

base=${WI_CODEX_BASE:-docker/sandbox-templates:codex}
for tool in docker sbx; do
    command -v "$tool" >/dev/null || { echo "Missing executable: $tool" >&2; exit 1; }
done
for target in evidence codex; do
    docker build --platform linux/amd64 --load --build-arg "CODEX_BASE=$base" \
        --target "$target" -t "wiscientist-$target:local" \
        -f docker/Dockerfile requirements
done

# sbx keeps templates separately from the local Docker image store.
umask 077
stage=$(mktemp -d "${TMPDIR:-/tmp}/wi-template.XXXXXXXX")
trap 'rm -f -- "$stage/codex.tar"; rmdir -- "$stage"' EXIT
docker image save --output "$stage/codex.tar" wiscientist-codex:local
sbx template load "$stage/codex.tar"
