#!/usr/bin/env bash
set -euo pipefail
ulimit -c 0
work=$(realpath "$1")
for arm in base args; do
    tree="$work/$arm/tree"
    cp -r "$(dirname "$0")/../accepts/Progress" "$tree/Progress"
    dotnet build "$tree/Progress" -c Release --disable-build-servers \
        -p:Library="$tree/src/csharp/Http11/Http11.csproj"
    app="$tree/Progress/bin/Release/net11.0/Progress.dll"
    cmp "$work/$arm/jit-stock/Http11.dll" "$(dirname "$app")/Http11.dll"
    dotnet "$app"
    if dotnet "$app" --slots 4 > "$work/$arm/limited.log" 2>&1; then
        echo "missed reduced capacity" >&2
        exit 1
    fi
    grep -F 'first held 4/16 handlers' "$work/$arm/limited.log"
done
