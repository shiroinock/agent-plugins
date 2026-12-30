#!/usr/bin/env bash
# git grep -E で、語の境目の \b を使う
[ "$(uname -s)" != Darwin ] || PATH=/usr/bin:/bin:/usr/sbin:/sbin
export LC_ALL=C
d=$(mktemp -d "${TMPDIR:-/tmp}/osdiff.XXXXXX") && cd "$d" || exit 1
trap 'rm -rf "$d"' EXIT
for c in git; do command -v "$c" >/dev/null 2>&1 || { echo "道具が無い: $c"; exit 0; }; done
# 開発ツールの無い Mac で /usr/bin/git を呼ぶと、入れるかを聞く窓が出るので、先に確かめる
if [ "$(uname -s)" = Darwin ] && ! xcode-select -p >/dev/null 2>&1; then echo "道具が無い: git"; exit 0; fi
export HOME="$d" GIT_CONFIG_NOSYSTEM=1
echo 'a foo b' >f
if git grep -qE --no-index '\bfoo\b' -- f 2>/dev/null; then echo "git grep -E '\\bfoo\\b': 当たる"; else echo "git grep -E '\\bfoo\\b': 当たらない"; fi
git grep -qwE --no-index foo -- f && echo "避け方(git grep -w): 当たる"
