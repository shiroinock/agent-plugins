#!/usr/bin/env bash
# 16 のプロセスで、PTY を開いて閉じるのを同時に繰り返し、断られるかを見る(PTY を使い切って断られたのとは分ける)
[ "$(uname -s)" != Darwin ] || PATH=/usr/bin:/bin:/usr/sbin:/sbin
export LC_ALL=C
d=$(mktemp -d "${TMPDIR:-/tmp}/osdiff.XXXXXX") && cd "$d" || exit 1
trap 'rm -rf "$d"' EXIT
for c in perl; do command -v "$c" >/dev/null 2>&1 || { echo "道具が無い: $c"; exit 0; }; done
perl -MFcntl -e '
  # 親の側を開く。開けなければ undef。子の側も開くと、親の側だけのときより、ずっと断られやすい
  sub once {
    my $m;
    if (!sysopen($m, "/dev/ptmx", O_RDWR | O_NOCTTY)) {
      die "ptmx: $!" if abs($! + 0) != 6;
      return;
    }
    my $name;
    if ($^O eq "darwin") {
      my $b = "\0" x 128;
      ioctl($m, 0x20007454, 0) && ioctl($m, 0x20007452, 0) && ioctl($m, 0x40807453, $b) or die "pty: $!";
      ($name) = $b =~ /^([^\0]+)/;
    } else {
      my ($off, $n) = (pack("i", 0), pack("i", 0));
      ioctl($m, 0x40045431, $off) && ioctl($m, 0x80045430, $n) or die "pty: $!";
      $name = "/dev/pts/" . unpack("i", $n);
    }
    sysopen(my $s, $name, O_RDWR | O_NOCTTY) or die "$name: $!";
    return 1;
  }
  # だれかが断られるか、全部で 32 万回開くまで続ける
  my @pids = map {
    my $pid = fork // die;
    if (!$pid) {
      for my $i (1 .. 20000) {
        last if $i % 100 == 0 && -e "refused";
        next if once();
        open my $f, ">", "refused";
        last;
      }
      exit 0;
    }
    $pid;
  } 1 .. 16;
  my $bad = 0;
  for (@pids) { waitpid $_, 0; $bad ||= $? }
  die "途中で落ちた\n" if $bad;
  # 1つずつなら開ける(使い切ってはいない)
  for (1 .. 20) { once() or die "1つずつでも開けない\n" }
  print "16 のプロセスで同時に PTY を開く: ", (-e "refused" ? "断られることがある" : "断られない"), "\n";'
