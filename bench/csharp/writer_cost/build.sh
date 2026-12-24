#!/usr/bin/env bash
# Build both sides with the SDK pinned at the repository root.
set -euo pipefail
cd "$(dirname "$0")/../../.."
dest=${1:?supply an unused directory for the matched builds}
mkdir "$dest"
build() {
    local rev=$1 dir="$dest/$2"
    mkdir "$dir"
    git archive "$rev" global.json src/csharp comparison/boundary/csharp | tar -x -C "$dir"
    cmp global.json "$dir/global.json"
    dotnet build "$dir/comparison/boundary/csharp" -c Release --disable-build-servers -p:UseSharedCompilation=false
    cp "$dir"/comparison/boundary/csharp/bin/Release/net11.0/{Store.dll,Store.deps.json,Store.runtimeconfig.json,Http11.dll} "$dir/"
}
build 5f8e1da31c15d0f055c7e98c3e7b77e3dc6c1bf9 before
build e479c1f54ea624bd126131232909fa6ba073b87d after
mkdir "$dest/bridge"
cp "$dest"/before/Store.* "$dest"/after/Http11.dll "$dest/bridge/"

# Reuse the validated stream and counters from one fixed revision for both builds.
for variant in before after; do
    dir="$dest/$variant"
    git archive 060183a621bf30bb1b5d91dae0c8d6a561977b5b bench/csharp/{Program.cs,AllocationProbe.csproj} | tar -x -C "$dir"
    python - "$dir" <<'PY'
from pathlib import Path
import sys

root = Path(sys.argv[1])
probe = root / "bench/csharp/Program.cs"
source = probe.read_text()
source = source[:source.index("if (args")] + source[source.index("// Exercise"):]
a = source.index('("links"')
b = source.index(" })", a)
source = source[:a] + '("links", 0, 0, 8192)' + source[b:]
# Insert only the response construction from the /control/links route.
store = (root / "comparison/boundary/csharp/Program.cs").read_text()
a = store.index("var response =", store.index('Target: "/control/links"'))
b = store.index("response.Headers.Add", a)
probe.write_text(source[:source.index("var response =")] + store[a:b] + source[source.index("response.Headers.Add"):])
PY
    dotnet build "$dir/bench/csharp" -c Release --disable-build-servers -p:UseSharedCompilation=false
    cmp "$dir"/{,bench/csharp/bin/Release/net11.0/}Http11.dll
    cp "$dir"/bench/csharp/bin/Release/net11.0/AllocationProbe.{dll,deps.json,runtimeconfig.json} "$dir/"
done
cp "$dest"/before/AllocationProbe.* "$dest/bridge/"
