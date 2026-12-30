#!/usr/bin/env bash
# #! の行に、引数を2つ書く
[ "$(uname -s)" != Darwin ] || PATH=/usr/bin:/bin:/usr/sbin:/sbin
export LC_ALL=C
d=$(mktemp -d "${TMPDIR:-/tmp}/osdiff.XXXXXX") && cd "$d" || exit 1
trap 'rm -rf "$d"' EXIT
for c in printf; do command -v "$c" >/dev/null 2>&1 || { echo "道具が無い: $c"; exit 0; }; done
p=$(type -P printf) || { echo "道具が無い: printf"; exit 0; }
printf '#!%s [%%s] x\n' "$p" >s
chmod +x s
case $(./s) in
"[x]"*) echo "#! の行の2つの引数: 分けて渡る" ;;
*) echo "#! の行の2つの引数: 1つにまとまって渡る" ;;
esac
