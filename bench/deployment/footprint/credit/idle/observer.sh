#!/usr/bin/env bash
# Build a separate pool observer against the existing Release library.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
base=$here/..
root=$(realpath "$base/../../../..")
out=$(realpath "${1:?diagnostic output directory}")
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cp "$here/Pool.cs.in" "$work/Pool.cs"
cp "$base"/{Program.cs,Credit.csproj} "$root"/{Directory.Build.props,global.json} "$work"
sed -i "s|../../../../src/csharp/|$root/src/csharp/|" "$work/Credit.csproj"
(
    cd "$work"
    git apply --unidiff-zero "$here/pool.patch"
    dotnet build Credit.csproj -c Release --no-dependencies --disable-build-servers "-p:PathMap=$work=/src"
)
bin=bin/Release/net11.0
cmp "$work/$bin/Http11.dll" "$base/$bin/Http11.dll"
cmp "$work/$bin/Credit.runtimeconfig.json" "$base/$bin/Credit.runtimeconfig.json"
mkdir -p "$out"
cp "$work/$bin"/{Credit.dll,Http11.dll,Credit.runtimeconfig.json,Credit.deps.json} "$out/"
