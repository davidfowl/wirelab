#!/usr/bin/env bash
# Run against libraries from run.py without changing the reference checkout.
set -euo pipefail
root=$(realpath "$1")
dotnet build tests/library/csharp -c Release -p:UseSharedCompilation=false -o "$root/checks"
check() {
    local build=$1
    shift
    cp "$root/$build/Http11.dll" "$root/checks/"
    for name in "$@"; do
        echo "$build $name"
        dotnet "$root/checks/Checks.dll" "$name"
    done
}
check before client --source-probe pipeline field-names early-hints close-delimited body-budget body-lifetime write-lifetime response-deadline
check upload client --source-probe
check direct field-names body-budget body-lifetime write-lifetime response-deadline
check borrow field-names body-budget body-lifetime write-lifetime response-deadline
for candidate in status transfer both; do
    check "$candidate" client pipeline field-names early-hints close-delimited
done
dotnet build bench/representations/ownership/Hold.csproj -c Release -p:UseSharedCompilation=false -o "$root/hold"
for candidate in before borrow direct; do
    cp "$root/$candidate/Http11.dll" "$root/hold/"
    echo "$candidate"
    dotnet "$root/hold/Hold.dll" "$candidate"
done
