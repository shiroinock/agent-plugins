#!/usr/bin/env bash
# sed -i で、ファイルを直に書き換える
[ "$(uname -s)" != Darwin ] || PATH=/usr/bin:/bin:/usr/sbin:/sbin
export LC_ALL=C
d=$(mktemp -d "${TMPDIR:-/tmp}/osdiff.XXXXXX") && cd "$d" || exit 1
trap 'rm -rf "$d"' EXIT
echo a >f
if sed -i 's/a/b/' f 2>/dev/null; then echo "sed -i 's/a/b/' f: $(cat f)"; else echo "sed -i 's/a/b/' f: 失敗する"; fi
echo a >g
sed -i.bak 's/a/b/' g && rm g.bak
echo "避け方(sed -i.bak のあとで .bak を消す): $(cat g)"
