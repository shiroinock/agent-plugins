#!/usr/bin/env bash
# X のうしろに拡張子を付けて mktemp を呼ぶ
[ "$(uname -s)" != Darwin ] || PATH=/usr/bin:/bin:/usr/sbin:/sbin
export LC_ALL=C
d=$(mktemp -d "${TMPDIR:-/tmp}/osdiff.XXXXXX") && cd "$d" || exit 1
trap 'rm -rf "$d"' EXIT
name=$(basename "$(mktemp "$d/x.XXXXXX.txt" 2>/dev/null)")
if [ "$name" = x.XXXXXX.txt ]; then
  echo "mktemp x.XXXXXX.txt: X のままの名前になる"
else
  echo "mktemp x.XXXXXX.txt: X が置き換わる"
fi
t=$(mktemp -d "$d/x.XXXXXX") && : >"$t/x.txt" && echo "避け方(mktemp -d の中に x.txt を作る): 作れる"
