#!/usr/bin/env bash
set -euo pipefail
out=$(realpath "${1:?fresh output directory}")
here=$(dirname "$0")
sed 's/idle\.session/idle.session.after_fields/g' "$here/../build.sh" > "$out/after.sh"
bash "$out/after.sh" "$out"
