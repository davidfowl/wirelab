#!/usr/bin/env bash
# Measure the C# store under three .NET settings. Blood and Rattle ignore them and serve as controls.
# Usage: bench/csharp/threadpool/run.sh <new folder>, from the repository root, with the three stores built.
set -euo pipefail
out=${1:?Pass a new folder}
mkdir "$out"
one() { python -m bench.library --trials 1 --lanes "$1" --warmup 512 --rounds 512 > "$out/$2-$1-$3.csv"; }
for round in 1 2 3 4 5 6 7 8; do
    case $((round % 3)) in
        0) order="default nospin inline" ;;
        1) order="nospin inline default" ;;
        2) order="inline default nospin" ;;
    esac
    for lanes in 1 4; do for setting in $order; do
        case $setting in
            default) one "$lanes" "$setting" "$round" ;;
            nospin) DOTNET_ThreadPool_UnfairSemaphoreSpinLimit=0 one "$lanes" "$setting" "$round" ;;
            inline) DOTNET_SYSTEM_NET_SOCKETS_INLINE_COMPLETIONS=1 one "$lanes" "$setting" "$round" ;;
        esac
    done; done
done
