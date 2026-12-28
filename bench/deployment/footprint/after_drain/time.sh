#!/usr/bin/env bash
# The unchanged accept harness uses "four" as its candidate label.
set -euo pipefail
umask 077
work=$(realpath "${1:?work directory}")
mkdir "$work/base" "$work/four"
ln -s "$work/stock/ordinary" "$work/base/jit-stock"
ln -s "$work/clear/ordinary" "$work/four/jit-stock"
python -B -m bench.deployment.smallest.client "$work/load"
taskset -c 0-3 python -B -m bench.deployment.footprint.accepts.timing "$work"
