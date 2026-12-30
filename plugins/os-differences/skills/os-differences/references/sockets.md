# ソケット

## Unix ソケットの場所の長さの上限が、macOS のほうが短い {#unix-socket-path-length}

- 起きること:場所の上限は、macOS が 103 バイト、Linux が 107 バイト(終わりの NUL を除く)。macOS の `TMPDIR` はそれだけで 50 バイトほどあるので、一時フォルダの下に作ると超えやすい。
- 避け方:上限は 103 バイトとして、作る前に長さを確かめる。短い場所に置くか、置き場に `cd` して相対の場所でつなぐ。
- 出典:<https://nodejs.org/api/net.html#identifying-paths-for-ipc-connections> ・ <https://github.com/apple-oss-distributions/xnu/blob/main/bsd/sys/un.h>

## 受けた接続が、macOS では待たない設定を引き継ぐ {#accept-nonblock}

- 起きること:待ち受けのソケットに `O_NONBLOCK` を付けて `accept` すると、macOS では受けた接続にも付き、Linux では付かない。macOS でだけ、読み込みがすぐ `EAGAIN` で返る。
- 避け方:`accept` のあとで、受けた接続の設定を毎回はっきり決める(Rust なら `set_nonblocking(false)` か `(true)`)。
- 出典:<https://man7.org/linux/man-pages/man2/accept.2.html> ・ <https://github.com/apple-oss-distributions/xnu/blob/main/bsd/kern/uipc_syscalls.c>
