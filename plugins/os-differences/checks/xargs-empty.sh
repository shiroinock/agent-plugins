#!/usr/bin/env bash
# 空の入力を xargs に渡す
[ "$(uname -s)" != Darwin ] || PATH=/usr/bin:/bin:/usr/sbin:/sbin
export LC_ALL=C
d=$(mktemp -d "${TMPDIR:-/tmp}/osdiff.XXXXXX") && cd "$d" || exit 1
trap 'rm -rf "$d"' EXIT
for c in xargs; do command -v "$c" >/dev/null 2>&1 || { echo "道具が無い: $c"; exit 0; }; done
echo "空の入力で xargs echo ran: 「$(printf '' | xargs echo ran)」"
echo "避け方(xargs -r echo ran): 「$(printf '' | xargs -r echo ran)」"
