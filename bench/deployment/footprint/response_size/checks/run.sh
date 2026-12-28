#!/usr/bin/env bash
# Compile once using the stock API. Then change only the loaded library.
set -euo pipefail
ulimit -c 0
pair=$(realpath "${1:?pair directory}")
tree=$(mktemp -d)
here=$(dirname "$0")
cp global.json Directory.Build.props "$here"/{ResponseChecks.csproj,Program.cs} "$tree/"
cp "$pair/stock/jit/Http11.dll" "$tree/"
dotnet build "$tree" -c Release --disable-build-servers -o "$tree/out"
for arm in stock scratch; do
    cp "$pair/$arm/jit/Http11.dll" "$tree/out/"
    dotnet "$tree/out/ResponseChecks.dll"
done

# Deliberately collapse the unknown stream length to a known empty body.
git archive 1ff991c5cd7a6f42461c100cfa150c8474438aa4 src/csharp | tar -xC "$tree"
(cd "$tree" && git apply --unidiff-zero -) < "$here/../compact.patch"
sed -i 's/length ?? UnknownLength/length ?? 0/' "$tree/src/csharp/Messages.cs"
dotnet build "$tree/src/csharp/Http11" -c Release --disable-build-servers -o "$tree/mutant"
cp "$tree/mutant/Http11.dll" "$tree/out/"
if dotnet "$tree/out/ResponseChecks.dll" > "$tree/control.log" 2>&1; then
    echo 'unknown-length error escaped' >&2
    exit 1
fi
grep -Fx 'Failed response contract: stream' "$tree/control.log"
