#!/usr/bin/env bash
# Detached on the origin. Leave time for upload and collection before shutdown.
set -euo pipefail
umask 077
base=$(dirname "$PWD")
export RESULTS="$base/results"
mkdir "$RESULTS"
remaining=$(( $1 - $(date +%s) - 900 ))
(( remaining > 0 )) || exit 2
status=0
timeout --kill-after=30s "$remaining" bash scripts/azure/guest.sh > "$base/guest.log" 2>&1 || status=$?
mv "$base/guest.log" "$RESULTS/"
printf '%s %s %s %d\n' "$MODE" "$HARNESS" "$REVISION" "$status" > "$RESULTS/receipt"
tar -czf "$base/results.tgz" -C "$RESULTS" .
# Keep the short-lived write URL outside the archive and curl arguments.
printf 'url = "%s"\n' "$(cat "$base/upload-url")" |
  curl --config - --silent --fail --retry 4 --max-time 120 \
    -H 'x-ms-blob-type: BlockBlob' -H 'x-ms-version: 2023-11-03' --upload-file "$base/results.tgz"
exit "$status"
