---
name: orca-desk
description: Orca の上で、ユーザーと話すセッションを1つ(窓口)に保ったまま、タスクごとの worktree とセッションで並行作業を進める決まりと手順。窓口・束ね役・タスクの3つの役があり、窓口は指名で、束ね役とタスクは作業場所で hook が決める。窓口が束ね役を立てる、窓口を別のセッションに引き継ぐ、束ね役がタスクを立てて報告をまとめる、外向きの操作の承認を上げ下げする、タスクを片付ける、ときに使う。ユーザーが「タスクにして」「並行で進めて」「束ね役に渡して」「窓口を引き継いで」「orca-desk」と頼んだとき、または役のプロンプトに orca-desk と書かれているときに使う。
---

# orca-desk

ユーザーと話すのは窓口だけにして、作業の文脈と状態はタスクごとに分ける。タスクの細かいやり取りは束ね役で止め、窓口にはまとめた報告と、ユーザーの判断が要るものだけを上げる。

コマンドの `orca` は、手引き(`orca skills get orchestration`)が決めた実行ファイルに読み替える。オーケストレーションの細かい使い方は、その手引きに従う。

## 役

| 役 | 数 | 作業場所 | やること |
|---|---|---|---|
| 窓口 | 1 | どこでもよい(指名したセッション1つ) | ユーザーと話す。依頼をタスクに切って束ね役に渡す。リポジトリを編集しない |
| 束ね役 | 1 | `roles.json` で束ね役にしたフォルダ(例:`~/orca-desk`) | 窓口のワーカー。自分の Run でタスクを立て、質問に答え、報告をまとめる。リポジトリを編集しない |
| タスク | タスクごとに1 | `taskRoots` の下の worktree | 1つのタスクの実務を最後まで持つ。必要なら下にワーカーを立てる |

窓口は、束ね役を立てたセッション(または引き継いだセッション)1つだけ。状態ディレクトリの `desk.json` に、窓口のセッションと、束ね役の dispatch・Run を控える。窓口でないセッションは、同じ場所で開いても役の無いふつうのセッションになる。指名できるのは役の無いセッションだけで、束ね役やタスクのセッションが指名しても断られる。窓口のセッションで `/clear` して session_id が替わっても、窓口のまま(hook が新しい id に付け替える)。窓口のチャットのタブの名前は、指名のときに hook が「窓口」に変える(「窓口:始める」)。そのほかの理由で外れたら、引き継ぎの手順で指名し直す。

束ね役とタスクは、hook が作業場所から決める。hook は起動時と圧縮のあとに役のプロンプトを入れる。窓口と束ね役には、起こされるたびに短い注意も入る(orca-desk が更新されたときの知らせも。「版が上がったとき」)。

## 何を上げるか

| 種類 | タスク | 束ね役 | 窓口 |
|---|---|---|---|
| spec と規則から答えが決まる質問 | 束ね役に `ask` | 自分で `reply` | 何も届かない |
| 自力で直せた失敗、下のワーカーとのやり取り | 自分の中で閉じる | 何も届かない | 何も届かない |
| ユーザーの判断が要るもの(前もって OK の範囲の外の外向きの操作、仕様の選択、方針の衝突、止まって進めないタスク) | 束ね役に `ask` | すぐ窓口に `ask` | すぐユーザーに聞いて `reply` |
| 完了・進捗 | `worker_done` | タスクが終わるたびに、それまでの分をまとめて一通 | 要約してユーザーに伝える |

ユーザーに「状況は?」と聞かれたら、窓口はまず `orca worktree ps --json` でボードを読んで答える(下の「ボード」)。足りなければ、`desk.json` の束ね役の dispatch を `orca orchestration worker-show --dispatch <dispatch>` で見るか、束ね役の Run を `task-list --run <Run>` で読む。読むだけなので、束ね役やタスクの邪魔をしない。

## ボード

タスクの状態は、Orca のワークスペースボード(worktree のカード)にも出す。ユーザーと窓口は、ボードを見ればタスクごとの段階・ひとこと・PR・判断待ちが分かる。カードは `orca worktree set` で書く。

