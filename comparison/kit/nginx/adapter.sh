#!/bin/sh
# usage: adapter.sh NGINX_BINARY WORK_DIRECTORY PORT
set -eu
here=$(dirname "$0")
mkdir -p "$2/items" "$2/logs"
sed "s/@PORT@/$3/" "$here/nginx.conf.in" > "$2/nginx.conf"
exec "$1" -p "$2/" -c "$2/nginx.conf"
