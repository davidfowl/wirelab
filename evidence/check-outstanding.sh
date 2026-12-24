#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
source env.sh
lean lean/Outstanding.lean
dir=$(mktemp -d "$root/scratch/outstanding.XXXXXX")
sed 's/| .info => run queue es/| .info => ⟨[x],xs,true⟩/' lean/Outstanding.lean > "$dir/Changed.lean"
if lean "$dir/Changed.lean" > "$dir/errors" 2>&1; then exit 1; fi
grep -q 'Outstanding.ordered.*sorryAx' "$dir/errors"
echo "Negative control passed: Lean rejected retiring the front request on a hint"
