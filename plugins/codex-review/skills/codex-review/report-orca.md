レビューの結果は、完了報告(worker_done)の本文に書いてください。

完了報告(`orca orchestration send`)・質問(`orca orchestration ask`)・返信(`reply`)・確認(`check`)の `orca` コマンドは、**シェルの道具(`exec_command` など)に、そのコマンドだけを単独で渡して**実行してください。スクリプトを実行する道具(JS などの中からコマンドを呼ぶもの)には使わず、`bash -c`・`zsh -lc "..."`・パイプ・heredoc・コマンド置換にも包まないでください。パスに引用符も付けないでください。こちらの許可の規則は、シェルの道具の単独のコマンドにしか当たらず、それ以外から流すと sandbox が Orca への接続を拒み、許可待ちで止まるためです。
本文が長いときは、先にファイルに書き(`orca` とは別の呼び出しで。先に `printenv TMPDIR` で実際のパスを確かめ、そのパスの下に apply_patch で書く(`$TMPDIR` のままパスに書かない。シェルで書くと sandbox の外になり Allow が出る。このファイルだけは、ほかのファイルを変えない決まりの例外。書けなければ、本文を短くして `--body` で渡す)。リポジトリの中のファイルは変えない)、`orca orchestration send --body-file <パス> ...` で渡してください(`--body-file -` は標準入力にパイプや heredoc が要るので使いません)。`ask` に `--body-file` は無いので、質問は短くして `--question` に書いてください。
