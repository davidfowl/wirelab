#!/usr/bin/env bash
# Keep all app, reader, and dump artifacts in the private work directory.
set -euo pipefail
umask 077
work=$(realpath "${1:?pass a private work directory}")
here=$(dirname "$0")
pin=457facb3eee1e527a1d68fffef58664fe2161048
app=comparison/boundary/csharp
python -B -m bench.deployment.smallest.client "$work/load"
for arm in base args; do
    out="$work/$arm"
    mkdir -p "$out/tree"
    git archive "$pin" global.json Directory.Build.props src/csharp "$app" | tar -xC "$out/tree"
    if [[ $arm == args ]]; then
        (cd "$out/tree" && git apply -) < "$here/args.patch"
    fi
    ln "$work/load" "$out/load"
    publish=(dotnet publish "$out/tree/$app" -c Release --disable-build-servers)
    "${publish[@]}" -o "$out/jit-stock"
    (cd "$out/tree" && git apply -) < "$here/../counters.patch"
    "${publish[@]}" -o "$out/jit-probe"
    cmp "$out"/jit-{stock,probe}/Http11.dll
    ln -s "$work/reader" "$out/reader"
done
mkdir "$work/tool"
cp "$here"/../Reader/{Reader.csproj,Program.cs,Buffers.cs} "$here"/../accepts/Accepts.cs "$here"/Idle.cs "$work/tool/"
# Use the same allowlisted continuation decoder in this snapshot, returning
# its rows to the map reader instead of writing a second JSON document.
sed -e 's/static void Read/static object Read/' -e 's/Console.WriteLine(JsonSerializer.Serialize(counts));/return counts;/' \
    "$here/../../heap/Reader/Continuations.cs" > "$work/tool/Continuations.cs"
sed -i 's/buffers = Buffers.Count(heap)/buffers = Buffers.Count(heap), accepts = Accepts.Count(heap), idle = Idle.Count(heap), frames = Continuations.Read(runtime, data)/' "$work/tool/Program.cs"
dotnet build "$work/tool" -c Release --disable-build-servers -o "$work/reader"
