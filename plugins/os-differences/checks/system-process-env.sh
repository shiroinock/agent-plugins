#!/usr/bin/env bash
# OS に付いてくる sleep に環境変数を渡して、外から読む
[ "$(uname -s)" != Darwin ] || PATH=/usr/bin:/bin:/usr/sbin:/sbin
export LC_ALL=C
d=$(mktemp -d "${TMPDIR:-/tmp}/osdiff.XXXXXX") && cd "$d" || exit 1
trap 'rm -rf "$d"' EXIT
for c in ps sleep; do command -v "$c" >/dev/null 2>&1 || { echo "道具が無い: $c"; exit 0; }; done
OSDIFF_MARK=1 sleep 5 &
pid=$!
# 立ち上がって sleep に替わるまで待つ
n=0
while [ $n -lt 50 ]; do
  case $(ps -o comm= -p $pid) in *sleep) break ;; esac
  sleep 0.02
  n=$((n + 1))
done
if [ "$(uname -s)" = Darwin ]; then
  got=$(ps -E -ww -o command= -p $pid)
else
  got=$(tr '\0' ' ' <"/proc/$pid/environ")
fi
case $got in
*OSDIFF_MARK=1*) echo "動いている sleep の環境変数: 読める" ;;
*) echo "動いている sleep の環境変数: 読めない" ;;
esac
kill $pid
wait $pid 2>/dev/null
exit 0
