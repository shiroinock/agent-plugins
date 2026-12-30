#!/usr/bin/env bash
# UTF-8 のロケールで、UTF-8 でないバイトを tr に通す
[ "$(uname -s)" != Darwin ] || PATH=/usr/bin:/bin:/usr/sbin:/sbin
export LC_ALL=C
d=$(mktemp -d "${TMPDIR:-/tmp}/osdiff.XXXXXX") && cd "$d" || exit 1
trap 'rm -rf "$d"' EXIT
if printf '\377a\n' | LC_ALL=en_US.UTF-8 tr -d x >/dev/null 2>&1; then echo "UTF-8 のロケールの tr: 通る"; else echo "UTF-8 のロケールの tr: 失敗する"; fi
if printf '\377a\n' | LC_ALL=C tr -d x >/dev/null 2>&1; then echo "避け方(LC_ALL=C tr): 通る"; fi
