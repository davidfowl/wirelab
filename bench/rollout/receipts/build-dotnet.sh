#!/usr/bin/env bash
# An unchanged host over each public library. Build outside the working tree.
set -euo pipefail
cd "$(dirname "$0")/../../.."
out=$(realpath "${1:?pass a new output directory}")
mkdir -p "$out"
for rev in 5797e8e387f135c3e103f3155a1c16bc045fd0dd 059bf75cf636e9fc4b5702901adddc7bdfe4609b; do
    root="$out/${rev:0:8}"
    mkdir "$root"
    git archive "$rev" global.json src/csharp | tar -x -C "$root"
    mkdir -p "$root/bench/rollout/csharp"
    cp bench/rollout/csharp/{Program.cs,Probe.csproj} "$root/bench/rollout/csharp"
    (
        cd "$root"
        dotnet build bench/rollout/csharp -c Release --disable-build-servers -v:q \
            -p:UseAppHost=false -p:EnableSourceControlManagerQueries=false -p:EnableSourceLink=false \
            -p:SourceRevisionId="$rev" -p:PathMap="$root=/_/wirelab" -p:RestoreSources="$root"
        sha256sum bench/rollout/csharp/bin/Release/net11.0/{Probe,Http11}.dll
    )
done
