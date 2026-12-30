#!/usr/bin/env bash
# wc -l の答えを、文字で比べる
[ "$(uname -s)" != Darwin ] || PATH=/usr/bin:/bin:/usr/sbin:/sbin
export LC_ALL=C
d=$(mktemp -d "${TMPDIR:-/tmp}/osdiff.XXXXXX") && cd "$d" || exit 1
trap 'rm -rf "$d"' EXIT
echo 1 >a
n=$(wc -l <a)
if [ "$n" = 1 ]; then echo "wc -l の答えは「1」と同じ文字か: 同じ"; else echo "wc -l の答えは「1」と同じ文字か: 違う(前に空白が付く)"; fi
[ "$n" -eq 1 ] && echo "避け方(-eq で比べる): 同じ"
