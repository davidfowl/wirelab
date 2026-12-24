#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
archive=scratch/go1.27.5.linux-amd64.tar.gz
curl -fLsS --retry 2 "https://go.dev/dl/${archive##*/}" -o "$archive"
echo "174b28eaedab04ef98bf14ee72d24122d14f66fcde618c76028b61d9f88fff91  $archive" | sha256sum -c -
mkdir -p .tools/go1275
tar -C .tools/go1275 -xzf "$archive"
