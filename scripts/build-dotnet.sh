#!/usr/bin/env bash
# Run in a clean source snapshot. The caller supplies its full Git revision and,
# if the projects need packages, a folder that holds them. Nothing is downloaded.
set -euo pipefail
if [[ $# -lt 1 || $# -gt 2 || ! $1 =~ ^[0-9a-f]{40}$ ]]; then
  echo "usage: bash scripts/build-dotnet.sh FULL_REVISION [PACKAGES]" >&2
  exit 2
fi
root=$(pwd -P)
sdk=$(dotnet --version)
[[ "$sdk" == 11.0.101 ]] || { echo "Unexpected SDK $sdk" >&2; exit 1; }
# Keep the revision in assembly metadata even outside a Git checkout.
for project in tests/library/csharp examples/csharp comparison/boundary/csharp; do
  dotnet build "$project" -c Release -v:q --disable-build-servers \
    -p:UseAppHost=false -p:SourceRevisionId="$1" -p:RestoreSources="${2:-$root}" \
    -p:PathMap="$root=/_/wirelab"
done
