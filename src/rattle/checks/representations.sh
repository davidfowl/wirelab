#!/usr/bin/env bash
# Explicit rustc compatibility checks only, with no native verdict.
set -eu
cd "$(dirname "$0")/.."
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
rustc --edition=2024 -A dead_code --crate-type rlib --crate-name http11 src/lib.rs -o "$work/libhttp11.rlib"
rustc --edition=2024 --extern http11="$work/libhttp11.rlib" examples/hello.rs -o "$work/hello"
rustc --edition=2024 --extern http11="$work/libhttp11.rlib" --test checks/representations.rs -o "$work/checks"
"$work/checks"
