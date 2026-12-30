# シェルと、よく呼ぶコマンド

## macOS の bash は 3.2 {#bash-3-syntax}

- 起きること:macOS に付いてくる `/bin/bash` には、連想配列(`declare -A`)・`mapfile`・`${x,,}` など、bash 4 で入ったものが無い。Nix や Homebrew の bash を入れた手元では通り、入れていない Mac で落ちる。
- 避け方:これらを使わない(`while read` で配列に足す、`tr` で小文字にする)。使うなら、bash の版を決めて配る(Nix の包みなど)。
- 出典:<https://github.com/apple-oss-distributions/bash> ・ <https://tiswww.case.edu/php/chet/bash/NEWS>

## 空の配列は、macOS の bash では set -u で落ちる {#bash-empty-array}

- 起きること:`set -u` のもとで、空の配列の `"${a[@]}"` は、bash 4.4 より前では `unbound variable` になる。引数を足す配列が空のときだけ、macOS で落ちる。
- 避け方:`${a[@]+"${a[@]}"}` と書く。
- 出典:<https://tiswww.case.edu/php/chet/bash/CHANGES>

## sh の echo -n は、macOS では -n も出す {#sh-echo-n}

- 起きること:macOS の `/bin/sh` に入っている `echo` は `-n` を受け付けず、`-n x` と改行まで出す。同じ Mac の `bash` では通るので、`sh` で動かしたときだけ壊れる。
- 避け方:`printf %s "$x"` と書く。
- 出典:<https://github.com/apple-oss-distributions/shell_cmds/blob/main/echo/echo.1> ・ <https://pubs.opengroup.org/onlinepubs/9799919799/utilities/echo.html>

## date で時刻を直す指定が違う {#date-d}

- 起きること:秒の数から日付を出すのは、GNU 版は `date -d @<秒>`、macOS 版は `date -r <秒>`。GNU 版の `-r` はファイルの時刻を見る指定。`date -d yesterday` のような言葉も macOS では通らない。
- 避け方:今の時刻を `date -u +%Y-%m-%dT%H:%M:%SZ` のように出すだけにする。計算が要るなら、秒の数で足し引きし、`perl` や書いている言語で直す。
- 出典:<https://github.com/apple-oss-distributions/shell_cmds/blob/main/date/date.1> ・ <https://www.gnu.org/software/coreutils/manual/html_node/Options-for-date.html>

## 入力が空のとき、GNU の xargs は1回動かす {#xargs-empty}

- 起きること:`… | xargs ls` のように使うと、入力が空でも Linux では引数なしで1回動き(いまのフォルダの一覧が出る)、macOS では動かない。
- 避け方:`xargs -r` と書く(macOS でも受け付ける)。
- 出典:<https://github.com/apple-oss-distributions/shell_cmds/blob/main/xargs/xargs.1> ・ <https://www.gnu.org/software/findutils/manual/html_mono/find.html>

## timeout・setsid・flock などは、macOS に無い {#missing-commands}

- 起きること:`timeout`・`setsid`・`flock`・`nproc`・`tac` は、macOS に付いてこない。Homebrew などで入れた手元では通るので、気付きにくい。
- 避け方:配るスクリプトでは、使わないか、包み(Nix など)で道具を一緒に渡す。`nproc` は `getconf _NPROCESSORS_ONLN`、`tac` は `perl -e 'print reverse <>'` で替えられる。
- 出典:<https://github.com/apple-oss-distributions/shell_cmds> ・ <https://github.com/ehmicky/cross-platform-node-guide/blob/main/docs/1_development_environment/core_utilities.md>
