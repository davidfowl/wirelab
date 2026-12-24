#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
source env.sh
work=$(mktemp -d "$root/scratch/chunk-stream.XXXXXX")
cd lean
export LEAN_PATH=$PWD
lean -o Chunks.olean Chunks.lean
lean -o Writes.olean Writes.lean
lean -o ChunkStream.olean ChunkStream.lean
for mutation in early suffix; do
    case "$mutation" in
        early) sed 's/else if n == 0 then .lastCR rev/else if n == 0 then .done rev []/' ChunkStream.lean > "$work/Changed.lean" ;;
        suffix) sed 's/=> .done rev (b :: rest)/=> .done rev rest/' ChunkStream.lean > "$work/Changed.lean" ;;
    esac
    if lean "$work/Changed.lean" > "$work/$mutation.log" 2>&1; then
        echo "Changed chunk decoder passed: $mutation" >&2
        exit 1
    fi
    grep -q 'ChunkStream.segmented.*sorryAx' "$work/$mutation.log" || { head -18 "$work/$mutation.log"; exit 1; }
    grep -q 'error: unsolved goals\|error: Type mismatch' "$work/$mutation.log"
    echo "Lean rejected the $mutation mutation of the incremental decoder"
done
