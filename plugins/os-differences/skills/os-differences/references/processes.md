# プロセス

## macOS には /proc が無い {#proc-fs}

- 起きること:`/proc/<PID>/stat`・`/proc/self/exe`・`/proc/cpuinfo` などを読むコードは、macOS では「無い」になる。
- 避け方:生きているかは `kill -0`、親や名前は `ps -o ppid= -o comm= -p <PID>` で見る。Rust などでは、macOS のほうを `proc_pidinfo`・`proc_pidpath` で書き分ける。
- 出典:<https://github.com/shiroinock/garenne/blob/main/crates/garenne/src/process.rs>

## macOS 標準のプログラムの環境変数は、外から読めない {#system-process-env}

- 起きること:環境変数に印を付けて、自分が立てたプロセスを探すやり方は、Linux では `/proc/<PID>/environ` で通る。macOS では、`/bin/sleep` のような OS に付いてくるものの環境が隠される。
- 避け方:立てたときに PID(とプロセスグループ)を覚えておく。印で探すなら、見つけられないものがある前提にする。
- 出典:<https://github.com/apple-oss-distributions/xnu/blob/main/bsd/kern/kern_sysctl.c> ・ <https://github.com/shiroinock/garenne/blob/main/crates/garenne/src/process.rs>

## #! の行の2つ以上の引数を、Linux は分けない {#shebang-args}

- 起きること:`#!/usr/bin/env bash -e` は、macOS では `bash` と `-e` に分かれて渡り、Linux では `bash -e` という1つの引数になって「そんなコマンドは無い」と落ちる。
- 避け方:引数は1つまでにする。`set -e` はスクリプトの中に書く。どうしても要るなら `#!/usr/bin/env -S bash -e`。
- 出典:<https://github.com/apple-oss-distributions/xnu/blob/main/bsd/man/man2/execve.2> ・ <https://man7.org/linux/man-pages/man2/execve.2.html>

## macOS の PTY は、読むのが遅れると改行に余分な \r を入れる {#pty-extra-cr}

- 起きること:PTY(疑似ターミナル)の出力を読むのが遅れてバッファがいっぱいになると、macOS では、改行の一部が `\r\n` でなく `\r\r\n` で届く。Linux では `\r\n` のまま。文字は抜けないが、`行\r\n` という並びを探すテストが「抜けた」と失敗する。読む側が追いつかないときに起き、機械が混むほど起きやすいので、たまに失敗するテストになる。
- 避け方:PTY から読んだものを比べるときは、改行の前の `\r` の並びを1つとみなして比べる(`\r+\n` を `\n` に置き換える)。行の途中の `\r`(進み具合の書き直しなど)は残す。中のプログラムを動かす側なら、`stty -onlcr` で改行の変換を止める。
- 出典:<https://github.com/apple-oss-distributions/xnu/blob/main/bsd/kern/tty.c>(`ttyoutput`。`\r` を入れたあとで `\n` が入らないと、改行をはじめからやり直す) ・ <https://github.com/shiroinock/garenne/pull/291>

## macOS は、同時に PTY を開くと、たまに断る {#pty-open-refused}

- 起きること:別々のプロセスが同時に PTY を開くと、macOS では `/dev/ptmx` を開くのが、たまに -6(`Unknown error: -6`)で失敗する。カーネルが同じ番号を2つに割り当てたときの、中の番号がそのまま出たもので、PTY の数が足りていても起きる。1台の Mac で測ると、4プロセスで約 12 万回中 16 回、16 プロセスで約 13 万回中 129 回。1つずつ順に開けば、約 6 万回で 0 回(1つのプロセスの中のスレッドどうしは測っていない)。
- 避け方:-6 なら、少し間を空け、回数の上限を決めて開き直す。6(`Device not configured`)は、上限(`sysctl kern.tty.ptmx_max`)まで使い切ったときの番号なので、まず閉じ忘れを見る。ただし、並べて動かしたテストが GitHub の macOS の CI で 6 を1回だけ出したことがあり、使い切ったとは考えにくい。わけは確かめていない。
- 出典:<https://github.com/apple-oss-distributions/xnu/blob/main/bsd/kern/tty_dev.c>(`ptcopen`。取り合えば `EREDRIVEOPEN`、使い切れば `ENXIO`) ・ <https://github.com/apple-oss-distributions/xnu/blob/main/bsd/kern/tty_ptmx.c> ・ <https://github.com/shiroinock/garenne/actions/runs/52648532184>(CI が 6 で失敗した記録)
