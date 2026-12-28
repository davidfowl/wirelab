#!/usr/bin/env bash
# From the repository root with blood on PATH. Builds Vigil, runs its tests,
# checks every scenario against what it expects, and judges the recorded trials.
set -euo pipefail
# Not a member of workspace.blood. `blood test` in a server's folder runs the
# tests of every member, and Vigil's need this folder as the working directory.
cd vigil
# Optimised: the two tests that run several hundred clients take 16 s each
# unoptimised here, and a test is stopped at 30 s.
blood test src/vigil_tests.blood --release
blood build -o bin/vigil
bin/vigil check std/*.vigil models/*.vigil models/classics/*.vigil
bin/vigil judge models/clocks.vigil traces/reader_clock.trace --unit ns
for server in c17 blood csharp rattle; do
  bin/vigil judge models/shutdown.vigil traces/shutdown_$server.trace --unit ns
done
bin/vigil judge models/framing.vigil traces/framing.trace --unit ns
bin/vigil judge models/framing.vigil traces/framing_c17.trace --unit ns
bin/vigil judge models/reuse.vigil traces/reuse.trace --unit ns
bin/vigil judge models/reuse.vigil traces/reuse_rattle.trace --unit ns
bin/vigil judge models/response_credit.vigil traces/response_credit.trace --unit ns
bin/vigil judge models/idle_retry.vigil traces/idle_retry.trace --unit ns
bin/vigil judge models/idle_retry.vigil traces/idle_retry_reload.trace --unit ns
bin/vigil judge models/idle_retry.vigil traces/idle_retry_common.trace --unit ns
bin/vigil judge models/idle_race.vigil traces/idle_race.trace --unit ns
# The vectors that tests/framing/vectors sends to the servers.
bin/vigil vectors models/framing.vigil --fn body_len | diff vectors/body_len.jsonl -
