#!/usr/bin/env bash
# Run from the repository root with an empty private working directory.
set -euo pipefail
umask 077
work=$(realpath "${1:?specify an empty work directory}")
here=$(dirname "$0")
app=comparison/boundary/csharp
mkdir "$work/tree"
git archive "${2:-77a253cb83787356426c857b00df6bbf90e9744f}" \
    src/csharp "$app" global.json Directory.Build.props | tar -xC "$work/tree"
python -B -m bench.deployment.smallest.client "$work/load"
dotnet build "$here/Reader" -c Release --disable-build-servers -o "$work/reader"
for mode in stock probe; do
    if [[ $mode == probe ]]; then
        (cd "$work/tree" && git apply -) < "$here/counters.patch"
    fi
    publish=(dotnet publish "$work/tree/$app" -c Release --disable-build-servers)
    "${publish[@]}" -o "$work/jit-$mode"
    "${publish[@]}" -o "$work/aot-$mode" -r linux-x64 --self-contained \
        -p:PublishAot=true -p:InvariantGlobalization=true -p:CppCompilerAndLinker=g++ \
        -p:ServerGarbageCollection=true
done

# Keep both input and output until connection teardown, preserving Dispose.
# Only the private negative control changes the library.
python - "$work/tree/src/csharp/Wire.cs" <<'PY'
from pathlib import Path
import sys
path = Path(sys.argv[1])
before = path.read_text()
release = "if (!ready.IsCompleted) ReleaseBuffers();"
if before.count(release) != 1:
    raise RuntimeError("review idle buffer return")
path.write_text(before.replace(release, "// control: keep leases while idle"))
PY
"${publish[@]}" -o "$work/jit-held-probe"
