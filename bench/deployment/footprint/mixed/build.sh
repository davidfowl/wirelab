#!/usr/bin/env bash
# From the repository root, with a fresh private directory.
set -euo pipefail
umask 077
out=$(realpath "${1:?expected a private build directory}")
here=bench/deployment/footprint
for project in tests/server/writer_pressure/mixed/csharp "$here/Reader" "$here/ledger/Hook"; do
    case "$project" in
        */csharp) dest=app ;;
        */Reader) dest=reader ;;
        */Hook) dest=hook ;;
    esac
    dotnet build "$project" -c Release --disable-build-servers --artifacts-path "$out/build" -o "$out/$dest"
done
