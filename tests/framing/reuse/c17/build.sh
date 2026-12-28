#!/bin/sh
set -eu
cd "$(dirname "$0")"
exec ../../../../src/c/build-host.sh reuse.c reuse
