#!/usr/bin/env bash
# 「が」の1文字の形と、「か」+濁点の形の名前で、2つ作る
[ "$(uname -s)" != Darwin ] || PATH=/usr/bin:/bin:/usr/sbin:/sbin
export LC_ALL=C
d=$(mktemp -d "${TMPDIR:-/tmp}/osdiff.XXXXXX") && cd "$d" || exit 1
trap 'rm -rf "$d"' EXIT
echo 1 >"$(printf '\343\201\214')"
echo 2 >"$(printf '\343\201\213\343\202\231')"
set -- *
echo "合成した名前と分けた名前で作ったあとのファイルの数: $#"
