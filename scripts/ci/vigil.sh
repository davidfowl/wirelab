#!/usr/bin/env bash
# From the repository root with blood on PATH. Builds Vigil, runs its tests,
# checks every scenario against what it expects, and judges the recorded trials.
set -euo pipefail
cd vigil
blood test src/vigil_tests.blood
blood build -o bin/vigil
bin/vigil check std/*.vigil models/*.vigil models/classics/*.vigil
bin/vigil judge models/clocks.vigil traces/reader_clock.trace --unit ns
