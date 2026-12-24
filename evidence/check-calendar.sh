#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
source env.sh
dir=$(mktemp -d "$root/scratch/calendar.XXXXXX")
lean lean/Calendar.lean
sed 's/if d < len then some/if d ≤ len then some/' lean/Calendar.lean > "$dir/Calendar.lean"
if lean "$dir/Calendar.lean" > "$dir/result" 2>&1; then
    echo 'Month boundary mutation passed' >&2
    exit 1
fi
grep -q 'Calendar.inverse.*sorryAx' "$dir/result"
echo 'Lean rejected keeping day one of the next month in the previous month'
if [[ ${1:-} == compat ]]; then
    cp -r src/rattle/src "$dir/"
    cp src/rattle/compat_tests.rs "$dir/"
    sed -i 's/jan1(hi) - jan1(lo) == 366/lo % 4 == 0/' "$dir/src/date.rs"
    rustc --edition=2024 -A dead_code --test "$dir/compat_tests.rs" -o "$dir/changed"
    if "$dir/changed" --exact every_gregorian_day > "$dir/result" 2>&1; then
        echo 'Gregorian mutation passed' >&2
        exit 1
    fi
    grep -q 'Some((2100, 1, 29))' "$dir/result"
    grep -q 'Some((2100, 2, 1))' "$dir/result"
    echo 'Compatibility test detected an invented 29 February 2100'
fi
