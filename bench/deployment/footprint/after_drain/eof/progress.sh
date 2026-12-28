#!/usr/bin/env bash
# Check the patch on the listener without any diagnostic fields or counters.
set -euo pipefail
umask 077
root=$(realpath "${1:?private output directory}")
d=bench/deployment/footprint
mkdir "$root/plain"
git archive 3e03dd071a9ee5994f7409831029ce1aef45504e global.json Directory.Build.props src/csharp \
    comparison/boundary/csharp "$d/accepts/Progress" | tar -xC "$root/plain"
(cd "$root/plain" && git apply -) < "$d/after_drain/eof/skip.patch"
dotnet build "$root/plain/$d/accepts/Progress" -c Release --disable-build-servers -o "$root/progress"
dotnet "$root/progress/Progress.dll"
dotnet publish "$root/plain/comparison/boundary/csharp" -c Release --disable-build-servers -o "$root/ordinary"
