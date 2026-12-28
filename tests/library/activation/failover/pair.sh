#!/usr/bin/env bash
# Extract both revisions into a new work directory. Keep each worker with its own library.
set -euo pipefail
work=$(realpath "${1:?provide an empty work directory}")
probes=tests/library/activation
pins=$(python -B -c 'from tests.library.activation.failover.pressure import PINS; print(*PINS)')
for rev in $pins; do
    dest="$work/${rev:0:8}"
    mkdir "$dest"
    git archive "$rev" src/{blood,csharp,rattle} "$probes" global.json Directory.Build.props |
        tar -xC "$dest"
    echo "$rev" > "$dest/revision"
    printf 'Workspace { members: ["src/blood", "%s/blood"] }\n' "$probes" > "$dest/workspace.blood"
    (cd "$dest/$probes/blood" && blood build -o "$dest/blood")
    dotnet build "$dest/$probes/csharp" -c Release --disable-build-servers -p:PathMap="$dest=/_/wirelab" -o "$dest/csharp"
    dotnet "$dest/csharp/Activation.dll" --check

    if [[ -n ${2:-} ]]; then
        # Only allow the exact native artifacts used in the recorded run.
        cp "$2/${rev:0:8}"/activation{,.verdict} "$dest/"
        python -B - "$rev" "$dest" "$probes/failover/pressure.jsonl" <<'PYTHON'
from hashlib import sha256
import json
from pathlib import Path
import sys

revision, folder, archive = sys.argv[1:]
with open(archive) as stream:
    recorded = json.loads(next(stream))["builds"][revision]
for name in ("activation", "activation.verdict"):
    if sha256((Path(folder) / name).read_bytes()).hexdigest() != recorded[name]:
        raise SystemExit(f"supplied {name} differs from recorded {revision}")
PYTHON
    else
        # MODULE.bazel expects the pinned toolchain adjacent to the checkout.
        if [[ ! -e "$work/.tools" ]]; then ln -s "$(realpath ../.tools)" "$work/.tools"; fi
        (cd "$dest/src/rattle" &&
            bazel --output_user_root="$XDG_CACHE_HOME/bazel" --batch build --remote_download_outputs=all :activation &&
            cp bazel-bin/activation{,.verdict} "$dest/")
    fi
done
