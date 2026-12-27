#!/usr/bin/env bash
set -eu
jar=$(realpath "${1:?pass the path to tla2tools.jar}")
pin=936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88
[[ $(sha256sum "$jar" | cut -d' ' -f1) == "$pin" ]] || { echo "Use the pinned TLC jar" >&2; exit 1; }
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
cp "$(dirname "$0")/Churn.tla" "$tmp/"
cd "$tmp"
for double in FALSE TRUE; do
    cat > Churn.cfg <<EOF
SPECIFICATION Spec
CONSTANT Double = $double
INVARIANTS Bound Balance Capacity
PROPERTY Progress
EOF
    status=0
    java -Djava.io.tmpdir="$tmp" -Xmx96m -XX:+UseSerialGC -XX:TieredStopAtLevel=1 -cp "$jar" tlc2.TLC \
        -workers 1 -fp 0 -seed 42 -cleanup Churn > run.log 2>&1 || status=$?
    cat run.log
    if [[ $double == FALSE ]]; then
        [[ $status == 0 ]]
        grep -q 'No error has been found' run.log
    else
        [[ $status != 0 ]]
        grep -Fq 'Invariant Bound is violated' run.log
        grep -Fq 'retired = 2' run.log
    fi
done
