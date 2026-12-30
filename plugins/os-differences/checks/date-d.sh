#!/usr/bin/env bash
# date で、秒の数を日付に直す
[ "$(uname -s)" != Darwin ] || PATH=/usr/bin:/bin:/usr/sbin:/sbin
export LC_ALL=C
d=$(mktemp -d "${TMPDIR:-/tmp}/osdiff.XXXXXX") && cd "$d" || exit 1
trap 'rm -rf "$d"' EXIT
for c in date perl; do command -v "$c" >/dev/null 2>&1 || { echo "道具が無い: $c"; exit 0; }; done
echo "date -u -d @0 +%Y: $(date -u -d @0 +%Y 2>/dev/null || echo 失敗する)"
echo "date -u -r 0 +%Y: $(date -u -r 0 +%Y 2>/dev/null || echo 失敗する)"
echo "避け方(perl の gmtime): $(perl -MPOSIX -e 'print strftime("%Y", gmtime 0)')"
