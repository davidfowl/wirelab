#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
source env.sh
dotnet --version
dotnet --list-runtimes
case "${1:-native}" in
  native)
    test -x ../.tools/rattle/rattle/build/rattle || {
      echo "Native Rattle compiler missing. Run scripts/setup-toolchains.sh --rattle to bootstrap it." >&2
      exit 1
    }
    ;;
  compat) echo "Compatibility run using rustc. No native Rattle verdict." ;;
  *) exit 2 ;;
esac
test -x "$root/.tools/rattle/rattle/build/cargo/release/antt" || {
  echo "Both verification modes need AnTT. Run scripts/setup-toolchains.sh --rattle." >&2
  exit 1
}
src/c/preflight.sh
python -B tests/server/simulation/listener.py --check-sources
scripts/ci/vigil.sh > /dev/null
python -m unittest bench.scale.test_c17
python -m unittest bench.history.test_samples bench.history.test_capture bench.history.test_report
python -m bench.history.report
python -B -m unittest bench.soak.test_paced bench.soak.origin.test_limits bench.soak.origin.test_resources bench.soak.origin.test_demand bench.soak.origin.test_admission bench.soak.origin.test_replay
python -B -m unittest bench.soak.origin.test_capacity bench.soak.origin.test_reload bench.soak.origin.test_attempts bench.soak.origin.test_proxied bench.soak.origin.test_continuous bench.soak.origin.test_slots
python -B -m unittest bench.soak.origin.split.test_allocation bench.soak.origin.split.test_queueing bench.soak.origin.split.test_application
python -B -m unittest bench.soak.origin.retention.test_replay
python -B -m unittest bench.soak.origin.test_sockets bench.soak.origin.test_recovery bench.soak.origin.test_trial bench.soak.origin.split.test_calibration bench.soak.origin.split.test_budget bench.soak.origin.split.test_driver bench.soak.origin.split.test_host bench.soak.origin.test_framing bench.soak.origin.test_outcomes
# The recorder refuses a soak workload that nobody reviewed. It reads the commit, not uncommitted edits.
python -B -m unittest bench.soak.test_nightly bench.soak.dashboard.test_record bench.soak.dashboard.test_chart bench.soak.dashboard.test_fast bench.soak.dashboard.test_controls
python -m unittest bench.csharp.runtime_async.test_report
python -B -m unittest bench.deployment.smallest.test_smallest
python -B -m unittest bench.csharp.continuations.test_continuations
python -B -m unittest comparison.cve.test_results
python -m bench.csharp.runtime_async.report
python -m bench.csharp.runtime_async.report bench/csharp/runtime_async/repeat.jsonl
python -B -m unittest bench.blood.profile.test_clocks bench.blood.profile.test_stacks bench.blood.profile.test_check
python -B -m bench.blood.profile.check
python -B -m unittest bench.blood.profile.copy.test_copy
python -B -m bench.blood.profile.copy.check
python -B -m unittest bench.blood.profile.copy.paired.test_paired
python -B -m bench.blood.profile.copy.paired.check
python -B -m bench.blood.profile.copy.snapshot.compare --report bench/blood/profile/copy/snapshot/trials.jsonl
python -B -m unittest bench.blood.profile.copy.snapshot.test_direct
python -B -m bench.blood.profile.copy.snapshot.compare --report bench/blood/profile/copy/snapshot/direct.jsonl
python -B -m bench.blood.profile.copy.snapshot.pressure --report bench/blood/profile/copy/snapshot/pressure.jsonl
python -B -m bench.blood.profile.copy.snapshot.pressure --report bench/blood/profile/copy/snapshot/pressure-repeat.jsonl
lean -DwarningAsError=true bench/blood/profile/copy/snapshot/Snapshot.lean
python evidence/check-rattle-startup.py
python evidence/check-head-timeline.py
python -B -m tests.server.hints.rattle_model.run
(cd lean && lean -o Chunks.olean Chunks.lean)
./evidence/check-pump.sh
bash evidence/check-chunk-stream.sh
lean lean/VectoredWrite.lean
lean lean/ListenerDrain.lean
lean -DwarningAsError=true lean/ConnectionBudget.lean
python -m unittest tests.server.shutdown.test_writer
python -m unittest tests.server.shutdown.mixed_clock.test_replay
python -m unittest tests.server.shutdown.mixed_clock.test_load
python -m unittest tests.server.shutdown.mixed_clock.test_contended
python -m unittest tests.server.shutdown.mixed_clock.test_drain
python -m unittest tests.server.shutdown.mixed_clock.test_stop_results
python -m unittest tests.server.shutdown.reader_clock.test_replay
lean -DwarningAsError=true tests/server/shutdown/reader_clock/Observation.lean
python -m unittest tests.server.shutdown.reader_clock.grace.test_replay
python -m unittest tests.server.shutdown.reader_clock.reports.test_socket tests.server.shutdown.reader_clock.reports.test_replay
lean -DwarningAsError=true tests/server/shutdown/reader_clock/grace/Grace.lean
python -u -m tests.server.shutdown.mixed_clock.model.check
python -m unittest tests.server.shutdown.mixed_clock.placement.test_replay tests.server.shutdown.mixed_clock.decision.test_replay
lean -DwarningAsError=true tests/server/shutdown/mixed_clock/placement/Isolation.lean
python -u -m tests.server.shutdown.mixed_clock.decision.model.check
python -m unittest tests.server.shutdown.mixed_clock.pressure.test_probe tests.server.shutdown.mixed_clock.pressure.test_pressure
python -u -m tests.server.shutdown.mixed_clock.pressure.replay
python -m tests.server.shutdown.writer --replay tests/server/shutdown/results/*.jsonl
lean -DwarningAsError=true tests/server/shutdown/slot_start/Gate.lean
lean -DwarningAsError=true tests/server/shutdown/slot_start/front/groups/Groups.lean
python -u -m tests.server.shutdown.slot_start.model
python -u -m tests.server.shutdown.slot_start.front.model.check
python -m unittest tests.server.shutdown.slot_start.front.test_report tests.server.shutdown.slot_start.front.test_placement
python -m unittest tests.server.shutdown.slot_start.front.cold.test_replay
python -u bench/rollout/overlap/model/check.py
python -m unittest bench.rollout.overlap.test_replay
python -m unittest bench.rollout.rattle.test_accounting bench.rollout.receipts.test_replay
python -u tests/server/shutdown/handover/model/check.py
python -u tests/server/shutdown/handover/blood/model/check.py
python -u -m tests.server.shutdown.handover.blood.replay
python -u tests/server/shutdown/handover/rattle/model/check.py
python -u -m tests.server.shutdown.handover.rattle.replay
python -m unittest bench.rollout.first_request.test_history bench.rollout.first_request.test_replay
python -u bench/rollout/first_request/model/check.py
lean -DwarningAsError=true bench/rollout/receipts/model/Receipts.lean
python -B -m unittest evidence.server_build.test_limits evidence.server_build.test_soak evidence.server_build.test_edge evidence.server_build.test_trial evidence.server_build.97696b55.restart.test_restart tests.server.admission.qualification.test_aggregate
python -m unittest tests.server.admission.startup.test_run
python -u -m tests.server.admission.startup.run --replay tests/server/admission/startup/gated.jsonl
python -u -m tests.server.admission.startup.model
bash evidence/check-expect.sh
bash evidence/check-outstanding.sh
python -u tla/check.py
python -u tla/check-duplex.py
python -u tla/check-pool.py
python -u tla/check-effects.py
python -u tla/check-isolation.py
python -u tla/check-watch.py
python -u tla/check-socket-watch.py
lean -DwarningAsError=true bench/deployment/heap/sustained/Ready.lean
python -B -m unittest bench.deployment.heap.sustained.test_sustained
python -B -m bench.deployment.heap.sustained.audit
python -u tla/check-room.py
python -B -m tests.server.shutdown.quiet.model
python -B -m tests.server.shutdown.quiet.transfer.model
lean -DwarningAsError=true tests/server/shutdown/quiet/transfer/Occupancy.lean
python -B -m unittest tests.server.shutdown.quiet.transfer.test_driver
python -u tla/check-idle-batch.py
python -m unittest tests.server.idle_reuse.test_reuse
python -m tests.server.idle_reuse.run --replay tests/server/idle_reuse/fixture
lean lean/IdleBatch.lean
lean lean/IdleSweep.lean
python -B tests/server/overload/check.py
dotnet build tests/server/overload/live/csharp -c Release
python tools/netns.py python -B tests/server/overload/live/check.py
(cd tests/server/overload/live/blood && blood build -o bin/listener)
python tools/netns.py python -B tests/server/overload/live/check.py --server blood
python -B -m unittest tests.server.admission.handover.clock.test_check tests.server.admission.handover.clock.test_replay
python -B -m unittest tests.server.admission.handover.window.test_window
lean -DwarningAsError=true tests/server/admission/handover/window/first_accept/First.lean
python -B -m unittest tests.server.admission.handover.window.first_accept.test_first_accept
python -B -m unittest tests.server.admission.handover.window.attribution.test_trace tests.server.admission.handover.window.attribution.test_report
python -B -m unittest tests.server.admission.handover.window.gap.test_gap
python -B -m unittest tests.server.admission.handover.window.gap.identity.test_streams tests.server.admission.handover.window.gap.identity.test_replay
python -B -m tests.server.admission.handover.window.gap.identity.model.check
python -B -m unittest tests.server.admission.handover.window.floor.test_floor
python -B -m unittest tests.server.admission.handover.window.watch.test_watch
python -B -m tests.server.admission.handover.window.watch.boundary
python -B -m unittest tests.server.admission.handover.window.watch.batch.test_batch
python -B -m unittest tests.server.admission.handover.window.watch.batch.traffic.test_traffic
python -B -m unittest tests.server.admission.handover.window.watch.batch.traffic.phases.test_phases
python -B -m unittest tests.server.admission.handover.window.watch.batch.departures.test_departures
TLC_JAR="${TLC_JAR:-../scratch/tla2tools.jar}" python -B -m tests.server.admission.handover.window.watch.batch.departures.model
bash tests/server/admission/handover/window/watch/batch/traffic/model/check.sh "${TLC_JAR:-../scratch/tla2tools.jar}"
lean tests/server/admission/recheck/Recheck.lean
python -m unittest tests.server.admission.recheck.test_replay
python -u -m tests.server.admission.recheck.model
lean tests/server/admission/short_chunks/Residual.lean
python -m unittest tests.server.admission.short_chunks.test_run
python -u -m tests.server.admission.short_chunks.model
lean lean/IdlePoll.lean
bash evidence/check-handoff.sh
python -B evidence/check-proxy.py
bash evidence/check-reframe.sh
bash evidence/check-metadata.sh
lean -c lean/Frame.c lean/Frame.lean
leanc -O2 lean/Frame.c -o lean/frame
(cd lean && LEAN_PATH=$PWD lean ChunkSafety.lean)
python evidence/control.py
./evidence/check-antt.sh
bash evidence/check-preferences.sh
bash evidence/check-calendar.sh "${1:-native}"
bash evidence/check-ranges.sh
bash evidence/check-port.sh
python evidence/case_index.py --check
python -u evidence/cve_matrix.py --check
python -u evidence/check-rfc9112.py
python evidence/check-switch-screen.py
python tools/generate.py
git diff --exit-code -- src/c/core/policy.h
src/c/prove.sh
src/c/check.sh --vigil
src/c/suite.sh
python3 evidence/check-c17.py
bash verification/prove.sh
python -u evidence/check-buffered-line.py
python -u evidence/check-request-fields.py
python -u evidence/check-outbound.py
(cd src/blood && blood check && blood lint)
python -u evidence/check-blood-repeat.py --install
python -u evidence/check-dotnet-repeat.py
./scripts/verify-cil.sh
(cd lean && LEAN_PATH=$PWD lean Connection.lean)
lean --run lean/Policy.lean > ../scratch/lean-modes
dotnet comparison/kestrel/bin/Release/net11.0/Wire.dll policy > ../scratch/csharp-modes
diff -u ../scratch/{lean,csharp}-modes
echo "48 C# policy outputs agree with Lean"
(cd comparison/blood-http && blood check && blood test coding_tests.blood && blood lint main.blood exchange.blood stream.blood transport.blood policy.blood coding_table.blood coding_tests.blood && blood build -o wire)
if [[ ${1:-native} == native ]]; then
  python evidence/check-rattle-plan.py
  # The checks below also read the compiler and the proofs. With a disk cache Bazel leaves those out unless asked.
  (cd src/rattle && bazel --output_user_root="$XDG_CACHE_HOME/bazel" --batch build --remote_download_outputs=all :wire :hello :store :handler_checks :client_example :activation :duplex_progress :soak :framing_marks :shutdown_marks :files :live)
  cmp src/rattle/bazel-bin/activation.verdict src/rattle/bazel-bin/activation
  cmp src/rattle/bazel-bin/framing_marks.verdict src/rattle/bazel-bin/framing_marks
  cmp src/rattle/bazel-bin/shutdown_marks.verdict src/rattle/bazel-bin/shutdown_marks
  cmp src/rattle/bazel-bin/client_example.verdict src/rattle/bazel-bin/client_example
  cmp src/rattle/bazel-bin/handler_checks.verdict src/rattle/bazel-bin/handler_checks
  cmp src/rattle/bazel-bin/duplex_progress.verdict src/rattle/bazel-bin/duplex_progress
  cmp src/rattle/bazel-bin/soak.verdict src/rattle/bazel-bin/soak
  cmp src/rattle/bazel-bin/store.verdict src/rattle/bazel-bin/store
  cmp src/rattle/bazel-bin/hello.verdict src/rattle/bazel-bin/hello
  export RATTLE_EXAMPLE=src/rattle/bazel-bin/hello
  cmp src/rattle/bazel-bin/wire.verdict src/rattle/bazel-bin/wire
  python -u evidence/check-native-grant.py
  python -u evidence/check-native-grant.py --lines
  python -u evidence/check-native-grant.py --framing
  python -u evidence/check-native-grant.py --chain
  python -u evidence/check-native-grant.py --upgrade
  python -u evidence/check-rattle-upgrade.py
  python -u evidence/check-rattle-upgrade.py --close-policy
  python -u evidence/check-native-grant.py --reset
  python -u evidence/check-native-grant.py --clock
  python -u evidence/check-rattle-read.py
  python -u evidence/check-rattle-read.py --cancel
  python -u evidence/check-rattle-body-rate.py
  python -u evidence/check-rattle-errors.py
  python -u evidence/check-refill.py
  python -u evidence/check-native-grant.py --outbound
  src/rattle/bazel-bin/handler_checks --upload-upgrade
  python -u -m tests.server.upgrade.rattle.run src/rattle/bazel-bin/handler_checks
  python tools/netns.py python -B tests/server/overload/live/check.py --server rattle
  python -u -m tests.server.upgrade.rattle.proof
  python -u evidence/check-rattle-borrow.py
  python -u evidence/check-native-grant.py --declaration
  python -u evidence/check-request-weak.py
  sha256sum ../.tools/rattle/rattle/build/rattle src/rattle/bazel-bin/wire
  export RATTLE_EXE=src/rattle/bazel-bin/wire
else
  rustc --edition=2024 -A dead_code --test src/rattle/compat_tests.rs -o src/rattle/tests
  src/rattle/tests
  rustc --edition=2024 -A dead_code src/rattle/src/main.rs -o src/rattle/compat
  export RATTLE_EXE=src/rattle/compat
fi
dotnet src/csharp/bin/Release/net11.0/Direct.dll policy > ../scratch/direct-modes
src/blood/wire policy > ../scratch/blood-modes
diff -u ../scratch/{lean,direct}-modes
diff -u ../scratch/{lean,blood}-modes
echo "48 direct .NET and Blood decisions each agree with Lean"
"$RATTLE_EXE" policy > ../scratch/rattle-modes
diff -u ../scratch/{lean,rattle}-modes
echo "48 decisions from $RATTLE_EXE agree with Lean"
python -u -m tests.client.request_checks
python -u -m tests.streaming.duplex_checks
Logging__LogLevel__Default=Warning python -u -m tests.interop
Logging__LogLevel__Default=Warning python -u -m tests.streaming.stream_checks
python -u -m tests.server.deadline_checks
python -u -m tests.server.phase_checks
(cd src/tls && cargo build --release && install -D target/release/libhttp11_tls.a target/static/libhttp11_tls.a && bash one-object.sh ../rattle/tls/libhttp11_tls_only.a)
(cd src/tls && cargo test --release)
dotnet build tests/library/csharp -c Release
python -u evidence/check-forward.py
if [[ ${1:-native} == native ]]; then
  dotnet build examples/csharp -c Release
  (cd examples/blood && blood check && blood lint && blood build -o hello)
  (cd src/blood && blood test)
  dotnet build examples/client/csharp -c Release
  (cd examples/client/blood && blood check && blood lint && blood build -o client)
  dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll client
  dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll waiting-client
  python -u evidence/check-long-replies.py
  (cd tests/library/blood && blood check && blood lint && blood build -o checks)
  (cd tests/library/tls/blood && blood check && blood lint && blood build -o checks)
  (cd src/rattle && bazel --output_user_root="$XDG_CACHE_HOME/bazel" --batch build :tls_checks)
  python -u -m tests.library.clients
  python -u -m tests.library.client_rules
  python -u -m tests.library.client_shared
  python -u -m tests.library.client_hold
  python -u -m tests.library.client_pool
  python -u -m tests.library.client_again
  python -u -m tests.library.client_connect
  python -u -m tests.library.client_interrupt
  python -u -m tests.library.client_hosts
  python -B -m unittest tests.library.test_tls_peer
  python -u -m tests.library.client_tls
  python -u -m tests.library.client_hosts_tls
  python -u -m tests.library.proxy
  python -u evidence/check-client-rules.py
  python -u evidence/check-client-pool.py
  python -u evidence/check-client-hosts.py
  python -u evidence/check-client-tls.py
  python -u evidence/check-proxy-client.py
  dotnet build comparison/proxies/csharp -c Release
  python -u evidence/check-our-proxies.py
  python -u evidence/check-client-connect.py
  python -u evidence/check-client-interrupt.py
  # #417. A reply made from a file.
  dotnet build tests/server/file_replies/csharp -c Release
  (cd tests/server/file_replies/blood && blood check && blood lint && blood build -o files)
  for server in "C#" Blood Rattle; do
    python tools/netns.py python -B -u -m tests.server.file_replies.checks "$server"
  done
  python -u evidence/check-file-replies.py
  python -u -m tests.library.client_reuse
  python -u -m tests.library.client_close
  python -u -m tests.library.client_framing
  python -u -m tests.library.client_long
  python -u -m tests.library.client_large
  python -u evidence/check-client-large.py
  python -u -m tests.library.client_handshake
  python -u -m tests.library.upload_trailers
  python -u evidence/check-upload-trailers.py
  python -u -m tests.library.interim
  python -u evidence/check-interim.py
  python -u -m tests.library.pipelines
  dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll server-handoff-lifetime
  python -u -m tests.library.handoff
  dotnet build comparison/boundary/csharp -c Release
  (cd comparison/boundary/blood && blood check && blood lint && blood build -o store)
  (cd bench/blood/profile/copy/blood && mkdir -p bin && blood check && blood lint && blood build -o bin/reply)
  python -B -m bench.blood.profile.copy.smoke --store comparison/boundary/blood/store --reply bench/blood/profile/copy/blood/bin/reply
  python -B -m bench.blood.profile.copy.snapshot.replacement --store comparison/boundary/blood/store
  python -B -m bench.blood.profile.copy.snapshot.lifetime --store comparison/boundary/blood/store
  python -u comparison/boundary/run.py --libraries-only --histories --offers --replay-clients
  python -u tla/check-reset.py --replay
  python -u tla/check-trailer-relay.py --replay
  dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll write-lifetime
  dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll simulation
  dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll accept-retry
  dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll schedule
  dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll stream-schedule
  dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll exchange-schedule
  python -u tests/server/simulation/listener.py --controls
  python -B tests/server/admission/connection_budget/check.py --controls
  python -m tests.server.shutdown.reader_clock.build
  python -m tests.server.shutdown.reader_clock.grace.build
  python -m tests.server.shutdown.reader_clock.reports.build
  dotnet run --project tests/server/shutdown/handover -c Release
  python -u -m tests.server.shutdown.handover.process
  (cd tests/server/shutdown/handover/blood && mkdir -p bin && blood check && blood lint && blood build -o bin/host)
  python -u -m tests.server.shutdown.handover.blood.run tests/server/shutdown/handover/blood/bin/host
  python -u -m tests.server.shutdown.blood_start.check
  python -u -m tests.server.shutdown.slot_start.run Start
  python -u -m tests.server.shutdown.slot_start.run Live
  python -u -m tests.server.shutdown.slot_start.run Join
  python -u -m tests.server.shutdown.slot_start.front.check --fanout
  python -u -m tests.server.shutdown.slot_start.front.groups.check
  python -u -m tests.server.admission.handover.check csharp blood rattle --controls
  python -u -m tests.server.admission.startup.run --live
  python -u -m tests.server.admission.startup.control
  dotnet run --project tests/server/admission/idle_sweep -c Release
  python -u -m tests.server.admission.recheck.run --live
  python -u evidence/check-simulation.py
  python -u evidence/check-request-deadline.py
  python -u evidence/check-read-publication.py
  python -u evidence/check-response-deadline.py
  tests/library/blood/checks --response-writes
  python -u evidence/check-late-read.py
  dotnet build tests/framing/marks/csharp -c Release --verbosity quiet
  (cd tests/framing/marks/blood && blood build -o marks)
  tests/framing/marks/c17/build.sh
  dotnet build tests/framing/reuse/csharp -c Release --verbosity quiet
  (cd tests/framing/reuse/blood && blood build -o reuse)
  tests/framing/reuse/c17/build.sh
  python -u -m tests.framing.reuse.run ../scratch/reuse.trace
  vigil/bin/vigil judge vigil/models/reuse.vigil ../scratch/reuse.trace --unit ns > /dev/null
  python -u -m tests.framing.marks.run ../scratch/framing.trace
  vigil/bin/vigil judge vigil/models/framing.vigil ../scratch/framing.trace --unit ns > /dev/null
  python -u evidence/check-framing-marks.py
  python -u -m tests.framing.vectors.run spec/vigil/vectors/body_len.jsonl
  bash tests/server/shutdown/vigil/races.sh c17 blood csharp
  bash tests/server/shutdown/vigil/races.sh rattle
  python -u evidence/check-blood-body-rate.py
  python -u -m tests.library.outcomes
  python -u evidence/check-rattle-outcomes.py --build-control
  python -B -u -m tests.server.drain_window.check
  dotnet build tests/server/writer_pressure/csharp -c Release
  python -B -u -m tests.server.writer_pressure.producer --mode "${1:-native}"
  python -B -m tests.server.shutdown.quiet.run
  src/rattle/bazel-bin/handler_checks --server-write-budget
  dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll body-lifetime
  dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll body-blocks
  dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll response-writer
  dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll async-response
  dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll metrics
  dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll producer-close
  dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll reply-end
  # #193. Hold timer delivery across the callback and its pending I/O.
  dotnet build tests/server/late_throws -c Release
  dotnet tests/server/late_throws/bin/Release/net11.0/Probe.dll | python tests/server/late_throws/proof.py /dev/stdin
  dotnet run --project tests/server/late_throws/drain -c Release
  python tests/server/late_throws/model.py
  dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll early-hints
  python -u -m tests.library.early_hints
  python -u evidence/check-early-hints.py
  (cd tests/server/hints/blood && blood check && blood lint && blood build -o hints)
  python -u -m tests.server.hints.run tests/server/hints/blood/hints
  python -u tests/server/hints/clock.py
  python -u -m tests.server.hints.ir
  python -u -m tests.library.early_hints blood rattle
  python -u evidence/check-rattle-hints.py
  python -B -m unittest tests.library.test_duplex
  python -u -m tests.library.duplex
  python -u -m tests.library.cut_replies
  # #436. The live examples stream to clients that can stall, and people copy them.
  dotnet build examples/live/csharp -c Release
  (cd examples/live/blood && mkdir -p bin && blood check && blood lint && blood build -o bin/live)
  python -u -m tests.library.live_cut
  python -u -m tests.library.store_cut
  python -u evidence/check-rattle-duplex.py
  python -u evidence/check-rattle-duplex-rule.py
  dotnet run --project tests/server/duplex -c Release
  dotnet run --project tests/server/duplex_progress -c Release -- --lease
  python -u -m tests.server.duplex_progress.run tests/server/duplex_progress/bin/Release/net11.0/Progress --controls
  python -u -m tests.server.duplex_progress.run src/rattle/bazel-bin/duplex_progress
  python -u -m tests.server.duplex_progress.rattle_checks src/rattle/bazel-bin/duplex_progress
  python -u tests/server/duplex_progress/model/check.py "${TLC_JAR:-../scratch/tla2tools.jar}"
  dotnet build verification/inspect -c Release
  python -B -m bench.csharp.runtime_async.check
  python -B verification/runtime_await/check.py
  python -u verification/duplex_response.py
  python -u tests/models/duplex_response.py "${TLC_JAR:-../scratch/tla2tools.jar}"
  python -u evidence/check-body-budget.py
  python -u -m tests.library.body_budget
  python -u evidence/check-blood-body-budget.py
  python -u evidence/check-rattle-body-budget.py
  python -u evidence/check-retained-body.py
  python -u evidence/check-blood-threads.py
  python -u evidence/check-slot-loss.py
  python -u evidence/check-accept-retry.py
  dotnet build bench/soak/csharp -c Release
  (cd bench/soak/blood && blood build -o soak)
  python -B -m unittest tests.server.writer_pressure.test_driver
  python -B -u -m tests.server.writer_pressure.check --mode "${1:-native}"
  (cd tests/server/writer_pressure/mixed/blood && blood build -o mixed)
  dotnet build tests/server/writer_pressure/mixed/csharp -c Release
  python -B -u -m tests.server.writer_pressure.mixed.stop --mode "${1:-native}"
  python -B -m unittest bench.rollout.overlap.drain.test_replay
  python -B -m unittest bench.rollout.canary.versions.test_account
  python -B -m unittest bench.rollout.receipts.edge.test_account
  python -B -m unittest bench.rollout.receipts.reload.test_notices bench.rollout.receipts.reload.test_outcome
  python -B -m unittest bench.rollout.canary.automatic.test_watch bench.rollout.canary.automatic.test_reconcile
  python -B -m unittest bench.soak.test_level
python -u evidence/check-soak.py
  python -u evidence/check-listener-activation.py --rattle src/rattle/bazel-bin/activation --build-control
  python -u -m tests.server.shutdown.handover.rattle.run src/rattle/bazel-bin/activation
  python -B -u -m tests.server.shutdown.handover.plans
  python -u evidence/check-rollout.py
  dotnet build bench/rollout/csharp -c Release
  python -u -m bench.rollout.receipts.control bench/rollout/csharp/bin/Release/net11.0/Probe.dll
  dotnet build bench/rollout/overlap -c Release
  python -u -m bench.rollout.overlap.live
  python evidence/check-stop-window.py
  python evidence/check-shutdown.py
  python -u evidence/check-reader-deadlines.py
  python evidence/check-shutdown-action.py
  dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll pipeline
  dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll retirement
  dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll watch
  dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll watch portable
  python -u evidence/check-csharp-watch.py
  python evidence/check-pipeline.py
  python evidence/check-pipeline-write.py
  python evidence/check-retirement.py
  python evidence/check-client-boundary.py
  python evidence/check-download.py
  dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll request-line
  dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll field-names
  dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll span-checks
  DOTNET_EnableHWIntrinsic=0 dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll span-checks
  dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll chunk-line
  dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll close-delimited
  dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll listener-stop
  dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll response-edges
  dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll request-body
  python evidence/check-request-end.py
  python evidence/check-request-end-native.py
  python evidence/check-source-read.py
  python evidence/check-source-native.py
  python evidence/check-handoff-gate.py
  python evidence/check-connect.py
  python evidence/check-close-policy.py
  python evidence/check-blood-handoff.py
  python evidence/check-switch-deadline.py
  python evidence/check-blood-server.py
  (cd tests/server/upgrade/blood && blood check && blood lint && blood build -o upgrade)
  python -u -m tests.server.upgrade.blood.run tests/server/upgrade/blood/upgrade
  python -u -m tests.server.upgrade.blood.stop tests/server/upgrade/blood/upgrade
  python -u -m tests.server.upgrade.blood.proof
  python -u -m tests.server.upgrade.blood.mutation
  (cd tests/server/duplex/blood && mkdir -p bin && blood check && blood lint && blood build -o bin/duplex)
  python -u -m tests.server.duplex.blood.run tests/server/duplex/blood/bin/duplex
  python -B -m unittest tests.server.duplex.blood.test_proof
  python -u -m tests.server.duplex.blood.proof
  python -u -m tests.server.duplex.blood.mutation
  (cd bench/blood/duplex && mkdir -p bin && blood check && blood lint && blood build -o bin/progress)
  python -u -m bench.blood.duplex.run
  python evidence/check-native-upgrade.py
  python evidence/check-server-handoff.py
  dotnet run --project tests/server/upgrade -c Release
  python -u verification/upgrade_after_body.py
  python -u tests/server/upgrade/check_model.py "${TLC_JAR:-../scratch/tla2tools.jar}"
  python evidence/check-upload-decision.py
  python evidence/check-stream-length.py
  python evidence/check-body-storage.py
  dotnet build bench/csharp -c Release
  python -m bench.upload_storage bench/csharp/bin/Release/net11.0/AllocationProbe.dll --aborts
  python conformance/test_runner.py
  python -m conformance.tls.check
  dotnet build conformance/tls/csharp -c Release
  python -m conformance.tls.run -- dotnet conformance/tls/csharp/bin/Release/net11.0/TlsClient.dll
  python conformance/pipeline_pressure.py --cancel -- dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll --pipeline-pressure
  python conformance/framing.py ../scratch/{direct,blood,rattle}-modes
  python conformance/check.py --lean --tlc "${TLC_JAR:-../scratch/tla2tools.jar}"
  # The CIL checks inspect the test adapter's copy. Require the same
  # library in each .NET application exercised by the portable suite.
  for app in examples/csharp examples/client/csharp comparison/boundary/csharp; do
    cmp tests/library/csharp/bin/Release/net11.0/Http11.dll "$app/bin/Release/net11.0/Http11.dll"
  done
  python conformance/suite.py conformance/project.json --require client \
    --require-all-for ".NET 11" --require-all-for Blood --require-all-for "Native Rattle" \
    --require-pipeline-for ".NET 11" --require-pipeline-for Blood --require-pipeline-for "Native Rattle" \
    --require-pipeline-write-for ".NET 11" --require-pipeline-write-for Blood --require-pipeline-write-for "Native Rattle" \
    --require-switch-failure-for ".NET 11" --require-switch-failure-for Blood --require-switch-failure-for "Native Rattle" \
    --require-pipeline-pressure-for ".NET 11" --require-pipeline-pressure-for Blood --require-pipeline-pressure-for "Native Rattle" \
    --require-pipeline-handoff-for ".NET 11" --require-pipeline-handoff-for Blood --require-pipeline-handoff-for "Native Rattle" \
    --require-request-body-for ".NET 11" --require-request-body-for Blood --require-request-body-for "Native Rattle" \
    --require-source-for ".NET 11" --require-source-for Blood --require-source-for "Native Rattle" \
    --require-download-for ".NET 11" --require-download-for Blood --require-download-for "Native Rattle" \
    --require-reads-for ".NET 11" --require-reads-for Blood --require-reads-for "Native Rattle" \
    --require-handoff-for ".NET 11" --require-handoff-for Blood --require-handoff-for "Native Rattle" \
    --require-forward-for ".NET 11" --require-forward-for Blood --require-forward-for "Native Rattle" \
    --require-tunnel-for ".NET 11" --require-tunnel-for Blood --require-tunnel-for "Native Rattle" \
    --require-close-policy-for ".NET 11" --require-close-policy-for Blood --require-close-policy-for "Native Rattle" \
    --require-server-handoff-for ".NET 11" --require-server-handoff-for Blood --require-server-handoff-for "Native Rattle" > ../scratch/http11-coverage.json
  python -u -m tests.library.admission
  python -m bench.csharp.dispatch --check --window-ms 2000
  python -u -m tests.library.handlers
  python -u -m tests.library.response_limits --replay-clients
  python -u -m tests.library.response_fields --all-splits
  python -u -m tests.library.response_trailers
  python -u evidence/check-trailer-separator.py
  python -u -m tests.library.startup
  python -m unittest tests.library.test_rattle_startup
  python -u -m tests.library.rattle_startup
  python -u -m tests.library.head_timeline
  python -u -m tests.library.consumers
  python -u -m tests.library.separation
  python -B -m tests.library.session_control blood standard --pair src/blood/wire examples/blood/hello
  python -B -m tests.library.session_control rattle standard --pair "$RATTLE_EXE" "$RATTLE_EXAMPLE"
  python -u -m tests.library.isolation
  python -u -m tests.library.isolation_control
  python -u -m tests.library.teardown
  python -u -m tests.library.framing_edges
  python -u -m tests.library.cve_public
  python -u -m tests.library.legacy
  python -u -m tests.library.rfc9112
  python -u -m tests.library.response_injection
  python -u -m tests.library.targets
  python -u -m tests.library.early_refusal
  # The C# server again, compiled ahead of time.
  python -u -m tests.library.native bash -e -c '
    python conformance/suite.py conformance/project.json --servers-only ".NET 11"
    for name in cve_public rfc9112 framing_edges deadlines idle_slots duplex cut_replies early_hints handlers teardown; do python -u -m tests.library.$name csharp; done
    for mode in watch waiting-client request-body response-edges listener-stop client server-handoff-lifetime \
      write-lifetime simulation accept-retry schedule stream-schedule exchange-schedule body-lifetime response-writer async-response \
      metrics producer-close reply-end early-hints pipeline retirement request-line field-names span-checks chunk-line close-delimited; do dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll $mode; done'
  python -u -m tests.library.upgrade_required
  python -u -m tests.fuzz.differential --seed 1 --cases 4000
  python -u evidence/check-fuzz.py
  # Each of these starts three client processes per input. 1,500 inputs took 1 to 2 minutes, the 22 altered builds about 10.
  python -u -m tests.fuzz.responses --seed 1 --cases 1500
  python -u evidence/check-fuzz-clients.py
  python -u evidence/check-response-injection.py
  python -u evidence/check-targets.py
  python -u evidence/check-framing-edges.py
  python -u evidence/check-client-reuse.py
  python -u evidence/check-cve-public.py
  python -u -m tests.library.address_limit
  python -u evidence/check-address-limit.py
  python -m unittest tests.library.test_admission_timeline
  python -u -m tests.library.admission_timeline --replay tests/server/admission/fixtures/idle-batch.json
  python -u -m tests.library.admission_timeline
  python -u -m tests.library.idle_slots
  python -u -m tests.library.descriptors
  python -u -m tests.library.blocked_stop
  python -u evidence/check-idle-slots.py
  python -u -m tests.library.quiet_connections
  python -u -m tests.library.large_messages
  python -u evidence/check-quiet-connections.py
  python -u -m tests.library.slow_heads
  python -u -m tests.library.slow_bodies
  python -u -m tests.library.slow_replies
  python -u -m tests.library.large_replies
  python -u -m tests.library.shared_replies
  python -u -m tests.library.pieces
  python -u -m tests.library.received
  python -u evidence/check-slow-requests.py
  python -u -m bench.recovery --trials 1
  python -u -m tests.library.boundaries
  python -u -m tests.library.chunk_metadata
  python -u -m tests.library.deadlines
fi
python -u evidence/check-teardown.py
python -u evidence/check-clock.py
python -u evidence/check-clock-bridge.py
python -u evidence/length-demo.py
python -u -m tests.client.responses
python -u -m tests.client.client_pipeline
python -u -m tests.client.sections
python -u -m tests.models.pipeline_model_checks
python -u -m tests.models.reuse_model_checks
python -u -m tests.models.reframe_model_checks
python -u -m tests.client.dispatch_checks
python -u -m tests.client.notice_checks
python -u -m tests.client.grant_checks
python -u -m tests.models.pool_checks
python -u evidence/check-grant-count.py
python -u -m tests.models.continue_model_checks
python -u tla/check-upload-race.py --replay
python -u -m tests.streaming.interrupted_checks
python -u tla/check-source-end.py --replay
python -u evidence/check-writer.py
python -u evidence/check-grant.py "${1:-native}"
python -u evidence/check-notice.py
python -u evidence/check-interim-close.py "${1:-native}"
python -u evidence/check-dispatch.py "${1:-native}"
python -u -m tests.client.retry_checks
python -u -m tests.streaming.handoff_checks
python -u -m tests.models.switch_model_checks
python -u -m tests.streaming.upgrade_checks
python -u -m tests.client.switch_intent
python -u evidence/check-intent.py
python -u evidence/check-upgrade.py
python -u -m tests.client.reply_errors
python -u -m tests.client.download_checks
Logging__LogLevel__Default=Warning python -u -m tests.client.upload_checks
python -u -m tests.direct_checks
python -u -m tests.streaming.chunk_stream_checks
lean lean/FixedDrain.lean
python -u -m tests.streaming.stream_boundary_checks
python -u tla/check-after-final.py --replay
python -u -m tests.server.drain_checks
python -u evidence/check-eof.py
python -u -m tests.server.head_eof_checks
python -u evidence/check-head-eof.py
python -u evidence/check-error-writer.py
dotnet run --project bench/dotnet-error-writes/transport -c Release
python -u evidence/check-request-line.py
python -u evidence/check-head-paths.py
python -u -m tests.server.literal_checks
python -u evidence/check-literal.py
python -u evidence/check-tunnel-order.py
python -u -m tests.framing.transfer_checks
python -u -m tests.framing.regroup_checks --cuts-only
python -u -m tests.framing.section_checks
python -u -m tests.server.field_wire_checks
python -u -m tests.framing.line_checks
python -u -m tests.framing.extension_checks
python -u evidence/check-ext.py
python -u evidence/check-chunk-caller.py
python -u -m tests.server.version_checks
python -u -m tests.server.method_checks
python -u -m tests.reset_checks
python -u evidence/check-methods.py
python -u -m tests.server.condition_checks
python -u evidence/check-conditions.py
python -u -m tests.server.validator_checks
python -u evidence/check-century.py "${1:-native}"
python -u -m tests.server.range_checks
python -u evidence/check-range-spans.py "${1:-native}"
python -u -m tests.client.range_client_checks
python -u evidence/check-range-order.py
python -u evidence/check-range-budget.py
python -u evidence/check-delivery.py
python -u evidence/check-delivery-peers.py "${1:-native}"
python -u -m tests.framing.trailer_checks
python -u -m tests.server.preference_checks
python -u -m tests.server.invitation_checks
python -u evidence/check-invitation.py
python -u -m tests.server.date_checks
python -u -m tests.server.metadata_checks
./scripts/blood-tests.sh
./dafny/check.sh
(cd comparison/blood-frame && blood test && blood check && blood lint && blood build -o frame)
python -m tests.regression
bash evidence/check-trailer-pairs.sh --live
lean lean/ResponseFieldScan.lean
