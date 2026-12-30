#!/usr/bin/env bash
# まだ無いファイルの場所を readlink -f で聞く
[ "$(uname -s)" != Darwin ] || PATH=/usr/bin:/bin:/usr/sbin:/sbin
export LC_ALL=C
d=$(mktemp -d "${TMPDIR:-/tmp}/osdiff.XXXXXX") && cd "$d" || exit 1
trap 'rm -rf "$d"' EXIT
for c in readlink; do command -v "$c" >/dev/null 2>&1 || { echo "道具が無い: $c"; exit 0; }; done
if readlink -f ./missing >/dev/null 2>&1; then
  echo "readlink -f <無いファイル>: 場所を返す"
else
  echo "readlink -f <無いファイル>: 失敗する"
fi
want=$(pwd -P)/missing
got=$(cd "$(dirname ./missing)" && pwd -P)/$(basename ./missing)
[ "$got" = "$want" ] && echo "避け方(親のフォルダで pwd -P): 場所を返す"
