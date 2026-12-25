#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../lean"
source ../env.sh
export LEAN_PATH=$PWD
tmp=$(mktemp -d "$root/scratch/metadata.XXXXXX")
lean Metadata.lean | tee "$tmp/checked"
if grep -q 'sorryAx' "$tmp/checked"; then exit 1; fi
sed 's/line.length + 4/line.length + 2/g' Metadata.lean > "$tmp/Changed.lean"
if lean "$tmp/Changed.lean" > "$tmp/log" 2>&1; then
    echo "Skipped delimiter accounting passed unexpectedly" >&2
    exit 1
fi
grep -q 'Metadata.exact.*sorryAx' "$tmp/log"
echo "Lean rejected charging only one CRLF per chunk"

# Forget the final blank line in the trailer section limit only.
sed 's/trailers.length + 2 ≤ sectionLimit/trailers.length ≤ sectionLimit/' Metadata.lean > "$tmp/Changed.lean"
if lean "$tmp/Changed.lean" > "$tmp/log" 2>&1; then
    echo "Missing final blank line passed unexpectedly" >&2
    exit 1
fi
grep -q 'Metadata.exactWithTrailers.*sorryAx' "$tmp/log"
echo "Lean rejected omitting the final CRLF from the trailer section limit"
