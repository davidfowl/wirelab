#!/usr/bin/env bash
# From the repository root, pass a fresh private output directory.
set -euo pipefail
umask 077
out=$(realpath "${1:?pass an output directory}")
rev=c4cd58e95999fa740bac07f7a85496121369bca1
mkdir -p "$out"
mkdir "$out/tree"
git archive "$rev" '*.blood' | tar -xC "$out/tree"
blood --version
(
    cd "$out/tree/examples/apps/blood"
    blood check
    blood lint
    blood build -o "$out/apps"
)
sha256sum "$out/apps"
