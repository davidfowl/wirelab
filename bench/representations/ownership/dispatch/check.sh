#!/usr/bin/env bash
# Run checks against each trial library, without replacing any shipping files.
set -euo pipefail
out=$(realpath "$1")
dotnet build tests/library/csharp -c Release -p:UseSharedCompilation=false -o "$out/checks"
dotnet build bench/representations/ownership/Hold.csproj -c Release -p:UseSharedCompilation=false -o "$out/hold"
for version in before after reuse; do
    echo "$version"
    for target in hold checks; do
        cp "$out/$version/csharp/Http11.dll" "$out/$target/"
    done
    mode=direct
    if [[ "$version" == before ]]; then mode=before; fi
    dotnet "$out/hold/Hold.dll" "$mode"
    for check in field-names body-budget body-lifetime write-lifetime request-deadline response-deadline async-response; do
        dotnet "$out/checks/Checks.dll" "$check"
    done
done
dotnet build bench/representations/ownership/dispatch/Authority.csproj -c Release -p:UseSharedCompilation=false -o "$out/authority"
for version in before after reuse; do
    cp "$out/$version/csharp/Http11.dll" "$out/authority/"
    dotnet "$out/authority/Authority.dll"
done
