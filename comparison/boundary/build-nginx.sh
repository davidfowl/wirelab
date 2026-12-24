#!/usr/bin/env bash
# Build the pinned source in an empty directory without modifying the checkout.
set -euo pipefail
source_dir=${1:?Pass a local nginx Git checkout}
build_dir=${2:?Pass a new build directory}
revision=52f869bc2629281372a8cf5756881d467afec23b
mkdir "$build_dir"
git -C "$source_dir" archive "$revision" auto conf src | tar -x -C "$build_dir"
cd "$build_dir"
./auto/configure --with-http_dav_module --without-http_rewrite_module --without-http_gzip_module --with-cc-opt=-g0
make -f objs/Makefile -j2 objs/nginx
objs/nginx -v