| いつ | 誰が | カードに書くこと |
|---|---|---|
| タスクを立てたとき | 束ね役 | `--display-name`・`--workspace-status todo`・`--parent-worktree`(束ね役のフォルダ) |
| 作業を始めたとき | タスク | `--workspace-status in-progress` |
| 節目(再現・実装・検証・PR・詰まり)ごと | タスク | `--comment "<短い一文>"` |
| PR を出したとき | タスク(`gh pr create` が通ると hook も付ける) | `--workspace-status in-review`・`--pr <番号>` |
| ユーザーの判断待ちの間 | 束ね役 | `--unread`(答えが出たら `--read`) |
| PR がマージされたとき(自動処理の知らせで気付く) | 束ね役 | `--workspace-status completed`(ワーカーも止める。「片付け」) |
| 「状況は?」と聞かれたとき | 窓口 | 書かない。`orca worktree ps --json` で読む |

束ね役:タスクを立てたら

```text
orca worktree ps --json     # 束ね役のフォルダ(path が ~/orca-desk のもの)の address.worktree を控える
orca worktree set --worktree path:<タスクの worktree の絶対パス> --display-name "<repo>: <話題>" --workspace-status todo --parent-worktree <控えた address.worktree> --json
```

親の selector は、`ps` の `address.worktree`(`id:<repoId>::<フォルダのパス>` の形)を使う。`folder:<repoId>` では親として見つからない(`LINEAGE_PARENT_NOT_FOUND`)。判断待ちは `orca worktree set --worktree path:<worktree> --unread`、答えを返したら `--read`、マージを確かめたら `--workspace-status completed`(あわせて「片付け」の手順でワーカーを止める)。

タスク:自分のカードは `--worktree current` で指す。

```text
orca worktree set --worktree current --workspace-status in-progress --json
orca worktree set --worktree current --comment "実装した。試験を流している" --json
orca worktree set --worktree current --workspace-status in-review --pr <番号> --json
```

hook は、タスクのセッションで `gh pr create` が通ると、出力の PR の URL から番号を取り、そのタスクの worktree のカードを `in-review` にして `--pr` を付ける。orca の実行ファイルは `ORCA_CLI_COMMAND`・`ORCA_CLI_BIN_DIR`・`PATH` の順で探す。見つからない・失敗した・時間切れ(10 秒)のときは黙って終え、コマンドの結果や判定には影響させない。

窓口:`orca worktree ps --json` の `worktrees` のうち、`parentWorktreeId` が束ね役のフォルダのものがタスクのカード。`displayName`・`workspaceStatus`・`comment`・`linkedPR`・`unread` を読んで答える。

## 外向きの操作

| 操作 | タスクの hook |
|---|---|
| 自分のリポジトリ(`config.json` の `owner` のもので、フォークでない)の作業ブランチへの push、そのリポジトリへの PR の作成 | 通す(前もって OK) |
| 自分のリポジトリの PR のタイトルと本文の書き換え(`gh pr edit` の `--title`・`--body`・`--body-file`、`-t`・`-b`・`-F` だけ。リポジトリは下の「出し先の確かめ方」) | 通す(前もって OK) |
| `gh pr edit` のそれ以外の引数(`--add-label`・`--remove-label`・`--base`・`--add-reviewer`・`--add-assignee`・`--milestone` など。`マージ予約` のラベルも含む)が1つでも混ざったもの、他人のリポジトリやフォークの PR の書き換え | 断る。上げる |
| 既定ブランチへの push、force push、ブランチの削除 | 断る。上げる |
| フォークから upstream への PR、他人のリポジトリへの push・PR | 断る。上げる |
| `gh` の読むだけのコマンド(`pr view`・`pr checks`・`issue list` など)と、`gh api` の GET | 通す |
| それ以外の `gh`(issue・コメント・レビュー・リリースの投稿、`pr close`、`repo delete`、`gh api` の書き込みなど) | 断る。上げる |
| `bash -c`・`xargs` などに包んだもの、パイプや heredoc でシェルに流したもの、中身を確かめられない `nix run` などの包み越しのもの、`GH_REPO` などの出し先を変える環境変数を触るコマンドの `git`・`gh` | 断る。上げる(中身を確かめられないため) |
| マージ | いつも断る。マージ予約からの自動マージに任せる |

