#!/bin/sh
# Retry network-dependent build steps without changing what they install.
set -eu

for delay in 5 10 20; do
    if "$@"; then
        exit 0
    fi
    printf 'Build step failed; retrying in %ss: %s\n' "$delay" "$*" >&2
    sleep "$delay"
done
exec "$@"
