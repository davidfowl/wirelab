#!/usr/bin/env bash
# Everything that must hold in this folder, with blood on PATH: build Vigil,
# run its tests, check every scenario and proof against what it states, and
# judge the recorded runs. It needs nothing outside this folder.
set -euo pipefail
cd "$(dirname "$0")"
# Optimised: the two tests that run several hundred clients take 16 s each
# unoptimised here, and a test is stopped at 30 s.
blood test src/vigil_tests.blood --release
blood build -o bin/vigil
bin/vigil check std/*.vigil models/*.vigil models/classics/*.vigil
bin/vigil judge models/clocks.vigil traces/reader_clock.trace --unit ns
