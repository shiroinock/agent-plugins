#!/usr/bin/env bash
# sh の echo -n で、改行なしに書く
[ "$(uname -s)" != Darwin ] || PATH=/usr/bin:/bin:/usr/sbin:/sbin
export LC_ALL=C
d=$(mktemp -d "${TMPDIR:-/tmp}/osdiff.XXXXXX") && cd "$d" || exit 1
trap 'rm -rf "$d"' EXIT
echo "sh の echo -n x: $(sh -c 'echo -n x')"
echo "避け方(printf %s x): $(sh -c 'printf %s x')"
