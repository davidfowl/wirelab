#!/usr/bin/env bash
# Build every server that bench.scale.run compares, on a hosted Linux x64 runner.
# Run after setup-dotnet.sh and scripts/ci/tools.sh blood, from the repository root.
set -euo pipefail
source env.sh
out=${1:?Pass a new output directory}
mkdir -p "$out"
sudo apt-get update -qq
sudo apt-get install -y --no-install-recommends clang libpcre2-dev zlib1g-dev

node=node-v24.22.3-linux-x64
curl -fsSL --retry 2 -o "$out/node.tar.xz" "https://nodejs.org/dist/v24.22.3/$node.tar.xz"
echo "4f2b175a6d53a5c617a80dba2676238a0688cef28c6da4eba35c7d844e66fcfb  $out/node.tar.xz" | sha256sum --check
tar -xf "$out/node.tar.xz" -C "$out"
ln -sf "$out/$node/bin/node" ../.tools/bin/node

git submodule update --init --depth 1 -- comparison/sources/nginx
bash comparison/boundary/build-nginx.sh comparison/sources/nginx "$out/nginx"
go build -o "$out/go-origin" comparison/boundary/origin.go
dotnet build comparison/boundary/csharp -c Release -p:UseSharedCompilation=false
dotnet build comparison/boundary/kestrel -c Release -p:UseSharedCompilation=false
(cd comparison/boundary/blood && blood build -o store)
src/c/build.sh
# The native compiler has no download yet (docs/guide.md), so these come from rustc.
scripts/ci/rattle-rustc.sh
