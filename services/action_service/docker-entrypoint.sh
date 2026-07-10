#!/bin/sh
set -eu

# Work on a container-local SQLite copy. This prevents Windows bind-mount file
# locks and WAL/SHM sidecar files from interfering with read-only RCA queries.
mkdir -p /runtime
cp /source-data/demo.db /runtime/demo.db

exec "$@"
