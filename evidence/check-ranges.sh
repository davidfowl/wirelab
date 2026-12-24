#!/usr/bin/env bash
set -eu
cd "$(dirname "$0")/.."
source env.sh
dir=$(mktemp -d "$root/scratch/range.XXXXXX")
export LEAN_PATH="$dir"
lean -o "$dir/ByteRanges.olean" lean/ByteRanges.lean
lean lean/DecimalOrder.lean
lean lean/ReturnedRange.lean
sed 's/min n (min n b + 1)/min n b/' lean/ByteRanges.lean > "$dir/Exclusive.lean"
if lean "$dir/Exclusive.lean" > "$dir/result" 2>&1; then
  echo "Exclusive last byte passed" >&2
  exit 1
fi
grep -q 'ByteRanges.membership.*sorryAx' "$dir/result"
echo 'Lean rejected omission of the inclusive last byte'
sed 's/↔ n ≠ 0 ∧ satisfiable/↔ satisfiable/' lean/ByteRanges.lean > "$dir/Empty.lean"
if lean "$dir/Empty.lean" > "$dir/result" 2>&1; then
  echo "Empty resource equivalence passed" >&2
  exit 1
fi
grep -q 'ByteRanges.nonempty.*sorryAx' "$dir/result"
echo 'Lean rejected equating satisfiability with a nonempty slice for empty representations'
sed 's/if x.length == y.length then lexLess x y else decide (x.length < y.length)/decide (min 3 (number 0 x) < min 3 (number 0 y))/' lean/DecimalOrder.lean > "$dir/Clipped.lean"
if lean "$dir/Clipped.lean" > "$dir/result" 2>&1; then
  echo "Clipped ordering passed" >&2
  exit 1
fi
grep -q 'ByteRanges.reversedExact.*sorryAx' "$dir/result"
grep -q "ByteRanges.ninetyNine.*sorryAx" "$dir/result"
echo 'Lean rejected comparison after clipping to three octets'
sed 's/size = last-first+1/size = last-first/' lean/ReturnedRange.lean > "$dir/Short.lean"
if lean "$dir/Short.lean" > "$dir/result" 2>&1; then
  echo "Accepting a short 206 passed" >&2
  exit 1
fi
grep -q 'ByteRanges.delivered.*sorryAx' "$dir/result"
echo 'Lean rejected delivery with one missing octet'
lean -o "$dir/RangeBudget.olean" lean/RangeBudget.lean
lean lean/RangeMerge.lean
sed 's/+ 63 ∧ t.1 ≤ s.2 + 63/+ 64 ∧ t.1 ≤ s.2 + 64/' lean/RangeMerge.lean > "$dir/Wider.lean"
if lean "$dir/Wider.lean" > "$dir/result" 2>&1; then
  echo "Wider range gap passed" >&2
  exit 1
fi
grep -q 'RangeMerge.exactGap.*sorryAx' "$dir/result"
echo 'Lean rejected allowing a 64-octet gap'
