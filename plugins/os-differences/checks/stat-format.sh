#!/usr/bin/env bash
# ファイルの大きさを stat で聞く
[ "$(uname -s)" != Darwin ] || PATH=/usr/bin:/bin:/usr/sbin:/sbin
export LC_ALL=C
d=$(mktemp -d "${TMPDIR:-/tmp}/osdiff.XXXXXX") && cd "$d" || exit 1
trap 'rm -rf "$d"' EXIT
for c in stat wc; do command -v "$c" >/dev/null 2>&1 || { echo "道具が無い: $c"; exit 0; }; done
printf 12345 >a
echo "stat -c %s: $(stat -c %s a 2>/dev/null || echo 失敗する)"
if [ "$(stat -f %z a 2>/dev/null)" = 5 ]; then echo "stat -f %z: 5"; else echo "stat -f %z: 大きさを返さない"; fi
echo "避け方(wc -c): $(($(wc -c <a)))"
