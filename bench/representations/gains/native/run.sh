#!/usr/bin/env bash
# Run from the report checkout with the two clean trees as siblings.
set -euo pipefail
before=$(realpath "${1:?baseline checkout}")
after=$(realpath "${2:?candidate checkout}")
out=$(realpath -m "${3:?new results directory}")
cd "$(dirname "$0")/../../../.."
source env.sh
m=bench.representations
server_cpu=${SERVER_CPU:-4}
client_cpu=${CLIENT_CPU:-3}

clean_tree() {
    test "$(git -C "$1" rev-parse HEAD)" = "$2"
    test -z "$(git -C "$1" status --porcelain --untracked-files=normal)"
}
clean_tree "$before" fc62fa15cc488ab87e4aaf76fb59d23b24ccb263
clean_tree "$after" 3df935bb050d78f93f70f7b9bb2984f687b96d04
echo "f33002fbf311d44a0c1d4df229dbcbed5bdb06e401a992fb12f615fdc35747e0  ../.tools/rattle/rattle/build/rattle" | sha256sum -c -
mkdir "$out"

for tree in "$before" "$after"; do
    (
        cd "$tree"
        source env.sh
        python -B evidence/check-rattle-plan.py
        targets=(wire hello store handler_checks client_example activation duplex_progress)
        (cd src/rattle && bazel --output_user_root="$XDG_CACHE_HOME/bazel" --batch build --jobs=3 "${targets[@]/#/:}")
        for target in "${targets[@]}"; do
            cmp "src/rattle/bazel-bin/$target.verdict" "src/rattle/bazel-bin/$target"
        done
        sha256sum src/rattle/bazel-bin/{wire,hello}
        python -B evidence/check-rattle-borrow.py
        export RATTLE_EXAMPLE=src/rattle/bazel-bin/hello RATTLE_EXE=src/rattle/bazel-bin/wire
        for suite in consumers handlers framing_edges early_refusal client_framing chunk_metadata boundaries; do
            python -B -u -m "tests.library.$suite" rattle
        done
        python -B -u -m tests.library.body_budget "Native Rattle"
    )
    python -B -m "$m.gains.native.representations" "$tree"
done

# The specialized benchmark consumers have no verdict. Only use them for
# checked comparisons after verifying the two standard builds above.
(
    cd "$after"
    source env.sh
    python -B -m "$m.gains.build" "$before" "$out" --mode native
    for version in before after; do
        test -x "$out/$version/native"
        sha256sum "$out/$version/native"
        python -B -m "$m.specialize.check" "$out/$version" native
    done
    python -B -m "$m.paths.check" "$out" native
    taskset -c "$client_cpu" python -B -m "$m.gains.run" "$out" native --server-cpu "$server_cpu" > "$out/all.csv"
    taskset -c "$client_cpu" python -B -m "$m.gains.run" "$out" native --server-cpu "$server_cpu" \
        --rounds 128 --cases small wide one large mixed > "$out/current.csv"
    taskset -c "$server_cpu" python -B -m "$m.gains.control" "$out" native --identical > "$out/identical.csv"
    taskset -c "$server_cpu" python -B -m "$m.gains.control" "$out" native > "$out/interleaved.csv"
)
python -B -m "$m.gains.native.report" "$out"
