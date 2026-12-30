#!/usr/bin/env bash
# Linux でよく使うコマンドが、はじめからあるか
[ "$(uname -s)" != Darwin ] || PATH=/usr/bin:/bin:/usr/sbin:/sbin
export LC_ALL=C
d=$(mktemp -d "${TMPDIR:-/tmp}/osdiff.XXXXXX") && cd "$d" || exit 1
trap 'rm -rf "$d"' EXIT
for c in timeout setsid flock nproc tac; do
  if command -v "$c" >/dev/null 2>&1; then echo "$c: ある"; else echo "$c: 無い"; fi
done
