#!/usr/bin/env bash
# Run the lifetime assertion against the two exact socket libraries.
set -euo pipefail
ulimit -c 0
out=$(realpath "$1")
base=$(pwd)
test -f "$out/before/csharp/Http11.dll"
test -f "$out/after/csharp/Http11.dll"
work=$(mktemp -d "$out/check.XXXXXX")
mkdir -p "$work"/{tests/library,src}
cp global.json Directory.Build.props "$work/"
cp -r tests/library/csharp "$work/tests/library/"
cp -r src/csharp "$work/src/"
cd "$work"
git apply "$base/bench/representations/ownership/integration/identity.patch"
flags=(-c Release -p:AllowUnsafeBlocks=false -p:UseSharedCompilation=false)
dotnet build tests/library/csharp "${flags[@]}" -o checks
dotnet build "$base/bench/representations/ownership/dispatch/Authority.csproj" "${flags[@]}" -o authority
for version in before after; do
    for dest in authority checks; do
        cp "$out/$version/csharp/Http11.dll" "$dest/"
    done
    dotnet authority/Authority.dll
    if [[ "$version" == before ]]; then
        if dotnet checks/Checks.dll field-names >control.log 2>&1; then
            echo "The control unexpectedly passed." >&2
            exit 1
        fi
        grep -F 'Fixed echo did not retain the exact input slice' control.log
        continue
    fi
    for check in field-names span-checks body-budget body-lifetime write-lifetime request-deadline \
                 response-deadline async-response request-line chunk-line retirement; do
        dotnet checks/Checks.dll "$check"
    done
done
