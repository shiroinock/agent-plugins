#!/usr/bin/env bash
# /tmp をリンクをたどって見る
[ "$(uname -s)" != Darwin ] || PATH=/usr/bin:/bin:/usr/sbin:/sbin
export LC_ALL=C
d=$(mktemp -d "${TMPDIR:-/tmp}/osdiff.XXXXXX") && cd "$d" || exit 1
trap 'rm -rf "$d"' EXIT
echo "/tmp の本当の場所: $(cd /tmp && pwd -P)"
