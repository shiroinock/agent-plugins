#!/usr/bin/env bash
# いろいろな長さの場所に Unix ソケットを作る
[ "$(uname -s)" != Darwin ] || PATH=/usr/bin:/bin:/usr/sbin:/sbin
export LC_ALL=C
d=$(mktemp -d "${TMPDIR:-/tmp}/osdiff.XXXXXX") && cd "$d" || exit 1
trap 'rm -rf "$d"' EXIT
for c in perl; do command -v "$c" >/dev/null 2>&1 || { echo "道具が無い: $c"; exit 0; }; done
perl -MSocket -e '
  $SIG{__WARN__} = sub {};
  for my $n (103, 107, 109) {
    my $p = "s" x $n;
    socket(my $s, AF_UNIX, SOCK_STREAM, 0) or die;
    my $a = eval { pack_sockaddr_un($p) };
    my $ok = $a && bind($s, $a) && -e $p;
    print "$n バイトの場所: ", ($ok ? "作れる" : "作れない"), "\n";
    unlink glob "s*";
  }'
