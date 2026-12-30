#!/usr/bin/env bash
# 待たない(O_NONBLOCK)ソケットで受けた接続の、待ち方を見る
[ "$(uname -s)" != Darwin ] || PATH=/usr/bin:/bin:/usr/sbin:/sbin
export LC_ALL=C
d=$(mktemp -d "${TMPDIR:-/tmp}/osdiff.XXXXXX") && cd "$d" || exit 1
trap 'rm -rf "$d"' EXIT
for c in perl; do command -v "$c" >/dev/null 2>&1 || { echo "道具が無い: $c"; exit 0; }; done
perl -MSocket -MFcntl -e '
  my ($l, $c, $s);
  socket($l, AF_UNIX, SOCK_STREAM, 0) && bind($l, pack_sockaddr_un("l")) && listen($l, 1) or die;
  fcntl($l, F_SETFL, fcntl($l, F_GETFL, 0) | O_NONBLOCK) or die;
  socket($c, AF_UNIX, SOCK_STREAM, 0) && connect($c, pack_sockaddr_un("l")) or die;
  accept($s, $l) or die;
  print "受けた接続の O_NONBLOCK: ", (fcntl($s, F_GETFL, 0) & O_NONBLOCK ? "付いている" : "付いていない"), "\n";'
