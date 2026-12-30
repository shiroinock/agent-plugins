#!/usr/bin/env bash
# /proc で自分のプロセスを見る
[ "$(uname -s)" != Darwin ] || PATH=/usr/bin:/bin:/usr/sbin:/sbin
export LC_ALL=C
d=$(mktemp -d "${TMPDIR:-/tmp}/osdiff.XXXXXX") && cd "$d" || exit 1
trap 'rm -rf "$d"' EXIT
if [ -r "/proc/$$/stat" ]; then echo "/proc/<PID>/stat: 読める"; else echo "/proc/<PID>/stat: 無い"; fi
