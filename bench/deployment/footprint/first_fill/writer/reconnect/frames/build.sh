#!/usr/bin/env bash
# Publish the three JIT hosts into a new, private working directory.
set -euo pipefail
umask 077
work=$(realpath "${1:?fresh private directory}")
module=bench.deployment.footprint.first_fill.writer.reconnect.frames
root=bench/deployment/footprint
pin=$(python -B -c "from $module.edit import PIN; print(PIN)")
for arm in stock idle caller; do
    mkdir "$work/$arm"
    tree="$work/$arm/tree"
    mkdir "$tree"
    git archive "$pin" global.json Directory.Build.props src/csharp comparison/boundary/csharp | tar -xC "$tree"
    python -B -m "$module.edit" "$tree" "$arm"
    (cd "$tree" && git apply -) < "$root/counters.patch"
    dotnet publish "$tree/comparison/boundary/csharp" -c Release --disable-build-servers -o "$work/$arm/host"
done

# The same DAC, runtime check and allowlisted frame decoder as the idle
# census. A split start line can also suspend ReadMore and a required Fill.
mkdir "$work/tool"
cp "$root"/Reader/{Reader.csproj,Program.cs,Buffers.cs} "$work/tool/"
cp "$(dirname "$0")/Waits.cs" "$work/tool/"
sed -e 's/static void Read/static object Read/' \
    -e 's/Console.WriteLine(JsonSerializer.Serialize(counts));/return counts;/' \
    -e 's/"RequestLine" or "Fill"/"RequestLine" or "ReadMore" or "Fill" or "FillCore" or "TryFill"/' \
    "$root/../heap/Reader/Continuations.cs" > "$work/tool/Continuations.cs"
sed -i 's/buffers = Buffers.Count(heap)/buffers = Buffers.Count(heap), waits = Waits.Count(heap), frames = Continuations.Read(runtime, data)/' "$work/tool/Program.cs"
dotnet build "$work/tool" -c Release --disable-build-servers -o "$work/reader"
