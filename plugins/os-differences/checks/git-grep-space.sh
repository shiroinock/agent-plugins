#!/usr/bin/env bash
# git grep と grep で、字下げと1文字の例を探す
[ "$(uname -s)" != Darwin ] || PATH=/usr/bin:/bin:/usr/sbin:/sbin
export LC_ALL=C
d=$(mktemp -d "${TMPDIR:-/tmp}/osdiff.XXXXXX") && cd "$d" || exit 1
trap 'rm -rf "$d"' EXIT
for c in git grep; do command -v "$c" >/dev/null 2>&1 || { echo "道具が無い: $c"; exit 0; }; done
# 開発ツールの無い Mac で /usr/bin/git を呼ぶと、入れるかを聞く窓が出るので、先に確かめる
if [ "$(uname -s)" = Darwin ] && ! xcode-select -p >/dev/null 2>&1; then echo "道具が無い: git"; exit 0; fi
export HOME="$d" GIT_CONFIG_NOSYSTEM=1
printf 'fn a()\n  fn b()\n' >f
for pattern in '^\s*fn ' '^[[:space:]]*fn '; do
  git_count=$(git grep -hcE --no-index "$pattern" -- f) || exit 1
  count=$(grep -cE "$pattern" f) || exit 1
  printf '%s: git grep -E %s件、grep -E %s件\n' "$pattern" "$git_count" "$count"
done

match() {
  if "$@"; then
    printf '当たる'
  else
    [ "$?" = 1 ] || return 1
    printf '当たらない'
  fi
}
for letter in s S w W d D; do
  case $letter in
    s) echo ' ' >f ;;
    w|S|D) echo x >f ;;
    W) echo '!' >f ;;
    d) echo 5 >f ;;
  esac
  pattern="\\$letter"
  git_result=$(match git grep -qE --no-index "$pattern" -- f) || exit 1
  result=$(match grep -qE "$pattern" f) || exit 1
  printf '%s: git grep -E %s、grep -E %s\n' "$pattern" "$git_result" "$result"
done
