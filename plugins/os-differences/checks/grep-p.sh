#!/usr/bin/env bash
# grep -P(Perl の正規表現)で探す
[ "$(uname -s)" != Darwin ] || PATH=/usr/bin:/bin:/usr/sbin:/sbin
export LC_ALL=C
d=$(mktemp -d "${TMPDIR:-/tmp}/osdiff.XXXXXX") && cd "$d" || exit 1
trap 'rm -rf "$d"' EXIT
echo a1 >f
if grep -qP 'a\d' f 2>/dev/null; then echo "grep -P: 使える"; else echo "grep -P: 使えない"; fi
grep -qE 'a[0-9]' f && echo "避け方(grep -E と [0-9]): 使える"
