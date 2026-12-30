# ファイルの操作

## cp -R は、元の終わりの / で写すものが変わる {#cp-r-slash}

- 起きること:`cp -R src/ dst`(dst はある)は、Linux では `dst/src` を作り、macOS では src の中身を dst に直に入れる。
- 避け方:フォルダごと写すなら `/` を付けない。中身だけを写すなら `cp -R src/. dst` と書く。変数で渡すなら `${dir%/}` で落とす。
- 出典:<https://github.com/apple-oss-distributions/file_cmds/blob/main/cp/cp.1> ・ <https://www.gnu.org/software/coreutils/manual/html_node/cp-invocation.html>

## macOS の tar は、._ で始まるファイルを足す {#tar-dot-underscore}

- 起きること:拡張属性の付いたファイルを macOS の tar で固めると、`._<名前>` が一緒に入る。Linux で開くと、余分なファイルとして出てくる。
- 避け方:配る tar を作るときは `COPYFILE_DISABLE=1` を付ける。
- 出典:<https://github.com/apple-oss-distributions/libarchive/blob/main/libarchive/tar/bsdtar.1> ・ <https://github.com/shiroinock/garenne/blob/main/scripts/release.sh>

## mktemp の X のうしろに拡張子を付けると、macOS では置き換わらない {#mktemp-suffix}

- 起きること:`mktemp x.XXXXXX.txt` は、macOS では `x.XXXXXX.txt` という名前そのままのファイルを作る。1回目は通り、同じ場所での2回目や並行の実行で失敗する。
- 避け方:X を終わりに置く。拡張子が要るなら、`mktemp -d` でフォルダを作り、その中に決まった名前で置く。
- 出典:<https://github.com/apple-oss-distributions/shell_cmds/blob/main/mktemp/mktemp.1> ・ <https://www.gnu.org/software/coreutils/manual/html_node/mktemp-invocation.html>

## stat の書式の指定が違う {#stat-format}

- 起きること:大きさは、GNU 版は `stat -c %s`、macOS 版は `stat -f %z`。GNU 版の `-f` はファイルシステムを見る別の指定なので、取り違えると別のものが出る。
- 避け方:大きさは `wc -c <ファイル`、新しいかは `[ a -nt b ]` で見る。ほかの値が要るなら、`uname -s` で分ける。
- 出典:<https://github.com/apple-oss-distributions/file_cmds/blob/main/stat/stat.1> ・ <https://www.gnu.org/software/coreutils/manual/html_node/stat-invocation.html>
