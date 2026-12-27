#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
source env.sh
project=$PWD
dotnet build comparison/kestrel -c Release
python tools/cil.py
cd lean
export LEAN_PATH="$PWD"
lean -o Policy.olean Policy.lean
lean -o Selector.olean Selector.lean
lean Observed.lean
lean -o Codings.olean Codings.lean
lean -o CodingBytes.olean CodingBytes.lean
lean CodingIL.lean
lean -o DecimalBytes.olean DecimalBytes.lean
lean -o Decimal.olean Decimal.lean
lean -o Positional.olean Positional.lean
lean -o DigitBytes.olean DigitBytes.lean
lean Digit.lean
dotnet ../comparison/kestrel/bin/Release/net11.0/Wire.dll test-decoder
# Negative control: change the row stride only in a disposable proof input.
sed 's/31, 12, 90/31, 11, 90/' Observed.lean > "$root/scratch/Mutated.lean"
if lean "$root/scratch/Mutated.lean" > "$root/scratch/negative.log" 2>&1; then
    echo "Mutated CIL passed unexpectedly" >&2
    exit 1
fi
grep -q "tactic 'rfl' failed" "$root/scratch/negative.log"
echo "Negative control passed: Lean rejected the modified selector"

lean -o Cycle.olean Cycle.lean
lean -o QuotaBytes.olean QuotaBytes.lean
lean Quota.lean

# Recompile the changed C# and extract fresh instructions in isolation.
cd ..
tmp=$(mktemp -d "$root/scratch/quota.XXXXXX")
mkdir -p "$tmp/comparison/kestrel" "$tmp/lean"
cp comparison/kestrel/*.cs comparison/kestrel/Wire.csproj "$tmp/comparison/kestrel/"
cp tools/cil.py "$tmp/"
cp lean/{Quota.lean,Policy.olean,Cycle.olean} "$tmp/lean/"
cd "$tmp"
sed -i 's/used < 1000u/used < 1001u/' comparison/kestrel/Quota.cs
dotnet build comparison/kestrel -c Release
python cil.py
cd lean
export LEAN_PATH=$PWD
lean -o QuotaBytes.olean QuotaBytes.lean
if lean Quota.lean > negative.log 2>&1; then
    echo "Over-budget C# build passed unexpectedly" >&2
    exit 1
fi
line=$(grep -n '^theorem atLimit ' Quota.lean | cut -d: -f1)
grep -q "Quota.lean:$line:.*error: tactic 'rfl' failed" negative.log || { head -12 negative.log; exit 1; }
echo "Negative control passed: Lean rejected the recompiled C# 1,001-request quota"

# Deliberately forget an earlier chunked occurrence at the transition
# from finalChunk on a second chunk. Require a failure in transition itself.
cd "$project/lean"
mkdir "$tmp/coding"
cp {CodingIL.lean,Selector.olean,Codings.olean,Policy.olean} "$tmp/coding/"
sed 's/1, 2, 1, 2, 3, 4/1, 2, 1, 2, 3, 2/' CodingBytes.lean > "$tmp/coding/CodingBytes.lean"
cd "$tmp/coding"
export LEAN_PATH=$PWD
lean -o CodingBytes.olean CodingBytes.lean
if lean CodingIL.lean > negative.log 2>&1; then
    echo "Repeated chunked transition accepted unexpectedly" >&2
    exit 1
fi
grep -q "tactic 'rfl' failed" negative.log || { head -12 negative.log; exit 1; }
echo "Negative control passed: Lean rejected a table snapshot accepting repeated chunked"

cd "$project/lean"
mkdir "$tmp/decimal"
cp Decimal.lean "$tmp/decimal/"
sed 's/2, 31, 10, 217/2, 31, 9, 217/' DecimalBytes.lean > "$tmp/decimal/DecimalBytes.lean"
cd "$tmp/decimal"
export LEAN_PATH=$PWD
lean -o DecimalBytes.olean DecimalBytes.lean
if lean Decimal.lean > negative.log 2>&1; then
    echo "Wrong decimal multiplier passed unexpectedly" >&2
    exit 1
fi
line=$(grep -n '^    eval n d decimalCode .* := by' Decimal.lean | cut -d: -f1)
grep -q "Decimal.lean:$line:.*error: unsolved goals" negative.log || { head -12 negative.log; exit 1; }
echo "Negative control passed: Lean rejected decimal multiplication by nine"

cd "$project/lean"
mkdir "$tmp/digit"
cp Digit.lean "$tmp/digit/"
sed 's/89, 31, 10, 254/89, 31, 11, 254/' DigitBytes.lean > "$tmp/digit/DigitBytes.lean"
cd "$tmp/digit"
export LEAN_PATH="$PWD:$project/lean"
lean -o DigitBytes.olean DigitBytes.lean
if lean Digit.lean > negative.log 2>&1; then
    echo "Widened digit predicate passed unexpectedly" >&2
    exit 1
fi
line=$(grep -n '^theorem excludesColon' Digit.lean | cut -d: -f1)
grep -q "Digit.lean:$line:.*error: tactic 'rfl' failed" negative.log || { head -12 negative.log; exit 1; }
echo "Negative control passed: Lean rejected an eleventh decimal digit"
