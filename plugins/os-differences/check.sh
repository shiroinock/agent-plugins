#!/usr/bin/env bash
# いまの OS で checks/ を全部動かし、expected/<os>/ と比べる。--write で、いまの OS の expected を書く。
# macOS 標準の bash 3.2 でも動く書き方にする
set -u
[ "$(uname -s)" != Darwin ] || PATH=/usr/bin:/bin:/usr/sbin:/sbin
export LC_ALL=C
root=$(cd "$(dirname "$0")" && pwd -P) || exit 1

case $(uname -s) in
Darwin) os=macos other=linux ;;
Linux) os=linux other=macos ;;
*) echo "Linux と macOS だけで動く" >&2; exit 2 ;;
esac
write=
case ${1-} in
'') ;;
--write) write=1 ;;
*) echo "使い方: check.sh [--write]" >&2; exit 2 ;;
esac

ok=0 bad=0 yet=0 none=0

# 項目(references の {#id})と checks/ が、1対1でそろっているか
ids=$(sed -n 's/^## .*{#\([a-z0-9-]*\)}$/\1/p' "$root"/skills/os-differences/references/*.md | sort)
scripts=$(for f in "$root"/checks/*.sh; do basename "$f" .sh; done | sort)
if [ "$ids" != "$scripts" ]; then
  echo "そろっていない: references の id と checks/ のファイル"
  diff <(echo "$ids") <(echo "$scripts")
  bad=$((bad + 1))
fi

[ -z "$write" ] || mkdir -p "$root/expected/$os"
for f in "$root"/checks/*.sh; do
  id=$(basename "$f" .sh)
  want=$root/expected/$os/$id.txt
  if ! got=$(bash "$f"); then
    echo "落ちた: checks/$id.sh"
    bad=$((bad + 1))
    continue
  fi
  case $got in
  "道具が無い: "*)
    echo "見ていない: $id($got)"
    none=$((none + 1))
    continue
    ;;
  esac
  [ -z "$write" ] || printf '%s\n' "$got" >"$want"
  if [ ! -e "$want" ]; then
    yet=$((yet + 1))
  elif [ "$got" = "$(cat "$want")" ]; then
    ok=$((ok + 1))
  else
    echo "違う: $id(- が expected/$os、+ がいまの結果)"
    diff -u "$want" <(printf '%s\n' "$got") | sed 1,2d
    bad=$((bad + 1))
  fi
  # 両方の OS で同じなら、載せる線(結果がほんとうに違う)に合わない
  if [ -e "$want" ] && cmp -s "$want" "$root/expected/$other/$id.txt"; then
    echo "両方の OS で同じ結果: $id"
  fi
done
echo "$os: 合う $ok・違う $bad・まだ $yet・見ていない $none"
[ "$bad" = 0 ]
