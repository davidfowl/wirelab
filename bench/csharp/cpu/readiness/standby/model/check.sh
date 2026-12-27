#!/usr/bin/env bash
set -eu
jar=$(realpath "${1:?pass the path to tla2tools.jar}")
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
cp "$(dirname "$0")/Credits.tla" "$tmp/"
cd "$tmp"
for broken in FALSE TRUE; do
    cat > Credits.cfg <<EOF
SPECIFICATION Spec
CONSTANT QueueOnly = $broken
INVARIANTS Capacity Coverage
PROPERTY Progress
EOF
    echo "QueueOnly=$broken"
    status=0
    java -Djava.io.tmpdir="$tmp" -Xmx96m -XX:+UseParallelGC -cp "$jar" tlc2.TLC \
        -workers 1 -fp 0 -seed 42 -cleanup Credits > run.log 2>&1 || status=$?
    cat run.log
    if [[ $broken == FALSE ]]; then
        [[ $status == 0 ]]
        grep -q 'No error has been found' run.log
    else
        [[ $status != 0 ]]
        grep -Fq 'Invariant Coverage is violated' run.log
    fi
done
