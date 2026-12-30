#!/usr/bin/env bash
# set -u のもとで、空の配列を広げる
[ "$(uname -s)" != Darwin ] || PATH=/usr/bin:/bin:/usr/sbin:/sbin
export LC_ALL=C
d=$(mktemp -d "${TMPDIR:-/tmp}/osdiff.XXXXXX") && cd "$d" || exit 1
trap 'rm -rf "$d"' EXIT
if bash -uc 'a=(); set -- "${a[@]}"' 2>/dev/null; then echo '"${a[@]}": 通る'; else echo '"${a[@]}": 失敗する'; fi
if bash -uc 'a=(); set -- ${a[@]+"${a[@]}"}; [ $# = 0 ]' 2>/dev/null; then echo '避け方(${a[@]+"${a[@]}"}): 通る'; fi
