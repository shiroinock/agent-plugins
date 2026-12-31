#!/usr/bin/env bash
# 16 のプロセスで、PTY の親の側(/dev/ptmx)を同時に開いて閉じるのを繰り返し、断られるかを見る
[ "$(uname -s)" != Darwin ] || PATH=/usr/bin:/bin:/usr/sbin:/sbin
export LC_ALL=C
d=$(mktemp -d "${TMPDIR:-/tmp}/osdiff.XXXXXX") && cd "$d" || exit 1
trap 'rm -rf "$d"' EXIT
for c in perl; do command -v "$c" >/dev/null 2>&1 || { echo "道具が無い: $c"; exit 0; }; done
perl -MFcntl -e '
  # 断られるのは 1000 回に1回ほどなので、だれかが断られるか、全部で 96 万回開くまで続ける
  my @pids = map {
    my $pid = fork // die;
    if (!$pid) {
      for my $i (1 .. 60000) {
        last if $i % 100 == 0 && -e "refused";
        if (sysopen(my $m, "/dev/ptmx", O_RDWR | O_NOCTTY)) { close $m; next }
        open my $f, ">", "refused";
        last;
      }
      exit 0;
    }
    $pid;
  } 1 .. 16;
  waitpid $_, 0 for @pids;
  print "16 のプロセスで同時に PTY を開く: ", (-e "refused" ? "断られることがある" : "断られない"), "\n";'
