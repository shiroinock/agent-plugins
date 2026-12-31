#!/usr/bin/env bash
# PTY に 2000 行を書き、読む側をわざと遅らせて、改行がどう届くかを見る
[ "$(uname -s)" != Darwin ] || PATH=/usr/bin:/bin:/usr/sbin:/sbin
export LC_ALL=C
d=$(mktemp -d "${TMPDIR:-/tmp}/osdiff.XXXXXX") && cd "$d" || exit 1
trap 'rm -rf "$d"' EXIT
for c in perl; do command -v "$c" >/dev/null 2>&1 || { echo "道具が無い: $c"; exit 0; }; done
perl -MFcntl -e '
  sysopen(my $m, "/dev/ptmx", O_RDWR | O_NOCTTY) or die "ptmx: $!";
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
  my $want = join "", map "line-$_\n", 0 .. 1999;
  my $pid = fork // die;
  if (!$pid) {
    close $m;
    for (my $at = 0; $at < length $want;) { $at += syswrite($s, $want, 11, $at) // die }
    exit 0;
  }
  my $got = "";
  local $SIG{ALRM} = sub { kill 9, $pid; die "終わらない\n" };
  alarm 60;
  while ($got !~ /line-1999\r*\n/) {
    select undef, undef, undef, 0.003;
    sysread($m, $got, 8192, length $got) or die "読めない: $!";
  }
  waitpid $pid, 0;
  my $extra = $got =~ /\r\r\n/;
  $got =~ tr/\r//d;
  print "改行に余分な \\r: ", ($extra ? "入る" : "入らない"), "\n";
  print "\\r を除いた中身: ", ($got eq $want ? "同じ" : "違う"), "\n";'
