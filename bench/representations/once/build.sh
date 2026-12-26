#!/usr/bin/env bash
# Run from the candidate root after sourcing env.sh. Use distinct output directories.
set -euo pipefail
root=$(realpath "$1")
mkdir -p "$2"
dest=$(realpath "$2")
cd "$root"
dotnet build examples/csharp -c Release -o "$dest/csharp"
(cd examples/blood && blood build -o "$dest/blood")
rustc --edition=2024 -O -A dead_code --crate-name http11 --crate-type rlib src/rattle/src/lib.rs -o "$dest/libhttp11.rlib"
rustc --edition=2024 -O --extern http11="$dest/libhttp11.rlib" src/rattle/examples/hello.rs -o "$dest/rust"
