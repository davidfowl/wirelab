#!/bin/sh
set -eu
cd "$(dirname "$0")"
exec ../../../../src/c/build-host.sh marks.c marks
