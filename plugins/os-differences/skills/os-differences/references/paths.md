# パスとファイル名

## /tmp と /var は、macOS ではリンク {#tmp-symlink}

- 起きること:macOS の `/tmp` は `/private/tmp` へのリンク。`TMPDIR` のある `/var/folders` も `/private/var/folders` を指す。リンクをたどった場所(`pwd -P`・`realpath`・git の返す場所)と、たどる前の場所を文字で比べると、同じ場所が別物になる。
- 避け方:比べる前に、両方のリンクをたどる(シェルは `cd … && pwd -P`、Rust は `canonicalize`、Go は `filepath.EvalSymlinks`、Node は `fs.realpath`)。試験の一時フォルダは、作った直後にたどっておく。
- 出典:<https://pkg.go.dev/path/filepath#EvalSymlinks> ・ <https://github.com/ehmicky/cross-platform-node-guide/blob/main/docs/3_filesystem/directory_locations.md>

## ファイル名の大文字と小文字を、macOS は既定で区別しない {#filename-case}

- 起きること:`Readme` と `README` は、Linux では2つのファイル、macOS の既定のボリュームでは同じ1つ。あとから書いたほうが前のものを上書きする。名前の書き間違いが、macOS では通って Linux で「無い」になる。
- 避け方:大文字と小文字だけが違う名前を作らない。ID や鍵をファイル名にするときは、小文字だけにそろえる。import やパスは、実際の名前と同じ書き方にする。
- 出典:<https://developer.apple.com/library/archive/documentation/FileManagement/Conceptual/APFS_Guide/FAQ/FAQ.html> ・ <https://github.com/ehmicky/cross-platform-node-guide/blob/main/docs/3_filesystem/filenames.md>

## 濁点などの表し方だけが違う名前は、macOS では同じファイル {#filename-normalization}

- 起きること:「が」には、1文字の形(NFC)と「か」+濁点の形(NFD)がある。Linux では別のファイル、macOS の APFS では同じファイルになる。渡した名前と、一覧で返る名前のバイトが違うこともある。
- 避け方:名前を比べる・一覧の鍵にする前に、両方を NFC にそろえる。
- 出典:<https://developer.apple.com/library/archive/documentation/FileManagement/Conceptual/APFS_Guide/FAQ/FAQ.html>

## readlink -f は、まだ無いファイルに macOS では失敗する {#readlink-f-missing}

- 起きること:最後の名前だけが無い場所を渡すと、GNU 版は場所を返し、macOS 版は何も出さずに失敗する。これから作るファイルの場所を決めるところで踏む。
- 避け方:親のフォルダだけを `cd … && pwd -P` でたどり、名前を足す。
- 出典:<https://github.com/apple-oss-distributions/file_cmds/blob/main/stat/stat.c> ・ <https://www.gnu.org/software/coreutils/manual/html_node/readlink-invocation.html>
