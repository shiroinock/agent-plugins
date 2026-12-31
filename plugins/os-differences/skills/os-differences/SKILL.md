---
name: os-differences
description: Linux と macOS で結果が違うところ(OS そのものの違いと、sed・date・stat などの GNU 版と BSD 版の違い)を、書く前に引く。シェルスクリプト・パスの比べ方・プロセスの扱い・Unix ソケット・一時ファイルのコードを、Linux と macOS の両方で動かすときや、Linux の CI では通るのに macOS で落ちる(その逆も)ときに使う。
---

# os-differences

いま書くコードに当たる行のファイルだけを読む。全部は読まない。

| 書くもの | 読むファイル |
|---|---|
| 場所(パス)を比べる・作る、ファイル名を決める | [references/paths.md](references/paths.md) |
| ファイルを写す・tar で固める・一時ファイルを作る・大きさや時刻を見る | [references/files.md](references/files.md) |
| プロセスを探す・調べる、`#!` の行を書く、PTY(疑似ターミナル)を開く・出力を読む | [references/processes.md](references/processes.md) |
| ソケットで待ち受ける・つなぐ | [references/sockets.md](references/sockets.md) |
| `sed`・`grep`・`git grep`・`tail`・`tr`・`wc` を使う | [references/text.md](references/text.md) |
| シェルスクリプトを書く(bash・sh の書き方、`date`・`xargs`・`timeout` など) | [references/shell.md](references/shell.md) |

どのファイルにも無い違いは、ここでは確かめていない。無いことを、違いが無い証拠にしない。
