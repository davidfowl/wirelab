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
bin/vigil judge models/pacing.vigil traces/pacing.trace --unit ns
bin/vigil judge models/wave_progress.vigil traces/wave_progress.trace --unit ns
bin/vigil judge models/reply_progress.vigil traces/reply_progress.trace --unit ns
for trace in writer_retry writer_retry_blood writer_retry_csharp; do
  bin/vigil judge models/writer_retry.vigil "traces/$trace.trace" --unit ms
done
bin/vigil judge models/previous_peer.vigil traces/previous_peer.trace --unit ms
# The vectors a function gives for the inputs its file lists.
bin/vigil vectors models/framing.vigil --fn body_len | diff vectors/body_len.jsonl -