出し先の確かめ方:`gh pr create`・`gh pr edit` は、`-R`/`--repo` の値(github.com のものだけ)、`pr edit` の PR の URL、どちらも無ければ gh が選びうるリポジトリ(すべてのリモートと `gh repo set-default` の値)が、どれも自分のリポジトリのときだけ通す。`pr create` は引数を全部は読まないので、`-R` があっても既定のリポジトリも見る(`upstream` のリモートがある clone や、git の外からの `-R` 付きの `pr create` は上げる)。コマンドの語で `GH_REPO`・`GH_HOST`・`GIT_DIR`・`GIT_COMMON_DIR`・`HOME`・`XDG_CONFIG_HOME`(git が読む設定の場所)、`EDITOR`・`VISUAL`・`SSH_ASKPASS`(git が流すコマンド)、`GIT_` で始まる名前(`GIT_CONFIG_*`・`GIT_EDITOR`・`GIT_SSH_COMMAND` など。`GIT_AUTHOR_*`・`GIT_COMMITTER_*`・`GIT_TERMINAL_PROMPT`・`GIT_TRACE*` などの害の無いものは除く)などを触り(前置きの `VAR=`、`env` の引数、`ghtkn exec -e` の名前、`export`・`declare`・`unset`・`read` などの組み込みの引数、`for` の変数。コマンド置換の中とシェルに読ませる heredoc の本文も)、かつ git・gh を流すなら上げる。引用符の中・heredoc の本文・ほかのコマンドの引数(`orca orchestration send --body "…"` や `git commit -m "…"` など)に名前が出てくるだけなら見ない。シェルのプロファイルで export した `GH_REPO` など(`nix develop` の shellHook、`direnv` の `.envrc`、mise の設定が入れるものも)は hook から見えない。

