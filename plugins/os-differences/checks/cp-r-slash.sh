#!/usr/bin/env bash
# 終わりに / を付けたフォルダを cp -R で写す
[ "$(uname -s)" != Darwin ] || PATH=/usr/bin:/bin:/usr/sbin:/sbin
export LC_ALL=C
d=$(mktemp -d "${TMPDIR:-/tmp}/osdiff.XXXXXX") && cd "$d" || exit 1
trap 'rm -rf "$d"' EXIT
mkdir src dst dst2
echo 1 >src/a
cp -R src/ dst
echo "cp -R src/ dst のあとの dst の中: $(ls dst)"
cp -R src/. dst2
echo "避け方(cp -R src/. dst2)のあとの dst2 の中: $(ls dst2)"
