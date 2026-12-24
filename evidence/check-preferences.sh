#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
source env.sh
dir=$(mktemp -d "$root/scratch/preferences.XXXXXX")
lean lean/Preferences.lean
control() {
    sed "$1" lean/Preferences.lean > "$dir/Preferences.lean"
    if lean "$dir/Preferences.lean" > "$dir/log" 2>&1; then
        echo "Mutation passed unexpectedly" >&2
        exit 1
    fi
    grep -q "Preferences.$2.*sorryAx" "$dir/log" || { cat "$dir/log"; exit 1; }
    echo "Lean detected $3"
}
control 's/ds.length ≤ 3 \&\&/ds.length ≤ 4 \&\&/' exact 'a fourth fractional digit'
control 's/then 48 else 57/then 57 else 57/' exact 'a nonzero fraction above one'
control 's/| none, _ | _, .malformed => none/| none, _ => none\n  | s, .malformed => s/' next 'ignoring malformed offers'