hook は Bash のコマンドを `;`・`&&`・`|`・改行で区切り、各区切りの先頭の語で見る。引用符の中の文字列には反応しない。`gh-upstream`(dotfiles の、gh の OAuth のログインで流す明示のコマンド。ふだんの gh は ghtkn の App で流す)は、先頭の語でも、包みやシェルに渡した文字列の中でも、gh と同じに判定する(読むだけは通し、書き込みは出し先のリポジトリで見て、マージは断る)。`git` の大域オプションのうち、`--git-dir`・`--work-tree`・`--namespace`・`--config-env`・表に無いもの、`-c`(`user.`・`color.`・`advice.`・`i18n.`・`log.`・`format.` などのキーのほかすべて。`remote.*`・`url.*`・`alias.*` と、値をコマンドとして流す `credential.helper`・`core.editor`・`core.pager`・`gpg.program`・`diff.external` など)があれば、サブコマンドにかかわらず上げる(流すものや push 先が変わりうる)。`git send-pack`・`git http-push`・`git subtree` は、push と同じく外へ送るので上げる(シェルや xargs に渡した形も)。引数をコマンドとして流すもの(`git rebase -x`/`--exec`・`submodule foreach`・`bisect run`・`difftool -x`・`filter-branch`・`fetch`/`pull`/`clone` の `--upload-pack`・`push --receive-pack` など。略した長い名前やまとめた短いオプションも)も上げる。`git config` で、`-c` で許すキーと、あとの push の確かめがその場で読み直すキー(`remote.<名前>.url`・`pushurl`・`fetch`、`url.*.insteadOf`・`pushInsteadOf`)のほか(`alias.*`・`core.editor`・`remote.pushDefault`・`remote.<名前>.push`・`push.default`・`branch.*` など)を書くのも上げる。`--comment`・`--type` などの値を取るオプションの値は、動詞やキーと読み違えないよう外して読む。同じコマンドの中で git の設定やリモートを書き換え(`git config` の書き込み、`git remote set-url`・`add` など)、ほかの git・gh も流すなら上げる。`env -C`/`--chdir` は、包みの作業場所を変えるオプションと同じに見る。`env` のまとめた短いオプション(`-vC dir`)や長い名前の略(`--chd=dir`)は、読み違えうるので git・gh の語が出てくれば上げる。前の区切りの `cd` は追う。`timeout`・`nice`・`env`(`-S` の中身も)などの前置き、`if`・`then`・`{` などの予約語、`2>&1` などのリダイレクトは外して見る。中のコマンドを流す包みも外し、中で流れるコマンドを、じかに流したときと同じ判定にかける:`nix run <flake>#<パッケージ> [-- 引数]`(パッケージの名前が実行ファイル。`gitFull` などは git、`gh`・`github-cli` は gh と見る)、`nix shell`・`nix develop` の `-c`/`--command` のあと、`npx`・`npm exec`・`pnpm dlx`・`pnpm exec`・`yarn dlx`・`bunx`・`bun x`・`uvx`・`uv run`・`pipx run`・`op run --`・`mise x --`・`direnv exec .`・`,`(comma)・`poetry run`・`pdm run`・`hatch run`・`rye run`・`pixi run`・`bundle exec`・`devbox run`・`dotenvx run --`・`ghtkn exec --`。`ghtkn exec`(ghtkn 0.4.3)は `-e`/`--env`・`-m`/`--min-expiration`・`--continue-on-error` と大域の `-c`/`--config`・`--log-level` だけを読み、表に無いオプション、`--` の前の位置引数、`--` が無い形、`--` のあとが `-` で始まる形、サブコマンドの前の1つのダッシュの長い語(`-config x` は pflag では `-c onfig` だが、読み違いを避ける)で git・gh の語が出てくれば上げる。`-e NAME[:app]` で入れる名前(`\w+` で読めなければ上げる)は前置きの `VAR=` と同じに見る:`GH_TOKEN`・`GITHUB_TOKEN` はトークンを渡すだけで出し先を変えないので通し、`GH_REPO`・`GH_HOST` などの出し先を変える名前なら上げる。`GH_TOKEN=$(ghtkn get …) gh …` は、置換の中の `ghtkn get` は外向きでないので通し、外の gh をふだんどおり判定する。`ghtkn` のほかのサブコマンド(`auth`・`agent`・`git-credential`・`get`・`revoke` など)は git・gh を流さず、リポジトリへの書き込みもしないので通す(表に無いサブコマンドの語は、大域のオプションの読み違いかもしれないので、git・gh が出てくれば上げる)。`ghtkn get`・`ghtkn git-credential get` はトークンを標準出力に出すので、エージェントは流さない(hook はこれを止めない。値は `ghtkn exec` で子プロセスに渡す)。包みの作業場所を変えるオプション(`uv --directory`・`pnpm -C`/`--filter`・`npm --prefix`・`mise -C`、`direnv exec <別の場所>`)や、表に無いオプションのあとに位置引数が続く形で git・gh が出てくれば上げる。`op run`・`uv run` の `--env-file` と、`source`・`.` で読むファイルは、作業場所から開いて名前だけを見る(source するファイルは、`$NAME`・`${NAME:-…}` など値を読むだけの形を外し、残りに出る名前を拾う)(値は読まない。読めない、または同じコマンドで `cd` したあとの相対パスなら上げる)。`op run --environment`・`dotenvx run` は読み込む環境が見えないので、git・gh を流せば上げる。文字列で渡す形(`nix-shell --run '…'`、`npx -c '…'` など)は `bash -c` と同じに、`-c` の無い `nix shell`・`nix develop`・`nix-shell` は標準入力を読むシェルと同じに見る。中身を確かめられない包み(ref から実行ファイルが決まらない `nix run github:cli/cli`・`--expr`、`--` の無い `mise x` など)で git・gh の語が出てくれば上げる。控えとの照合も、この判定で止まる区切りの範囲で比べる。コマンド置換(`` ` ``・`$(…)`)の中も同じように見る。役はセッションの始まりに決めて控えるので、途中で `cd` しても、圧縮や再開のあとも外れない。hook が落ちたときは、外向きの操作を通さない側に倒す。ただし時間切れ(60 秒)のときは Claude Code がそのまま通すので、抜け道を全部ふさぐものではなく、事故を防ぐ柵として使う。

### 承認の控え

上げた操作にユーザーの OK が下りたら、束ね役が控えを書いてから、タスクに `reply` で返す。

- 置き場所:`<状態ディレクトリ>/approvals/<id>.json`
- 中身:`{"id": "<id>", "worktree": "<タスクの worktree の絶対パス>", "dispatch": "<タスクの dispatch id>", "command": "<タスクが添えたコマンド>", "approvedBy": "user", "at": "<日時>"}`
- タスクの hook は、そのタスクの worktree あての控えで、外向きの操作の部分が同じコマンドだけを1回通し、使った控えを消す。`2>&1` の付け足しや `cd … &&` の前置きは比べない。本文や出し先が違えば別のコマンドと見る。使うトークンが違うとき(`gh` と `gh-upstream`、外した包みの有無とその前置き(`ghtkn exec -e` の app、`op run --env-file` のファイル、`nix run` の ref など)、コマンドの語で触る環境変数とその値)も別と見る。環境変数を触るコマンド(`GH_TOKEN=$(ghtkn get …)`・`GH_CONFIG_DIR=…`・`ghtkn exec -e` など)は、末尾のリダイレクトのほかは字面のまま比べる(`cd … &&` の前置きも比べる)。
- 控えで通すときも、hook は許可(allow)を返さない。コマンドのほかの部分は、ふだんの許可の仕組みにそのまま任せる。

状態ディレクトリは `$ORCA_DESK_STATE`、無ければ `$XDG_STATE_HOME/orca-desk`(既定は `~/.local/state/orca-desk`)。

## はじめの用意(1回だけ)

1. 束ね役のフォルダを作り、Orca にフォルダのプロジェクトとして足す:`mkdir -p ~/orca-desk` と `orca repo add --path ~/orca-desk --kind folder`
2. 状態ディレクトリに2つのファイルを置く:
   - `config.json`:`{"owner": "<GitHub のオーナー>", "taskRoots": ["~/orca/workspaces"]}`。`taskRoots` は Orca が worktree を切る場所(Orca の設定の workspaces のディレクトリ)
   - `roles.json`:`{"~/orca-desk": "coordinator"}`。パスはぴったり同じときだけ当たる(下のフォルダには広がらない)。窓口はここに書かない(指名で決める)
3. Codex をタスクの下のワーカーにするなら、このプラグインの `codex/orca.rules` を `~/.codex/rules/orca.rules` に置く。置かないと、Codex のワーカーが報告を送る `orca orchestration` のコマンドで、sandbox の許可待ちになって止まる。設定を緩める操作なので、ユーザーが自分で置く。
   - 確認なしに流すのは、`orca orchestration` の `send`・`ask`・`check`・`reply` だけ(`orca` と Orca.app の中の実行ファイルの両方)。`worker-start`・`dispatch`・`worker-stop`・`reset`・`gate-resolve` などのほかの操作は、これまでどおり確認を取る。
   - 規則はコマンドの先頭の語で当たる。Codex がコマンドをシェルで包む(`/bin/zsh -lc "…"` など)と規則に当たらず、`send` などでも確認が出ることがある。
4. PR のマージを束ね役に知らせる自動処理を作る。Orca は PR がマージされても束ね役を起こさないので、15 分ごとにボードを見て、マージ済みなのに `completed` でないタスクのカードがあれば、束ね役に `orca orchestration send` で知らせる。GitHub の出来事をきっかけにする自動処理(`github.pr_merged` など)は Orca Cloud が要るので使わない。

   ```sh
   STATE="${ORCA_DESK_STATE:-${XDG_STATE_HOME:-$HOME/.local/state}/orca-desk}"
   MC="$STATE/bin/merged-cards"
   ls -l "$MC"    # 無ければ Claude のセッションを1つ開き直す(SessionStart の hook が写す)
   "$MC" --help | grep -q -- --notify    # 通らなければ古い版。プラグインを上げてセッションを開き直す
   RUN="ORCA_CLI_COMMAND=$(command -v orca) GH_CLI_COMMAND=$(command -v gh) $MC"
   mkdir -p ~/orca-desk-notify
   orca repo add --path ~/orca-desk-notify --kind folder
   (cd ~/orca-desk-notify && claude)    # 一度だけ開いて、このフォルダを信頼する。済んだら閉じる
   orca automations create --name "orca-desk マージの知らせ" --trigger "*/15 * * * *" \
     --provider claude --workspace "path:$HOME/orca-desk-notify" --reuse-session \
     --precheck "$RUN" \
     --prompt "orca-desk のマージの知らせ。次のコマンドを1回だけ流す: $RUN --notify
   出力や終わりのコードにかかわらず、流し直さずに止まる。これ以外の操作(カードの書き換え、ワーカーの停止、orca orchestration send、git、gh、ファイルの編集など)はしない。" \
     --json
   ```

   - `merged-cards` は `orca worktree ps --json` を読み、タスクのカード(`parentWorktreeId` の `::` の後ろのパスが、`roles.json` で `coordinator` にしたパスと同じもの)で、PR がマージ済みなのに `workspaceStatus` が `completed` でないものを探す。
     - 親だけで決め、`taskRoots` は見ない。Orca の worktree はみな `taskRoots` の下にあるので、ユーザーが自分で始めたワークスペースまで当たってしまうため(`taskRoots` は、hook がタスクの役を決めるのにだけ使う)。
     - 親の付け忘れのカード(親が無い・束ね役のフォルダでない)は拾わない。束ね役は、タスクを立てたら必ず親を付ける(「ボード」)。付け忘れに気付いたら、`--parent-worktree` を付け直せば次の回から拾う。
     - PR の状態は `linkedPR.state` から読む。Orca は `linkedPR` を null にして `linkedItems` に PR(`{provider: github, type: pr, number}`)だけを置くことがあるので、そのときは番号がいちばん大きい PR を `gh pr view <番号> -R <owner/repo> --json state,url` で確かめる(gh は読むだけ)。owner/repo は `linkedItems` の `url`、無ければ worktree の `git remote get-url origin` から取る。
     - リポジトリが取れない・gh が無い・gh が失敗したカードは、黙って飛ばさず `判定できなかった: …` を標準エラーに出す。ほかに当たりが無ければ 4 で終わる(その回はエージェントを立てない)。判定できなかったカードの知らせ済みの控えは消さない。
     - 引数なし(前の確かめ):まだ知らせていないものを1行1件の JSON で出す。あれば 0、無ければ 1、ボードが読めない・`desk.json` に束ね役が無いときは 2、当たりが無く判定できなかったカードがあれば 4 で終わる。0 以外なら、その回はエージェントを立てない。
     - `--notify`(エージェントが流す):1件ずつ束ね役に `PR #<番号> がマージされた(<表示名>)` を `orca orchestration send --type status` で送る。宛先は束ね役のセッション(`orca_session_id:…`)。`desk.json` の `coordinatorSession`、無ければ `coordinator` の dispatch を `worker-show --json --full` で読んで引く。自動処理のセッションは Run に結び付いていないので、最初のタスクを終えた dispatch あてに送ると `consumer_fenced` で断られる(終わった dispatch への send は続きの worker-start になり、Run の束ね役か動いている dispatch のワーカーしか流せない)。どちらからも引けなければ dispatch あてに送り、断られたら 3 で終わる。send は引数の配列で呼び(シェルを通さない)、件名・本文はスクリプトの中で組む。表示名や PR のタイトルに引用符・`$()`・改行などが入っても、コマンドは崩れない。エージェントは外から来た文字列でコマンドを組まない。
   - 同じマージは1回だけ知らせる。送れたものだけを `<状態ディレクトリ>/notified-merges.json` に控え、次からは出さない。送れなかったものは控えないので、次の回に送り直す(`--notify` は 3 で終わる)。カードが `completed` になるかボードから消えたら、控えからも外す。
   - 試験は `python3 -m unittest discover -s plugins/orca-desk/tests -v`(repo のルートで)。偽の orca で send を受け、本物のボードや束ね役には触れない。
   - 流す場所は、役の付かない専用のフォルダにする。`~/orca-desk` で流すと、hook がそのエージェントに束ね役の役を付ける(`roles.json` に当たる)。ホームのフォルダは Claude の信頼の確認が毎回出て、そこで止まる。`--reuse-session` で、回ごとに端末が増えないようにする。
   - スクリプトは、プラグインの中でなく `<状態ディレクトリ>/bin/merged-cards` を指す。プラグインの版が上がるとキャッシュのパスが変わるため。hook が SessionStart のたびに、使っている版のスクリプトをそこへ写す(中身が同じなら何もしない)。
   - Orca が流すシェルでは `orca` も `gh` も `PATH` に無いことがあるので、作るときの場所を `ORCA_CLI_COMMAND`・`GH_CLI_COMMAND` で渡す(前の確かめとエージェントの両方)。無ければ `PATH` から探す。
   - `orca automations run <id>` で手で流すと、前の確かめは飛ばされる。そのときも `--notify` は、知らせることが無ければ何も送らない。

## 窓口:始める

ユーザーに orca-desk を始めるよう頼まれたら、まず `desk.json` を読む。

- **`desk.json` があり、束ね役が生きている**(`orca agent show <coordinatorSession> --json` の `places` が空でない。`coordinatorSession` が無い古い `desk.json` なら、`worker-show --dispatch <coordinator> --json --full` の `worker.effects` の `sessionId` で見る):別のセッションが窓口。勝手に引き継がず、「窓口は別のセッションにある。引き継ぐか」をユーザーに聞く。束ね役の dispatch は最初のタスク(spec)を終えると `succeeded` になるので、dispatch の状態では生き死にを決めない。
- **無い、または束ね役が閉じている**:新しく始める。

```text
orca orchestration run-create --environment local --objective "orca-desk"
orca orchestration worker-start --environment local --worktree path:<束ね役のフォルダの絶対パス> --agent claude --keep-open --task-title "束ね役" --spec-file <spec> --json
: orca-desk claim-concierge --run <run_id> --coordinator <dispatch_id> --coordinator-session orca_session_id:<sessionId>
```

`<sessionId>` は、`worker-start --json` の出力(足りなければ `orca orchestration worker-show --dispatch <dispatch_id> --json --full`)の `worker.effects` のうち `kind` が `terminal` のものの `sessionId`。束ね役のセッションは dispatch と違って終わらないので、マージの知らせ(`merged-cards`)はこのセッションに送る。最後の行は何もしないコマンド(`:`)で、ほかのコマンドと混ぜずにそれだけで流す。hook がこれを見て、このセッションを窓口として `desk.json` に控える(`run`・`coordinator`・`coordinatorSession`・`concierge`)。hook は指名を控えたあと、このチャットのタブの名前を「窓口」に変える(`orca chat rename --session <ORCA_AGENT_SESSION_ID> --name 窓口`。orca は `ORCA_CLI_COMMAND`・`ORCA_CLI_BIN_DIR`・`PATH` の順で探す)。変える前の名前は `desk.json` の `conciergeTitle` に、チャットは `conciergeOrcaSession` に控える(引き継ぎで戻すため)。Orca の外のセッション(`ORCA_AGENT_SESSION_ID` が無い)や、orca が無い・失敗・時間切れ(1回 5 秒)のときは、名前は変えずに黙って終える。指名そのものは通る。同じチャットで指名し直したとき(束ね役の立て直しなど)は、控えた元の名前を保つ。

spec には、最初のタスクたち(リポジトリ、やること、完了の条件)と、「`orca-desk` スキルを読んでから始める」を書く。立てたら、窓口はターンを終える。

束ね役がいれば、新しいタスクは `orca orchestration send --to dispatch:<束ね役の dispatch>` で渡す。

## 窓口:引き継ぐ

窓口のセッションを閉じる・作り直すときは、新しいセッションで引き継ぐ。ユーザーに「窓口を引き継いで」と頼まれたら:

```text
orca orchestration run-use --id <desk.json の run>
: orca-desk claim-concierge --run <desk.json の run>
```

`run-use` で、束ね役の質問と報告の行き先が新しいセッションに移り、前のセッションはその Run から外れる。`claim-concierge` で `desk.json` の窓口が新しいセッションに替わり、前のセッションは次の hook から窓口でなくなる。束ね役はそのままなので、`desk.json` の `coordinator`・`coordinatorSession` は残る。

タブの名前:新しいセッションのタブは「窓口」になる(「窓口:始める」と同じ)。前の窓口のタブは、指名のときに控えた名前に戻す。戻すのは、前の窓口のチャットがまだ開いていて(`orca agent show` の `places` が空でない)、名前が「窓口」のままのときだけ。閉じていれば何もしない。手で別の名前に変えていれば、それを保つ。元の名前を控えていない(0.3.9 までに指名した、指名の前から「窓口」だった)ときも何もしないので、前の窓口のタブは手で直す。`/clear` で窓口を付け替えたときは、同じチャット(Orca のセッション ID は /clear をまたいで変わらない)なので、名前はそのまま。

`desk.json` に `coordinatorSession` が無い(0.3.7 までに始めた)ときは、引き継ぎのついでに控える。`merged-cards` は無くても dispatch から引くが、控えておけば worker-show が読めないときも届く。

```text
: orca-desk claim-concierge --run <desk.json の run> --coordinator-session orca_session_id:<束ね役の sessionId>
```

## 版が上がったとき

orca-desk が更新されても、開いているセッションに一斉に新しい版を流しには行かない。古い版のまま動いているセッションは、版の区切りで入れ替える。

hook は、窓口と束ね役の UserPromptSubmit で、自分の版(この hook が入っているプラグインの `.claude-plugin/plugin.json` の `version`)と、インストール済みの版(`$CLAUDE_CONFIG_DIR`、無ければ `~/.claude` の下の `plugins/installed_plugins.json` の `orca-desk@<マーケットプレイス>`)を比べる。インストール済みの方が新しければ、「orca-desk の新しい版 <新> がある。いまは <旧>。」と役ごとの動き方を、いつもの注意のあとに足す。

- 同じセッション・同じ版の組では1回だけ出す(控えは状態ディレクトリの `version-notices.json`)。さらに新しい版が出れば、もう1回出る。
- タスクと、役の無いセッションには出さない。
- `orca-desk@` で始まるキーがいくつかあるときは、hook のキャッシュの場所(`…/cache/<マーケットプレイス>/orca-desk/<版>`)と同じマーケットプレイスのものを使う。1つのキーにスコープがいくつかあるときは、`user` のものと、作業場所が `projectPath` の下にあるものを見て、版が1つに揃うときだけ使う。
- ファイルが無い・読めない・形が違う・版が数字と点の形でない・決まらないときは、黙って何も足さない。外向きの操作の柵など、hook のほかの働きには影響させない。

| 役 | 動き方 |
|---|---|
| タスク | 何もしない。新しく立てたタスクは新しい版で始まる |
| 束ね役 | 抱えているタスクが無い、手の空いたときに、窓口に `ask` で「束ね役を立て直してほしい」と上げる。タスクを抱えている間は、そのまま古い版で続ける |
| 窓口 | 区切りのよいところで、ユーザーに `/reload-plugins` を頼む。束ね役から立て直しを頼まれたら、下の手順で立て直す |

窓口:束ね役を立て直す

```text
orca orchestration worker-stop --dispatch <desk.json の coordinator>
orca orchestration worker-start --environment local --worktree path:<束ね役のフォルダの絶対パス> --agent claude --keep-open --task-title "束ね役" --spec-file <spec> --json
: orca-desk claim-concierge --run <desk.json の run> --coordinator <新しい dispatch_id> --coordinator-session orca_session_id:<新しい sessionId>
```

spec には「`orca-desk` スキルを読んでから始める」と、まだ窓口に送っていない報告や、続けて渡すタスクがあればそれを書く。最後の行は「窓口:始める」と同じく、それだけで流す(`desk.json` の束ね役が新しい dispatch とセッションに替わる。`--coordinator` だけを渡すと、前の束ね役の `coordinatorSession` は消え、`merged-cards` が新しい dispatch から引き直す)。

急ぎの例外:柵の抜け穴を塞ぐなど、安全にかかわる hook の直しは、区切りを待たずにすぐ立て直す。急ぎかどうかは、PR の段階で窓口が決める(PR の本文に、安全にかかわる急ぎのものかどうかを書く)。急ぎなら、マージのあと窓口はすぐにユーザーに `/reload-plugins` を頼み、束ね役がタスクを抱えていても立て直す。抱えているタスクは、新しい束ね役の spec に引き継ぐ。動いているタスクのセッションも、柵が効かないままでは困るなら、ユーザーと相談して立て直す。

## 束ね役:タスクを立てる

1. 最初に自分の Run を作る:`orca orchestration run-create --environment local --objective "<まとめの目的>"`
2. タスクごとに、新しい worktree にワーカーを立て、カードに表示名・`todo`・親を付ける(「ボード」):

   ```text
   orca orchestration worker-start --environment local --worktree new-top-level --repo id:<repoId> --name <repo>-<話題> --agent claude --keep-open --spec-file <spec>
   ```

   `<repoId>` は `orca repo list --json` で引く。リポジトリが Orca に無ければ、足してよいか窓口に上げる。
3. spec は1つで完結させる:対象、やること、編集してよい範囲、完了の証拠、成果物(PR の URL など)。PR にするなら「smart-pr の手順で」と書く。
4. 同じファイルを触るタスクを同時に走らせない。

## タスク:下にワーカーを立てる

Codex のレビュー(codex-review)などを下に立てるときは、先に自分の Run を作る。作らないと、下のワーカーが束ね役の Run に入ってしまう。下のワーカーの spec には「外向きの操作はしない。結果はタスクに返す」と書く。下のワーカーには orca-desk の hook が掛からないことがある(Codex など)。

## 片付け

タスクの PR がマージされたら、束ね役が片付ける。窓口には聞かない(どれも手元の操作で、外に何も出ないため)。

マージは、「はじめの用意」の自動処理が `PR #<番号> がマージされた(<表示名>)` という知らせ(type `status`)で束ね役に伝える。知らせが来たら、そのタスクを次の手順で片付ける。知らせの前に片付け済みなら、何もしない。

1. worktree に未コミット・未 push の変更が無いことを確かめる:`git -C <worktree> status --porcelain` が空で、`git -C <worktree> log @{u}..` も空(上流が無ければ、ブランチが PR に出した先と同じ commit を指していること)。あれば、片付けずに窓口へ上げる。
2. タスクのワーカーを止める。`worker_done` を送り終えたワーカーは `orca orchestration worker-release --dispatch <dispatch>`、まだ動いているものは `orca orchestration worker-stop --dispatch <dispatch>`。
3. カードを `--workspace-status completed` にする。
4. worktree そのものは消さない。Orca のワークスペースの片付けの規則が、マージ済みの PR のワークスペースを「merged」として当て、しばらく使われなければ決まった間隔で消す。

規則が無効の環境もある。`orca workspace cleanup report --json` の `result.nextRunAt` が `null` なら、規則は動いていない。そのときは、これまでどおり worktree を消してよいかを次のまとめの報告で窓口に聞き、OK が出てから消す。規則は Orca の設定にあり、CLI からは変えられない(`cleanup` は preview・report・run だけ)。
