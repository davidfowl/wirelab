#!/usr/bin/env bash
# Run from the repository root, with a fresh working directory per DLL.
set -euo pipefail
dll=$(realpath "${1:?path to Http11.dll}")
out=${2:?new working directory}
shift 2
mkdir "$out"
cp global.json Directory.Build.props "$(dirname "$0")"/{Responses.csproj,Program.cs} "$out/"
cp "$dll" "$out/Http11.dll"
cd "$out"
dotnet run -c Release -- --filter '*' --exporters json "$@"
cmp "$dll" bin/Release/net11.0/Http11.dll
