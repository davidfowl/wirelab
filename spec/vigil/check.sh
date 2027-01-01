#!/usr/bin/env bash
# WireLab's use of Vigil: our scenarios, and the runs recorded from our servers.
# The tool is in ../../vigil and is built first by its own check.
set -euo pipefail
cd "$(dirname "$0")"
core=../../vigil
vigil=$core/bin/vigil
"$vigil" check *.vigil
for server in c17 blood csharp rattle; do
  "$vigil" judge "$core/models/shutdown.vigil" traces/shutdown_$server.trace --unit ns
done
"$vigil" judge "$core/models/framing.vigil" traces/framing.trace --unit ns
"$vigil" judge "$core/models/framing.vigil" traces/framing_c17.trace --unit ns
"$vigil" judge "$core/models/reuse.vigil" traces/reuse.trace --unit ns
"$vigil" judge "$core/models/reuse.vigil" traces/reuse_rattle.trace --unit ns
"$vigil" judge response_credit.vigil traces/response_credit.trace --unit ns
"$vigil" judge idle_retry.vigil traces/idle_retry.trace --unit ns
"$vigil" judge idle_retry.vigil traces/idle_retry_reload.trace --unit ns
"$vigil" judge idle_retry.vigil traces/idle_retry_common.trace --unit ns
"$vigil" judge idle_race.vigil traces/idle_race.trace --unit ns
"$vigil" judge pacing.vigil traces/pacing.trace --unit ns
"$vigil" judge service.vigil traces/service.trace --unit ns
"$vigil" judge wave_progress.vigil traces/wave_progress.trace --unit ns
"$vigil" judge reply_progress.vigil traces/reply_progress.trace --unit ns
for trace in writer_retry writer_retry_blood writer_retry_csharp; do
  "$vigil" judge writer_retry.vigil "traces/$trace.trace" --unit ms
done
"$vigil" judge rebind_drain.vigil traces/rebind_drain.trace --unit ms
"$vigil" judge route_switch.vigil traces/route_switch.trace --unit ms
"$vigil" judge receipt_switch.vigil traces/receipt_switch.trace --unit ms
"$vigil" judge origin_retirement.vigil traces/origin_retirement.trace --unit ms
"$vigil" judge worker_retirement.vigil traces/worker_retirement.trace --unit ms
"$vigil" judge previous_peer.vigil traces/previous_peer.trace --unit ms
"$vigil" judge backlog_takeover.vigil ../../evidence/server_build/b9923a21/rollout/backlog.trace --unit ms
# The vectors a function gives for the inputs its file lists.
"$vigil" vectors "$core/models/framing.vigil" --fn body_len | diff vectors/body_len.jsonl -
# What those recordings must show, and what a wrong one must not pass.
python3 -B check.py
