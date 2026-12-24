#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
source env.sh
dotnet --version
dotnet --list-runtimes
case "${1:-native}" in
  native)
    test -x ../.tools/rattle/rattle/build/rattle || {
      echo "Native Rattle compiler missing. Finish its bootstrap, or explicitly choose ./verify.sh compat." >&2
      exit 1
    }
    ;;
  compat) echo "Compatibility run using rustc. No native Rattle verdict." ;;
  *) exit 2 ;;
esac
(cd lean && lean -o Chunks.olean Chunks.lean)
./evidence/check-pump.sh
bash evidence/check-chunk-stream.sh
bash evidence/check-expect.sh
bash evidence/check-outstanding.sh
python -u tla/check.py
python -u tla/check-duplex.py
python -u tla/check-pool.py
bash evidence/check-handoff.sh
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
python evidence/check-switch-screen.py
python generate.py
bash direct/prove.sh
python -u evidence/check-request-fields.py
(cd direct/blood && blood check && blood lint)
python -u evidence/check-blood-repeat.py --install
python -u evidence/check-dotnet-repeat.py
./verify-cil.sh
(cd lean && LEAN_PATH=$PWD lean Connection.lean)
lean --run lean/Policy.lean > ../scratch/lean-modes
dotnet kestrel/bin/Release/net11.0/Wire.dll policy > ../scratch/csharp-modes
diff -u ../scratch/{lean,csharp}-modes
echo "48 C# policy outputs agree with Lean"
(cd blood-http && blood check && blood test coding_tests.blood && blood lint main.blood exchange.blood stream.blood transport.blood policy.blood coding_table.blood coding_tests.blood && blood build -o wire)
if [[ ${1:-native} == native ]]; then
  python evidence/check-rattle-plan.py
  (cd rattle && bazel --output_user_root="$XDG_CACHE_HOME/bazel" --batch build :wire)
  cmp rattle/bazel-bin/wire.verdict rattle/bazel-bin/wire
  python -u evidence/check-native-grant.py
  python -u evidence/check-native-grant.py --lines
  python -u evidence/check-native-grant.py --framing
  python -u evidence/check-native-grant.py --chain
  python -u evidence/check-native-grant.py --reset
  python -u evidence/check-request-weak.py
  sha256sum ../.tools/rattle/rattle/build/rattle rattle/bazel-bin/wire
  export RATTLE_EXE=rattle/bazel-bin/wire
else
  rustc --edition=2024 -A dead_code --test rattle/compat_tests.rs -o rattle/tests
  rattle/tests
  rustc --edition=2024 -A dead_code rattle/src/main.rs -o rattle/compat
  export RATTLE_EXE=rattle/compat
fi
dotnet direct/csharp/bin/Release/net11.0/Direct.dll policy > ../scratch/direct-modes
direct/blood/wire policy > ../scratch/blood-modes
diff -u ../scratch/{lean,direct}-modes
diff -u ../scratch/{lean,blood}-modes
echo "48 direct .NET and Blood decisions each agree with Lean"
"$RATTLE_EXE" policy > ../scratch/rattle-modes
diff -u ../scratch/{lean,rattle}-modes
echo "48 decisions from $RATTLE_EXE agree with Lean"
python -u request_checks.py
python -u duplex_checks.py
Logging__LogLevel__Default=Warning python -u interop.py
Logging__LogLevel__Default=Warning python -u stream_checks.py
python -u deadline_checks.py
python -u phase_checks.py
python -u evidence/check-teardown.py
python -u evidence/check-clock.py
python -u evidence/length-demo.py
python -u responses.py
python -u client_pipeline.py
python -u pipeline_model_checks.py
python -u reuse_model_checks.py
python -u reframe_model_checks.py
python -u dispatch_checks.py
python -u notice_checks.py
python -u grant_checks.py
python -u pool_checks.py
python -u evidence/check-grant-count.py
python -u continue_model_checks.py
python -u tla/check-upload-race.py --replay
python -u interrupted_checks.py
python -u tla/check-source-end.py --replay
python -u evidence/check-writer.py
python -u evidence/check-grant.py "${1:-native}"
python -u evidence/check-notice.py
python -u evidence/check-interim-close.py "${1:-native}"
python -u evidence/check-dispatch.py "${1:-native}"
python -u retry_checks.py
python -u handoff_checks.py
python -u switch_model_checks.py
python -u upgrade_checks.py
python -u switch_intent.py
python -u evidence/check-intent.py
python -u evidence/check-upgrade.py
python -u reply_errors.py
python -u download_checks.py
Logging__LogLevel__Default=Warning python -u upload_checks.py
python -u direct_checks.py
python -u chunk_stream_checks.py
lean lean/FixedDrain.lean
python -u stream_boundary_checks.py
python -u tla/check-after-final.py --replay
python -u drain_checks.py
python -u evidence/check-eof.py
python -u head_eof_checks.py
python -u evidence/check-head-eof.py
python -u literal_checks.py
python -u evidence/check-literal.py
python -u evidence/check-tunnel-order.py
python -u transfer_checks.py
python -u regroup_checks.py --cuts-only
python -u section_checks.py
python -u field_wire_checks.py
python -u line_checks.py
python -u extension_checks.py
python -u evidence/check-ext.py "${1:-native}"
python -u evidence/check-chunk-caller.py
python -u version_checks.py
python -u method_checks.py
python -u reset_checks.py
python -u evidence/check-methods.py
python -u condition_checks.py
python -u evidence/check-conditions.py
python -u validator_checks.py
python -u evidence/check-century.py "${1:-native}"
python -u range_checks.py
python -u evidence/check-range-spans.py "${1:-native}"
python -u range_client_checks.py
python -u evidence/check-range-order.py
python -u evidence/check-range-budget.py
python -u evidence/check-delivery.py
python -u evidence/check-delivery-peers.py "${1:-native}"
python -u trailer_checks.py
python -u preference_checks.py
python -u invitation_checks.py
python -u evidence/check-invitation.py
python -u date_checks.py
python -u metadata_checks.py
./blood-tests.sh
./check.sh
(cd blood && blood test && blood check && blood lint && blood build -o frame)
python regression.py
bash evidence/check-trailer-pairs.sh --live
