#!/usr/bin/env bash
# 大文字と小文字だけが違う名前で、2つ作る
[ "$(uname -s)" != Darwin ] || PATH=/usr/bin:/bin:/usr/sbin:/sbin
export LC_ALL=C
d=$(mktemp -d "${TMPDIR:-/tmp}/osdiff.XXXXXX") && cd "$d" || exit 1
trap 'rm -rf "$d"' EXIT
echo 1 >Readme
echo 2 >README
echo "Readme と README を作ったあとのファイルの数: $(ls | grep -c .)"
echo "Readme の中身: $(cat Readme)"
