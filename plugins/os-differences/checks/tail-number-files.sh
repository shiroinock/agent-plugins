#!/usr/bin/env bash
# tail -1 に、ファイルを2つ渡す
[ "$(uname -s)" != Darwin ] || PATH=/usr/bin:/bin:/usr/sbin:/sbin
export LC_ALL=C
d=$(mktemp -d "${TMPDIR:-/tmp}/osdiff.XXXXXX") && cd "$d" || exit 1
trap 'rm -rf "$d"' EXIT
echo 1 >a
echo 2 >b
if tail -1 a b >/dev/null 2>&1; then echo "tail -1 a b: 通る"; else echo "tail -1 a b: 失敗する"; fi
if tail -n 1 a b >/dev/null 2>&1; then echo "避け方(tail -n 1 a b): 通る"; fi
