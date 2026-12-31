# 文字を扱うコマンド

## sed -i は、macOS では控えの拡張子が要る {#sed-i}

- 起きること:macOS では `-i` の次の引数が控えの拡張子になる。`sed -i 's/a/b/' f` は、`s/a/b/` を拡張子、`f` を命令と読んで失敗する。`sed -i '' …` は、逆に Linux で失敗する。
- 避け方:`sed -i.bak 's/a/b/' f && rm f.bak` と、拡張子をくっつけて書く。
- 出典:<https://github.com/apple-oss-distributions/text_cmds/blob/main/sed/sed.1> ・ <https://www.gnu.org/software/sed/manual/sed.html>

## macOS の grep に -P は無い {#grep-p}

- 起きること:`grep -P`(Perl の正規表現)は、macOS では知らない指定として失敗する。`2>/dev/null` を付けていると、「当たらない」と見分けられない。
- 避け方:`grep -E` で書き、`\d` は `[0-9]` にする。先読みなどが要るなら `perl -ne` を使う。
- 出典:<https://github.com/apple-oss-distributions/text_cmds/blob/main/grep/grep.c> ・ <https://www.gnu.org/software/grep/manual/grep.html>

## git grep -E の \b は、macOS では当たらない {#git-grep-word-boundary}

- 起きること:git は OS の正規表現を使う。`git grep -E '\bfoo\b'` は、Linux では語の境目として当たり、macOS では失敗もせずに0件になる。
- 避け方:語で探すなら `git grep -w foo`。
- 出典:<https://lore.kernel.ime.usp.br/git/xmqqr0rxp2jl.fsf@gitster.g/t/> ・ <https://github.com/git/git/blob/master/config.mak.uname>

## git grep -E の \s は、macOS では空白に当たらない {#git-grep-space}

- 起きること:`git grep -E '^\s*fn '` は、Linux では字下げした行にも当たる。macOS では `\s` が空白に当たらず、`*` は0文字でもよいので、行頭の `fn` だけがエラーなしで残る。
- 実例:受け入れテストで `^\s*(async )?fn [a-z0-9_]+\(` を使うと、同じコミットでも成功した項目が Linux で10件、macOS で5件になった。
- 避け方:`git grep -E '^[[:space:]]*fn '` と書く。実例でも `\s` を `[[:space:]]` に替えると件数がそろった。
- ほかの書き方:macOS の `git grep -E` では `\S`・`\w`・`\W` も使えない。Git を通さない `grep -E` なら、この3つと `\s` は両 OS で使える。`\d`・`\D` が数字・数字以外に当たったのは macOS の `grep -E` だけ。数字は `[0-9]` と書く。

## tail -1 に2つのファイルを渡すと、Linux では失敗する {#tail-number-files}

- 起きること:`tail -1 a b` は、macOS では両方の終わりを出し、GNU 版は `option used in invalid context` で落ちる。ファイルが1つのうちは通るので、`tail -1 *.log` で急に出る。
- 避け方:`tail -n 1 a b` と書く。
- 出典:<https://github.com/apple-oss-distributions/text_cmds/blob/main/tail/tail.c> ・ <https://www.gnu.org/software/coreutils/manual/html_node/tail-invocation.html>

## macOS の tr は、UTF-8 でないバイトで落ちる {#tr-illegal-byte}

- 起きること:UTF-8 のロケールで、乱数やバイナリを `tr` に通すと、macOS では `Illegal byte sequence` で失敗する。GNU 版はバイトのまま通す。`tr -dc a-z </dev/urandom` が典型。
- 避け方:`LC_ALL=C tr …` と書く。
- 出典:<https://github.com/apple-oss-distributions/text_cmds/blob/main/tr/tr.c> ・ <https://www.gnu.org/software/coreutils/manual/html_node/tr-invocation.html>

## macOS の wc は、数の前に空白を付ける {#wc-spaces}

- 起きること:`n=$(wc -l <f)` の答えは、Linux では `1`、macOS では空白の付いた `1`。`[ "$n" = 1 ]` や、文に埋め込んだところで違いが出る。
- 避け方:数として比べる(`[ "$n" -eq 1 ]`)。文字で使うなら `n=$(($(wc -l <f)))` で空白を落とす。
- 出典:<https://github.com/apple-oss-distributions/text_cmds/blob/main/wc/wc.c> ・ <https://www.gnu.org/software/coreutils/manual/html_node/wc-invocation.html>
