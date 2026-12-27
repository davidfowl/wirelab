#!/usr/bin/env bash
set -eu
jar=$(realpath "${1:?pass the path to tla2tools.jar}")
echo "936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88  $jar" | sha256sum -c -
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
cp "$(dirname "$0")"/Receive.tla "$tmp/"
cd "$tmp"
for fault in none drop retain; do
    echo "Fault=$fault"
    cat > Receive.cfg <<EOF
SPECIFICATION Spec
CONSTANT Fault = "$fault"
INVARIANTS Returned Owned
PROPERTY Progress
EOF
    status=0
    java -Xmx96m -XX:ActiveProcessorCount=1 -XX:TieredStopAtLevel=1 -Djava.io.tmpdir="$tmp" \
        -cp "$jar" tlc2.TLC -workers 1 -fp 0 -seed 1 Receive > run.log 2>&1 || status=$?
    cat run.log
    case "$fault" in
        none) [[ $status == 0 ]] && grep -q 'No error has been found' run.log ;;
        drop) [[ $status != 0 ]] && grep -q 'Temporal properties were violated' run.log ;;
        retain) [[ $status != 0 ]] && grep -q 'Invariant Returned is violated' run.log ;;
    esac || exit 1
done
