#!/usr/bin/env bash
# Run after build.sh on Linux. Every project uses the modified library copy.
set -euo pipefail
ulimit -c 0
work=$(realpath "$1")
for arm in base four late; do
    tree="$work/$arm/tree"
    cp -r "$(dirname "$0")/Progress" "$tree/Progress"
    dotnet build "$tree/Progress" -c Release --disable-build-servers \
        -p:Library="$tree/src/csharp/Http11/Http11.csproj"
    app="$tree/Progress/bin/Release/net11.0/Progress.dll"
    if [[ $arm == late ]]; then
        if dotnet "$app" > "$work/late.log" 2>&1; then
            echo "missed late release" >&2
            exit 1
        fi
        grep -F 'first held 4/16 handlers' "$work/late.log"
    else
        cmp "$work/$arm/jit-stock/Http11.dll" "$(dirname "$app")/Http11.dll"
        dotnet "$app"
    fi
done

git archive 8cca392c tests/library/csharp tests/server/admission/startup \
    tests/server/shutdown/handover tests/library/activation/csharp | tar -xC "$work/four/tree"
cd "$work/four/tree"
for project in tests/library/csharp tests/server/admission/startup \
    tests/server/shutdown/handover tests/library/activation/csharp; do
    dotnet build "$project" -c Release --disable-build-servers
    cmp ../jit-stock/Http11.dll "$project/bin/Release/net11.0/Http11.dll"
done
for mode in listener-stop accept-retry; do
    dotnet run --no-build -c Release --project tests/library/csharp -- "$mode"
done
dotnet run --no-build -c Release --project tests/library/csharp -- watch portable
dotnet run --no-build -c Release --project tests/server/admission/startup
dotnet run --no-build -c Release --project tests/server/shutdown/handover
dotnet run --no-build -c Release --project tests/library/activation/csharp -- --check
# Last so a failed Linux thread-name check cannot hide the other probes.
dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll watch
