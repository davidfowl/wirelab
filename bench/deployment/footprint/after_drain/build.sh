#!/usr/bin/env bash
# Modify the comparison app in a disposable export. Keep the public library intact.
set -euo pipefail
umask 077
work=$(realpath "${1:?fresh work directory}")
here=bench/deployment/footprint
mkdir "$work" "$work/tree" "$work/tool"
git archive 3623a4994743fb2afbbf3389222076139e9ce803 global.json Directory.Build.props \
    src/csharp comparison/boundary/csharp | tar -xC "$work/tree"
case ${2:?stock, clear or handoff} in
    stock) ;;
    clear) (cd "$work/tree" && git apply --unidiff-zero -) < "$here/after_drain/clear.patch" ;;
    handoff) (cd "$work/tree" && git apply -) < "$here/after_drain/handoff/direct.patch" ;;
    *) exit 2 ;;
esac
publish=(dotnet publish "$work/tree/comparison/boundary/csharp" -c Release --disable-build-servers "-p:PathMap=$work/tree=/wirelab")
"${publish[@]}" -o "$work/ordinary"
(cd "$work/tree" && git apply -) < "$here/counters.patch"
(cd "$work/tree" && git apply --unidiff-zero -) < "$here/after_drain/stop.patch"
"${publish[@]}" -o "$work/host"
cmp "$work"/{ordinary,host}/Http11.dll
cp "$here"/Reader/{Reader.csproj,Program.cs,Buffers.cs} "$here"/accepts/Accepts.cs \
   "$here"/after_drain/{Census,Previous}.cs "$work/tool/"
sed -i 's/buffers = Buffers.Count(heap)/buffers = Buffers.Count(heap), accepts = Accepts.Count(heap), census = Census.Count(heap), previous = Previous.Count(runtime, data)/' "$work/tool/Program.cs"
dotnet build "$work/tool" -c Release --disable-build-servers -o "$work/reader"
