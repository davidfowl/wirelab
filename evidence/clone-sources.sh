#!/usr/bin/env bash
# Populate only the source areas used for comparison. A normal submodule
# update still works, and existing full checkouts keep their own settings.
set -euo pipefail
cd "$(dirname "$0")/.."
python evidence/check-citations.py --pins-only
while read -r repo paths revision; do
    dir="comparison/sources/${repo##*/}"
    git submodule init -- "$dir"
    if [[ ! -e "$dir/.git" && ! -d "$(git rev-parse --git-path "modules/$dir")" ]]; then
        url=$(git config --get "submodule.$dir.url")
        git clone --no-checkout --filter=blob:none --depth=1 "$url" "$dir"
        git submodule absorbgitdirs -- "$dir"
        IFS=, read -ra folders <<<"$paths"
        git -C "$dir" sparse-checkout set --cone "${folders[@]}"
        if [[ $(git -C "$dir" rev-parse HEAD) != "$revision" ]]; then
            git -C "$dir" fetch --no-tags --depth=1 --filter=blob:none origin "$revision"
        fi
        git -C "$dir" checkout --detach "$revision"
    else
        git submodule update --init --depth=1 -- "$dir"
    fi
done <evidence/sources.lock
