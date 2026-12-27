#!/usr/bin/env bash
set -euo pipefail
umask 077
here=$(dirname "$0")
work=$(realpath "${1:?specify a new private directory}")
pin=8cca392c214fd14e0bfde80e9f510c9942ef6e50
app=comparison/boundary/csharp
pkg=bench.deployment.footprint.accepts
mkdir "$work/base" "$work/four" "$work/late"
python -B -m bench.deployment.smallest.client "$work/load"
for arm in base four late; do
    out="$work/$arm"
    mkdir "$out/tree"
    git archive "$pin" global.json Directory.Build.props src/csharp "$app" | tar -xC "$out/tree"
    server="$out/tree/src/csharp/Server.cs"
    case "$arm" in
        late) python -B -m "$pkg.limit" "$server" --late; continue ;;
        four) python -B -m "$pkg.limit" "$server" ;;
    esac
    ln "$work/load" "$out/load"
    publish=(dotnet publish "$out/tree/$app" -c Release --disable-build-servers)
    "${publish[@]}" -o "$out/jit-stock"
    (cd "$out/tree" && git apply -) < "$here/../counters.patch"
    "${publish[@]}" -o "$out/jit-probe"
    cmp "$out"/jit-{stock,probe}/Http11.dll
done

mkdir "$work/reader"
cp "$here/../Reader/"{Reader.csproj,Program.cs,Buffers.cs} "$here/Accepts.cs" "$work/reader/"
sed -i 's/buffers = Buffers.Count(heap)/buffers = Buffers.Count(heap), accepts = Accepts.Count(heap)/' "$work/reader/Program.cs"
dotnet build "$work/reader" -c Release --disable-build-servers -o "$work/diagnostic"
for arm in base four; do
    ln -s "$work/diagnostic" "$work/$arm/reader"
done
