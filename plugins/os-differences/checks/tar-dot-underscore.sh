#!/usr/bin/env bash
# 拡張属性の付いたファイルを tar で固める
[ "$(uname -s)" != Darwin ] || PATH=/usr/bin:/bin:/usr/sbin:/sbin
export LC_ALL=C
d=$(mktemp -d "${TMPDIR:-/tmp}/osdiff.XXXXXX") && cd "$d" || exit 1
trap 'rm -rf "$d"' EXIT
for c in tar; do command -v "$c" >/dev/null 2>&1 || { echo "道具が無い: $c"; exit 0; }; done
echo 1 >a
# Linux の tar は、頼まなければ属性を入れないので、付けるのは macOS だけでよい
[ "$(uname -s)" != Darwin ] || xattr -w user.osdiff 1 a
look() { if grep -aq '\._a' "$1"; then echo "._a が入る"; else echo "a だけ"; fi; }
tar -cf plain.tar a
echo "tar -cf: $(look plain.tar)"
COPYFILE_DISABLE=1 tar -cf disabled.tar a
echo "避け方(COPYFILE_DISABLE=1): $(look disabled.tar)"
